"""投顾测评编排（方案 §6.1/§6.2/§6.5）：意愿分 → 校准意愿带 → 容量分 → 护栏与模板。

安全与持久化边界：
- 默认 `persist=False` 的评估是**纯预览不落库**（供前端 input 边填边算调用）；
- 只有显式 `persist=True`（用户点击保存）才写入 `advisor_profiles` 单例行；
- 旧版 `answers`（q1–q5 含应急题）请求保持原 `score/level/profile` 字段语义兼容，
  同时返回新的校准意愿带、容量与护栏建议字段。
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

from backend.quant.capacity import (
    CAPACITY_FIELDS,
    RISK_TEMPLATES,
    adjust_for_capacity,
    assess_capacity,
    calibrated_willingness_band,
    emergency_months_from_choice,
    load_risk_bands,
    recommended_level_for,
    template_for_level,
)
from backend.quant.compliance import EQUITY_CAPS
from backend.tools.advisor import (
    RISK_QUESTIONS,
    WILLINGNESS_QUESTIONS,
    profile_for_level,
    score_answer,
    score_answers,
    score_willingness_answers,
)

LEGACY_QIDS = {q["qid"] for q in RISK_QUESTIONS}
PROFILE_KEY = "latest"


def _now_text() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def public_questions(questions: list[dict]) -> list[dict]:
    return [{"qid": q["qid"], "dimension": q["dimension"], "question": q["question"],
             "options": [o["text"] for o in q["options"]]} for q in questions]


def question_bank_payload() -> dict:
    """GET /api/risk-questions 响应：保留旧 questions，同时给出新意愿题与容量字段。"""
    return {
        "questions": public_questions(RISK_QUESTIONS),  # 旧契约不变
        "willingness_questions": public_questions(WILLINGNESS_QUESTIONS),
        "capacity_fields": list(CAPACITY_FIELDS),
        "risk_templates": {k: dict(v) for k, v in RISK_TEMPLATES.items() if k != "R1"},
        "equity_caps": EQUITY_CAPS,
        "methodology_note": "应急资金已移出意愿分；新链路使用 5 道纯意愿题 + 4 项财务容量输入。",
    }


def save_advisor_profile(db, payload: dict) -> None:
    db.execute(
        "INSERT OR REPLACE INTO advisor_profiles(profile_key, payload_json, updated_at)"
        " VALUES(?,?,?)",
        (PROFILE_KEY, json.dumps(payload, ensure_ascii=False), _now_text()),
    )


def load_saved_profile(db) -> dict | None:
    row = db.query_one("SELECT payload_json, updated_at FROM advisor_profiles WHERE profile_key=?",
                       (PROFILE_KEY,))
    if not row:
        return None
    return {"saved_at": row["updated_at"], "assessment": json.loads(row["payload_json"])}


def _legacy_scores(answers: list[dict]) -> tuple[int, str]:
    qids = [str(a.get("qid", "")) for a in answers]
    if len(set(qids)) != len(qids):
        raise ValueError("答案存在重复题目")
    missing = LEGACY_QIDS - set(qids)
    if missing:
        raise ValueError(f"缺少题目答案: {sorted(missing)}")
    return score_answers(answers)


def _legacy_willingness_score(answers: list[dict]) -> float:
    by_qid = {a["qid"]: str(a["choice"]) for a in answers}
    subtotal = sum(score_answer(q, by_qid[q["qid"]]) for q in RISK_QUESTIONS[:4])
    return round(subtotal / 4.0 * 5.0, 4)


def _capacity_inputs(cap: dict, emergency_months, monthly_income, monthly_expense,
                     planned_investment) -> dict:
    raw = {"emergency_months": emergency_months, "monthly_income": monthly_income,
           "monthly_expense": monthly_expense, "planned_investment": planned_investment}
    normalized = (cap.get("normalized_inputs") or {})
    if cap["status"] == "ok":
        raw["emergency_months"] = normalized["emergency_months"]
    return raw


def run_capacity_assessment(db=None, *, answers: list[dict] | None = None,
                            willingness_answers: list[dict] | None = None,
                            emergency_months: float | None = None,
                            monthly_income: float | None = None,
                            monthly_expense: float | None = None,
                            planned_investment: float | None = None,
                            emergency_days: float = 0.0, persist: bool = False,
                            disclaimer: str = "") -> dict:
    """同步核心（API 用 asyncio.to_thread 调用）；persist=True 时才写库。"""
    if willingness_answers is not None:
        w_score = float(score_willingness_answers(willingness_answers))
        w_source = "5_willingness_questions"
        legacy_total, legacy_level = (_legacy_scores(answers) if answers else (None, None))
        em_months = emergency_months
    else:
        if not answers:
            raise ValueError("请提供旧版 answers 或新版 willingness_answers")
        legacy_total, legacy_level = _legacy_scores(answers)
        w_score = _legacy_willingness_score(answers)
        w_source = "legacy_q1_q4_normalized"
        q5 = next(a["choice"] for a in answers if a["qid"] == "q5")
        em_months = (emergency_months if emergency_months is not None
                     else emergency_months_from_choice(str(q5)))

    cap = assess_capacity(
        emergency_months=em_months, monthly_income=monthly_income,
        monthly_expense=monthly_expense, planned_investment=planned_investment,
        emergency_days=emergency_days,
    )
    wb = calibrated_willingness_band(w_score)
    adj = adjust_for_capacity(wb["willingness_band"], cap)
    rec_level = recommended_level_for(adj["adjusted_willingness"], cap["capacity_band"])
    use_new_top = willingness_answers is not None and legacy_total is None
    top_level = rec_level if use_new_top else str(legacy_level)
    profile = profile_for_level(top_level)
    bands_meta = load_risk_bands()
    result = {
        "ok": True, "persisted": False,
        "score": w_score if use_new_top else legacy_total,
        "level": top_level, "profile": profile,
        "legacy_score": legacy_total, "legacy_level": legacy_level,
        "equity_cap": EQUITY_CAPS[top_level], "single_cap": profile["single_cap"],
        "recommended_level": rec_level, "recommended_profile": profile_for_level(rec_level),
        "willingness_score": w_score, "willingness_source": w_source,
        "willingness_band": wb["willingness_band"], "willingness_band_label": wb["band_label"],
        "capacity": cap, "capacity_score": cap["score"], "capacity_band": cap["capacity_band"],
        "capacity_guidance": cap["guidance"],
        "guardrail_applied": adj["rewritten"], "guardrail_reason": adj["reason"],
        "adjustment": adj, "template": template_for_level(rec_level),
        "capacity_inputs": _capacity_inputs(cap, em_months, monthly_income, monthly_expense,
                                            planned_investment),
        "calibration": {
            "methodology": bands_meta["methodology"], "seed": bands_meta["seed"],
            "n_samples": bands_meta["n_samples"], "target_split": bands_meta["target_split"],
            "cutoffs": bands_meta["cutoffs"], "achieved_shares": bands_meta["achieved_shares"],
            "legacy_mapping_shares": bands_meta["legacy_mapping_shares"],
            "concentration_summary": bands_meta["concentration_summary"],
            "distribution_notice": bands_meta["distribution_notice"],
            "discrete_tie_note": bands_meta["discrete_tie_note"],
        },
        "disclaimer": disclaimer,
    }
    if persist and db is not None:
        result["persisted"] = True  # 先置位再落盘，保证存储 JSON 与 HTTP 响应的 persisted 一致
        save_advisor_profile(db, result)
    return result


async def evaluate_advisor_request(ctx, req, disclaimer: str) -> dict:
    """异步入口（HTTP 层调用）；ValueError 交由 API 转成 HTTP 400。"""
    result = await asyncio.to_thread(
        run_capacity_assessment, ctx.db,
        answers=req.answers, willingness_answers=req.willingness_answers,
        emergency_months=req.emergency_months, monthly_income=req.monthly_income,
        monthly_expense=req.monthly_expense, planned_investment=req.planned_investment,
        emergency_days=req.emergency_days, persist=req.persist, disclaimer=disclaimer,
    )
    return result
