"""FastAPI application entrypoint and REST API routes."""

from __future__ import annotations

from contextlib import asynccontextmanager
import html
from typing import Any

import anyio
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.config import BASE_DIR, Settings, get_settings
from app.db import DatabaseError, check_mysql_status, initialize_schema
from app.repository import DocumentRepository, MySQLDocumentRepository
from app.schemas import QuestionRequest, ReanalyzeRequest, TextUploadRequest
from app.services.analyzer import AnalyzerError, analyze_document, answer_document_question
from app.services.extractor import ExtractionError, extract_from_bytes, extract_from_text

STATIC_DIR = BASE_DIR / "static"


def create_app(
    *,
    settings: Settings | None = None,
    repository: DocumentRepository | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    repo = repository or MySQLDocumentRepository(cfg)

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        app_instance.state.db_init_error = None
        if cfg.mysql_auto_init and repository is None:
            try:
                await anyio.to_thread.run_sync(initialize_schema, cfg)
            except DatabaseError as exc:
                app_instance.state.db_init_error = str(exc)
        yield

    app = FastAPI(title=cfg.app_name, version="1.0.0", lifespan=lifespan)
    app.state.settings = cfg
    app.state.repository = repo
    app.state.db_init_error = None

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    def _public_base_url(request: Request) -> str:
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
        host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc).split(",")[0].strip()
        return f"{proto}://{host}"

    @app.get("/", include_in_schema=False)
    async def serve_index() -> Response:
        index_path = STATIC_DIR / "index.html"
        if not index_path.exists():
            raise HTTPException(status_code=404, detail="Frontend index.html not found.")
        token = cfg.google_site_verification.strip()
        if token:
            raw_html = index_path.read_text(encoding="utf-8")
            meta_tag = f'<meta name="google-site-verification" content="{html.escape(token, quote=True)}" />'
            return HTMLResponse(raw_html.replace("<!-- GOOGLE_SITE_VERIFICATION -->", meta_tag))
        return FileResponse(index_path)

    @app.get("/robots.txt", include_in_schema=False)
    async def robots_txt(request: Request) -> PlainTextResponse:
        base_url = _public_base_url(request)
        body = (
            "User-agent: *\n"
            "Allow: /\n"
            "Disallow: /api/\n\n"
            f"Sitemap: {base_url}/sitemap.xml\n"
        )
        return PlainTextResponse(body)

    @app.get("/sitemap.xml", include_in_schema=False)
    async def sitemap_xml(request: Request) -> Response:
        base_url = html.escape(_public_base_url(request), quote=True)
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            "  <url>\n"
            f"    <loc>{base_url}/</loc>\n"
            "    <changefreq>weekly</changefreq>\n"
            "    <priority>1.0</priority>\n"
            "  </url>\n"
            "</urlset>\n"
        )
        return Response(content=xml, media_type="application/xml")

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        if repository is None:
            mysql_status = await anyio.to_thread.run_sync(check_mysql_status, cfg)
        else:
            mysql_status = {
                "connected": True,
                "schema_ready": True,
                "host": "in-memory",
                "port": 0,
                "database": "test",
                "version": "mock",
                "tables": ["documents", "document_analyses", "document_qa_history"],
                "error": None,
            }

        healthy = bool(mysql_status["connected"] and mysql_status.get("schema_ready", True))
        return {
            "status": "ok" if healthy else "degraded",
            "app_name": cfg.app_name,
            "mysql": mysql_status,
            "db_init_error": app.state.db_init_error,
            "ai": {
                "configured_mode": cfg.ai_provider,
                "effective_provider": cfg.resolve_provider(),
                "gemini_configured": bool(cfg.gemini_api_key.strip()),
                "gemini_model": cfg.gemini_model,
                "openai_configured": bool(cfg.openai_api_key.strip()),
                "openai_model": cfg.openai_model,
            },
        }

    @app.post("/api/db/init")
    async def init_database() -> dict[str, Any]:
        if repository is not None:
            return {"initialized": True, "message": "Using injected repository."}
        try:
            await anyio.to_thread.run_sync(initialize_schema, cfg)
            app.state.db_init_error = None
            mysql_status = await anyio.to_thread.run_sync(check_mysql_status, cfg)
            return {"initialized": True, "mysql": mysql_status}
        except DatabaseError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    @app.get("/api/stats")
    async def get_stats() -> dict[str, Any]:
        try:
            return await anyio.to_thread.run_sync(repo.get_stats)
        except DatabaseError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    @app.get("/api/documents")
    async def list_documents(
        q: str | None = Query(default=None, max_length=200),
        file_type: str | None = Query(default=None, max_length=32),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        try:
            items = await anyio.to_thread.run_sync(
                lambda: repo.list_documents(query=q, file_type=file_type, limit=limit, offset=offset)
            )
            return {"items": items, "count": len(items)}
        except DatabaseError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    async def _read_bounded_upload(upload: UploadFile, max_bytes: int) -> bytes:
        chunks: list[bytes] = []
        total = 0
        chunk_size = 1024 * 1024
        try:
            while True:
                chunk = await upload.read(chunk_size)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=f"File exceeds maximum size of {cfg.max_upload_mb} MB.",
                    )
                chunks.append(chunk)
        finally:
            await upload.close()
        return b"".join(chunks)

    async def _analyze_and_persist(extracted: Any, requested_provider: str | None) -> dict[str, Any]:
        try:
            analysis = await analyze_document(
                text=extracted.extracted_text,
                title=extracted.title,
                settings=cfg,
                requested_provider=requested_provider,
            )
        except AnalyzerError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        def _save_and_fetch() -> dict[str, Any]:
            doc_id = repo.create_document_with_analysis(
                title=extracted.title,
                filename=extracted.filename,
                file_type=extracted.file_type,
                file_size_bytes=extracted.file_size_bytes,
                content_hash=extracted.content_hash,
                page_count=extracted.page_count,
                word_count=extracted.word_count,
                extracted_text=extracted.extracted_text,
                analysis=analysis,
            )
            return repo.get_document_detail(doc_id) or {"id": doc_id}

        try:
            return await anyio.to_thread.run_sync(_save_and_fetch)
        except DatabaseError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    @app.post("/api/documents/upload", status_code=status.HTTP_201_CREATED)
    async def upload_document(
        file: UploadFile = File(...),
        title: str | None = Form(default=None),
        provider: str | None = Form(default=None),
    ) -> dict[str, Any]:
        raw_bytes = await _read_bounded_upload(file, cfg.max_upload_bytes)

        try:
            extracted = await anyio.to_thread.run_sync(
                lambda: extract_from_bytes(
                    filename=file.filename or "upload.txt",
                    raw_bytes=raw_bytes,
                    title=title,
                )
            )
        except ExtractionError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        return await _analyze_and_persist(extracted, provider)

    @app.post("/api/documents/text", status_code=status.HTTP_201_CREATED)
    async def upload_text_document(payload: TextUploadRequest) -> dict[str, Any]:
        try:
            extracted = await anyio.to_thread.run_sync(
                lambda: extract_from_text(title=payload.title, text=payload.text)
            )
        except ExtractionError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        return await _analyze_and_persist(extracted, payload.provider)

    @app.get("/api/documents/{document_id}")
    async def get_document(document_id: int) -> dict[str, Any]:
        try:
            doc = await anyio.to_thread.run_sync(repo.get_document_detail, document_id)
        except DatabaseError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

        if not doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
        return doc

    @app.post("/api/documents/{document_id}/reanalyze")
    async def reanalyze_document(document_id: int, payload: ReanalyzeRequest) -> dict[str, Any]:
        try:
            doc = await anyio.to_thread.run_sync(repo.get_document_detail, document_id)
        except DatabaseError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

        if not doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

        try:
            analysis = await analyze_document(
                text=doc["extracted_text"],
                title=doc["title"],
                settings=cfg,
                requested_provider=payload.provider,
            )

            def _save_and_fetch() -> dict[str, Any]:
                repo.add_analysis(document_id, analysis)
                return repo.get_document_detail(document_id) or doc

            updated = await anyio.to_thread.run_sync(_save_and_fetch)
        except AnalyzerError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except DatabaseError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

        return updated

    @app.post("/api/documents/{document_id}/qa", status_code=status.HTTP_201_CREATED)
    async def ask_document_question(document_id: int, payload: QuestionRequest) -> dict[str, Any]:
        try:
            doc = await anyio.to_thread.run_sync(repo.get_document_detail, document_id)
        except DatabaseError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

        if not doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

        try:
            qa_result = await answer_document_question(
                text=doc["extracted_text"],
                title=doc["title"],
                question=payload.question,
                settings=cfg,
                requested_provider=payload.provider,
            )
            qa_id = await anyio.to_thread.run_sync(repo.add_qa_entry, document_id, qa_result)
        except AnalyzerError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except DatabaseError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

        return {"id": qa_id, "document_id": document_id, **qa_result}

    @app.delete("/api/documents/{document_id}")
    async def delete_document(document_id: int) -> dict[str, Any]:
        try:
            deleted = await anyio.to_thread.run_sync(repo.delete_document, document_id)
        except DatabaseError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

        if not deleted:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
        return {"deleted": True, "id": document_id}

    return app


app = create_app()
