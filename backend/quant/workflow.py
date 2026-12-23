"""qrun 三阶段量化工作流（第二轮方案 §11：dataset → train → trade → test）。

安全纪律：
- 只用 ``yaml.safe_load``（禁止 yaml.load 与 !!python 标签对象）；Pydantic ``extra='forbid'`` 严格 schema；
- 策略白名单 dual_ma / momentum / factor_score / buy_hold；窗口参数有界整数且 fast < slow；
- tickers_file 与 dataset.path 拒绝 ``..`` 路径穿越；文件数据后缀限 .csv/.parquet/.json 且须位于允许数据根目录内；
- 输出目录若非 qrun 创建且非空则拒绝覆盖（须显式 --force），写入只覆盖本工具固定产物文件名（不删除用户文件）。
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from backend.quant.backtest import simulate_weight_backtest
from backend.quant.fixtures import synthetic_ohlcv
from backend.quant.research_metrics import (
    signal_dual_ma,
    signal_factor_score,
    signal_momentum,
)
from backend.quant.sharpe_stats import summarize_sharpe_significance

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ALLOWED_STRATEGIES: tuple[str, ...] = ("dual_ma", "momentum", "factor_score", "buy_hold")
ALLOWED_DATA_SUFFIXES = {".csv", ".parquet", ".json"}
MARKER_NAME = ".oh_ecofin_qrun"
_SUBDIRS = ("train", "trade", "test")

DEFAULT_PARAM_GRIDS: dict[str, list[dict]] = {
    "dual_ma": [{"fast": 5, "slow": 20}, {"fast": 10, "slow": 30},
                {"fast": 15, "slow": 45}, {"fast": 20, "slow": 60}],
    "momentum": [{"lookback": 10}, {"lookback": 20}, {"lookback": 40}],
    "factor_score": [{"fast": 5, "slow": 20, "lookback": 20},
                     {"fast": 10, "slow": 30, "lookback": 30}],
    "buy_hold": [{}],
}
_TICKER_RE = re.compile(r"^[A-Za-z0-9.]{1,20}$")


# ---------- Pydantic 严格 schema ----------


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DatasetSection(_StrictModel):
    source: Literal["synthetic", "file"] = "synthetic"
    path: str = ""
    symbol: str = "600519"
    seed: int = Field(42, ge=0)
    bars: int = Field(900, ge=120, le=50000)
    start: str = ""
    end: str = ""
    train_ratio: float = Field(0.5, gt=0.0, lt=0.8)
    trade_ratio: float = Field(0.25, gt=0.0, lt=0.5)


class TrainSection(_StrictModel):
    param_grid: list[dict] | None = Field(default=None, min_length=1, max_length=50)
    metric: Literal["sharpe", "annual_return", "total_return"] = "sharpe"


class TradeParamsSection(_StrictModel):
    params: dict = Field(default_factory=dict)


class StrategySection(_StrictModel):
    name: Literal["dual_ma", "momentum", "factor_score", "buy_hold"]
    train: TrainSection = Field(default_factory=TrainSection)
    trade: TradeParamsSection = Field(default_factory=TradeParamsSection)


class BacktestSection(_StrictModel):
    execution_price: Literal["t1_open"] = "t1_open"
    fee_rate: float = Field(0.0003, ge=0.0, le=0.05)
    max_folds: int = Field(4, ge=1, le=10)


class EvaluationSection(_StrictModel):
    embargo_bars: int = Field(5, ge=0, le=120)
    n_bootstrap: int = Field(400, ge=100, le=5000)


class WorkflowSpec(_StrictModel):
    version: str = "1.0"
    name: str = Field("qrun_workflow", max_length=80, pattern=r"^[A-Za-z0-9_.\-]+$")
    tickers_file: str | None = None
    tickers: list[str] = Field(default_factory=list, max_length=500)
    dataset: DatasetSection = Field(default_factory=DatasetSection)
    strategy: StrategySection
    backtest: BacktestSection = Field(default_factory=BacktestSection)
    evaluation: EvaluationSection = Field(default_factory=EvaluationSection)

    @field_validator("tickers_file")
    @classmethod
    def _check_tickers_file(cls, v: str | None) -> str | None:
        if v is None:
            return None
        _assert_relative_no_traversal(v, allowed_suffixes={".yaml", ".yml"})
        return v

    @field_validator("tickers")
    @classmethod
    def _check_tickers(cls, v: list[str]) -> list[str]:
        for t in v:
            if not _TICKER_RE.fullmatch(str(t)):
                raise ValueError(f"非法标的代码: {t!r}")
        return v


# ---------- 安全路径与 YAML 加载 ----------


def _assert_relative_no_traversal(raw: str, *, allowed_suffixes: set[str]) -> None:
    s = str(raw or "")
    if not s or ".." in Path(s).parts or Path(s).is_absolute():
        raise ValueError(f"路径非法或包含 .. 路径穿越: {raw!r}")
    if Path(s).suffix.lower() not in allowed_suffixes:
        raise ValueError(f"文件后缀不允许: {raw!r}（限 {sorted(allowed_suffixes)}）")


def load_yaml_safe(path: Path) -> dict:
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"YAML 文件不存在: {p}")
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ValueError(f"YAML 解析失败（仅允许安全 YAML，禁止自定义标签对象）: {e}") from e
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"YAML 顶层必须是键值映射: {p}")
    return data


def _validate_grid_params(strategy: str, raw_params: dict) -> dict:
    if not isinstance(raw_params, dict):
        raise ValueError("param_grid 每一项必须是参数 dict")
    defaults = {"dual_ma": {"fast": 5, "slow": 20}, "momentum": {"lookback": 20},
                "factor_score": {"fast": 5, "slow": 20, "lookback": 20}, "buy_hold": {}}[strategy]
    unknown = set(raw_params) - set(defaults)
    if unknown:
        raise ValueError(f"{strategy} 不支持的参数键: {sorted(unknown)}")
    merged = {**defaults, **raw_params}
    for k, v in merged.items():
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError(f"参数 {k} 必须是整数，收到 {v!r}")
        lo, hi = 1, 500
        if k == "slow":
            lo = 2
        elif k == "lookback":
            lo = 2 if strategy == "factor_score" else 1
        if not lo <= v <= hi:
            raise ValueError(f"参数 {k}={v} 超出允许窗口范围 [{lo}, {hi}]")
    if strategy in ("dual_ma", "factor_score") and merged["fast"] >= merged["slow"]:
        raise ValueError(f"{strategy} fast({merged['fast']}) 必须小于 slow({merged['slow']})")
    return merged


def _resolve_tickers_file(config_dir: Path, tickers_file: str) -> tuple[list[str], str]:
    base = config_dir.resolve()
    rel = Path(tickers_file)
    target = (base / rel).resolve()
    if not target.is_relative_to(base):
        raise ValueError(f"tickers_file 越界: {tickers_file!r}")
    data = load_yaml_safe(target)
    raw_list = data.get("tickers")
    if not isinstance(raw_list, list) or not raw_list:
        raise ValueError(f"{tickers_file} 必须包含非空 tickers 列表")
    tickers = []
    for t in raw_list:
        ts = str(t).strip()
        if not _TICKER_RE.fullmatch(ts):
            raise ValueError(f"tickers_file 中非法标的代码: {t!r}")
        tickers.append(ts)
    bench = str(data.get("benchmark") or tickers[0])
    return tickers, bench


def load_workflow_config(config_path: str | Path, *, data_root: Path | None = None) -> dict:
    """加载并严格校验 workflow YAML + 合并 tickers_file 标的池（返回规范化 dict）。"""
    cp = Path(config_path).resolve()
    raw = load_yaml_safe(cp)
    try:
        spec = WorkflowSpec.model_validate(raw)
    except ValidationError as e:
        raise ValueError(f"workflow 配置 schema 校验失败: {e}") from e

    merged_tickers: list[str] = []
    bench = ""
    if spec.tickers_file:
        file_tickers, bench = _resolve_tickers_file(cp.parent, spec.tickers_file)
        merged_tickers.extend(file_tickers)
    for t in spec.tickers:
        if t not in merged_tickers:
            merged_tickers.append(t)
    merged_tickers = list(dict.fromkeys(merged_tickers))
    if not merged_tickers:
        raise ValueError("标的池为空：请在 tickers_file 或 workflow.tickers 中提供 tickers")

    ds = spec.dataset
    if ds.train_ratio + ds.trade_ratio >= 1.0:
        raise ValueError("dataset.train_ratio + trade_ratio 必须小于 1（留出 test 段）")
    if ds.source == "file":
        _assert_relative_no_traversal(ds.path, allowed_suffixes=ALLOWED_DATA_SUFFIXES)
        data_path = _resolve_data_file(cp.parent, ds.path, data_root=data_root)
    else:
        data_path = None

    strat = spec.strategy.name
    grid = spec.strategy.train.param_grid
    clean_grid = ([_validate_grid_params(strat, p) for p in grid] if grid is not None
                  else [dict(p) for p in DEFAULT_PARAM_GRIDS[strat]])
    trade_over = _validate_grid_params(strat, spec.strategy.trade.params) \
        if spec.strategy.trade.params else None

    out = spec.model_dump(mode="json")
    out["tickers"] = merged_tickers
    out["benchmark"] = bench or merged_tickers[0]
    out["config_dir"] = str(cp.parent)
    out["_resolved_data_path"] = str(data_path) if data_path else ""
    out["strategy"]["train"]["param_grid"] = clean_grid
    out["strategy"]["trade"]["resolved_params"] = trade_over
    return out


def _resolve_data_file(config_dir: Path, rel: str, *, data_root: Path | None) -> Path:
    base = Path(data_root).resolve() if data_root else Path(config_dir).resolve()
    target = (base / rel).resolve()
    if not target.is_relative_to(base):
        raise ValueError(f"dataset.path 越出允许数据根目录: {rel!r}（允许根 {base}）")
    if not target.is_file():
        raise ValueError(f"dataset.path 文件不存在: {target}")
    return target


# ---------- 输出目录防覆盖与数据加载 ----------


def _prepare_output_dir(output_dir: Path, *, force: bool) -> Path:
    out = Path(output_dir).resolve()
    existed_nonempty = out.is_dir() and any(out.iterdir())
    marker = out / MARKER_NAME
    if existed_nonempty and not marker.is_file() and not force:
        raise ValueError(
            f"输出目录非空且非 qrun 创建（防覆盖保护）: {out}；确认写入请显式加 --force")
    out.mkdir(parents=True, exist_ok=True)
    for sub in _SUBDIRS:
        (out / sub).mkdir(exist_ok=True)
    marker.write_text(json.dumps({"schema": "oh-ecofin-qrun-dir/v1"}), encoding="utf-8")
    return out


def _load_dataset(cfg: dict) -> pd.DataFrame:
    ds = cfg["dataset"]
    if ds["source"] == "synthetic":
        df = synthetic_ohlcv(days=int(ds["bars"]), seed=int(ds["seed"]))
    else:
        p = Path(cfg["_resolved_data_path"])
        suffix = p.suffix.lower()
        if suffix == ".csv":
            df = pd.read_csv(p)
        elif suffix == ".parquet":
            df = pd.read_parquet(p)
        else:
            raw = json.loads(p.read_text(encoding="utf-8"))
            df = pd.DataFrame(raw)
    if df is None or df.empty or "close" not in df.columns:
        raise ValueError("数据集为空或缺少 close 列")
    if "date" not in df.columns:
        df["date"] = pd.bdate_range("2024-01-02", periods=len(df)).strftime("%Y-%m-%d")
    df = df.sort_values("date").reset_index(drop=True)
    if ds["start"]:
        df = df[df["date"].astype(str) >= str(ds["start"])]
    if ds["end"]:
        df = df[df["date"].astype(str) <= str(ds["end"])]
    df = df.reset_index(drop=True)
    if "open" not in df.columns:
        df["open"] = df["close"]
    if "high" not in df.columns:
        df["high"] = df[["open", "close"]].max(axis=1)
    if "low" not in df.columns:
        df["low"] = df[["open", "close"]].min(axis=1)
    if "volume" not in df.columns:
        df["volume"] = 1.0
    if len(df) < 120:
        raise ValueError(f"数据集行数过少: {len(df)}（至少 120 行以切分 train/trade/test）")
    return df


# ---------- 策略信号与三阶段执行 ----------


def _signal_for(strategy: str, df: pd.DataFrame, params: dict) -> pd.Series:
    if strategy == "dual_ma":
        return signal_dual_ma(df, fast=int(params.get("fast", 5)), slow=int(params.get("slow", 20)))
    if strategy == "momentum":
        return signal_momentum(df, lookback=int(params.get("lookback", 20)))
    if strategy == "factor_score":
        return signal_factor_score(df, fast=int(params.get("fast", 5)),
                                   slow=int(params.get("slow", 20)),
                                   lookback=int(params.get("lookback", 20)))
    return pd.Series(1.0, index=df.index, name="target_weight")


def _backtest_window(full_df: pd.DataFrame, start_i: int, end_i: int, strategy: str,
                     params: dict, fee_rate: float) -> dict:
    """信号在完整前缀 [0:end_i] 上计算（预热只用过去数据），截取 [start_i:end_i] 回测。"""
    prefix = full_df.iloc[:end_i]
    w = _signal_for(strategy, prefix, params)
    sub = full_df.iloc[start_i:end_i]
    w_sub = w.reindex(sub.index)
    return simulate_weight_backtest(sub, w_sub, execution_price="t1_open", fee_rate=fee_rate)


def _periodic_sharpe(returns: list[float]) -> float:
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 2 or float(np.std(r, ddof=1)) == 0.0:
        return 0.0
    return float(np.mean(r) / np.std(r, ddof=1))


def _bootstrap_sharpe_ci(returns: list[float], n_boot: int, seed: int = 42) -> list[float]:
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 20:
        return [0.0, 0.0]
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(int(n_boot)):
        sample = rng.choice(r, size=len(r), replace=True)
        vals.append(_periodic_sharpe(sample.tolist()))
    lo, hi = np.percentile(vals, [2.5, 97.5])
    return [round(float(lo), 4), round(float(hi), 4)]


def _run_train_stage(df: pd.DataFrame, cfg: dict, train_end: int, folds: int,
                     fee_rate: float, out_dir: Path) -> dict:
    st = cfg["strategy"]
    grid = st["train"]["param_grid"]
    metric = st["train"]["metric"]
    fold_count = max(1, min(int(folds), int(cfg["backtest"]["max_folds"])))
    # 按连续块切分 train 段为 fold_count 个时间折（各折互不重叠）
    bounds = np.linspace(0, train_end, fold_count + 1, dtype=int)
    results = []
    for idx, params in enumerate(grid):
        fold_sharpes, fold_metrics = [], []
        for f in range(fold_count):
            a, b = int(bounds[f]), int(bounds[f + 1])
            if b - a < 15:
                continue
            sim = _backtest_window(df, a, b, st["name"], params, fee_rate)
            fold_sharpes.append(float(sim["metrics"]["sharpe"]))
            fold_metrics.append(sim["metrics"])
        full_sim = _backtest_window(df, 0, train_end, st["name"], params, fee_rate)
        cv_score = float(np.mean(fold_sharpes)) if fold_sharpes else float("-inf")
        results.append({
            "grid_index": idx, "params": params, "cv_sharpe": round(cv_score, 6),
            "fold_sharpes": [round(x, 4) for x in fold_sharpes],
            "folds_executed": len(fold_sharpes),
            "train_full_metrics": full_sim["metrics"],
            "trial_periodic_sharpe": _periodic_sharpe(full_sim["daily_returns"]),
            "score": cv_score,
        })
    best = max(results, key=lambda r: (r["score"], -r["grid_index"]))
    best_params = best["params"]
    summary = {
        "ok": True, "stage": "train", "strategy": st["name"], "selection_metric": metric,
        "folds_executed": fold_count, "n_trials": len(results), "n_param_combinations": len(results),
        "best_params": best_params, "best_cv_sharpe": round(best["cv_sharpe"], 6),
        "start_date": str(df["date"].iloc[0])[:10], "end_date": str(df["date"].iloc[train_end - 1])[:10],
        "rows": int(train_end), "grid_results": results,
    }
    (out_dir / "params_grid.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "best_params.json").write_text(
        json.dumps(best_params, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def _run_trade_stage(df: pd.DataFrame, cfg: dict, start_i: int, end_i: int,
                     fee_rate: float, out_dir: Path) -> dict:
    st = cfg["strategy"]
    params = st["trade"]["resolved_params"] or st.get("best_params_for_run", {})
    sim = _backtest_window(df, start_i, end_i, st["name"], params, fee_rate)
    sub = df.iloc[start_i:end_i]
    w = _signal_for(st["name"], df.iloc[:end_i], params).reindex(sub.index)
    sig_df = pd.DataFrame({
        "date": sub["date"].astype(str).values,
        "close": sub["close"].astype(float).values,
        "signal_weight": w.to_numpy(dtype=float),
        "exec_weight": np.concatenate([[0.0], w.to_numpy(dtype=float)[:-1]]),
    })
    sig_df.to_csv(out_dir / "signals.csv", index=False)
    eq_df = pd.DataFrame(sim["equity_curve"])
    eq_df.to_csv(out_dir / "equity.csv", index=False)
    (out_dir / "trades.json").write_text(
        json.dumps(sim["trades"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {
        "ok": True, "stage": "trade", "params": params, "metrics": sim["metrics"],
        "execution_price": "t1_open", "n_trades": len(sim["trades"]),
        "start_date": str(sub["date"].iloc[0])[:10], "end_date": str(sub["date"].iloc[-1])[:10],
        "rows": int(len(sub)), "final_equity": sim["final_equity"],
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {**summary, "daily_returns": sim["daily_returns"]}


def _run_test_stage(df: pd.DataFrame, cfg: dict, start_i: int, end_i: int,
                    n_trials: int, trial_sharpes: list[float], best_params: dict,
                    fee_rate: float, out_dir: Path) -> dict:
    st = cfg["strategy"]
    sim = _backtest_window(df, start_i, end_i, st["name"], best_params, fee_rate)
    bench_sim = _backtest_window(df, start_i, end_i, "buy_hold", {}, fee_rate)
    r = np.asarray(sim["daily_returns"], dtype=float)
    rb = np.asarray(bench_sim["daily_returns"], dtype=float)
    excess = r - rb
    ann_strat = float(np.mean(r) * 244) if len(r) else 0.0
    ann_bench = float(np.mean(rb) * 244) if len(rb) else 0.0
    ex_mean_ann = float(np.mean(excess) * 244) if len(excess) else 0.0
    ex_std_ann = float(np.std(excess, ddof=1) * math.sqrt(244)) if len(excess) > 1 else 0.0
    risk = {
        "mean": round(float(np.mean(excess) * 244), 6) if len(excess) else 0.0,
        "std": round(ex_std_ann, 6),
        "annualized_return": round(ann_strat, 6),
        "max_drawdown": sim["metrics"]["max_drawdown"],
        "information_ratio": round(ex_mean_ann / ex_std_ann, 4) if ex_std_ann > 0 else 0.0,
        "sharpe": sim["metrics"]["sharpe"],
    }
    metrics_table = [
        {"metric": "mean", "strategy": risk["mean"], "benchmark": 0.0, "excess": risk["mean"]},
        {"metric": "std", "strategy": risk["std"], "benchmark": 0.0, "excess": risk["std"]},
        {"metric": "annualized_return", "strategy": round(ann_strat, 6),
         "benchmark": round(ann_bench, 6), "excess": round(ann_strat - ann_bench, 6)},
        {"metric": "excess_return", "strategy": round(ann_strat - ann_bench, 6),
         "benchmark": 0.0, "excess": round(ann_strat - ann_bench, 6)},
    ]
    mdf = pd.DataFrame(metrics_table)
    mdf.to_csv(out_dir / "metrics_table.csv", index=False)
    (out_dir / "metrics.json").write_text(json.dumps(
        {"risk": risk, "mean": risk["mean"], "std": risk["std"],
         "annualized_return": risk["annualized_return"],
         "excess_return": round(ann_strat - ann_bench, 6), "table": metrics_table},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    emb = int(cfg["evaluation"]["embargo_bars"])
    sig = summarize_sharpe_significance(
        sim["daily_returns"], n_trials, trial_sharpes=trial_sharpes)
    ci = _bootstrap_sharpe_ci(sim["daily_returns"], int(cfg["evaluation"]["n_bootstrap"]))
    evaluation = {
        "ok": True, "stage": "test", "executed": True,
        "reason": "离线样本外评估已执行（非模型预测指标）",
        "psr": sig["psr"], "dsr": sig["dsr"], "n_trials": n_trials, "embargo_bars": emb,
        "n_obs": sig["n_obs"], "sr_periodic": sig["sr_periodic"], "sr_annual": sig["sr_annual"],
        "variance_source": sig["variance_source"],
        "oos_sharpe_ci": ci, "sharpe_ci": ci, "ci_low": ci[0], "ci_high": ci[1],
        "metrics": sim["metrics"], "benchmark_metrics": bench_sim["metrics"],
        "risk": risk, "mean": risk["mean"], "std": risk["std"],
        "annualized_return": risk["annualized_return"],
        "excess_return": round(ann_strat - ann_bench, 6),
        "metrics_table": metrics_table,
        "start_date": str(df["date"].iloc[start_i])[:10], "end_date": str(df["date"].iloc[end_i - 1])[:10],
        "rows": int(end_i - start_i),
    }
    (out_dir / "evaluation.json").write_text(
        json.dumps(evaluation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return evaluation


# ---------- 一键工作流入口 ----------


def resolve_effective_max_folds(*, settings=None, explicit_max_folds: int | None = None,
                                config_max_folds: int = 4) -> int:
    """合并显式上限、配置上限与 settings.quant.max_folds（low_end 下严格封顶为 2）。"""
    raw = int(explicit_max_folds) if explicit_max_folds is not None else int(config_max_folds)
    qcfg = getattr(settings, "quant", None) if settings is not None else None
    if qcfg is not None:
        raw = min(raw, int(getattr(qcfg, "max_folds", raw)))
    if raw < 1:
        raise ValueError(f"有效 max_folds 必须 ≥1，当前 {raw}")
    return raw


def run_qrun(config_path: str | Path, output_dir: str | Path, *, force: bool = False,
             data_root: Path | None = None, max_folds: int | None = None,
             settings=None) -> dict:
    """一键执行 dataset → train → trade → test 四段，输出三目录产物与含 DSR 的顶层 JSON。"""
    t0 = time.perf_counter()
    cfg = load_workflow_config(config_path, data_root=data_root)
    out = _prepare_output_dir(Path(output_dir), force=force)
    df = _load_dataset(cfg)
    n = len(df)
    emb = int(cfg["evaluation"]["embargo_bars"])
    train_end = int(n * float(cfg["dataset"]["train_ratio"]))
    trade_end = int(n * (float(cfg["dataset"]["train_ratio"]) + float(cfg["dataset"]["trade_ratio"])))
    trade_start = train_end + emb
    test_start = trade_end + emb
    if test_start >= n - 20 or trade_start >= trade_end - 10:
        raise ValueError(f"样本 {n} 行在隔离带 embargo={emb} 下不足以切分 train/trade/test 三段")

    max_folds_eff = resolve_effective_max_folds(
        settings=settings, explicit_max_folds=max_folds,
        config_max_folds=int(cfg["backtest"]["max_folds"]))
    fee_rate = float(cfg["backtest"]["fee_rate"])

    train_res = _run_train_stage(df, cfg, train_end, max_folds_eff, fee_rate, out / "train")
    best_params = train_res["best_params"]
    cfg["strategy"]["best_params_for_run"] = best_params
    trade_res = _run_trade_stage(df, cfg, trade_start, trade_end, fee_rate, out / "trade")
    test_res = _run_test_stage(
        df, cfg, test_start, n, int(train_res["n_trials"]),
        [float(r["trial_periodic_sharpe"]) for r in train_res["grid_results"]],
        best_params, fee_rate, out / "test")

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 3)
    summary = {
        "ok": True, "executed": True, "workflow": cfg["name"],
        "strategy": cfg["strategy"]["name"], "best_params": best_params,
        "tickers": cfg["tickers"], "tickers_merged_count": len(cfg["tickers"]),
        # 顶层 DSR / PSR / n_trials 直出（与 test/evaluation.json 一致）
        "psr": test_res["psr"], "dsr": test_res["dsr"], "n_trials": int(train_res["n_trials"]),
        "embargo_bars": emb, "oos_sharpe_ci": test_res["oos_sharpe_ci"],
        "n_bootstrap": int(cfg["evaluation"]["n_bootstrap"]),
        "metrics_table": test_res["metrics_table"], "risk": test_res["risk"],
        "excess_return": test_res["excess_return"], "annualized_return": test_res["annualized_return"],
        "execution_price": "t1_open",
        "segments": {
            "train": {"start_date": train_res["start_date"], "end_date": train_res["end_date"], "rows": train_res["rows"]},
            "trade": {"start_date": trade_res["start_date"], "end_date": trade_res["end_date"], "rows": trade_res["rows"]},
            "test": {"start_date": test_res["start_date"], "end_date": test_res["end_date"], "rows": test_res["rows"]},
            "embargo_gap_bars": emb,
        },
        "folds_executed": train_res["folds_executed"], "max_folds_limit": max_folds_eff,
        "dirs": {"train": str(out / "train"), "trade": str(out / "trade"), "test": str(out / "test")},
        "performance": {
            "elapsed_ms": elapsed_ms, "total_rows": int(n),
            "rows_per_sec": round(n / max(elapsed_ms / 1000.0, 1e-6), 1),
            "within_50k_rows": bool(n <= 50000),
        },
        "artifacts": {
            "train": ["train/report.json", "train/params_grid.json", "train/best_params.json"],
            "trade": ["trade/signals.csv", "trade/equity.csv", "trade/trades.json", "trade/summary.json"],
            "test": ["test/evaluation.json", "test/metrics.json", "test/metrics_table.csv"],
            "top": ["qrun_result.json"],
        },
        "disclaimer": "教学演示，不构成投资建议；样本外结果依赖历史数据与给定成本模型。",
    }
    (out / "qrun_result.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary
