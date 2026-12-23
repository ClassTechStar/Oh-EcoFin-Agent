"""前端运行聚合契约（第二轮方案 §10 / §2.5#9 初版运行聚合契约）：真实 Node 执行聚合纯函数 + 组件契约。"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"

_NODE_SCRIPT = r"""
import { createServer } from 'vite'
const server = await createServer({
  root: process.cwd(),
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'silent',
})
try {
  const mod = await server.ssrLoadModule('/src/composables/useTraceGroups.ts')
  const runs = JSON.parse(process.env.TRACE_FIXTURE_JSON || '[]')
  const groups = mod.groupRunsByTrace(runs)
  const byTrace = mod.filterTraceGroups(groups, 'trace_bbb')
  const byRun = mod.filterTraceGroups(groups, 'run_aaa_2')
  console.log(JSON.stringify({ groups, byTraceIds: byTrace.map(g => g.traceId), byRunIds: byRun.map(g => g.traceId) }))
} finally {
  await server.close()
}
"""


def test_runs_panel_trace_grouping_executed_in_node_ssr():
    runs = [
        {"id": "run_aaa_1", "trace_id": "trace_aaa111", "state": "done", "tool_calls": 1,
         "cost_cents": 10, "started_at": "2026-12-23 10:00:00"},
        {"id": "run_aaa_2", "trace_id": "trace_aaa111", "state": "done", "tool_calls": 2,
         "cost_cents": 20, "started_at": "2026-12-23 10:01:00"},
        {"id": "run_aaa_3", "trace_id": "trace_aaa111", "state": "failed", "tool_calls": 3,
         "cost_cents": 30, "started_at": "2026-12-23 10:02:00"},
        {"id": "run_bbb_1", "trace_id": "trace_bbb222", "state": "done", "tool_calls": 1,
         "cost_cents": 5, "started_at": "2026-12-23 11:00:00"},
        {"id": "run_bbb_2", "trace_id": "trace_bbb222", "state": "planning", "tool_calls": 0,
         "cost_cents": 0, "started_at": "2026-12-23 11:01:00"},
        {"id": "run_legacy", "state": "done", "tool_calls": 1, "cost_cents": 2,
         "started_at": "2026-12-20 09:00:00"},
    ]
    env = dict(os.environ, TRACE_FIXTURE_JSON=json.dumps(runs))
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _NODE_SCRIPT],
        cwd=str(FRONTEND), env=env, capture_output=True, text=True, timeout=60,
        encoding="utf-8", errors="replace")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    out = json.loads(proc.stdout.strip().splitlines()[-1])

    groups = {g["traceId"]: g for g in out["groups"]}
    assert set(groups) == {"trace_aaa111", "trace_bbb222", "legacy:run_legacy"}
    ga, gb, gl = groups["trace_aaa111"], groups["trace_bbb222"], groups["legacy:run_legacy"]
    assert len(ga["runs"]) == 3 and ga["doneCount"] == 2 and ga["failedCount"] == 1
    assert ga["toolCalls"] == 6 and ga["costCents"] == 60 and ga["exportable"] is True
    assert len(gb["runs"]) == 2 and gb["exportable"] is True
    assert len(gl["runs"]) == 1 and gl["exportable"] is False  # 无 trace_id 历史记录不开放导出

    assert out["byTraceIds"] == ["trace_bbb222"] and out["byRunIds"] == ["trace_aaa111"]


def test_runs_panel_and_chat_sources_components_coexist_contract():
    panel = (ROOT / "frontend/src/components/RunsPanel.vue").read_text(encoding="utf-8")
    chat_view = (ROOT / "frontend/src/views/ChatView.vue").read_text(encoding="utf-8")
    sse = (ROOT / "frontend/src/sse.ts").read_text(encoding="utf-8")

    assert "groupRunsByTrace" in panel and "filterTraceGroups" in panel
    assert 'data-testid="trace-groups"' in panel and 'data-action="export-trace"' in panel
    assert "导出 trace JSON" in panel and "按 trace 聚合" in panel
    assert "traceExport" in sse and "api.traceExport" in panel
    assert "v-html" not in panel

    # ChatView 来源折叠块与报告 [n] 点验并存未被聚合改动破坏
    assert 'data-testid="chat-sources"' in chat_view and "<ReportView" in chat_view


# ---------- R2-S8-T04 前端构建产物冒烟（index.html 引用/非空/路径安全/dist gzip 预算） ----------


@pytest.fixture(scope="module")
def built_dist() -> Path:
    import shutil

    dist = FRONTEND / "dist"
    npm = shutil.which("npm") or "npm"
    proc = subprocess.run([npm, "run", "build"], cwd=str(FRONTEND),
                          capture_output=True, text=True, timeout=180,
                          encoding="utf-8", errors="replace")
    assert proc.returncode == 0, f"npm run build 失败: {proc.stderr[-800:]}"
    assert (dist / "index.html").is_file(), "构建完成但 dist/index.html 不存在"
    return dist


def test_frontend_dist_smoke_index_refs_nonempty_and_safe(built_dist):
    import re

    dist = built_dist.resolve()
    html = (dist / "index.html").read_text(encoding="utf-8")
    refs = re.findall(r'(?:src|href)="([^"]+)"', html)
    asset_refs = [r for r in refs if r.endswith((".js", ".css"))]
    assert len(asset_refs) >= 2, f"index.html 至少应引用 JS 与 CSS 各一: {refs}"

    for ref in asset_refs:
        assert not ref.startswith(("http://", "https://", "//")), f"禁止外部 CDN 脚本/样式引用: {ref}"
        assert ".." not in ref.split("/"), f"资源引用不得含 .. 路径段: {ref}"
        target = (dist / ref.lstrip("/")).resolve()
        assert target.is_relative_to(dist), f"资源引用逃逸 dist 目录: {ref}"
        assert target.is_file() and target.stat().st_size > 50, f"引用资源缺失或为空: {ref}"

    # 关键 chunk 非空且包含应用代码
    js_files = sorted((dist / "assets").glob("index-*.js"))
    css_files = sorted((dist / "assets").glob("index-*.css"))
    assert js_files and css_files and all(p.stat().st_size > 10_000 for p in js_files)
    assert all(p.stat().st_size > 1_000 for p in css_files)

    # 无外泄 source map 与硬编码密钥样式字符串
    assert list(dist.rglob("*.map")) == []
    secret_pat = re.compile(r"sk-[A-Za-z0-9]{20,}")
    for p in (dist / "assets").glob("*.js"):
        assert not secret_pat.search(p.read_text(encoding="utf-8", errors="ignore")), f"疑似密钥泄漏: {p.name}"


def test_frontend_dist_first_screen_gzip_budget_and_size_record(built_dist):
    import gzip
    import shutil

    dist = built_dist
    js_files = list((dist / "assets").glob("index-*.js"))
    css_files = list((dist / "assets").glob("index-*.css"))
    gz_exe = shutil.which("gzip")
    if gz_exe:
        js_gz = sum(len(subprocess.run([gz_exe, "-c", str(p)], capture_output=True, check=True).stdout)
                    for p in js_files)
        css_gz = sum(len(subprocess.run([gz_exe, "-c", str(p)], capture_output=True, check=True).stdout)
                     for p in css_files)
    else:
        js_gz = sum(len(gzip.compress(p.read_bytes())) for p in js_files)
        css_gz = sum(len(gzip.compress(p.read_bytes())) for p in css_files)
    total_gz = js_gz + css_gz
    assert total_gz < 307200, f"首屏 gzip 超出 300KB 预算: {total_gz} B"
    # 构建产物静态目录预算：总量应在合理范围（不含 node_modules），且 index.html 体积正常
    dist_total = sum(p.stat().st_size for p in dist.rglob("*") if p.is_file())
    assert 0 < (dist / "index.html").stat().st_size < 20_000
    assert dist_total < 30 * 1024 * 1024
