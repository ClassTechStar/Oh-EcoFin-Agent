"""T+N 自动结算与反思生成（交易日历感知，仅收盘价口径）。"""

from __future__ import annotations

import logging

import pandas as pd

from backend.engine.prompts import REFLECTION_PROMPT
from backend.memory.decisions import DecisionStore, direction_ok

logger = logging.getLogger(__name__)


def _settled_now() -> str:
    from datetime import datetime, timedelta, timezone

    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def settle_return(close_series: pd.Series, anchor_date: str, horizon_days: int,
                  calendar=None) -> tuple[float, str] | None:
    """计算 T+N 收盘价收益：close[t+N]/close[t] - 1。

    交易日历感知：N 个【交易日】（不足则返回 None 待后续结算）。
    返回 (收益率, 结算日) 或 None。
    """
    s = close_series.dropna()
    if s.empty:
        return None
    try:
        idx = list(s.index.astype(str))
        anchor = next(i for i, d in enumerate(idx) if d[:10] == str(anchor_date)[:10])
    except StopIteration:
        return None
    target = anchor + horizon_days
    if target >= len(s):
        return None
    ret = float(s.iloc[target] / s.iloc[anchor] - 1)
    return ret, str(s.index[target])[:10]


def _register_reflection_lesson(store, decision: dict, reflection: str) -> None:
    """S3-T03：结算反思登记为 pending lesson（单样本不进 prompt）。"""
    try:
        from backend.memory.lessons import LessonsStore

        database = getattr(store, "db", None)
        if database is not None:
            LessonsStore(database).record_reflection(
                decision["id"], str(decision.get("symbol") or ""), reflection)
    except Exception:
        logger.warning("结算反思登记 lesson 失败: decision #%s", decision.get("id"),
                       exc_info=True)


async def settle_pending(store: DecisionStore, get_close_fn, gateway,
                         calendar=None, max_reflections: int = 5,
                         *, attribution_gateway=None, attribute: bool = True,
                         transcript=None, debate_run_id: str = "",
                         run_id: str = "", snapshot=None) -> list[dict]:
    """扫描未结算决策 → 结算 → 旧版短反思 + T+N 结构化归因。

    get_close_fn(symbol, days) -> pd.Series(index=date, values=close)
    attribution_gateway 默认复用 gateway；归因失败只降级为 UNKNOWN 未归因，
    不影响收益落库与其余决策结算。显式 transcript/run 关联用于后续调用方接入；
    未提供时仅按 DataPack/同日/唯一同标的候选做可验证关联；无法消歧则不关联。
    """
    settled_log = []
    pending = store.pending_decisions()
    # 显式 run/transcript 只在单笔扫描时安全使用；批量场景必须由调用方按
    # decision 精确关联，否则宁可缺少证据也不把别的辩论拼进来。
    use_explicit_context = len(pending) == 1
    attribution_enabled = bool(
        attribute and hasattr(getattr(store, "db", None), "query"))
    for d in pending:
        try:
            horizon = int(d["horizon_days"] or 5)
            need_days = horizon + 10
            close = await get_close_fn(d["symbol"], need_days)
            if close is None or len(close) == 0:
                continue
            result = settle_return(close, d["data_as_of"], horizon)
            if result is None:
                continue
            actual_return, settled_day = result
            reflection = ""
            # 反思生成（economy 模型；watch 方向不判对错但仍生成教训）
            if gateway is not None:
                from backend.engine.prompts import DISCLAIMER  # noqa: F401

                prompt = REFLECTION_PROMPT.format(
                    n=horizon, symbol=d["symbol"], verdict=d["verdict"],
                    thesis=d["thesis_digest"][:100], actual_return=actual_return)
                try:
                    reflection = (await gateway.simple(
                        [{"role": "user", "content": prompt}], "economy",
                        role="reflection", max_tokens=120)).strip()[:120]
                except Exception:
                    logger.warning("反思生成失败，降级为规则文本")
                    reflection = (
                        f"判断{d['verdict']}，实际区间收益 {actual_return:+.2%}；"
                        + ("方向正确" if direction_ok(d["verdict"], actual_return)
                           else "方向错误，注意数据时效与情绪钝化"))
            # 条件更新保证两个扫描器同时看到 pending 时只有一方完成结算，
            # 不覆盖先写入的收益/反思，也不重复生成归因。
            database = getattr(store, "db", None)
            if database is not None and hasattr(database, "tx"):
                with database.tx() as conn:
                    cursor = conn.execute(
                        "UPDATE decisions SET settled=?, settled_at=?, reflection=?"
                        " WHERE id=? AND settled IS NULL",
                        (actual_return, _settled_now(), reflection, d["id"]))
                    claimed = cursor.rowcount == 1
                if not claimed:
                    continue
            else:
                # 兼容仅实现 DecisionStore 协议的轻量测试桩。
                store.mark_settled(d["id"], actual_return, reflection)
            if reflection:
                _register_reflection_lesson(store, d, reflection)
            attribution_record = None
            if attribution_enabled:
                try:
                    from backend.memory.attribution import attribute_decision

                    attribution_record = await attribute_decision(
                        store.db, d, gateway if attribution_gateway is None
                        else attribution_gateway,
                        actual_return=actual_return, settled_day=settled_day,
                        # 批量扫描时，显式 transcript/run 只适用于当前这笔决策；
                        # 后续 API 应按 decision 精确传入，避免张冠李戴。
                        transcript=transcript if use_explicit_context else None,
                        debate_run_id=debate_run_id if use_explicit_context else "",
                        run_id=run_id if use_explicit_context else "",
                        snapshot=snapshot if use_explicit_context else None)
                except Exception:
                    # 包括归因建表/落库故障：绝不能回滚或阻断已完成的 T+N 结算。
                    logger.exception("T+N 结构化归因失败: decision #%s", d["id"])
            settled_log.append({"id": d["id"], "symbol": d["symbol"],
                                "verdict": d["verdict"], "return": round(actual_return, 4),
                                "settled_day": settled_day, "reflection": reflection,
                                "attribution": attribution_record})
        except Exception:
            logger.exception("结算失败: decision #%s", d.get("id"))
    return settled_log


def history_block(history: list[dict], *args, **kwargs) -> str:
    """历史决策 → 注入分析 prompt；有结构化归因时合并类别/证据/教训。

    保持旧的列表调用方式与标题不变；也接受 attribution.history_block 的
    Database/DecisionStore 调用形式（symbol 关键字）。
    """
    if not isinstance(history, list):
        from backend.memory.attribution import history_block as attribution_history

        return attribution_history(history, *args, **kwargs)
    limit = max(1, min(int(kwargs.get("limit", 3) or 3), 10))
    max_chars = max(80, min(int(kwargs.get("max_chars", 1200) or 1200), 4000))
    by_id: dict = {}
    try:
        from backend.memory.attribution import AttributionStore

        if args and hasattr(args[0], "query"):
            store = AttributionStore(args[0])
            by_id = {row["decision_id"]: row for row in store.recent(
                str(kwargs.get("symbol") or ""), limit=10)}
    except Exception:
        logger.debug("读取结构化归因失败，回退旧反思文本", exc_info=True)
    lines = ["【该标的的历史决策记忆（记得上次的教训）】"]
    for h in history[:limit]:
        ret = h.get("settled")
        ret_str = f"{ret:+.2%}" if isinstance(ret, (int, float)) else "未结算"
        attribution = by_id.get(h.get("id")) or by_id.get(h.get("decision_id")) or {}
        category = attribution.get("category") or h.get("attribution_category")
        evidence = attribution.get("evidence") or h.get("attribution_evidence")
        # S3-T03：单样本 reflection / 归因 lesson 不再直注；仅 LessonsStore validated 可注入。
        lesson = ""
        line = (
            f"- {str(h.get('data_as_of', ''))[:10]} 判断 {h.get('verdict')}，"
            f"依据: {h.get('thesis_digest', '')[:60]}，T+N 结算: {ret_str}")
        if category and attribution.get("status", "attributed") == "attributed":
            line += f"，归因: {category}"
        if evidence:
            line += f"，证据: {str(evidence)[:100]}"
        if lesson:
            line += f"，教训: {lesson}"
        if sum(len(item) + 1 for item in lines) + len(line) > max_chars:
            break
        lines.append(line[:max_chars])
    return "\n".join(lines)[:max_chars]
