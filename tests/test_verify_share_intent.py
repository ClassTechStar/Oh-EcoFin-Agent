"""分享接收门禁（深度优化方案 §5 / §15-S3）：清单与白名单一致，冷/热路径完整。"""

from __future__ import annotations

from pathlib import Path

from scripts.verify_share_intent import (
    check_all,
    check_android_code,
    check_frontend,
    check_manifest,
    check_whitelist,
    manifest_share_mimes,
)

ROOT = Path(__file__).resolve().parent.parent


def test_repository_passes_the_share_intent_gate():
    failures = check_all()
    assert failures == [], failures


def test_whitelist_is_derived_from_document_suffixes():
    from backend.datasets.documents import DOCUMENT_MIME_TYPES, SHARE_MIME_WHITELIST

    assert SHARE_MIME_WHITELIST == ("text/plain", "application/pdf", "text/markdown")
    assert DOCUMENT_MIME_TYPES[".pdf"] == "application/pdf"
    assert DOCUMENT_MIME_TYPES[".md"] == "text/markdown"
    assert DOCUMENT_MIME_TYPES[".txt"] == "text/plain"
    assert check_whitelist() == []


def test_manifest_declares_send_mimes_explicitly():
    mimes, problems = manifest_share_mimes()
    assert problems == []
    assert mimes == ["application/pdf", "text/markdown", "text/plain"]
    assert "*/*" not in mimes


def test_manifest_gate_detects_a_wildcard_mime(tmp_path):
    manifest = tmp_path / "AndroidManifest.xml"
    manifest.write_text(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android">'
        '<application><activity>'
        '<intent-filter>'
        '<action android:name="android.intent.action.SEND"/>'
        '<category android:name="android.intent.category.DEFAULT"/>'
        '<data android:mimeType="*/*"/>'
        '</intent-filter>'
        '</activity></application></manifest>', encoding="utf-8")
    failures = check_manifest(manifest)
    assert any("不一致" in f or "通配符" in f for f in failures)


def test_manifest_gate_detects_a_missing_mime(tmp_path):
    manifest = tmp_path / "AndroidManifest.xml"
    manifest.write_text(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android">'
        '<application><activity>'
        '<intent-filter>'
        '<action android:name="android.intent.action.SEND"/>'
        '<category android:name="android.intent.category.DEFAULT"/>'
        '<data android:mimeType="text/plain"/>'
        '</intent-filter>'
        '</activity></application></manifest>', encoding="utf-8")
    failures = check_manifest(manifest)
    assert any("不一致" in f for f in failures)


def test_android_code_gate_requires_cold_and_hot_paths(tmp_path):
    main_activity = tmp_path / "MainActivity.java"
    main_activity.write_text("public class MainActivity {}", encoding="utf-8")
    plugin = tmp_path / "ShareIntentPlugin.java"
    plugin.write_text("public class ShareIntentPlugin {}", encoding="utf-8")
    failures = check_android_code(main_activity, plugin)
    assert any("ShareIntentPlugin" in f for f in failures)
    assert any("onNewIntent" in f for f in failures)
    assert any("getPending" in f for f in failures)
    assert any("notifyListeners" in f for f in failures)


def test_frontend_gate_detects_a_missing_consumer(tmp_path):
    (tmp_path / "composables").mkdir()
    (tmp_path / "composables" / "useShareIntent.ts").write_text(
        "export function useShareIntent() { return {} }", encoding="utf-8")
    (tmp_path / "views").mkdir()
    (tmp_path / "views" / "DocumentsView.vue").write_text("<template/>", encoding="utf-8")
    (tmp_path / "App.vue").write_text("<template/>", encoding="utf-8")
    failures = check_frontend(tmp_path)
    assert any("App.vue" in f for f in failures)
    assert any("DocumentsView" in f for f in failures)
    assert any("getPending" in f for f in failures)
