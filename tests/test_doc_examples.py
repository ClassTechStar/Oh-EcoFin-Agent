"""R2-S14-T03 文档可执行 Python 代码块新进程 e2e 测试。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from scripts import verify_doc_examples as vde

ROOT = Path(__file__).resolve().parent.parent


def test_all_marked_doc_python_blocks_execute_offline_in_fresh_process():
    assert vde.main([]) == 0
    blocks = []
    for rel in vde.DOC_FILES:
        p = ROOT / rel
        if p.is_file():
            blocks.extend(vde.extract_blocks(p.read_text(encoding="utf-8")))
    assert len(blocks) >= 4  # common-mistakes / choosing-a-splitter / choosing-an-optimizer / SKILL


def test_doc_example_guard_timeout_and_offline_network_block():
    assert vde.MAX_BLOCK_SECONDS <= 30
    assert "socket.socket.connect = _doc_example_blocked" in vde.OFFLINE_BOOTSTRAP
    p = subprocess.run([sys.executable, "scripts/verify_doc_examples.py", "--list"],
                       cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0
    assert "docs/choosing-a-splitter.md#block1" in p.stdout
