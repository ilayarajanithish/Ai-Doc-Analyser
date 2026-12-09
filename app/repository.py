"""Repository layer for storing and querying documents, analyses, and Q&A in MySQL."""

from __future__ import annotations

import json
from typing import Any, Protocol

from app.config import Settings
from app.db import get_connection


class DocumentRepository(Protocol):
    """Contract for document persistence backends."""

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
    ) -> int: ...

    def add_analysis(self, document_id: int, analysis: dict[str, Any]) -> int: ...

    def add_qa_entry(self, document_id: int, qa: dict[str, Any]) -> int: ...

    def list_documents(
        self,
        *,
        query: str | None = None,
        file_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]: ...

    def get_document_detail(self, document_id: int) -> dict[str, Any] | None: ...

    def delete_document(self, document_id: int) -> bool: ...

    def get_stats(self) -> dict[str, Any]: ...


def _escape_like(term: str, escape: str = "|") -> str:
    """Escape SQL LIKE wildcard characters using an explicit escape character."""
    return term.replace(escape, escape + escape).replace("%", escape + "%").replace("_", escape + "_")


def _decode_json_field(value: Any, default: Any) -> Any:
    """Decode MySQL JSON column values returned as str/bytes/native objects."""
    if value is None:
        return default
    if isinstance(value, (list, dict)):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8")
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return default


def _format_analysis_row(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize a document_analyses row for API serialization."""
    return {
        "id": int(row["id"]),
        "document_id": int(row["document_id"]),
        "provider": row["provider"],
        "model_name": row["model_name"],
        "summary": row["summary"],
        "key_insights": _decode_json_field(row.get("key_insights"), []),
        "topics": _decode_json_field(row.get("topics"), []),
        "entities": _decode_json_field(row.get("entities"), {}),
        "sentiment": row.get("sentiment") or "neutral",
        "reading_time_minutes": float(row.get("reading_time_minutes") or 0.0),
        "created_at": row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else str(row["created_at"]),
    }


def _format_qa_row(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize a document_qa_history row for API serialization."""
    return {
        "id": int(row["id"]),
        "document_id": int(row["document_id"]),
        "question": row["question"],
        "answer": row["answer"],
        "provider": row["provider"],
        "model_name": row["model_name"],
        "confidence": float(row.get("confidence") or 0.0),
        "citations": _decode_json_field(row.get("citations"), []),
        "created_at": row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else str(row["created_at"]),
    }


class MySQLDocumentRepository:
    """MySQL-backed document repository using PyMySQL."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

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
        with get_connection(self.settings) as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO `documents` (
                        `title`, `filename`, `file_type`, `file_size_bytes`,
                        `content_hash`, `page_count`, `word_count`, `extracted_text`, `status`
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'processed')
                    """,
                    (
                        title[:255],
                        filename[:255],
                        file_type[:32],
                        file_size_bytes,
                        content_hash,
                        page_count,
                        word_count,
                        extracted_text,
                    ),
                )
                doc_id = int(cursor.lastrowid)
                self._insert_analysis_cursor(cursor, doc_id, analysis)
            conn.commit()
            return doc_id

    def add_analysis(self, document_id: int, analysis: dict[str, Any]) -> int:
        with get_connection(self.settings) as conn:
            with conn.cursor() as cursor:
                analysis_id = self._insert_analysis_cursor(cursor, document_id, analysis)
                cursor.execute("UPDATE `documents` SET `updated_at` = CURRENT_TIMESTAMP WHERE `id` = %s", (document_id,))
            conn.commit()
            return analysis_id

    def _insert_analysis_cursor(self, cursor: Any, document_id: int, analysis: dict[str, Any]) -> int:
        cursor.execute(
            """
            INSERT INTO `document_analyses` (
                `document_id`, `provider`, `model_name`, `summary`,
                `key_insights`, `topics`, `entities`, `sentiment`, `reading_time_minutes`
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                document_id,
                str(analysis.get("provider", "offline"))[:32],
                str(analysis.get("model_name", "extractive-nlp"))[:120],
                str(analysis.get("summary", "")),
                json.dumps(analysis.get("key_insights", []), ensure_ascii=False),
                json.dumps(analysis.get("topics", []), ensure_ascii=False),
                json.dumps(analysis.get("entities", {}), ensure_ascii=False),
                str(analysis.get("sentiment", "neutral"))[:32],
                float(analysis.get("reading_time_minutes", 0.0)),
            ),
        )
        return int(cursor.lastrowid)

    def add_qa_entry(self, document_id: int, qa: dict[str, Any]) -> int:
        with get_connection(self.settings) as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO `document_qa_history` (
                        `document_id`, `question`, `answer`,
                        `provider`, `model_name`, `confidence`, `citations`
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        document_id,
                        str(qa.get("question", "")),
                        str(qa.get("answer", "")),
                        str(qa.get("provider", "offline"))[:32],
                        str(qa.get("model_name", "extractive-qa"))[:120],
                        float(qa.get("confidence", 0.0)),
                        json.dumps(qa.get("citations", []), ensure_ascii=False),
                    ),
                )
                qa_id = int(cursor.lastrowid)
            conn.commit()
            return qa_id

    def list_documents(
        self,
        *,
        query: str | None = None,
        file_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        where_clauses: list[str] = []
        params: list[Any] = []
        select_relevance = "0.0 AS `relevance`"
        order_by = "d.`created_at` DESC, d.`id` DESC"

        clean_query = (query or "").strip()
        if clean_query:
            like_pattern = f"%{_escape_like(clean_query)}%"
            select_relevance = (
                "MATCH(d.`title`, d.`filename`, d.`extracted_text`) "
                "AGAINST (%s IN NATURAL LANGUAGE MODE) AS `relevance`"
            )
            params.append(clean_query)
            where_clauses.append(
                "("
                "MATCH(d.`title`, d.`filename`, d.`extracted_text`) AGAINST (%s IN NATURAL LANGUAGE MODE) "
                "OR d.`title` LIKE %s ESCAPE '|' "
                "OR d.`filename` LIKE %s ESCAPE '|' "
                "OR d.`extracted_text` LIKE %s ESCAPE '|' "
                "OR a.`summary` LIKE %s ESCAPE '|'"
                ")"
            )
            params.extend([clean_query, like_pattern, like_pattern, like_pattern, like_pattern])
            order_by = "`relevance` DESC, d.`created_at` DESC, d.`id` DESC"

        if file_type and file_type.lower() != "all":
            where_clauses.append("d.`file_type` = %s")
            params.append(file_type.lower().lstrip("."))

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        sql = f"""
            SELECT
                d.`id`,
                d.`title`,
                d.`filename`,
                d.`file_type`,
                d.`file_size_bytes`,
                d.`page_count`,
                d.`word_count`,
                d.`status`,
                d.`created_at`,
                d.`updated_at`,
                a.`provider` AS `latest_provider`,
                a.`model_name` AS `latest_model_name`,
                a.`summary` AS `latest_summary`,
                a.`topics` AS `latest_topics`,
                a.`sentiment` AS `latest_sentiment`,
                a.`reading_time_minutes`,
                (SELECT COUNT(*) FROM `document_qa_history` q WHERE q.`document_id` = d.`id`) AS `qa_count`,
                {select_relevance}
            FROM `documents` d
            LEFT JOIN `document_analyses` a
              ON a.`id` = (
                SELECT a2.`id`
                FROM `document_analyses` a2
                WHERE a2.`document_id` = d.`id`
                ORDER BY a2.`created_at` DESC, a2.`id` DESC
                LIMIT 1
              )
            {where_sql}
            ORDER BY {order_by}
            LIMIT %s OFFSET %s
        """
        params.extend([limit, offset])

        with get_connection(self.settings) as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
                rows = cursor.fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            results.append(
                {
                    "id": int(row["id"]),
                    "title": row["title"],
                    "filename": row["filename"],
                    "file_type": row["file_type"],
                    "file_size_bytes": int(row["file_size_bytes"]),
                    "page_count": int(row["page_count"]),
                    "word_count": int(row["word_count"]),
                    "status": row["status"],
                    "latest_provider": row.get("latest_provider"),
                    "latest_model_name": row.get("latest_model_name"),
                    "latest_summary": row.get("latest_summary") or "",
                    "latest_topics": _decode_json_field(row.get("latest_topics"), []),
                    "latest_sentiment": row.get("latest_sentiment") or "neutral",
                    "reading_time_minutes": float(row.get("reading_time_minutes") or 0.0),
                    "qa_count": int(row.get("qa_count") or 0),
                    "relevance": float(row.get("relevance") or 0.0),
                    "created_at": row["created_at"].isoformat() if hasattr(row["created_at"], "isoformat") else str(row["created_at"]),
                    "updated_at": row["updated_at"].isoformat() if hasattr(row["updated_at"], "isoformat") else str(row["updated_at"]),
                }
            )
        return results

    def get_document_detail(self, document_id: int) -> dict[str, Any] | None:
        with get_connection(self.settings) as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT * FROM `documents` WHERE `id` = %s", (document_id,))
                doc = cursor.fetchone()
                if not doc:
                    return None

                cursor.execute(
                    """
                    SELECT * FROM `document_analyses`
                    WHERE `document_id` = %s
                    ORDER BY `created_at` DESC, `id` DESC
                    """,
                    (document_id,),
                )
                analyses = [_format_analysis_row(row) for row in cursor.fetchall()]

                cursor.execute(
                    """
                    SELECT * FROM `document_qa_history`
                    WHERE `document_id` = %s
                    ORDER BY `created_at` ASC, `id` ASC
                    """,
                    (document_id,),
                )
                qa_history = [_format_qa_row(row) for row in cursor.fetchall()]

        return {
            "id": int(doc["id"]),
            "title": doc["title"],
            "filename": doc["filename"],
            "file_type": doc["file_type"],
            "file_size_bytes": int(doc["file_size_bytes"]),
            "content_hash": doc["content_hash"],
            "page_count": int(doc["page_count"]),
            "word_count": int(doc["word_count"]),
            "extracted_text": doc["extracted_text"],
            "status": doc["status"],
            "created_at": doc["created_at"].isoformat() if hasattr(doc["created_at"], "isoformat") else str(doc["created_at"]),
            "updated_at": doc["updated_at"].isoformat() if hasattr(doc["updated_at"], "isoformat") else str(doc["updated_at"]),
            "latest_analysis": analyses[0] if analyses else None,
            "analyses": analyses,
            "qa_history": qa_history,
        }

    def delete_document(self, document_id: int) -> bool:
        with get_connection(self.settings) as conn:
            with conn.cursor() as cursor:
                cursor.execute("DELETE FROM `documents` WHERE `id` = %s", (document_id,))
                deleted = cursor.rowcount > 0
            conn.commit()
            return deleted

    def get_stats(self) -> dict[str, Any]:
        with get_connection(self.settings) as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        COUNT(*) AS `total_documents`,
                        COALESCE(SUM(`word_count`), 0) AS `total_words`
                    FROM `documents`
                    """
                )
                doc_stats = cursor.fetchone() or {}

                cursor.execute("SELECT COUNT(*) AS `total_analyses` FROM `document_analyses`")
                analysis_stats = cursor.fetchone() or {}

                cursor.execute("SELECT COUNT(*) AS `total_qa` FROM `document_qa_history`")
                qa_stats = cursor.fetchone() or {}

                cursor.execute(
                    "SELECT `file_type`, COUNT(*) AS `count` FROM `documents` GROUP BY `file_type`"
                )
                by_file_type = {row["file_type"]: int(row["count"]) for row in cursor.fetchall()}

                cursor.execute(
                    "SELECT `provider`, COUNT(*) AS `count` FROM `document_analyses` GROUP BY `provider`"
                )
                by_provider = {row["provider"]: int(row["count"]) for row in cursor.fetchall()}

        return {
            "total_documents": int(doc_stats.get("total_documents") or 0),
            "total_words": int(doc_stats.get("total_words") or 0),
            "total_analyses": int(analysis_stats.get("total_analyses") or 0),
            "total_qa": int(qa_stats.get("total_qa") or 0),
            "by_file_type": by_file_type,
            "by_provider": by_provider,
        }
