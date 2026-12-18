"""发布页生成器（深度优化 §11.2）：固定五节、数据来源与缺产物时的占位说明。"""

from __future__ import annotations

import hashlib
import inspect
import json
import re
from pathlib import Path

import pytest

from backend.ops.updater import ANDROID_ASSET_RE, WINDOWS_ASSET_RE
from backend.version import APP_VERSION
from scripts import gen_release_notes as gen
from scripts import verify_changelog as changelog

ROOT = Path(__file__).resolve().parent.parent
VERSION = "9.9.9"
EXE = "OhEcoFinAgent-Setup-9.9.9.exe"
APK = "OhEcoFin-Agent-9.9.9.apk"
CHECK_HEADING = "校验：SHA-256 / 签名证书指纹"


def entry(title: str, platform: str = "三端") -> str:
    return f"- **{title}**：{title}的描述。\n  默认：无新增开关；迁移：无；回滚：还原版本；平台：{platform}。"


CHANGELOG_TEXT = (
    "# 变更日志\n\n## 未发布\n\n"
    "- **同花顺兜底**（默认关，设置页开）：`get_quote` 本地缺标的时定向行情，结果标注实际来源。\n"
    "  迁移：无数据迁移；回滚：关闭开关即可；平台：三端。\n"
    + entry("第二条", "仅桌面")
    + "\n"
    + entry("第三条", "仅 Android")
    + "\n"
    + entry("第四条")
    + "\n\n## 1.1.6（2026-12-07）\n\n- **旧条目**：没有四要素。\n"
)
SIGNING = {
    "cert_sha256": "ab" * 32,
    "cert_dn": "CN=Demo",
    "in_use_since": "9.0.0",
    "previous": {"through": "8.9.9", "status": "keystore lost"},
}
README_TEXT = (
    "# README\n\n## 已知边界\n\n前言\n\n"
    "<!-- known-limits:start -->\n- 仅在模拟器验证。\n<!-- known-limits:end -->\n"
)
SHA_EXE = hashlib.sha256(b"MZ fake exe").hexdigest()
SHA_APK = hashlib.sha256(b"fake apk").hexdigest()


def make_release_dir(tmp_path: Path, *names: str) -> Path:
    release_dir = tmp_path / "release"
    release_dir.mkdir()
    for name in names:
        (release_dir / name).write_bytes(b"MZ fake exe" if name.endswith(".exe") else b"fake apk")
    return release_dir


def build(tmp_path, *, text=CHANGELOG_TEXT, readme=README_TEXT, with_assets=True, with_signing=True) -> str:
    """用临时目录拼齐输入并生成发布页（不读写仓库里的 release/ 与数据）。"""
    release_dir = make_release_dir(tmp_path, *((EXE, APK) if with_assets else ()))
    signing_path = tmp_path / "signing.json"
    if with_signing:
        signing_path.write_text(json.dumps(SIGNING), encoding="utf-8")
    return gen.generate(
        version=VERSION,
        changelog_text=text,
        readme_text=readme,
        release_dir=release_dir,
        signing_path=signing_path,
    )


def section(page: str, heading: str) -> str:
    """取发布页某一节的正文（到下一个二级标题为止）。"""
    match = re.search(rf"^## {re.escape(heading)}\n\n(.*?)(?=\n## |\Z)", page, re.S | re.M)
    assert match, f"发布页缺少「{heading}」一节"
    return match.group(1).rstrip("\n")


# ---------- 整页结构 ----------


def test_page_has_five_sections_in_order(tmp_path):
    page = build(tmp_path)
    assert re.findall(r"^## (.+)$", page, re.M) == list(gen.SECTIONS)
    assert len(gen.SECTIONS) == 5
    assert page.startswith(f"Oh EcoFin Agent v{VERSION}\n\n## 下载哪个安装包\n")


def test_download_table_lists_artifacts_for_version(tmp_path):
    assert section(build(tmp_path), "下载哪个安装包").splitlines() == [
        "| 设备 | 文件 |",
        "|---|---|",
        f"| Windows 10/11 x64 | `{EXE}` |",
        f"| Android 8.0+ | `{APK}` |",
    ]


def test_assets_of_other_versions_are_ignored(tmp_path):
    release_dir = make_release_dir(tmp_path, "OhEcoFinAgent-Setup-1.1.6.exe")
    assert gen.find_assets(release_dir, VERSION) == [
        ("Windows 10/11 x64", EXE, None),
        ("Android 8.0+", APK, None),
    ]


def test_asset_templates_match_update_conventions():
    """发布页里的文件名必须与更新器（Python 与 Android 原生）及构建脚本的约定一致。"""
    windows, android = (template.format(version=VERSION) for _, template in gen.ASSETS)
    assert WINDOWS_ASSET_RE.fullmatch(windows) and ANDROID_ASSET_RE.fullmatch(android)
    rules = ROOT / "mobile/android/app/src/main/java/club/oh/ecofin/agent/AppUpdateRules.java"
    assert "^OhEcoFin-Agent-" in rules.read_text(encoding="utf-8")
    assert "OhEcoFin-Agent-$version.apk" in (ROOT / "mobile/build_android.ps1").read_text("utf-8-sig")


# ---------- 本版要点 ----------


def test_highlights_are_truncated_to_three_with_hint(tmp_path):
    lines = section(build(tmp_path), "本版要点").splitlines()
    assert [re.match(r"- \*\*(.+?)\*\*", line).group(1) for line in lines[:3]] == [
        "同花顺兜底", "第二条", "第三条",
    ]
    assert lines[3] == "- （另有 1 条变更未列出，详见 CHANGELOG.md）"
    assert len(lines) == 4 and all("第四条" not in line for line in lines)


def test_highlight_uses_title_and_first_sentence(tmp_path):
    first = section(build(tmp_path), "本版要点").splitlines()[0]
    assert first == "- **同花顺兜底**：`get_quote` 本地缺标的时定向行情，结果标注实际来源。"


def test_no_truncation_hint_within_limit(tmp_path):
    text = CHANGELOG_TEXT.replace(entry("第三条", "仅 Android") + "\n", "")
    text = text.replace(entry("第四条") + "\n", "")
    page = build(tmp_path, text=text)
    highlights = section(page, "本版要点")
    assert "另有" not in highlights and len(highlights.splitlines()) == 2


def test_no_entries_gives_placeholder(tmp_path):
    page = build(tmp_path, text="# 变更日志\n\n## 未发布\n\n## 1.1.6（2026-12-07）\n\n- **旧**：x\n")
    assert section(page, "本版要点") == "（CHANGELOG 里还没有本版本的条目）"


def test_entries_fall_back_to_archived_version_section(tmp_path):
    text = "# 变更日志\n\n## 未发布\n\n## 9.9.9（2027-01-01）\n\n" + entry("已归档的一条") + "\n"
    page = build(tmp_path, text=text)
    assert section(page, "本版要点") == "- **已归档的一条**：已归档的一条的描述。"


# ---------- 兼容与迁移 ----------


def test_compatibility_lists_four_elements_of_every_entry(tmp_path):
    lines = section(build(tmp_path), "兼容与迁移").splitlines()
    assert lines[0] == "- **同花顺兜底**：默认 默认关，设置页开；迁移 无数据迁移；回滚 关闭开关即可；平台 三端。"
    # 截断只作用于「本版要点」，四要素列出全部条目
    assert "- **第四条**：默认 无新增开关；迁移 无；回滚 还原版本；平台 三端。" in lines


def test_android_old_signature_hint_comes_from_signing_json(tmp_path):
    lines = section(build(tmp_path), "兼容与迁移").splitlines()
    assert (
        "- **Android 签名**：9.0.0 及之后为同一签名证书，可直接覆盖升级。"
        "8.9.9 及更早版本使用旧证书（密钥库已遗失），**必须先卸载再安装**（卸载会清除应用私有数据）。"
    ) in lines
    assert lines[-1] == f"- **Windows**：{gen.WINDOWS_UPGRADE_HINT}"


def test_signing_without_previous_certificate_skips_uninstall_hint():
    lines = gen.compatibility([], dict(SIGNING, previous={}))
    assert lines[-2] == "- **Android 签名**：9.0.0 及之后为同一签名证书，可直接覆盖升级。"
    unknown_status = gen.compatibility([], dict(SIGNING, previous={"through": "8.9.9", "status": "rotated"}))
    assert "使用旧证书（rotated）" in unknown_status[-2]


def test_missing_signing_json_gives_placeholders(tmp_path):
    page = build(tmp_path, with_signing=False)
    assert f"- **Android 签名**：{gen.SIGNING_MISSING}" in section(page, "兼容与迁移").splitlines()
    assert section(page, CHECK_HEADING).splitlines()[-1] == f"- Android 签名证书指纹：{gen.SIGNING_MISSING}"


@pytest.mark.parametrize("content", [None, "{not json", "[1, 2]"])
def test_unusable_signing_file_is_treated_as_missing(tmp_path, content):
    path = tmp_path / "signing.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert gen.load_signing(path) is None


# ---------- 校验 ----------


def test_checksums_match_file_contents(tmp_path):
    lines = section(build(tmp_path), CHECK_HEADING).splitlines()
    assert lines[:5] == [
        "| 文件 | SHA-256 |", "|---|---|",
        f"| `{EXE}` | `{SHA_EXE}` |",
        f"| `{APK}` | `{SHA_APK}` |",
        "",
    ]


def test_certificate_fingerprint_comes_from_signing_json(tmp_path):
    lines = section(build(tmp_path), CHECK_HEADING).splitlines()
    assert lines[-1] == f"- Android 签名证书指纹（SHA-256）：`{'ab' * 32}`（`CN=Demo`，自 9.0.0 起）"


def test_missing_artifacts_give_placeholder_instead_of_crash(tmp_path):
    page = build(tmp_path, with_assets=False)
    assert section(page, "下载哪个安装包").splitlines()[2:] == [
        f"| Windows 10/11 x64 | `{EXE}`（`release/` 下未找到） |",
        f"| Android 8.0+ | `{APK}`（`release/` 下未找到） |",
    ]
    lines = section(page, CHECK_HEADING).splitlines()
    assert not any(line.startswith("|") for line in lines), "没有产物就不该有 SHA-256 表"
    assert lines[0] == (
        f"- 未找到产物：`{EXE}`、`{APK}`；构建并复制到 `release/` 后重新运行本脚本即可得到 SHA-256。"
    )
    assert f"`{'ab' * 32}`" in lines[-1], "签名证书指纹不依赖产物"


def test_only_missing_artifacts_are_reported(tmp_path):
    assets = gen.find_assets(make_release_dir(tmp_path, EXE), VERSION)
    lines = gen.checksums(assets, None)
    assert f"| `{EXE}` | `{SHA_EXE}` |" in lines
    assert lines[-2] == f"- 未找到产物：`{APK}`；构建并复制到 `release/` 后重新运行本脚本即可得到 SHA-256。"


# ---------- 已知边界 ----------


def test_known_limits_copied_verbatim_from_readme_block(tmp_path):
    assert gen.known_limits(README_TEXT) == "- 仅在模拟器验证。"
    assert section(build(tmp_path), "已知边界") == "- 仅在模拟器验证。"


def test_missing_known_limits_markers_give_placeholder(tmp_path):
    page = build(tmp_path, readme="# README\n\n## 已知边界\n\n没有标记的段落\n")
    assert section(page, "已知边界") == "（README 缺少「已知边界」标记，请先补充该小节）"


@pytest.mark.parametrize("text", ["", "# 只有标题\n", "<!-- known-limits:start -->\n", "<!-- known-limits:end -->\n"])
def test_known_limits_requires_both_markers(text):
    assert gen.known_limits(text) == ""


# ---------- 命令行与真实仓库 ----------


def test_version_defaults_to_single_source():
    assert inspect.signature(gen.generate).parameters["version"].default == APP_VERSION


def test_main_prints_then_writes_the_same_page(tmp_path, capsys):
    release_dir = make_release_dir(tmp_path, EXE, APK)
    common = ["--version", VERSION, "--release-dir", str(release_dir)]
    assert gen.main(common) == 0
    printed = capsys.readouterr().out
    assert re.findall(r"^## (.+)$", printed, re.M) == list(gen.SECTIONS)
    assert capsys.readouterr().err == ""

    out = tmp_path / "notes" / "RELEASE_NOTES.md"
    assert gen.main([*common, "--write", "--out", str(out)]) == 0
    assert f"发布页已写入 {out}" in capsys.readouterr().out
    assert out.read_text(encoding="utf-8") == printed


def test_main_warns_on_stderr_when_artifacts_are_missing(tmp_path, capsys):
    release_dir = make_release_dir(tmp_path)
    assert gen.main(["--version", VERSION, "--release-dir", str(release_dir)]) == 0
    captured = capsys.readouterr()
    assert captured.err.count("[WARN]") == 2 and EXE in captured.err and APK in captured.err
    assert "未找到产物" in captured.out, "占位说明要出现在发布页里"


def test_real_repo_files_generate_a_complete_page(tmp_path):
    page = gen.generate(release_dir=tmp_path)  # 空目录：不依赖本机 release/ 里是否有产物
    assert re.findall(r"^## (.+)$", page, re.M) == list(gen.SECTIONS)
    real_entries = changelog.version_entries(
        (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), APP_VERSION
    )
    assert real_entries, "CHANGELOG「未发布」或当前版本段应至少有一条"
    assert section(page, "本版要点") == "\n".join(gen.highlights(real_entries))
    assert section(page, "已知边界") == gen.known_limits((ROOT / "README.md").read_text(encoding="utf-8"))
    signing = gen.load_signing(gen.SIGNING_JSON)
    assert f"`{signing['cert_sha256']}`" in section(page, CHECK_HEADING)


def test_readme_release_checklist_calls_the_generator():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    checklist = readme.split("### 3) 发布清单", 1)[1].split("## Android 端", 1)[0]
    assert "scripts/gen_release_notes.py --write" in checklist
    assert "RELEASE_NOTES.md" in checklist and "已知边界" in checklist


def test_readme_known_limits_block_is_a_bullet_list():
    block = gen.known_limits((ROOT / "README.md").read_text(encoding="utf-8"))
    assert block
    assert all(line.startswith("- ") for line in block.splitlines())
