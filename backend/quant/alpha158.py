"""Alpha158 风格因子库与安全表达式引擎（第二轮方案 §11）。

说明：本库**参考 qlib Alpha158 表达式风格，非复现其数据集**；全部 158 条表达式为纯 pandas 因果计算，
分三组：rolling_stats（滚动统计，58 条）、time_series（时序，50 条）、price_volume（量价，50 条）。

安全边界：
- AST 严格白名单解释器（绝不调用内建 eval/exec）：禁止一切属性访问（ast.Attribute）、下标、lambda、
  dunder 标识符、非白名单函数、关键字参数与非常量窗口；滚动窗口必须为整数常量且 ≤500。
- 所有算子只用 `shift(n>=0)` 与向后 `rolling`（无负向位移、无 bfill），截断未来行情后历史因子逐列不变。
"""

from __future__ import annotations

import ast
import math
import operator as _op
import re
from typing import Any

import numpy as np
import pandas as pd

ALPHA158_NOTE = "参考 qlib Alpha158 表达式风格，非复现其数据集"
GROUPS: tuple[str, ...] = ("rolling_stats", "time_series", "price_volume")
MAX_WINDOW = 500
MAX_AST_NODES = 200
MAX_POWER_EXP = 6.0

_DATA_FIELDS = frozenset({"open", "high", "low", "close", "volume", "amount", "vwap"})
_FUNC_ARITY: dict[str, tuple[int, int]] = {
    "Ref": (2, 2), "Mean": (2, 2), "Std": (2, 2), "Var": (2, 2), "Sum": (2, 2),
    "Max": (2, 2), "Min": (2, 2), "Delta": (2, 2), "Roc": (2, 2), "Corr": (3, 3),
    "Cov": (3, 3), "Slope": (2, 2), "Rsquare": (2, 2), "Resi": (2, 2), "Abs": (1, 1),
    "Log": (1, 1), "Power": (2, 2), "If": (3, 3),
}
_WINDOW_POS: dict[str, int] = {
    "Ref": 1, "Mean": 1, "Std": 1, "Var": 1, "Sum": 1, "Max": 1, "Min": 1,
    "Delta": 1, "Roc": 1, "Corr": 2, "Cov": 2, "Slope": 1, "Rsquare": 1, "Resi": 1,
}
_MIN_WINDOW: dict[str, int] = {
    "Ref": 0, "Mean": 1, "Sum": 1, "Max": 1, "Min": 1, "Delta": 1, "Roc": 1,
    "Std": 2, "Var": 2, "Corr": 2, "Cov": 2, "Slope": 2, "Rsquare": 2, "Resi": 2,
}
_ALLOWED_NODE_TYPES = (
    ast.Expression, ast.Constant, ast.Name, ast.BinOp, ast.UnaryOp, ast.Compare, ast.Call,
)
_BIN_OPS = {
    ast.Add: _op.add, ast.Sub: _op.sub, ast.Mult: _op.mul, ast.Div: _op.truediv,
}
_CMP_OPS = {
    ast.Gt: _op.gt, ast.Lt: _op.lt, ast.GtE: _op.ge, ast.LtE: _op.le,
    ast.Eq: _op.eq, ast.NotEq: _op.ne,
}


# ---------- AST 白名单校验 ----------


def _validate_window_arg(fname: str, arg: ast.AST) -> None:
    if (not isinstance(arg, ast.Constant) or isinstance(arg.value, bool)
            or not isinstance(arg.value, int)):
        raise ValueError(f"{fname} 的窗口参数必须是整数常量: {ast.dump(arg)[:80]}")
    w = int(arg.value)
    min_w = _MIN_WINDOW.get(fname, 1)
    if w < min_w or w > MAX_WINDOW:
        raise ValueError(f"{fname} 窗口 {w} 超出允许范围 [{min_w}, {MAX_WINDOW}]")


def _validate_call(node: ast.Call) -> None:
    if not isinstance(node.func, ast.Name):
        raise ValueError("禁止方法/属性调用，只能调用白名单函数")
    fname = node.func.id
    if fname not in _FUNC_ARITY:
        raise ValueError(f"函数不在白名单内: {fname!r}")
    if node.keywords:
        raise ValueError(f"{fname} 不允许关键字参数")
    lo, hi = _FUNC_ARITY[fname]
    if not lo <= len(node.args) <= hi:
        raise ValueError(f"{fname} 参数个数须为 {lo}（收到 {len(node.args)}）")
    if fname in _WINDOW_POS:
        _validate_window_arg(fname, node.args[_WINDOW_POS[fname]])
    if fname == "Power" and isinstance(node.args[1], ast.Constant):
        if abs(float(node.args[1].value)) > MAX_POWER_EXP:
            raise ValueError(f"Power 指数绝对值不能超过 {MAX_POWER_EXP}")


def _validate_special_node(node: ast.AST) -> None:
    if isinstance(node, ast.Constant):
        v = node.value
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise ValueError(f"只允许有限数值常量: {v!r}")
        return
    if isinstance(node, ast.Name):
        if node.id.startswith("__"):
            raise ValueError(f"禁止 dunder 标识符: {node.id!r}")
        # Name 作为数据字段引用时必须在基础行情字段集合内；作为 Call.func 由 _validate_call 校验
        if node.id not in _DATA_FIELDS:
            raise ValueError(f"未知字段/标识符（非行情基础列或白名单函数）: {node.id!r}")


def validate_expression(expr: str) -> ast.Expression:
    """把 qlib 风格 `$close` 归一为 `close` 后解析并做严格 AST 白名单校验，返回语法树。"""
    if not isinstance(expr, str) or not expr.strip():
        raise ValueError("表达式不能为空")
    clean = re.sub(r"\$([A-Za-z_]\w*)", r"\1", expr.strip())
    if len(clean) > 4000:
        raise ValueError("表达式过长（>4000 字符）")
    try:
        tree = ast.parse(clean, mode="eval")
    except SyntaxError as e:
        raise ValueError(f"表达式语法非法: {e.msg}") from e
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_AST_NODES:
        raise ValueError(f"AST 节点数 {len(nodes)} 超过上限 {MAX_AST_NODES}")
    call_func_ids = {id(n.func) for n in nodes if isinstance(n, ast.Call)}
    for node in nodes:
        if isinstance(node, ast.expr):
            _validate_expr_node(node, call_func_ids)
    return tree


def _validate_binop_node(node: ast.BinOp) -> None:
    if type(node.op) is ast.Pow:  # noqa: E721
        _validate_pow_constant(node.right)
        return
    if type(node.op) not in _BIN_OPS:  # noqa: E721
        raise ValueError(f"二元运算不在白名单: {type(node.op).__name__}")


def _validate_expr_node(node: ast.expr, call_func_ids: set[int]) -> None:
    if type(node) not in _ALLOWED_NODE_TYPES:  # noqa: E721 - 精确类型白名单（拒绝子类逃逸）
        raise ValueError(f"AST 节点类型未在白名单: {type(node).__name__}（禁止属性/下标/lambda 等）")
    if isinstance(node, ast.Call):
        _validate_call(node)
        return
    if isinstance(node, ast.Constant) or (
            isinstance(node, ast.Name) and id(node) not in call_func_ids):
        _validate_special_node(node)
        return
    if isinstance(node, ast.Name):
        if node.id not in _FUNC_ARITY:
            raise ValueError(f"未知函数标识符: {node.id!r}")
        return
    if isinstance(node, ast.BinOp):
        _validate_binop_node(node)
        return
    if isinstance(node, ast.UnaryOp):
        if type(node.op) not in (ast.UAdd, ast.USub):  # noqa: E721
            raise ValueError(f"一元运算不在白名单: {type(node.op).__name__}")
        return
    if isinstance(node, ast.Compare):
        if (len(node.ops) != 1 or len(node.comparators) != 1
                or type(node.ops[0]) not in _CMP_OPS):  # noqa: E721
            raise ValueError("仅允许单个比较运算（> < >= <= == !=）")


def _validate_pow_constant(right: ast.AST) -> None:
    if not isinstance(right, ast.Constant) or isinstance(right.value, bool):
        raise ValueError("Power `**` 指数必须是数值常量")
    if abs(float(right.value)) > MAX_POWER_EXP:
        raise ValueError(f"`**` 指数绝对值不能超过 {MAX_POWER_EXP}")


# ---------- 因果算子实现（纯 pandas/numpy，零负向位移） ----------


def _series(x: Any, index: pd.Index) -> pd.Series:
    if isinstance(x, pd.Series):
        return x.reindex(index).astype(float) if x.dtype != object else pd.to_numeric(x, errors="coerce")
    return pd.Series(float(x), index=index, dtype=float)


def _clean(s: pd.Series) -> pd.Series:
    return s.replace([np.inf, -np.inf], np.nan)


def _ramp(s: pd.Series) -> pd.Series:
    return pd.Series(np.arange(len(s), dtype=float), index=s.index)


def _op_rolling(fname: str, args: list[Any], index: pd.Index) -> pd.Series:
    s = _series(args[0], index)
    if fname == "Ref":
        return s.shift(int(args[1]))
    w = int(args[-1])
    if fname == "Mean":
        return s.rolling(w, min_periods=w).mean()
    if fname == "Std":
        return s.rolling(w, min_periods=w).std(ddof=1)
    if fname == "Var":
        return s.rolling(w, min_periods=w).var(ddof=1)
    if fname == "Sum":
        return s.rolling(w, min_periods=w).sum()
    if fname == "Max":
        return s.rolling(w, min_periods=w).max()
    if fname == "Min":
        return s.rolling(w, min_periods=w).min()
    if fname == "Delta":
        return s - s.shift(w)
    if fname == "Roc":
        return _clean(s / s.shift(w) - 1.0)
    if fname in ("Corr", "Cov"):
        return _pair_stat(fname, s, _series(args[1], index), int(args[2]))
    # Slope / Rsquare / Resi：对窗口内时间横轴 0..w-1 的滚动线性回归
    ramp = _ramp(s)
    cov_rx = s.rolling(w, min_periods=w).cov(ramp, ddof=1)
    var_x = ramp.rolling(w, min_periods=w).var(ddof=1)
    slope = _clean(cov_rx / var_x)
    if fname == "Slope":
        return slope
    if fname == "Rsquare":
        return s.rolling(w, min_periods=w).corr(ramp) ** 2
    mean_y = s.rolling(w, min_periods=w).mean()
    return _clean(s - (mean_y + slope * (w - 1) / 2.0))


def _pair_stat(fname: str, x: pd.Series, y: pd.Series, w: int) -> pd.Series:
    if fname == "Corr":
        return _clean(x.rolling(w, min_periods=w).corr(y))
    return _clean(x.rolling(w, min_periods=w).cov(y, ddof=1))


def _apply_func(fname: str, args: list[Any], index: pd.Index) -> pd.Series:
    if fname in _WINDOW_POS:
        return _clean(_op_rolling(fname, args, index))
    if fname == "Abs":
        return _series(args[0], index).abs()
    if fname == "Log":
        s = _series(args[0], index)
        return _clean(np.log(s.where(s > 0)))
    if fname == "Power":
        base = _series(args[0], index)
        p = float(args[1])
        if abs(p - round(p)) > 1e-12:
            base = base.clip(lower=0.0)
        return _clean(pd.Series(np.power(base, p), index=index))
    if fname == "If":
        raw_cond = args[0]
        cond = raw_cond.astype(bool) if isinstance(raw_cond, pd.Series) else bool(raw_cond)
        return _series(args[1], index).where(cond, _series(args[2], index))
    raise ValueError(f"未实现的算子: {fname}")  # 白名单已拦截，理论不可达


# ---------- AST 求值（解释器只走已校验白名单节点，绝不调用内建 eval/exec） ----------


def _eval_binop(node: ast.BinOp, df: pd.DataFrame) -> pd.Series:
    left = _series(_eval_node(node.left, df), df.index)
    right = _series(_eval_node(node.right, df), df.index)
    if type(node.op) is ast.Pow:  # noqa: E721
        return _apply_func("Power", [left, float(right.iloc[0])], df.index)
    if type(node.op) not in _BIN_OPS:  # noqa: E721
        raise ValueError("未允许的算术运算")
    res = _BIN_OPS[type(node.op)](left, right)
    return _clean(_series(res, df.index))


def _eval_compare(node: ast.Compare, df: pd.DataFrame) -> pd.Series:
    left = _eval_node(node.left, df)
    right = _eval_node(node.comparators[0], df)
    l_val = left if isinstance(left, pd.Series) else float(left)
    r_val = right if isinstance(right, pd.Series) else float(right)
    return _CMP_OPS[type(node.ops[0])](l_val, r_val)  # type: ignore[index]


def _eval_node(node: ast.AST, df: pd.DataFrame) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, df)
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        return _column_series(df, node.id)
    if isinstance(node, ast.BinOp):
        return _eval_binop(node, df)
    if isinstance(node, ast.UnaryOp):
        val = _eval_node(node.operand, df)
        return _series(val, df.index) if isinstance(node.op, ast.UAdd) else -_series(val, df.index)
    if isinstance(node, ast.Compare):
        return _eval_compare(node, df)
    if isinstance(node, ast.Call):
        fname = node.func.id  # type: ignore[union-attr] - 校验阶段已保证 func 是白名单 Name
        args = [_eval_node(a, df) for a in node.args]
        return _apply_func(fname, args, df.index)
    raise ValueError(f"不允许的节点: {type(node).__name__}")


def _column_series(df: pd.DataFrame, name: str) -> pd.Series:
    lower_map = {str(c).lower(): c for c in df.columns}
    col = lower_map.get(name.lower())
    if col is not None:
        return pd.to_numeric(df[col], errors="coerce").astype(float)
    if name == "vwap" and {"high", "low", "close"} <= set(df.columns):
        return (df["high"] + df["low"] + df["close"]) / 3.0
    if name == "amount" and "volume" in lower_map and "close" in lower_map:
        vol = pd.to_numeric(df[lower_map["volume"]], errors="coerce").astype(float)
        close = pd.to_numeric(df[lower_map["close"]], errors="coerce").astype(float)
        return vol * close
    raise ValueError(f"行情 DataFrame 缺少因子所需列: {name!r}（现有列 {list(df.columns)[:10]}）")


def eval_expr(expr: str, df: pd.DataFrame) -> pd.Series:
    """安全计算单个自定义表达式（先 AST 白名单校验再解释执行），返回 float Series。"""
    tree = validate_expression(expr)
    out = _eval_node(tree, df)
    ser = _series(out, df.index)
    return _clean(ser).astype(float)


# ---------- 158 条因子目录 ----------


def _window_templates(prefix: str, group: str, templates: list[tuple[str, str]],
                      windows: tuple[int, ...]) -> list[dict]:
    specs = []
    for tag, tmpl in templates:
        for w in windows:
            specs.append({"name": f"{prefix}{tag}_{w}", "expr": tmpl.format(w=w),
                          "window": int(w), "group": group})
    return specs


_RS_TEMPLATES = [
    ("std_close", "Std(close, {w})/close"),
    ("mean_ret", "Mean(close/Ref(close, 1) - 1, {w})"),
    ("max_pos", "close/Max(close, {w})"),
    ("min_pos", "close/Min(close, {w})"),
    ("range_pos", "If(Max(high, {w}) - Min(low, {w}) > 0, (close - Min(low, {w}))/(Max(high, {w}) - Min(low, {w})), 0.5)"),
    ("var_ret", "Var(close/Ref(close, 1) - 1, {w})"),
    ("down_vol", "Std(If(close < Ref(close, 1), close/Ref(close, 1) - 1, 0), {w})"),
    ("up_vol", "Std(If(close > Ref(close, 1), close/Ref(close, 1) - 1, 0), {w})"),
    ("abs_ret_mean", "Mean(Abs(close/Ref(close, 1) - 1), {w})"),
    ("max_abs_ret", "Max(Abs(close/Ref(close, 1) - 1), {w})"),
    ("hl_spread", "Mean((high - low)/close, {w})"),
]
_W5 = (5, 10, 20, 30, 60)


def _build_specs() -> tuple[dict, ...]:
    rs = _window_templates("rs_", "rolling_stats", _RS_TEMPLATES, _W5)  # 11*5 = 55
    rs.extend([
        {"name": "rs_max_min_spread_20", "window": 20, "group": "rolling_stats",
         "expr": "(Max(close, 20) - Min(close, 20))/Mean(close, 20)"},
        {"name": "rs_std_ret_ratio_20", "window": 20, "group": "rolling_stats",
         "expr": "Std(close/Ref(close, 1) - 1, 20)/(Std(close/Ref(close, 1) - 1, 5) + 0.000001)"},
        {"name": "rs_range_std_10", "window": 10, "group": "rolling_stats",
         "expr": "Std((high - low)/Ref(close, 1), 10)"},
    ])  # 58

    ts = _window_templates("ts_", "time_series", [
        ("roc", "Roc(close, {w})"),
        ("delta_ref", "Delta(close, {w}) / Ref(close, {w})"),
        ("slope", "Slope(close, {w}) / close"),
        ("rsquare", "Rsquare(close, {w})"),
        ("resi", "Resi(close, {w}) / close"),
        ("accel", "Roc(close, {w}) - Ref(Roc(close, {w}), {w})"),
        ("price_ma", "close / Mean(close, {w}) - 1"),
        ("log_ma", "Log(close / Mean(close, {w}))"),
        ("abs_delta", "Abs(Delta(close, {w})) / Ref(close, {w})"),
        ("open_gap", "Mean(open / Ref(close, 1) - 1, {w})"),
    ], _W5)  # 50

    pv = _window_templates("pv_", "price_volume", [
        ("corr_ret_vol", "Corr(close/Ref(close, 1) - 1, Log(volume) - Ref(Log(volume), 1), {w})"),
        ("corr_price_vol", "Corr(close, Log(volume), {w})"),
        ("cov_ret_vol", "Cov(close/Ref(close, 1) - 1, volume/Mean(volume, {w}) - 1, {w})"),
        ("vol_ratio", "volume / Mean(volume, {w})"),
        ("vol_trend", "Mean(volume, {w}) / Mean(Ref(volume, {w}), {w})"),
        ("up_vol_share", "Sum(If(close > open, volume, 0), {w}) / Sum(volume, {w})"),
        ("vol_pos", "If(Max(volume, {w}) > 0, (volume - Min(volume, {w})) / (Max(volume, {w}) - Min(volume, {w}) + 1), 0.5)"),
        ("vwap_dev", "vwap / Mean(close, {w})"),
        ("corr_hl_vol", "Corr((high - low) / close, Log(volume), {w})"),
        ("vol_std_ratio", "Std(volume / Mean(volume, {w}), {w})"),
    ], _W5)  # 50

    all_specs = (*rs, *ts, *pv)
    names = [s["name"] for s in all_specs]
    if len(all_specs) != 158 or len(set(names)) != 158:
        raise RuntimeError("Alpha158 目录必须恰好 158 条且名称唯一")
    return all_specs


FACTOR_SPECS: tuple[dict, ...] = _build_specs()
SPEC_BY_NAME: dict[str, dict] = {s["name"]: s for s in FACTOR_SPECS}


class FactorEngine:
    """Alpha158 风格因子引擎：AST 白名单安全求值，compute 返回带元数据的因子 DataFrame。"""

    def __init__(self, specs: list[dict] | tuple[dict, ...] | None = None):
        self.specs = [dict(s) for s in (specs or FACTOR_SPECS)]
        # 初始化即预校验全部表达式（目录或注入表达式有非法内容立即暴露）
        self._trees = {}
        for spec in self.specs:
            for field in ("name", "expr", "group"):
                if field not in spec:
                    raise ValueError(f"因子 spec 缺少字段 {field}")
            self._trees[spec["name"]] = validate_expression(spec["expr"])
        self.last_metadata: dict = {}

    def compute(self, df: pd.DataFrame, names: list[str] | None = None) -> pd.DataFrame:
        """计算因子 DataFrame；元数据存放在标准 `result.attrs['metadata']` 与 `self.last_metadata`。

        支持单标的 OHLCV（date 列或时间索引，或 close/open/high/low/volume 列），若含 `symbol` 列
        则按标的分组各自按时间因果计算后对齐原行返回。
        """
        if not isinstance(df, pd.DataFrame) or df.empty:
            raise ValueError("输入 df 必须是非空 DataFrame")
        selected = self._select_specs(names)
        if "symbol" in df.columns:
            out = self._compute_by_symbol(df, selected)
        else:
            out = self._compute_single(df, selected)
        meta = self._build_meta(df, out, selected)
        out.attrs["metadata"] = meta
        self.last_metadata = meta
        return out

    def compute_with_meta(self, df: pd.DataFrame,
                          names: list[str] | None = None) -> tuple[pd.DataFrame, dict]:
        """返回 (因子 DataFrame, 元数据 dict) 元组。"""
        out = self.compute(df, names)
        return out, dict(out.attrs["metadata"])

    def compute_named(self, names: list[str], df: pd.DataFrame) -> pd.DataFrame:
        """兼容按指定名称列表优先的调用形式。"""
        return self.compute(df, names=names)

    def _select_specs(self, names: list[str] | None) -> list[dict]:
        if names is None:
            return list(self.specs)
        by_name = {s["name"]: s for s in self.specs}
        unknown = [n for n in names if n not in by_name]
        if unknown:
            raise KeyError(f"未知因子名称: {unknown[:10]}")
        return [by_name[n] for n in names]

    @staticmethod
    def _order_index(df: pd.DataFrame) -> pd.Series | None:
        if "date" in df.columns:
            return pd.to_datetime(df["date"], errors="coerce")
        if isinstance(df.index, pd.DatetimeIndex):
            return pd.Series(df.index, index=df.index)
        return None

    def _compute_single(self, df: pd.DataFrame, selected: list[dict]) -> pd.DataFrame:
        dates = self._order_index(df)
        work = df
        if dates is not None and not dates.isna().all():
            work = df.loc[dates.sort_values(kind="stable").index]
        cols: dict[str, pd.Series] = {}
        for spec in selected:
            ser = _eval_node(self._trees[spec["name"]], work)
            cols[spec["name"]] = _clean(_series(ser, work.index)).astype(float)
        return pd.DataFrame(cols, index=work.index).reindex(df.index)

    def _compute_by_symbol(self, df: pd.DataFrame, selected: list[dict]) -> pd.DataFrame:
        pieces = []
        for _sym, grp in df.groupby("symbol", sort=False):
            pieces.append(self._compute_single(grp, selected))
        return pd.concat(pieces).reindex(df.index)

    @staticmethod
    def _build_meta(df: pd.DataFrame, out: pd.DataFrame, selected: list[dict]) -> dict:
        group_counts = {g: sum(1 for s in selected if s["group"] == g) for g in GROUPS}
        return {
            "count": int(out.shape[1]), "rows": int(out.shape[0]),
            "groups": group_counts, "names": list(out.columns),
            "windows": {s["name"]: int(s["window"]) for s in selected},
            "causal": True, "note": ALPHA158_NOTE,
        }
