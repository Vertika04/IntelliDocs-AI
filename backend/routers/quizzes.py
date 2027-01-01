from __future__ import annotations

import json
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.db import get_db, log_activity, utcnow
from backend.deps import current_user, owned_document
from backend.services import grading, study

router = APIRouter(prefix="/quizzes", tags=["quizzes"])


class QuizIn(BaseModel):
    document_id: int
    qtype: Literal["mcq", "tf", "fill", "short", "mixed"] = "mcq"
    count: int = Field(default=5, ge=1, le=20)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    topic: str = Field(default="", max_length=120)


class SubmitIn(BaseModel):
    answers: dict[str, int | str | bool | None] = Field(default_factory=dict)


def _meta(r) -> dict:
    return {"id": r["id"], "document_id": r["document_id"], "title": r["title"], "qtype": r["qtype"],
            "difficulty": r["difficulty"], "topic": r["topic"], "created_at": r["created_at"],
            "n_questions": len(json.loads(r["questions_json"]))}


def _owned_quiz(db, user_id: int, quiz_id: int):
    r = db.execute("SELECT * FROM quizzes WHERE id = ? AND user_id = ?", (quiz_id, user_id)).fetchone()
    if r is None:
        raise HTTPException(status_code=404, detail="Quiz not found.")
    return r


@router.post("", status_code=201)
def create(body: QuizIn, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    doc = owned_document(db, user["id"], body.document_id)
    questions, warnings = study.generate_quiz(user["id"], doc, body.qtype, body.count, body.difficulty, body.topic)
    title = f"{doc['title'][:60]} - {body.qtype.upper()} ({body.difficulty})"
    cur = db.execute("INSERT INTO quizzes (user_id, document_id, title, qtype, difficulty, topic, questions_json, created_at)"
                     " VALUES (?,?,?,?,?,?,?,?)",
                     (user["id"], doc["id"], title, body.qtype, body.difficulty, body.topic.strip(),
                      json.dumps(questions, ensure_ascii=False), utcnow()))
    log_activity(db, user["id"], "quiz", f"Created quiz: {title[:80]}", doc["id"])
    row = _owned_quiz(db, user["id"], cur.lastrowid)
    return {**_meta(row), "questions": study.public_view(questions), "warnings": warnings}


@router.get("")
def list_quizzes(document_id: int | None = Query(default=None), user: dict = Depends(current_user),
                 db: sqlite3.Connection = Depends(get_db)):
    sql = "SELECT * FROM quizzes WHERE user_id = ?"
    params: list = [user["id"]]
    if document_id is not None:
        sql += " AND document_id = ?"
        params.append(document_id)
    return [_meta(r) for r in db.execute(sql + " ORDER BY id DESC LIMIT 200", params).fetchall()]


@router.get("/attempts")
def list_attempts(user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute("SELECT a.id, a.quiz_id, a.score, a.total, a.percentage, a.created_at, q.title AS quiz_title "
                      "FROM quiz_attempts a JOIN quizzes q ON q.id = a.quiz_id WHERE a.user_id = ? "
                      "ORDER BY a.id DESC LIMIT 200", (user["id"],)).fetchall()
    return [dict(r) for r in rows]


@router.get("/attempts/{attempt_id}")
def get_attempt(attempt_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    r = db.execute("SELECT a.*, q.title AS quiz_title FROM quiz_attempts a JOIN quizzes q ON q.id = a.quiz_id "
                   "WHERE a.id = ? AND a.user_id = ?", (attempt_id, user["id"])).fetchone()
    if r is None:
        raise HTTPException(status_code=404, detail="Attempt not found.")
    return {"id": r["id"], "quiz_id": r["quiz_id"], "quiz_title": r["quiz_title"], "score": r["score"],
            "total": r["total"], "percentage": r["percentage"], "created_at": r["created_at"],
            "results": json.loads(r["results_json"])}


@router.get("/{quiz_id}")
def get_quiz(quiz_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    r = _owned_quiz(db, user["id"], quiz_id)
    return {**_meta(r), "questions": study.public_view(json.loads(r["questions_json"]))}


@router.post("/{quiz_id}/submit")
def submit(quiz_id: int, body: SubmitIn, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    r = _owned_quiz(db, user["id"], quiz_id)
    graded = grading.grade_quiz(json.loads(r["questions_json"]), body.answers)
    cur = db.execute("INSERT INTO quiz_attempts (user_id, quiz_id, answers_json, results_json, score, total, percentage, created_at)"
                     " VALUES (?,?,?,?,?,?,?,?)",
                     (user["id"], quiz_id, json.dumps(body.answers, ensure_ascii=False),
                      json.dumps(graded["results"], ensure_ascii=False), graded["score"], graded["total"],
                      graded["percentage"], utcnow()))
    log_activity(db, user["id"], "quiz_attempt", f"Scored {graded['score']}/{graded['total']} on {r['title'][:60]}", r["document_id"])
    return {"attempt_id": cur.lastrowid, **graded}


@router.get("/{quiz_id}/attempts")
def quiz_attempts(quiz_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    _owned_quiz(db, user["id"], quiz_id)
    rows = db.execute("SELECT id, score, total, percentage, created_at FROM quiz_attempts "
                      "WHERE quiz_id = ? AND user_id = ? ORDER BY id DESC", (quiz_id, user["id"])).fetchall()
    return [dict(r) for r in rows]


@router.delete("/{quiz_id}")
def delete_quiz(quiz_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    _owned_quiz(db, user["id"], quiz_id)
    db.execute("DELETE FROM quizzes WHERE id = ? AND user_id = ?", (quiz_id, user["id"]))
    return {"ok": True}
