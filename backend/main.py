"""IntelliDocs AI - FastAPI application.  Run:  uvicorn backend.main:app --port 8000"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.config import get_settings
from backend.db import init_db
from backend.routers import auth, chat, documents, exports, flashcards, history, quizzes, summaries, translation
from backend.services import llm

log = logging.getLogger("intellidocs")


def _setup_logging() -> None:
    s = get_settings()
    s.log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        handler = RotatingFileHandler(s.log_dir / "intellidocs.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        # Also show our own progress lines (e.g. "translating part 3/9") in the terminal running `python run.py`.
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter("[IntelliDocs] %(message)s"))
        logging.getLogger("intellidocs").addHandler(console)


@asynccontextmanager
async def lifespan(app: FastAPI):
    _setup_logging()
    init_db()
    yield


app = FastAPI(title="IntelliDocs AI API", version="1.0.0", lifespan=lifespan)

for module in (auth, documents, summaries, translation, chat, quizzes, flashcards, history, exports):
    app.include_router(module.router)


@app.exception_handler(llm.LLMError)
async def llm_error_handler(request: Request, exc: llm.LLMError):
    status = 503 if isinstance(exc, llm.LLMUnavailable) else 502
    return JSONResponse(status_code=status, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception):
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on the server. Please try again."})


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok"}


@app.get("/system/status", tags=["system"])
def system_status():
    """AI model status for the Settings page (no user data)."""
    from backend.services.ingestion.files import ocr_available
    return {**llm.status(), "ocr_available": ocr_available()}
