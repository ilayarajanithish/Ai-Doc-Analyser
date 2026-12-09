"""MySQL database connection management and schema initialization."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pymysql
from pymysql.connections import Connection
from pymysql.cursors import DictCursor

from app.config import BASE_DIR, Settings

SCHEMA_PATH = BASE_DIR / "database" / "schema.sql"


class DatabaseError(RuntimeError):
    """Raised when MySQL cannot be reached or initialized."""


def _connect(settings: Settings, database: str | None = None) -> Connection:
    """Open a PyMySQL connection configured for UTF-8mb4 dictionary rows."""
    return pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        database=database,
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=False,
        connect_timeout=10,
        read_timeout=30,
        write_timeout=30,
    )


@contextmanager
def get_connection(settings: Settings) -> Iterator[Connection]:
    """Yield a managed MySQL connection to the configured database."""
    try:
        conn = _connect(settings, database=settings.mysql_database)
    except pymysql.MySQLError as exc:
        raise DatabaseError(f"Unable to connect to MySQL ({settings.mysql_host}:{settings.mysql_port}): {exc}") from exc

    try:
        yield conn
    except pymysql.MySQLError as exc:
        conn.rollback()
        raise DatabaseError(f"MySQL query failed: {exc}") from exc
    finally:
        conn.close()


def _split_sql_statements(sql_text: str) -> list[str]:
    """Split a SQL script into non-empty statements, stripping line comments."""
    cleaned_lines: list[str] = []
    for line in sql_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("--") or not stripped:
            continue
        cleaned_lines.append(line)
    joined = "\n".join(cleaned_lines)
    return [stmt.strip() for stmt in joined.split(";") if stmt.strip()]


def initialize_schema(settings: Settings, schema_file: Path = SCHEMA_PATH) -> None:
    """Create the configured MySQL database, tables, indexes, and view if missing."""
    if not schema_file.exists():
        raise DatabaseError(f"Schema file not found: {schema_file}")

    statements = _split_sql_statements(schema_file.read_text(encoding="utf-8"))
    db_name = settings.mysql_database.replace("`", "")

    try:
        conn = _connect(settings, database=None)
    except pymysql.MySQLError as exc:
        raise DatabaseError(
            f"Unable to connect to MySQL server at {settings.mysql_host}:{settings.mysql_port}: {exc}"
        ) from exc

    try:
        with conn.cursor() as cursor:
            for stmt in statements:
                upper = stmt.upper()
                if upper.startswith("CREATE DATABASE"):
                    cursor.execute(
                        f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                    )
                elif upper.startswith("USE "):
                    cursor.execute(f"USE `{db_name}`")
                else:
                    cursor.execute(stmt)
        conn.commit()
    except pymysql.MySQLError as exc:
        conn.rollback()
        raise DatabaseError(f"Failed to initialize MySQL schema: {exc}") from exc
    finally:
        conn.close()


REQUIRED_TABLES = {"documents", "document_analyses", "document_qa_history"}


def check_mysql_status(settings: Settings) -> dict[str, object]:
    """Return live MySQL server and schema connectivity diagnostics."""
    try:
        with get_connection(settings) as conn:
            with conn.cursor() as cursor:
                cursor.execute("SELECT VERSION() AS version")
                row = cursor.fetchone() or {}
                cursor.execute("SHOW TABLES")
                tables = [next(iter(t.values())) for t in cursor.fetchall()]
        schema_ready = REQUIRED_TABLES.issubset(set(tables))
        return {
            "connected": True,
            "schema_ready": schema_ready,
            "host": settings.mysql_host,
            "port": settings.mysql_port,
            "database": settings.mysql_database,
            "version": row.get("version"),
            "tables": tables,
            "error": None if schema_ready else "MySQL connected, but required tables are missing. Run Retry Init.",
        }
    except DatabaseError as exc:
        return {
            "connected": False,
            "schema_ready": False,
            "host": settings.mysql_host,
            "port": settings.mysql_port,
            "database": settings.mysql_database,
            "version": None,
            "tables": [],
            "error": str(exc),
        }
