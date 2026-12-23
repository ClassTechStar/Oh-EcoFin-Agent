---
name: ohecofin
description: Oh-EcoFin Agent 投研/投顾/量化评测工作规范：何时用 purged CV 与怎么构造 evaluation_times，（后续模块继续扩充优化器选择树、证据账本与检索规则）。
---

# Oh-EcoFin Agent 工作规范（第二轮 S2 初稿，后续 §14 扩充完整版）

> 本文件是课堂投研智能体的工作规则；新增章节遵循对应模块已完成实现的事实，不写未落地功能。
> 相关阅读：[按数据形态选择切分器](../../docs/choosing-a-splitter.md)、[常见错误 8 条](../../docs/common-mistakes.md)。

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
