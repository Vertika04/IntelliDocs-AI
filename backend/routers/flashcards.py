from __future__ import annotations

import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.db import get_db, log_activity, transaction, utcnow
from backend.deps import current_user, owned_document
from backend.services import study

router = APIRouter(prefix="/flashcards", tags=["flashcards"])


class GenerateIn(BaseModel):
    document_id: int
    count: int = Field(default=10, ge=1, le=40)
    topic: str = Field(default="", max_length=120)


class StatusIn(BaseModel):
    status: Literal["new", "known", "revise"]


def _set_meta(db, r) -> dict:
    counts = {row["status"]: row["n"] for row in db.execute(
        "SELECT status, COUNT(*) AS n FROM flashcards WHERE set_id = ? GROUP BY status", (r["id"],))}
    return {"id": r["id"], "document_id": r["document_id"], "title": r["title"], "topic": r["topic"],
            "created_at": r["created_at"], "n_cards": sum(counts.values()), "known": counts.get("known", 0),
            "revise": counts.get("revise", 0), "new": counts.get("new", 0)}


def _owned_set(db, user_id: int, set_id: int):
    r = db.execute("SELECT * FROM flashcard_sets WHERE id = ? AND user_id = ?", (set_id, user_id)).fetchone()
    if r is None:
        raise HTTPException(status_code=404, detail="Flashcard set not found.")
    return r


def _cards(db, user_id: int, set_id: int) -> list[dict]:
    rows = db.execute("SELECT id, front, back, topic, status FROM flashcards WHERE set_id = ? AND user_id = ? "
                      "ORDER BY position", (set_id, user_id)).fetchall()
    return [dict(r) for r in rows]


@router.post("/generate", status_code=201)
def generate(body: GenerateIn, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    doc = owned_document(db, user["id"], body.document_id)
    cards, warnings = study.generate_flashcards(user["id"], doc, body.count, body.topic)
    title = f"{doc['title'][:70]}" + (f" - {body.topic.strip()}" if body.topic.strip() else "")
    with transaction(db):
        cur = db.execute("INSERT INTO flashcard_sets (user_id, document_id, title, topic, created_at) VALUES (?,?,?,?,?)",
                         (user["id"], doc["id"], title, body.topic.strip(), utcnow()))
        set_id = cur.lastrowid
        db.executemany("INSERT INTO flashcards (set_id, user_id, front, back, topic, status, position) VALUES (?,?,?,?,?,?,?)",
                       [(set_id, user["id"], c["front"], c["back"], c["topic"], "new", i) for i, c in enumerate(cards)])
    log_activity(db, user["id"], "flashcards", f"Created {len(cards)} flashcards: {doc['title'][:60]}", doc["id"])
    r = _owned_set(db, user["id"], set_id)
    return {**_set_meta(db, r), "cards": _cards(db, user["id"], set_id), "warnings": warnings}


@router.get("/sets")
def list_sets(document_id: int | None = Query(default=None), user: dict = Depends(current_user),
              db: sqlite3.Connection = Depends(get_db)):
    sql = "SELECT * FROM flashcard_sets WHERE user_id = ?"
    params: list = [user["id"]]
    if document_id is not None:
        sql += " AND document_id = ?"
        params.append(document_id)
    return [_set_meta(db, r) for r in db.execute(sql + " ORDER BY id DESC LIMIT 200", params).fetchall()]


@router.get("/sets/{set_id}")
def get_set(set_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    r = _owned_set(db, user["id"], set_id)
    return {**_set_meta(db, r), "cards": _cards(db, user["id"], set_id)}


@router.patch("/cards/{card_id}")
def set_status(card_id: int, body: StatusIn, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    cur = db.execute("UPDATE flashcards SET status = ? WHERE id = ? AND user_id = ?", (body.status, card_id, user["id"]))
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Flashcard not found.")
    return {"ok": True, "status": body.status}


@router.delete("/sets/{set_id}")
def delete_set(set_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    _owned_set(db, user["id"], set_id)
    db.execute("DELETE FROM flashcard_sets WHERE id = ? AND user_id = ?", (set_id, user["id"]))
    return {"ok": True}
