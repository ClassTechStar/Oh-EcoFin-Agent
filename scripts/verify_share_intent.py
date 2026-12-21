"""分享接收门禁（深度优化方案 §5 / §15-S3）：清单与白名单一致。

检查五件事，任一不一致即失败：
1. 文档白名单与 MIME 表：``DOCUMENT_SUFFIXES`` 含 pdf/txt/md/html，``SHARE_MIME_WHITELIST``
   与 ``DOCUMENT_MIME_TYPES`` 同源，不含 ``*/*`` 通配；
2. AndroidManifest：MainActivity 的 SEND / SEND_MULTIPLE intent-filter 的 mimeType
   集合与白名单逐一相等，且带 DEFAULT category；
3. MainActivity：注册 ShareIntentPlugin 并在 onCreate / onNewIntent 调 receive；
4. ShareIntentPlugin：存在并覆盖冷启动取件（getPending）与清空（clear）；
5. 前端：useShareIntent 存在且 App.vue 启动时 bootstrap、DocumentsView 消费分享载荷。

用法（仓库根目录）：
    python scripts/verify_share_intent.py
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ANDROID_NS = "{http://schemas.android.com/apk/res/android}"
MANIFEST = ROOT / "mobile" / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
MAIN_ACTIVITY = (ROOT / "mobile" / "android" / "app" / "src" / "main"
                 / "java" / "club" / "oh" / "ecofin" / "agent" / "MainActivity.java")
PLUGIN_JAVA = (ROOT / "mobile" / "android" / "app" / "src" / "main"
               / "java" / "club" / "oh" / "ecofin" / "agent" / "ShareIntentPlugin.java")
FRONTEND = ROOT / "frontend" / "src"


def check_whitelist() -> list[str]:
    """文档后缀白名单与分享 MIME 白名单同源。"""
    from backend.datasets.documents import (
        DOCUMENT_MIME_TYPES,
        DOCUMENT_SUFFIXES,
        SHARE_MIME_WHITELIST,
    )

    problems: list[str] = []
    required_suffixes = {".pdf", ".txt", ".md", ".html"}
    missing = sorted(required_suffixes - set(DOCUMENT_SUFFIXES))
    if missing:
        problems.append(f"文档后缀白名单缺少：{missing}")
    if not SHARE_MIME_WHITELIST:
        problems.append("分享 MIME 白名单为空")
    if any("*" in mime for mime in SHARE_MIME_WHITELIST):
        problems.append("分享 MIME 白名单不得包含通配符（*）")
    mapped = set(DOCUMENT_MIME_TYPES.values())
    for mime in SHARE_MIME_WHITELIST:
        if mime not in mapped:
            problems.append(f"分享 MIME {mime} 不在文档 MIME 表中（不同源）")
    return problems


def manifest_share_mimes(manifest_path: Path = MANIFEST) -> tuple[list[str], list[str]]:
    """返回 (MIME 集合, 问题列表)：只读取带 SEND / SEND_MULTIPLE 的 intent-filter。"""
    problems: list[str] = []
    if not manifest_path.is_file():
        return [], [f"缺少 AndroidManifest：{manifest_path}"]
    try:
        root = ET.parse(manifest_path).getroot()
    except ET.ParseError as e:
        return [], [f"AndroidManifest 解析失败：{e}"]
    mimes: set[str] = set()
    for intent_filter in root.iter("intent-filter"):
        actions = {node.attrib.get(f"{ANDROID_NS}name", "") for node in intent_filter}
        if not any(action in ("android.intent.action.SEND",
                              "android.intent.action.SEND_MULTIPLE")
                   for action in actions):
            continue
        categories = {node.attrib.get(f"{ANDROID_NS}name", "")
                      for node in intent_filter.findall("category")}
        if "android.intent.category.DEFAULT" not in categories:
            problems.append("SEND intent-filter 缺少 android.intent.category.DEFAULT")
        for data in intent_filter.findall("data"):
            mime = data.attrib.get(f"{ANDROID_NS}mimeType", "")
            if mime:
                mimes.add(mime)
    return sorted(mimes), problems


def check_manifest(manifest_path: Path = MANIFEST) -> list[str]:
    from backend.datasets.documents import SHARE_MIME_WHITELIST

    mimes, problems = manifest_share_mimes(manifest_path)
    if not mimes:
        problems.append("AndroidManifest 没有 SEND / SEND_MULTIPLE 的 mimeType 声明")
        return problems
    expected = sorted(SHARE_MIME_WHITELIST)
    if mimes != expected:
        problems.append(f"清单 mimeType {mimes} 与白名单 {expected} 不一致")
    if any("*" in mime for mime in mimes):
        problems.append("清单 mimeType 不得包含通配符（*/*）")
    return problems


def check_android_code(main_activity: Path = MAIN_ACTIVITY,
                       plugin: Path = PLUGIN_JAVA) -> list[str]:
    problems: list[str] = []
    if not main_activity.is_file():
        return [f"缺少 MainActivity：{main_activity}"]
    main_source = main_activity.read_text(encoding="utf-8")
    for needle, label in (
        ("registerPlugin(ShareIntentPlugin.class)", "MainActivity 未注册 ShareIntentPlugin"),
        ("onNewIntent", "MainActivity 未覆盖 onNewIntent（热启动分享接收）"),
        ("ShareIntentPlugin.receive", "MainActivity 未调用 ShareIntentPlugin.receive"),
    ):
        if needle not in main_source:
            problems.append(label)
    if not plugin.is_file():
        return [*problems, f"缺少 ShareIntentPlugin：{plugin}"]
    plugin_source = plugin.read_text(encoding="utf-8")
    for needle, label in (
        ("Intent.ACTION_SEND_MULTIPLE", "ShareIntentPlugin 未处理 SEND_MULTIPLE"),
        ("getPending", "ShareIntentPlugin 缺少冷启动取件 getPending"),
        ("clear", "ShareIntentPlugin 缺少 clear"),
        ("notifyListeners", "ShareIntentPlugin 缺少热启动 notifyListeners"),
    ):
        if needle not in plugin_source:
            problems.append(label)
    return problems


def check_frontend(frontend: Path = FRONTEND) -> list[str]:
    problems: list[str] = []
    composable = frontend / "composables" / "useShareIntent.ts"
    if not composable.is_file():
        return [f"缺少前端分享接收模块：{composable}"]
    app_vue = (frontend / "App.vue").read_text(encoding="utf-8") \
        if (frontend / "App.vue").is_file() else ""
    if "useShareIntent" not in app_vue:
        problems.append("App.vue 未接入 useShareIntent（冷/热分享入口）")
    documents = frontend / "views" / "DocumentsView.vue"
    if not documents.is_file() or "sharedPayload" not in documents.read_text(encoding="utf-8"):
        problems.append("DocumentsView 未消费分享载荷（同一导入页预填）")
    source = composable.read_text(encoding="utf-8")
    for needle in ("getPending", "addListener", "ShareIntent"):
        if needle not in source:
            problems.append(f"useShareIntent 缺少 {needle}")
    return problems


def check_all() -> list[str]:
    return check_whitelist() + check_manifest() + check_android_code() + check_frontend()


def main() -> int:
    failures = check_all()
    if failures:
        print(f"[FAIL] 分享接收门禁未通过（{len(failures)} 项）：")
        for item in failures:
            print("       -", item)
        return 1
    print("结论: 通过（清单 MIME 与文档白名单一致；冷/热分享路径完整）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
