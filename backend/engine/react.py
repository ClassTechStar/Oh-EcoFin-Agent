"""ReAct 主循环 + 规划状态机（M6）。

一次 run 的生命周期：
planning → acting → observing → planning … → synthesizing → done
ask_user 挂起为 waiting_user；异常/预算耗尽 → failed。

关键纪律：
1. 一次 run 恰一个 `done` 终态事件；`error` 只做过程告警，不是终态；
2. 工具副作用分级（none/session/workspace/external），external/workspace 需
   用户消息中的明确意图才放行；被拦截的调用不执行、不自动重试；
3. 上下文两级压缩（工具结果 → 丢弃最老对话单元），仍超预算则确定性收尾；
4. 工具失败在 tool_call 事件、tool_stats 与 done 中均可见；
5. run 记录落 `agent_runs`，为 M7 证据/重跑提供 run_id。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field

from backend.engine.askuser import AskUserManager
from backend.engine.compactor import pack as compact_result
from backend.engine.context import (
    fit_context,
    fit_tagged_context,
    strip_internal_tags,
    tag_context_sources,
)
from backend.engine.events import SessionStream, SourcesTracker, build_sources_payload
from backend.engine.gateway import LLMGateway, RecoverableLLMError
from backend.engine.hooks import HookRegistry
from backend.engine.memory_layers import LayeredMemory
from backend.engine.prompts import DISCLAIMER, SYSTEM_PROMPT
from backend.engine.run_state import (
    TERMINAL_STATES,
    AgentRun,
    RunBudget,
    RunState,
)
from backend.engine.runs import RunStore
from backend.engine.tool_calls import ToolCallStore
from backend.memory.summarize import TOKENS_PER_CHAR, estimate_tokens
from backend.tools.registry import ToolRegistry
from backend.trace import (
    AgentMessageStore,
    current_trace_id,
    make_payload_ref,
    new_trace_id,
    trace_context,
)

logger = logging.getLogger(__name__)

MAX_ROUNDS = 12

# 挂起类工具：引擎不执行、不回填，转为 ask_user 事件挂起
ASK_TOOLS = {"ask_risk_question"}

#: 明确交易意图（避免“值得买吗”这类咨询误触发下单）
TRADE_INTENT = (
    "下单", "买入", "卖出", "委托", "加仓", "减仓", "清仓", "交易",
    "帮我买", "帮我卖", "买一点", "卖一点", "全部卖出", "全部买入",
)
#: 明确报告意图
REPORT_INTENT = (
    "生成报告", "出报告", "导出报告", "做一份报告", "做个报告", "做报告",
    "写报告", "报告导出", "生成一份报告", "生成个报告", "出一份报告",
)
#: 明确自由代码意图（避免“帮我算一下”这类泛化请求触发沙箱）
SANDBOX_INTENT = (
    "运行代码", "执行代码", "跑代码", "跑一段代码", "跑一下代码", "写代码",
    "代码计算", "用代码", "自定义代码", "自由代码", "沙箱", "python 代码",
    "python代码", "Python代码", "python 脚本", "Python脚本",
)


#: 逐步确认等待上限（秒）：超时按「停止并出阶段小结」收尾，不无限挂起
STEP_WAIT_TIMEOUT_SECONDS = 600


@dataclass
class ChatTask:
    session_id: str
    user_message: str
    history: list[dict] = field(default_factory=list)   # [{role, content}]
    history_block: str = ""                             # 决策记忆注入块
    mode: str = "chat"                                  # chat | debate | advisor
    last_self_critique: str = ""                        # 上次过程教训注入（L2 进化）
    #: 逐步确认模式（方案 §6.1，默认关）：每轮工具结束后暂停，等「继续 / 停止并出阶段小结」
    step_mode: bool = False
    #: 请求级 trace_id（第二轮 §10）：由 /api/chat 注入，贯穿 run/工具/消息/报告/审计
    trace_id: str = ""


@dataclass
class _TurnState:
    """单轮 ReAct 运行的状态载体：供规划 / 调模型 / 工具 / 收尾 handler 共享并单独单测。"""

    task: ChatTask
    stream: SessionStream
    run: AgentRun
    messages: list[dict]
    usage: dict
    tool_stats: dict
    charts_emitted: list[str]
    text_answer: str = ""
    last_text: str = ""
    last_context_tokens: int = 0
    evidence_ids: set[str] = field(default_factory=set)
    empty_rounds: int = 0
    total_rounds: int = 0
    #: 本轮工具摘要（逐步确认暂停卡展示：工具调用 + 取到的数字/来源摘要）
    round_tools: list[dict] = field(default_factory=list)
    #: 本轮证据来源收集器（第二轮 §9.3：done 前恰发一次 sources）
    sources_tracker: SourcesTracker | None = None


#: plan 事件生成（economy，1 次调用，≤3 步 ≤100 token）
PLAN_PROMPT = """为回答用户问题，列出你将执行的 1-3 个步骤。
只输出 JSON 数组（每步 ≤20 字中文），不要多余文字。例：["获取最新行情快照", "对比近120日走势"]

用户问题：{q}"""

#: self_critique（终局前 economy 自批评，≤200 token；对「过程」的反思）
SELF_CRITIQUE_PROMPT = """回顾本次任务调用的工具与最终回答，用 1-2 句话（≤80 字）回答：
哪些工具调用是浪费/重复的？哪个关键数据没取到？下次同类任务应如何改进？
只输出改进结论本身，不要客套。

本次过程：工具调用 {calls} 次（失败 {errors} 次，被拦截 {blocked} 次，缓存命中 {cached} 次）。
最终回答摘要：{answer}"""


def _parse_plan_steps(text: str, max_steps: int = 3) -> list[str]:
    """解析 plan JSON 数组；失败回退按行拆分。超长步截断，保底空列表。"""
    steps: list[str] = []
    m = re.search(r"\[[\s\S]*?\]", text or "")
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, list):
                steps = [str(s) for s in data if str(s).strip()]
        except json.JSONDecodeError:
            pass
    if not steps:
        steps = [line.strip(" -*0123456789.") for line in (text or "").splitlines()
                 if line.strip(" -*0123456789.")]
    return [s[:40] for s in steps[:max_steps] if s]


def _truncate_tool_text(text: str, token_limit: int) -> str:
    max_chars = max(200, int(token_limit / max(TOKENS_PER_CHAR, 0.01)))
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "…[工具结果已按预算截断]"


class ReActEngine:
    def __init__(self, gateway: LLMGateway, registry: ToolRegistry,
                 ask_manager: AskUserManager, *,
                 budget: RunBudget | None = None,
                 run_store: RunStore | None = None,
                 tool_store: ToolCallStore | None = None,
                 plan_enabled: bool = True,
                 self_critique_enabled: bool = True,
                 research_store=None,
                 on_round=None,
                 message_store=None,
                 hooks: HookRegistry | None = None):
        self.gw = gateway
        self.registry = registry
        self.ask_manager = ask_manager
        self.budget = budget or RunBudget(max_rounds=MAX_ROUNDS)
        self.run_store = run_store
        self.tool_store = tool_store
        self.plan_enabled = plan_enabled
        self.self_critique_enabled = self_critique_enabled
        self.research_store = research_store
        self.on_round = on_round
        self._last_report: dict | None = None
        self._run_sources: dict[str, SourcesTracker] = {}
        self.message_store = message_store
        self.hooks = hooks or HookRegistry()
        self.last_active_context: dict | None = None

    # ---------- 主循环 ----------

    async def run(self, task: ChatTask, stream: SessionStream) -> dict:
        """执行一次完整会话轮（在独立 trace_context 内运行，子任务/工具继承且不串号）。"""
        trace_id = task.trace_id or current_trace_id() or new_trace_id()
        with trace_context(trace_id):
            return await self._run_traced(task, stream, trace_id)

    async def _run_traced(self, task: ChatTask, stream: SessionStream,
                         trace_id: str) -> dict:
        """返回 done payload（同时发且只发一次 done 事件）。"""
        run = AgentRun.create(task.session_id, task.mode)
        run.trace_id = trace_id  # AgentRun 非 slots dataclass，供 RunStore.start 读取
        if self.run_store is not None:
            try:
                self.run_store.start(run)
            except Exception:
                logger.exception("agent_runs 起始记录失败")
        self._emit_state(run, stream, previous=None)

        # plan 事件：planning 阶段即输出"智能体打算做什么"（自主性可视化，答辩演示载体）
        if self.plan_enabled:
            await self._emit_plan(task, stream, run)

        state = _TurnState(
            task=task, stream=stream, run=run, messages=self._assemble(task),
            usage={"tokens_in": 0, "tokens_out": 0, "cost_cents": 0, "calls": 0},
            tool_stats={
                "calls": 0, "errors": 0, "blocked": 0, "truncated": 0,
                "cached": 0, "ms_total": 0, "tokens": 0,
            },
            charts_emitted=[],
        )
        tracker = SourcesTracker(run_id=run.run_id)
        state.sources_tracker = tracker
        self._run_sources[run.run_id] = tracker
        self._last_report: dict | None = None
        start_round = self._restore_research_session(state, task)

        try:
            for round_no in range(start_round, self.budget.max_rounds + 1):
                terminal = await self._planning_step(state, round_no)
                if terminal is not None:
                    return terminal
                resp, terminal = await self._call_model(state)
                if terminal is not None:
                    return terminal
                self._record_usage(state, resp)
                handled, terminal = await self._handle_ask(state, resp)
                if handled:
                    if terminal is not None:
                        return terminal
                    self._save_checkpoint(state, round_no + 1)
                    continue
                if resp.tool_calls:
                    terminal = await self._after_tool_round(state, resp, round_no)
                    if terminal is not None:
                        return terminal
                    continue
                await self._notify_round(state, round_no)
                return self._answer(state, resp)

            message = f"轮次上限({self.budget.max_rounds})，任务未完成"
            self._emit(stream, "error", {
                "code": "MAX_ROUNDS", "message": message, "recoverable": False})
            return self._finish(
                run, stream, state.usage, state.tool_stats, stop_reason="max_rounds",
                error=message, final_text=self._wrap_up(state.last_text),
                charts=state.charts_emitted, truncated=True,
                context_tokens=state.last_context_tokens)
        except Exception as e:
            logger.exception("ReAct 运行异常")
            self._emit(stream, "error", {
                "code": "INTERNAL", "message": f"引擎异常: {e}",
                "recoverable": False})
            return self._finish(
                run, stream, state.usage, state.tool_stats,
                stop_reason="internal_error", error=str(e),
                final_text=self._wrap_up(state.last_text),
                charts=state.charts_emitted, truncated=True,
                context_tokens=state.last_context_tokens)
        finally:
            self._run_sources.pop(run.run_id, None)
            if self.run_store is not None:
                critique = ""
                # L2 自我批评：仅自然作答（stop_reason=answer）的 run 产出过程教训
                if self.self_critique_enabled and run.stop_reason == "answer":
                    critique = await self._self_critique(
                        task, state.text_answer, state.tool_stats, run, stream)
                try:
                    self.run_store.finish(run, summary=run.summary,
                                          self_critique=critique)
                except Exception:
                    logger.exception("agent_runs 结束记录失败")
            if self.research_store is not None:
                try:
                    status = "completed" if run.stop_reason == "answer" else "interrupted"
                    self.research_store.set_status(task.session_id, status)
                except Exception:
                    logger.exception("研究会话状态落盘失败")
            await self._hook_run_end(run, task, state)

    # ---------- ReAct 状态机 handler ----------

    async def _planning_step(self, state: _TurnState, round_no: int) -> dict | None:
        """规划阶段：取消令牌 + 状态切换 + 上下文压缩/预算检查。"""
        run, stream = state.run, state.stream
        run.rounds = round_no
        if self.budget.cancelled:
            message = "任务已被用户取消"
            self._emit(stream, "error", {
                "code": "CANCELLED", "message": message, "recoverable": False})
            return self._finish(
                run, stream, state.usage, state.tool_stats,
                stop_reason="cancelled", error=message,
                final_text=self._wrap_up(state.last_text),
                charts=state.charts_emitted, truncated=True,
                context_tokens=state.last_context_tokens,
                evidence_stats=self._evidence_stats(state))
        if run.state != RunState.PLANNING:
            self._transition(run, RunState.PLANNING, stream)
        fit = fit_context(
            state.messages,
            context_tokens=self.budget.context_tokens,
            tool_result_tokens=self.budget.tool_result_tokens,
            keep_recent_messages=self.budget.keep_recent_messages,
        )
        state.last_context_tokens = fit.used_after
        if fit.compressed:
            self._emit(stream, "budget", {
                "run_id": run.run_id, "action": "compressed",
                "used_before": fit.used_before, "used_after": fit.used_after,
                "budget": self.budget.context_tokens,
                "tool_compressed": fit.tool_compressed,
                "dropped_units": fit.dropped_units,
            })
        state.messages = fit.messages
        if not fit.over_budget:
            return None
        message = "上下文预算已用尽，本次任务提前收尾"
        self._emit(stream, "budget", {
            "run_id": run.run_id, "action": "wrap_up",
            "used": fit.used_after, "budget": self.budget.context_tokens,
            "message": message,
        })
        self._emit(stream, "error", {
            "code": "CONTEXT_BUDGET", "message": message, "recoverable": False})
        return self._finish(
            run, stream, state.usage, state.tool_stats,
            stop_reason="context_budget", error=message,
            final_text=self._wrap_up(state.last_text),
            charts=state.charts_emitted, truncated=True,
            context_tokens=state.last_context_tokens)

    async def _call_model(self, state: _TurnState):
        """调用主模型；模型不可用/熔断等异常转为终态 payload。"""
        run, stream = state.run, state.stream
        self._record_active_context(state)
        try:
            resp = await self.gw.chat(
                strip_internal_tags(state.messages), tools=self.registry.schemas(),
                stream_cb=self._stream_cb(stream),
                session_id=state.task.session_id, role=f"react:{state.task.mode}",
            )
        except RecoverableLLMError as e:
            self._emit(stream, "error", {
                "code": "LLM_UNAVAILABLE", "message": str(e), "recoverable": True})
            return None, self._finish(
                run, stream, state.usage, state.tool_stats,
                stop_reason="llm_unavailable", error=str(e),
                final_text=state.last_text, charts=state.charts_emitted,
                context_tokens=state.last_context_tokens)
        except Exception as e:  # 成本熔断等不可恢复
            self._emit(stream, "error", {
                "code": type(e).__name__, "message": str(e), "recoverable": False})
            return None, self._finish(
                run, stream, state.usage, state.tool_stats,
                stop_reason="llm_error", error=str(e),
                final_text=state.last_text, charts=state.charts_emitted,
                context_tokens=state.last_context_tokens)
        return resp, None

    @staticmethod
    def _record_usage(state: _TurnState, resp) -> None:
        state.usage["tokens_in"] += resp.usage_in
        state.usage["tokens_out"] += resp.usage_out
        state.usage["cost_cents"] += resp.cost_cents
        state.usage["calls"] += 1
        state.last_text = resp.text or state.last_text

    async def _handle_ask(self, state: _TurnState, resp) -> tuple[bool, dict | None]:
        """观察阶段：挂起类工具转 ask_user 等待；返回 (是否拦截, 终态 payload)。"""
        ask = self._detect_ask(resp) if resp.tool_calls else None
        if not ask:
            return False, None
        run, stream, task = state.run, state.stream, state.task
        self._transition(run, RunState.WAITING_USER, stream)
        pa = await self.ask_manager.create(
            task.session_id, ask["question"], ask.get("options", []),
            ask.get("context"))
        self._emit(stream, "ask_user", {
            "qid": pa.qid, "question": pa.question,
            "options": pa.options, "context": pa.context})
        answer = await self.ask_manager.wait(pa)
        if answer.get("timeout"):
            message = "提问超时未作答"
            self._emit(stream, "error", {
                "code": "ASK_TIMEOUT", "message": message, "recoverable": True})
            return True, self._finish(
                run, stream, state.usage, state.tool_stats,
                stop_reason="ask_timeout", error=message,
                final_text=state.last_text, charts=state.charts_emitted,
                context_tokens=state.last_context_tokens)
        state.messages.append({
            "role": "user", "content": f"（用户点选）{answer['choice']}"})
        self._transition(run, RunState.PLANNING, stream)
        return True, None

    async def _act_and_observe(self, state: _TurnState, resp) -> None:
        """执行阶段：并行/串行派发工具并把观察结果写回对话；统计新增证据。"""
        run, stream = state.run, state.stream
        self._transition(run, RunState.ACTING, stream)
        before = len(state.messages)
        state.messages.append(self._assistant_tool_msg(resp))
        await self._dispatch_tools(
            resp, state.messages, state.task, stream, state.tool_stats,
            state.charts_emitted, run)
        self._transition(run, RunState.OBSERVING, stream)
        state.total_rounds += 1
        state.round_tools = self._round_tool_summary(resp, state.messages[before:])
        new_ids = self._evidence_from_messages(state.messages[before:])
        new_ids -= state.evidence_ids
        if new_ids:
            state.evidence_ids.update(new_ids)
            state.empty_rounds = 0
            if state.sources_tracker is not None:
                state.sources_tracker.register_ids(sorted(new_ids))
        else:
            state.empty_rounds += 1

    @staticmethod
    def _round_tool_summary(resp, messages: list[dict]) -> list[dict]:
        """本轮工具调用摘要（逐步确认暂停卡）：名称 / 是否成功 / 数字来源摘要。"""
        names = {tc.id: tc.name for tc in resp.tool_calls}
        cards: list[dict] = []
        for message in messages:
            if message.get("role") != "tool":
                continue
            card = {"name": names.get(message.get("tool_call_id"), ""),
                    "ok": True, "digest": "", "note": ""}
            try:
                data = json.loads(str(message.get("content") or "{}"))
            except (TypeError, json.JSONDecodeError):
                data = {}
            if isinstance(data, dict):
                card["ok"] = bool(data.get("ok", True))
                for key in ("result_hash", "evidence_id", "sha256", "sql_hash"):
                    if data.get(key):
                        card["digest"] = str(data[key])[:24]
                        break
                if data.get("error"):
                    card["note"] = str(data["error"])[:80]
                elif data.get("data_as_of"):
                    card["note"] = f"数据截至 {data['data_as_of']}"
            cards.append(card)
        return cards

    async def _step_gate(self, state: _TurnState, round_no: int) -> dict | None:
        """逐步确认（方案 §6.1）：发 step_pause 等待决定；stop → 阶段小结终态，continue → None。"""
        if not getattr(state.task, "step_mode", False):
            return None
        run, stream = state.run, state.stream
        future = stream.open_step()
        stream.publish("step_pause", {
            "run_id": run.run_id,
            "round": round_no,
            "max_rounds": self.budget.max_rounds,
            "tools": state.round_tools,
            "tool_calls": state.tool_stats.get("calls", 0),
            "cost_cents": state.usage["cost_cents"],
            "cost_cny": round(state.usage["cost_cents"] / 100, 3),
            "tokens_in": state.usage["tokens_in"],
            "tokens_out": state.usage["tokens_out"],
            "actions": ["continue", "stop"],
        })
        decision = "continue"
        try:
            decision = await asyncio.wait_for(future, timeout=STEP_WAIT_TIMEOUT_SECONDS)
        except TimeoutError:
            decision = "stop"
            stream.publish("error", {
                "code": "STEP_TIMEOUT",
                "message": "逐步确认等待超时，已停止并输出阶段小结",
                "recoverable": True,
            })
        stream.publish("step_resume", {
            "run_id": run.run_id, "round": round_no, "action": decision})
        if decision != "stop":
            return None
        summary = self._stage_summary(state, round_no)
        return self._finish(
            run, stream, state.usage, state.tool_stats,
            stop_reason="step_stopped", final_text=summary,
            charts=state.charts_emitted, truncated=True,
            context_tokens=state.last_context_tokens,
            evidence_stats=self._evidence_stats(state))

    def _stage_summary(self, state: _TurnState, round_no: int) -> str:
        """「停止并出阶段小结」：只复述已取到的过程与数字来源，不生成新结论。"""
        lines = [f"已在第 {round_no} 轮后停止。以下是阶段小结："]
        if state.last_text:
            lines.append(state.last_text)
        tool_calls = state.tool_stats.get("calls", 0)
        lines.append(
            f"已完成 {tool_calls} 次工具调用，花费 ¥{state.usage['cost_cents'] / 100:.2f}。")
        return "\n\n".join(lines)

    @staticmethod
    def _evidence_from_messages(messages: list[dict]) -> set[str]:
        """从工具观察消息提取证据 ID（result_hash/evidence_id/sha256）及参数+结果摘要。"""
        found: set[str] = set()
        keys = ("evidence_id", "result_hash", "dataset_sha256", "sha256", "sql_hash")
        tool_args: list[str] = []
        tool_contents: list[str] = []

        def walk(value) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in keys and isinstance(item, (str, int)) and str(item).strip():
                        found.add(str(item))
                    else:
                        walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)

        for message in messages:
            if message.get("role") == "assistant":
                for tc in message.get("tool_calls") or []:
                    function = tc.get("function") or {}
                    tool_args.append(str(function.get("arguments") or ""))
            if message.get("role") != "tool":
                continue
            content = str(message.get("content") or "")
            tool_contents.append(content)
            try:
                walk(json.loads(content or "{}"))
            except (TypeError, json.JSONDecodeError):
                continue
        if tool_contents:
            raw = "\n".join(tool_args) + "\n" + "\n".join(tool_contents)
            found.add("digest:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16])
        return found

    def _answer(self, state: _TurnState, resp) -> dict:
        """收尾阶段：模型给出文本回复 → 唯一终态 done。"""
        state.text_answer = resp.text
        self._transition(state.run, RunState.SYNTHESIZING, state.stream)
        return self._finish(
            state.run, state.stream, state.usage, state.tool_stats,
            stop_reason="answer", final_text=state.text_answer,
            charts=state.charts_emitted, context_tokens=state.last_context_tokens,
            evidence_stats=self._evidence_stats(state))

    # ---------- L2 自我批评 / plan 可视化 ----------

    async def _self_critique(self, task: ChatTask, final_text: str,
                             tool_stats: dict, run: AgentRun,
                             stream: SessionStream | None = None) -> str:
        """终局前 self_critique（economy，≤200 token）：本次工具使用的过程教训。"""
        try:
            text = await self.gw.simple(
                [{"role": "user", "content": SELF_CRITIQUE_PROMPT.format(
                    calls=tool_stats.get("calls", 0),
                    errors=tool_stats.get("errors", 0),
                    blocked=tool_stats.get("blocked", 0),
                    cached=tool_stats.get("cached", 0),
                    answer=(final_text or "（无文本回答）")[:200])}],
                "economy", session_id=task.session_id, role="self_critique",
                max_tokens=200)
            critique = (text or "").strip()[:200]
            if critique and stream is not None:
                self._emit(stream, "note", {
                    "run_id": run.run_id, "kind": "self_critique",
                    "text": critique})
            return critique
        except Exception:
            logger.debug("self_critique 生成失败（不阻断终态）", exc_info=True)
            return ""

    async def _emit_plan(self, task: ChatTask, stream: SessionStream,
                         run: AgentRun) -> None:
        """planning 阶段的 1-3 步计划（economy 一次调用；失败静默跳过）。"""
        try:
            text = await self.gw.simple(
                [{"role": "user", "content": PLAN_PROMPT.format(
                    q=task.user_message[:500])}],
                "economy", session_id=task.session_id, role="plan",
                max_tokens=120)
            steps = _parse_plan_steps(text)
            if steps:
                self._emit(stream, "plan", {"run_id": run.run_id, "steps": steps})
        except Exception:
            logger.debug("plan 生成失败（忽略）", exc_info=True)

    # ---------- 状态与终态 ----------

    def _emit_state(self, run: AgentRun, stream: SessionStream,
                    previous: str | None) -> None:
        self._emit(stream, "run_state", {
            "run_id": run.run_id, "state": run.state.value,
            "from": previous, "rounds": run.rounds,
        })

    def _transition(self, run: AgentRun, next_state: RunState,
                    stream: SessionStream) -> None:
        previous = run.state.value
        run.transition(next_state)
        self._emit_state(run, stream, previous)

    @staticmethod
    def _evidence_stats(state: _TurnState) -> dict:
        rounds = max(int(state.total_rounds), 0)
        empty = max(int(state.empty_rounds), 0)
        return {
            "rounds": rounds,
            "empty_rounds": empty,
            "empty_rate": round(empty / rounds, 4) if rounds else 0.0,
            "evidence_count": len(state.evidence_ids),
        }

    def _restore_research_session(self, state: _TurnState, task: ChatTask) -> int:
        """按 session_id / 问题哈希恢复检查点；返回起始轮次（无法续跑从 1 开始）。"""
        if self.research_store is None:
            return 1
        saved = self.research_store.load_last_session(session_id=task.session_id)
        if saved is None:
            saved = self.research_store.load_last_session(task.user_message)
        if saved is None:
            self.research_store.create(task.session_id, task.user_message)
            return 1
        checkpoint = saved.get("checkpoint") or {}
        if checkpoint.get("next_round") and isinstance(checkpoint.get("messages"), list):
            state.messages = checkpoint["messages"]
            for key in ("usage", "tool_stats"):
                if isinstance(checkpoint.get(key), dict):
                    getattr(state, key).update(checkpoint[key])
            state.charts_emitted = list(checkpoint.get("charts_emitted") or [])
            state.text_answer = str(checkpoint.get("text_answer") or "")
            state.last_text = str(checkpoint.get("last_text") or "")
            state.last_context_tokens = int(checkpoint.get("last_context_tokens") or 0)
            self.research_store.set_status(task.session_id, "running")
            return int(checkpoint["next_round"])
        self.research_store.set_status(task.session_id, "running")
        return 1

    async def _after_tool_round(self, state: _TurnState, resp,
                                round_no: int) -> dict | None:
        """工具轮收尾：派发观察 → 轮次回调 → 检查点 → 证据空转终止 → 逐步确认暂停。"""
        await self._act_and_observe(state, resp)
        await self._notify_round(state, round_no)
        self._save_checkpoint(state, round_no + 1)
        if state.empty_rounds < 2:
            # 逐步确认（方案 §6.1）：每轮工具结束后暂停，等「继续 / 停止并出阶段小结」
            return await self._step_gate(state, round_no)
        message = "连续 2 轮无新增证据，提前收尾（避免空转）"
        self._emit(state.stream, "error", {
            "code": "EVIDENCE_STALL", "message": message, "recoverable": False})
        return self._finish(
            state.run, state.stream, state.usage, state.tool_stats,
            stop_reason="no_new_evidence", error=message,
            final_text=self._wrap_up(state.last_text),
            charts=state.charts_emitted, truncated=True,
            context_tokens=state.last_context_tokens,
            evidence_stats=self._evidence_stats(state))

    def _save_checkpoint(self, state: _TurnState, next_round: int) -> None:
        if self.research_store is None:
            return
        try:
            self.research_store.save_checkpoint(state.task.session_id, {
                "next_round": next_round,
                "messages": state.messages,
                "usage": state.usage,
                "tool_stats": state.tool_stats,
                "charts_emitted": state.charts_emitted,
                "last_text": state.last_text,
                "last_context_tokens": state.last_context_tokens,
                "text_answer": state.text_answer,
            }, question=state.task.user_message)
        except Exception:
            logger.exception("ReAct 检查点写入失败")

    async def _notify_round(self, state: _TurnState, round_no: int) -> None:
        if self.on_round is None:
            return
        info = {"round": round_no, "state": state.run.state.value,
                "tool_calls": state.run.tool_calls, "usage": dict(state.usage)}
        try:
            result = self.on_round(info)
            if hasattr(result, "__await__"):
                await result
        except Exception:
            logger.debug("on_round 回调异常（忽略）", exc_info=True)

    def _finish(self, run: AgentRun, stream: SessionStream, usage: dict,
                tool_stats: dict, *, stop_reason: str, error: str = "",
                final_text: str = "", charts: list | None = None,
                truncated: bool = False, context_tokens: int = 0,
                evidence_stats: dict | None = None) -> dict:
        """唯一的终态出口：保证一次 run 只发一个 done。"""
        if run.terminal_emitted and run.done_payload is not None:
            return run.done_payload

        target = (RunState.DONE if stop_reason in ("answer", "context_budget", "step_stopped")
                  else RunState.FAILED)
        if target == RunState.DONE:
            if run.state != RunState.SYNTHESIZING:
                if run.can(RunState.SYNTHESIZING):
                    self._transition(run, RunState.SYNTHESIZING, stream)
                else:
                    target = RunState.FAILED
            if target == RunState.DONE:
                self._transition(run, RunState.DONE, stream)
        if target == RunState.FAILED and run.state not in TERMINAL_STATES:
            self._transition(run, RunState.FAILED, stream)

        run.stop_reason = stop_reason
        run.error = error
        run.summary = final_text[:500]
        run.tokens_in = usage["tokens_in"]
        run.tokens_out = usage["tokens_out"]
        run.cost_cents = usage["cost_cents"]
        run.terminal_emitted = True

        payload = {
            "run_id": run.run_id,
            "terminal": True,
            "state": run.state.value,
            "stop_reason": stop_reason,
            "rounds": run.rounds,
            "usage": {
                "tokens_in": usage["tokens_in"],
                "tokens_out": usage["tokens_out"],
                "calls": usage["calls"],
            },
            "cost_breakdown": {
                "total_cents": usage["cost_cents"],
                "total_cny": round(usage["cost_cents"] / 100, 3),
            },
            "tool_stats": tool_stats,
            "charts": charts or [],
            "error": error,
            "truncated": truncated,
            "final_text": final_text,
            "final_report": self._last_report,
            "budget": {
                "context_tokens": self.budget.context_tokens,
                "tool_result_tokens": self.budget.tool_result_tokens,
                "total_tool_tokens": self.budget.total_tool_tokens,
                "context_used": context_tokens,
            },
            "evidence_stats": evidence_stats or {},
            "disclaimer": DISCLAIMER,
            "prompt_tokens_est": context_tokens,
        }
        self._emit_terminal_with_sources(run, stream, payload)
        return payload

    def _wrap_up(self, last_text: str) -> str:
        if last_text:
            return last_text + "\n\n（上下文预算已用尽，以上为阶段性结论。）"
        return "已达到上下文预算上限，已停止继续取数。请缩小问题范围或分步提问。"

    # ---------- 组装 ----------

    def _assemble(self, task: ChatTask) -> list[dict]:
        messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        if task.history_block:
            messages.append({"role": "system", "content": task.history_block, "layer": "memory"})
        # L2 进化注入：上次同类任务的过程教训（self_critique，与决策记忆同构）
        if task.last_self_critique:
            messages.append({"role": "system", "content":
                             f"上次同类任务的过程教训（self_critique）：{task.last_self_critique}"})
        messages.extend(task.history)
        messages.append({"role": "user", "content": task.user_message})
        return tag_context_sources(messages)

    def build_layered_memory(self, task: ChatTask) -> LayeredMemory:
        """为一次任务构建三层记忆容器：session 来自对话史、memory 来自跨会话记忆注入块。"""
        mem = LayeredMemory(session_id=task.session_id, token_budget=self.budget.context_tokens,
                            keep_recent_messages=self.budget.keep_recent_messages)
        mem.extend_session(strip_internal_tags(task.history or []))
        if task.history_block:
            mem.set_memory([{"id": "history_block", "text": task.history_block}])
        return mem

    def _record_active_context(self, state: _TurnState) -> None:
        fit = fit_tagged_context(
            state.messages, context_tokens=self.budget.context_tokens,
            tool_result_tokens=self.budget.tool_result_tokens,
            keep_recent_messages=self.budget.keep_recent_messages)
        self.last_active_context = {
            "run_id": state.run.run_id,
            "trace_id": str(getattr(state.run, "trace_id", "") or ""),
            "messages": fit.messages,
            "context_tokens": fit.used_after,
            "token_budget": self.budget.context_tokens,
            "all_tagged": all(m.get("source") in ("session", "memory", "tool")
                              for m in fit.messages),
            "source_counts": {tag: sum(1 for m in fit.messages if m["source"] == tag)
                              for tag in ("session", "memory", "tool")},
        }

    async def _emit_hooks_safe(self, event: str, payload: dict) -> None:
        try:
            await self.hooks.emit(event, payload)
        except Exception:
            logger.warning("hooks 执行被隔离（忽略异常）", exc_info=True)

    async def _hook_tool_event(self, event: str, task: ChatTask, run, tool_name: str,
                               raw_args: str, allowed: bool,
                               result: dict | None = None) -> None:
        payload = {
            "event": event, "run_id": run.run_id, "trace_id": str(getattr(run, "trace_id", "") or ""),
            "session_id": task.session_id, "tool_name": tool_name, "tool": tool_name,
            "arguments": raw_args, "args_text": raw_args, "allowed_side_effects": bool(allowed),
        }
        if result is not None:
            payload["result_ok"] = bool(result.get("ok"))
            payload["result"] = {k: v for k, v in result.items() if k in ("ok", "summary", "result_hash", "error", "source", "symbol", "price")}
        await self._emit_hooks_safe(event, payload)

    async def _hook_run_end(self, run, task: ChatTask, state: _TurnState) -> None:
        await self._emit_hooks_safe("on_run_end", {
            "event": "on_run_end", "run_id": run.run_id,
            "trace_id": str(getattr(run, "trace_id", "") or ""),
            "session_id": task.session_id, "state": run.state.value,
            "stop_reason": run.stop_reason, "rounds": run.rounds,
            "tool_stats": dict(state.tool_stats), "cost_cents": state.usage["cost_cents"],
        })

    def _stream_cb(self, stream: SessionStream):
        async def cb(channel: str, delta: str) -> None:
            self._emit(stream, channel, {"text": delta})
        return cb

    def _emit(self, stream: SessionStream, event: str, payload: dict) -> None:
        stream.publish(event, payload)

    def _annotate_sources(self, run_id: str, tool_name: str, result: dict) -> None:
        tracker = self._run_sources.get(run_id)
        if tracker is not None:
            tracker.annotate_tool_result(tool_name, result)

    def _emit_terminal_with_sources(self, run: AgentRun, stream: SessionStream,
                                    payload: dict) -> None:
        """终态收口：先发且只发一次 sources，再发唯一 done（两者 evidence_ids 一致）。"""
        tracker = self._run_sources.pop(run.run_id, None)
        report = payload.get("final_report")
        citations = report.get("citations") if isinstance(report, dict) else None
        src_payload = (tracker.payload(citations=citations)
                       if tracker is not None
                       else build_sources_payload([], citations=citations, run_id=run.run_id))
        payload["evidence_ids"] = list(src_payload["evidence_ids"])
        run.done_payload = payload
        tid = str(getattr(run, "trace_id", "") or current_trace_id() or "")
        self._append_trace_envelope(tid, "orchestrator", "user", "result",
                                    f"run://{run.run_id}")
        self._emit(stream, "sources", src_payload)
        self._emit(stream, "done", payload)

    def _messages_store(self) -> AgentMessageStore | None:
        if self.message_store is not None:
            return self.message_store
        db = getattr(self.run_store, "db", None)
        if db is not None:
            self.message_store = AgentMessageStore(db)
        return self.message_store

    def _append_trace_envelope(self, trace_id: str, sender: str, recipient: str,
                               msg_type: str, payload_ref: str) -> None:
        store = self._messages_store()
        if store is None or not trace_id:
            return
        try:
            store.append(trace_id=trace_id, sender=sender, recipient=recipient,
                         msg_type=msg_type, payload_ref=payload_ref)
        except Exception:
            logger.warning("ACP 消息信封落库失败（忽略）", exc_info=True)

    def _record_tool_io(self, run, session_id: str, tool_name: str, raw_args: str,
                        result: dict, ms: int) -> None:
        tc_id: int | None = None
        trace_id = str(getattr(run, "trace_id", "") or current_trace_id() or "")
        if self.tool_store is not None:
            try:
                tc_id = self.tool_store.record(
                    session_id, tool_name, raw_args, result, ms,
                    bool(result.get("ok")), bool(result.get("cached")), trace_id=trace_id)
            except Exception:
                logger.exception("工具原始结果落库失败")
        if trace_id:
            ref = f"tool_call://{tc_id}" if tc_id else make_payload_ref(
                "tool_call", {"tool": tool_name})
            self._append_trace_envelope(trace_id, "orchestrator", f"tool:{tool_name}",
                                        "request", ref)
            self._append_trace_envelope(trace_id, f"tool:{tool_name}", "orchestrator",
                                        "result", ref)
            report_id = str((result or {}).get("report_id") or "")
            if report_id:
                self._append_trace_envelope(trace_id, f"tool:{tool_name}",
                                            "report_service", "result", f"report://{report_id}")

    # ---------- 工具调度 ----------

    def _assistant_tool_msg(self, resp) -> dict:
        return {
            "role": "assistant",
            "content": resp.text or None,
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.name, "arguments": tc.arguments}}
                for tc in resp.tool_calls
            ],
        }

    def _allow_side_effect(self, tool_name: str, user_message: str) -> bool:
        spec = self.registry.get(tool_name)
        if spec is None or spec.confirmation != "explicit_request":
            return True
        if spec.side_effect == "workspace":
            if tool_name == "run_sandbox_code":
                return any(keyword in user_message for keyword in SANDBOX_INTENT)
            if any(keyword in user_message for keyword in REPORT_INTENT):
                return True
            return ("报告" in user_message
                    and any(verb in user_message for verb in
                            ("生成", "导出", "做", "写", "出", "整理")))
        if spec.side_effect == "external":
            return any(keyword in user_message for keyword in TRADE_INTENT)
        return True

    async def _dispatch_tools(self, resp, messages, task, stream,
                              tool_stats, charts_emitted,
                              run: AgentRun) -> None:
        """并行工具调用 + 压缩 + 沙箱 + 副作用确认（失败自动重试至多 1 次）。"""
        parallel_names = self.registry.parallel_safe_names()
        calls = resp.tool_calls
        parallel = [tc for tc in calls if tc.name in parallel_names]
        serial = [tc for tc in calls if tc.name not in parallel_names]

        async def run_one(tc):
            t0 = time.perf_counter()
            spec = self.registry.get(tc.name)
            allow = self._allow_side_effect(tc.name, task.user_message)
            await self._hook_tool_event("on_tool_before", task, run, tc.name, tc.arguments, allow)
            self._emit(stream, "tool_call", {
                "id": tc.id, "name": tc.name, "status": "start",
                "args": tc.arguments,
                "side_effect": getattr(spec, "side_effect", "none"),
                "confirmation": getattr(spec, "confirmation", "none"),
            })
            result = await self.registry.execute(
                tc.name, tc.arguments, allow_side_effects=allow)
            requires_confirmation = bool(result.get("requires_confirmation"))
            can_retry = spec is None or spec.side_effect in ("none", "session")
            if (not result.get("ok", True) and not requires_confirmation
                    and can_retry):
                result2 = await self.registry.execute(
                    tc.name, tc.arguments, allow_side_effects=allow)
                if result2.get("ok", True):
                    result = result2

            ms = int((time.perf_counter() - t0) * 1000)
            self._record_tool_io(run, task.session_id, tc.name, tc.arguments, result, ms)
            run.tool_calls += 1
            tool_stats["calls"] += 1
            tool_stats["ms_total"] += ms
            if requires_confirmation:
                run.tool_blocked += 1
                tool_stats["blocked"] += 1
                self._emit(stream, "error", {
                    "code": "CONFIRMATION_REQUIRED",
                    "message": result.get("error", "需要用户明确授权"),
                    "recoverable": True, "tool": tc.name,
                })
            elif not result.get("ok", True):
                run.tool_errors += 1
                tool_stats["errors"] += 1
            if result.get("cached"):
                tool_stats["cached"] += 1

            # ④ 结构化输出：报告以工具调用形式提交
            if tc.name == "submit_research_report" and result.get("ok"):
                self._last_report = result.get("report")
            self._annotate_sources(run.run_id, tc.name, result)
            await self._hook_tool_event("on_tool_after", task, run, tc.name, tc.arguments, allow, result)
            compact = compact_result(tc.name, result)
            content = json.dumps(compact, ensure_ascii=False, default=str)
            tokens = estimate_tokens(content)
            if tokens > self.budget.tool_result_tokens:
                content = _truncate_tool_text(content, self.budget.tool_result_tokens)
                tokens = estimate_tokens(content)
                tool_stats["truncated"] += 1
            tool_stats["tokens"] += tokens

            self._emit(stream, "tool_call", {
                "id": tc.id, "name": tc.name,
                "status": "success" if result.get("ok") else "error",
                "args": tc.arguments,
                "result_digest": self._digest(compact),
                "error": result.get("error", ""),
                "hint": result.get("hint", ""),
                "requires_confirmation": requires_confirmation,
                "side_effect": getattr(spec, "side_effect", "none"),
                "ms": ms, "cached": bool(result.get("cached")),
                "truncated": tokens >= self.budget.tool_result_tokens,
            })
            for chart in self._charts_from(tc.name, result):
                charts_emitted.append(chart["id"])
                self._emit(stream, "chart", chart)
            return {"role": "tool", "tool_call_id": tc.id, "content": content}

        results = []
        if parallel:
            results.extend(await asyncio.gather(*[run_one(tc) for tc in parallel]))
        for tc in serial:  # 搜索/写操作串行防限速与并发副作用
            results.append(await run_one(tc))
        messages.extend(tag_context_sources(results))

        if (tool_stats["tokens"] > self.budget.total_tool_tokens
                and not tool_stats.get("budget_notified")):
            tool_stats["budget_notified"] = True
            self._emit(stream, "budget", {
                "run_id": run.run_id, "action": "tool_budget",
                "used": tool_stats["tokens"],
                "budget": self.budget.total_tool_tokens,
            })

    def _digest(self, compact: dict) -> str:
        s = json.dumps(compact, ensure_ascii=False, default=str)
        return s[:160] + ("…" if len(s) > 160 else "")

    # ---------- ask 检测 / 图表提取 ----------

    def _detect_ask(self, resp) -> dict | None:
        """挂起类工具调用拦截：解析参数为 question/options。"""
        for tc in resp.tool_calls:
            if tc.name in ASK_TOOLS:
                try:
                    args = json.loads(tc.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                return {"question": args.get("question", "请选择"),
                        "options": args.get("options", []),
                        "context": args.get("context", {})}
        return None

    def _charts_from(self, tool_name: str, result: dict) -> list[dict]:
        """工具结果 → chart 富组件事件（kind 路由见前端）。"""
        charts: list[dict] = []
        if not result.get("ok"):
            return charts
        if tool_name == "portfolio_optimize" and result.get("frontier"):
            charts.append({
                "id": f"eff_{int(time.time())}", "kind": "eff_frontier",
                "title": f"有效前沿（{result.get('level')}）",
                "data": {"frontier": result["frontier"], "point": result["point"]},
                "cite": []})
        if tool_name == "get_kline" and result.get("bars"):
            charts.append({
                "id": f"kline_{result.get('symbol')}_{int(time.time())}",
                "kind": "kline", "title": f"{result.get('symbol')} K线",
                "data": {"bars": result["bars"][-120:]}, "cite": []})
        if tool_name == "get_correlation" and result.get("matrix"):
            charts.append({
                "id": f"corr_{int(time.time())}", "kind": "heatmap",
                "title": "相关性矩阵（近120日）", "data": result["matrix"], "cite": []})
        if tool_name == "walk_forward" and result.get("folds"):
            charts.append({
                "id": f"decay_{int(time.time())}", "kind": "decay",
                "title": "Walk-forward 逐折衰减",
                "data": {"folds": result["folds"]}, "cite": []})
        return charts
