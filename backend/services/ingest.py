"""Turn an Extracted object into a stored document (DB row + files on disk)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from backend.config import get_settings
from backend.db import log_activity, utcnow
from backend.services import languages, storage
from backend.services.ingestion.common import Extracted


def create_document(db: sqlite3.Connection, user_id: int, extracted: Extracted, *, source_type: str,
                    source_ref: str, original: bytes | None = None, ext: str = "") -> dict:
    limit = get_settings().max_text_chars
    segments, used, notes = [], 0, list(extracted.notes)
    for seg in extracted.segments:
        if used + len(seg["text"]) > limit:
            remaining = limit - used
            if remaining > 200:
                segments.append({"label": seg["label"], "text": seg["text"][:remaining]})
            notes.append(f"The document is very long; only the first {limit:,} characters were kept.")
            break
        segments.append(seg)
        used += len(seg["text"])
    char_count = sum(len(s["text"]) for s in segments)
    sample = "\n".join(s["text"] for s in segments[:5])
    lang_code, _ = languages.detect_language(sample)

    folder = storage.new_folder_name()
    storage.save_segments(user_id, folder, segments)
    if original is not None:
        storage.save_original(user_id, folder, original, ext)
    cur = db.execute(
        "INSERT INTO documents (user_id, title, source_type, source_ref, content_type, status, char_count,"
        " page_count, language, ocr_used, notes, folder, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (user_id, extracted.title[:200], source_type, source_ref[:500], extracted.content_type, "ready",
         char_count, extracted.page_count, lang_code, int(extracted.ocr_used), " ".join(notes), folder, utcnow()),
    )
    doc_id = cur.lastrowid
    log_activity(db, user_id, "document", f"Added {source_type}: {extracted.title[:80]}", doc_id)
    row = db.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    return dict(row)


def display_title(filename: str) -> str:
    return Path(filename).stem[:150] or "Untitled"
