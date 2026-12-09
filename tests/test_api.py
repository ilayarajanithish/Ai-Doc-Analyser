"""Integration tests for FastAPI endpoints and MySQL schema script."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

import pytest

from app.config import Settings
from app.db import _split_sql_statements, check_mysql_status


def test_schema_sql_has_expected_tables_and_view():
    schema_path = Path(__file__).resolve().parent.parent / "database" / "schema.sql"
    sql_text = schema_path.read_text(encoding="utf-8")
    statements = _split_sql_statements(sql_text)
    joined = "\n".join(statements)

    assert "CREATE DATABASE IF NOT EXISTS `ai_doc_analyser`" in joined
    assert "CREATE TABLE IF NOT EXISTS `documents`" in joined
    assert "CREATE TABLE IF NOT EXISTS `document_analyses`" in joined
    assert "CREATE TABLE IF NOT EXISTS `document_qa_history`" in joined
    assert "CREATE OR REPLACE VIEW `v_document_overview`" in joined
    assert "FULLTEXT KEY `ft_documents_search`" in joined


def test_health_and_frontend_served(test_client):
    home = test_client.get("/")
    assert home.status_code == 200
    assert "AI Document Analyser" in home.text
    assert 'name="robots" content="index, follow"' in home.text

    robots = test_client.get("/robots.txt")
    assert robots.status_code == 200
    assert "Allow: /" in robots.text
    assert "Sitemap:" in robots.text

    sitemap = test_client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert "application/xml" in sitemap.headers["content-type"]
    assert "<urlset" in sitemap.text

    health = test_client.get("/api/health")
    assert health.status_code == 200
    data = health.json()
    assert data["status"] == "ok"
    assert "auth" not in data
    assert data["ai"]["effective_provider"] == "offline"


def test_full_document_lifecycle_upload_search_qa_reanalyze_delete(test_client):
    # 1. Paste text document
    create_resp = test_client.post(
        "/api/documents/text",
        json={
            "title": "MySQL Workbench Guide",
            "text": (
                "MySQL Workbench provides visual database design, SQL development, and server administration. "
                "The document_analyses table stores JSON topics and key_insights for fast inspection. "
                "Our reliability target is 99.9% availability."
            ),
        },
    )
    assert create_resp.status_code == 201
    doc = create_resp.json()
    doc_id = doc["id"]
    assert doc["title"] == "MySQL Workbench Guide"
    assert doc["latest_analysis"]["provider"] == "offline"

    # 2. Multipart file upload
    upload_resp = test_client.post(
        "/api/documents/upload",
        files={"file": ("notes.md", b"# Release Notes\n\nAdded full-text search with MySQL 8.", "text/markdown")},
        data={"title": "Release Notes"},
    )
    assert upload_resp.status_code == 201
    assert upload_resp.json()["file_type"] == "md"

    # 3. Search & filter
    search_resp = test_client.get("/api/documents", params={"q": "reliability"})
    assert search_resp.status_code == 200
    assert search_resp.json()["count"] == 1
    assert search_resp.json()["items"][0]["id"] == doc_id

    # 4. Ask a question
    qa_resp = test_client.post(
        f"/api/documents/{doc_id}/qa",
        json={"question": "What is the reliability target?"},
    )
    assert qa_resp.status_code == 201
    qa_data = qa_resp.json()
    assert "99.9%" in qa_data["answer"]
    assert len(qa_data["citations"]) >= 1

    # 5. Re-analyze
    reanalyze_resp = test_client.post(f"/api/documents/{doc_id}/reanalyze", json={"provider": "offline"})
    assert reanalyze_resp.status_code == 200
    assert len(reanalyze_resp.json()["analyses"]) == 2
    assert len(reanalyze_resp.json()["qa_history"]) == 1

    # 6. Stats check
    stats = test_client.get("/api/stats").json()
    assert stats["total_documents"] == 2
    assert stats["total_analyses"] == 3
    assert stats["total_qa"] == 1

    # 7. Delete
    del_resp = test_client.delete(f"/api/documents/{doc_id}")
    assert del_resp.status_code == 200
    assert test_client.get(f"/api/documents/{doc_id}").status_code == 404


def test_upload_size_limit_and_log_filter_and_invalid_provider(test_client):
    # Log file upload & type filter
    log_resp = test_client.post(
        "/api/documents/upload",
        files={"file": ("app.log", b"2026-12-09 ERROR connection refused\n", "text/plain")},
    )
    assert log_resp.status_code == 201
    assert log_resp.json()["file_type"] == "log"

    filtered = test_client.get("/api/documents", params={"file_type": "log"})
    assert filtered.status_code == 200
    assert filtered.json()["count"] == 1

    # Invalid provider returns 400
    bad_provider = test_client.post(
        "/api/documents/text",
        json={"title": "Test", "text": "Hello world sample text.", "provider": "invalid"},
    )
    assert bad_provider.status_code == 400

    # Oversized upload returns 413
    max_bytes = test_client.app.state.settings.max_upload_bytes
    oversized = test_client.post(
        "/api/documents/upload",
        files={"file": ("big.txt", b"a" * (max_bytes + 1), "text/plain")},
    )
    assert oversized.status_code == 413


def test_frontend_has_log_filter_and_detail_feedback(test_client):
    html = test_client.get("/").text
    assert '<option value="log">LOG</option>' in html
    assert 'id="detailFeedback"' in html
    assert "authGate" not in html
    assert "/auth/google/login" not in html


def test_check_mysql_status_detects_missing_tables(monkeypatch: pytest.MonkeyPatch):
    class FakeCursor:
        def __init__(self):
            self._last_sql = ""

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def execute(self, sql: str):
            self._last_sql = sql

        def fetchone(self):
            return {"version": "8.0.40"}

        def fetchall(self):
            return [{"Tables_in_db": "documents"}]

    class FakeConn:
        def cursor(self):
            return FakeCursor()

    @contextmanager
    def fake_get_connection(_settings):
        yield FakeConn()

    monkeypatch.setattr("app.db.get_connection", fake_get_connection)
    status_info = check_mysql_status(Settings(mysql_auto_init=False))
    assert status_info["connected"] is True
    assert status_info["schema_ready"] is False
    assert "missing" in str(status_info["error"])


def test_settings_supports_railway_mysql_url_and_aliases(monkeypatch: pytest.MonkeyPatch):
    s = Settings(
        _env_file=None,
        mysql_url="mysql://root:s3cr%40t@maglev.proxy.rlwy.net:27067/ai_doc_analyser",
    )
    assert s.mysql_host == "maglev.proxy.rlwy.net"
    assert s.mysql_port == 27067
    assert s.mysql_user == "root"
    assert s.mysql_password == "s3cr@t"
    assert s.mysql_database == "ai_doc_analyser"

    monkeypatch.setenv("MYSQLHOST", "mysql.railway.internal")
    monkeypatch.setenv("MYSQLPORT", "3306")
    monkeypatch.setenv("MYSQLUSER", "root")
    monkeypatch.setenv("MYSQLPASSWORD", "pw123")
    monkeypatch.setenv("MYSQLDATABASE", "ai_doc_analyser")
    s2 = Settings(_env_file=None)
    assert s2.mysql_host == "mysql.railway.internal"
    assert s2.mysql_password == "pw123"
