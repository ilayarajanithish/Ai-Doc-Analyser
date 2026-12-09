"""Unit tests for offline AI analysis and Q&A grounding."""

from __future__ import annotations

import asyncio
import pytest

from app.config import Settings
from app.services.analyzer import (
    AnalyzerError,
    _extract_json_object,
    _normalize_analysis_payload,
    _normalize_confidence,
    analyze_document,
    analyze_offline,
    answer_document_question,
    answer_question_offline,
)

SAMPLE_DOC = (
    "Cloud Migration Architecture Plan\n\n"
    "On 2026-11-15, the platform engineering team approved migrating core services to MySQL 8.0.\n"
    "Expected infrastructure cost savings are $45,000 per year with 99.95% uptime SLA.\n"
    "Contact architecture@example.com or visit https://docs.example.com/mysql for schema details.\n"
    "This upgrade brings strong performance improvements and reliable failover."
)


def test_analyze_offline_extracts_summary_topics_and_entities():
    result = analyze_offline(SAMPLE_DOC, "Cloud Migration Architecture Plan")
    assert result["provider"] == "offline"
    assert result["summary"]
    assert len(result["key_insights"]) >= 2
    assert "mysql" in result["topics"]
    assert "2026-11-15" in result["entities"]["dates"]
    assert "architecture@example.com" in result["entities"]["emails"]
    assert "https://docs.example.com/mysql" in result["entities"]["urls"]
    assert "$45,000" in result["entities"]["amounts"]
    assert result["sentiment"] == "positive"


def test_answer_question_offline_returns_grounded_citations():
    qa = answer_question_offline(SAMPLE_DOC, "What are the expected cost savings?")
    assert "$45,000" in qa["answer"]
    assert qa["confidence"] > 0.3
    assert len(qa["citations"]) >= 1


def test_extract_entities_strips_trailing_url_punctuation():
    doc = "Check https://example.com/docs, or https://status.example.com."
    result = analyze_offline(doc, "Links")
    assert result["entities"]["urls"] == ["https://example.com/docs", "https://status.example.com"]


def test_extract_json_object_handles_prose_and_fences():
    raw = 'Here is the JSON:\n```json\n{"summary": "OK", "sentiment": "Positive"}\n```'
    parsed = _extract_json_object(raw)
    assert parsed["summary"] == "OK"

    with pytest.raises(ValueError, match="Expected a JSON object"):
        _extract_json_object('["not", "an", "object"]')


def test_normalize_payload_and_confidence_handle_malformed_llm_fields():
    normalized = _normalize_analysis_payload(
        {
            "summary": "",
            "key_insights": "Single insight string",
            "topics": "mysql, fastapi, python",
            "sentiment": "Very Positive!",
        },
        provider="openai",
        model_name="gpt-4o-mini",
        word_count=100,
    )
    assert normalized["key_insights"] == ["Single insight string"]
    assert normalized["topics"] == ["mysql", "fastapi", "python"]
    assert normalized["sentiment"] == "positive"
    assert normalized["summary"] == "No summary returned by AI provider."

    assert _normalize_confidence("85%") == 0.85
    assert _normalize_confidence("high") == 0.85
    assert _normalize_confidence(1.7) == 1.0


def test_unsupported_provider_raises_analyzer_error():
    settings = Settings(mysql_auto_init=False, ai_provider="offline")
    with pytest.raises(AnalyzerError, match="Unsupported AI provider"):
        asyncio.run(
            analyze_document(
                text="Sample text for testing.",
                title="Test",
                settings=settings,
                requested_provider="unknown-llm",
            )
        )


def test_llm_qa_handles_string_citations_and_percent_confidence(monkeypatch: pytest.MonkeyPatch):
    async def fake_openai(*_args, **_kwargs):
        return {
            "answer": "Uptime is 99.95%.",
            "confidence": "92%",
            "citations": "Expected uptime SLA is 99.95%.",
        }

    monkeypatch.setattr("app.services.analyzer._call_openai_json", fake_openai)
    settings = Settings(mysql_auto_init=False, ai_provider="openai", openai_api_key="test-key")
    qa = asyncio.run(
        answer_document_question(
            text="Expected uptime SLA is 99.95%.",
            title="SLA",
            question="What is the uptime SLA?",
            settings=settings,
            requested_provider="openai",
        )
    )
    assert qa["confidence"] == 0.92
    assert qa["citations"] == ["Expected uptime SLA is 99.95%."]
