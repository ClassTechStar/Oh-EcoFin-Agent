#!/usr/bin/env python3
"""在新子进程 + 隔离临时 DB + 清空密钥 + 禁网环境执行文档标记 Python 代码块（第二轮 §14）。

单块超时 ≤30s；任何块非 0 退出即整体失败，防止文档示例腐化。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC_FILES = (
    "README.md", "docs/common-mistakes.md", "docs/choosing-a-splitter.md",
    "docs/choosing-an-optimizer.md", "docs/DESIGN.md", "docs/SETUP.md",
    "docs/FAQ.md", "skills/ohecofin/SKILL.md",
)
MAX_BLOCK_SECONDS = 30
BLOCK_RE = re.compile(r"^```python\n(.*?)^```$", re.MULTILINE | re.DOTALL)
OFFLINE_BOOTSTRAP = (
    "import socket\n"
    "def _doc_example_blocked(*args, **kwargs):\n"
    "    raise RuntimeError('doc examples are offline')\n"
    "socket.socket.connect = _doc_example_blocked\n"
)


def extract_blocks(text: str) -> list[str]:
    return [m.group(1).strip("\n") for m in BLOCK_RE.finditer(text) if m.group(1).strip()]


def clean_env(tmp_dir: Path) -> dict[str, str]:
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("FINAGENT_") and ("KEY" in k or "TOKEN" in k or "SECRET" in k):
            env.pop(k, None)
    env.update({
        "FINAGENT_DB_PATH": str(tmp_dir / "doc-example.db"),
        "TMP": str(tmp_dir), "TEMP": str(tmp_dir), "TMPDIR": str(tmp_dir),
        "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1",
        "FINAGENT_APP__DEMO_MODE": "true",
    })
    return env


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--list", action="store_true", help="仅列出发现的文档代码块")
    args = ap.parse_args(argv)

    items = []
    for rel in DOC_FILES:
        path = ROOT / rel
        if not path.is_file():
            continue
        for idx, code in enumerate(extract_blocks(path.read_text(encoding="utf-8")), start=1):
            items.append((f"{rel}#block{idx}", code))

    if args.list:
        print(json.dumps([name for name, _ in items], ensure_ascii=False, indent=2))
        return 0

    failures = []
    with tempfile.TemporaryDirectory(prefix="oh-ecofin-doc-ex-") as td:
        tmp_dir = Path(td)
        env = clean_env(tmp_dir)
        for name, code in items:
            script = tmp_dir / "block.py"
            script.write_text(OFFLINE_BOOTSTRAP + "\n" + code + "\n", encoding="utf-8")
            try:
                proc = subprocess.run(
                    [sys.executable, "-c", f"exec(compile(open(r'{script}', encoding='utf-8').read(), '{name}', 'exec'))"],
                    cwd=str(ROOT), env=env, capture_output=True, text=True,
                    timeout=MAX_BLOCK_SECONDS, encoding="utf-8", errors="replace")
            except subprocess.TimeoutExpired:
                failures.append({"doc": name, "error": f"超时 >{MAX_BLOCK_SECONDS}s"})
                continue
            if proc.returncode != 0:
                failures.append({"doc": name, "error": (proc.stderr or proc.stdout)[-500:]})

    result = {
        "ok": not failures, "docs_checked": len(DOC_FILES), "blocks_checked": len(items),
        "timeout_seconds_per_block": MAX_BLOCK_SECONDS, "offline": True,
        "failures": failures,
    }
    print(json.dumps(result, ensure_ascii=False))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
