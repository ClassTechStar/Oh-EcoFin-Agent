"""qrun workflow YAML 三阶段工作流与安全边界（第二轮方案 §11、§2.8、§2.9#1）。"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backend.quant.workflow import load_workflow_config, run_qrun

ROOT = Path(__file__).resolve().parent.parent
BASE_YAML = {
    "version": "1.0", "name": "test_qrun", "tickers": ["600519"],
    "dataset": {"source": "synthetic", "bars": 600, "seed": 42},
    "strategy": {"name": "dual_ma", "train": {
        "metric": "sharpe",
        "param_grid": [{"fast": 5, "slow": 20}, {"fast": 10, "slow": 30}, {"fast": 15, "slow": 40}],
    }},
}


def _write_yaml(data: dict, path: Path) -> Path:
    import yaml

    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def _run_cli(config: Path, output: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "scripts/qrun.py", "--config", str(config), "--output", str(output), *extra],
        cwd=ROOT, capture_output=True, text=True, timeout=120)


# ---------- 完整三阶段工作流与 DSR/n_trials ----------

def test_qrun_full_pipeline_dirs_metrics_and_dsr(tmp_path):
    cfg_path = ROOT / "workflow.yaml"
    out = tmp_path / "qrun_out"
    res = run_qrun(cfg_path, out)
    assert res["ok"] is True and res["n_trials"] == 4

    # 三目录与约定产物全部存在且非空
    expected = [
        "train/report.json", "train/params_grid.json", "train/best_params.json",
        "trade/signals.csv", "trade/equity.csv", "trade/trades.json", "trade/summary.json",
        "test/evaluation.json", "test/metrics.json", "test/metrics_table.csv", "qrun_result.json",
    ]
    for rel in expected:
        p = out / rel
        assert p.is_file() and p.stat().st_size > 0, f"缺少产物 {rel}"

    top = json.loads((out / "qrun_result.json").read_text(encoding="utf-8"))
    train_rep = json.loads((out / "train/report.json").read_text(encoding="utf-8"))
    grid = json.loads((out / "train/params_grid.json").read_text(encoding="utf-8"))
    test_ev = json.loads((out / "test/evaluation.json").read_text(encoding="utf-8"))

    assert "dsr" in top and "dsr" in test_ev and 0.0 <= top["dsr"] <= 1.0
    assert top["psr"] == test_ev["psr"] and 0.0 <= top["psr"] <= 1.0
    # n_trials 与 train 阶段真实参数组合数完全一致
    assert top["n_trials"] == train_rep["n_trials"] == len(grid) == 4
    assert test_ev["n_trials"] == 4 and test_ev["embargo_bars"] == 5 and test_ev["executed"] is True
    assert len(top["oos_sharpe_ci"]) == 2 and top["oos_sharpe_ci"][0] <= top["oos_sharpe_ci"][1]
    assert "empirical_cross_trial_variance" in test_ev["variance_source"]

    # qlib 风格指标表键齐全
    metric_names = {r["metric"] for r in top["metrics_table"]}
    assert {"mean", "std", "annualized_return", "excess_return"} <= metric_names
    for k in ("mean", "std", "annualized_return"):
        assert k in top["risk"]

    # 段间隔离带行数（900 行：train 450, embargo 5 → trade 起 455，长度 220，test 起 680）
    df_dates = pd.bdate_range("2024-01-02", periods=900).strftime("%Y-%m-%d").tolist()
    pos = {d: i for i, d in enumerate(df_dates)}
    seg = top["segments"]
    assert pos[seg["trade"]["start_date"]] - pos[seg["train"]["end_date"]] - 1 == 5
    assert pos[seg["test"]["start_date"]] - pos[seg["trade"]["end_date"]] - 1 == 5
    assert seg["train"]["rows"] == 450 and seg["trade"]["rows"] == 220 and seg["test"]["rows"] == 220

    # CLI 端到端跑通并输出顶层 JSON 含 DSR
    cli_out = tmp_path / "cli_out"
    proc = _run_cli(cfg_path, cli_out)
    assert proc.returncode == 0, proc.stderr
    stdout_json = json.loads(proc.stdout)
    assert "dsr" in stdout_json and stdout_json["n_trials"] == 4 and (cli_out / "test/evaluation.json").is_file()


def test_qrun_repo_workflow_tickers_merged_and_trade_trade_ratio():
    cfg = load_workflow_config(ROOT / "workflow.yaml")
    assert cfg["tickers"] == ["600519", "000001", "601318", "300750", "510300"]
    assert cfg["tickers_file"] == "workflow.tickers.yaml" and cfg["benchmark"] == "510300"


def test_custom_tickers_file_merge_union_dedup(tmp_path):
    _write_yaml({"tickers": ["600519", "000001"], "benchmark": "000300"}, tmp_path / "my_tickers.yaml")
    data = {**BASE_YAML, "tickers_file": "my_tickers.yaml", "tickers": ["000001", "300750"]}
    cp = _write_yaml(data, tmp_path / "wf.yaml")
    cfg = load_workflow_config(cp)
    assert cfg["tickers"] == ["600519", "000001", "300750"]  # 文件在前 + 内联去重追加
    assert cfg["benchmark"] == "000300"


@pytest.mark.parametrize("strategy", ["dual_ma", "momentum", "factor_score", "buy_hold"])
def test_all_whitelist_strategies_run_with_true_n_trials(tmp_path, strategy):
    grid = {"dual_ma": [{"fast": 3, "slow": 10}, {"fast": 5, "slow": 15}],
            "momentum": [{"lookback": 10}, {"lookback": 20}, {"lookback": 30}],
            "factor_score": [{"fast": 5, "slow": 20, "lookback": 20}],
            "buy_hold": [{}]}[strategy]
    data = {**BASE_YAML, "strategy": {"name": strategy, "train": {"metric": "sharpe", "param_grid": grid}}}
    cp = _write_yaml(data, tmp_path / f"{strategy}.yaml")
    res = run_qrun(cp, tmp_path / f"out_{strategy}")
    assert res["ok"] is True and res["n_trials"] == len(grid)
    ev = json.loads((Path(res["dirs"]["test"]) / "evaluation.json").read_text(encoding="utf-8"))
    assert "dsr" in ev and ev["n_trials"] == len(grid)


def test_file_dataset_and_data_root_containment(tmp_path):
    data_dir = tmp_path / "market_data"
    data_dir.mkdir()
    df = pd.DataFrame({
        "date": pd.bdate_range("2023-01-02", periods=500).strftime("%Y-%m-%d"),
        "close": 100 * np.cumprod(1 + np.random.default_rng(7).normal(0.0005, 0.01, 500)),
    })
    df.to_csv(data_dir / "bars.csv", index=False)
    d = {**BASE_YAML, "dataset": {"source": "file", "path": "bars.csv"}}
    cp = _write_yaml(d, data_dir / "wf_file.yaml")  # 配置文件也在 data_root 内（允许 tickers 缺省? 提供 tickers）
    d["tickers"] = ["600519"]
    _write_yaml(d, cp)
    res = run_qrun(cp, tmp_path / "file_out", data_root=data_dir)
    assert res["ok"] is True

    # 数据文件不在 data_root 内（如位于 tmp_path 根而非 market_data）被拒绝
    df.to_csv(tmp_path / "outside.csv", index=False)
    d_bad = {**BASE_YAML, "tickers": ["600519"],
             "dataset": {"source": "file", "path": "outside.csv"}}
    cp_bad = _write_yaml(d_bad, data_dir / "wf_bad_root.yaml")
    with pytest.raises(ValueError):
        run_qrun(cp_bad, tmp_path / "bad_out", data_root=data_dir)


# ---------- 安全边界反例 ----------


def test_traversal_unknown_strategy_illegal_window_and_suffix_rejected(tmp_path):
    # 1) tickers_file ../ 路径穿越
    for bad_cfg in (
        {**BASE_YAML, "tickers_file": "../workflow.tickers.yaml"},
        {**BASE_YAML, "tickers": ["600519"], "dataset": {"source": "file", "path": "../secret.csv"}},
        {**BASE_YAML, "tickers": ["600519"], "dataset": {"source": "file", "path": "bars.exe"}},
        {**BASE_YAML, "tickers": ["600519"], "strategy": {"name": "unknown_hedge_fund_strategy"}},
        {**BASE_YAML, "strategy": {"name": "dual_ma", "train": {"param_grid": [{"fast": -5, "slow": 20}]}}},
        {**BASE_YAML, "strategy": {"name": "dual_ma", "train": {"param_grid": [{"fast": 50, "slow": 10}]}}},
        {**BASE_YAML, "strategy": {"name": "dual_ma", "train": {"param_grid": [{"fast": 1, "slow": 9999}]}}},
        {**BASE_YAML, "strategy": {"name": "momentum", "train": {"param_grid": [{"lookback": 0}]}}},
        {**BASE_YAML, "strategy": {"name": "dual_ma", "train": {"param_grid": [{"fast": 5, "evil_param": 1, "slow": 20}]}}},
    ):
        cp = _write_yaml(bad_cfg, tmp_path / "bad_wf.yaml")
        with pytest.raises(ValueError):
            load_workflow_config(cp, data_root=tmp_path)
        proc = _run_cli(cp, tmp_path / "should_not_exist")
        assert proc.returncode != 0, f"应被拒绝但成功: {bad_cfg}"

    assert not (tmp_path / "should_not_exist").exists()  # 配置非法时不创建输出目录


def test_yaml_python_tag_object_rejected_without_code_execution(tmp_path):
    marker = tmp_path / "pwned_marker.txt"
    evil_yaml = tmp_path / "evil.yaml"
    evil_yaml.write_text(
        "version: '1.0'\nname: evil\ntickers: ['600519']\n"
        f"strategy:\n  name: !!python/object/apply:builtins.open ['{marker.as_posix()}', 'w']\n",
        encoding="utf-8")
    with pytest.raises(ValueError):
        load_workflow_config(evil_yaml)
    proc = _run_cli(evil_yaml, tmp_path / "evil_out")
    assert proc.returncode != 0 and not marker.exists()

    # 源码 AST 检查：workflow.py 不存在 yaml.load(...) 调用（只允许 yaml.safe_load）
    tree = ast.parse((ROOT / "backend/quant/workflow.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "yaml":
                assert node.func.attr == "safe_load", f"禁止非 safe_load 的 YAML 调用: {node.func.attr}"


def test_output_dir_non_qrun_nonempty_overwrite_guard(tmp_path):
    target = tmp_path / "user_existing_dir"
    target.mkdir()
    (target / "keep_me.txt").write_text("用户的珍贵文件不可删除", encoding="utf-8")
    cp = _write_yaml({**BASE_YAML, "tickers": ["600519"]}, tmp_path / "ok_wf.yaml")

    # 无 --force 拒绝写入非 qrun 创建的非空目录
    with pytest.raises(ValueError):
        run_qrun(cp, target)
    proc = _run_cli(cp, target)
    assert proc.returncode != 0 and (target / "keep_me.txt").read_text(encoding="utf-8") == "用户的珍贵文件不可删除"

    # 显式 --force 后允许写入 qrun 固定产物，且不删除用户原文件
    proc_force = _run_cli(cp, target, "--force")
    assert proc_force.returncode == 0, proc_force.stderr
    assert (target / "keep_me.txt").is_file() and (target / "qrun_result.json").is_file()

    # 带 marker 的本工具目录再次直接重跑无需 --force
    proc_rerun = _run_cli(cp, target)
    assert proc_rerun.returncode == 0, proc_rerun.stderr


# ---------- 5 万行内性能实测留档 ----------


def test_50k_rows_performance_benchmark_record(tmp_path):
    import time

    data_dir = tmp_path / "perf_data"
    data_dir.mkdir()
    n = 50_000
    rng = np.random.default_rng(123)
    close = 100 * np.cumprod(1 + rng.normal(0.0002, 0.015, n))
    dates = pd.bdate_range("2005-01-03", periods=n).strftime("%Y-%m-%d")
    pd.DataFrame({"date": dates, "open": close * 0.999, "high": close * 1.005,
                  "low": close * 0.995, "close": close,
                  "volume": rng.integers(1_000_000, 5_000_000, n).astype(float)}).to_csv(
        data_dir / "bars_50k.csv", index=False)

    d = {
        "version": "1.0", "name": "perf50k", "tickers": ["600519"],
        "dataset": {"source": "file", "path": "bars_50k.csv"},
        "strategy": {"name": "dual_ma", "train": {
            "metric": "sharpe", "param_grid": [{"fast": 5, "slow": 20}, {"fast": 10, "slow": 30}]}},
        "evaluation": {"embargo_bars": 5, "n_bootstrap": 100},
    }
    cp = _write_yaml(d, data_dir / "wf50k.yaml")
    t0 = time.perf_counter()
    res = run_qrun(cp, tmp_path / "perf_out", data_root=data_dir)
    wall_s = round(time.perf_counter() - t0, 4)
    perf = res["performance"]
    assert perf["total_rows"] == 50_000 and perf["within_50k_rows"] is True
    assert perf["elapsed_ms"] > 0 and wall_s < 60.0  # 50k 行端到端远低于 60s 基准预算

    record = {
        "benchmark": "qrun_50k_rows", "executed": True, "wall_seconds_total": wall_s,
        **perf, "n_trials": res["n_trials"], "dsr": res["dsr"],
    }
    # 保存进输出目录作为测试留档，并返回供脚本落盘仓库基准记录
    (tmp_path / "perf_out" / "benchmark_50k.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    committed = ROOT / "eval/results/qrun_perf_50k.json"
    assert committed.is_file(), "缺少已提交的 5 万行性能实测留档 eval/results/qrun_perf_50k.json"
    saved = json.loads(committed.read_text(encoding="utf-8"))
    assert saved["executed"] is True and saved["total_rows"] <= 50_000 and saved["elapsed_ms"] > 0
