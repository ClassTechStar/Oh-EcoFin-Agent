# 按数据形态选择切分器（choosing-a-splitter）

> 来源：《深度优化方案（第二轮）》§7 与 purgedcv `choosing-a-splitter.md` 思路。
> 固定映射：**单标的 → PurgedKFold；多标的按时间分组 → PurgedGroupKFold；滚动上线 → WalkForward；要分布 → CPCV**。

## 决策树

```mermaid
flowchart TD
    Q{你的任务核心目标是什么?}
    Q -->|多标的同一截面需同时切分| G[按时间分组 PurgedGroupKFold]
    Q -->|只关心单标的序列验证| Q2{需要前向模拟滚动上线还是完整路径分布?}
    Q2 -->|滚动上线/参数逐期重训| W[WalkForward / WalkForwardSplit]
    Q2 -->|评估整条策略绩效的分布与尾部| C[要分布 CPCV cpcv_paths]
    Q2 -->|单标的非重叠分类/因子验证| P[单标的 PurgedKFold]
    G --> N[统一检查: 标签重叠 purge + 测试后 embargo]
    W --> N
    C --> N
    P --> N
```

| 场景 | 数据形态 | 推荐切分器 / 函数 | 必配参数 |
|---|---|---|---|
| 单标的 | 一只标的的日频特征序列（行按时间升序） | `backend.quant.purged.PurgedKFold` | `purge=标签窗口`, `embargo=5` |
| 多标的按时间分组 | 同一交易日多只股票截面，不能把同一天拆进两侧 | `backend.quant.purged.PurgedGroupKFold`（`groups` 传交易日/时间组 id） | `purge`, `embargo` |
| 滚动上线 | 模拟每隔一段时间用历史窗重训参数、下一期样本外上线 | `WalkForward`（`walkforward.walk_forward`）或 `WalkForwardSplit` | 训练 2 年 / 样本外 6 月 / `purge=标签窗口` / `embargo=5` |
| 要分布 | 需要多条 OOS 回测路径的夏普分布、均值与 5% 分位（而非单一数字） | `backend.quant.cpcv.cpcv_paths` / `reconstruct_paths` | `n_groups`, `n_test_groups`（如 6 选 2 → 15 组合 / 5 路径） |

## `evaluation_times` 怎么构造

1. **单位一致**：`evaluation_times` 是每行样本的决策时点（一维非递减）。若用 `pd.Timestamp` 数组，则显式标签结束时间 `t1` 也必须是同精度时间戳；若时间轴是整数行位置，`t1` 也必须是整数位置（混用会被拒绝，防止把时间戳当大整数搜索到末尾）。
2. **交易日对齐**：日频策略用交易日时间索引（如 `df["date"]` 转为 `DatetimeIndex`），不要用自然日 `arange` 去对齐节假日跨度的时间戳。
3. **标签窗口换算**：若标签是持有 h 个交易 bar 的收益，可用整数 `purge=h`（在 bar 位置轴上形成 `[i, i+h]` 区间）；若持仓结束时间不规则，直接用 `.set_label_end_times(t1)` 传每行真实结束时间。

## 可执行自检（离线、无网络，退出码 0）

```python
import numpy as np
import pandas as pd

from backend.quant.cpcv import cpcv_paths
from backend.quant.purged import PurgedGroupKFold, PurgedKFold, WalkForwardSplit

evaluation_times = pd.date_range("2025-01-01", periods=120, freq="B").to_numpy()
X = pd.DataFrame({"feat": np.arange(120, dtype=float)}, index=evaluation_times)

# 单标的 -> PurgedKFold
tr, te = next(PurgedKFold(n_splits=5, purge=5, embargo=5).split(X))
assert not set(tr) & set(te)

# 多标的按时间分组 -> PurgedGroupKFold（每交易日 2 只标的）
times_panel = np.repeat(evaluation_times, 2)
groups = np.repeat(np.arange(len(evaluation_times)), 2)
Xp = pd.DataFrame({"feat": np.arange(len(times_panel))}, index=pd.DatetimeIndex(times_panel))
for tr_g, te_g in PurgedGroupKFold(n_splits=4, purge=5, embargo=2).set_evaluation_times(times_panel).split(Xp, groups=groups):
    assert set(groups[tr_g]).isdisjoint(set(groups[te_g]))

# 滚动上线 -> WalkForwardSplit（前向训练严格早于测试）
for tr_w, te_w in WalkForwardSplit(n_splits=3, train_size=40, test_size=15, purge=5, embargo=5).split(X):
    assert tr_w.max() < te_w.min()

# 要分布 -> CPCV（6 组选 2 -> 15 组合、5 条路径）
dist = cpcv_paths(np.sin(np.arange(300) * 0.05) * 0.002, n_groups=6, n_test_groups=2)
assert dist["n_paths"] == 5 and "p05_sharpe" in dist
```
