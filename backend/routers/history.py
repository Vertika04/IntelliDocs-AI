from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends

from backend.db import get_db
from backend.deps import current_user

router = APIRouter(tags=["history"])


@router.get("/history")
def history(user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    uid = user["id"]
    rows = lambda sql, *p: [dict(r) for r in db.execute(sql, (uid, *p)).fetchall()]  # noqa: E731
    return {
        "summaries": rows("SELECT s.id, s.mode, s.created_at, s.document_id, d.title AS document_title, "
                          "substr(s.content, 1, 240) AS preview FROM summaries s JOIN documents d ON d.id = s.document_id "
                          "WHERE s.user_id = ? ORDER BY s.id DESC LIMIT 100"),
        "translations": rows("SELECT t.id, t.source_lang, t.target_lang, t.source_kind, t.created_at, t.document_id, "
                             "d.title AS document_title, substr(t.content, 1, 240) AS preview FROM translations t "
                             "LEFT JOIN documents d ON d.id = t.document_id WHERE t.user_id = ? ORDER BY t.id DESC LIMIT 100"),
        "chats": rows("SELECT m.document_id, d.title AS document_title, COUNT(*) AS messages, MAX(m.created_at) AS last_at "
                      "FROM chat_messages m JOIN documents d ON d.id = m.document_id WHERE m.user_id = ? "
                      "GROUP BY m.document_id ORDER BY MAX(m.id) DESC LIMIT 100"),
        "quiz_attempts": rows("SELECT a.id, a.quiz_id, a.score, a.total, a.percentage, a.created_at, q.title AS quiz_title "
                              "FROM quiz_attempts a JOIN quizzes q ON q.id = a.quiz_id WHERE a.user_id = ? "
                              "ORDER BY a.id DESC LIMIT 100"),
        "flashcard_sets": rows("SELECT f.id, f.title, f.created_at, f.document_id, "
                               "(SELECT COUNT(*) FROM flashcards c WHERE c.set_id = f.id) AS n_cards, "
                               "(SELECT COUNT(*) FROM flashcards c WHERE c.set_id = f.id AND c.status = 'known') AS known "
                               "FROM flashcard_sets f WHERE f.user_id = ? ORDER BY f.id DESC LIMIT 100"),
    }


@router.get("/stats")
def stats(user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    uid = user["id"]

    def count(sql: str) -> int:
        return db.execute(sql, (uid,)).fetchone()[0]

    recent_docs = [dict(r) for r in db.execute(
        "SELECT id, title, source_type, content_type, created_at, char_count FROM documents WHERE user_id = ? "
        "ORDER BY id DESC LIMIT 6", (uid,))]
    activity = [dict(r) for r in db.execute(
        "SELECT kind, detail, document_id, created_at FROM activity WHERE user_id = ? AND kind != 'login' "
        "ORDER BY id DESC LIMIT 10", (uid,))]
    return {
        "documents": count("SELECT COUNT(*) FROM documents WHERE user_id = ?"),
        "summaries": count("SELECT COUNT(*) FROM summaries WHERE user_id = ?"),
        "quizzes": count("SELECT COUNT(*) FROM quizzes WHERE user_id = ?"),
        "flashcard_sets": count("SELECT COUNT(*) FROM flashcard_sets WHERE user_id = ?"),
        "flashcards": count("SELECT COUNT(*) FROM flashcards WHERE user_id = ?"),
        "translations": count("SELECT COUNT(*) FROM translations WHERE user_id = ?"),
        "recent_documents": recent_docs,
        "recent_activity": activity,
    }
