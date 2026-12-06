"""密钥四级读取：环境变量 → Windows 凭据管理器(keyring) → 本地 .env → AES-256 加密库。

任一级命中即用；四级皆空 → 启动时明确报错指引，
绝不把"无密钥"伪装成"模型故障"。
加密库（设置页填入，AES-256-GCM 落库）优先级最低：
环境变量/keyring 属显式机器配置，仍然覆盖 UI 保存值。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.security.secret_store import SecretStore

logger = logging.getLogger(__name__)

KEYRING_SERVICE = "oh-ecofin-agent"

ENV_FALLBACK_FILE = Path(__file__).resolve().parent.parent.parent / ".env"

#: 密钥名 → 环境变量名映射
KEY_ENV_MAP = {
    "glm_key": "FINAGENT_GLM_KEY",
    "deepseek_key": "FINAGENT_DEEPSEEK_KEY",
    "bocha_key": "FINAGENT_BOCHA_KEY",
    "zhipu_search_key": "FINAGENT_ZHIPU_SEARCH_KEY",
    "lan_token": "FINAGENT_LAN_TOKEN",
    # 同花顺金融数据沿用上游统一变量名，便于与 Financial-API 共用凭据
    "hithink_finance_api_key": "HITHINK_FINANCE_API_KEY",
}


def _read_dotenv(key: str) -> str:
    """从项目根 .env 读取（开发兜底；生产/答辩机走 keyring）。"""
    if not ENV_FALLBACK_FILE.exists():
        return ""
    for line in ENV_FALLBACK_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip()
    return ""


def load_key(name: str, store: SecretStore | None = None) -> str:
    """四级读取（按优先级）：env → keyring → .env → AES-256 加密库。命中即返回。"""
    env_name = KEY_ENV_MAP.get(name, f"FINAGENT_{name.upper()}")
    val = os.environ.get(env_name, "").strip()
    if val:
        return val
    try:
        import keyring

        val = (keyring.get_password(KEYRING_SERVICE, name) or "").strip()
        if val:
            return val
    except Exception:  # keyring 后端不可用（Linux 无 dbus 等）→ 静默降级
        logger.debug("keyring 不可用，跳过 %s", name)
    val = _read_dotenv(env_name)
    if val:
        return val
    if store is not None:
        try:
            return store.get_secret(name)
        except Exception:  # 加密库异常不应拖垮读取链
            logger.exception("AES 密钥库读取失败: %s", name)
    return ""


def missing_required_keys(store: SecretStore | None = None) -> list[str]:
    """返回缺失的关键密钥名（启动健康检查用）。"""
    required = ["glm_key", "deepseek_key"]
    return [k for k in required if not load_key(k, store)]
