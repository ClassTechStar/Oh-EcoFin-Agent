#!/usr/bin/env python3
"""从 backend/version.py::APP_VERSION 同步 CITATION.cff（第二轮 §14）。

--check 保证引用版本与唯一版本源一致；不含个人隐私或真实密钥。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys_path = str(ROOT)
import sys  # noqa: E402

if sys_path not in sys.path:
    sys.path.insert(0, sys_path)

from backend.version import APP_VERSION  # noqa: E402

OUT = ROOT / "CITATION.cff"


def render() -> str:
    return "\n".join([
        "cff-version: 1.2.0",
        "message: 若在教学或研究中引用本软件，请按下列元数据引用。",
        "title: Oh EcoFin Agent",
        f"version: {APP_VERSION}",
        "type: software",
        "license: Apache-2.0",
        "repository-code: https://github.com/ClassTechStar/Oh-EcoFin-Agent",
        "abstract: 面向 A 股投研投顾教学的三端确定性智能体（FastAPI + Vue 3 + SQLite/DuckDB），默认离线演示、实盘关闭、证据账本与 G1–G5 审计。",
        "authors:",
        "  - name: Oh EcoFin Agent Classroom Contributors",
        "keywords:",
        "  - financial education",
        "  - deterministic agent",
        "  - evidence ledger",
        "  - portfolio optimization",
        "  - backtesting",
        "",
    ])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    text = render()
    if args.check:
        ok = OUT.is_file() and OUT.read_text(encoding="utf-8") == text
        print(json.dumps({"ok": ok, "version": APP_VERSION}, ensure_ascii=False))
        return 0 if ok else 1
    OUT.write_text(text, encoding="utf-8")
    print(json.dumps({"ok": True, "version": APP_VERSION}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
