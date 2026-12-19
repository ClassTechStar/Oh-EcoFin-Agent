"""实盘启用双保险（深度优化 §8，S5-T08）：设置页二次确认 + 配置文件签名。

缺任一条件时实盘保持关闭；签名使用环境变量 FINAGENT_LIVE_SIGNING_SECRET 计算的 HMAC-SHA256，
签名对象为 execution 的实盘关键字段（broker_kind/account_id/qmt_path/http_base_url 等，绝不含 token）。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from typing import Any

LIVE_CONFIRM_PHRASE = "ENABLE_LIVE_TRADING"
SIGNING_ENV = "FINAGENT_LIVE_SIGNING_SECRET"


class LiveEnableError(ValueError):
    """实盘启用缺少二次确认或配置签名。"""


def live_payload(execution: Any) -> dict:
    return {
        "live_enabled": bool(getattr(execution, "live_enabled", False)),
        "broker_kind": str(getattr(execution, "broker_kind", "") or "").strip().lower(),
        "account_id": str(getattr(execution, "account_id", "") or ""),
        "qmt_path": str(getattr(execution, "qmt_path", "") or ""),
        "qmt_session_id": int(getattr(execution, "qmt_session_id", 0) or 0),
        "http_base_url": str(getattr(execution, "http_base_url", "") or ""),
    }


def canonical_payload(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sign_live_config(payload: dict, secret: str) -> str:
    if not secret:
        raise LiveEnableError("缺少签名密钥，无法签名实盘配置")
    return hmac.new(secret.encode("utf-8"), canonical_payload(payload).encode("utf-8"),
                    hashlib.sha256).hexdigest()


def verify_live_config(execution: Any, *, confirmation: str = "",
                       secret: str | None = None) -> tuple[bool, list[str]]:
    """返回 (是否允许实盘, 缺失条件列表)。缺二次确认或签名无效 → 保持关闭。"""
    reasons: list[str] = []
    if not bool(getattr(execution, "live_enabled", False)):
        return False, ["execution.live_enabled=false"]
    if str(confirmation or getattr(execution, "live_confirm_phrase", "") or "").strip() != LIVE_CONFIRM_PHRASE:
        reasons.append("缺少设置页二次确认口令")
    expected = str(getattr(execution, "live_signature", "") or "").strip()
    if not expected:
        reasons.append("缺少配置文件签名 live_signature")
    else:
        key = secret if secret is not None else os.getenv(SIGNING_ENV, "")
        if not key:
            reasons.append("缺少签名校验密钥（FINAGENT_LIVE_SIGNING_SECRET）")
        else:
            actual = sign_live_config(live_payload(execution), key)
            if not hmac.compare_digest(actual, expected):
                reasons.append("配置文件签名不匹配")
    return (not reasons), reasons


def assert_live_allowed(execution: Any, *, confirmation: str = "",
                        secret: str | None = None) -> None:
    ok, reasons = verify_live_config(execution, confirmation=confirmation, secret=secret)
    if not ok:
        raise LiveEnableError("实盘未启用：" + "；".join(reasons))
