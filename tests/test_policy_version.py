"""S3-T04：策略不可变版本 policy_version（回测与委托引用版本号）。"""

from __future__ import annotations

import pytest

from backend.db import Database
from backend.execution.models import OrderRequest
from backend.execution.store import ExecutionStore
from backend.quant.backtest import run_backtest
from backend.quant.fixtures import synthetic_ohlcv
from backend.quant.policy import (
    PolicyImmutableError,
    get_policy,
    list_policies,
    policy_version_for,
    publish_policy,
)


def test_policy_version_is_immutable_and_requires_new_version(tmp_path):
    db = Database(tmp_path / "policy.db")
    first = publish_policy(db, "macd", {"fast": 12, "slow": 26, "signal": 9})
    assert first["policy_version"] == "v1"
    assert publish_policy(db, "macd", {"signal": 9, "slow": 26, "fast": 12}) == first
    with pytest.raises(PolicyImmutableError, match="不可变更"):
        publish_policy(db, "macd", {"fast": 8, "slow": 21, "signal": 5})
    second = publish_policy(db, "macd", {"fast": 8, "slow": 21, "signal": 5},
                            policy_version="v2")
    assert second["policy_version"] == "v2"
    assert [row["policy_version"] for row in list_policies(db, "macd")] == ["v1", "v2"]
    assert get_policy(db, "macd")["policy_version"] == "v1"  # 默认引用当前登记版本
    assert get_policy(db, "macd", "v2")["definition_hash"] == second["definition_hash"]


def test_backtest_result_carries_policy_version_for_reproducibility():
    df = synthetic_ohlcv(120, seed=11)
    out = run_backtest(df, "600519", strategy="macd")
    assert out["ok"] is True
    assert out["policy_version"] == policy_version_for("macd") == "v1"
    again = run_backtest(df, "600519", strategy="macd")
    assert again["policy_version"] == out["policy_version"]
    assert again["metrics"] == out["metrics"]
    dual = run_backtest(df, "600519", strategy="dual_ma")
    assert dual["policy_version"] == "v1"


def test_order_request_and_execution_store_persist_policy_version(tmp_path):
    db = Database(tmp_path / "policy.db")
    store = ExecutionStore(db)
    order = OrderRequest(strategy_id="agent", policy_version="v1", symbol="600519",
                         side="buy", qty=100, price=10.0)
    assert order.policy_version == "v1"
    store.save_order(order, "filled")
    row = db.query_one("SELECT strategy_id, policy_version FROM orders WHERE id=?",
                       (order.id,))
    assert row["strategy_id"] == "agent" and row["policy_version"] == "v1"
    default_order = OrderRequest(strategy_id="manual", symbol="600519", side="buy",
                                 qty=100, price=10.0)
    assert default_order.policy_version == "v1"
