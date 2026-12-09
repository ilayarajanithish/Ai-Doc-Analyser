"""Pydantic request and response schemas for the FastAPI endpoints."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class TextUploadRequest(BaseModel):
    title: str = Field(default="Pasted Document", max_length=255)
    text: str = Field(min_length=1)
    provider: str | None = Field(default=None)


class ReanalyzeRequest(BaseModel):
    provider: str | None = Field(default=None)


class QuestionRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    provider: str | None = Field(default=None)


class AnalysisOut(BaseModel):
    id: int
    document_id: int
    provider: str
    model_name: str
    summary: str
    key_insights: list[str]
    topics: list[str]
    entities: dict[str, Any]
    sentiment: str
    reading_time_minutes: float
    created_at: str


class QAEntryOut(BaseModel):
    id: int
    document_id: int
    question: str
    answer: str
    provider: str
    model_name: str
    confidence: float
    citations: list[str]
    created_at: str


class DocumentListItem(BaseModel):
    id: int
    title: str
    filename: str
    file_type: str
    file_size_bytes: int
    page_count: int
    word_count: int
    status: str
    latest_provider: str | None = None
    latest_model_name: str | None = None
    latest_summary: str = ""
    latest_topics: list[str] = Field(default_factory=list)
    latest_sentiment: str = "neutral"
    reading_time_minutes: float = 0.0
    qa_count: int = 0
    relevance: float = 0.0
    created_at: str
    updated_at: str


class DocumentDetailOut(BaseModel):
    id: int
    title: str
    filename: str
    file_type: str
    file_size_bytes: int
    content_hash: str
    page_count: int
    word_count: int
    extracted_text: str
    status: str
    created_at: str
    updated_at: str
    latest_analysis: AnalysisOut | None = None
    analyses: list[AnalysisOut] = Field(default_factory=list)
    qa_history: list[QAEntryOut] = Field(default_factory=list)
