"""审计契约（M7）。"""

from __future__ import annotations


class AuditError(ValueError):
    def __init__(self, message: str, *, code: str = "audit_error",
                 hint: str = ""):
        super().__init__(message)
        self.code = code
        self.hint = hint


def audit_metadata_with_trace(trace_id: str, base: dict | None = None) -> dict:
    """审计元数据附加本轮 trace_id（第二轮 §10）。"""
    meta = dict(base or {})
    meta["trace_id"] = str(trace_id or "")
    return meta


def persist_audit_with_trace(store, audit: dict, spec: dict, evidence: list[dict],
                             claims: list[dict], events: list[dict],
                             report_id: str) -> dict:
    """为 audit 结果附加 trace_id/metadata 并落库（使 audit_report 函数保持基线跨度内）。"""
    from backend.trace import current_trace_id

    trace_id = str(spec.get("trace_id") or current_trace_id() or "")
    audit["trace_id"] = trace_id
    audit["metadata"] = audit_metadata_with_trace(trace_id)
    store.replace(report_id, evidence, claims, events, trace_id=trace_id)
    return audit
