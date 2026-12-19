"""工具注册金样（深度优化 §10.1，AppContext.wire 拆分的安全网）：各设置下注册的工具集合、顺序与属性不变。"""

from __future__ import annotations

import gc
import json
import os
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

import pytest

from backend.app import AppContext
from scripts.verify_capability_matrix import hermetic_settings

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "golden" / "tools.json"
GOLDEN_NOTE = "拆分 AppContext.wire 前的工具注册金样（深度优化 §10.1）；由 tests/test_tool_registry_contract.py 守护。"

#: 各设置变体：点号路径 → 值（`env.` 前缀表示环境变量）
VARIANTS = {
    "default": {},
    "sandbox": {"sandbox.enabled": True},
    "hithink": {"hithink.enabled": True},
    "full": {"sandbox.enabled": True, "hithink.enabled": True},
    "android": {"env.FINAGENT_PLATFORM": "android"},
}


def wired(tmp_dir: str, overrides: dict[str, object], setenv: Callable[[str, str], None]) -> AppContext:
    """按变体建上下文并完成工具注册（不启动应用、不联网）。"""
    settings = hermetic_settings(tmp_dir)
    for dotted, value in overrides.items():
        if dotted.startswith("env."):
            setenv(dotted[4:], str(value))
        else:
            owner, attr = dotted.rsplit(".", 1)
            setattr(getattr(settings, owner), attr, value)
    ctx = AppContext(settings)
    ctx.wire()
    return ctx


def tool_inventory(ctx: AppContext) -> list[dict]:
    """按注册顺序列出工具及其影响执行方式的属性（描述文案不进金样）。"""
    return [
        {
            "name": spec.name,
            "compressor": spec.compressor,
            "parallel_safe": spec.parallel_safe,
            "side_effect": spec.side_effect,
            "confirmation": spec.confirmation,
            "timeout_seconds": spec.timeout_seconds,
        }
        for spec in (ctx.registry.get(name) for name in ctx.registry.names())
    ]


def inventory_diff(actual: list[dict], expected: list[dict]) -> tuple[list[dict], list[dict]]:
    """对比两份工具清单，返回（实际多出的, 实际缺少的）。"""
    added = [row for row in actual if row not in expected]
    removed = [row for row in expected if row not in actual]
    return added, removed


def write_golden(path: Path) -> dict[str, list[dict]]:
    """把各变体的工具清单写成金样文件（只在工具有意增减时使用，并随提交说明原因）。"""
    variants = {}
    for name, overrides in VARIANTS.items():
        tmp = tempfile.mkdtemp(prefix="tools-golden-")
        try:
            variants[name] = tool_inventory(wired(tmp, overrides, os.environ.__setitem__))
        finally:
            gc.collect()
            shutil.rmtree(tmp, ignore_errors=True)
            for dotted in overrides:
                if dotted.startswith("env."):
                    os.environ.pop(dotted[4:], None)
    text = json.dumps({"note": GOLDEN_NOTE, "variants": variants}, ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8")
    return variants


def load_golden() -> dict:
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


@pytest.mark.parametrize("variant", VARIANTS)
def test_tool_registry_matches_golden(tmp_path, monkeypatch, variant):
    actual = tool_inventory(wired(str(tmp_path), VARIANTS[variant], monkeypatch.setenv))
    expected = load_golden()["variants"][variant]
    added, removed = inventory_diff(actual, expected)
    assert not added and not removed, (
        f"「{variant}」设置下的工具注册与金样不一致——新增：{added}；缺失：{removed}。"
        "拆分 AppContext.wire 不得改变注册的工具；工具是有意增减时，重新生成 tests/golden/tools.json "
        "并在提交说明里写明原因。"
    )
    assert [row["name"] for row in actual] == [row["name"] for row in expected], "注册顺序也须保持"


def test_golden_covers_every_variant_and_default_starts_with_market_tools():
    golden = load_golden()
    assert set(golden["variants"]) == set(VARIANTS)
    names = [row["name"] for row in golden["variants"]["default"]]
    assert names[:7] == [
        "get_quote", "get_kline", "get_financial", "get_valuation",
        "get_indicator", "search_news", "get_correlation",
    ]
    assert names[-3:] == ["analysis_modules", "analysis_run", "report_compose"]


def test_inventory_diff_points_out_added_and_removed_tools():
    base = load_golden()["variants"]["default"]
    assert [row["name"] for row in inventory_diff([*base, base[0] | {"name": "ghost"}], base)[0]] == ["ghost"]
    assert [row["name"] for row in inventory_diff(base[:-1], base)[1]] == ["report_compose"]


def test_variants_differ_only_in_the_optional_tools():
    """沙箱、同花顺与 Android 的裁剪互不串扰：各自的增减只落在自己的工具上。"""
    names = {v: [row["name"] for row in rows] for v, rows in load_golden()["variants"].items()}
    assert set(names["sandbox"]) - set(names["default"]) == {"run_sandbox_code"}
    assert set(names["hithink"]) - set(names["default"]) == {
        "hithink_market", "hithink_financials", "hithink_fund",
        "hithink_derivatives", "hithink_special", "hithink_news",
    }
    assert set(names["default"]) - set(names["android"]) == {
        "run_backtest", "walk_forward", "factor_analysis", "portfolio_optimize", "get_alpha_signals",
    }
    assert set(names["full"]) == set(names["sandbox"]) | set(names["hithink"])


def test_write_golden_reproduces_the_committed_file(tmp_path):
    out = tmp_path / "tools.json"
    write_golden(out)
    assert out.read_text(encoding="utf-8") == GOLDEN.read_text(encoding="utf-8")
