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


def _compliance_trace_events(scan: dict) -> list[dict]:
    return [{
        "level": "error", "gate": "RETURN_PROMISE",
        "detail": f"{v.get('location', '')}: {v.get('detail', '')}"[:280],
    } for v in scan.get("violations") or []]


def persist_audit_with_trace(store, audit: dict, spec: dict, evidence: list[dict],
                             claims: list[dict], events: list[dict],
                             report_id: str) -> dict:
    """为 audit 结果附加 trace_id/metadata 与收益表述扫描并落库（不改变 G1–G5 gates 定义）。"""
    from backend.audit.service import review_report_compliance, review_report_rating_terms
    from backend.trace import current_trace_id

    trace_id = str(spec.get("trace_id") or current_trace_id() or "")
    scan = review_report_compliance(spec)
    rterms = review_report_rating_terms(spec)
    audit["return_promise_scan"] = scan
    audit["rating_terms_scan"] = rterms
    audit["needs_human_review"] = (bool(scan["needs_human_review"]) or bool(rterms.get("hit_count"))
                                   or audit.get("status") != "passed")
    merged_events = list(events)
    if scan["hit_count"] > 0:
        audit["status"] = "blocked"
        merged_events = (merged_events + _compliance_trace_events(scan))[:500]
    if int(rterms.get("hit_count") or 0) > 0:
        audit["status"] = "blocked"
        rt_events = [{
            "level": "error", "gate": "RATING_TERMS",
            "detail": f"{v.get('location', '')}: 禁用评级词 {v.get('term', '')}"[:280],
        } for v in (rterms.get("violations") or [])[:50]]
        merged_events = (merged_events + rt_events)[:500]
    audit["trace_id"] = trace_id
    meta = audit_metadata_with_trace(trace_id, audit.get("metadata"))
    meta["compliance_return_promise"] = {
        "executed": True, "hit_count": scan["hit_count"],
        "needs_human_review": bool(scan["needs_human_review"]),
    }
    meta["compliance_rating_terms"] = {
        "enabled": bool(rterms.get("enabled")), "hit_count": int(rterms.get("hit_count") or 0),
    }
    audit["metadata"] = meta
    store.replace(report_id, evidence, claims, merged_events, trace_id=trace_id)
    return audit
