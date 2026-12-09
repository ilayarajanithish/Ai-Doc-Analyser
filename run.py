"""Convenience runner for the AI Document Analyser server."""

import os

import uvicorn

from app.config import get_settings

if __name__ == "__main__":
    settings = get_settings()
    env_port = os.environ.get("PORT")
    host = "0.0.0.0" if env_port and settings.app_host == "127.0.0.1" else settings.app_host
    port = int(env_port) if env_port else settings.app_port
    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=False,
    )
