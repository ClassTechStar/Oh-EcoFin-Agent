"""文档入库（深度优化方案 §5 / §11）：PDF·TXT·MD·HTML → 不可变快照 + manifest + sha。

口径与表格数据集一致（入口可以多，入库口径只有一个）：
- 文件名只取 basename，所有路径由服务端拼接，原始文件仅作只读输入；
- 快照按 sha 分桶落盘且永不覆盖，重复导入按 sha 幂等；
- 文本按页保存以支持 ``page`` 定位（PDF 按真实页，其余按段落分页）。

诚实边界：PDF 只走文本层；无文本层（扫描件）直接拒绝，不做 OCR。
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, BinaryIO, Literal

from pydantic import BaseModel, ConfigDict

from backend.config import Settings
from backend.datasets.models import (
    DatasetImportError,
    DatasetLimitError,
    DatasetNotFoundError,
)
from backend.db import Database

#: 文档后缀白名单（与 datasets/service.py 的 _SUFFIXES 同源维护）
DOCUMENT_SUFFIXES = {".pdf", ".txt", ".md", ".html", ".htm"}
TEXT_SUFFIXES = {".txt", ".md", ".html", ".htm"}
DocumentSource = Literal["upload", "share", "paste"]

#: 文档后缀 → MIME（Android 分享接收的 MIME 白名单与此同源，由 verify_share_intent.py 对拍）
DOCUMENT_MIME_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".html": "text/html",
    ".htm": "text/html",
}

#: 分享接收 MIME 白名单（方案 §5：text/plain、application/pdf、text/markdown）
SHARE_MIME_WHITELIST: tuple[str, ...] = (
    "text/plain",
    "application/pdf",
    "text/markdown",
)


def mime_for_name(name: str) -> str:
    """按后缀取 MIME；未知后缀返回空串（调用方决定拒绝或按文本处理）。"""
    return DOCUMENT_MIME_TYPES.get(Path(str(name or "")).suffix.lower(), "")

_SCRIPT_RE = re.compile(r"<(script|style)\b.*?</\1>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_PARAGRAPH_RE = re.compile(r"\n\s*\n")


class DocumentManifest(BaseModel):
    """文档快照清单：doc_id / sha / pages / text_layer / source。"""

    model_config = ConfigDict(extra="forbid")

    doc_id: str
    name: str
    sha256: str
    suffix: str
    pages: int
    chars: int
    text_layer: bool = True
    page_unit: Literal["pdf_page", "paragraph"] = "paragraph"
    source: DocumentSource = "upload"
    created_at: str = ""


def _now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def _sha256_file(path: Path, chunk: int = 4 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def decode_text(data: bytes) -> str:
    """UTF-8 优先，GBK 兜底（与表格导入的编码自适应一致）。"""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("gbk", errors="replace")


def strip_html(text: str) -> str:
    """去脚本/样式/标签并还原实体，得到可定位的纯文本。"""
    without_scripts = _SCRIPT_RE.sub(" ", text or "")
    return html_lib.unescape(_TAG_RE.sub(" ", without_scripts))


def paginate_text(text: str, page_chars: int) -> list[str]:
    """按段落分页：每页累计不超过 page_chars，页内保留原文顺序。"""
    paragraphs = [p.strip() for p in _PARAGRAPH_RE.split(text or "") if p.strip()]
    pages: list[str] = []
    current: list[str] = []
    size = 0
    for paragraph in paragraphs:
        if current and size + len(paragraph) > page_chars:
            pages.append("\n\n".join(current))
            current, size = [], 0
        current.append(paragraph)
        size += len(paragraph)
    if current:
        pages.append("\n\n".join(current))
    return pages


def pdf_pages(path: Path) -> list[str]:
    """PDF 文本层逐页抽取；无文本层抛 DatasetImportError（不做 OCR）。"""
    try:
        from pypdf import PdfReader
    except ImportError as e:  # pragma: no cover - 依赖缺失时的诚实降级
        raise DatasetImportError(
            "PDF 文本层解析不可用", hint="安装 pypdf（requirements.txt 已锁定）后重试") from e
    try:
        reader = PdfReader(str(path))
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except Exception as e:  # noqa: BLE001 - 损坏 PDF 也要给出可执行提示
        raise DatasetImportError(
            f"PDF 解析失败: {type(e).__name__}", hint="确认文件未损坏且未加密") from e
    if not any(pages):
        raise DatasetImportError(
            "PDF 没有文本层（疑似扫描件）",
            hint="暂不支持 OCR；请上传带文本层的 PDF，或改用 TXT/MD/HTML")
    return pages


def extract_pages(path: Path, suffix: str, page_chars: int) -> tuple[list[str], str]:
    """返回 (页文本列表, page_unit)。"""
    if suffix == ".pdf":
        return pdf_pages(path), "pdf_page"
    text = decode_text(path.read_bytes())
    if suffix in {".html", ".htm"}:
        text = strip_html(text)
    pages = paginate_text(text, max(200, int(page_chars)))
    if not pages:
        raise DatasetImportError("文档没有可抽取的文本", hint="确认文件内容非空且不是纯图片")
    return pages, "paragraph"


class DocumentStore:
    """文档元数据存储（documents 表）。"""

    def __init__(self, db: Database):
        self.db = db

    def create(self, manifest: DocumentManifest, path: str) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO documents(id, name, sha256, pages, chars,"
            " text_layer, source, manifest_json, path, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (manifest.doc_id, manifest.name, manifest.sha256, manifest.pages,
             manifest.chars, int(manifest.text_layer), manifest.source,
             manifest.model_dump_json(), path, manifest.created_at or _now()))

    def find_by_sha(self, sha256: str) -> dict | None:
        row = self.db.query_one("SELECT * FROM documents WHERE sha256=?", (sha256,))
        return self._payload(row) if row else None

    def get(self, doc_id: str) -> dict | None:
        row = self.db.query_one("SELECT * FROM documents WHERE id=?", (doc_id,))
        return self._payload(row) if row else None

    def list(self, limit: int = 200) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM documents ORDER BY created_at DESC, id DESC LIMIT ?",
            (int(limit),))
        return [self._payload(row) for row in rows]

    def count(self) -> int:
        row = self.db.query_one("SELECT COUNT(*) AS c FROM documents")
        return int(row["c"]) if row else 0

    @staticmethod
    def _payload(row: dict) -> dict:
        try:
            manifest = json.loads(row.get("manifest_json") or "{}")
        except json.JSONDecodeError:
            manifest = {}
        return {
            "doc_id": row["id"],
            "name": row.get("name", ""),
            "sha256": row.get("sha256", ""),
            "pages": int(row.get("pages") or 0),
            "chars": int(row.get("chars") or 0),
            "text_layer": bool(row.get("text_layer")),
            "source": row.get("source", ""),
            "path": row.get("path", ""),
            "created_at": row.get("created_at", ""),
            "manifest": manifest,
        }


class DocumentService:
    """文档导入服务：上传 / 分享 / 粘贴都落到同一套不可变快照。"""

    def __init__(self, db: Database, settings: Settings):
        self.settings = settings
        self.store = DocumentStore(db)
        self.doc_dir = Path(settings.documents.dir)
        self.tmp_dir = self.doc_dir / ".tmp"
        self.max_bytes = int(settings.documents.max_file_mb) * 1024 * 1024

    # ---------- 入口 ----------

    def import_upload(self, fileobj: BinaryIO, filename: str,
                      source: DocumentSource = "upload") -> dict:
        safe_name = Path(str(filename or "document.txt")).name
        suffix = Path(safe_name).suffix.lower()
        self.check_suffix(suffix)
        tmp = self._write_tmp(fileobj, suffix)
        if tmp.stat().st_size == 0:
            tmp.unlink(missing_ok=True)
            raise DatasetImportError("上传文件为空", hint="确认文件内容后重试")
        return self._ingest(tmp, Path(safe_name).stem or "document", suffix, source)

    def import_text(self, text: str, name: str = "paste",
                    source: DocumentSource = "paste") -> dict:
        """粘贴/分享进来的纯文本：走与上传完全相同的快照口径。"""
        content = str(text or "")
        if not content.strip():
            raise DatasetImportError("粘贴内容为空", hint="粘贴研报/公告正文后再导入")
        data = content.encode("utf-8")
        self._check_size(len(data))
        suffix = Path(str(name or "")).suffix.lower()
        if suffix not in TEXT_SUFFIXES:
            suffix = ".txt"
        tmp = self._write_tmp(data, suffix)
        return self._ingest(tmp, Path(str(name or "paste")).stem or "paste",
                            suffix, source)

    def import_path(self, path: str | Path, name: str = "",
                    source: DocumentSource = "upload") -> dict:
        source_path = Path(path).expanduser().resolve()
        if not source_path.is_file():
            raise DatasetImportError(f"文件不存在: {source_path}")
        suffix = source_path.suffix.lower()
        self.check_suffix(suffix)
        self._check_size(source_path.stat().st_size)
        return self._ingest(source_path, name or source_path.stem, suffix, source,
                            cleanup=False)

    # ---------- 读取 ----------

    def get(self, doc_id: str) -> dict | None:
        return self.store.get(doc_id)

    def list(self, limit: int = 200) -> list[dict]:
        return self.store.list(limit)

    def pages(self, doc_id: str) -> list[dict]:
        payload = self.store.get(doc_id)
        if not payload:
            raise DatasetNotFoundError(f"文档不存在: {doc_id}")
        document = Path(payload["path"])
        if not document.is_file():
            raise DatasetNotFoundError(f"文档快照缺失: {document}")
        raw = json.loads(document.read_text(encoding="utf-8"))
        return [{"page": index + 1, "text": str(text)}
                for index, text in enumerate(raw.get("pages") or [])]

    def text(self, doc_id: str) -> str:
        return "\n\n".join(page["text"] for page in self.pages(doc_id))

    # ---------- 内部 ----------

    def check_suffix(self, suffix: str) -> None:
        if suffix not in DOCUMENT_SUFFIXES:
            raise DatasetImportError(
                f"不支持的文档类型: {suffix or '(无扩展名)'}",
                hint="支持 PDF / TXT / MD / HTML；表格请走「数据集」上传")

    def _check_size(self, size: int) -> None:
        if size > self.max_bytes:
            raise DatasetLimitError(
                f"文件超过限额: {size / 1024 / 1024:.1f} MB > "
                f"{self.max_bytes // (1024 * 1024)} MB",
                hint="拆分文件后重试，或调大 FINAGENT_DOCUMENTS__MAX_FILE_MB")

    def _write_tmp(self, payload: BinaryIO | bytes, suffix: str) -> Path:
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.NamedTemporaryFile(
            delete=False, suffix=suffix, prefix="doc_", dir=self.tmp_dir).name)
        try:
            with tmp.open("wb") as dst:
                if isinstance(payload, (bytes, bytearray)):
                    dst.write(payload)
                else:
                    total = 0
                    while chunk := payload.read(1024 * 1024):
                        total += len(chunk)
                        self._check_size(total)
                        dst.write(chunk)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        return tmp

    def _ingest(self, source_path: Path, name: str, suffix: str,
                source: DocumentSource, *, cleanup: bool = True) -> dict:
        """抽取 → 限额校验 → 落不可变快照。cleanup 仅用于服务端临时文件。"""
        try:
            sha = _sha256_file(source_path)
            existing = self.store.find_by_sha(sha)
            if existing:
                return {**existing, "created": False, "idempotent": True}
            pages, page_unit = extract_pages(
                source_path, suffix, int(self.settings.documents.page_chars))
            self._check_limits(pages)
            return self._persist(name, suffix, source, sha, pages, page_unit)
        finally:
            if cleanup:
                source_path.unlink(missing_ok=True)

    def _check_limits(self, pages: list[str]) -> None:
        cfg = self.settings.documents
        if len(pages) > int(cfg.max_pages):
            raise DatasetLimitError(
                f"页数超过限额: {len(pages)} > {cfg.max_pages}",
                hint="拆分文档后重试，或调大 FINAGENT_DOCUMENTS__MAX_PAGES")
        chars = sum(len(page) for page in pages)
        if chars > int(cfg.max_chars):
            raise DatasetLimitError(
                f"文本超过限额: {chars} > {cfg.max_chars} 字符",
                hint="裁剪文档后重试，或调大 FINAGENT_DOCUMENTS__MAX_CHARS")

    def _persist(self, name: str, suffix: str, source: DocumentSource, sha: str,
                 pages: list[str], page_unit: str) -> dict:
        doc_id = "doc_" + sha[:16]
        dest_dir = self.doc_dir / sha[:2] / sha[2:4] / sha
        dest_dir.mkdir(parents=True, exist_ok=True)
        document = dest_dir / "document.json"
        if not document.is_file():   # 不可变快照：已存在即复用，不覆盖
            document.write_text(json.dumps(
                {"doc_id": doc_id, "sha256": sha, "pages": pages},
                ensure_ascii=False), encoding="utf-8")
        manifest = DocumentManifest(
            doc_id=doc_id, name=name, sha256=sha, suffix=suffix,
            pages=len(pages), chars=sum(len(page) for page in pages),
            text_layer=True, page_unit=page_unit, source=source, created_at=_now())
        manifest_path = dest_dir / "manifest.json"
        if not manifest_path.is_file():
            manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
        self.store.create(manifest, str(document))
        payload = self.store.get(doc_id) or {}
        return {**payload, "created": True, "idempotent": False,
                "manifest": manifest.model_dump()}


def document_summary(payload: dict) -> dict[str, Any]:
    """列表/详情统一摘要（不含页正文，避免响应体膨胀）。"""
    return {key: payload.get(key) for key in (
        "doc_id", "name", "sha256", "pages", "chars", "text_layer",
        "source", "created_at")}
