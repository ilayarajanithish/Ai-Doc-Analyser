"""Extract text and metadata from PDF, DOCX, TXT, MD, CSV, JSON, and LOG files."""

from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {"pdf", "docx", "txt", "md", "csv", "json", "log"}


class ExtractionError(ValueError):
    """Raised when an uploaded file cannot be parsed or is unsupported."""


@dataclass(frozen=True)
class ExtractedDocument:
    """Normalized text and metadata extracted from an input document."""

    title: str
    filename: str
    file_type: str
    file_size_bytes: int
    content_hash: str
    page_count: int
    word_count: int
    extracted_text: str


def _clean_text(text: str) -> str:
    """Normalize line endings and excessive blank lines while preserving paragraphs."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(r"[ \t]+", " ", normalized)
    normalized = re.sub(r"\n[ \t]+\n", "\n\n", normalized)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def _count_words(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text))


def _sanitize_filename(filename: str) -> str:
    raw = (filename or "").strip()
    leaf = re.split(r"[\\/]+", raw)[-1].strip() if raw else ""
    return leaf or "document.txt"


def _derive_title(filename: str, explicit_title: str | None = None) -> str:
    if explicit_title and explicit_title.strip():
        return explicit_title.strip()[:255]
    stem = Path(filename).stem.replace("_", " ").replace("-", " ").strip()
    return (stem or "Untitled Document")[:255]


def _extract_pdf(raw_bytes: bytes) -> tuple[str, int]:
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        if reader.is_encrypted:
            try:
                decrypted = reader.decrypt("")
            except Exception as exc:
                raise ExtractionError("Encrypted or password-protected PDF files are not supported.") from exc
            if not decrypted:
                raise ExtractionError("Encrypted or password-protected PDF files are not supported.")
        pages = list(reader.pages)
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"Invalid or corrupted PDF file: {exc}") from exc

    pages_text: list[str] = []
    for page in pages:
        try:
            page_text = page.extract_text() or ""
        except Exception:
            page_text = ""
        if page_text.strip():
            pages_text.append(page_text.strip())

    combined = _clean_text("\n\n".join(pages_text))
    return combined, max(1, len(pages))


def _extract_docx(raw_bytes: bytes) -> tuple[str, int]:
    try:
        doc = DocxDocument(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise ExtractionError(f"Invalid or corrupted DOCX file: {exc}") from exc

    parts: list[str] = []
    for para in doc.paragraphs:
        if para.text.strip():
            parts.append(para.text.strip())

    for table in doc.tables:
        for row in table.rows:
            seen_tcs: set[int] = set()
            cells: list[str] = []
            for cell in row.cells:
                tc_id = id(cell._tc)
                if tc_id in seen_tcs:
                    continue
                seen_tcs.add(tc_id)
                text = cell.text.strip()
                if text:
                    cells.append(text)
            if cells:
                parts.append(" | ".join(cells))

    combined = _clean_text("\n\n".join(parts))
    approx_pages = max(1, (len(combined) // 2500) + 1)
    return combined, approx_pages


def _decode_text_bytes(raw_bytes: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ExtractionError("Could not decode text file encoding.")


def extract_from_bytes(
    *,
    filename: str,
    raw_bytes: bytes,
    title: str | None = None,
) -> ExtractedDocument:
    """Extract normalized text and metadata from uploaded file bytes."""
    if not raw_bytes:
        raise ExtractionError("Uploaded file is empty.")

    safe_name = _sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower().lstrip(".")
    if ext not in SUPPORTED_EXTENSIONS:
        supported_list = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise ExtractionError(f"Unsupported file type '.{ext or 'unknown'}'. Supported types: {supported_list}")

    if ext == "pdf":
        text, page_count = _extract_pdf(raw_bytes)
    elif ext == "docx":
        text, page_count = _extract_docx(raw_bytes)
    else:
        decoded = _decode_text_bytes(raw_bytes)
        if ext == "json":
            try:
                parsed = json.loads(decoded)
                decoded = json.dumps(parsed, indent=2, ensure_ascii=False)
            except json.JSONDecodeError:
                pass
        text = _clean_text(decoded)
        page_count = max(1, (len(text) // 2500) + 1)

    if not text:
        raise ExtractionError("No readable text could be extracted from the document.")

    return ExtractedDocument(
        title=_derive_title(safe_name, title),
        filename=safe_name,
        file_type=ext,
        file_size_bytes=len(raw_bytes),
        content_hash=hashlib.sha256(raw_bytes).hexdigest(),
        page_count=page_count,
        word_count=_count_words(text),
        extracted_text=text,
    )


def extract_from_text(*, title: str, text: str) -> ExtractedDocument:
    """Create an ExtractedDocument directly from pasted plain text."""
    cleaned = _clean_text(text)
    if not cleaned:
        raise ExtractionError("Document text cannot be empty.")

    raw_bytes = cleaned.encode("utf-8")
    resolved_title = (title or "").strip() or "Pasted Document"
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", resolved_title.lower()).strip("_") or "pasted_document"

    return ExtractedDocument(
        title=resolved_title[:255],
        filename=f"{slug[:80]}.txt",
        file_type="txt",
        file_size_bytes=len(raw_bytes),
        content_hash=hashlib.sha256(raw_bytes).hexdigest(),
        page_count=max(1, (len(cleaned) // 2500) + 1),
        word_count=_count_words(cleaned),
        extracted_text=cleaned,
    )
