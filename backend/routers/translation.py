from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.db import get_db, log_activity, utcnow
from backend.deps import current_user, owned_document
from backend.services import languages, storage, translator

router = APIRouter(tags=["translation"])


class TranslateIn(BaseModel):
    source: str = Field(pattern="^(document|summary|text)$")
    document_id: int | None = None
    summary_id: int | None = None
    text: str | None = Field(default=None, max_length=2_000_000)
    source_lang: str = "auto"
    target_lang: str
    accept_limitations: bool = False


@router.get("/languages")
def list_languages():
    return {"languages": [l.as_dict() for l in languages.LANGUAGES], "tier_notes": languages.TIER_TEXT}


@router.post("/translate")
def translate(body: TranslateIn, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    doc_id, title = body.document_id, ""
    if body.source == "document":
        if body.document_id is None:
            raise HTTPException(status_code=422, detail="Choose a document to translate.")
        doc = owned_document(db, user["id"], body.document_id)
        text, title = storage.full_text(storage.load_segments(user["id"], doc["folder"])), doc["title"]
    elif body.source == "summary":
        row = db.execute("SELECT s.*, d.title AS dt FROM summaries s JOIN documents d ON d.id = s.document_id "
                         "WHERE s.id = ? AND s.user_id = ?", (body.summary_id, user["id"])).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Summary not found.")
        text, doc_id, title = row["content"], row["document_id"], row["dt"]
    else:
        text = (body.text or "").strip()
        if doc_id is not None:
            owned_document(db, user["id"], doc_id)
    if not text.strip():
        raise HTTPException(status_code=422, detail="There is no text to translate.")
    if languages.get(body.target_lang) is None or (body.source_lang != "auto" and languages.get(body.source_lang) is None):
        raise HTTPException(status_code=422, detail="Unknown language code.")
    try:
        detected = body.source_lang
        if body.source_lang == "auto":
            detected, _ = languages.detect_language(text)
        result, warnings = translator.translate(text, detected, body.target_lang,
                                                accept_limitations=body.accept_limitations)
    except translator.TranslationBlocked as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    cur = db.execute(
        "INSERT INTO translations (user_id, document_id, source_kind, source_lang, target_lang, char_count, content,"
        " warnings, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (user["id"], doc_id, body.source, detected, body.target_lang, len(text), result, json.dumps(warnings), utcnow()))
    log_activity(db, user["id"], "translation",
                 f"Translated to {languages.get(body.target_lang).name}: {title[:60] or 'text'}", doc_id)
    return {"id": cur.lastrowid, "content": result, "source_lang": detected, "target_lang": body.target_lang,
            "warnings": warnings, "document_title": title}


def _row(r) -> dict:
    d = dict(r)
    d.pop("user_id", None)
    d["warnings"] = json.loads(d.get("warnings") or "[]")
    return d


@router.get("/translations")
def list_translations(document_id: int | None = Query(default=None), user: dict = Depends(current_user),
                      db: sqlite3.Connection = Depends(get_db)):
    sql = ("SELECT t.*, d.title AS document_title FROM translations t LEFT JOIN documents d ON d.id = t.document_id "
           "WHERE t.user_id = ?")
    params: list = [user["id"]]
    if document_id is not None:
        sql += " AND t.document_id = ?"
        params.append(document_id)
    return [_row(r) for r in db.execute(sql + " ORDER BY t.id DESC LIMIT 200", params).fetchall()]


@router.get("/translations/{translation_id}")
def get_translation(translation_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    r = db.execute("SELECT t.*, d.title AS document_title FROM translations t LEFT JOIN documents d ON d.id = t.document_id "
                   "WHERE t.id = ? AND t.user_id = ?", (translation_id, user["id"])).fetchone()
    if r is None:
        raise HTTPException(status_code=404, detail="Translation not found.")
    return _row(r)


@router.delete("/translations/{translation_id}")
def delete_translation(translation_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    cur = db.execute("DELETE FROM translations WHERE id = ? AND user_id = ?", (translation_id, user["id"]))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Translation not found.")
    return {"ok": True}
