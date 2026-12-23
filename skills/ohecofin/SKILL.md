---
name: ohecofin
description: Oh-EcoFin Agent 投研/投顾/量化评测工作规范：purged CV 与 evaluation_times、优化器选择树、证据账本 confirmed 规则、检索三模式与风险红线。
---

# Oh-EcoFin Agent 工作规范（完整版，第二轮 §14）

> 本文件是课堂投研智能体的工作规则；只写当前代码与测试报告证实已落地的能力，不写未落地功能。
> 相关阅读：[按数据形态选择切分器](../../docs/choosing-a-splitter.md)、[按约束选择优化器](../../docs/choosing-an-optimizer.md)、[常见错误 8 条](../../docs/common-mistakes.md)、[五层设计](../../docs/DESIGN.md)。

## 1. 何时使用 purged CV（以及何时不要只用普通 KFold）

**使用 PurgedKFold / PurgedGroupKFold / CPCV 的场景**：
- 标签是**跨多个 bar 的收益或持有期结果**（例如 T+1..T+5 持有收益）：相邻样本的标签窗口彼此重叠，普通 KFold 会让训练标签覆盖测试标签。
- **多标的截面因子/信号**：同一交易日多只股票共享宏观与市场冲击，必须按时间组切（`PurgedGroupKFold`），不能让同一天一半进训练一半进测试。
- **调参试验次数很多**（参数网格 ≥2 组）：报告样本外结果时必须同时给出 `n_trials`、PSR、DSR 与 bootstrap CI；试验次数 `n_trials` 必须是真实试验/参数配置数，禁止写 1 回避多重检验惩罚。
- **需要路径级分布而非单一夏普数字**：用 CPCV 看 OOS Sharpe 分布与 5% 分位，不用最漂亮的一条折代表策略。

**何时用 WalkForward**：模拟真实滚动上线、每隔固定周期只用过去数据重训参数并验证下一期样本外。项目 `walkforward.py` 默认 `purge=标签窗口(5 bars)`、`embargo=5`（训练窗与样本外之间留 10 根隔离带），`n_trials` 为每折真实参数网格配置数。

## 2. 怎么构造 `evaluation_times`（硬规则）

1. `evaluation_times` 是**每一行样本的决策时点**（长度 = 行数 n），必须**按时间非递减排序**；乱序输入会被切分器直接拒绝。
2. 若 `evaluation_times` 是时间戳，显式标签结束时间 `t1` 也必须是时间戳；若时间轴是整数行位置，`t1` 用整数位置。**两者域不一致会报错而不是静默强转**（防止把时间戳纳秒值搜进整数位置轴）。
3. `t1`（标签结束时刻）不得早于样本自身决策时刻 `t_i`；标签窗口为负属于建模错误，直接修正 `t1` 而不是截断掩盖。
4. 多标的面板数据：每一行用其交易日时间戳作为 `evaluation_times` / `groups`，使同一交易日全部标的共享同一组号。

## 3. 可执行示例（离线运行，退出码 0）

```python
import numpy as np
import pandas as pd

from backend.quant.purged import PurgedGroupKFold, PurgedKFold

evaluation_times = pd.date_range("2026-01-05", periods=80, freq="B").to_numpy()
# 标签在 5 个交易 bar 后结束：由每行位置找到对应时间戳作为 t1
t1 = evaluation_times[ np.minimum(np.arange(len(evaluation_times)) + 5, len(evaluation_times) - 1) ]

cv = PurgedKFold(n_splits=4, purge=5, embargo=5)
cv.set_evaluation_times(evaluation_times).set_label_end_times(t1)
X = pd.DataFrame({"x": np.arange(80, dtype=float)}, index=evaluation_times)
folds = list(cv.split(X))
assert len(folds) == 4
for train_idx, test_idx in folds:
    assert not set(train_idx.tolist()) & set(test_idx.tolist())
    for j in test_idx:
        # 保留的训练样本标签区间不得与测试样本 j 的标签区间重叠
        for i in train_idx:
            assert not (evaluation_times[i] <= t1[j] and evaluation_times[j] <= t1[i])

# 多标的：每个交易日 2 只标的共享同一个时间组
groups = np.repeat(np.arange(len(evaluation_times)), 2)
times_panel = np.repeat(evaluation_times, 2)
Xp = pd.DataFrame({"x": np.arange(len(times_panel), dtype=float)}, index=pd.DatetimeIndex(times_panel))
g_cv = PurgedGroupKFold(n_splits=4, purge=5, embargo=2).set_evaluation_times(times_panel)
for tr_g, te_g in g_cv.split(Xp, groups=groups):
    assert set(groups[tr_g]).isdisjoint(set(groups[te_g]))
```

## 4. 优化器选择树（8 种 mode，R1–R5 适当性优先）

详见 [choosing-an-optimizer.md](../../docs/choosing-an-optimizer.md)。课堂速查：

1. **先合规再优化**：R1 权益上限 0%、R2 10%、R3 35%、R4 45%、R5 50%；单票上限、行业集中度 ≤33%、收益表述与 `needs_human_review` 均为硬约束。
2. **有硬约束先看约束**：已有 `w_prev` 且换手紧 → `min_turnover`；限制标的数 → `max_assets`；R1 防守 → 固定国债/货币或 `min_volatility`。
3. **有观点或尾部风险再看测度**：课堂辩论/规则基线共识转 P/Q/Ω → `bl`（报告标「观点来自课堂辩论」）；关注极端损失 → `cvar`；不信任 μ̂ 或多资产高相关 → `hrp`/`herc`；无额外约束 → `max_sharpe` 与 `min_volatility` 对照。
4. **必须讲清差异**：不同风险测度下「最优」权重差异巨大，这是反「优化器黑箱」的核心教材；不得只报单一模型权重。

## 5. 证据账本与 confirmed 规则

- 文档入库只走文本层（PDF 文本层优先，OCR 默认关闭且 `low_end`/Android 强制关闭），抽取值进入 `extraction_items` 表，状态机为 `pending → confirmed / rejected`、`rejected → pending`、`confirmed → pending`（**`rejected → confirmed` 非法**）。
- 报告 `extraction` 块只认 `extraction_items` 中 `status='confirmed'` 的记录；客户端自报 `status` 不采信，未确认即抛 `unconfirmed_extraction`；`source["confirmation_gate"]="confirmed_only"`。
- 报告数字受 G1–G5 审计：`G1_SOURCE` 哈希/数据集 sha、`G2_EVIDENCE` 结构化数值登记、`G3_NUMBERS` 文本数字匹配证据、`G4_CHART` 图表 spec_hash/result_hash、`G5_MANIFEST` 清单完整。收益承诺扫描与合规场景评级词扫描独立于 G1–G5，命中则整体 `status=blocked` 且禁止导出正式文件（含 PPTX）。

## 6. 检索三模式与权威档案

- `none` / `full_history` / `lexical_rag`（默认 `lexical_rag`，`top_k=4`，范围 1–20）。
- `advisor_profiles` 中已保存的权威档案先附并打 `authoritative` 标签，永远排最前；不可信历史对话经 `sanitize_untrusted_text` 折叠换行并把 `【】` 替换为 `「」`，防伪造权威小节头。
- 不注入未验证的单样本 reflection/lesson；模型不可信文本与外部 MCP 工具描述一律按不可信输入处理，不拼入系统提示。

## 7. 执行标签、场景与风险红线

- **诚实标签**：真实执行写「已实现已执行」，模型打分/真实外部调用写「已实现未执行」并注明 `needs your API key` 或外部条件；DEMO 与本地快照强制显示 `as_of` 与降级标识，真实回测不伪造。
- **五场景**：`classroom`（大字/隐藏成本/固定种子）、`research`（证据预算/CPCV/DSR/IC/换手元数据）、`offline`（禁 LLM/本地只读）、`low_end`（OCR 关、真实折数封顶 2、120 点降采样与关动画）、`compliance`（禁评级词、输出仅描述）；`apply_profile` 必须作用于真实 `Settings` 字段而非仅元数据。
- **红线**：`execution.live_enabled=False` 出厂默认，场景降载/钩子/外部 MCP 均不得绕过；本服务 MCP 固定 10 个只读工具、`OPEN_WORLD_TOOLS` 为空；本地模拟信号强制 `is_simulation=1` 且 `live_order_sent=0`；报告导出体积预算与流式 SHA256 不可跳过。

## 8. 技能演化与治理

- 提示词版本放 `skills/ohecofin/prompts/`，30 条离线金样在 `eval_cases.json`，`scripts/eval_skills.py --check` 复现 v1/v2 对照；`scripts/manage_skill.py` 默认只生成审阅包，激活须 `--approve --reviewer --diff-sha256` 一致且过安全红线，支持 `--rollback VERSION` 从归档恢复；审计写 `reviews/audit.jsonl`。
- `paper/` 为只读研究产物，由 `paper/manifest.json` 固定 SHA256，不随库改动编辑；本地插件清单 `marketplace.json` 明确未上架公共市场。
