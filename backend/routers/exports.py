"""Dynamic downloads: TXT everywhere, PDF for text-like items, CSV for flashcards."""
from __future__ import annotations

import json
import re
import sqlite3
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from backend.db import get_db
from backend.deps import current_user, owned_document
from backend.services import exporters, languages, storage

router = APIRouter(prefix="/export", tags=["export"])

MEDIA = {"txt": "text/plain; charset=utf-8", "pdf": "application/pdf", "csv": "text/csv; charset=utf-8"}
MODES = {"short": "Short summary", "medium": "Summary", "detailed": "Detailed summary", "bullets": "Bullet summary",
         "sections": "Section-wise summary", "definitions": "Definitions", "takeaways": "Key takeaways",
         "terms": "Important terms", "topics": "Topics"}


def _reply(title: str, kind: str, fmt: str, text: str | None = None, data: bytes | None = None) -> Response:
    if fmt == "pdf":
        try:
            data = exporters.text_to_pdf(title, text or "")
        except exporters.PdfUnavailable as exc:
            raise HTTPException(status_code=422, detail=str(exc))
    elif data is None:
        data = exporters.to_bytes(text or "")
    slug = re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")[:50] or "download"
    filename = f"{slug}_{kind}.{fmt}"
    utf8 = quote(f"{title[:80]}_{kind}.{fmt}")
    return Response(content=data, media_type=MEDIA[fmt],
                    headers={"Content-Disposition": f"attachment; filename=\"{filename}\"; filename*=UTF-8''{utf8}"})


@router.get("/{kind}/{item_id}")
def export(kind: str, item_id: int, format: str = Query(default="txt", pattern="^(txt|pdf|csv)$"),
           answers: bool = True, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    uid = user["id"]
    if kind == "summary":
        r = db.execute("SELECT s.*, d.title AS dt FROM summaries s JOIN documents d ON d.id = s.document_id "
                       "WHERE s.id = ? AND s.user_id = ?", (item_id, uid)).fetchone()
        if not r:
            raise HTTPException(404, "Summary not found.")
        title = f"{MODES.get(r['mode'], 'Summary')} - {r['dt']}"
        text = (exporters.header(title) + r["content"]) if format == "txt" else r["content"]
        return _reply(title, "summary", format if format != "csv" else "txt", text=text)
    if kind == "translation":
        r = db.execute("SELECT t.*, d.title AS dt FROM translations t LEFT JOIN documents d ON d.id = t.document_id "
                       "WHERE t.id = ? AND t.user_id = ?", (item_id, uid)).fetchone()
        if not r:
            raise HTTPException(404, "Translation not found.")
        lang = languages.get(r["target_lang"])
        title = f"Translation ({lang.name if lang else r['target_lang']}) - {r['dt'] or 'text'}"
        warn = "".join(f"Note: {w}\n" for w in json.loads(r["warnings"]))
        text = (exporters.header(title) + warn + ("\n" if warn else "") + r["content"]) if format == "txt" else r["content"]
        return _reply(title, "translation", format if format != "csv" else "txt", text=text)
    if kind == "document":
        doc = owned_document(db, uid, item_id)
        text = storage.full_text(storage.load_segments(uid, doc["folder"]))
        return _reply(doc["title"], "text", format if format != "csv" else "txt", text=text)
    if kind == "quiz":
        r = db.execute("SELECT * FROM quizzes WHERE id = ? AND user_id = ?", (item_id, uid)).fetchone()
        if not r:
            raise HTTPException(404, "Quiz not found.")
        text = exporters.quiz_txt(r["title"], json.loads(r["questions_json"]), include_answers=answers)
        return _reply(r["title"], "quiz" if answers else "quiz_questions", format if format != "csv" else "txt", text=text)
    if kind == "flashcards":
        s = db.execute("SELECT * FROM flashcard_sets WHERE id = ? AND user_id = ?", (item_id, uid)).fetchone()
        if not s:
            raise HTTPException(404, "Flashcard set not found.")
        cards = [dict(c) for c in db.execute("SELECT front, back, topic, status FROM flashcards WHERE set_id = ? AND user_id = ? "
                                             "ORDER BY position", (item_id, uid))]
        if format == "csv":
            return _reply(s["title"], "flashcards", "csv", data=exporters.flashcards_csv(cards))
        return _reply(s["title"], "flashcards", format, text=exporters.flashcards_txt(s["title"], cards))
    if kind == "chat":
        doc = owned_document(db, uid, item_id)
        rows = db.execute("SELECT role, content, sources FROM chat_messages WHERE user_id = ? AND document_id = ? ORDER BY id",
                          (uid, item_id)).fetchall()
        msgs = [{"role": m["role"], "content": m["content"], "sources": json.loads(m["sources"])} for m in rows]
        return _reply(doc["title"], "chat", format if format != "csv" else "txt", text=exporters.chat_txt(doc["title"], msgs))
    raise HTTPException(status_code=404, detail="Unknown export type.")
