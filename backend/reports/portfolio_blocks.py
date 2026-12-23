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


_RENDERERS = {"weights_pie": _pie_render, "turnover_compare": _turnover_render, "drift_heatmap": _drift_render}


def render_portfolio_block(block, block_id: str) -> tuple[dict, dict]:
    """服务端渲染 portfolio 块：构造可审计 data.table 与 chart（含 spec_hash/result_hash）。"""
    if block.view not in _RENDERERS:
        raise ReportError(f"未知 portfolio 视图: {block.view}", code="invalid_portfolio_block")
    return _RENDERERS[block.view](block, block_id)
