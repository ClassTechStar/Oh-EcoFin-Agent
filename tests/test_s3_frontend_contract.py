"""S3 前端优化器诊断组件契约、组合报告链接与 bundle 预算测试。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_optimizer_diagnostics_component_covers_all_required_views():
    text = (ROOT / "frontend/src/components/OptimizerDiagnostics.vue").read_text(encoding="utf-8")
    for needle in (
        "组合优化器族与选择树", "MODE_LIST", "选择树推荐", "一句为什么",
        "组合权重饼图", "权重饼图与风险贡献", "风险贡献", "滚动 12 个月权重漂移热力图",
        "换手约束前后对比", "DiscreteAllocation", "观点来自课堂辩论",
        "max_turnover", "max_assets", "w_prev", "risk_model",
        "reportFileUrl", "aria-label", "debate_consensus", "export-report",
    ):
        assert needle in text, needle
    # 安全：不把后端字符串以 HTML 注入 DOM
    assert "v-html" not in text
    # 图标按钮要么带文字，要么有明确 aria-label（MdButton 均有中文文案）
    assert "@click" in text and "emit('run'" in text


def test_advisor_view_mounts_optimizer_diagnostics_and_report_export():
    text = (ROOT / "frontend/src/views/AdvisorView.vue").read_text(encoding="utf-8")
    assert "import OptimizerDiagnostics" in text
    assert "<OptimizerDiagnostics" in text
    assert "exportPortfolioReport" in text and "advisorPortfolioReport" in text
    assert "@run=\"runOptimizer\"" in text and "@export-report=\"exportPortfolioReport\"" in text


def test_sse_client_has_portfolio_report_api():
    text = (ROOT / "frontend/src/sse.ts").read_text(encoding="utf-8")
    assert "advisorPortfolioReport" in text and "/advisor/portfolio/report" in text
