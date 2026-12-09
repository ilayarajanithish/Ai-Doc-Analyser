"""AI document analysis and Q&A engine supporting Gemini, OpenAI, and offline NLP."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Any

import httpx

from app.config import Settings

STOPWORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and",
    "any", "are", "aren't", "as", "at", "be", "because", "been", "before", "being",
    "below", "between", "both", "but", "by", "can", "cannot", "could", "did", "do",
    "does", "doing", "down", "during", "each", "few", "for", "from", "further", "had",
    "has", "have", "having", "he", "her", "here", "hers", "herself", "him", "himself",
    "his", "how", "i", "if", "in", "into", "is", "it", "its", "itself", "just", "me",
    "more", "most", "my", "myself", "no", "nor", "not", "now", "of", "off", "on",
    "once", "only", "or", "other", "our", "ours", "ourselves", "out", "over", "own",
    "same", "she", "should", "so", "some", "such", "than", "that", "the", "their",
    "theirs", "them", "themselves", "then", "there", "these", "they", "this", "those",
    "through", "to", "too", "under", "until", "up", "very", "was", "we", "were",
    "what", "when", "where", "which", "while", "who", "whom", "why", "will", "with",
    "would", "you", "your", "yours", "yourself", "yourselves", "also", "using", "used",
}

POSITIVE_WORDS = {
    "achieve", "achieved", "advantage", "approved", "benefit", "benefits", "best",
    "clear", "completed", "efficient", "excellent", "gain", "growth", "healthy",
    "improve", "improved", "improvement", "increase", "increased", "innovative",
    "opportunity", "optimal", "positive", "profit", "reliable", "resolved", "robust",
    "strong", "success", "successful", "validated", "win",
}

NEGATIVE_WORDS = {
    "adverse", "blocked", "bug", "concern", "concerns", "critical", "decline",
    "decrease", "defect", "delay", "delayed", "error", "errors", "fail", "failed",
    "failure", "fault", "issue", "issues", "loss", "outage", "problem", "problems",
    "risk", "risks", "slow", "threat", "unresolved", "vulnerability", "warning",
}


class AnalyzerError(RuntimeError):
    """Raised when an explicitly requested AI provider cannot run."""


def _split_sentences(text: str) -> list[str]:
    """Split text into clean sentences or bullet lines."""
    chunks: list[str] = []
    for block in text.splitlines():
        block = block.strip()
        if not block:
            continue
        parts = re.split(r"(?<=[.!?])\s+", block)
        for part in parts:
            cleaned = part.strip(" \t\r\n-*•")
            if len(cleaned) >= 12:
                chunks.append(cleaned)
    return chunks or ([text.strip()] if text.strip() else [])


def _tokenize(text: str) -> list[str]:
    return [
        tok for tok in re.findall(r"[a-zA-Z0-9]{2,}", text.lower())
        if tok not in STOPWORDS
    ]


def _extract_entities_offline(text: str) -> dict[str, list[str]]:
    emails = sorted(set(re.findall(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", text)))[:10]
    raw_urls = re.findall(r"https?://[^\s<>\"')\]]+", text)
    urls = sorted({u.rstrip(".,;:!?") for u in raw_urls if u.rstrip(".,;:!?")})[:10]
    dates = sorted(
        set(
            re.findall(
                r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4}|"
                r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})\b",
                text,
            )
        )
    )[:10]
    amounts = sorted(
        set(re.findall(r"(?:\$|€|£|₹)\s?\d+(?:,\d{3})*(?:\.\d+)?(?:\s?[MBKmkb])?|\b\d+(?:\.\d+)?%", text))
    )[:10]
    proper_phrases = re.findall(r"\b(?:[A-Z][a-zA-Z0-9]+(?:\s+[A-Z][a-zA-Z0-9]+){0,2})\b", text)
    phrase_counts = Counter(p for p in proper_phrases if p.lower() not in STOPWORDS and len(p) > 2)
    key_terms = [phrase for phrase, _ in phrase_counts.most_common(10)]

    return {
        "key_terms": key_terms,
        "dates": dates,
        "amounts": amounts,
        "emails": emails,
        "urls": urls,
    }


def _detect_sentiment_offline(text: str) -> str:
    tokens = re.findall(r"[a-zA-Z]+", text.lower())
    pos = sum(1 for t in tokens if t in POSITIVE_WORDS)
    neg = sum(1 for t in tokens if t in NEGATIVE_WORDS)
    if pos == 0 and neg == 0:
        return "neutral"
    if pos > 0 and neg > 0 and abs(pos - neg) <= max(1, (pos + neg) // 4):
        return "mixed"
    if pos > neg:
        return "positive"
    if neg > pos:
        return "negative"
    return "neutral"


def analyze_offline(text: str, title: str) -> dict[str, Any]:
    """Perform deterministic extractive summarization, insight/topic/entity extraction."""
    sentences = _split_sentences(text)
    tokens = _tokenize(text)
    word_count = len(re.findall(r"\b\w+\b", text))
    reading_time = round(max(0.2, word_count / 200.0), 2)

    freq = Counter(tokens)
    max_freq = max(freq.values(), default=1)
    weights = {word: count / max_freq for word, count in freq.items()}

    scored: list[tuple[int, float, str]] = []
    for idx, sent in enumerate(sentences):
        sent_tokens = _tokenize(sent)
        if not sent_tokens:
            continue
        score = sum(weights.get(tok, 0.0) for tok in sent_tokens) / math.sqrt(len(sent_tokens))
        if idx == 0:
            score *= 1.15
        scored.append((idx, score, sent))

    top_for_summary = sorted(scored, key=lambda item: item[1], reverse=True)[:4]
    ordered_summary = [item[2] for item in sorted(top_for_summary, key=lambda item: item[0])]
    summary = " ".join(ordered_summary) if ordered_summary else f"{title}: {text[:400]}"

    insight_candidates = sorted(scored, key=lambda item: item[1], reverse=True)[:5]
    key_insights = [item[2] for item in sorted(insight_candidates, key=lambda item: item[0])]
    if not key_insights and sentences:
        key_insights = sentences[:3]

    topics = [word for word, _ in freq.most_common(8)]
    entities = _extract_entities_offline(text)
    sentiment = _detect_sentiment_offline(text)

    return {
        "provider": "offline",
        "model_name": "extractive-nlp-v1",
        "summary": summary,
        "key_insights": key_insights,
        "topics": topics,
        "entities": entities,
        "sentiment": sentiment,
        "reading_time_minutes": reading_time,
    }


def answer_question_offline(text: str, question: str) -> dict[str, Any]:
    """Answer a question grounded in the document's best-matching sentences."""
    sentences = _split_sentences(text)
    q_tokens = set(_tokenize(question))
    if not sentences or not q_tokens:
        return {
            "question": question,
            "answer": "Not enough searchable text or question keywords to answer from this document.",
            "provider": "offline",
            "model_name": "extractive-qa-v1",
            "confidence": 0.15,
            "citations": [],
        }

    doc_freq: Counter[str] = Counter()
    sent_tokens_list: list[list[str]] = []
    for sent in sentences:
        stoks = _tokenize(sent)
        sent_tokens_list.append(stoks)
        for tok in set(stoks):
            doc_freq[tok] += 1

    n_docs = len(sentences)
    scored: list[tuple[int, float, str]] = []
    q_lower = question.lower().strip("?.,! ")

    for idx, (sent, stoks) in enumerate(zip(sentences, sent_tokens_list)):
        overlap = q_tokens.intersection(stoks)
        if not overlap:
            continue
        idf_score = sum(math.log((n_docs + 1) / (doc_freq[tok] + 1)) + 1.0 for tok in overlap)
        coverage = len(overlap) / len(q_tokens)
        phrase_bonus = 1.5 if len(q_lower) >= 6 and q_lower in sent.lower() else 0.0
        total_score = idf_score * (0.5 + coverage) + phrase_bonus
        scored.append((idx, total_score, sent))

    if not scored:
        return {
            "question": question,
            "answer": "I could not find a direct match for that question in the uploaded document.",
            "provider": "offline",
            "model_name": "extractive-qa-v1",
            "confidence": 0.2,
            "citations": [],
        }

    top_matches = sorted(scored, key=lambda item: item[1], reverse=True)[:3]
    ordered = [item[2] for item in sorted(top_matches, key=lambda item: item[0])]
    best_overlap_ratio = len(q_tokens.intersection(_tokenize(top_matches[0][2]))) / max(1, len(q_tokens))
    confidence = round(min(0.92, max(0.35, 0.35 + best_overlap_ratio * 0.55)), 2)

    return {
        "question": question,
        "answer": " ".join(ordered),
        "provider": "offline",
        "model_name": "extractive-qa-v1",
        "confidence": confidence,
        "citations": ordered,
    }


VALID_PROVIDERS = {"auto", "gemini", "openai", "offline"}
VALID_SENTIMENTS = {"positive", "negative", "neutral", "mixed"}


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object from a model response, tolerating markdown fences and surrounding prose."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            raise
        parsed = json.loads(cleaned[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object from AI provider.")
    return parsed


def _coerce_string_list(value: Any, *, split_commas: bool = False) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items = value.split(",") if split_commas else [value]
        return [item.strip() for item in items if item.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()] if str(value).strip() else []


def _normalize_sentiment(value: Any) -> str:
    raw = str(value or "neutral").strip().lower()
    if raw in VALID_SENTIMENTS:
        return raw
    for candidate in ("mixed", "positive", "negative", "neutral"):
        if candidate in raw:
            return candidate
    return "neutral"


def _normalize_confidence(value: Any, default: float = 0.85) -> float:
    if value is None:
        return default
    try:
        if isinstance(value, str):
            stripped = value.strip().rstrip("%")
            num = float(stripped)
            if value.strip().endswith("%"):
                num /= 100.0
        else:
            num = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(num) or math.isinf(num):
        return default
    return round(min(1.0, max(0.0, num)), 2)


def _normalize_analysis_payload(
    payload: dict[str, Any],
    *,
    provider: str,
    model_name: str,
    word_count: int,
) -> dict[str, Any]:
    insights = _coerce_string_list(payload.get("key_insights"))
    topics = _coerce_string_list(payload.get("topics"), split_commas=True)
    entities = payload.get("entities") or {}
    if not isinstance(entities, dict):
        entities = {"key_terms": [str(entities)]}

    return {
        "provider": provider,
        "model_name": model_name,
        "summary": str(payload.get("summary") or "").strip() or "No summary returned by AI provider.",
        "key_insights": insights[:8],
        "topics": topics[:10],
        "entities": entities,
        "sentiment": _normalize_sentiment(payload.get("sentiment")),
        "reading_time_minutes": round(max(0.2, word_count / 200.0), 2),
    }


def _raise_for_api_error(resp: httpx.Response, provider_label: str) -> None:
    if resp.status_code < 400:
        return
    detail = ""
    try:
        err_json = resp.json()
        if isinstance(err_json, dict):
            err_obj = err_json.get("error")
            if isinstance(err_obj, dict) and err_obj.get("message"):
                detail = str(err_obj["message"])
            elif err_json.get("message"):
                detail = str(err_json["message"])
    except Exception:
        pass
    msg = detail or resp.text[:300] or resp.reason_phrase
    raise RuntimeError(f"{provider_label} HTTP {resp.status_code}: {msg}")


async def _call_gemini_json(settings: Settings, prompt: str) -> dict[str, Any]:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent"
    )
    headers = {"x-goog-api-key": settings.gemini_api_key.strip(), "Content-Type": "application/json"}
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(url, headers=headers, json=body)
        _raise_for_api_error(resp, "Gemini")
        data = resp.json()

    candidates = data.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini returned no candidates (the content may have been blocked).")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text_parts = [p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str) and not p.get("thought")]
    if not text_parts:
        text_parts = [p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)]
    if not text_parts:
        raise ValueError("Gemini response did not include text content.")
    return _extract_json_object("\n".join(text_parts))


async def _call_openai_json(settings: Settings, system_prompt: str, user_prompt: str) -> dict[str, Any]:
    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.openai_api_key.strip()}",
        "Content-Type": "application/json",
    }
    body = {
        "model": settings.openai_model,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(url, headers=headers, json=body)
        _raise_for_api_error(resp, "OpenAI")
        data = resp.json()

    text = data["choices"][0]["message"]["content"]
    return _extract_json_object(text)


def _resolve_provider_choice(settings: Settings, requested_provider: str | None) -> tuple[str, str]:
    choice = (requested_provider or settings.ai_provider or "auto").strip().lower()
    if choice not in VALID_PROVIDERS:
        raise AnalyzerError(
            f"Unsupported AI provider '{choice}'. Choose from: {', '.join(sorted(VALID_PROVIDERS))}."
        )
    if choice == "gemini" and not settings.gemini_api_key.strip():
        raise AnalyzerError("Gemini provider selected, but GEMINI_API_KEY is not configured in .env.")
    if choice == "openai" and not settings.openai_api_key.strip():
        raise AnalyzerError("OpenAI provider selected, but OPENAI_API_KEY is not configured in .env.")
    return choice, settings.resolve_provider(choice)


async def analyze_document(
    *,
    text: str,
    title: str,
    settings: Settings,
    requested_provider: str | None = None,
) -> dict[str, Any]:
    """Analyze document text using the configured or requested AI provider."""
    choice, effective = _resolve_provider_choice(settings, requested_provider)
    word_count = len(re.findall(r"\b\w+\b", text))
    excerpt = text[:28000]

    prompt = (
        "Analyze the following document and return a strict JSON object with keys:\n"
        "- summary: concise 3-5 sentence executive summary (string)\n"
        "- key_insights: array of 4-6 concise bullet-point insights (array of strings)\n"
        "- topics: array of 5-8 short topic tags (array of strings)\n"
        "- entities: object with arrays for key_terms, dates, amounts, people_or_orgs\n"
        "- sentiment: one of 'positive', 'negative', 'neutral', 'mixed'\n\n"
        f"Title: {title}\n\nDocument:\n{excerpt}"
    )

    if effective == "gemini":
        try:
            payload = await _call_gemini_json(settings, prompt)
            return _normalize_analysis_payload(
                payload, provider="gemini", model_name=settings.gemini_model, word_count=word_count
            )
        except Exception as exc:
            if choice == "gemini":
                raise AnalyzerError(f"Gemini analysis failed: {exc}") from exc

    if effective == "openai":
        try:
            payload = await _call_openai_json(
                settings,
                "You are a precise document analysis assistant. Always respond with valid JSON.",
                prompt,
            )
            return _normalize_analysis_payload(
                payload, provider="openai", model_name=settings.openai_model, word_count=word_count
            )
        except Exception as exc:
            if choice == "openai":
                raise AnalyzerError(f"OpenAI analysis failed: {exc}") from exc

    return analyze_offline(text, title)


async def answer_document_question(
    *,
    text: str,
    title: str,
    question: str,
    settings: Settings,
    requested_provider: str | None = None,
) -> dict[str, Any]:
    """Answer a user question grounded in the document text."""
    clean_question = question.strip()
    if not clean_question:
        raise AnalyzerError("Question cannot be empty.")

    choice, effective = _resolve_provider_choice(settings, requested_provider)
    excerpt = text[:28000]

    prompt = (
        "Answer the question strictly using the provided document. If the document does not "
        "contain the answer, state that clearly. Return a strict JSON object with keys:\n"
        "- answer: clear, concise grounded answer (string)\n"
        "- confidence: float between 0.0 and 1.0\n"
        "- citations: array of 1-3 short verbatim quotes from the document supporting the answer\n\n"
        f"Document Title: {title}\nQuestion: {clean_question}\n\nDocument:\n{excerpt}"
    )

    if effective == "gemini":
        try:
            payload = await _call_gemini_json(settings, prompt)
            return {
                "question": clean_question,
                "answer": str(payload.get("answer") or "").strip() or "No answer returned by AI provider.",
                "provider": "gemini",
                "model_name": settings.gemini_model,
                "confidence": _normalize_confidence(payload.get("confidence")),
                "citations": _coerce_string_list(payload.get("citations"))[:3],
            }
        except Exception as exc:
            if choice == "gemini":
                raise AnalyzerError(f"Gemini Q&A failed: {exc}") from exc

    if effective == "openai":
        try:
            payload = await _call_openai_json(
                settings,
                "You answer questions strictly based on the provided document. Return valid JSON.",
                prompt,
            )
            return {
                "question": clean_question,
                "answer": str(payload.get("answer") or "").strip() or "No answer returned by AI provider.",
                "provider": "openai",
                "model_name": settings.openai_model,
                "confidence": _normalize_confidence(payload.get("confidence")),
                "citations": _coerce_string_list(payload.get("citations"))[:3],
            }
        except Exception as exc:
            if choice == "openai":
                raise AnalyzerError(f"OpenAI Q&A failed: {exc}") from exc

    return answer_question_offline(text, clean_question)
