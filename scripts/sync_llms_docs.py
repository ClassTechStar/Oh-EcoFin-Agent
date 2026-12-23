#!/usr/bin/env python3
"""生成并校验 llms.txt / llms-full.txt 与 README 云厂商预设表（第二轮 §14 / R2-S14-T01）。

所有内容来自代码与既有文档确定性派生：
- 版本来自 backend/version.py::APP_VERSION；
- 云厂商表行数与行内容来自 backend/engine/presets.py::PRESETS；
- 公开 API 摘要来自 tests/golden/routes.json（106 条路由金样）；
- 详版附 docs/common-mistakes.md、docs/choosing-a-splitter.md、skills/ohecofin/SKILL.md 与合规常量。

`--check` 对三处产物逐字节比对，防止文档与代码口径漂移。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.engine.presets import PRESETS  # noqa: E402
from backend.quant.compliance import PROMISE_PHRASES  # noqa: E402
from backend.scenarios import FORBIDDEN_RATING_TERMS  # noqa: E402
from backend.version import APP_VERSION  # noqa: E402

CLOUD_START = "<!-- cloud-llm-providers:start -->"
CLOUD_END = "<!-- cloud-llm-providers:end -->"
LLMS_TXT = ROOT / "llms.txt"
LLMS_FULL = ROOT / "llms-full.txt"
README = ROOT / "README.md"

MODULE_MAP: tuple[tuple[str, str], ...] = (
    ("backend/app.py", "FastAPI 应用装配、ContextVar 与域路由表组装"),
    ("backend/config.py", "Settings 与所有配置组（含 quant、compliance、reports.pptx_max_bytes）"),
    ("backend/engine/presets.py", "5 家云厂商模型预设（唯一预设真源）"),
    ("backend/engine/react.py", "ReAct 状态机、工具副作用授权、SSE sources/done 事件"),
    ("backend/engine/debate.py", "多空辩论与四维规则基线→AI 复核共识"),
    ("backend/tools/registry.py", "工具注册表、白名单与只读/副作用元数据"),
    ("backend/data/degradation.py", "三档数据源降级链、LocalSnapshotStore 与每日数据时效"),
    ("backend/data/providers/", "AKShare / 东财 / 新浪 / Tushare / 离线卡带 Provider"),
    ("backend/analysis/sentiment.py", "金融情绪词典基线、去标识与双规则复核标注"),
    ("backend/analysis/weekly_demo.py", "周度演示卡四输入契约与美股/A股制度差异说明"),
    ("backend/quant/alpha158.py", "三组 158 条 Alpha158 风格因子与 AST 白名单解释器"),
    ("backend/quant/workflow.py", "qrun 一份 YAML 跑完 dataset→train→trade→test 与 DSR/PSR"),
    ("backend/quant/data_health.py", "五项红黄绿数据健康检查与阈值可调 CLI"),
    ("backend/quant/research_metrics.py", "IC 衰减半衰期、方差降权、多策略并排与三级风控"),
    ("backend/quant/backtest_charts.py", "回测四图纯函数（净值/水下回撤/月度复利热力/风险收益）"),
    ("backend/quant/strategy_recommend.py", "R1–R5 两策略推荐卡、同源回测与本地模拟信号消息中心"),
    ("backend/quant/compliance.py", "适当性/集中度/收益表述正则与人工复核标志"),
    ("backend/reports/service.py", "报告 compose、G1–G5 证据审计、按需 PPTX 导出与流式 SHA256"),
    ("backend/reports/pptx_report.py", "PPTX 纯文本框防公式注入导出与引用页脚"),
    ("backend/mcp/adapter.py", "固定 10 个只读 MCP 工具白名单与 OPEN_WORLD_TOOLS 空集合"),
    ("backend/mcp/supervisor.py", "默认空配置外部只读 MCP 客户端启动故障隔离监督器"),
    ("backend/trace.py", "trace_id、ACP 信封哈希与 logmask 脱敏聚合导出"),
    ("scripts/run_pytest_gate.py", "12 个确定性互斥分片与 Coverage.combine(keep=True) 无损合并"),
    ("scripts/verify_changelog.py", "CHANGELOG 四要素与版本口径门禁"),
)


def cloud_providers_table() -> str:
    rows = ["| 预设 id | 展示名 | base_url | 模型清单 | 密钥获取入口 |",
            "|---|---|---|---|---|"]
    for p in PRESETS:
        rows.append(
            f"| `{p.id}` | {p.label} | {p.base_url or '—（自定义填写）'} | "
            f"{', '.join('`' + m + '`' for m in p.models) if p.models else '—（自定义填写）'} | "
            f"{p.key_help_url or '—（自定义填写）'} |")
    return "\n".join(rows)


def sync_readme_cloud_section(text: str) -> str:
    if CLOUD_START not in text or CLOUD_END not in text:
        raise RuntimeError(f"README 缺少云厂商预设表标记 {CLOUD_START} / {CLOUD_END}")
    before, rest = text.split(CLOUD_START, 1)
    _, after = rest.split(CLOUD_END, 1)
    block = f"{CLOUD_START}\n{cloud_providers_table()}\n{CLOUD_END}"
    return before + block + after


def _route_summary() -> str:
    golden = json.loads((ROOT / "tests" / "golden" / "routes.json").read_text(encoding="utf-8"))
    routes = golden["routes"]
    groups: dict[str, list[str]] = defaultdict(list)
    for r in routes:
        parts = str(r["path"]).strip("/").split("/")
        domain = parts[1] if len(parts) > 1 and parts[0] == "api" else (parts[0] if parts else "root")
        groups[domain].append(f"{','.join(sorted(r['methods']))} {r['path']} ({r['name']})")
    out = [f"共 {len(routes)} 条路由（与 tests/golden/routes.json 完全一致）："]
    for domain in sorted(groups):
        out.append(f"- `{domain}`（{len(groups[domain])} 条）：" + "；".join(groups[domain]))
    return "\n".join(out)


def llms_txt_content() -> str:
    lines = [
        "# Oh EcoFin Agent — llms.txt",
        "",
        f"> 教学演示用途，不构成投资建议；实盘默认关闭（`execution.live_enabled=False`）。版本：v{APP_VERSION}。",
        "> 架构铁律：LLM 只决定调用哪个确定性工具并解释结果；业务数字由确定性代码计算并留下哈希证据。",
        "",
        "## 仓库地图",
        "",
        "- `README.md` / `README.en.md`：中文主文档与英文六段式导航。",
        "- `AGENTS.md`：环境命令、门禁清单、提交与文档代码块规则、改数据必跑矩阵。",
        "- `SECURITY.md`：威胁模型、安全边界与私有漏洞报告渠道。",
        "- `docs/`：设计文档、决策树、教程、性能基准、模块测试记录与优化台账。",
        "- `skills/ohecofin/`：技能提示词、30 金样、审阅回滚与完整版 SKILL.md。",
        "- `paper/`：只读研究产物（manifest.json 固定 SHA256，不随库改动编辑）。",
        "- `eval/`：公开新闻情绪 100 条、检索 20 题、技能 30 金样与评测结果。",
        "- `scripts/` / `tools/`：CLI、门禁、基准、同步脚本与 prose_gate。",
        "",
        "## 核心模块（一句话职责）",
        "",
    ]
    for path, desc in MODULE_MAP:
        assert (ROOT / path).exists(), f"模块清单路径不存在: {path}"
        lines.append(f"- `{path}`：{desc}")
    lines += ["", "## 云厂商预设（来自 backend/engine/presets.py）", "",
              cloud_providers_table(), "", "## 公开 API 摘要", "", _route_summary(), "",
              "## 红线与执行标签", "",
              "- 无密钥可运行确定性规则基线；模型未执行项写 `executed=false` 与 `needs your API key`。",
              "- 报告 extraction 块只认 `confirmed` 抽取值；G1–G5 五闸门不因合规扫描改写。",
              "- 首屏 gzip < 307200 B；bench_core P95 < 2000 ms；PPTX 体积上限 5242880 B。",
              "- 新增/改名 API 必须先更新 `tests/golden/routes.json`、`tests/test_api_wiring.py::DOMAINS` 与 `docs/api.md`。",
              ""]
    return "\n".join(lines)


def llms_full_content() -> str:
    pieces = [llms_txt_content(), "", "## 常见错误与避坑（docs/common-mistakes.md）", "",
              (ROOT / "docs/common-mistakes.md").read_text(encoding="utf-8").strip(),
              "", "## 切分器决策树（docs/choosing-a-splitter.md）", "",
              (ROOT / "docs/choosing-a-splitter.md").read_text(encoding="utf-8").strip(),
              "", "## 技能工作规范（skills/ohecofin/SKILL.md）", "",
              (ROOT / "skills/ohecofin/SKILL.md").read_text(encoding="utf-8").strip(),
              "", "## 合规词表（代码常量）", "",
              "- 收益承诺词：" + "、".join(PROMISE_PHRASES) + "；另含年化数字必达/保底与保证(?!金) 正则变体。",
              "- 合规场景禁用评级词：" + "、".join(FORBIDDEN_RATING_TERMS) + "。",
              "", "## 安全边界", "",
              "详见 SECURITY.md；外部 MCP 描述/历史文本均按不可信输入处理，不直接拼入系统提示。", ""]
    return "\n".join(pieces)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="只校验产物与代码一致，不写文件")
    args = ap.parse_args(argv)

    txt = llms_txt_content()
    full = llms_full_content()
    readme_new = sync_readme_cloud_section(README.read_text(encoding="utf-8"))
    readme_old = README.read_text(encoding="utf-8")

    if args.check:
        bad = []
        if not LLMS_TXT.is_file() or LLMS_TXT.read_text(encoding="utf-8") != txt:
            bad.append("llms.txt")
        if not LLMS_FULL.is_file() or LLMS_FULL.read_text(encoding="utf-8") != full:
            bad.append("llms-full.txt")
        if readme_old != readme_new:
            bad.append("README.md 云厂商预设表")
        print(json.dumps({"ok": not bad, "mismatched": bad, "presets": len(PRESETS),
                          "routes": json.loads((ROOT / "tests/golden/routes.json").read_text(encoding="utf-8"))["count"]},
                         ensure_ascii=False))
        return 1 if bad else 0

    LLMS_TXT.write_text(txt, encoding="utf-8")
    LLMS_FULL.write_text(full, encoding="utf-8")
    if readme_old != readme_new:
        README.write_text(readme_new, encoding="utf-8")
    print(json.dumps({"ok": True, "written": ["llms.txt", "llms-full.txt"],
                      "readme_cloud_table_updated": readme_old != readme_new,
                      "presets": len(PRESETS)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
