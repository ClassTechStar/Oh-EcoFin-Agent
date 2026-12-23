#!/usr/bin/env python3
"""从 FastAPI 路由金样生成 docs/api.md 与 README 公开 API 摘要（第二轮 §14 / R2-S14-T03）。

三方钉子：`tests/golden/routes.json` ↔ `docs/api.md` ↔ `README.md` 摘要表逐格一致；
新增或改名路由必须先更新金样并运行本脚本（--check 保证不漂移）。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "golden" / "routes.json"
API_DOC = ROOT / "docs" / "api.md"
README = ROOT / "README.md"
START = "<!-- public-api-summary:start -->"
END = "<!-- public-api-summary:end -->"


def _domain_of(path: str) -> str:
    parts = str(path or "").strip("/").split("/")
    if parts and parts[0] == "api" and len(parts) > 1:
        return parts[1]
    return parts[0] if parts else "root"


def api_table(routes: list[dict]) -> str:
    lines = [
        "| 方法 | 路径 | Handler | 域 |",
        "|---|---|---|---|",
    ]
    for row in routes:
        methods = "/".join(sorted(row.get("methods") or []))
        lines.append(f"| {methods} | `{row['path']}` | `{row['name']}` | {_domain_of(row['path'])} |")
    return "\n".join(lines)


def generate_block(routes: list[dict]) -> str:
    return (
        f"{START}\n"
        f"### 公开 API 摘要（由 `scripts/sync_api_docs.py` 从 `tests/golden/routes.json` 生成，共 {len(routes)} 条）\n\n"
        f"{api_table(routes)}\n"
        f"{END}"
    )


def generate_api_doc(routes: list[dict]) -> str:
    return "\n".join([
        "# API 清单（公开 API 钉子）",
        "",
        "> 本文件由 `scripts/sync_api_docs.py` 从 `tests/golden/routes.json` 自动生成，请勿手工编辑。",
        "> 与 `README.md` 摘要表逐格一致；新增/改名路由须先更新路由金样、`tests/test_api_wiring.py::DOMAINS` 再运行同步脚本。",
        "> 所有接口仅用于课程教学演示；`/api/diagnostics`、`/api/settings/keys` 等本地配置/诊断接口受回环与访问控制保护，不对外网开放明文密钥。",
        "",
        generate_block(routes),
        "",
    ])


def parse_api_table(text: str) -> list[tuple[str, str, str, str]]:
    if START not in text or END not in text:
        return []
    block = text.split(START, 1)[1].split(END, 1)[0]
    out = []
    for line in block.splitlines():
        if not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 4 or cells[0] in ("方法", "---") or set(cells[1]) <= {"-", " "}:
            continue
        out.append((cells[0], cells[1].strip("`"), cells[2].strip("`"), cells[3]))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="只校验产物一致，不写文件")
    args = ap.parse_args(argv)

    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    routes = golden["routes"]
    api_doc_new = generate_api_doc(routes)
    block = generate_block(routes)
    readme_old = README.read_text(encoding="utf-8")
    if START in readme_old and END in readme_old:
        before, rest = readme_old.split(START, 1)
        _, after = rest.split(END, 1)
        readme_new = before + block + after
    else:
        readme_new = readme_old.rstrip() + "\n\n" + block + "\n"

    if args.check:
        bad = []
        if not API_DOC.is_file() or API_DOC.read_text(encoding="utf-8") != api_doc_new:
            bad.append("docs/api.md")
        if readme_old != readme_new:
            bad.append("README.md 公开 API 摘要表")
        print(json.dumps({"ok": not bad, "mismatched": bad, "routes": len(routes)}, ensure_ascii=False))
        return 1 if bad else 0

    API_DOC.write_text(api_doc_new, encoding="utf-8")
    if readme_old != readme_new:
        README.write_text(readme_new, encoding="utf-8")
    print(json.dumps({"ok": True, "routes": len(routes), "written": ["docs/api.md", "README.md"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
