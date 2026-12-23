#!/usr/bin/env python3
"""全仓 Markdown 相对链接与文件内锚点递归校验（第二轮 §14 / R2-S14-T04）。

排除 .venv / node_modules / build / dist / data / .workbuddy / .git 等非源码目录；
只校验相对路径与目标文件内标题锚点，外部 http(s)/mailto 链接不发起网络请求。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {
    ".git", ".venv", "venv", "node_modules", "build", "dist", "data",
    ".workbuddy", ".pytest_cache", ".ruff_cache", ".android-test-libs",
}
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+[^)]*)?\)")
HEADING_RE = re.compile(r"^#{1,6}\s+(.+?)\s*#*$", re.MULTILINE)
EXPLICIT_ANCHOR_RE = re.compile(r"<a\s+(?:id|name)=[\"']([^\"']+)[\"']", re.IGNORECASE)


def markdown_files(root: Path = ROOT) -> list[Path]:
    out = []
    for path in root.rglob("*.md"):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        out.append(path)
    return sorted(out)


def slugify_heading(text: str) -> str:
    """GitHub 风格中文/英文标题锚点：去标点、空格转连字符、保留中文与字母数字。"""
    s = re.sub(r"[`*_~\[\]()（）【】《》\"'：:，,。；;、？?！!·–—/\\|.]", "", str(text or ""))
    s = re.sub(r"\s+", "-", s.strip().lower())
    return s


def heading_anchors(text: str) -> set[str]:
    out = set()
    for m in HEADING_RE.finditer(text):
        out.add(slugify_heading(m.group(1)))
    for m in EXPLICIT_ANCHOR_RE.finditer(text):
        out.add(m.group(1).strip().lower())
    return out


def check_links(root: Path = ROOT) -> dict:
    errors: list[str] = []
    total_links = 0
    files = markdown_files(root)
    root_resolved = root.resolve()
    for md in files:
        text = md.read_text(encoding="utf-8", errors="ignore")
        anchors = heading_anchors(text)
        for raw in LINK_RE.findall(text):
            target = raw.strip().strip("<>").split("#", 1)[0]
            anchor = raw.strip().strip("<>").split("#", 1)[1] if "#" in raw else ""
            if not target and not anchor:
                continue
            if target.startswith(("http://", "https://", "mailto:", "data:")):
                continue
            total_links += 1
            rel_label = md.relative_to(root)
            if not target:
                if anchor and anchor.strip().lower() not in anchors:
                    errors.append(f"{rel_label}: 同文件锚点不存在 #{anchor}")
                continue
            candidate = (md.parent / target).resolve()
            try:
                candidate.relative_to(root_resolved)
            except ValueError:
                errors.append(f"{rel_label}: 越界链接 {target}")
                continue
            if not candidate.exists():
                errors.append(f"{rel_label}: 断链 {target}")
                continue
            if anchor and candidate.suffix.lower() == ".md":
                target_anchors = heading_anchors(candidate.read_text(encoding="utf-8", errors="ignore"))
                if anchor.strip().lower() not in target_anchors:
                    errors.append(f"{rel_label}: 目标锚点不存在 {target}#{anchor}")
    return {"ok": not errors, "files": len(files), "links": total_links, "errors": errors[:50]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="只读校验（默认行为）")
    ap.add_argument("--root", default="", help="可选：指定待校验根目录（用于单元测试隔离）")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve() if args.root else ROOT
    result = check_links(root)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
