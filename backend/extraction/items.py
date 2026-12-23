"""证据账本状态机（第二轮方案 §9.1）：extraction_items。

状态枚举：pending / confirmed / rejected
来源枚举：llm_json / text_layer / ocr / manual

铁律：
- 只有 ``status='confirmed'`` 的记录才能进入报告 extraction 块；
- ``rejected → confirmed`` 非法（已驳回不可直接收录，须先修改字段或重开为 pending）；
- 已确认项修改任意业务字段（text/value/quote/unit）后自动回到 ``pending`` 并清空确认人/时间；
- ``confirmed_by`` 白名单字符与长度校验，拒绝换行与控制字符防日志伪造；
- 全部 SQL 参数化，表名/列名仅使用本模块常量。
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone

from backend.db import Database
from backend.extraction.store import point_id
from backend.extraction.validate import validate_point

STATUSES: tuple[str, ...] = ("pending", "confirmed", "rejected")
SOURCE_METHODS: tuple[str, ...] = ("llm_json", "text_layer", "ocr", "manual")

#: 合法状态迁移表（同状态不重复迁移；修改字段走 update_fields 而非无意义自迁移）
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"confirmed", "rejected"}),
    "confirmed": frozenset({"pending", "rejected"}),
    "rejected": frozenset({"pending"}),
}

CONFIRMED_BY_RE = re.compile(r"^[A-Za-z0-9_.\-\u4e00-\u9fff]{1,64}$")
_EDITABLE_FIELDS = frozenset({"text", "value", "unit", "quote"})
_LEGACY_STATUS = {"confirmed": "approved", "pending": "pending", "rejected": "rejected"}


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


class ExtractionStateError(ValueError):
    """状态机/字段校验失败（携带 code 与结构化 extra 供 API 映射）。"""

    def __init__(self, message: str, *, code: str = "extraction_state_error",
                 extra: dict | None = None):
        super().__init__(message)
        self.code = code
        self.extra = dict(extra or {})


def normalize_status(status: str, *, allow_empty: bool = False) -> str:
    raw = str(status or "").strip().lower()
    if allow_empty and not raw:
        return ""
    if raw == "approved":  # 旧筛选参数兼容：approved 即 confirmed
        return "confirmed"
    if raw not in STATUSES:
        raise ExtractionStateError(
            f"非法状态: {status!r}（可选 pending/confirmed/rejected）",
            code="invalid_status", extra={"allowed": list(STATUSES)})
    return raw


def validate_source_method(method: str) -> str:
    raw = str(method or "").strip().lower()
    if raw not in SOURCE_METHODS:
        raise ExtractionStateError(
            f"非法抽取来源方法: {method!r}（可选 {'/'.join(SOURCE_METHODS)}）",
            code="invalid_source_method", extra={"allowed": list(SOURCE_METHODS)})
    return raw


def normalize_confirmed_by(actor: str) -> str:
    clean = str(actor or "").strip()
    if not CONFIRMED_BY_RE.fullmatch(clean):
        raise ExtractionStateError(
            "confirmed_by 须为 1–64 位中英文、数字、点、下划线或短横线（禁止换行/控制字符）",
            code="invalid_confirmed_by")
    return clean


def can_transition(from_status: str, to_status: str) -> tuple[bool, str]:
    """纯函数：判断状态迁移是否合法并给出拒绝原因。"""
    src, dst = str(from_status or ""), str(to_status or "")
    if src not in STATUSES or dst not in STATUSES:
        return False, f"状态值非法（{src!r} → {dst!r}），仅允许 pending/confirmed/rejected"
    if dst in ALLOWED_TRANSITIONS[src]:
        return True, ""
    if src == "rejected" and dst == "confirmed":
        return False, "已驳回（rejected）不可直接确认（confirmed），须先修改字段或重开为 pending"
    if src == dst:
        return False, f"已是 {src} 状态，同状态重复迁移拒绝（修改内容请使用字段更新重提）"
    return False, f"不允许的状态迁移：{src} → {dst}"


def _to_num(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        num = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as e:
        raise ExtractionStateError(f"value 不是有效数值: {value!r}",
                                   code="invalid_value") from e
    if not math.isfinite(num):
        raise ExtractionStateError("value 不能为 NaN 或无穷大", code="invalid_value")
    return num


def _num_equal(a: object, b: object) -> bool:
    fa, fb = _to_num(a), _to_num(b)
    if fa is None or fb is None:
        return fa is None and fb is None
    return abs(fa - fb) <= 1e-9


def _confidence(value: object) -> float:
    try:
        num = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as e:
        raise ExtractionStateError("confidence 必须是 0–1 的数值", code="invalid_confidence") from e
    if not math.isfinite(num) or not 0.0 <= num <= 1.0:
        raise ExtractionStateError("confidence 必须在 [0, 1] 区间内", code="invalid_confidence")
    return num


def item_block_points(rows: list[dict]) -> list[dict]:
    """confirmed 账本行 → 报告 extraction 块 points（携带账本溯源字段）。"""
    return [{
        "kind": row["kind"], "text": row["text"], "value": row["value_num"],
        "unit": row.get("unit", ""), "quote": row["quote"], "page": row["page"],
        "item_id": row["id"], "source_method": row["source_method"],
        "status": "confirmed", "confirmed_by": row.get("confirmed_by", ""),
        "confirmed_at": row.get("confirmed_at", ""),
    } for row in rows]


class ExtractionItemStore:
    """extraction_items 参数化存储与状态机入口。"""

    def __init__(self, db: Database):
        self.db = db

    # ---------- 写入 ----------

    def add_points(self, doc_id: str, points: list[dict], *,
                   source_method: str = "llm_json", confidence: float = 0.8) -> list[dict]:
        default_method = validate_source_method(source_method)
        default_conf = _confidence(confidence)
        ids: list[str] = []
        for point in points or []:
            method = validate_source_method(point.get("source_method") or default_method)
            conf = _confidence(point.get("confidence", default_conf))
            num = _to_num(point.get("value"))
            pid = point_id(str(doc_id), point)
            now = _now()
            params = {
                "id": pid, "doc_id": str(doc_id), "page": int(point.get("page") or 1),
                "quote": str(point["quote"]),
                "value": "" if point.get("value") is None else str(point.get("value")),
                "value_num": num, "status": "pending", "source_method": method,
                "confidence": conf, "kind": str(point["kind"]), "text": str(point["text"]),
                "unit": str(point.get("unit") or ""),
                "char_start": int(point.get("char_start") or 0),
                "char_end": int(point.get("char_end") or 0),
                "source_text": str(point.get("source_text") or ""),
                "review_note": "", "created_at": now, "updated_at": now,
            }
            self.db.execute(
                "INSERT OR IGNORE INTO extraction_items("
                "id, doc_id, page, quote, value, value_num, status, source_method,"
                " confidence, confirmed_by, confirmed_at, kind, text, unit,"
                " char_start, char_end, source_text, review_note, created_at, updated_at) VALUES("
                ":id, :doc_id, :page, :quote, :value, :value_num, :status, :source_method,"
                " :confidence, '', '', :kind, :text, :unit, :char_start, :char_end,"
                " :source_text, :review_note, :created_at, :updated_at)",
                params)
            ids.append(pid)
        return [row for pid in dict.fromkeys(ids) if (row := self.get(pid)) is not None]

    def replace_pending(self, doc_id: str, points: list[dict], *,
                        default_source_method: str = "llm_json") -> list[dict]:
        """全量重抽：仅替换 pending，保留 confirmed 与 rejected 账本记录。"""
        self.db.execute("DELETE FROM extraction_items WHERE doc_id=? AND status='pending'",
                        (str(doc_id),))
        self.db.execute("DELETE FROM candidate_points WHERE doc_id=? AND status='pending'",
                        (str(doc_id),))
        return self.add_points(doc_id, points, source_method=default_source_method)

    def replace_one(self, item_id_: str, point: dict, *,
                    source_method: str = "llm_json", confidence: float = 0.8) -> dict | None:
        old = self.get(item_id_)
        if old is None:
            return None
        doc_id = old["doc_id"]
        self.delete(item_id_)
        rows = self.add_points(doc_id, [point], source_method=source_method,
                               confidence=confidence)
        return rows[0] if rows else self.get(item_id_)

    def delete(self, item_id_: str) -> bool:
        existed = self.get(item_id_) is not None
        self.db.execute("DELETE FROM extraction_items WHERE id=?", (item_id_,))
        self.db.execute("DELETE FROM candidate_points WHERE id=?", (item_id_,))
        return existed

    def transition(self, item_id_: str, to_status: str, *,
                   confirmed_by: str = "user", reason: str = "") -> dict | None:
        dst = normalize_status(to_status)
        actor = normalize_confirmed_by(confirmed_by)
        row = self.db.query_one("SELECT status FROM extraction_items WHERE id=?", (item_id_,))
        if row is None:
            return None
        src = str(row["status"])
        ok, why = can_transition(src, dst)
        if not ok:
            raise ExtractionStateError(why, code="invalid_transition",
                                       extra={"from_status": src, "to_status": dst})
        now = _now()
        is_confirmed = dst == "confirmed"
        note = f"{src}→{dst} by {actor}" + (f"：{reason[:200]}" if reason else "")
        self.db.execute(
            "UPDATE extraction_items SET status=?, confirmed_by=?, confirmed_at=?,"
            " review_note=?, updated_at=? WHERE id=?",
            (dst, actor if is_confirmed else "", now if is_confirmed else "",
             note, now, item_id_))
        self.db.execute(
            "UPDATE candidate_points SET status=?, updated_at=? WHERE id=?",
            (_LEGACY_STATUS[dst], now, item_id_))
        return self.get(item_id_)

    def update_fields(self, item_id_: str, fields: dict, *,
                      pages: list[str] | None = None, actor: str = "user") -> dict | None:
        actor_clean = normalize_confirmed_by(actor)
        unknown = set(fields or {}) - _EDITABLE_FIELDS
        if unknown:
            raise ExtractionStateError(f"不允许修改的字段: {sorted(unknown)}",
                                       code="invalid_field")
        row = self.get(item_id_)
        if row is None:
            return None
        merged = {
            "kind": row["kind"],
            "text": fields.get("text", row["text"]),
            "quote": fields.get("quote", row["quote"]),
            "value": fields.get("value", row["value_num"]),
            "unit": fields.get("unit", row["unit"]),
        }
        if pages is not None:
            valid, reason = validate_point(merged, pages)
            if valid is None:
                raise ExtractionStateError(f"字段修改未通过原文校验：{reason}",
                                           code="invalid_field_value")
            merged = valid
        num = _to_num(merged.get("value"))
        now = _now()
        self.db.execute(
            "UPDATE extraction_items SET text=?, quote=?, value=?, value_num=?, unit=?,"
            " page=?, char_start=?, char_end=?, status='pending', source_method='manual',"
            " confirmed_by='', confirmed_at='', review_note=?, updated_at=? WHERE id=?",
            (str(merged["text"]), str(merged["quote"]),
             "" if merged.get("value") is None else str(merged.get("value")), num,
             str(merged.get("unit") or ""), int(merged.get("page") or row["page"]),
             int(merged.get("char_start", row["char_start"])),
             int(merged.get("char_end", row["char_end"])),
             f"字段修改重提 by {actor_clean}（原状态 {row['status']}）", now, item_id_))
        self.db.execute(
            "UPDATE candidate_points SET text=?, value=?, unit=?, status='pending',"
            " updated_at=? WHERE id=?",
            (str(merged["text"]), num, str(merged.get("unit") or ""), now, item_id_))
        return self.get(item_id_)

    def approve_for_doc(self, doc_id: str, ids: list[str], *,
                        confirmed_by: str = "user") -> list[dict]:
        """用户显式确认并收录：pending→confirmed；已 confirmed 幂等保留；rejected 拒绝。"""
        actor = normalize_confirmed_by(confirmed_by)
        ordered_ids = list(dict.fromkeys(str(x) for x in ids or []))
        rows = [row for pid in ordered_ids
                if (row := self.get(pid)) is not None and row["doc_id"] == str(doc_id)]
        rejected = [row["id"] for row in rows if row["status"] == "rejected"]
        if rejected:
            raise ExtractionStateError(
                "已驳回（rejected）的要点不可直接收录，请先修改字段或重新提交为 pending",
                code="rejected_not_confirmable", extra={"rejected_ids": rejected})
        out: list[dict] = []
        for row in rows:
            if row["status"] == "pending":
                updated = self.transition(row["id"], "confirmed", confirmed_by=actor)
                if updated:
                    out.append(updated)
            else:
                out.append(row)
        return out

    # ---------- 读取 ----------

    def get(self, item_id_: str) -> dict | None:
        row = self.db.query_one("SELECT * FROM extraction_items WHERE id=?", (item_id_,))
        return self._payload(row) if row else None

    def list(self, doc_id: str, status: str = "") -> list[dict]:
        st = normalize_status(status, allow_empty=True)
        self.sync_legacy(doc_id)
        if st:
            rows = self.db.query(
                "SELECT * FROM extraction_items WHERE doc_id=? AND status=?"
                " ORDER BY page, char_start, id LIMIT 1000", (str(doc_id), st))
        else:
            rows = self.db.query(
                "SELECT * FROM extraction_items WHERE doc_id=?"
                " ORDER BY page, char_start, id LIMIT 1000", (str(doc_id),))
        return [self._payload(row) for row in rows]

    def sync_legacy(self, doc_id: str | None = None) -> None:
        """把尚未进入账本的旧 candidate_points 行幂等同步进来（不覆盖账本已有状态）。"""
        select_sql = (
            "SELECT id, COALESCE(doc_id, ''), COALESCE(page, 1), quote,"
            " CASE WHEN value IS NULL THEN '' ELSE CAST(value AS TEXT) END, value,"
            " CASE WHEN status='approved' THEN 'confirmed'"
            "      WHEN status='rejected' THEN 'rejected' ELSE 'pending' END,"
            " 'llm_json', 0.8,"
            " CASE WHEN status='approved' THEN 'legacy_approved' ELSE '' END,"
            " CASE WHEN status='approved' THEN COALESCE(updated_at, '') ELSE '' END,"
            " COALESCE(kind, 'fact'), COALESCE(text, ''), COALESCE(unit, ''),"
            " COALESCE(char_start, 0), COALESCE(char_end, 0), '',"
            " CASE WHEN status='approved' THEN '存量 approved 迁移为 confirmed' ELSE '' END,"
            " created_at, updated_at FROM candidate_points"
            " WHERE quote IS NOT NULL AND quote != ''")
        insert_head = (
            "INSERT OR IGNORE INTO extraction_items("
            "id, doc_id, page, quote, value, value_num, status, source_method,"
            " confidence, confirmed_by, confirmed_at, kind, text, unit,"
            " char_start, char_end, source_text, review_note, created_at, updated_at) ")
        if doc_id is not None:
            self.db.execute(insert_head + select_sql + " AND doc_id=?", (str(doc_id),))
        else:
            self.db.execute(insert_head + select_sql)

    def find_confirmed(self, doc_id: str, *, quote: str, value: object = None,
                       unit: str | None = None, page: int | None = None,
                       item_id: str = "") -> dict | None:
        """核验报告要点是否被 confirmed 账本记录支撑（客户端自报 status 不作依据）。"""
        if item_id:
            row = self.get(item_id)
            if row is None or row["doc_id"] != str(doc_id) or row["status"] != "confirmed":
                return None
            candidates = [row]
        else:
            rows = self.db.query(
                "SELECT * FROM extraction_items WHERE doc_id=? AND quote=? AND status='confirmed'"
                " ORDER BY updated_at DESC, id LIMIT 50", (str(doc_id), str(quote)))
            candidates = [self._payload(r) for r in rows]
        for row in candidates:
            if str(row["quote"]) != str(quote):
                continue
            if not _num_equal(row["value_num"], value):
                continue
            if unit is not None and str(row.get("unit") or "") != str(unit):
                continue
            if page is not None and int(row["page"]) != int(page):
                continue
            return row
        return None

    @staticmethod
    def _payload(row: dict) -> dict:
        num = row.get("value_num")
        return {
            "id": row["id"], "doc_id": row["doc_id"], "kind": row["kind"],
            "text": row["text"],
            "value": num if num is not None else None,
            "value_num": num,
            "value_raw": row.get("value") or "",
            "unit": row.get("unit") or "", "quote": row["quote"],
            "page": int(row["page"]), "char_start": int(row["char_start"]),
            "char_end": int(row["char_end"]), "status": row["status"],
            "source_method": row["source_method"],
            "confidence": float(row.get("confidence") if row.get("confidence") is not None else 0.0),
            "confirmed_by": row.get("confirmed_by") or "",
            "confirmed_at": row.get("confirmed_at") or "",
            "review_note": row.get("review_note") or "",
            "created_at": row.get("created_at") or "",
            "updated_at": row.get("updated_at") or "",
        }
