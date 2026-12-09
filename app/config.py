"""Application configuration loaded from environment variables and .env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlparse

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime settings for FastAPI, MySQL, and AI providers."""

    app_name: str = "AI Document Analyser"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    max_upload_mb: int = 20

    mysql_url: str = Field(
        default="",
        validation_alias=AliasChoices("mysql_url", "MYSQL_URL", "MYSQL_PUBLIC_URL", "DATABASE_URL"),
    )
    mysql_host: str = Field(
        default="127.0.0.1",
        validation_alias=AliasChoices("mysql_host", "MYSQL_HOST", "MYSQLHOST"),
    )
    mysql_port: int = Field(
        default=3306,
        validation_alias=AliasChoices("mysql_port", "MYSQL_PORT", "MYSQLPORT"),
    )
    mysql_user: str = Field(
        default="root",
        validation_alias=AliasChoices("mysql_user", "MYSQL_USER", "MYSQLUSER"),
    )
    mysql_password: str = Field(
        default="",
        validation_alias=AliasChoices("mysql_password", "MYSQL_PASSWORD", "MYSQLPASSWORD", "MYSQL_ROOT_PASSWORD"),
    )
    mysql_database: str = Field(
        default="ai_doc_analyser",
        validation_alias=AliasChoices("mysql_database", "MYSQL_DATABASE", "MYSQLDATABASE"),
    )
    mysql_auto_init: bool = True

    ai_provider: Literal["auto", "gemini", "openai", "offline"] = "auto"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"

    google_site_verification: str = ""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    @model_validator(mode="after")
    def _apply_mysql_url(self) -> "Settings":
        url = self.mysql_url.strip()
        if not url:
            return self
        parsed = urlparse(url)
        if parsed.scheme.startswith("mysql"):
            if parsed.hostname:
                self.mysql_host = parsed.hostname
            if parsed.port:
                self.mysql_port = parsed.port
            if parsed.username:
                self.mysql_user = unquote(parsed.username)
            if parsed.password is not None:
                self.mysql_password = unquote(parsed.password)
            db_name = parsed.path.lstrip("/")
            if db_name:
                self.mysql_database = db_name
        return self

    @property
    def max_upload_bytes(self) -> int:
        """Maximum allowed upload payload in bytes."""
        return self.max_upload_mb * 1024 * 1024

    def resolve_provider(self, requested: str | None = None) -> str:
        """Return the effective AI provider based on preference and configured keys."""
        choice = (requested or self.ai_provider or "auto").strip().lower()
        if choice == "gemini" and self.gemini_api_key.strip():
            return "gemini"
        if choice == "openai" and self.openai_api_key.strip():
            return "openai"
        if choice == "offline":
            return "offline"
        if choice == "auto":
            if self.gemini_api_key.strip():
                return "gemini"
            if self.openai_api_key.strip():
                return "openai"
        return "offline"


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
