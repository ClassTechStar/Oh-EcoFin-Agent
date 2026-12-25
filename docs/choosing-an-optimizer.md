# 按约束与目标选择优化器（choosing-an-optimizer）

> 来源：《深度优化方案（第二轮）》§2.3#8、§2.4#7、§13 与 `backend/quant/optimizer_modes.py::SUPPORTED_MODES`。
> 固定映射：**先看风险等级与硬约束 → 再看观点/尾部风险/相关性 → 最后对比不同测度下的权重差异**。
> 所有优化器共享 A 股 T+1、涨跌停、成本与合规上限（R1–R5 权益/单票/行业集中度），`SUPPORTED_MODES` 共 8 种确定性 mode，另有 `mode="auto"` 选择树。

## 决策树

```mermaid
flowchart TD
    Q{风险等级与硬约束?}
    Q -->|R1 或权益上限 0| BOND["保守固收 / 现金类<br/>固定权重或 min_volatility<br/>合规校验 equity_cap=0"]
    Q -->|已有上期权重 w_prev 且换手预算紧| TO["min_turnover<br/>Σ|w-w_prev| ≤ max_turnover"]
    Q -->|要求有效持仓数 ≤ N| MA["max_assets<br/>限制非零标的数"]
    Q -->|有明确多空/辩论观点与 P·Q·Ω| BL["bl（Black-Litterman）<br/>观点来自课堂辩论标识"]
    Q -->|关注尾部损失而非方差| CV["cvar（EfficientCVaR）<br/>beta=0.95 历史收益分布"]
    Q -->|标的数 ≥5 且高相关/需去协方差求逆| H{相关性形态与层次}
    H -->|高相关行业簇| HERC["herc（层次等风险贡献）"]
    H -->|一般多资产层次风险平价| HRP["hrp（层次风险平价）"]
    Q -->|无额外观点与换手约束| MV{目标函数取向?}
    MV -->|最大化单位风险收益| MS["max_sharpe（Ledoit-Wolf）"]
    MV -->|最小化波动/回撤缓冲| MVOL["min_volatility"]
    BOND --> CHECK["统一合规四项 + 换手/成本核对"]
    TO --> CHECK
    MA --> CHECK
    BL --> CHECK
    CV --> CHECK
    HERC --> CHECK
    HRP --> CHECK
    MS --> CHECK
    MVOL --> CHECK
```

## 八种 mode 与适用边界（对应 `SUPPORTED_MODES`）

| mode | 目标 / 核心输入 | 何时优先 | 常见误用 |
|---|---|---|---|
| `max_sharpe` | 最大化 `(μ-rf)/σ`，默认 Ledoit-Wolf 收缩协方差 | 无观点、无换手约束、对标有效前沿课堂基线 | 把组合权重当真实预测，忽略估计误差 |
| `min_volatility` | 最小化 `wᵀΣw` | 波动敏感、R1/R2 防守演示 | 只求最低波动却忽略收益与行业集中度 |
| `min_turnover` | 相对 `w_prev` 控制换手 | 上期持仓已知且有明确换手预算 | 未传 `w_prev`/`max_turnover` 仍期待低换手 |
| `max_assets` | 限制有效持仓数量 | 标的池大但课堂希望聚焦少数代表标的 | 与单票上限叠加后可行域为空（需扩大标的池） |
| `cvar` | `EfficientCVaR.min_cvar()` 尾部损失 | 关注极端下跌与厚尾风险 | 历史样本过短导致尾部估计不稳 |
| `bl` | 观点矩阵 P、观点收益 Q、置信度 Ω（可由四 Agent/辩论共识转换） | 有可解释观点并需与均衡先验融合 | Ω 设过小导致完全被观点支配；观点未标课堂来源 |
| `hrp` | 相关距离层次聚类 + 递归风险平价 | 不信任 μ̂、协方差近奇异 | 误以为 HRP 是所有资产等权 |
| `herc` | 层次等风险贡献（含风险测度族） | 高相关行业簇下的风险贡献均衡 | 聚类距离度量敏感，需做稳健性对照 |

## 与风险等级的对应（教学推荐）

| 等级 | 权益类参考上限 | 推荐起点 | 禁止类 |
|---|---|---|---|
| R1 | 0% | 固定国债/货币防守组合 | 任何股票类敞口、杠杆 |
| R2 | 10% | 固收+小仓位低波 / `min_volatility` | 高弹性趋势与集中成长 |
| R3 | 35% | 核心卫星 `max_sharpe` 或 `hrp` 对照 | 权益超上限的观点驱动组合 |
| R4 | 45% | `bl`（有课堂观点）或 `min_turnover`（有换手约束） | 忽略成本的高频改仓 |
| R5 | 50% | `cvar`/`herc`/动量对照 | 突破适当性红线的集中押注 |

## 可执行自检（离线、无网络，退出码 0）

```python
import numpy as np
import pandas as pd

from backend.quant.optimizer_modes import SUPPORTED_MODES
from backend.quant.optimizer_selection import select_optimizer

assert len(SUPPORTED_MODES) == 8
tree = select_optimizer("R4", 6, "medium", has_views=True)
assert tree["recommended_mode"] in SUPPORTED_MODES
assert tree["reason"]
```
