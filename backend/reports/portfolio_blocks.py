"""portfolio 报告块：组合权重饼图 / 滚动 12 月权重漂移热力图 / 换手前后对比（接入 G1–G5 审计）。"""

from __future__ import annotations

from backend.analysis.common import payload_hash
from backend.reports.models import ReportError


def build_portfolio_blocks(portfolio_result: dict, *, include_drift: bool = True) -> list[dict]:
    """把投顾组合接口结果打包成 3 个可渲染报告块（均走服务端证据登记与数字审计）。"""
    weights = portfolio_result.get("weights") or {}
    if not weights:
        raise ValueError("组合权重为空，不能构建组合报告块")
    turnover = portfolio_result.get("turnover_comparison") or {}
    drift = portfolio_result.get("rolling_stability") or {}
    common = {
        "level": portfolio_result.get("level", "R3"),
        "mode": portfolio_result.get("mode") or (portfolio_result.get("point") or {}).get("mode", ""),
        "views_disclaimer": portfolio_result.get("views_disclaimer", ""),
        "weight_disclaimer_note": portfolio_result.get("turnover_comparison_note", ""),
    }
    blocks: list[dict] = [
        {"type": "portfolio", "view": "weights_pie", "title": f"组合权重饼图与风险贡献（{common['mode']}）",
         "payload": {**common, "weights": weights,
                     "risk_contributions": portfolio_result.get("risk_contributions") or {}}},
        {"type": "portfolio", "view": "turnover_compare", "title": "换手约束前后对比",
         "payload": {**common, "turnover": turnover}},
    ]
    if include_drift and drift.get("dates"):
        blocks.append({
            "type": "portfolio", "view": "drift_heatmap", "title": "滚动 12 个月权重漂移热力图",
            "payload": {**common, "drift": {
                "dates": drift.get("dates", []), "symbols": drift.get("symbols", []),
                "rows": drift.get("rows", []),
            }},
        })
    return blocks


def _check_weights(weights: dict) -> dict[str, float]:
    if not isinstance(weights, dict) or not weights or len(weights) > 50:
        raise ReportError("组合块 weights 必须为非空字典且不超过 50 个标的", code="invalid_portfolio_block")
    clean = {}
    for k, v in weights.items():
        fv = float(v)
        if not (0.0 <= fv <= 1.0):
            raise ReportError(f"组合权重 {k}={fv} 超出 [0,1]", code="invalid_portfolio_block")
        clean[str(k)] = fv
    total = sum(clean.values())
    if not (0.9 <= total <= 1.1):
        raise ReportError(f"组合权重之和 {total:.4f} 不在合理满仓容差内", code="invalid_portfolio_block")
    return clean


def _make_chart(chart_type: str, title: str, option: dict, result_hash: str,
                input_sha: str, dataset_id: str, module: str) -> dict:
    payload = {
        "chart_type": chart_type, "title": title, "option": option,
        "dataset_id": dataset_id, "dataset_version": 1, "dataset_sha256": input_sha,
        "module": module, "result_hash": result_hash,
    }
    return {**payload, "spec_hash": payload_hash(payload)}


def _pie_render(block, block_id: str) -> tuple[dict, dict]:
    payload = block.payload
    weights = _check_weights(payload.get("weights") or {})
    rc = payload.get("risk_contributions") or {}
    syms = list(weights)
    rows = [[s, round(weights[s] * 100, 2), round(float((rc.get(s) or {}).get("risk_share_pct", 0.0)), 2)]
            for s in syms]
    table = {"columns": ["标的", "权重(%)", "风险贡献占比(%)"], "rows": rows}
    option = {"title": {"text": "组合权重饼图"}, "series": [
        {"type": "pie", "data": [{"name": s, "value": round(weights[s] * 100, 2)} for s in syms]}]}
    return _finalize(block, block_id, table, "pie", "组合权重饼图", option,
                     {"weights": weights})


def _turnover_render(block, block_id: str) -> tuple[dict, dict]:
    payload = block.payload
    t = payload.get("turnover") or {}
    b_l1 = float(t.get("before_l1", t.get("turnover_before_l1", 0.0)) or 0.0)
    a_l1 = float(t.get("after_l1", t.get("turnover_after_l1", 0.0)) or 0.0)
    b_one, a_one = round(b_l1 / 2, 6), round(a_l1 / 2, 6)
    rows = [
        ["双边 L1 换手（Σ|Δw|）", round(b_l1, 6), round(a_l1, 6), round(a_l1 - b_l1, 6)],
        ["单边换手（约一半）", b_one, a_one, round(a_one - b_one, 6)],
    ]
    table = {"columns": ["指标", "约束/调整前", "约束/调整后", "变化"], "rows": rows}
    cats = ["双边L1换手", "单边换手"]
    option = {
        "title": {"text": "换手前后对比"}, "tooltip": {}, "legend": {},
        "xAxis": {"type": "category", "data": cats}, "yAxis": {"type": "value"},
        "series": [{"type": "bar", "name": "调整前", "data": [round(b_l1, 6), b_one]},
                   {"type": "bar", "name": "调整后", "data": [round(a_l1, 6), a_one]}],
    }
    return _finalize(block, block_id, table, "bar", "换手约束前后对比", option,
                     {"turnover": {"before_l1": b_l1, "after_l1": a_l1, "baseline": t.get("baseline", "")}})


def _drift_render(block, block_id: str) -> tuple[dict, dict]:
    payload = block.payload
    drift = payload.get("drift") or {}
    dates = list(drift.get("dates") or [])[:12]
    symbols = list(drift.get("symbols") or [])[:20]
    rows_src = {str(r.get("date")): r.get("weights") or {} for r in (drift.get("rows") or [])}
    if not dates or not symbols:
        raise ReportError("权重漂移块缺少日期或标的轴", code="invalid_portfolio_block")
    table_rows = []
    cells = []
    for y_idx, d in enumerate(dates):
        w_row = rows_src.get(d, {})
        table_rows.append([d, *[round(float(w_row.get(s, 0.0)) * 100, 2) for s in symbols]])
        for x_idx, s in enumerate(symbols):
            cells.append([x_idx, y_idx, round(float(w_row.get(s, 0.0)), 4)])
    table = {"columns": ["调仓日期", *[f"{s}权重(%)" for s in symbols]], "rows": table_rows}
    option = {
        "title": {"text": "滚动12月权重漂移热力图（权重 0–1）"},
        "tooltip": {}, "grid": {"left": 80, "right": 20, "top": 40, "bottom": 70},
        "xAxis": {"type": "category", "data": symbols},
        "yAxis": {"type": "category", "data": dates},
        "visualMap": {"min": 0, "max": 0.6, "calculable": True, "orient": "horizontal"},
        "series": [{"type": "heatmap", "data": cells}],
    }
    return _finalize(block, block_id, table, "heatmap", "滚动12月权重漂移热力图", option,
                     {"dates": dates, "symbols": symbols})


def _finalize(block, block_id: str, table: dict, chart_type: str, chart_title: str,
              option: dict, extra_data: dict) -> tuple[dict, dict]:
    view = block.view
    title = block.title or chart_title
    data = {**extra_data, "table": table}
    result_hash = payload_hash({"view": view, "title": title, "data": data})
    input_sha = payload_hash(block.payload)
    dataset_id = f"portfolio_snapshot:{view}"
    module = f"portfolio_{view}"
    chart = _make_chart(chart_type, chart_title, option, result_hash, input_sha, dataset_id, module)
    views_disclaimer = str(block.payload.get("views_disclaimer") or "")
    warnings = []
    if views_disclaimer:
        warnings.append(views_disclaimer + "（本报告观点来自课堂辩论演示，非真实投研观点）")
    note = str(block.payload.get("weight_disclaimer_note") or "")
    if note:
        warnings.append(note)
    source = {
        "type": "portfolio", "result_hash": result_hash, "chart_spec_hash": chart["spec_hash"],
        "sql_hash": "", "dataset_sha256": input_sha, "dataset_id": dataset_id,
        "dataset_name": "组合优化诊断输入快照", "dataset_version": 1, "module": module,
        "block_id": block_id, "block_title": title, "notice": views_disclaimer,
    }
    rendered = {
        "id": block_id, "type": "portfolio", "view": view, "title": title,
        "data": data, "chart": chart, "chart_image": f"charts/{block_id}.png",
        "warnings": warnings, "views_disclaimer": views_disclaimer, "source": source,
    }
    return rendered, source


def _ic_decay_render(block, block_id: str) -> tuple[dict, dict]:
    from backend.quant.research_metrics import ic_decay_chart_spec

    payload = block.payload or {}
    ic_res = payload.get("ic_result") or payload
    spec = ic_decay_chart_spec(
        ic_res, animation=bool(payload.get("animation", True)),
        max_points=int(payload.get("max_points", 1000)),
        title=str(payload.get("chart_title") or "IC 衰减曲线（T+1..T+10 Rank IC）"))
    table = {"columns": ["前瞻期（交易日）", "Rank IC"], "rows": spec["table_rows"]}
    extra = {
        "half_life": spec["half_life"], "light_mode": spec["light_mode"],
        "animation": spec["animation"], "points_count": spec["count"],
        "risk_control_table": (payload.get("risk_table") or {}).get("table") or [],
    }
    opt = dict(spec["option"])
    opt["title"] = {"text": "IC 衰减曲线（Rank IC 随前瞻期衰减）"}
    return _finalize(block, block_id, table, "line", "IC 衰减曲线", opt, extra)


def _risk_control_render(block, block_id: str) -> tuple[dict, dict]:
    payload = block.payload or {}
    rows_src = payload.get("rows") or (payload.get("risk_table") or {}).get("table") or []
    if not rows_src:
        raise ReportError("三级风控表块缺少 rows/table 数据", code="invalid_portfolio_block")
    rows = [[r.get("stage_label", ""), r.get("name", ""), float(r.get("threshold") or 0.0),
             round(float(r.get("actual") or 0.0), 6),
             "触发" if r.get("triggered") else "未触发"] for r in rows_src[:50]]
    table = {"columns": ["层级", "风控规则", "阈值", "实测值", "状态"], "rows": rows}
    labels = [r[1][:10] for r in rows]
    values = [r[3] for r in rows]
    option = {
        "title": {"text": "三级风控表（演示指标）"}, "tooltip": {},
        "xAxis": {"type": "category", "data": labels}, "yAxis": {"type": "value"},
        "series": [{"type": "bar", "name": "实测比率", "data": values}],
    }
    return _finalize(block, block_id, table, "bar", "三级风控表", option,
                     {"simulation_only": True, "risk_rows": rows})


def _four_source(payload: dict) -> dict:
    return payload.get("four") or payload


def _nav_comparison_render(block, block_id: str) -> tuple[dict, dict]:
    four = _four_source(block.payload or {})
    nav = four.get("nav_comparison") or {}
    rows = [[d, s, b] for d, s, b in zip(
        nav.get("dates") or [], nav.get("strategy") or [], nav.get("benchmark") or [], strict=False)][:600]
    table = {"columns": ["日期", "策略净值", "基准净值"], "rows": rows}
    opt = dict(nav.get("option") or {})
    opt["animation"] = bool((block.payload or {}).get("animation", opt.get("animation", True)))
    return _finalize(block, block_id, table, "line", "净值对比", opt, {"points": len(rows)})


def _underwater_render(block, block_id: str) -> tuple[dict, dict]:
    four = _four_source(block.payload or {})
    uw = four.get("underwater") or {}
    rows = [[d, v] for d, v in zip(uw.get("dates") or [], uw.get("drawdown") or [], strict=False)][:600]
    table = {"columns": ["日期", "水下回撤（≤0）"], "rows": rows}
    opt = dict(uw.get("option") or {})
    opt["animation"] = bool((block.payload or {}).get("animation", opt.get("animation", True)))
    return _finalize(block, block_id, table, "line", "水下回撤曲线", opt,
                     {"max_drawdown": uw.get("max_drawdown"), "non_positive": True})


def _monthly_heatmap_render(block, block_id: str) -> tuple[dict, dict]:
    four = _four_source(block.payload or {})
    mh = four.get("monthly_heatmap") or {}
    years = list(mh.get("years") or [])
    matrix = mh.get("matrix") or []
    cols = ["年份"] + [f"{m}月" for m in range(1, 13)]
    rows = []
    cells = []
    vals = []
    for y_idx, y in enumerate(years):
        row_src = matrix[y_idx] if y_idx < len(matrix) else []
        out_row = [y]
        for m in range(12):
            v = row_src[m] if m < len(row_src) else None
            pv = round(float(v) * 100.0, 4) if v is not None else None
            out_row.append(pv)
            if pv is not None:
                cells.append([m, y_idx, pv])
                vals.append(pv)
        rows.append(out_row)
    lim = max(1.0, max((abs(v) for v in vals), default=1.0))
    mh_labels = [f"{m}月" for m in range(1, 13)]
    option = {
        "title": {"text": "月度收益热力图（复利，单位 %）"},
        "tooltip": {},
        "xAxis": {"type": "category", "data": mh_labels},
        "yAxis": {"type": "category", "data": [str(y) for y in years]},
        "visualMap": {"min": round(-lim, 2), "max": round(lim, 2), "calculable": True},
        "series": [{"type": "heatmap", "name": "月收益率%", "data": cells}],
    }
    table = {"columns": cols, "rows": rows}
    return _finalize(block, block_id, table, "heatmap", "月度收益热力图", option,
                     {"years": years, "matrix": rows})


def _risk_return_render(block, block_id: str) -> tuple[dict, dict]:
    four = _four_source(block.payload or {})
    rr = four.get("risk_return") or {}
    labels = list(rr.get("labels") or [])
    sv = list(rr.get("strategy") or [])
    bv = list(rr.get("benchmark") or [])
    rows = [[labels[i], sv[i], bv[i] if i < len(bv) else 0.0] for i in range(min(len(labels), len(sv)))]
    table = {"columns": ["风险收益维度", "策略", "基准"], "rows": rows}
    opt = dict(rr.get("option") or {})
    opt["animation"] = bool((block.payload or {}).get("animation", opt.get("animation", True)))
    return _finalize(block, block_id, table, "bar", "风险收益拆解", opt,
                     {"summary": rr.get("strategy_stats") or {}})


_RENDERERS = {
    "weights_pie": _pie_render, "turnover_compare": _turnover_render,
    "drift_heatmap": _drift_render, "ic_decay": _ic_decay_render,
    "risk_control": _risk_control_render, "nav_comparison": _nav_comparison_render,
    "underwater": _underwater_render, "monthly_heatmap": _monthly_heatmap_render,
    "risk_return": _risk_return_render,
}


def build_ic_research_blocks(ic_result: dict, risk_table: dict | None = None, *,
                             animation: bool = True, max_points: int = 1000) -> list[dict]:
    """把 IC 衰减曲线图与三级风控表打包为可进正式报告（G1–G5 审计）的 portfolio 块。"""
    blocks = [{
        "type": "portfolio", "view": "ic_decay", "title": "IC 衰减曲线（连续 T+1..T+10 Rank IC）",
        "payload": {
            "ic_result": ic_result, "animation": bool(animation), "max_points": int(max_points),
            "risk_table": risk_table or {},
        },
    }]
    if risk_table and (risk_table.get("table") or risk_table.get("rows")):
        blocks.append({
            "type": "portfolio", "view": "risk_control", "title": "三级风控表（事前/事中/事后）",
            "payload": {"risk_table": risk_table, "rows": risk_table.get("table") or []},
        })
    return blocks


def render_portfolio_block(block, block_id: str) -> tuple[dict, dict]:
    """服务端渲染 portfolio 块：构造可审计 data.table 与 chart（含 spec_hash/result_hash）。"""
    if block.view not in _RENDERERS:
        raise ReportError(f"未知 portfolio 视图: {block.view}", code="invalid_portfolio_block")
    return _RENDERERS[block.view](block, block_id)
