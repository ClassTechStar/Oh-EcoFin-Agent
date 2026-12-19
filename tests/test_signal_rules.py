"""规则表驱动的策略工厂（深度优化 §10.1，S1-T09）：登记一行即可新增策略。"""

from __future__ import annotations

import pytest

from backend.quant import strategies


def test_rule_table_covers_every_registered_strategy_kind():
    assert set(strategies.SIGNAL_RULES) == {"macd", "rsi", "bollinger", "boll", "grid"}
    for kind, rule in strategies.SIGNAL_RULES.items():
        assert rule.sizing in strategies.SIZING_RULES, kind
        assert rule.risk in strategies.RISK_RULES, kind
        if kind == "grid":
            assert rule.mode == "grid" and rule.entry is None and rule.exit_signal is None
        else:
            assert rule.mode == "directional"
            assert callable(rule.setup) and callable(rule.entry) and callable(rule.exit_signal)


def test_unknown_kind_is_rejected_with_clear_error():
    with pytest.raises(ValueError, match="未登记的信号规则"):
        strategies.build_signal_strategy("not_a_strategy", "600519", {})


def test_build_returns_lazy_backtrader_strategy(monkeypatch):
    import backtrader as bt

    klass = strategies.build_signal_strategy(
        "macd", "600519", {"fast": 8, "slow": 21, "signal": 5})
    assert issubclass(klass, bt.Strategy)


def test_registering_one_rule_makes_a_new_strategy_buildable(monkeypatch):
    """新增策略 = 在 SIGNAL_RULES 登记一行（指标 / 入场 / 出场 / 仓位 / 风控都可复用既有实现）。"""
    import backtrader as bt

    monkeypatch.setitem(
        strategies.SIGNAL_RULES, "macd_fast",
        strategies.SignalRule(strategies._setup_macd, strategies._entry_macd,
                              strategies._exit_macd, "all_in"))
    klass = strategies.build_signal_strategy(
        "macd_fast", "000001", {"fast": 5, "slow": 13, "signal": 4})
    assert issubclass(klass, bt.Strategy)


def test_sizing_and_risk_registries_are_pluggable(monkeypatch):
    calls = []

    def fake_sizing(strategy):
        calls.append(strategy.p.symbol)
        return 100

    monkeypatch.setitem(strategies.SIZING_RULES, "fake", fake_sizing)
    assert strategies.SIZING_RULES["fake"] is fake_sizing
    assert set(strategies.RISK_RULES) >= {"daily_limit"}
    assert callable(strategies.RISK_RULES["daily_limit"])
    # 规则引用的名字必须在注册表里可解析
    for rule in strategies.SIGNAL_RULES.values():
        strategies.SIZING_RULES[rule.sizing]
        strategies.RISK_RULES[rule.risk]
