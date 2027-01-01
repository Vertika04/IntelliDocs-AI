from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from backend.db import get_db, log_activity, utcnow
from backend.deps import current_user, owned_document
from backend.services import languages, llm, rag

router = APIRouter(prefix="/chat", tags=["chat"])

SYSTEM = ("You are IntelliDocs AI Assistant. Answer the user's question using ONLY the numbered CONTEXT excerpts "
          "from their document. Cite the excerpts you used like [1] or [2]. "
          "If the context does not contain the answer, say clearly that the document does not contain it - "
          "do not guess and do not use outside knowledge. Be concise and accurate.")


class ChatIn(BaseModel):
    document_id: int
    question: str = Field(min_length=1, max_length=2000)
    language: str = "en"


def _history(db, user_id: int, doc_id: int, limit: int = 200) -> list[dict]:
    rows = db.execute("SELECT id, role, content, sources, created_at FROM chat_messages "
                      "WHERE user_id = ? AND document_id = ? ORDER BY id DESC LIMIT ?", (user_id, doc_id, limit)).fetchall()
    return [{"id": r["id"], "role": r["role"], "content": r["content"], "sources": json.loads(r["sources"]),
             "created_at": r["created_at"]} for r in reversed(rows)]


@router.post("")
def ask(body: ChatIn, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    doc = owned_document(db, user["id"], body.document_id)
    history = _history(db, user["id"], doc["id"], 6)
    query = body.question
    if len(body.question.split()) < 6:  # short follow-ups ("and why?") need the previous question for retrieval
        prev = [m["content"] for m in history if m["role"] == "user"]
        if prev:
            query = prev[-1] + " " + body.question
    hits, mode = rag.retrieve(user["id"], doc, query, k=5)
    if hits:
        context = "\n\n".join(f"[{i}] ({h['label']}) {h['text']}" for i, h in enumerate(hits, 1))
    else:
        context = "(no relevant excerpt was found)"
    lang = languages.get(body.language) or languages.get("en")
    system = SYSTEM + (f" Write your answer in {lang.name} ({lang.native})." if lang.code != "en" else "")
    messages = [{"role": "system", "content": system}]
    messages += [{"role": m["role"], "content": m["content"]} for m in history[-4:]]
    messages.append({"role": "user", "content": f"CONTEXT:\n{context}\n\nQUESTION: {body.question}"})
    answer = llm.chat(messages, task="chat", temperature=0.2)
    sources = [{"n": i, "label": h["label"], "excerpt": rag.best_excerpt(h["text"], body.question), "score": h["score"]} for i, h in enumerate(hits, 1)]
    warning = ""
    if lang.tier != languages.SUPPORTED:
        warning = f"{lang.name} answers may be unreliable: {languages.TIER_TEXT[lang.tier]}"
    now = utcnow()
    db.execute("INSERT INTO chat_messages (user_id, document_id, role, content, sources, created_at) VALUES (?,?,?,?,?,?)",
               (user["id"], doc["id"], "user", body.question, "[]", now))
    db.execute("INSERT INTO chat_messages (user_id, document_id, role, content, sources, created_at) VALUES (?,?,?,?,?,?)",
               (user["id"], doc["id"], "assistant", answer, json.dumps(sources, ensure_ascii=False), now))
    log_activity(db, user["id"], "chat", f"Asked about: {doc['title'][:60]}", doc["id"])
    return {"answer": answer, "sources": sources, "retrieval": mode, "warning": warning}


@router.get("/{document_id}")
def history(document_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    owned_document(db, user["id"], document_id)
    return _history(db, user["id"], document_id)


@router.delete("/{document_id}")
def clear(document_id: int, user: dict = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
    owned_document(db, user["id"], document_id)
    db.execute("DELETE FROM chat_messages WHERE user_id = ? AND document_id = ?", (user["id"], document_id))
    return {"ok": True}
