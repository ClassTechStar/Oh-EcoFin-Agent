"""不可变策略版本（深度优化 §12.2）：策略变更走「发布新不可变版本」。

策略定义（名称 + 参数 + 规则哈希）登记在 strategy_policies 表：
- 同一 (strategy_id, policy_version) 一旦发布不可覆盖，定义不同直接拒绝；
- 修改策略必须发布新的版本号；
- 回测结果与实盘/仿真委托都记录 policy_version，供按版本复现与留痕。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from backend.db import Database

DEFAULT_POLICY_VERSION = "v1"

#: 内置策略的当前不可变版本（策略代码变更时同步升版并发布新版本）。
VERSION_BY_STRATEGY: dict[str, str] = {
    "dual_ma": "v1",
    "macd": "v1",
    "rsi": "v1",
    "bollinger": "v1",
    "boll": "v1",
    "grid": "v1",
    "agent": "v1",
    "manual": "v1",
}


class PolicyImmutableError(ValueError):
    """试图覆盖已发布的不可变策略版本。"""


def policy_version_for(strategy: str) -> str:
    return VERSION_BY_STRATEGY.get(str(strategy or ""), DEFAULT_POLICY_VERSION)


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def definition_hash(definition: dict) -> str:
    payload = json.dumps(definition or {}, ensure_ascii=False, sort_keys=True,
                         default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def publish_policy(db: Database, strategy_id: str, definition: dict,
                   *, policy_version: str | None = None) -> dict:
    """发布不可变策略版本；同版本同定义幂等，同版本不同定义拒绝覆盖。"""
    version = str(policy_version or policy_version_for(strategy_id))
    digest = definition_hash(definition)
    existing = db.query_one(
        "SELECT * FROM strategy_policies WHERE strategy_id=? AND policy_version=?",
        (strategy_id, version))
    if existing:
        if existing.get("definition_hash") != digest:
            raise PolicyImmutableError(
                f"策略 {strategy_id} 的版本 {version} 已发布且不可变更；请发布新版本号")
        return dict(existing)
    db.execute(
        "INSERT INTO strategy_policies(strategy_id, policy_version, definition_hash,"
        " definition_json, created_at) VALUES(?,?,?,?,?)",
        (strategy_id, version, digest,
         json.dumps(definition or {}, ensure_ascii=False, sort_keys=True, default=str),
         _now()))
    return dict(db.query_one(
        "SELECT * FROM strategy_policies WHERE strategy_id=? AND policy_version=?",
        (strategy_id, version)))


def get_policy(db: Database, strategy_id: str,
               policy_version: str | None = None) -> dict | None:
    version = str(policy_version or policy_version_for(strategy_id))
    row = db.query_one(
        "SELECT * FROM strategy_policies WHERE strategy_id=? AND policy_version=?",
        (strategy_id, version))
    return dict(row) if row else None


def list_policies(db: Database, strategy_id: str = "") -> list[dict]:
    if strategy_id:
        rows = db.query(
            "SELECT * FROM strategy_policies WHERE strategy_id=? ORDER BY policy_version",
            (strategy_id,))
    else:
        rows = db.query(
            "SELECT * FROM strategy_policies ORDER BY strategy_id, policy_version")
    return [dict(row) for row in rows]
