"""前端运行聚合契约（第二轮方案 §10 / §2.5#9 初版运行聚合契约）：真实 Node 执行聚合纯函数 + 组件契约。"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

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
