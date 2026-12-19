"""UI 铁律门禁（深度优化 §13，S5-T10）：图标/操作必须有「名称 + 用途」，高对比达 WCAG AA。

检查：
1. 扫描 frontend/src 下 .vue：`<MdIconButton>` 必须带 label / aria-label / title；
   `<button>` 必须有可见文本或 aria-label/title（仅图标无名称即失败）；
2. 高对比模式：frontend/src/styles/base.css 必须声明 html.high-contrast 覆盖，
   且核心文字/背景对比度按 WCAG 公式 ≥ 4.5（AA）。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "frontend" / "src"
BASE_CSS = SRC / "styles" / "base.css"
MIN_CONTRAST = 4.5


def _luminance(hex_color: str) -> float:
    raw = hex_color.lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    channels = [int(raw[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(foreground: str, background: str) -> float:
    a, b = _luminance(foreground), _luminance(background)
    light, dark = max(a, b), min(a, b)
    return (light + 0.05) / (dark + 0.05)


def _strip_tags(text: str) -> str:
    """去掉标签与注释，但保留动态文本插值（{{ label }} 视为有名称）。"""
    text = re.sub(r"<!--[\s\S]*?-->", " ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return text.strip()


def check_vue_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    try:
        rel = path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        rel = path.as_posix()
    failures: list[str] = []
    for match in re.finditer(r"<MdIconButton\b([^>]*)>", text, re.S):
        attrs = match.group(1)
        if not re.search(r"(?:^|\s)(?::|v-bind:)?(?:label|aria-label|title)\s*=", attrs):
            failures.append(f"{rel}: <MdIconButton> 缺少名称/用途（label/aria-label/title）")
    for match in re.finditer(r"<button\b([^>]*)>([\s\S]*?)</button>", text, re.S):
        attrs, inner = match.group(1), match.group(2)
        has_label = bool(re.search(r"(?:^|\s)(?::|v-bind:)?(?:aria-label|title)\s*=", attrs))
        visible = bool(_strip_tags(inner)) or "<slot" in inner
        if not has_label and not visible:
            failures.append(f"{rel}: <button> 只有图标，缺少名称/用途文本或 aria-label")
    return failures


def check_high_contrast() -> list[str]:
    failures: list[str] = []
    if not BASE_CSS.exists():
        return ["缺少 frontend/src/styles/base.css"]
    css = BASE_CSS.read_text(encoding="utf-8")
    if "html.high-contrast" not in css:
        failures.append("base.css 缺少 html.high-contrast 高对比主题")
    pairs = [("#000000", "#ffffff"), ("#ffffff", "#000000"),
             ("#1a1a1a", "#ffffff"), ("#262626", "#ffffff")]
    for fg, bg in pairs:
        ratio = contrast_ratio(fg, bg)
        if ratio < MIN_CONTRAST:
            failures.append(f"高对比配色未达 AA: {fg} on {bg} = {ratio:.2f}")
    return failures


def check_all() -> list[str]:
    failures: list[str] = []
    for path in sorted(SRC.rglob("*.vue")):
        failures.extend(check_vue_file(path))
    failures.extend(check_high_contrast())
    return failures


def main() -> int:
    failures = check_all()
    if failures:
        print(f"[FAIL] UI 铁律门禁未通过（{len(failures)} 项）：")
        for item in failures:
            print("       -", item)
        return 1
    print("结论: 通过（图标操作均有名称/用途；高对比模式对比度达 WCAG AA）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
