"""候选要点存储（深度优化方案 §11）：``candidate_points`` 状态 pending / approved。

预览页是必经环节：抽取结果先落 pending，用户编辑/删除/重抽后才 approve；
approved 的点才能组装成报告的 extraction 块。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from backend.db import Database

PENDING = "pending"
APPROVED = "approved"


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def point_id(doc_id: str, point: dict) -> str:
    raw = (f"{doc_id}|{point.get('kind')}|{point.get('quote')}|"
           f"{point.get('page')}|{point.get('char_start')}")
    return "cp_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class CandidateStore:
    def __init__(self, db: Database):
        self.db = db

    # ---------- 写入 ----------

    def add(self, doc_id: str, points: list[dict]) -> list[dict]:
        """新增候选：已存在同 id 的行不覆盖（已 approved 的收录状态必须保留）。"""
        rows = []
        for point in points:
            pid = point_id(doc_id, point)
            if self.get(pid) is None:
                self.db.execute(
                    "INSERT INTO candidate_points(id, doc_id, kind, text,"
                    " value, unit, quote, page, char_start, char_end, status,"
                    " created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (pid, doc_id, point["kind"], point["text"], point.get("value"),
                     point.get("unit", ""), point["quote"], int(point["page"]),
                     int(point["char_start"]), int(point["char_end"]), PENDING,
                     _now(), _now()))
            rows.append(pid)
        return [self.get(pid) for pid in rows if self.get(pid)]

    def replace_pending(self, doc_id: str, points: list[dict]) -> list[dict]:
        """全部重抽：清掉未收录的候选，再写入新一批（已 approved 的不动）。"""
        self.db.execute("DELETE FROM candidate_points WHERE doc_id=? AND status=?",
                        (doc_id, PENDING))
        return self.add(doc_id, points)

    def update_text(self, point_id_: str, text: str) -> dict | None:
        self.db.execute(
            "UPDATE candidate_points SET text=?, updated_at=? WHERE id=?",
            (str(text or "").strip(), _now(), point_id_))
        return self.get(point_id_)

    def set_status(self, point_id_: str, status: str) -> dict | None:
        self.db.execute(
            "UPDATE candidate_points SET status=?, updated_at=? WHERE id=?",
            (status, _now(), point_id_))
        return self.get(point_id_)

    def delete(self, point_id_: str) -> bool:
        row = self.get(point_id_)
        if row is None:
            return False
        self.db.execute("DELETE FROM candidate_points WHERE id=?", (point_id_,))
        return True

    def approve(self, doc_id: str, ids: list[str]) -> list[dict]:
        """收录到草稿：只收录仍存在且属于该文档的点。"""
        approved: list[dict] = []
        for pid in ids:
            row = self.get(pid)
            if row is None or row["doc_id"] != doc_id:
                continue
            updated = self.set_status(pid, APPROVED)
            if updated:
                approved.append(updated)
        return approved

    # ---------- 读取 ----------

    def get(self, point_id_: str) -> dict | None:
        row = self.db.query_one("SELECT * FROM candidate_points WHERE id=?",
                                (point_id_,))
        return self._payload(row) if row else None

    def list(self, doc_id: str, status: str = "") -> list[dict]:
        if status:
            rows = self.db.query(
                "SELECT * FROM candidate_points WHERE doc_id=? AND status=?"
                " ORDER BY page, char_start, id", (doc_id, status))
        else:
            rows = self.db.query(
                "SELECT * FROM candidate_points WHERE doc_id=?"
                " ORDER BY page, char_start, id", (doc_id,))
        return [self._payload(row) for row in rows]

    @staticmethod
    def _payload(row: dict) -> dict:
        return {
            "id": row["id"],
            "doc_id": row["doc_id"],
            "kind": row["kind"],
            "text": row["text"],
            "value": row["value"],
            "unit": row.get("unit") or "",
            "quote": row["quote"],
            "page": int(row["page"]),
            "char_start": int(row["char_start"]),
            "char_end": int(row["char_end"]),
            "status": row["status"],
            "created_at": row.get("created_at", ""),
            "updated_at": row.get("updated_at", ""),
        }


def block_points(rows: list[dict]) -> list[dict]:
    """approved 候选 → 报告 extraction 块的 points（只带契约字段）。"""
    return [{
        "kind": row["kind"], "text": row["text"], "value": row["value"],
        "unit": row.get("unit", ""), "quote": row["quote"], "page": row["page"],
    } for row in rows]


def points_digest(points: list[dict]) -> str:
    """候选/块级要点指纹：同一批要点重跑应得到相同哈希。"""
    payload = json.dumps(points, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
