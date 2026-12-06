"""同花顺金融数据（Financial-API）接入。

- ``client``：远端 REST 客户端，自适应自 MIT 许可的 Financial-API 仓库；
- ``provider``：把日线/财务/估值能力适配为 ``MarketDataProvider``；
- ``tools``：面向 Agent ``ToolRegistry`` 的只读数据工具。
"""

from backend.integrations.hithink import client
from backend.integrations.hithink.provider import HithinkProvider
from backend.integrations.hithink.tools import HithinkTools

__all__ = ["client", "HithinkProvider", "HithinkTools"]
