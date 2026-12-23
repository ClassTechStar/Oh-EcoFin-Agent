"""依赖许可证扫描（M9）。

分类：
  allowed    MIT/BSD/Apache/ISC/MPL/PSF 等宽松许可
  review     GPL/LGPL（分发前需复核）
  exception  已登记的已知例外（如 backtrader GPL，仅本地教学演示）
  conflict   AGPL/SSPL/Business Source/专有
默认仅 conflict 退出 1；--strict 时 review/unknown 也失败。
"""

from __future__ import annotations

import argparse
import json
import re
from importlib.metadata import distributions
from pathlib import Path

LOCK_FILE = Path(__file__).resolve().parent.parent / "requirements.lock.txt"

PERMISSIVE = ("MIT", "BSD", "APACHE", "ISC", "MPL", "PSF", "ZLIB", "CC0",
              "UNLICENSE", "0BSD", "PYTHON SOFTWARE FOUNDATION")
COPYLEFT = ("GPL", "LGPL")
DENIED = ("AGPL", "SSPL", "BUSINESS SOURCE", "PROPRIETARY", "COMMONS CLAUSE")

#: 已人工复核的例外：仅用于本地教学演示，不随二进制分发
KNOWN_EXCEPTIONS = {
    "backtrader": "GPLv3+；仅本地教学演示使用，商业分发前需替换或取得授权",
    "ecos": "GPLv3（cvxpy 可选求解器）；商业分发前需替换或取得授权",
}
#: 元数据缺失许可证的已知包
KNOWN_LICENSES = {
    "clr-loader": "MIT",
    "clr_loader": "MIT",
    "pythonnet": "MIT",
    "duckdb": "MIT",
}


def _license_text(dist) -> str:
    meta = dist.metadata
    parts = [
        meta.get("License-Expression") or "",
        meta.get("License") or "",
    ]
    for classifier in meta.get_all("Classifier") or []:
        if classifier.startswith("License ::"):
            parts.append(classifier)
    return " ".join(" ".join(str(p).split()) for p in parts).strip()


def _classify(name: str, text: str, classifiers: list[str]) -> tuple[str, str]:
    if name in KNOWN_EXCEPTIONS:
        return "exception", KNOWN_EXCEPTIONS[name]
    if not text.strip() and name in KNOWN_LICENSES:
        return "allowed", KNOWN_LICENSES[name]
    joined = " ".join(classifiers).upper()
    if any(token in joined for token in DENIED):
        return "conflict", joined
    if any(token in joined for token in COPYLEFT):
        return "review", joined or text
    if any(token in joined for token in PERMISSIVE):
        return "allowed", joined
    upper = text.upper()
    # 长许可证正文可能包含 “GPL” 等第三方组件说明；先识别宽松模板
    if ("REDISTRIBUTION AND USE IN SOURCE AND BINARY FORMS" in upper
            or "PERMISSION IS HEREBY GRANTED" in upper
            or "APACHE LICENSE" in upper):
        return "allowed", text[:120]
    if len(text) <= 80:
        if any(token in upper for token in DENIED):
            return "conflict", text
        if any(token in upper for token in COPYLEFT):
            return "review", text
        if any(token in upper for token in PERMISSIVE):
            return "allowed", text
    return "unknown", text or "metadata missing"


def _norm_name(name: str) -> str:
    """PEP 503 包名归一化（如 PyPortfolioOpt → pyportfolioopt）。"""
    return re.sub(r"[-_.]+", "-", str(name or "").strip()).lower()


def declared_names(lock_path: Path | None = None) -> set[str]:
    """读取 requirements.lock.txt 中的声明依赖包名（忽略注释与环境标记）。"""
    names: set[str] = set()
    for line in Path(lock_path or LOCK_FILE).read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        token = re.split(r"[=<>!~;\[]", text, maxsplit=1)[0].strip()
        if token:
            names.add(_norm_name(token))
    return names


def scan(all_installed: bool = False, lock_path: Path | None = None) -> dict:
    """扫描许可证；默认限定声明依赖闭包，--all-installed 审计整台机器环境。

    默认限定 lock 清单是为了让本地结果与 CI 环境一致：开发者本机额外安装的
    qrcode / pyinstaller 等工具不属于项目交付依赖，不应让 CI 同源扫描产生假冲突。
    """
    allowed = None if all_installed else declared_names(lock_path)
    rows = []
    for dist in distributions():
        raw_name = dist.metadata.get("Name") or ""
        key = _norm_name(raw_name)
        if not key or (allowed is not None and key not in allowed):
            continue
        text = _license_text(dist)
        classifiers = [c for c in (dist.metadata.get_all("Classifier") or [])
                       if c.startswith("License ::")]
        status, detail = _classify(key, text, classifiers)
        rows.append({"name": _norm_name(raw_name), "version": dist.version,
                     "status": status, "license": detail[:200]})
    rows.sort(key=lambda row: (row["status"] != "conflict",
                               row["status"] != "review", row["name"]))
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {"scope": "all_installed" if all_installed else str(lock_path or LOCK_FILE.name),
            "counts": counts, "packages": rows}


def main() -> int:
    parser = argparse.ArgumentParser(description="依赖许可证扫描")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--strict", action="store_true", help="review/unknown 也失败")
    parser.add_argument("--all-installed", action="store_true",
                        help="扫描当前 Python 环境全部已安装包（默认只扫 requirements.lock.txt）")
    args = parser.parse_args()
    result = scan(all_installed=args.all_installed)
    conflicts = [p for p in result["packages"] if p["status"] == "conflict"]
    reviews = [p for p in result["packages"] if p["status"] == "review"]
    unknown = [p for p in result["packages"] if p["status"] == "unknown"]
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"许可证扫描（范围 {result['scope']}）:", result["counts"])
        for pkg in conflicts:
            print(f"  ❌ CONFLICT {pkg['name']} {pkg['version']}: {pkg['license']}")
        for pkg in reviews:
            print(f"  ⚠️ REVIEW   {pkg['name']} {pkg['version']}: {pkg['license']}")
        for pkg in unknown[:10]:
            print(f"  ❓ UNKNOWN  {pkg['name']} {pkg['version']}: {pkg['license']}")
    failed = bool(conflicts) or (args.strict and (reviews or unknown))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
