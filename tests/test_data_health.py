"""数据健康红黄绿检查（第二轮方案 §11）。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from backend.quant.data_health import (
    check_data_health,
    check_single_health,
    merge_thresholds,
    synthetic_bad_data,
)
from backend.quant.fixtures import synthetic_ohlcv

ROOT = Path(__file__).resolve().parent.parent


def _by_check(res: dict, name: str) -> dict:
    return next(c for c in res["checks"] if c["name"] == name)


def _run_cli(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "scripts/check_data_health.py", *args],
                          cwd=ROOT, capture_output=True, text=True, timeout=60)


def test_clean_synthetic_green_and_cli_zero_exit(tmp_path):
    df = synthetic_ohlcv(days=250, seed=42)
    res = check_data_health(df)
    assert res["status"] == "green" and res["label"] == "绿" and res["ok"] is True
    assert all(c["status"] == "green" for c in res["symbols"][0]["checks"])
    assert res["issues"] == []

    proc = _run_cli(["--synthetic-clean"])
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["status"] == "green" and out["label"] == "绿"


def test_known_bad_data_red_and_cli_nonzero_exit(tmp_path):
    data = synthetic_bad_data()
    res = check_data_health(data)
    assert res["status"] == "red" and res["label"] == "红" and res["ok"] is False
    assert res["summary"]["red"] >= 1 and len(res["issues"]) >= 4
    names = {i["check"] for i in res["issues"]}
    assert {"price_jump", "suspension", "duplicate_date"} <= names

    proc = _run_cli(["--synthetic-bad"])
    assert proc.returncode != 0
    out = json.loads(proc.stdout)
    assert out["status"] == "red" and out["ok"] is False

    # 写入 CSV 通过 --input 读取同样报红
    csv_path = tmp_path / "bad.csv"
    data["600519"].to_csv(csv_path, index=False)
    json_out = tmp_path / "report.json"
    proc2 = _run_cli(["--input", str(csv_path), "--json-out", str(json_out)])
    assert proc2.returncode != 0
    saved = json.loads(json_out.read_text(encoding="utf-8"))
    assert saved["status"] == "red"


def test_missing_and_threshold_adjustability():
    df = synthetic_ohlcv(days=200, seed=3)
    tiny = df.copy()
    tiny.loc[0, "close"] = None  # 1/1000 = 0.1% > warn 0 → 黄（低于红 2%）
    r_tiny = check_single_health(tiny)
    assert _by_check(r_tiny, "missing")["status"] == "yellow"

    heavy = df.copy()
    heavy.loc[10:15, "close"] = None  # 6/1000 = 0.6% → 默认黄；自定义红阈值 0.5% 后变红
    assert _by_check(check_single_health(heavy), "missing")["status"] == "yellow"
    custom = check_single_health(heavy, thresholds={"missing_red_ratio": 0.005})
    assert _by_check(custom, "missing")["status"] == "red"  # 阈值可调生效

    very_bad = df.copy()
    very_bad.loc[:20, "close"] = None  # ~3.4% 默认 >2% 红
    assert _by_check(check_single_health(very_bad), "missing")["status"] == "red"


def test_price_and_volume_jump_levels_and_custom_thresholds():
    df = synthetic_ohlcv(days=120, seed=9)
    warn_jump = df.copy()
    warn_jump.loc[50, "close"] = warn_jump.loc[49, "close"] * 1.24  # +24% >20% 黄、<30% 红
    assert _by_check(check_single_health(warn_jump), "price_jump")["status"] == "yellow"

    red_jump = df.copy()
    red_jump.loc[50, "close"] = red_jump.loc[49, "close"] * 1.50  # +50% 红
    assert _by_check(check_single_health(red_jump), "price_jump")["status"] == "red"

    strict_price = check_single_health(warn_jump, thresholds={"price_jump_warn": 0.10, "price_jump_red": 0.15})
    assert _by_check(strict_price, "price_jump")["status"] == "red"

    vwarn = df.copy()
    med_v = float(vwarn["volume"].median())
    vwarn.loc[60, "volume"] = med_v * 7  # >5 倍黄
    assert _by_check(check_single_health(vwarn), "volume_jump")["status"] == "yellow"
    vred = vwarn.copy()
    vred.loc[60, "volume"] = med_v * 40  # >10 倍红
    assert _by_check(check_single_health(vred), "volume_jump")["status"] == "red"


def test_suspension_and_duplicates_and_thresholds():
    df = synthetic_ohlcv(days=120, seed=4)
    sus5 = df.copy()
    sus5.loc[30:34, "volume"] = 0.0
    sus5.loc[30:34, "close"] = sus5.loc[29, "close"]  # 连续 5 日零量且价不变 → 黄
    r5 = _by_check(check_single_health(sus5), "suspension")
    assert r5["status"] == "yellow" and r5["max_suspension_days"] == 5 and r5["suspension_segments"]

    # 阈值改为 min_days=6 后 5 日段不再报警 → 绿
    r5_custom = _by_check(check_single_health(sus5, thresholds={"suspension_min_days": 6}), "suspension")
    assert r5_custom["status"] == "green"

    sus12 = df.copy()
    sus12.loc[30:41, "volume"] = 0.0
    sus12.loc[30:41, "close"] = sus12.loc[29, "close"]  # 12 日 ≥10 → 红
    assert _by_check(check_single_health(sus12), "suspension")["status"] == "red"

    dup = pd.concat([df, df.iloc[[3]]], ignore_index=True)
    assert _by_check(check_single_health(dup), "duplicate_date")["status"] == "red"


def test_multi_symbol_panel_and_dict_and_invalid_inputs(tmp_path):
    clean = synthetic_ohlcv(days=120, seed=1)
    bad = synthetic_bad_data()["600519"]
    res = check_data_health({"AAA": clean, "BBB": bad})
    assert res["status"] == "red" and res["summary"]["green"] == 1 and res["summary"]["red"] == 1

    panel = pd.concat([clean.assign(symbol="AAA"), bad.assign(symbol="BBB")], ignore_index=True)
    res2 = check_data_health(panel)
    assert len(res2["symbols"]) == 2 and res2["status"] == "red"

    with pytest.raises(ValueError):
        merge_thresholds({"unknown_threshold": 1})
    with pytest.raises(ValueError):
        check_single_health(pd.DataFrame())

    bad_suffix = tmp_path / "input.txt"
    bad_suffix.write_text("not csv", encoding="utf-8")
    assert _run_cli(["--input", str(bad_suffix)]).returncode != 0
