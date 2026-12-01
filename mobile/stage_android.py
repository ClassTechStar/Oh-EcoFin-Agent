"""Android APK 构建前置：把 Python 后端与前端资产 stage 进 Chaquopy 源集。

用法（构建前执行一次）：
  python mobile/stage_android.py

内容：
- backend/ 全部 .py（排除 __pycache__）→ app/src/main/python/backend/
- frontend/dist → app/src/main/python/frontend/dist（后端 static 托管）
- config.yaml.example → app/src/main/python/config.yaml
- tests/cassettes_frozen → app/src/main/python/backend/android_data/cassettes_frozen

pydantic v2→v1 的适配是运行时层（backend/android_compat.py），stage 不做
源码转换。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_PYTHON = ROOT / "mobile" / "android" / "app" / "src" / "main" / "python"

COPY_TREES = [
    (ROOT / "backend", SRC_PYTHON / "backend"),
    (ROOT / "frontend" / "dist", SRC_PYTHON / "frontend" / "dist"),
    (ROOT / "tests" / "cassettes_frozen",
     SRC_PYTHON / "backend" / "android_data" / "cassettes_frozen"),
]
COPY_FILES = [
    (ROOT / "config.yaml.example", SRC_PYTHON / "config.yaml"),
]

EXCLUDE_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache"}
EXCLUDE_NAMES = {".env"}


def clear_python_dir() -> None:
    if SRC_PYTHON.is_dir():
        shutil.rmtree(SRC_PYTHON)


def copy_tree(src: Path, dst: Path) -> int:
    copied = 0
    for item in src.rglob("*"):
        if any(part in EXCLUDE_PARTS for part in item.parts):
            continue
        if item.is_file() and item.name not in EXCLUDE_NAMES:
            target = dst / item.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
            copied += 1
    return copied


def main() -> int:
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        print("[stage] frontend/dist 不存在——先执行 npm run build", file=sys.stderr)
        return 1
    clear_python_dir()
    total = 0
    for src, dst in COPY_TREES:
        if not src.is_dir():
            print(f"[stage] 缺少目录: {src}", file=sys.stderr)
            return 1
        total += copy_tree(src, dst)
    for src, dst in COPY_FILES:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        total += 1
    print(f"[stage] 完成：{total} 个文件 → {SRC_PYTHON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
