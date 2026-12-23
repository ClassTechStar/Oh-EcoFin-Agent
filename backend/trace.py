"""统一 trace_id 与 ACP 风格消息信封（第二轮方案 §10、§2.5#2,#3）。

- trace_id：^[A-Za-z0-9_-]{8,64}$；缺省生成 uuid4().hex，X-Trace-ID 合法透传、非法按策略拒绝或重生成。
- ContextVar：在单次请求/协程链路透传 trace_id，并发 asyncio 任务互不串号。
- 消息信封：``{trace_id, from, to, type[request|result], payload_ref, hash}``（落库另带 id/created_at），
  ``hash = sha256(json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(',', ':')))``，
  可由外部独立复算。
- 安全：``payload_ref`` 只接受内部引用/哈希摘要白名单字符（无空格、无 JSON 花括号、无换行），
  且先经 logmask 脱敏；原始提示词/参数/密钥绝不写入信封。
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar, Token
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Iterator

from backend.engine.prompts import DISCLAIMER
from backend.security.logmask import mask_result_for_storage, mask_text

if TYPE_CHECKING:
    from backend.db import Database

TRACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_MSG_TYPES = frozenset({"request", "result"})
_NAME_RE = re.compile(r"^[A-Za-z0-9_.:\-\u4e00-\u9fff]{1,64}$")
_REF_RE = re.compile(r"^[A-Za-z0-9_.:/#=\-]{1,256}$")
_CORE_KEYS = ("trace_id", "from", "to", "type", "payload_ref")

_TRACE_CTX: ContextVar[str] = ContextVar("oh_ecofin_trace_id", default="")


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


class TraceValidationError(ValueError):
    def __init__(self, message: str, *, code: str = "invalid_trace_id"):
        super().__init__(message)
        self.code = code


def new_trace_id() -> str:
    return uuid.uuid4().hex


def is_valid_trace_id(value: Any) -> bool:
    return bool(TRACE_ID_RE.fullmatch(str(value or "").strip()))


def resolve_trace_id(header_value: str | None, *, policy: str = "reject") -> str:
    """解析请求携带的 X-Trace-ID：空值新生成；合法透传；非法按 reject（默认）或 regenerate 处理。"""
    raw = str(header_value or "").strip()
    if not raw:
        return new_trace_id()
    if is_valid_trace_id(raw):
        return raw
    if policy == "regenerate":
        return new_trace_id()
    raise TraceValidationError(
        "非法 X-Trace-ID：须为 8–64 位字母、数字、下划线或短横线",
        code="invalid_trace_id")


def current_trace_id() -> str:
    return str(_TRACE_CTX.get() or "")


def set_trace_id(trace_id: str) -> Token:
    return _TRACE_CTX.set(str(trace_id or ""))


def reset_trace_id(token: Token) -> None:
    _TRACE_CTX.reset(token)


@contextmanager
def trace_context(trace_id: str) -> Iterator[str]:
    tid = str(trace_id or "").strip()
    if not is_valid_trace_id(tid):
        raise TraceValidationError(f"trace_id 不合法: {trace_id!r}")
    token = set_trace_id(tid)
    try:
        yield tid
    finally:
        reset_trace_id(token)


# ---------- ACP 信封 ----------


def canonical_envelope_core(env: dict) -> dict:
    return {k: env.get(k) for k in _CORE_KEYS}


def envelope_hash(env: dict) -> str:
    core = canonical_envelope_core(env)
    raw = json.dumps(core, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def make_payload_ref(prefix: str, payload: object) -> str:
    """只生成脱敏后的哈希引用（如 prompt#sha256=…），绝不包含原文或密钥。"""
    clean_prefix = re.sub(r"[^A-Za-z0-9_\-]", "_", str(prefix or "ref"))[:32] or "ref"
    masked = mask_result_for_storage(payload)
    raw = json.dumps(masked, ensure_ascii=False, sort_keys=True, default=str)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    return f"{clean_prefix}#sha256={digest}"


def _clean_endpoint_name(value: str, field: str) -> str:
    name = str(value or "").strip()
    if not _NAME_RE.fullmatch(name):
        raise ValueError(f"{field} 含非法字符或超长: {value!r}")
    return name


def sanitize_payload_ref(ref: str) -> str:
    clean = mask_text(str(ref or "")).strip()
    if not _REF_RE.fullmatch(clean):
        raise ValueError("payload_ref 只接受内部引用/哈希摘要（字母数字、_.:/#=-），拒绝原文或敏感串")
    return clean


def build_envelope(*, trace_id: str, sender: str, recipient: str,
                   msg_type: str, payload_ref: str) -> dict:
    tid = str(trace_id or "").strip()
    if not is_valid_trace_id(tid):
        raise TraceValidationError(f"信封 trace_id 不合法: {trace_id!r}")
    kind = str(msg_type or "").strip().lower()
    if kind not in _MSG_TYPES:
        raise ValueError(f"信封 type 只能是 request 或 result: {msg_type!r}")
    env = {
        "trace_id": tid,
        "from": _clean_endpoint_name(sender, "from"),
        "to": _clean_endpoint_name(recipient, "to"),
        "type": kind,
        "payload_ref": sanitize_payload_ref(payload_ref),
    }
    return {**env, "hash": envelope_hash(env)}


class AgentMessageStore:
    """agent_messages 参数化存储。"""

    def __init__(self, db: Database):
        self.db = db

    def append(self, *, trace_id: str, sender: str, recipient: str,
               msg_type: str, payload_ref: str) -> dict:
        env = build_envelope(trace_id=trace_id, sender=sender, recipient=recipient,
                             msg_type=msg_type, payload_ref=payload_ref)
        now = _now()
        row_id = self.db.execute(
            'INSERT INTO agent_messages(trace_id, "from", "to", type, payload_ref, hash, created_at)'
            " VALUES(?,?,?,?,?,?,?)",
            (env["trace_id"], env["from"], env["to"], env["type"],
             env["payload_ref"], env["hash"], now))
        return {**env, "id": int(row_id), "created_at": now}

    def list_by_trace(self, trace_id: str, limit: int = 200) -> list[dict]:
        tid = str(trace_id or "").strip()
        if not is_valid_trace_id(tid):
            return []
        cap = max(1, min(int(limit), 1000))
        rows = self.db.query(
            'SELECT id, trace_id, "from", "to", type, payload_ref, hash, created_at'
            " FROM agent_messages WHERE trace_id=? ORDER BY id ASC LIMIT ?",
            (tid, cap))
        return [dict(r) for r in rows]


def verify_envelope_hashes(rows: list[dict]) -> bool:
    return all(str(r.get("hash") or "") == envelope_hash(r) for r in rows)


def _masked_json_dict(raw: Any) -> Any:
    if raw is None:
        return None
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return mask_text(str(raw))
    return mask_result_for_storage(parsed)


def aggregate_trace(db: Database, trace_id: str, *, limit: int = 200) -> dict:
    """只读聚合导出单个 trace 的运行、信封、工具调用（脱敏）与报告/审计关联记录。"""
    tid = str(trace_id or "").strip()
    if not is_valid_trace_id(tid):
        raise TraceValidationError("非法 trace_id，无法聚合导出")
    cap = max(1, min(int(limit), 500))
    runs = [dict(r) for r in db.query(
        "SELECT * FROM agent_runs WHERE trace_id=? ORDER BY started_at ASC, id ASC LIMIT ?",
        (tid, cap))]
    messages = AgentMessageStore(db).list_by_trace(tid, limit=cap)
    tool_rows = db.query(
        "SELECT id, session_id, name, args_json, result_json, ms, ok, trace_id, created_at"
        " FROM tool_calls WHERE trace_id=? ORDER BY id ASC LIMIT ?", (tid, cap))
    tools = [{
        "id": r["id"], "session_id": r["session_id"], "name": r["name"],
        "args": _masked_json_dict(r["args_json"]), "result": _masked_json_dict(r["result_json"]),
        "ms": r["ms"], "ok": bool(r["ok"]), "trace_id": r["trace_id"],
        "created_at": r["created_at"],
    } for r in tool_rows]
    report_rows = db.query(
        "SELECT id, title, status, trace_id, created_at FROM reports"
        " WHERE trace_id=? ORDER BY created_at ASC, id ASC LIMIT ?", (tid, cap))
    audit_rows = db.query(
        "SELECT id, report_id, level, gate, detail, trace_id, created_at FROM audit_events"
        " WHERE trace_id=? ORDER BY id ASC LIMIT ?", (tid, cap))
    audit_events = [{**dict(r), "detail": mask_text(str(r["detail"] or ""))} for r in audit_rows]
    return {
        "trace_id": tid,
        "runs": runs,
        "messages": messages,
        "tool_calls": tools,
        "reports": [dict(r) for r in report_rows],
        "audit_events": audit_events,
        "counts": {
            "runs": len(runs), "messages": len(messages), "tool_calls": len(tools),
            "reports": len(report_rows), "audit_events": len(audit_events),
        },
        "envelope_hashes_valid": verify_envelope_hashes(messages),
        "disclaimer": DISCLAIMER,
    }
