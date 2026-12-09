"""Unit tests for document extraction across supported formats."""

from __future__ import annotations

import io
import pytest
from docx import Document as DocxDocument

from app.services.extractor import ExtractionError, extract_from_bytes, extract_from_text


def test_extract_plain_text_file():
    raw = b"Quarterly Revenue Report\n\nRevenue increased by 18% in Q3 2026."
    result = extract_from_bytes(filename="q3_report.txt", raw_bytes=raw)
    assert result.title == "q3 report"
    assert result.file_type == "txt"
    assert result.word_count >= 9
    assert "Revenue increased by 18%" in result.extracted_text


def test_extract_docx_with_paragraphs_and_table():
    doc = DocxDocument()
    doc.add_paragraph("Project Charter for AI Document Analyser.")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Database"
    table.cell(0, 1).text = "MySQL Workbench"

    buf = io.BytesIO()
    doc.save(buf)

    result = extract_from_bytes(filename="charter.docx", raw_bytes=buf.getvalue(), title="Charter")
    assert result.title == "Charter"
    assert result.file_type == "docx"
    assert "Project Charter" in result.extracted_text
    assert "Database | MySQL Workbench" in result.extracted_text


def test_extract_unsupported_extension_raises():
    with pytest.raises(ExtractionError, match="Unsupported file type"):
        extract_from_bytes(filename="archive.zip", raw_bytes=b"1234")


def test_extract_empty_text_raises():
    with pytest.raises(ExtractionError):
        extract_from_text(title="Empty", text="   \n\t ")


def test_extract_sanitizes_windows_and_posix_paths():
    result = extract_from_bytes(
        filename=r"C:\fakepath\release_notes.log",
        raw_bytes=b"2026-12-09 INFO service started",
    )
    assert result.filename == "release_notes.log"
    assert result.file_type == "log"
    assert result.title == "release notes"


def test_extract_corrupted_pdf_raises_extraction_error():
    with pytest.raises(ExtractionError, match="Invalid or corrupted PDF"):
        extract_from_bytes(filename="bad.pdf", raw_bytes=b"not a pdf")


def test_extract_encrypted_pdf_raises_extraction_error(monkeypatch: pytest.MonkeyPatch):
    class FakeEncryptedReader:
        is_encrypted = True

        def __init__(self, _stream):
            pass

        def decrypt(self, _password: str) -> int:
            return 0

    monkeypatch.setattr("app.services.extractor.PdfReader", FakeEncryptedReader)
    with pytest.raises(ExtractionError, match="Encrypted or password-protected"):
        extract_from_bytes(filename="secret.pdf", raw_bytes=b"%PDF-1.7")


def test_extract_docx_deduplicates_merged_table_cells():
    doc = DocxDocument()
    table = doc.add_table(rows=1, cols=2)
    merged = table.cell(0, 0).merge(table.cell(0, 1))
    merged.text = "Merged Header"

    buf = io.BytesIO()
    doc.save(buf)

    result = extract_from_bytes(filename="merged.docx", raw_bytes=buf.getvalue())
    assert result.extracted_text == "Merged Header"
