"""消融矩阵一键执行（14.1）：5 组 × 20 任务 × 3 重复（seed 固定）→ Markdown 结果表。

| 组 | 配置 | 验证命题 |
|---|---|---|
| A 基线 | GLM + 工具 + ReAct + 压缩 + 辩论 | 全家桶参照系 |
| B 换 DeepSeek | 主力换 deepseek-flash | 双模型横向对比 |
| C 无工具直出 | 移除全部工具 | 数字幻觉率（招牌结论） |
| D 单轮无辩论 | 一次调用直出 | 多轮与辩论的提升 |
| E 无压缩器 | 工具结果原文进上下文 | 压缩对准确率/成本影响 |

执行纪律：报告均值±标准差；C 组另记录"编造数据"定性样例。
真实冒烟 = 本地手动脚本 + 答辩前全量跑一次，不进 CI（CI 用卡带回放）。

用法：
  python eval/run_ablation.py --configs A,B,C --repeat 3 --out eval/results/
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.app import AppContext, _extract_symbol
from backend.config import Settings
from backend.engine.events import SessionStream
from backend.engine.gateway import LLMResult, ToolCall
from backend.engine.react import ChatTask
from eval.metrics import (
    TaskResult,
    aggregate,
    build_eval_execution_metadata,
    numeric_support_rate,
    render_markdown,
    tool_recall,
)

TASKS_FILE = Path(__file__).resolve().parent / "tasks.json"


# ---------- 确定性模拟网关（--mock 管线验证） ----------

MOCK_DISCLAIMER = (
    "本报告由确定性模拟网关生成，仅用于评估管线连通性验证，不构成任何投资建议，"
    "也不代表任何模型的真实表现；正式结论须使用真实密钥运行。")

#: 最小合法 ResearchReport：sections≥3、citations≥4，正文 [n] 与 citations 1:1 对应
MOCK_REPORT_ARGS: dict = {
    "meta": {"symbol": "600519", "name": "演示标的",
             "data_as_of": "2026-11-28 15:00:00", "generated_at": "2026-11-28 15:00:00"},
    "sections": [
        {"type": "text", "title": "行情概览",
         "text": "收盘价 1680.0 元 [1]，成交量 32100 手 [2]。"},
        {"type": "text", "title": "财务摘要", "text": "营业收入同比 12.5% [3]。"},
        {"type": "text", "title": "结论", "text": "演示结论：维持中性 [4]。"},
    ],
    "citations": [
        {"n": 1, "tool": "get_quote", "args": '{"symbol": "600519"}',
         "ts": "15:00:00", "excerpt": "演示行情"},
        {"n": 2, "tool": "get_kline", "args": "{}", "ts": "15:00:00", "excerpt": "演示K线"},
        {"n": 3, "tool": "get_financial", "args": "{}", "ts": "15:00:00", "excerpt": "演示财务"},
        {"n": 4, "tool": "search_news", "args": "{}", "ts": "15:00:00", "excerpt": "演示新闻"},
    ],
    "verdict": "neutral",
    "thesis_digest": "演示用中性结论（mock）。",
    "risk_disclosure": MOCK_DISCLAIMER,
}

MOCK_RISK_ARGS = {"supported": [1, 2, 3], "unsupported": [], "concerns": ["演示风控意见"]}


class MockGateway:
    """确定性模拟网关：--mock 模式下验证评估管线的连通性。

    规则（按消息形状自适应，不依赖被测组件内部实现）：
    - chat() 且可用工具含 submit_research_report（辩论综合轮）→ 提交最小合法报告；
    - chat() 且可用工具含 submit_risk_review（风控轮）→ 提交最小合法风控结论；
    - chat() 且可用工具含 ask_risk_question 且本会话未问过 → 问一次演示测评题；
    - chat() 且上下文无工具结果消息 → 发 get_quote/get_kline 演示工具调用；
    - 其余 chat() → 返回带"演示"标记的最终文本；
    - simple() role 含 judge → 返回 '{"score": 0.5}'；其余 → 固定演示摘要。
    纪律：mock 结果仅验证管线（路由/指标/落盘），不代表任何模型真实表现。
    """

    def __init__(self) -> None:
        self.asked_sessions: set[str] = set()

    @staticmethod
    def _tool_names(tools: list[dict] | None) -> set[str]:
        names = set()
        for item in tools or []:
            fn = (item or {}).get("function") or {}
            if fn.get("name"):
                names.add(str(fn["name"]))
        return names

    @staticmethod
    def _has_tool_result(messages: list[dict]) -> bool:
        return any(m.get("role") == "tool" for m in messages)

    def _result(self, tier: str, *, text: str = "", calls: list[ToolCall] | None = None,
                reasoning: str = "") -> LLMResult:
        return LLMResult(text=text, reasoning=reasoning, tool_calls=calls or [],
                         usage_in=100, usage_out=40, model=f"mock-{tier}",
                         api_model=f"mock-{tier}", tier=tier, cost_cents=0,
                         latency_ms=1, finish_reason="stop")

    async def chat(self, messages: list[dict], tools: list[dict] | None = None,
                   tier: str = "primary", *, session_id: str = "", role: str = "chat",
                   stream_cb=None, temperature: float = 0.3) -> LLMResult:
        names = self._tool_names(tools)
        if "submit_research_report" in names:
            return self._result(tier, calls=[ToolCall(
                id="mock-report", name="submit_research_report",
                arguments=json.dumps(MOCK_REPORT_ARGS, ensure_ascii=False))])
        if "submit_risk_review" in names:
            return self._result(tier, calls=[ToolCall(
                id="mock-risk", name="submit_risk_review",
                arguments=json.dumps(MOCK_RISK_ARGS, ensure_ascii=False))])
        if ("ask_risk_question" in names and session_id not in self.asked_sessions
                and self._wants_assessment(messages)):
            self.asked_sessions.add(session_id)
            args = {"question": "演示风险测评：您的投资经验是？",
                    "options": ["刚接触", "1-3 年", "3 年以上"]}
            return self._result(tier, calls=[ToolCall(
                id="mock-ask", name="ask_risk_question",
                arguments=json.dumps(args, ensure_ascii=False))])
        if tools and not self._has_tool_result(messages):
            symbol = self._last_symbol(messages) or "600519"
            calls = [
                ToolCall(id="mock-quote", name="get_quote",
                         arguments=json.dumps({"symbol": symbol})),
                ToolCall(id="mock-kline", name="get_kline",
                         arguments=json.dumps({"symbol": symbol, "days": 120})),
            ]
            return self._result(tier, calls=calls)
        text = "（演示模式）已基于工具返回完成分析，本回答仅用于评估管线连通性验证。"
        if stream_cb is not None:
            await stream_cb("message_delta", text)
        return self._result(tier, text=text, reasoning="演示推理：按管线规则执行。")

    async def simple(self, messages: list[dict], tier: str = "economy", *,
                     session_id: str = "", role: str = "aux",
                     temperature: float = 0.3, max_tokens: int | None = None) -> str:
        if "judge" in role:
            return '{"score": 0.5, "pass": false}'
        return "（演示）概要：管线验证用固定摘要，不代表真实模型输出。"

    @staticmethod
    def _wants_assessment(messages: list[dict]) -> bool:
        """仅对显式风险测评请求发起挂起提问（避免无答案任务卡住等待）。"""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                return "测评" in str(msg.get("content", ""))
        return False

    @staticmethod
    def _last_symbol(messages: list[dict]) -> str:
        for msg in reversed(messages):
            if msg.get("role") == "user":
                found = _extract_symbol(str(msg.get("content", "")))
                if found:
                    return found
        return ""



# ---------- 配置切换器（消融开关） ----------

class AblationConfig:
    def __init__(self, name: str, ctx: AppContext):
        self.name = name
        self.ctx = ctx

    @property
    def use_tools(self) -> bool:
        return self.name != "C"

    @property
    def model_tier(self) -> str:
        return "economy" if self.name == "B" else "primary"

    @property
    def use_debate(self) -> bool:
        return self.name in ("A", "B")

    @property
    def use_compactor(self) -> bool:
        return self.name != "E"

    def schemas(self):
        reg = self.ctx.registry
        if not self.use_tools:
            return []
        return reg.schemas()


async def run_task(cfg: AblationConfig, task: dict, repeat: int,
                   stream: SessionStream) -> TaskResult:
    result = TaskResult(task_id=task["id"], group=task.get("group_id", ""),
                        config=cfg.name, repeat=repeat)
    prompt = task["prompt"]
    mode = {"research": "debate" if cfg.use_debate else "chat",
            "advisor": "advisor", "quant": "chat"}[task["group_id"]]
    called: list[str] = []

    # 捕获工具调用与原始返回（溯源比对语料）
    orig_execute = cfg.ctx.registry.execute
    raw_results: list[dict] = []

    async def spy_execute(name, raw_args, **kw):
        called.append(name)
        res = await orig_execute(name, raw_args, **kw)
        raw_results.append({"tool": name, "args": raw_args, "result": res})
        return res

    cfg.ctx.registry.execute = spy_execute  # type: ignore

    # 投顾测评自动作答（挂起 Future 注入 profile 答案）
    auto_answers = list(task.get("profile_answers", []))
    if auto_answers:
        orig_wait = cfg.ctx.ask_manager.wait

        async def auto_wait(pa):
            if auto_answers:
                a = auto_answers.pop(0)
                return {"qid": pa.qid, "choice": a["choice"], "timeout": False}
            return await orig_wait(pa)

        cfg.ctx.ask_manager.wait = auto_wait  # type: ignore

    try:
        if not cfg.use_tools:
            # C 组：无工具直出（一次调用）
            text = await cfg.ctx.gateway.simple(
                [{"role": "user", "content": prompt}], cfg.model_tier, role="ablation")
            raw_results = []
            report_text = text
        else:
            # 投研辩论任务走 DebateOrchestrator，其余走 ReAct
            symbol = _extract_symbol(prompt) or ""
            if mode == "debate" and cfg.use_debate and symbol:
                out = await cfg.ctx.debate.run(
                    f"ablation-{cfg.name}", [symbol], prompt, stream)
                report_text = " ".join(
                    s.get("text", "") for s in out["report"].get("sections", []))
                for r in out.get("raw_tool_results", []):
                    called.append(r["tool"])
                    raw_results.append(r)
            else:
                t = ChatTask(session_id=f"ablation-{cfg.name}", user_message=prompt,
                             history=[], mode=mode)
                done = await cfg.ctx.react.run(t, stream)
                report = done.get("final_report") or {}
                if report:
                    report_text = " ".join(
                        s.get("text", "") for s in report.get("sections", []))
                else:
                    report_text = done.get("final_text", "")
    finally:
        cfg.ctx.registry.execute = orig_execute  # type: ignore
        if auto_answers:
            cfg.ctx.ask_manager.wait = orig_wait  # type: ignore

    # 指标
    result.tool_recall, result.tool_missing, result.tool_extra = tool_recall(
        called, task.get("expected_tools", []))
    rate, sup, total = numeric_support_rate(report_text, raw_results)
    result.numeric_support_rate = rate
    if cfg.name == "C" and rate < 0.6:
        result.fabricated_sample = report_text[:400]
    result.rubric_score = await llm_judge(prompt, report_text, task.get("rubric", []),
                                          cfg.ctx.gateway)
    result.rubric_pass = result.rubric_score >= 0.6
    return result


JUDGE_PROMPT = """你是评分器。对以下回答按 rubric 逐条打分，输出 JSON：
{{"score": 0到1之间的小数, "pass": true/false}}

任务：{prompt}
Rubric：{rubric}
回答：
{answer}

评分标准：全部满足=1.0；满足大半≥0.6；编造数据/缺关键要素<0.6。"""


async def llm_judge(prompt: str, answer: str, rubric: list, gateway) -> float:
    if gateway is None or not answer:
        return 0.0
    text = await gateway.simple(
        [{"role": "user", "content": JUDGE_PROMPT.format(
            prompt=prompt[:500], rubric=json.dumps(rubric, ensure_ascii=False),
            answer=answer[:3000])}],
        "economy", role="judge", max_tokens=120)
    try:
        import re

        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            data = json.loads(m.group(0))
            return float(data.get("score", 0.0))
    except (json.JSONDecodeError, ValueError, KeyError):
        pass
    return 0.0


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--configs", default="A,B,C,D,E")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", default="eval/results")
    parser.add_argument("--mock", action="store_true",
                        help="无密钥管线验证：确定性模拟网关 + 冻结卡带行情")
    args = parser.parse_args()

    random.seed(args.seed)
    settings = Settings()
    if args.mock:
        settings.app.demo_mode = True
        settings.cassette_dir = str(
            Path(__file__).resolve().parent.parent / "tests" / "cassettes_frozen")
    ctx = AppContext(settings)
    ctx.wire()
    if args.mock:
        mock = MockGateway()
        ctx.gateway = mock
        ctx.react.gw = mock   # ReAct 引擎持有的网关引用
        ctx.debate.gw = mock  # 辩论编排持有的网关引用
    mode = "mock" if args.mock else "real"
    print(f"运行模式: {mode}（mock 仅验证管线，不代表模型真实表现）"
          if args.mock else f"运行模式: {mode}")

    tasks_spec = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    all_tasks = []
    for g in tasks_spec["groups"]:
        for t in g["tasks"]:
            t["group_id"] = g["id"]
            all_tasks.append(t)

    results: list[TaskResult] = []
    for name in args.configs.split(","):
        cfg = AblationConfig(name.strip(), ctx)
        for rep in range(args.repeat):
            for task in all_tasks:
                t0 = time.perf_counter()
                stream = SessionStream(f"abl-{cfg.name}-{rep}")
                try:
                    r = await run_task(cfg, task, rep, stream)
                    results.append(r)
                    print(f"[{cfg.name}#{rep}] {task['id']} ok={r.rubric_pass} "
                          f"数字命中={r.numeric_support_rate:.2f} "
                          f"({time.perf_counter() - t0:.1f}s)")
                except Exception as e:
                    print(f"[{cfg.name}#{rep}] {task['id']} 异常: {e}")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    table = aggregate(results)
    md = render_markdown(table)
    header = "# 消融矩阵结果\n\n"
    if args.mock:
        # 防混淆纪律：mock 产物必须自证身份，绝不可冒充消融结论
        header += ("> ⚠️ mock 模式输出：由确定性模拟网关生成，仅验证评估管线"
                   "（路由/指标/落盘）连通性，不代表任何模型真实表现；"
                   "正式消融结论须使用真实密钥运行。\n\n")
    (out_dir / f"ablation_{stamp}{'_mock' if args.mock else ''}.md").write_text(
        header + md + "\n", encoding="utf-8")
    with open(out_dir / "ablation_results.jsonl", "w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps({**r.__dict__, "mode": mode},
                               ensure_ascii=False, default=str) + "\n")
    config_names = [c.strip() for c in args.configs.split(",")]
    meta = {
        "mode": mode,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "configs": config_names,
        "repeat": args.repeat,
        "seed": args.seed,
        "tasks": len(all_tasks),
        "results": len(results),
        "note": ("mock：确定性模拟网关，仅验证管线（路由/指标/落盘），不代表模型真实表现"
                 if args.mock else "real：真实模型调用结果"),
        **build_eval_execution_metadata(
            mode=mode, configs=config_names, rows=[r.__dict__ for r in results]),
    }
    (out_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n" + md)
    print(f"\n结果已写入 {out_dir}（mode={mode}）")


if __name__ == "__main__":
    asyncio.run(main())
