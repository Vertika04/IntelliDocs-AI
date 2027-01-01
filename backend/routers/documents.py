from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from backend.config import get_settings
from backend.db import get_db, log_activity
from backend.deps import current_user, owned_document
from backend.services import ingest, storage
from backend.services.ingestion import files, web, youtube
from backend.services.ingestion.common import Extracted, IngestionError

router = APIRouter(prefix="/documents", tags=["documents"])

LIST_SQL = """
SELECT d.id, d.title, d.source_type, d.source_ref, d.content_type, d.status, d.char_count, d.page_count,
       d.language, d.ocr_used, d.notes, d.created_at,
       (SELECT COUNT(*) FROM summaries s WHERE s.document_id = d.id) AS summary_count,
       (SELECT COUNT(*) FROM quizzes q WHERE q.document_id = d.id) AS quiz_count,
       (SELECT COUNT(*) FROM flashcard_sets f WHERE f.document_id = d.id) AS flashcard_set_count,
       (SELECT COUNT(*) FROM translations t WHERE t.document_id = d.id) AS translation_count
FROM documents d WHERE d.user_id = ?
"""


def _public(row) -> dict:
    data = dict(row)
    data.pop("folder", None)
    data.pop("user_id", None)
    return data


class UrlIn(BaseModel):
    url: str = Field(min_length=3, max_length=2000)


class YoutubeIn(BaseModel):
    url: str = Field(min_length=3, max_length=500)
    languages: list[str] = Field(default_factory=lambda: ["en", "hi"], max_length=10)


class TextIn(BaseModel):
    title: str = Field(default="", max_length=150)
    text: str = Field(min_length=1, max_length=2_000_000)


def _store(db, user, extracted: Extracted, **kw) -> dict:
    doc = ingest.create_document(db, user["id"], extracted, **kw)
    return _public(db.execute(LIST_SQL + " AND d.id = ?", (user["id"], doc["id"])).fetchone())


def _run(fn, *args):
    try:
        return fn(*args)
    except IngestionError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/upload", status_code=201)
def upload(file: UploadFile = File(...), user: dict = Depends(current_user),
           db: sqlite3.Connection = Depends(get_db)):
    limit = get_settings().max_upload_bytes
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=f"The file is larger than the {get_settings().max_upload_mb} MB limit.")
    name = file.filename or ""
    extracted = _run(files.extract, name, data)
    ext = Path(name).suffix.lower()
    return _store(db, user, extracted, source_type="file", source_ref=name.replace("\\", "/").split("/")[-1],
                  original=data, ext=ext)


@router.post("/url", status_code=201)
def add_url(body: UrlIn, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    extracted = _run(web.extract_url, body.url)
    return _store(db, user, extracted, source_type="url", source_ref=body.url.strip())


@router.post("/youtube", status_code=201)
def add_youtube(body: YoutubeIn, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    extracted, canonical = _run(youtube.extract_youtube, body.url, tuple(body.languages))
    return _store(db, user, extracted, source_type="youtube", source_ref=canonical)


@router.post("/text", status_code=201)
def add_text(body: TextIn, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    text = body.text.strip()
    if len(text) < 20:
        raise HTTPException(status_code=422, detail="Please paste at least a couple of sentences (20+ characters).")
    from backend.services.chunking import split_text
    parts = split_text(text, 3500)
    title = body.title.strip() or (text[:50].replace("\n", " ") + ("…" if len(text) > 50 else ""))
    extracted = Extracted(title, [{"label": f"Part {i}", "text": p} for i, p in enumerate(parts, 1)], "text",
                          page_count=len(parts))
    return _store(db, user, extracted, source_type="text", source_ref="pasted text")


@router.get("")
def list_documents(q: str = Query(default="", max_length=100), source_type: str = Query(default="", max_length=20),
                   limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0),
                   user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    sql, params = LIST_SQL, [user["id"]]
    if q.strip():
        like = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        sql += " AND (d.title LIKE ? ESCAPE '\\' OR d.source_ref LIKE ? ESCAPE '\\')"
        params += [like, like]
    if source_type:
        sql += " AND d.source_type = ?"
        params.append(source_type)
    sql += " ORDER BY d.created_at DESC, d.id DESC LIMIT ? OFFSET ?"
    params += [limit, offset]
    return [_public(r) for r in db.execute(sql, params).fetchall()]


@router.get("/{document_id}")
def get_document(document_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    owned_document(db, user["id"], document_id)
    return _public(db.execute(LIST_SQL + " AND d.id = ?", (user["id"], document_id)).fetchone())


@router.get("/{document_id}/text")
def get_text(document_id: int, max_chars: int = Query(default=0, ge=0, le=5_000_000),
             user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    doc = owned_document(db, user["id"], document_id)
    segments = storage.load_segments(user["id"], doc["folder"])
    text = storage.full_text(segments)
    truncated = bool(max_chars) and len(text) > max_chars
    return {"title": doc["title"], "text": text[:max_chars] if max_chars else text, "truncated": truncated,
            "total_chars": len(text), "segments": len(segments)}


@router.delete("/{document_id}")
def delete_document(document_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    doc = owned_document(db, user["id"], document_id)
    db.execute("DELETE FROM documents WHERE id = ? AND user_id = ?", (document_id, user["id"]))  # cascades
    storage.delete_doc_dir(user["id"], doc["folder"])
    log_activity(db, user["id"], "delete", f"Deleted document: {doc['title'][:80]}")
    return {"ok": True}
