"""装配注册表（深度优化 §10.1、§5.3）：各域路由表的构建顺序，`create_app` 与门禁脚本共用这一份。

启动阶段标注在各域的 `wire_*` 里（`RouteTable.stage`），这里只负责按挂载顺序把它们建出来；
`scripts/verify_capability_matrix.py` 据此核对「实际挂载了哪些域、应用路由是否全部来自这些表」。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from backend.api.advisor import wire_advisor
from backend.api.agent import wire_agent
from backend.api.audit import wire_audit
from backend.api.core import CoreDeps, wire_core
from backend.api.data import wire_data
from backend.api.documents import wire_documents
from backend.api.extraction import wire_extraction
from backend.api.llm import wire_llm
from backend.api.reports import wire_reports
from backend.api.routing import RouteTable
from backend.api.trading import wire_trading

if TYPE_CHECKING:
    from backend.app import AppContext
    from backend.config import Settings

__all__ = ["build_tables", "mounted_domains"]


def build_tables(ctx: AppContext, settings: Settings, deps: CoreDeps) -> list[RouteTable]:
    """按挂载顺序构建全部域的路由表（core 必须在最前：健康检查、中间件与 lifespan 都在它里面）。"""
    return [
        wire_core(ctx, settings, deps),
        wire_llm(ctx, settings, deps),
        wire_data(ctx, settings),
        wire_documents(ctx, settings),
        wire_extraction(ctx, settings),
        wire_agent(ctx, settings),
        wire_trading(ctx, settings),
        wire_advisor(ctx, settings),
        wire_reports(ctx),
        wire_audit(ctx),
    ]


def mounted_domains(tables: list[RouteTable]) -> dict[str, str]:
    """装配注册表的只读视图：域名 → 启动阶段（按挂载顺序；域名重复即说明注册表被改坏了）。"""
    domains: dict[str, str] = {}
    for table in tables:
        if table.name in domains:
            raise ValueError(f"装配注册表里域名重复：{table.name}")
        domains[table.name] = table.stage
    return domains
