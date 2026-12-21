"""文档入库门禁（深度优化方案 §5 / §15-S1）：不可变快照、sha、无文本层拒绝。

覆盖：PDF/TXT/MD/HTML 四种后缀、三种来源（upload/share/paste）同口径、
按 sha 幂等、快照不可覆盖、限额与不支持类型的三段式错误、API 端点。
"""

from __future__ import annotations

import hashlib
import io
import json

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.datasets.documents import (
    DOCUMENT_SUFFIXES,
    DocumentService,
    paginate_text,
    strip_html,
)
from backend.datasets.models import DatasetImportError, DatasetLimitError
from scripts.verify_capability_matrix import hermetic_settings

TXT = "贵州茅台 2025 年三季报要点\n\n营业收入同比增长9.2%\n\n净利润同比增长8.1%"
HTML = "<html><head><style>p{color:red}</style></head><body><p>营收增长 9.2%</p>" \
       "<script>alert(1)</script></body></html>"


def _service(tmp_path) -> DocumentService:
    from backend.db import Database

    settings = hermetic_settings(str(tmp_path))
    return DocumentService(Database(settings.db_path), settings)


def _upload(service: DocumentService, name: str, data: bytes, source="upload") -> dict:
    return service.import_upload(io.BytesIO(data), name, source)


def make_pdf(text: str = "") -> bytes:
    """手工拼一份最小可解析 PDF（含一条 Tj 文本；text 为空即「无文本层」）。"""
    content = (f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET" if text else "").encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{index} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_at}\n%%EOF\n").encode()
    return bytes(out)


# ---------- 纯函数 ----------


def test_suffix_whitelist_covers_plan_types():
    assert {".pdf", ".txt", ".md", ".html", ".htm"} == DOCUMENT_SUFFIXES


def test_strip_html_removes_scripts_styles_and_tags():
    text = strip_html(HTML)
    assert "营收增长 9.2%" in text
    assert "alert(1)" not in text and "color:red" not in text


def test_paginate_text_keeps_order_and_respects_page_size():
    assert paginate_text("A\n\nB\n\nC", 1) == ["A", "B", "C"]
    assert paginate_text("A\n\nB\n\nC", 2) == ["A\n\nB", "C"]
    assert paginate_text("", 100) == []


# ---------- 不可变快照 + sha ----------


def test_txt_import_creates_immutable_snapshot_with_sha(tmp_path):
    service = _service(tmp_path)
    data = TXT.encode("utf-8")
    result = _upload(service, "三季报.txt", data)
    assert result["created"] is True and result["idempotent"] is False
    assert result["sha256"] == hashlib.sha256(data).hexdigest()
    assert result["doc_id"] == "doc_" + result["sha256"][:16]
    assert result["text_layer"] is True
    assert result["source"] == "upload"
    assert result["pages"] >= 1
    snapshot = tmp_path / "documents" / result["sha256"][:2] / result["sha256"][2:4] \
        / result["sha256"] / "document.json"
    assert snapshot.is_file()
    stored = json.loads(snapshot.read_text(encoding="utf-8"))
    assert stored["sha256"] == result["sha256"]
    assert "营业收入同比增长9.2%" in "\n".join(stored["pages"])
    assert (snapshot.parent / "manifest.json").is_file()


def test_reimport_same_bytes_is_idempotent_and_never_overwrites(tmp_path):
    service = _service(tmp_path)
    data = TXT.encode("utf-8")
    first = _upload(service, "三季报.txt", data)
    snapshot = tmp_path / "documents" / first["sha256"][:2] / first["sha256"][2:4] \
        / first["sha256"] / "document.json"
    before = snapshot.read_bytes()
    second = _upload(service, "改名.txt", data)
    assert second["created"] is False and second["idempotent"] is True
    assert second["doc_id"] == first["doc_id"]
    assert snapshot.read_bytes() == before


def test_markdown_and_html_imports_are_supported(tmp_path):
    service = _service(tmp_path)
    md = _upload(service, "纪要.md", "# 标题\n\n营收增长 9.2%".encode())
    html_doc = _upload(service, "公告.html", HTML.encode("utf-8"))
    assert md["pages"] >= 1 and html_doc["pages"] >= 1
    assert "营收增长 9.2%" in service.text(html_doc["doc_id"])


def test_share_and_paste_sources_use_the_same_snapshot_pipeline(tmp_path):
    service = _service(tmp_path)
    pasted = service.import_text("营收增长 9.2%", name="粘贴.txt", source="paste")
    shared = service.import_text("净利润增长 8.1%", name="分享.txt", source="share")
    assert pasted["source"] == "paste" and shared["source"] == "share"
    assert pasted["doc_id"] != shared["doc_id"]
    assert service.store.count() == 2


def test_import_path_keeps_the_source_file(tmp_path):
    service = _service(tmp_path)
    source = tmp_path / "研报.txt"
    source.write_text(TXT, encoding="utf-8")
    result = service.import_path(source)
    assert result["created"] is True
    assert source.is_file()  # 服务端不得删除用户文件


def test_pages_are_addressable_for_quote_location(tmp_path):
    service = _service(tmp_path)
    result = _upload(service, "三季报.txt", TXT.encode("utf-8"))
    pages = service.pages(result["doc_id"])
    assert pages[0]["page"] == 1
    assert all(isinstance(page["text"], str) for page in pages)


# ---------- 拒绝路径 ----------


def test_pdf_without_text_layer_is_rejected_without_ocr(tmp_path):
    service = _service(tmp_path)
    with pytest.raises(DatasetImportError) as excinfo:
        _upload(service, "扫描件.pdf", make_pdf(""))
    assert "文本层" in str(excinfo.value)
    assert "OCR" in excinfo.value.hint


def test_pdf_with_text_layer_is_accepted_page_by_page(tmp_path):
    service = _service(tmp_path)
    result = _upload(service, "研报.pdf", make_pdf("Revenue grew 9.2 percent"))
    assert result["pages"] == 1
    assert result["manifest"]["page_unit"] == "pdf_page"
    assert "9.2" in service.text(result["doc_id"])


def test_unsupported_suffix_and_empty_file_are_rejected(tmp_path):
    service = _service(tmp_path)
    with pytest.raises(DatasetImportError, match="不支持的文档类型"):
        _upload(service, "表.xlsx", b"x")
    with pytest.raises(DatasetImportError, match="为空"):
        _upload(service, "空.txt", b"")
    with pytest.raises(DatasetImportError, match="为空"):
        service.import_text("   ")


def test_size_limit_raises_limit_error(tmp_path):
    from backend.db import Database

    settings = hermetic_settings(str(tmp_path))
    settings.documents.max_file_mb = 0  # 任何非空文件都超限
    service = DocumentService(Database(settings.db_path), settings)
    with pytest.raises(DatasetLimitError):
        _upload(service, "大.txt", TXT.encode("utf-8"))


# ---------- API ----------


def test_document_endpoints_round_trip(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        created = client.post("/api/documents",
                              files={"file": ("三季报.txt", TXT.encode("utf-8"),
                                              "text/plain")})
        assert created.status_code == 200
        doc_id = created.json()["doc_id"]

        listed = client.get("/api/documents").json()
        assert listed["count"] == 1 and listed["documents"][0]["doc_id"] == doc_id

        detail = client.get(f"/api/documents/{doc_id}").json()
        assert detail["document"]["sha256"] == created.json()["sha256"]

        pages = client.get(f"/api/documents/{doc_id}/pages").json()
        assert pages["count"] >= 1 and pages["pages"][0]["page"] == 1

        pasted = client.post("/api/documents/text",
                             json={"text": "营收增长 9.2%", "name": "粘贴.txt",
                                   "source": "paste"})
        assert pasted.status_code == 200 and pasted.json()["source"] == "paste"

        missing = client.get("/api/documents/doc_missing")
        assert missing.status_code == 404
        assert missing.json()["detail"]["code"] == "document_not_found"


def test_document_api_rejects_scanned_pdf_with_three_part_error(tmp_path):
    app = create_app(hermetic_settings(str(tmp_path)))
    with TestClient(app) as client:
        response = client.post("/api/documents",
                               files={"file": ("扫描件.pdf", make_pdf(""),
                                               "application/pdf")})
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["message"] and detail["hint"]
