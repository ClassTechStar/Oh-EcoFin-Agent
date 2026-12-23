"""智能体域路由表（深度优化 §10.1 的 wire_agent）。

内容：反馈回流、成本看板、记忆归因、决策历史、SSE 重连重放、聊天与辩论主入口、
挂起提问的恢复、辩论指标与 checkpoint 续跑。纯函数——只依赖传入的 ctx / settings，返回一张路由表。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.api.routing import AGENT, RouteTable
from backend.config import Settings
from backend.data.calendar import now_cst
from backend.engine.events import TurnSourcesGuard, extract_evidence_ids
from backend.engine.prompts import DISCLAIMER, PROMPT_VERSION
from backend.engine.react import ChatTask
from backend.memory.attribution import AttributionStore
from backend.memory.reflections import history_block
from backend.memory.retrieval import (
    build_retrieval_context,
    normalize_retrieval_mode,
    validate_retrieval_top_k,
)
from backend.memory.summarize import (
    build_summary_prompt,
    estimate_tokens,
    fact_readback_verify,
    keep_recent,
    parse_summary_json,
    render_history,
    should_summarize,
)
from backend.security.logmask import mask_result_for_storage
from backend.trace import (
    AgentMessageStore,
    TraceValidationError,
    aggregate_trace,
    make_payload_ref,
    reset_trace_id,
    resolve_trace_id,
    set_trace_id,
)

if TYPE_CHECKING:
    from backend.app import AppContext

logger = logging.getLogger(__name__)

DEBATE_KEYWORDS = ("值得买", "能不能买", "研判", "分析一下", "怎么看", "多空",
                   "值得投资", "要不要买", "对比")
ADVISOR_KEYWORDS = ("测评", "风险等级", "投顾", "组合", "配置")


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)
    session_id: str = ""
    mode: str = Field("auto", description="auto|chat|debate|advisor")
    #: 逐步确认模式（方案 §6.1，默认关）：每轮工具结束后暂停，需显式点「继续」
    step_mode: bool = False
    #: 检索三模式（第二轮 §9.2）：留空沿用 settings.memory.retrieval_mode
    retrieval_mode: str | None = Field(None, max_length=20)
    retrieval_top_k: int | None = Field(None, ge=1, le=20)


class StepDecisionRequest(BaseModel):
    """逐步确认的决定：continue（继续下一轮）/ stop（停止并出阶段小结）。"""

    session_id: str = Field(..., min_length=1, max_length=64)
    action: str = Field("continue", pattern=r"^(continue|stop)$")


class ResumeRequest(BaseModel):
    session_id: str
    qid: str
    choice: str


def _load_debate_run(row: dict | None) -> dict | None:
    """回放 debate_runs 时附加解析后的指标；旧记录保持 None。"""
    if row is None:
        return None
    run = dict(row)
    raw = run.pop("debate_metrics_json", "")
    metrics: dict[str, Any] | None = None
    if raw:
        try:
            parsed = json.loads(raw)
            metrics = parsed if isinstance(parsed, dict) else None
        except (TypeError, json.JSONDecodeError):
            logger.warning("辩论指标 JSON 损坏 run=%s", run.get("id", ""))
    run["debate_metrics"] = metrics
    return run


def _extract_symbol(text: str) -> str:
    """从消息中提取 6 位股票代码。"""
    m = re.search(r"(?<!\d)\d{6}(?!\d)", text or "")
    return m.group(0) if m else ""


def _augment_attribution_result(result: dict, ctx: AppContext, symbol: str,
                                category: str) -> dict:
    """S3-T05：附加 accuracy=null（缺人工标注）、归因 null 率与 Lessons 指标。"""
    total = int(result.get("total") or 0)
    unattributed = int(result.get("unattributed") or 0)
    null_rate = round(unattributed / total, 6) if total else None
    try:
        from backend.memory.lessons import LessonsStore

        lessons_stats = LessonsStore(ctx.db).stats(symbol=symbol, scenario=category)
    except Exception:
        lessons_stats = {"total": 0, "validated": 0, "readable": 0,
                         "hit_rate": None, "unavailable": True}
    result.update({
        "accuracy": None, "accuracy_sample_count": 0,
        "accuracy_status": "unavailable_without_human_labels",
        "accuracy_note": "尚无人工标注的归因正确性样本，accuracy 为 null（不是 0）。",
        "null_count": unattributed, "null_rate": null_rate,
        "null_rate_curve": [{"scenario": category or "ALL", "total": total,
                             "null_count": unattributed, "null_rate": null_rate,
                             "accuracy": None}],
        "lessons": lessons_stats,
        "thresholds": {"lessons_consistency": 0.6, "lessons_min_samples": 3,
                       "source": "backend/memory/lessons.py DEFAULT_* 常量（eval 标定入口）"},
        "disclaimer": "归因仅用于复盘教学，不代表投资建议；样本量与收益均值"
                      "不构成未来表现或准确率保证。",
    })
    return result


def register_research_job_routes(router: APIRouter, ctx: AppContext, *,
                                 sse_headers=None) -> None:
    """研究作业模型（S4-T05/T06）：后台任务 + SSE 事件 + 取消 + 账本。"""

    def _job_manager():
        manager = getattr(ctx, "job_manager", None)
        if manager is None:
            from backend.engine.research_jobs import ResearchJobManager

            manager = ResearchJobManager(ctx.db)
            ctx.job_manager = manager
        if ctx.react is not None:
            manager.bind_engine(ctx.react)
        return manager

    headers = sse_headers or (lambda: {"X-Accel-Buffering": "no",
                                       "Cache-Control": "no-store",
                                       "Connection": "keep-alive"})

    @router.post("/api/researchjobs")
    async def create_research_job(req: dict = Body(default={})):
        question = str((req or {}).get("question") or "").strip()
        if not question:
            raise HTTPException(422, "question 不能为空")
        if ctx.react is None:
            raise HTTPException(503, "智能体引擎未就绪")
        manager = _job_manager()
        job = manager.create_job(
            ctx.react, question, mode=str((req or {}).get("mode") or "chat"),
            session_id=str((req or {}).get("session_id") or ""))
        return {"ok": True, "job_id": job.job_id, "status": job.status,
                "events_url": f"/api/researchjobs/{job.job_id}/events"}

    @router.get("/api/researchjobs/{job_id}/events")
    async def research_job_events(job_id: str):
        manager = _job_manager()
        job = manager.get(job_id)
        if job is None:
            raise HTTPException(404, detail={
                "code": "JOB_NOT_FOUND", "message": f"作业不存在: {job_id}"})

        async def gen():
            index = 0
            while True:
                while index < len(job.events):
                    item = job.events[index]
                    index += 1
                    yield (f"id: {item.get('seq', index)}\n"
                           f"event: {item.get('type', 'message')}\n"
                           f"data: {json.dumps(item, ensure_ascii=False)}\n\n")
                if job.status in ("completed", "failed", "cancelled"):
                    break
                queue = job.subscribe()
                try:
                    await asyncio.wait_for(queue.get(), timeout=5)
                except TimeoutError:
                    yield ": ping\n\n"
                finally:
                    job.unsubscribe(queue)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers=headers())

    @router.delete("/api/researchjobs/{job_id}")
    async def cancel_research_job(job_id: str):
        manager = _job_manager()
        job = manager.cancel(job_id)
        if job is None:
            raise HTTPException(404, detail={
                "code": "JOB_NOT_FOUND", "message": f"作业不存在: {job_id}"})
        return {"ok": True, "job_id": job.job_id, "status": job.status}


def register_calendar_routes(router: APIRouter, ctx: AppContext) -> None:
    """结算日历（方案 §8）：按月 T+N 到期决策 + 到期前一日提醒。

    独立于 wire_agent 之外注册，避免继续抬升 wire_agent 的复杂度（复杂度棘轮只缩不涨）。
    必须在 /api/decisions/{symbol} 之前调用，否则 /api/decisions/calendar 会被路径参数匹配。
    """

    @router.get("/api/decisions/calendar")
    async def decisions_calendar(year: int = Query(0, ge=0, le=9999),
                                 month: int = Query(0, ge=0, le=12)):
        """结算日历：格 = 交易日；到期未结算 = 待办，已结算按盈亏色。"""
        from backend.memory.settlement import build_month, due_reminders

        today = now_cst().date()
        target_year = year or today.year
        target_month = month or today.month
        if not (2000 <= target_year <= 2100 and 1 <= target_month <= 12):
            raise HTTPException(status_code=400, detail={
                "code": "invalid_month", "message": "year/month 非法",
                "hint": "示例：/api/decisions/calendar?year=2026&month=12"})
        decisions = await asyncio.to_thread(ctx.decisions.for_calendar)
        is_trade = ctx.calendar.is_trade_date
        payload = build_month(decisions, is_trade, target_year, target_month, today)
        payload["reminders"] = due_reminders(decisions, is_trade, today)
        payload["disclaimer"] = DISCLAIMER
        return payload


def register_chat_control_routes(router: APIRouter, ctx: AppContext,
                                 settings: Settings) -> None:
    """逐步确认与成本预览（方案 §6.1 / §6.2），独立模块级注册以控制 wire_agent 复杂度。"""

    @router.post("/api/chat/step")
    async def chat_step(req: StepDecisionRequest):
        """逐步确认：continue 继续下一轮；stop 停止并出阶段小结。"""
        decided = ctx.hub.get(req.session_id).decide_step(req.action)
        if not decided:
            raise HTTPException(409, detail={
                "code": "no_step_pending",
                "message": "当前没有等待确认的步骤",
                "hint": "逐步确认仅在 step_mode=true 且一轮工具执行结束后暂停"})
        return {"ok": True, "action": req.action}

    @router.get("/api/cost/preview")
    async def cost_preview(mode: str = Query("chat", max_length=20)):
        """成本预览：按历史均值给出「预计 N 轮 / ≈¥X」，今日用量与熔断上限同 CostView 同源。"""
        today = await ctx.adb.cost_today_cents()
        cap = int(settings.llm.daily_cost_cap_cny * 100)
        rows = ctx.db.query(
            "SELECT rounds, cost_cents FROM agent_runs WHERE rounds > 0"
            " ORDER BY started_at DESC LIMIT 50")
        if rows:
            rounds = round(sum(int(r.get("rounds") or 0) for r in rows) / len(rows))
            cents = round(sum(int(r.get("cost_cents") or 0) for r in rows) / len(rows))
        else:
            rounds, cents = 3, 5
        deep = mode in ("debate", "advisor")
        if deep:
            rounds = max(rounds, 5)
            cents = max(int(round(cents * 1.6)), cents + 5)
        return {
            "mode": mode,
            "estimated_rounds": max(1, rounds),
            "estimated_cents": max(0, cents),
            "estimated_cny": round(cents / 100, 3),
            "deep_mode": deep,
            "sample_runs": len(rows),
            "today_cents": today,
            "cap_cents": cap,
            "fuse_open": today >= cap,
            "disclaimer": DISCLAIMER,
        }


def _sse_headers() -> dict:
    return {"X-Accel-Buffering": "no", "Cache-Control": "no-store",
            "Connection": "keep-alive"}


def _persist_event(db, session_id: str):
    """SSE 事件落库函数（断线重连兜底）；独立成模块级以控制 wire_agent 复杂度/跨度。"""

    def fn(event_id: int, event: str, payload: dict):
        try:
            db.append_event(session_id, event_id, event,
                            mask_result_for_storage(payload))
        except Exception:
            logger.exception("事件落库失败")
    return fn


async def _maybe_summarize_history(ctx: AppContext, settings: Settings,
                                   history: list[dict]) -> list[dict]:
    """触发条件：tokens > 20k 或轮次 > 20 → 分层摘要（economy）+ 事实回读校验。"""
    msgs = [{"role": m["role"], "content": m["content"]} for m in history]
    total_chars = sum(len(str(m["content"])) for m in msgs)
    n_tokens = estimate_tokens("x" * total_chars)
    n_rounds = sum(1 for m in msgs if m["role"] == "user")
    if not should_summarize(n_tokens, n_rounds,
                            token_trigger=settings.memory.summarize_trigger_tokens,
                            round_trigger=settings.memory.summarize_trigger_rounds):
        return msgs
    try:
        conv_text, recent = keep_recent(msgs, settings.memory.keep_recent_rounds)
        if not conv_text:
            return recent
        summary_text = await ctx.gateway.simple(
            [{"role": "user", "content": build_summary_prompt(conv_text)}],
            "economy", role="summarize", max_tokens=800)
        summary = fact_readback_verify(parse_summary_json(summary_text), conv_text)
        return render_history(summary, recent)
    except Exception:
        logger.exception("分层摘要失败，降级原文")
        return msgs


def _resolve_http_trace_id(request: Request | None) -> str:
    header = request.headers.get("x-trace-id") if request is not None else None
    try:
        return resolve_trace_id(header, policy="reject")
    except TraceValidationError as e:
        raise HTTPException(status_code=400, detail={
            "code": e.code, "message": str(e),
            "hint": "X-Trace-ID 可留空自动生成，或传 8–64 位字母/数字/下划线/短横线"}) from e


def _create_trace_task(coro, trace_id: str) -> asyncio.Task:
    token = set_trace_id(trace_id)
    try:
        return asyncio.create_task(coro)
    finally:
        reset_trace_id(token)


def _record_user_prompt_envelope(ctx: AppContext, trace_id: str, message: str) -> None:
    try:
        AgentMessageStore(ctx.db).append(
            trace_id=trace_id, sender="user", recipient="orchestrator",
            msg_type="request", payload_ref=make_payload_ref("prompt", message))
    except Exception:
        logger.warning("用户请求 ACP 信封落库失败（忽略）", exc_info=True)


def _record_final_turn_envelope(ctx: AppContext, trace_id: str, result: dict) -> None:
    """非 ReAct 路径（如辩论）补充终局结果信封；ReAct 已在引擎内写 run:// 信封。"""
    if not isinstance(result, dict) or result.get("run_id"):
        return
    ref = result.get("debate_run_id") or "done"
    try:
        AgentMessageStore(ctx.db).append(
            trace_id=trace_id, sender="orchestrator", recipient="user",
            msg_type="result", payload_ref=f"turn:{str(ref)[:80]}")
    except Exception:
        logger.warning("终局 ACP 信封落库失败（忽略）", exc_info=True)


def _trace_export_payload(ctx: AppContext, trace_id: str) -> dict:
    try:
        data = aggregate_trace(ctx.db, trace_id, limit=200)
    except TraceValidationError as e:
        raise HTTPException(status_code=400, detail={"code": e.code, "message": str(e)}) from e
    if sum(v for k, v in data["counts"].items() if k != "audit_events") == 0 and not data["audit_events"]:
        raise HTTPException(status_code=404, detail={
            "code": "trace_not_found", "message": f"trace_id 不存在: {trace_id}"})
    return data


def _validated_retrieval_params(req: ChatRequest, settings: Settings) -> tuple[str, int]:
    try:
        retrieval_mode = normalize_retrieval_mode(
            req.retrieval_mode or settings.memory.retrieval_mode)
        retrieval_top_k = validate_retrieval_top_k(
            req.retrieval_top_k if req.retrieval_top_k is not None
            else settings.memory.retrieval_top_k)
    except ValueError as e:
        raise HTTPException(status_code=400, detail={
            "code": "invalid_retrieval_config", "message": str(e),
            "hint": "retrieval_mode 可选 none/full_history/lexical_rag（别名 lexical），"
                    "retrieval_top_k 为 1–20 整数"}) from e
    return retrieval_mode, retrieval_top_k


async def _build_chat_memory_block(ctx: AppContext, req: ChatRequest, settings: Settings,
                                   *, mode: str, session_id: str) -> str:
    """按检索模式生成记忆注入块：权威档案走 ReAct context，辩论保留同标的已验证教训块。"""
    retrieval_mode, retrieval_top_k = _validated_retrieval_params(req, settings)
    if mode == "debate":
        symbol = _extract_symbol(req.message)
        if not symbol or retrieval_mode == "none":
            return ""
        limit = 10 if retrieval_mode == "full_history" else retrieval_top_k
        # 传 DecisionStore 而非 history 列表：仅注入同标的、已验证的 Lessons 教训
        return history_block(ctx.decisions, symbol, limit=limit)
    retrieval_ctx = await asyncio.to_thread(
        build_retrieval_context, req.message, mode=retrieval_mode,
        top_k=retrieval_top_k, db=ctx.db, session_id=session_id, settings=settings)
    return retrieval_ctx["context_text"]


def wire_agent(ctx: AppContext, settings: Settings) -> RouteTable:
    """装配智能体域：不碰全局，只读取传入的依赖并返回路由表。"""
    router = APIRouter()

    # ---------- L1 反馈回流（👍/👎 → feedback 表 → 每周 digest） ----------

    @router.post("/api/feedback")
    async def submit_feedback(req: dict = Body(default={})):
        """会话级反馈：done 后一枚 👍/👎 + 可选文字；prompt_version 由服务端盖章。"""
        rating = str((req or {}).get("rating") or "")
        if rating not in ("up", "down"):
            raise HTTPException(422, "rating 必须是 up 或 down")
        comment = str((req or {}).get("comment") or "")[:500]
        ctx.db.execute(
            "INSERT INTO feedback(session_id, run_id, rating, comment,"
            " prompt_version, created_at) VALUES(?,?,?,?,?,?)",
            (str((req or {}).get("session_id") or ""),
             str((req or {}).get("run_id") or ""),
             rating, comment, PROMPT_VERSION,
             now_cst().strftime("%Y-%m-%d %H:%M:%S")))
        return {"ok": True}

    @router.get("/api/feedback/summary")
    async def feedback_summary():
        """反馈汇总（按 prompt 版本分桶——L3 A/B 的数据面）。"""
        rows = ctx.db.query(
            "SELECT prompt_version, rating, COUNT(*) AS c FROM feedback"
            " GROUP BY prompt_version, rating ORDER BY prompt_version")
        recent = ctx.db.query(
            "SELECT session_id, rating, comment, prompt_version, created_at"
            " FROM feedback ORDER BY created_at DESC, id DESC LIMIT 20")
        return {"buckets": [dict(r) for r in rows],
                "recent": [dict(r) for r in recent],
                "disclaimer": DISCLAIMER}

    @router.get("/api/cost/summary")
    async def cost_summary():
        today = await ctx.adb.cost_today_cents()
        cap = int(settings.llm.daily_cost_cap_cny * 100)
        return {"today_cents": today, "cap_cents": cap,
                "fuse_open": today >= cap,
                "by_model": ctx.db.export_cost_breakdown(),
                "disclaimer": DISCLAIMER}

    @router.get("/api/memory/attribution_stats")
    async def memory_attribution_stats(
        symbol: str = Query("", max_length=32),
        category: str = Query("", max_length=32),
        status: str = Query("", max_length=32),
        verdict: str = Query("", max_length=40),
        decision_id: int | None = Query(None, ge=1),
        debate_run_id: str = Query("", max_length=120),
        agent_run_id: str = Query("", max_length=120),
        run_id: str = Query("", max_length=120),
        horizon_days: int | None = Query(None, ge=1, le=1000),
        start: str = Query("", max_length=20),
        end: str = Query("", max_length=20),
        from_: str = Query("", alias="from", max_length=20),
        to: str = Query("", max_length=20),
        date_from: str = Query("", max_length=20),
        date_to: str = Query("", max_length=20),
        created_from: str = Query("", max_length=32),
        created_to: str = Query("", max_length=32),
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ):
        """T+N 归因聚合与明细；accuracy 仅在存在人工核对样本时计算。"""
        filters = {
            "symbol": symbol, "category": category, "status": status,
            "verdict": verdict, "decision_id": decision_id,
            "debate_run_id": debate_run_id,
            "agent_run_id": agent_run_id, "run_id": run_id,
            "horizon_days": horizon_days, "start": start, "end": end,
            "from": from_, "to": to,
            "date_from": date_from, "date_to": date_to,
            "created_from": created_from, "created_to": created_to,
            "limit": limit, "offset": offset,
        }
        try:
            result = await asyncio.to_thread(
                AttributionStore(ctx.db).stats, filters)
        except ValueError as e:
            raise HTTPException(status_code=400, detail={
                "code": "INVALID_ATTRIBUTION_FILTER",
                "message": str(e),
                "hint": "请检查 symbol/category/status/日期等过滤参数；"
                        "category 仅支持 DATA_STALE/DEBATE_BIAS/FORMULA_MISFIT/UNKNOWN。",
            }) from e
        return _augment_attribution_result(result, ctx, symbol, category)

    register_calendar_routes(router, ctx)  # 必须在 /api/decisions/{symbol} 之前注册

    @router.get("/api/decisions/{symbol}")
    async def decision_history(symbol: str):
        return {"decisions": ctx.decisions.history_for(symbol.zfill(6)),
                "disclaimer": DISCLAIMER}

    # ---------- 会话切换：SSE 断线重连重放 ----------

    @router.get("/api/chat/stream")
    async def chat_stream(request: Request, sid: str = Query(...),
                          last_event_id: int = 0, replay_only: bool = False):
        """断线重连重放：Last-Event-ID 之后全部重放，随后实时尾部（长连）。

        replay_only=true 仅回放历史（会话切换加载历史消息），回放完即返回。
        """
        stream = ctx.hub.get(sid)
        if last_event_id == 0:
            try:
                last_event_id = int(request.headers.get("Last-Event-ID", "0"))
            except ValueError:
                last_event_id = 0
        db_rows = await ctx.adb.load_events_after(sid, last_event_id)

        async def gen():
            for ev in stream.replay_from(last_event_id, db_rows):
                yield ev.sse_format()
            if replay_only:
                yield stream.publish("ping", {}).sse_format()  # 终止哨兵
                return
            q = stream.subscribe()
            idle = 0
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        ev = await asyncio.wait_for(
                            q.get(), timeout=settings.server.sse_heartbeat_seconds)
                        yield ev.sse_format()
                        idle = 0
                    except TimeoutError:
                        idle += 1
                        yield stream.publish("ping", {}).sse_format()
                        if idle > 20:  # ~5 分钟无活动主动断开（客户端可再重连）
                            break
            finally:
                stream.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers=_sse_headers())

    # ---------- 主入口：POST /api/chat → SSE v2 ----------

    @router.post("/api/chat")
    async def chat(req: ChatRequest, request: Request = None):
        trace_id = _resolve_http_trace_id(request)
        sid = req.session_id or uuid.uuid4().hex[:16]
        session = ctx.sessions.get(sid)
        if session is None:
            ctx.sessions.create("")
        ctx.sessions.rename(sid, req.message[:12])

        stream = ctx.hub.get(sid)
        stream.persist_fn = _persist_event(ctx.db, sid)

        mode = req.mode
        if mode == "auto":
            if any(k in req.message for k in DEBATE_KEYWORDS):
                mode = "debate"
            elif any(k in req.message for k in ADVISOR_KEYWORDS):
                mode = "advisor"
            else:
                mode = "chat"

        history = ctx.sessions.messages(sid)[-40:]
        history_block_text = await _build_chat_memory_block(
            ctx, req, settings, mode=mode, session_id=sid)

        rendered = await _maybe_summarize_history(ctx, settings, history)

        # L2 进化注入：上次同类任务的过程教训（self_critique）
        last_critique = ""
        if settings.agent.self_critique_enabled:
            try:
                last_critique = ctx.run_store.latest_self_critique(sid, mode)
            except Exception:
                logger.exception("self_critique 检索失败（忽略）")

        task = ChatTask(session_id=sid, user_message=req.message,
                        history=rendered, history_block=history_block_text,
                        mode=mode, last_self_critique=last_critique,
                        step_mode=bool(req.step_mode), trace_id=trace_id)
        ctx.sessions.insert_message(sid, "user", req.message)
        _record_user_prompt_envelope(ctx, trace_id, req.message)

        async def gen():
            q = stream.subscribe()
            guard = TurnSourcesGuard(stream)
            runner: asyncio.Task | None = None
            assistant_saved = False
            try:
                if mode == "debate":
                    symbol = _extract_symbol(req.message)
                    runner = _create_trace_task(
                        _run_debate_guarded(sid, symbol, req.message, stream,
                                            history_block=history_block_text), trace_id)
                else:
                    runner = _create_trace_task(ctx.react.run(task, stream), trace_id)
                done_seen = False
                while not done_seen:
                    try:
                        ev = await asyncio.wait_for(
                            q.get(), timeout=settings.server.sse_heartbeat_seconds)
                    except TimeoutError:
                        yield stream.publish("ping", {}).sse_format()
                        continue
                    for out_ev in guard.before_event(ev):
                        yield out_ev.sse_format()
                    # M6：只有 done 是终态；error 是过程告警（guard 保证 done 前 sources 恰一次）
                    if ev.event == "done":
                        done_seen = True
                if runner is not None:
                    try:
                        result = await runner
                        ctx.sessions.insert_message(
                            sid, "assistant",
                            json.dumps(result, ensure_ascii=False, default=str)[:8000])
                        assistant_saved = True
                        _record_final_turn_envelope(ctx, trace_id, result)
                    except Exception:
                        logger.exception("引擎任务异常")
            finally:
                stream.unsubscribe(q)
                if runner and not runner.done():
                    runner.cancel()
                if not assistant_saved:
                    pass  # done 事件已含结果，消息落库尽力而为

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={**_sse_headers(), "X-Trace-ID": trace_id})

    async def _run_debate_guarded(sid: str, symbol: str, question: str, stream,
                                  history_block: str = ""):
        try:
            return await _run_debate(sid, symbol, question, stream,
                                     history_block=history_block)
        except Exception as e:
            logger.exception("辩论运行异常")
            stream.publish("error", {
                "code": "DEBATE_ERROR", "message": str(e), "recoverable": False})
            stream.publish("done", {
                "terminal": True, "stop_reason": "debate_error",
                "mode": "debate", "rounds": 0,
                "tool_stats": {"calls": 0}, "error": str(e),
                "disclaimer": DISCLAIMER,
            })
            return {"error": str(e)}

    async def _run_debate(sid: str, symbol: str, question: str, stream,
                          resume_datapack: str | None = None,
                          history_block: str = ""):
        result = await ctx.debate.run(sid, [symbol] if symbol else ["000001"],
                                      question, stream,
                                      resume_datapack=resume_datapack,
                                      history_block=history_block)
        # 六段原文 + context_id + DataPack checkpoint 落库（报告 5.9 debate_runs；
        # checkpoint 供 Step 2/3 失败后续跑，不重复最贵的分析师取数）
        transcript = result.get("transcript")
        if transcript:
            try:
                from backend.engine.committee import persist_audit

                result["debate_run_id"] = persist_audit(
                    ctx.db, transcript, symbol=symbol or "000001",
                    verdict=str(result.get("report", {}).get("verdict", "neutral")),
                    status="review" if result.get("verification_required") else "ok",
                    datapack=str(result.get("datapack") or ""))
                ctx.db.execute(
                    "UPDATE debate_runs SET debate_metrics_json=? WHERE id=?",
                    (json.dumps(result.get("debate_metrics") or {},
                                ensure_ascii=False, sort_keys=True, default=str),
                     result["debate_run_id"]))
            except Exception:
                logger.exception("辩论审计落库失败")
        stream.publish("message_delta", {"text": json.dumps(
            {"type": "report", "report": result["report"],
             "debate": {k: v for k, v in result["debate"].items()},
             "debate_metrics": result.get("debate_metrics"),
             "datapack": result["datapack"][:2000]},
            ensure_ascii=False, default=str)})
        report = result.get("report", {})
        if report and symbol:
            try:
                ctx.decisions.save_decision(
                    symbol, report.get("verdict", "neutral"),
                    report.get("thesis_digest", ""),
                    {"datapack": result["datapack"], "question": question,
                     "raw_tool_results": result["raw_tool_results"][:20]},
                    report.get("meta", {}).get("data_as_of", ""), horizon_days=5)
            except Exception:
                logger.exception("决策落库失败")
        stream.publish("done", {
            "terminal": True, "stop_reason": "debate_answer",
            "usage": {"calls": 1},
            "cost_breakdown": {"note": "分模型聚合见 /api/cost/summary"},
            "rounds": result["debate"].get("rounds", 0) + 1,
            "tool_stats": {"calls": len(result["raw_tool_results"])},
            "mode": "debate",
            "evidence_ids": extract_evidence_ids(result.get("raw_tool_results")),
            "citations": report.get("citations"),
            "debate_run_id": result.get("debate_run_id", ""),
            "debate_metrics": result.get("debate_metrics"),
            "needs_extra_round": result["debate"].get("needs_extra_round", False),
            "confidence_penalty": result["debate"].get("confidence_penalty", 0.0),
            "verification_note": result["debate"].get("verification_note", ""),
            "disclaimer": DISCLAIMER,
        })
        return {"report": report, "debate": result["debate"],
                "debate_metrics": result.get("debate_metrics"),
                "needs_extra_round": result.get("needs_extra_round", False),
                "confidence_penalty": result.get("confidence_penalty", 0.0),
                "verification_note": result.get("verification_note", ""),
                "verification_required": result.get("verification_required", False),
                "debate_run_id": result.get("debate_run_id", "")}

    # ---------- resume ----------

    @router.post("/api/chat/resume")
    async def resume(req: ResumeRequest):
        ok = await ctx.ask_manager.resume(req.session_id, req.qid, req.choice)
        if not ok:
            raise HTTPException(404, "无匹配的挂起提问（可能已超时）")
        return {"ok": True}

    register_chat_control_routes(router, ctx, settings)  # 逐步确认 + 成本预览（§6.1/§6.2）

    # ---------- 辩论质量指标与 checkpoint 续跑 ----------

    @router.get("/api/debate/{run_id}")
    async def debate_detail(run_id: str):
        from backend.engine.committee import load_audit

        audit = await asyncio.to_thread(load_audit, ctx.db, run_id)
        if audit is None:
            raise HTTPException(status_code=404, detail={
                "code": "DEBATE_RUN_NOT_FOUND", "message": f"debate_run 不存在: {run_id}",
                "hint": "请确认 run_id；旧记录若没有指标，debate_metrics 返回 null。"})
        run = _load_debate_run(audit.get("run"))
        return {"run": run, "sections": audit.get("sections", []),
                "debate_metrics": (run or {}).get("debate_metrics"),
                "disclaimer": DISCLAIMER}

    @router.post("/api/debate/{run_id}/resume")
    async def debate_resume(run_id: str, req: dict = Body(default={})):
        """从 debate_runs.datapack checkpoint 续跑辩论（Step 2/3 失败后的重试入口）。

        不重复分析师取数（最贵链路）；原始工具结果不可再得，续跑结果标注 resumed=True。
        """
        from backend.engine.committee import load_audit

        row = load_audit(ctx.db, run_id)
        if row is None:
            raise HTTPException(404, f"debate_run 不存在: {run_id}")
        row["run"] = _load_debate_run(row.get("run"))
        datapack = str(row["run"].get("datapack") or "").strip()
        if not datapack:
            raise HTTPException(409, "该辩论无 DataPack checkpoint（旧版本落库），请全链重跑")
        symbol = str(row["run"].get("symbol") or "000001")
        question = str((req or {}).get("question") or f"{symbol} 综合研判（checkpoint 续跑）")
        sid = str((req or {}).get("session_id") or uuid.uuid4().hex[:16])
        stream = ctx.hub.get(sid)
        stream.persist_fn = _persist_event(ctx.db, sid)
        result = await _run_debate(sid, symbol, question, stream,
                                   resume_datapack=datapack,
                                   history_block=history_block(ctx.decisions, symbol))
        if "error" in result:
            raise HTTPException(502, result["error"])
        return {"ok": True, "resumed": True, "session_id": sid,
                "debate_run_id": result.get("debate_run_id"),
                "report": result.get("report"),
                "debate": result.get("debate"),
                "debate_metrics": result.get("debate_metrics"),
                "needs_extra_round": result.get("needs_extra_round", False),
                "confidence_penalty": result.get("confidence_penalty", 0.0),
                "verification_note": result.get("verification_note", ""),
                "verification_required": result.get("verification_required")}

    @router.get("/api/traces/{trace_id}")
    async def trace_export(trace_id: str):
        """只读按 trace 聚合导出运行/信封/工具/报告记录（限 200 条，脱敏）。"""
        return await asyncio.to_thread(_trace_export_payload, ctx, trace_id)

    register_research_job_routes(router, ctx)

    return RouteTable("agent", router, stage=AGENT)
