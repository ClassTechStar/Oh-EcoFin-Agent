"""生成 PyInstaller 版本资源脚本（finagent.exe 的「详细信息」页），版本号取 backend/version.py。

用法（由 desktop/build.ps1 调用，也可手动执行）：
  python desktop/gen_version_info.py [输出路径]      默认 desktop/version_info.txt（不入库）

版本号唯一来源是 backend/version.py，因此这里不会再多出一处需要手工同步的版本串。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.version import APP_VERSION  # noqa: E402

TEMPLATE = """\
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={filevers}, prodvers={filevers}, mask=0x3f, flags=0x0,
    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([
      StringTable('080404b0', [
        StringStruct('CompanyName', 'ClassTechStar'),
        StringStruct('FileDescription', '哦经金智能体 · Oh EcoFin Agent'),
        StringStruct('FileVersion', '{text_version}'),
        StringStruct('InternalName', 'finagent'),
        StringStruct('OriginalFilename', 'finagent.exe'),
        StringStruct('ProductName', 'Oh EcoFin Agent'),
        StringStruct('ProductVersion', '{text_version}'),
      ]),
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])]),
  ],
)
"""


def file_version(text: str) -> tuple[int, int, int, int]:
    """'1.1.4' / '1.1.4-rc1' → (1, 1, 4, 0)；非法版本直接报错，避免产出错误的版本资源。"""
    head = text.split("-", 1)[0].split(".")
    if not 2 <= len(head) <= 4 or not all(part.isdigit() for part in head):
        raise SystemExit(f"APP_VERSION 无法转换为文件版本号：{text!r}")
    nums = [int(part) for part in head]
    return (*nums, *(0 for _ in range(4 - len(nums))))  # type: ignore[return-value]


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else ROOT / "desktop" / "version_info.txt"
    text = TEMPLATE.format(filevers=file_version(APP_VERSION), text_version=APP_VERSION)
    out.write_text(text, encoding="utf-8")
    print(f"version info → {out}（{APP_VERSION}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
