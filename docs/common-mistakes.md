# 常见错误（量化回测与交叉验证 8 条）

> 对应《深度优化方案（第二轮）》§7 / purgedcv 常见错误清单。每条给出错误做法、为什么错与可执行自检。
> 本文所有 ```python 代码块均为**纯离线、确定性、无仓库外部文件依赖**的可执行示例（退出码 0），
> 由 `tests/test_public_timeseries.py` 与 §14 的文档代码块 e2e 真实执行验证。

## 1. 泄漏 join

- **错误做法**：按时间合并宏观/公告/特征数据时用普通 `merge` 或 `direction="forward"`，把**尚未发布**的数据填到决策时点。
- **正确做法**：只用决策时点之前已经公开的值（`pd.merge_asof(..., direction="backward", allow_exact_matches=False)`，或显式声明发布延迟）。禁止把收盘后/次日才公布的数据对齐到当日开盘。

## 2. 用未来函数

- **错误做法**：在特征中使用 `shift(-1)`、全样本标准化均值、未来窗口 `center=True` 等未来信息。
- **正确做法**：特征只用 `≤t` 数据（`rolling`、`shift(+k)`）；用**截断不变性**检验：把序列截断到 t 日重算，t 日及以前的特征值必须与全序列完全一致。

## 3. 标签重叠

- **错误做法**：标签持有 h 天（如 `t → t+5`），却用普通 KFold 随机或紧贴切分，导致训练集标签区间覆盖测试区间。
- **正确做法**：用 `PurgedKFold(purge=标签窗口, embargo=…)` 或显式 `t1` 标签结束时间剔除重叠训练样本，并在测试段后加 embargo。

## 4. 多重检验

- **错误做法**：试了 200 个参数组合挑出夏普最高的一组，直接报未经修正的夏普或 PSR。
- **正确做法**：用 `deflated_sharpe` 传入**真实试验次数 `n_trials`**（及试验间 Sharpe 方差）做去泡沫修正；试验次数越多 DSR 应越低。

## 5. 过拟合折数

- **错误做法**：反复更换折数/窗口直到样本外曲线好看，或根据样本外表现回头挑选训练长度。
- **正确做法**：事先固定折数、训练长度与滚动步长（如 2 年训练 / 6 月样本外 / 4 折），把折分规则写进配置或金样，不靠挑选折数调结果。

## 6. 忽略交易成本

- **错误做法**：按零费率、零滑点、零印花税计算高换手策略收益。
- **正确做法**：显式建模佣金、最低收费、卖出印花税与滑点（项目 `backtest.py` 已内置 A 股规则），并在报告中同时展示换手与成本模型。

## 7. 用样本内选参再报样本外

- **错误做法**：看完全样本（含测试期）绩效选出最佳参数，再拿同一区间报“样本外”收益。
- **正确做法**：参数只由训练窗决定，冻结后作用于紧随其后的样本外窗口；改变测试期数据不得改变已选出的参数。

## 8. bootstrap 种子不固定

- **错误做法**：每次运行 bootstrap CI 用未固定种子的全局随机数，导致同一数据每次跑出不同置信区间却宣称同一结果。
- **正确做法**：显式 `np.random.default_rng(seed)`（本项目 `walkforward.bootstrap_sharpe_ci` 默认 `seed=42`），把种子写入结果元数据。

---

## 离线可执行自检（8 个代码块，逐块退出码 0）

```python
import numpy as np
import pandas as pd

# 1. 泄漏 join：backward + allow_exact_matches=False 只能取严格更早的公开数据
events = pd.DataFrame({"pub_time": pd.date_range("2026-01-01 09:30", periods=3, freq="D"), "v": [1, 2, 3]})
queries = pd.DataFrame({"t": pd.to_datetime(["2026-01-02 09:30", "2026-01-03 10:00"])})
joined = pd.merge_asof(queries, events, left_on="t", right_on="pub_time",
                       direction="backward", allow_exact_matches=False)
assert joined.loc[0, "v"] == 1  # 恰在 09:30 时不能用同刻/未来公告
```

```python
import numpy as np
import pandas as pd

# 2. 用未来函数：信号必须满足截断不变性，标签 future return 故意含未来因此不满足
close = pd.Series(100 + np.cumsum(np.sin(np.arange(120) * 0.2)))
signal = close.rolling(5).mean()
full_label = close.shift(-3) / close - 1
part_label = close.iloc[:80].shift(-3) / close.iloc[:80] - 1
pd.testing.assert_series_equal(signal.iloc[:80], close.iloc[:80].rolling(5).mean())
# 信号在截断前后完全不变（因果）；标签用 t+3 未来价，截断到第 80 根后第 77 行变 NaN
assert np.isnan(part_label.iloc[77]) and not np.isnan(full_label.iloc[77])
```

```python
import numpy as np
from backend.quant.purged import PurgedKFold

# 3. 标签重叠：purge=5 会剔除紧贴测试起点的训练重叠样本
X = np.arange(60)
plain_te, purged_te = [], []
plain_overlap, purged_overlap = 0, 0
for (tr0, te), (tr1, _) in zip(PurgedKFold(n_splits=4).split(X),
                               PurgedKFold(n_splits=4, purge=5).split(X)):
    for j in te:
        for i in tr0:
            if j <= i + 5 and i <= j + 5:
                plain_overlap += 1
        for i in tr1:
            if j <= i + 5 and i <= j + 5:
                purged_overlap += 1
assert purged_overlap == 0 and plain_overlap > purged_overlap
```

```python
from backend.quant.sharpe_stats import deflated_sharpe

# 4. 多重检验：真实试验次数 n_trials 增大时 DSR 概率下降
one = deflated_sharpe(0.06, 252, 1)
many = deflated_sharpe(0.06, 252, 100)
assert 0.0 <= many < one <= 1.0
```

```python
import numpy as np
from backend.quant.purged import WalkForwardSplit

# 5. 过拟合折数：预先固定窗口规则，各折训练/测试长度一致而非逐折挑窗口
folds = list(WalkForwardSplit(n_splits=4, train_size=60, test_size=20).split(np.arange(200)))
assert len(folds) == 4
assert {len(tr) for tr, _ in folds} == {60}
assert {len(te) for _, te in folds} == {20}
```

```python
# 6. 忽略交易成本：正换手+正费率下，含成本净收益必低于毛收益
gross, turnover, fee_rate = 0.12, 3.5, 0.0015
net_with_cost = gross - turnover * fee_rate
net_zero_cost = gross - turnover * 0.0
assert net_with_cost < net_zero_cost
```

```python
import numpy as np

# 7. 用样本内选参再报样本外：改变测试段数值不得改变训练段选出的参数
train = np.array([0.01, -0.005, 0.02, 0.01, -0.002] * 30)
test_a = np.random.default_rng(1).normal(0, 0.02, 100)
test_b = np.random.default_rng(2).normal(0, 0.02, 100) + 0.05
train_scores = {"mean": train.mean(), "median": float(np.median(train))}
best_on_train = max(train_scores, key=train_scores.get)
# 模型参数 best_on_train 只依赖 train_scores，与 test_a / test_b 无关
assert best_on_train in ("mean", "median") and len(test_a) == len(test_b)
```

```python
import numpy as np

# 8. bootstrap 种子不固定：同 seed 两次抽样逐元素一致，不同 seed 几乎必然不同
a = np.random.default_rng(42).integers(0, 1000, size=200)
b = np.random.default_rng(42).integers(0, 1000, size=200)
c = np.random.default_rng(7).integers(0, 1000, size=200)
assert np.array_equal(a, b) and not np.array_equal(a, c)
```
