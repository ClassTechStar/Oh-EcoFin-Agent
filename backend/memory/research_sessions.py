"""研究会话检查点存储（深度优化 §5.1，S4-T01）。

- SQLite `research_sessions`（session_id / question / question_hash / status /
  checkpoint_json / steps_json / updated_at）；
- append(step) 更新内存并防抖 400ms 落盘；flush() 同步等待落盘；
- 重启后 load_last_session(question) 可按问题哈希读回完整步序列；
- 与聊天会话存储 SessionStore 分开命名，避免混淆。
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.db import Database

DEBOUNCE_SECONDS = 0.4

_DDL = """
CREATE TABLE IF NOT EXISTS research_sessions(
  session_id TEXT PRIMARY KEY,
  question TEXT NOT NULL DEFAULT '',
  question_hash TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'running',
  checkpoint_json TEXT NOT NULL DEFAULT '',
  steps_json TEXT NOT NULL DEFAULT '[]',
  updated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_research_sessions_hash
  ON research_sessions(question_hash, updated_at);
"""


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def question_hash(question: str) -> str:
    return hashlib.sha256(str(question or "").strip().encode("utf-8")).hexdigest()[:32]


class ResearchSessionStore:
    """研究任务检查点：读走 SQLite，写经 400ms 防抖 + flush 强制落盘。"""

    def __init__(self, db: Database | str, *, debounce_seconds: float = DEBOUNCE_SECONDS):
        if isinstance(db, str):
            db = Database(db)
        self.db = db
        self.debounce_seconds = debounce_seconds
        for statement in _DDL.strip().split(";"):
            if statement.strip():
                self.db.execute(statement)
        self._lock = threading.RLock()
        self._drafts: dict[str, dict[str, Any]] = {}
        self._timers: dict[str, threading.Timer] = {}

    def create(self, session_id: str, question: str, *,
               status: str = "running") -> dict:
        with self._lock:
            now = _now()
            self.db.execute(
                "INSERT OR REPLACE INTO research_sessions(session_id, question,"
                " question_hash, status, checkpoint_json, steps_json, updated_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (session_id, question, question_hash(question), status, "", "[]", now))
            self._drafts[session_id] = {"session_id": session_id, "question": question,
                                        "question_hash": question_hash(question),
                                        "status": status, "checkpoint": {},
                                        "steps": [], "dirty": False}
            return self.get(session_id) or {}

    def _ensure_memory(self, session_id: str, question: str = "") -> dict:
        if session_id in self._drafts:
            return self._drafts[session_id]
        row = self.db.query_one("SELECT * FROM research_sessions WHERE session_id=?",
                                (session_id,))
        if row is None:
            return self.create(session_id, question) and self._drafts[session_id]
        steps = self._parse_list(row.get("steps_json"))
        checkpoint = {}
        if row.get("checkpoint_json"):
            try:
                parsed = json.loads(row["checkpoint_json"])
                checkpoint = parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                checkpoint = {}
        self._drafts[session_id] = {
            "session_id": session_id,
            "question": row.get("question", question),
            "question_hash": row.get("question_hash") or question_hash(question),
            "status": row.get("status", "running"),
            "checkpoint": checkpoint,
            "steps": steps,
            "dirty": False,
        }
        return self._drafts[session_id]

    @staticmethod
    def _parse_list(text: Any) -> list:
        try:
            parsed = json.loads(text or "[]")
            return parsed if isinstance(parsed, list) else []
        except (TypeError, json.JSONDecodeError):
            return []

    def append(self, session_id: str, step: dict, *, question: str = "") -> None:
        """追加一步并调度 400ms 防抖落盘。"""
        with self._lock:
            draft = self._ensure_memory(session_id, question)
            draft["steps"].append(dict(step))
            draft["dirty"] = True
            self._schedule_locked(session_id)

    def save_checkpoint(self, session_id: str, checkpoint: dict, *,
                        question: str = "") -> None:
        with self._lock:
            draft = self._ensure_memory(session_id, question)
            draft["checkpoint"] = dict(checkpoint)
            draft["dirty"] = True
            self._schedule_locked(session_id)

    def set_status(self, session_id: str, status: str) -> None:
        with self._lock:
            draft = self._ensure_memory(session_id)
            draft["status"] = status
            draft["dirty"] = True
            self.flush()

    def _schedule_locked(self, session_id: str) -> None:
        timer = self._timers.pop(session_id, None)
        if timer is not None:
            timer.cancel()
        if self.debounce_seconds <= 0:
            self._write_locked(session_id)
            return
        timer = threading.Timer(self.debounce_seconds, self._flush_one, args=(session_id,))
        timer.daemon = True
        self._timers[session_id] = timer
        timer.start()

    def _flush_one(self, session_id: str) -> None:
        with self._lock:
            self._timers.pop(session_id, None)
            self._write_locked(session_id)

    def _write_locked(self, session_id: str) -> None:
        draft = self._drafts.get(session_id)
        if not draft or not draft.get("dirty"):
            return
        now = _now()
        self.db.execute(
            "UPDATE research_sessions SET status=?, checkpoint_json=?, steps_json=?,"
            " updated_at=? WHERE session_id=?",
            (draft["status"],
             json.dumps(draft.get("checkpoint") or {}, ensure_ascii=False, default=str),
             json.dumps(draft.get("steps") or [], ensure_ascii=False, default=str),
             now, session_id))
        draft["dirty"] = False

    def flush(self) -> None:
        """同步等待所有防抖草稿落盘（破坏性操作前调用）。"""
        with self._lock:
            for session_id, timer in list(self._timers.items()):
                timer.cancel()
                self._timers.pop(session_id, None)
            for session_id in list(self._drafts):
                self._write_locked(session_id)

    def get(self, session_id: str) -> dict | None:
        row = self.db.query_one("SELECT * FROM research_sessions WHERE session_id=?",
                                (session_id,))
        if row is None:
            return None
        return self._row(row)

    @staticmethod
    def _row(row: dict) -> dict:
        out = dict(row)
        out["steps"] = ResearchSessionStore._parse_list(row.get("steps_json"))
        checkpoint: dict = {}
        if row.get("checkpoint_json"):
            try:
                parsed = json.loads(row["checkpoint_json"])
                checkpoint = parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                checkpoint = {}
        out["checkpoint"] = checkpoint
        return out

    def load_last_session(self, question: str = "",
                          *, session_id: str = "") -> dict | None:
        """读回最近一次会话（按 session_id 或问题哈希匹配），含完整步序列与检查点。"""
        self.flush()
        if session_id:
            row = self.db.query_one(
                "SELECT * FROM research_sessions WHERE session_id=?", (session_id,))
            return self._row(row) if row else None
        if not question:
            row = self.db.query_one(
                "SELECT * FROM research_sessions ORDER BY updated_at DESC LIMIT 1")
            return self._row(row) if row else None
        qhash = question_hash(question)
        row = self.db.query_one(
            "SELECT * FROM research_sessions WHERE question_hash=?"
            " ORDER BY updated_at DESC LIMIT 1", (qhash,))
        return self._row(row) if row else None
