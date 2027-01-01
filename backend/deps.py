"""Shared FastAPI dependencies: authentication and ownership checks."""
from __future__ import annotations

import sqlite3

from fastapi import Depends, Header, HTTPException

from backend.db import get_db, utcnow
from backend.security import hash_token


def current_user(authorization: str | None = Header(default=None),
                 db: sqlite3.Connection = Depends(get_db)) -> dict:
    """Resolve `Authorization: Bearer <token>` to a user, or raise 401."""
    unauthorized = HTTPException(status_code=401, detail="Please log in to continue.",
                                 headers={"WWW-Authenticate": "Bearer"})
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized
    token = authorization[7:].strip()
    if not token:
        raise unauthorized
    row = db.execute(
        "SELECT u.id, u.name, u.email, u.created_at, s.expires_at FROM sessions s "
        "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
        (hash_token(token),),
    ).fetchone()
    if row is None or row["expires_at"] < utcnow():
        raise unauthorized
    return {"id": row["id"], "name": row["name"], "email": row["email"],
            "created_at": row["created_at"]}


def owned_document(db: sqlite3.Connection, user_id: int, document_id: int) -> sqlite3.Row:
    """Return the document only if it belongs to the user; otherwise 404 (never reveal existence)."""
    row = db.execute("SELECT * FROM documents WHERE id = ? AND user_id = ?",
                     (document_id, user_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return row
