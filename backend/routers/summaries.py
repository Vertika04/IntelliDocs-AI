from __future__ import annotations

import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from backend.db import get_db, log_activity, utcnow
from backend.deps import current_user, owned_document
from backend.services import storage, summarizer

router = APIRouter(prefix="/summaries", tags=["summaries"])

Mode = Literal["short", "medium", "detailed", "bullets", "sections", "definitions", "takeaways", "terms", "topics"]


class SummaryIn(BaseModel):
    document_id: int
    mode: Mode = "medium"
    regenerate: bool = False


def _out(row, doc_title: str = "") -> dict:
    d = dict(row)
    d.pop("user_id", None)
    d["document_title"] = doc_title or d.get("document_title", "")
    return d


@router.get("/modes")
def modes():
    return summarizer.MODES


@router.post("")
def create_summary(body: SummaryIn, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    doc = owned_document(db, user["id"], body.document_id)
    if not body.regenerate:
        existing = db.execute("SELECT * FROM summaries WHERE user_id=? AND document_id=? AND mode=? ORDER BY id DESC LIMIT 1",
                              (user["id"], doc["id"], body.mode)).fetchone()
        if existing:
            return {**_out(existing, doc["title"]), "cached": True}
    segments = storage.load_segments(user["id"], doc["folder"])
    content = summarizer.summarize(segments, body.mode, doc["title"])
    cur = db.execute("INSERT INTO summaries (user_id, document_id, mode, content, created_at) VALUES (?,?,?,?,?)",
                     (user["id"], doc["id"], body.mode, content, utcnow()))
    log_activity(db, user["id"], "summary", f"{body.mode.capitalize()} summary: {doc['title'][:70]}", doc["id"])
    row = db.execute("SELECT * FROM summaries WHERE id = ?", (cur.lastrowid,)).fetchone()
    return {**_out(row, doc["title"]), "cached": False}


@router.get("")
def list_summaries(document_id: int | None = Query(default=None), user: dict = Depends(current_user),
                   db: sqlite3.Connection = Depends(get_db)):
    sql = ("SELECT s.*, d.title AS document_title FROM summaries s JOIN documents d ON d.id = s.document_id "
           "WHERE s.user_id = ?")
    params: list = [user["id"]]
    if document_id is not None:
        sql += " AND s.document_id = ?"
        params.append(document_id)
    sql += " ORDER BY s.id DESC LIMIT 200"
    return [_out(r) for r in db.execute(sql, params).fetchall()]


@router.get("/{summary_id}")
def get_summary(summary_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    row = db.execute("SELECT s.*, d.title AS document_title FROM summaries s JOIN documents d ON d.id = s.document_id "
                     "WHERE s.id = ? AND s.user_id = ?", (summary_id, user["id"])).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Summary not found.")
    return _out(row)


@router.delete("/{summary_id}")
def delete_summary(summary_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    cur = db.execute("DELETE FROM summaries WHERE id = ? AND user_id = ?", (summary_id, user["id"]))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Summary not found.")
    return {"ok": True}
