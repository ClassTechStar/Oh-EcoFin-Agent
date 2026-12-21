"""统一多尺寸图标脚本（深度优化方案 §12）：以 xxxhdpi 源图生成全部密度档并核对尺寸。"""

from __future__ import annotations

import shutil
import struct
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "build_icons.mjs"
EXPECTED = {
    "mdpi": {"ic_launcher.png": 48, "ic_launcher_round.png": 48, "ic_launcher_foreground.png": 108},
    "hdpi": {"ic_launcher.png": 72, "ic_launcher_round.png": 72, "ic_launcher_foreground.png": 162},
    "xhdpi": {"ic_launcher.png": 96, "ic_launcher_round.png": 96, "ic_launcher_foreground.png": 216},
    "xxhdpi": {"ic_launcher.png": 144, "ic_launcher_round.png": 144, "ic_launcher_foreground.png": 324},
    "xxxhdpi": {"ic_launcher.png": 192, "ic_launcher_round.png": 192, "ic_launcher_foreground.png": 432},
}


def _png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as handle:
        head = handle.read(33)
    assert head[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", head[16:24])
    return width, height


@pytest.mark.skipif(shutil.which("node") is None, reason="后端 CI job 无 node（前端 job 构建时已有 node）")
def test_build_icons_generates_all_densities(tmp_path):
    result = subprocess.run(
        ["node", str(SCRIPT), "--out-dir", str(tmp_path)],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert result.returncode == 0, result.stderr or result.stdout
    for density, files in EXPECTED.items():
        for name, size in files.items():
            target = tmp_path / f"mipmap-{density}" / name
            assert target.is_file(), target
            assert _png_size(target) == (size, size)


def test_build_icons_script_uses_only_node_builtins():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "from 'node:" in source
    for forbidden in ("from 'sharp'", "from 'canvas'", "require('sharp')"):
        assert forbidden not in source
