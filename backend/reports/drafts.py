"""报告草稿后端化（深度优化 §5.1，S4-T03）：草稿表 + 版本号 + expected_revision 乐观锁。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from backend.db import Database

_DDL = """
CREATE TABLE IF NOT EXISTS report_drafts(
  draft_id TEXT PRIMARY KEY,
  title TEXT NOT NULL DEFAULT '',
  subtitle TEXT NOT NULL DEFAULT '',
  blocks_json TEXT NOT NULL DEFAULT '[]',
  revision INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL DEFAULT ''
);
"""


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


class DraftConflictError(ValueError):
    """并发覆盖：expected_revision 与当前版本不一致（HTTP 409）。"""

    def __init__(self, current_revision: int, expected: int):
        super().__init__(
            f"草稿版本冲突：expected_revision={expected}，当前 revision={current_revision}")
        self.current_revision = current_revision
        self.expected_revision = expected


class ReportDraftStore:
    def __init__(self, db: Database | str):
        if isinstance(db, str):
            db = Database(db)
        self.db = db
        for statement in _DDL.strip().split(";"):
            if statement.strip():
                self.db.execute(statement)

    def _row(self, row: dict | None) -> dict | None:
        if row is None:
            return None
        out = dict(row)
        try:
            parsed = json.loads(out.pop("blocks_json", "[]") or "[]")
            out["blocks"] = parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            out["blocks"] = []
        out["revision"] = int(out.get("revision") or 0)
        return out

    def get(self, draft_id: str) -> dict | None:
        return self._row(self.db.query_one(
            "SELECT * FROM report_drafts WHERE draft_id=?", (draft_id,)))

    def save(self, draft_id: str, *, title: str = "", subtitle: str = "",
             blocks: list[dict] | None = None, expected_revision: int | None = None) -> dict:
        """保存草稿：版本号递增；expected_revision 不匹配时抛 DraftConflictError 且不覆盖。"""
        current = self.get(draft_id)
        current_revision = current["revision"] if current else 0
        if expected_revision is not None and int(expected_revision) != current_revision:
            raise DraftConflictError(current_revision, int(expected_revision))
        revision = current_revision + 1
        now = _now()
        self.db.execute(
            "INSERT INTO report_drafts(draft_id, title, subtitle, blocks_json, revision,"
            " updated_at) VALUES(?,?,?,?,?,?) ON CONFLICT(draft_id) DO UPDATE SET"
            " title=excluded.title, subtitle=excluded.subtitle,"
            " blocks_json=excluded.blocks_json, revision=excluded.revision,"
            " updated_at=excluded.updated_at",
            (draft_id, str(title or ""), str(subtitle or ""),
             json.dumps(blocks or [], ensure_ascii=False, default=str), revision, now))
        return self.get(draft_id) or {}
