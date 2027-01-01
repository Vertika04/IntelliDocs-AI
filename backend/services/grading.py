"""Deterministic quiz grading (no AI involved, so scores are reproducible and testable)."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

STOPWORDS = {"the", "a", "an", "of", "and", "or", "to", "in", "on", "is", "are", "was", "were", "it", "that",
             "this", "for", "with", "as", "by", "at", "be", "from", "its", "their", "which", "has", "have"}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text)).lower()
    text = re.sub(r"[^\w\s]", " ", text)
    words = [w for w in text.split() if w not in {"a", "an", "the"}]
    return " ".join(words)


def _keywords(text: str) -> set[str]:
    return {w for w in normalize(text).split() if w not in STOPWORDS and len(w) > 2}


def _as_bool(value) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "t", "yes", "false", "f", "no"}:
        return value.strip().lower() in {"true", "t", "yes"}
    return None


def grade_question(q: dict, given) -> dict:
    """Return {correct, approximate, correct_answer_text}."""
    kind = q["type"]
    approximate = False
    if kind == "mcq":
        try:
            correct = given is not None and int(given) == int(q["answer"])
        except (TypeError, ValueError):
            correct = False
        answer_text = q["options"][int(q["answer"])]
    elif kind == "tf":
        g = _as_bool(given)
        correct = g is not None and g == bool(q["answer"])
        answer_text = "True" if q["answer"] else "False"
    elif kind == "fill":
        g = normalize(given or "")
        accepted = [normalize(a) for a in [q["answer"], *q.get("accepted", [])]]
        correct = bool(g) and (g in accepted or any(SequenceMatcher(None, g, a).ratio() >= 0.85 for a in accepted))
        answer_text = q["answer"]
    elif kind == "short":
        key, got = _keywords(q["answer"]), _keywords(given or "")
        correct = bool(key) and len(key & got) / len(key) >= 0.5
        approximate = True  # keyword match only: the learner should compare with the model answer
        answer_text = q["answer"]
    else:
        raise ValueError(f"Unknown question type {kind}")
    return {"correct": bool(correct), "approximate": approximate, "correct_answer": answer_text}


def grade_quiz(questions: list[dict], answers: dict) -> dict:
    results, score = [], 0
    for q in questions:
        given = answers.get(q["id"])
        g = grade_question(q, given)
        score += int(g["correct"])
        shown = given
        if q["type"] == "mcq" and given is not None:
            try:
                shown = q["options"][int(given)]
            except (ValueError, IndexError, TypeError):
                shown = None
        results.append({"id": q["id"], "type": q["type"], "question": q["question"], "your_answer": shown,
                        "explanation": q.get("explanation", ""), "evidence": q.get("evidence", ""), **g})
    total = len(questions)
    return {"score": score, "total": total, "percentage": round(100 * score / total, 1) if total else 0.0,
            "results": results}
