"""Lessons 生命周期（深度优化 §12）：单样本反思不再直注 prompt，证据齐全且验证后才可用。

状态机：
    record(lesson, evidence=[decision_id…], rule_text) → pending
    validate(lesson) 需 ≥ N 个独立结算样本（不同标的/不同月份）且方向一致率 ≥ 阈值
                      → validated | rejected（样本不足保持 pending）
    retire(lesson)   被后续结算反驳 → retired（永久，不可复活）
    read(symbol, scenario) 只返回 validated

证据必填：空证据、未结算 decision、非决策/报告引用编号的条目一律拒绝入库。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.db import Database
from backend.memory.decisions import direction_ok

logger = logging.getLogger(__name__)

TABLE = "lessons"
STATUS_PENDING = "pending"
STATUS_VALIDATED = "validated"
STATUS_REJECTED = "rejected"
STATUS_RETIRED = "retired"
VALID_STATUSES = (STATUS_PENDING, STATUS_VALIDATED, STATUS_REJECTED, STATUS_RETIRED)

#: 阈值标定入口：默认 N=3 个独立样本、≥2 只标的、≥2 个月、方向一致率 ≥ 0.6。
DEFAULT_MIN_SAMPLES = 3
DEFAULT_MIN_SYMBOLS = 2
DEFAULT_MIN_MONTHS = 2
DEFAULT_CONSISTENCY_THRESHOLD = 0.6

_DDL = """
CREATE TABLE IF NOT EXISTS lessons(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL DEFAULT '',
  scenario TEXT NOT NULL DEFAULT '',
  lesson TEXT NOT NULL,
  rule_text TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'pending',
  sample_count INTEGER NOT NULL DEFAULT 0,
  distinct_symbols INTEGER NOT NULL DEFAULT 0,
  distinct_months INTEGER NOT NULL DEFAULT 0,
  consistency REAL,
  retired_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  validated_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_lessons_lookup ON lessons(symbol, scenario, status);
"""


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


class LessonError(ValueError):
    """教训记录非法（缺证据 / 引用无效）。"""


class LessonsStore:
    def __init__(self, db: Database | str):
        if isinstance(db, str):
            db = Database(db)
        self.db = db
        for statement in _DDL.strip().split(";"):
            if statement.strip():
                self.db.execute(statement)

    # ---------- 写入 ----------

    def _validate_evidence(self, evidence: Any) -> list[Any]:
        if not isinstance(evidence, (list, tuple)) or not evidence:
            raise LessonError("lessons 证据必填：至少需要一个已结算决策 ID 或报告引用 ID")
        cleaned: list[Any] = []
        for item in evidence:
            if isinstance(item, bool):
                raise LessonError(f"非法证据 ID: {item!r}")
            if isinstance(item, int):
                row = self.db.query_one(
                    "SELECT id, settled FROM decisions WHERE id=?", (item,))
                if row is None or row.get("settled") is None:
                    raise LessonError(f"证据决策不存在或未结算: {item}")
                cleaned.append(int(item))
            elif isinstance(item, str):
                ref = item.strip()
                if not ref or len(ref) > 120:
                    raise LessonError(f"非法报告引用 ID: {item!r}")
                cleaned.append(ref)
            else:
                raise LessonError(f"非法证据 ID: {item!r}")
        return cleaned

    def record(self, lesson: str, evidence: list[Any] | tuple[Any, ...],
               rule_text: str = "", *, symbol: str = "",
               scenario: str = "") -> dict:
        """登记一条 pending 教训；证据为空/无效直接拒绝。"""
        text = str(lesson or "").strip()
        if not text:
            raise LessonError("lesson 不能为空")
        rule = str(rule_text or text).strip()
        cleaned = self._validate_evidence(evidence)
        now = _now()
        lesson_id = self.db.execute(
            "INSERT INTO lessons(symbol, scenario, lesson, rule_text, evidence_json,"
            " status, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (str(symbol or "").strip(), str(scenario or "").strip(), text[:500],
             rule[:500], json.dumps(cleaned, ensure_ascii=False),
             STATUS_PENDING, now, now))
        return self.get(lesson_id)

    def record_reflection(self, decision_id: int, symbol: str, reflection: str,
                          *, scenario: str = "") -> dict | None:
        """结算反思 → pending lesson（单样本绝不直接进入 prompt）；空反思跳过。"""
        text = str(reflection or "").strip()
        if not text:
            return None
        try:
            return self.record(text, [int(decision_id)], rule_text=text,
                               symbol=symbol, scenario=scenario)
        except LessonError as exc:
            logger.warning("反思登记为 lesson 失败 decision=%s: %s", decision_id, exc)
            return None

    # ---------- 读取 ----------

    def _row(self, row: dict | None) -> dict | None:
        if row is None:
            return None
        out = dict(row)
        try:
            parsed = json.loads(out.get("evidence_json") or "[]")
            out["evidence"] = parsed if isinstance(parsed, list) else []
        except (TypeError, json.JSONDecodeError):
            out["evidence"] = []
        return out

    def get(self, lesson_id: int) -> dict | None:
        return self._row(self.db.query_one(
            "SELECT * FROM lessons WHERE id=?", (lesson_id,)))

    def read(self, symbol: str = "", scenario: str = "") -> list[dict]:
        """只返回 validated；按标的/场景过滤（全局教训 symbol='' 对所有标的可见）。"""
        clauses = ["status=?"]
        params: list[Any] = [STATUS_VALIDATED]
        if symbol:
            clauses.append("(symbol=? OR symbol='')")
            params.append(str(symbol))
        if scenario:
            clauses.append("(scenario=? OR scenario='')")
            params.append(str(scenario))
        rows = self.db.query(
            f"SELECT * FROM lessons WHERE {' AND '.join(clauses)} ORDER BY id DESC",
            tuple(params))
        return [self._row(row) for row in rows]

    def stats(self, symbol: str = "", scenario: str = "") -> dict:
        counts = dict.fromkeys(VALID_STATUSES, 0)
        rows = self.db.query("SELECT status, COUNT(*) AS c FROM lessons GROUP BY status")
        for row in rows:
            if row["status"] in counts:
                counts[row["status"]] = int(row["c"])
        total = sum(counts.values())
        read_count = len(self.read(symbol, scenario))
        return {
            "total": total,
            "by_status": counts,
            "validated": counts[STATUS_VALIDATED],
            "pending": counts[STATUS_PENDING],
            "rejected": counts[STATUS_REJECTED],
            "retired": counts[STATUS_RETIRED],
            "readable": read_count,
            "hit_rate": (read_count / total) if total else 0.0,
        }

    # ---------- 验证 / 退役 ----------

    def _evidence_decisions(self, evidence: list[Any]) -> list[dict]:
        ids = [item for item in evidence if isinstance(item, int)]
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        return self.db.query(
            f"SELECT id, symbol, verdict, settled, settled_at, created_at"
            f" FROM decisions WHERE id IN ({placeholders}) AND settled IS NOT NULL",
            tuple(ids))

    @staticmethod
    def _month_of(row: dict) -> str:
        stamp = str(row.get("settled_at") or row.get("created_at") or "")
        return stamp[:7]

    def validate(self, lesson_id: int, *,
                 threshold: float = DEFAULT_CONSISTENCY_THRESHOLD,
                 min_samples: int = DEFAULT_MIN_SAMPLES,
                 min_symbols: int = DEFAULT_MIN_SYMBOLS,
                 min_months: int = DEFAULT_MIN_MONTHS) -> dict:
        """按结算单证据验证教训；样本不足一律保持 pending，退役/已拒绝不可复活。"""
        row = self.get(lesson_id)
        if row is None:
            raise KeyError(f"lesson 不存在: {lesson_id}")
        if row["status"] == STATUS_RETIRED:
            return row  # 永久退役不可复活
        if row["status"] in (STATUS_VALIDATED, STATUS_REJECTED):
            return row

        decisions = self._evidence_decisions(row["evidence"])
        samples = len(decisions)
        symbols = {str(item.get("symbol") or "") for item in decisions if item.get("symbol")}
        months = {self._month_of(item) for item in decisions if self._month_of(item)}
        if samples:
            consistent = sum(
                1 for item in decisions
                if direction_ok(str(item.get("verdict") or ""), float(item["settled"])))
            consistency = consistent / samples
        else:
            consistency = 0.0
        now = _now()
        status = STATUS_PENDING
        if samples >= min_samples and len(symbols) >= min_symbols and len(months) >= min_months:
            status = STATUS_VALIDATED if consistency >= threshold else STATUS_REJECTED
        self.db.execute(
            "UPDATE lessons SET sample_count=?, distinct_symbols=?, distinct_months=?,"
            " consistency=?, status=?, updated_at=?, validated_at=? WHERE id=?",
            (samples, len(symbols), len(months), round(consistency, 4), status,
             now, now if status == STATUS_VALIDATED else "", lesson_id))
        return self.get(lesson_id)

    def retire(self, lesson_id: int, reason: str = "") -> dict:
        """被后续结算反驳 → retired（永久）；重复调用保持 retired。"""
        row = self.get(lesson_id)
        if row is None:
            raise KeyError(f"lesson 不存在: {lesson_id}")
        if row["status"] == STATUS_RETIRED:
            return row
        now = _now()
        self.db.execute(
            "UPDATE lessons SET status=?, retired_reason=?, updated_at=? WHERE id=?",
            (STATUS_RETIRED, str(reason or "")[:300], now, lesson_id))
        return self.get(lesson_id)
