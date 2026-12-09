"""Shared pytest fixtures including an in-memory DocumentRepository."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


class InMemoryDocumentRepository:
    """In-memory implementation of DocumentRepository for deterministic API tests."""

    def __init__(self) -> None:
        self._docs: dict[int, dict[str, Any]] = {}
        self._analyses: dict[int, list[dict[str, Any]]] = {}
        self._qa: dict[int, list[dict[str, Any]]] = {}
        self._next_doc_id = 1
        self._next_analysis_id = 1
        self._next_qa_id = 1

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def create_document_with_analysis(
        self,
        *,
        title: str,
        filename: str,
        file_type: str,
        file_size_bytes: int,
        content_hash: str,
        page_count: int,
        word_count: int,
        extracted_text: str,
        analysis: dict[str, Any],
    ) -> int:
        doc_id = self._next_doc_id
        self._next_doc_id += 1
        now = self._now()
        self._docs[doc_id] = {
            "id": doc_id,
            "title": title,
            "filename": filename,
            "file_type": file_type,
            "file_size_bytes": file_size_bytes,
            "content_hash": content_hash,
            "page_count": page_count,
            "word_count": word_count,
            "extracted_text": extracted_text,
            "status": "processed",
            "created_at": now,
            "updated_at": now,
        }
        self._analyses[doc_id] = []
        self._qa[doc_id] = []
        self.add_analysis(doc_id, analysis)
        return doc_id

    def add_analysis(self, document_id: int, analysis: dict[str, Any]) -> int:
        aid = self._next_analysis_id
        self._next_analysis_id += 1
        entry = {
            "id": aid,
            "document_id": document_id,
            "provider": analysis.get("provider", "offline"),
            "model_name": analysis.get("model_name", "extractive-nlp-v1"),
            "summary": analysis.get("summary", ""),
            "key_insights": list(analysis.get("key_insights", [])),
            "topics": list(analysis.get("topics", [])),
            "entities": dict(analysis.get("entities", {})),
            "sentiment": analysis.get("sentiment", "neutral"),
            "reading_time_minutes": float(analysis.get("reading_time_minutes", 0.2)),
            "created_at": self._now(),
        }
        self._analyses[document_id].insert(0, entry)
        self._docs[document_id]["updated_at"] = self._now()
        return aid

    def add_qa_entry(self, document_id: int, qa: dict[str, Any]) -> int:
        qid = self._next_qa_id
        self._next_qa_id += 1
        entry = {
            "id": qid,
            "document_id": document_id,
            "question": qa.get("question", ""),
            "answer": qa.get("answer", ""),
            "provider": qa.get("provider", "offline"),
            "model_name": qa.get("model_name", "extractive-qa-v1"),
            "confidence": float(qa.get("confidence", 0.0)),
            "citations": list(qa.get("citations", [])),
            "created_at": self._now(),
        }
        self._qa[document_id].append(entry)
        return qid

    def list_documents(
        self,
        *,
        query: str | None = None,
        file_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        q = (query or "").strip().lower()
        ft = (file_type or "").strip().lower().lstrip(".")
        items: list[dict[str, Any]] = []
        for doc_id in sorted(self._docs.keys(), reverse=True):
            doc = self._docs[doc_id]
            analyses = self._analyses[doc_id]
            latest = analyses[0] if analyses else {}
            if ft and ft != "all" and doc["file_type"] != ft:
                continue
            if q:
                haystack = " ".join(
                    [doc["title"], doc["filename"], doc["extracted_text"], latest.get("summary", "")]
                ).lower()
                if q not in haystack:
                    continue
            items.append(
                {
                    "id": doc["id"],
                    "title": doc["title"],
                    "filename": doc["filename"],
                    "file_type": doc["file_type"],
                    "file_size_bytes": doc["file_size_bytes"],
                    "page_count": doc["page_count"],
                    "word_count": doc["word_count"],
                    "status": doc["status"],
                    "latest_provider": latest.get("provider"),
                    "latest_model_name": latest.get("model_name"),
                    "latest_summary": latest.get("summary", ""),
                    "latest_topics": latest.get("topics", []),
                    "latest_sentiment": latest.get("sentiment", "neutral"),
                    "reading_time_minutes": latest.get("reading_time_minutes", 0.0),
                    "qa_count": len(self._qa[doc_id]),
                    "relevance": 1.0 if q else 0.0,
                    "created_at": doc["created_at"],
                    "updated_at": doc["updated_at"],
                }
            )
        return items[offset : offset + limit]

    def get_document_detail(self, document_id: int) -> dict[str, Any] | None:
        doc = self._docs.get(document_id)
        if not doc:
            return None
        analyses = self._analyses.get(document_id, [])
        return {
            **doc,
            "latest_analysis": analyses[0] if analyses else None,
            "analyses": analyses,
            "qa_history": self._qa.get(document_id, []),
        }

    def delete_document(self, document_id: int) -> bool:
        if document_id not in self._docs:
            return False
        del self._docs[document_id]
        self._analyses.pop(document_id, None)
        self._qa.pop(document_id, None)
        return True

    def get_stats(self) -> dict[str, Any]:
        by_file_type: dict[str, int] = {}
        total_words = 0
        for doc in self._docs.values():
            total_words += doc["word_count"]
            by_file_type[doc["file_type"]] = by_file_type.get(doc["file_type"], 0) + 1

        by_provider: dict[str, int] = {}
        total_analyses = 0
        for analyses in self._analyses.values():
            for a in analyses:
                total_analyses += 1
                by_provider[a["provider"]] = by_provider.get(a["provider"], 0) + 1

        total_qa = sum(len(q) for q in self._qa.values())
        return {
            "total_documents": len(self._docs),
            "total_words": total_words,
            "total_analyses": total_analyses,
            "total_qa": total_qa,
            "by_file_type": by_file_type,
            "by_provider": by_provider,
        }


@pytest.fixture
def test_client() -> TestClient:
    settings = Settings(
        mysql_auto_init=False,
        ai_provider="offline",
        gemini_api_key="",
        openai_api_key="",
    )
    repo = InMemoryDocumentRepository()
    app = create_app(settings=settings, repository=repo)
    return TestClient(app)
