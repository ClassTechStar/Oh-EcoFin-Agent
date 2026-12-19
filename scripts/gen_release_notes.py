"""发布页生成器（深度优化 §11.2）：从 CHANGELOG 生成固定五节的发布页，避免手抄。

用法（仓库根目录）：
    .venv/Scripts/python.exe scripts/gen_release_notes.py            # 打印到标准输出
    .venv/Scripts/python.exe scripts/gen_release_notes.py --write    # 写入 release/RELEASE_NOTES.md

五节与各自的数据来源（都取仓库内已有的事实，不在这里另写一份）：
1. 下载哪个安装包 —— release/ 下本版本的安装包，版本取 backend/version.py；
2. 本版要点 —— CHANGELOG「未发布」的前三条（已归档则取该版本段），超出截断并提示；
3. 兼容与迁移 —— 每条的四要素 + Android 签名提示（mobile/release-signing.json）；
4. 校验 —— release/ 产物的 SHA-256 与 Android 签名证书指纹，无产物时给占位说明；
5. 已知边界 —— 原样取 README「已知边界」小节（注释标记之间），保持同源。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.version import APP_VERSION  # noqa: E402
from scripts import verify_changelog as changelog  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
RELEASE_DIR = ROOT / "release"
SIGNING_JSON = ROOT / "mobile" / "release-signing.json"
NOTES_FILE = RELEASE_DIR / "RELEASE_NOTES.md"
LIMITS_BEGIN = "<!-- known-limits:start -->"
LIMITS_END = "<!-- known-limits:end -->"
MAX_HIGHLIGHTS = 3
SECTIONS = ("下载哪个安装包", "本版要点", "兼容与迁移", "校验：SHA-256 / 签名证书指纹", "已知边界")
#: 设备 → 产物文件名（与应用内更新 Python / Android 原生两侧的资产名约定、README 发布清单一致）
ASSETS = (
    ("Windows 10/11 x64", "OhEcoFinAgent-Setup-{version}.exe"),
    ("Android 8.0+", "OhEcoFin-Agent-{version}.apk"),
)
SIGNING_STATUS_LABELS = {"keystore lost": "密钥库已遗失"}
WINDOWS_UPGRADE_HINT = (
    "覆盖安装即可，API Key、数据集、报告与自选股数据保留；应用内更新需要同意管理员授权（UAC）。"
)
SIGNING_MISSING = "（未找到 `mobile/release-signing.json`）"


def find_assets(release_dir: Path, version: str) -> list[tuple[str, str, Path | None]]:
    """本版本的安装包：(设备, 文件名, 路径)；release/ 下没有的为 None。"""
    found = []
    for device, template in ASSETS:
        name = template.format(version=version)
        path = release_dir / name
        found.append((device, name, path if path.is_file() else None))
    return found


def load_signing(path: Path) -> dict | None:
    """读取 Android 签名证书信息；文件缺失或不是 JSON 对象时返回 None。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def known_limits(text: str) -> str:
    """取 README「已知边界」标记之间的内容；缺标记返回空串。"""
    if LIMITS_BEGIN not in text or LIMITS_END not in text:
        return ""
    return text.split(LIMITS_BEGIN, 1)[1].split(LIMITS_END, 1)[0].strip()


def highlights(entries: list[changelog.Entry]) -> list[str]:
    """本版要点：前三条的「标题：摘要」；超出部分截断并提示还有几条。"""
    if not entries:
        return ["（CHANGELOG 里还没有本版本的条目）"]
    lines = []
    for entry in entries[:MAX_HIGHLIGHTS]:
        summary = f"：{entry.summary}" if entry.summary else ""
        lines.append(f"- **{entry.title}**{summary}")
    rest = len(entries) - MAX_HIGHLIGHTS
    if rest > 0:
        lines.append(f"- （另有 {rest} 条变更未列出，详见 CHANGELOG.md）")
    return lines


def compatibility(entries: list[changelog.Entry], signing: dict | None) -> list[str]:
    """兼容与迁移：每条的四要素、Android 签名提示、Windows 升级提示。"""
    lines = []
    for entry in entries:
        elements = "；".join(f"{name} {entry.fields.get(name, '（未注明）')}" for name in changelog.FIELDS)
        lines.append(f"- **{entry.title}**：{elements}。")
    since = signing.get("in_use_since") if signing else None
    if not since:
        lines.append(f"- **Android 签名**：{SIGNING_MISSING}")
    else:
        line = f"- **Android 签名**：{since} 及之后为同一签名证书，可直接覆盖升级。"
        previous = signing.get("previous") or {}
        if previous.get("through"):
            raw_status = previous.get("status") or ""
            status = SIGNING_STATUS_LABELS.get(raw_status, raw_status)
            line += (
                f"{previous['through']} 及更早版本使用旧证书（{status}），"
                "**必须先卸载再安装**（卸载会清除应用私有数据）。"
            )
        lines.append(line)
    lines.append(f"- **Windows**：{WINDOWS_UPGRADE_HINT}")
    return lines


def checksums(assets: list[tuple[str, str, Path | None]], signing: dict | None) -> list[str]:
    """校验：产物的 SHA-256 表与 Android 签名证书指纹；缺产物 / 缺文件时给占位说明。"""
    lines = []
    present = [(name, path) for _, name, path in assets if path]
    if present:
        lines += ["| 文件 | SHA-256 |", "|---|---|"]
        lines += [f"| `{name}` | `{sha256_of(path)}` |" for name, path in present]
        lines.append("")
    missing = [name for _, name, path in assets if not path]
    if missing:
        names = "、".join(f"`{name}`" for name in missing)
        lines.append(f"- 未找到产物：{names}；构建并复制到 `release/` 后重新运行本脚本即可得到 SHA-256。")
    cert = signing.get("cert_sha256") if signing else None
    if cert:
        detail = f"（`{signing.get('cert_dn', '')}`，自 {signing.get('in_use_since', '')} 起）"
        lines.append(f"- Android 签名证书指纹（SHA-256）：`{cert}`{detail}")
    else:
        lines.append(f"- Android 签名证书指纹：{SIGNING_MISSING}")
    return lines


def render(
    version: str,
    entries: list[changelog.Entry],
    assets: list[tuple[str, str, Path | None]],
    signing: dict | None,
    limits: str,
) -> str:
    """拼出发布页：标题 + 固定五节。"""
    download = ["| 设备 | 文件 |", "|---|---|"]
    for device, name, path in assets:
        note = "" if path else "（`release/` 下未找到）"
        download.append(f"| {device} | `{name}`{note} |")
    sections = (
        (SECTIONS[0], download),
        (SECTIONS[1], highlights(entries)),
        (SECTIONS[2], compatibility(entries, signing)),
        (SECTIONS[3], checksums(assets, signing)),
        (SECTIONS[4], limits.splitlines() or ["（README 缺少「已知边界」标记，请先补充该小节）"]),
    )
    parts = [f"Oh EcoFin Agent v{version}"]
    parts += [f"## {heading}\n\n" + "\n".join(lines) for heading, lines in sections]
    return "\n\n".join(parts) + "\n"


def generate(
    *,
    version: str = APP_VERSION,
    changelog_text: str | None = None,
    readme_text: str | None = None,
    release_dir: Path = RELEASE_DIR,
    signing_path: Path = SIGNING_JSON,
) -> str:
    """从真实文件生成发布页；各输入都可用参数替换（测试用临时目录，不读写仓库数据）。"""
    text = changelog.CHANGELOG.read_text(encoding="utf-8") if changelog_text is None else changelog_text
    readme = README.read_text(encoding="utf-8") if readme_text is None else readme_text
    return render(
        version,
        changelog.version_entries(text, version),
        find_assets(release_dir, version),
        load_signing(signing_path),
        known_limits(readme),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="从 CHANGELOG 生成发布页（固定五节）")
    parser.add_argument("--write", action="store_true", help="写入 release/RELEASE_NOTES.md（默认打印）")
    parser.add_argument("--version", default=APP_VERSION, help="版本号（默认取 backend/version.py）")
    parser.add_argument("--release-dir", default=str(RELEASE_DIR), help="安装包所在目录")
    parser.add_argument("--out", default=str(NOTES_FILE), help="--write 时的输出文件")
    args = parser.parse_args(argv)
    release_dir = Path(args.release_dir)
    page = generate(version=args.version, release_dir=release_dir)
    for _, name, path in find_assets(release_dir, args.version):
        if not path:
            print(f"[WARN] {release_dir} 下未找到 {name}，下载表与 SHA-256 将给占位说明", file=sys.stderr)
    if args.write:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(page, encoding="utf-8")
        print(f"发布页已写入 {out}")
    else:
        sys.stdout.write(page)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
