from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from backend import security
from backend.config import get_settings
from backend.db import get_db, log_activity, utcnow
from backend.deps import current_user

router = APIRouter(prefix="/auth", tags=["auth"])


class SignupIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)
    confirm_password: str = Field(max_length=256)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=256)


@router.post("/signup", status_code=201)
def signup(body: SignupIn, db: sqlite3.Connection = Depends(get_db)):
    name, email = body.name.strip(), body.email.strip().lower()
    errors: list[str] = []
    if len(name) < 2:
        errors.append("Please enter your full name.")
    if not security.validate_email(email):
        errors.append("Please enter a valid email address.")
    errors += security.validate_password(body.password)
    if body.password != body.confirm_password:
        errors.append("Passwords do not match.")
    if errors:
        raise HTTPException(status_code=422, detail=" ".join(errors))
    if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        raise HTTPException(status_code=409, detail="An account with this email already exists. Please log in.")
    try:
        cur = db.execute(
            "INSERT INTO users (name, email, password_hash, created_at) VALUES (?,?,?,?)",
            (name, email, security.hash_password(body.password), utcnow()),
        )
    except sqlite3.IntegrityError:  # race between the check and the insert
        raise HTTPException(status_code=409, detail="An account with this email already exists. Please log in.")
    return {"id": cur.lastrowid, "name": name, "email": email}


@router.post("/login")
def login(body: LoginIn, db: sqlite3.Connection = Depends(get_db)):
    email = body.email.strip().lower()
    if security.throttle.is_locked(email):
        raise HTTPException(status_code=429, detail="Too many failed attempts. Please wait 10 minutes and try again.")
    row = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    stored = row["password_hash"] if row else security.DUMMY_HASH
    ok = security.verify_password(body.password, stored)
    if not row or not ok:
        security.throttle.record_failure(email)
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    security.throttle.reset(email)
    token = security.new_session_token()
    expires = datetime.now(timezone.utc) + timedelta(days=get_settings().session_days)
    db.execute("DELETE FROM sessions WHERE expires_at < ?", (utcnow(),))
    db.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
        (security.hash_token(token), row["id"], utcnow(), expires.strftime("%Y-%m-%dT%H:%M:%SZ")),
    )
    log_activity(db, row["id"], "login", "Logged in")
    return {"token": token, "user": {"id": row["id"], "name": row["name"], "email": row["email"]}}


@router.post("/logout")
def logout(authorization: str | None = Header(default=None), user: dict = Depends(current_user),
           db: sqlite3.Connection = Depends(get_db)):
    token = (authorization or "")[7:].strip()
    db.execute("DELETE FROM sessions WHERE token_hash = ?", (security.hash_token(token),))
    return {"ok": True}


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return user
