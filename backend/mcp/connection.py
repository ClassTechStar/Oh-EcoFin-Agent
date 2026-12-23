"""MCP 连接配置（深度优化 §4.2「连接页」，§13）：只给入口与路径，绝不含密钥。

桌面端「设置 → 连接 AI 客户端」复制的是这份 stdio 配置；收到的路径必须与仓库里
`scripts/mcp_server.py` 的真实入口一致（契约测试锁定）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from backend.engine.prompts import DISCLAIMER
from backend.platform import is_android

ROOT = Path(__file__).resolve().parent.parent.parent
RELEASES_URL = "https://github.com/ClassTechStar/Oh-EcoFin-Agent/releases/latest"


def stdio_client_config(project_root: str | Path | None = None,
                        python_executable: str | Path | None = None) -> dict:
    """生成 Claude Desktop / Cursor 通用的 MCP stdio 配置（env 为空，不含任何密钥）。"""
    root = Path(project_root or ROOT).resolve()
    if python_executable is not None:
        python = Path(python_executable)
    elif os.name == "nt":
        python = root / ".venv" / "Scripts" / "python.exe"
    else:
        python = root / ".venv" / "bin" / "python"
    script = root / "scripts" / "mcp_server.py"
    return {
        "mcpServers": {
            "oh-ecofin-agent": {
                "command": str(python),
                "args": [str(script)],
                "env": {},
            }
        }
    }


def connection_payload(platform: str | None = None, *,
                       supervisor_status: dict | None = None) -> dict:
    """`GET /api/mcp/connection` 响应体；Web / 安卓前端据此显示「本端无 MCP」。

    附加 ``external_supervisor`` 只读状态负载（默认空配置外部客户端监督器，与 config_json 的
    本服务 stdio 只读 MCP 配置相互独立，不写入 config_json 以保持可复制配置纯净无密钥）。
    """
    from backend.mcp.supervisor import ExternalMcpSupervisor

    end_platform = platform if platform is not None else ("android" if is_android() else "desktop")
    available = end_platform == "desktop"
    config = stdio_client_config()
    ext_status = supervisor_status if supervisor_status is not None else ExternalMcpSupervisor().status()
    return {
        "available": available,
        "platform": end_platform,
        "config": config,
        "config_json": json.dumps(config, ensure_ascii=False, indent=2),
        "readonly_tools": True,
        "contains_secrets": False,
        "notice": "仅暴露只读数据工具；配置不含任何 API Key / 密钥。",
        "external_supervisor": ext_status,
        "download_url": RELEASES_URL,
        "disclaimer": DISCLAIMER,
    }
