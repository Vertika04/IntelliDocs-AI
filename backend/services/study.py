"""Quiz and flashcard generation. Every item must quote evidence that is verified against the source text."""
from __future__ import annotations

import logging
import math
import random
import re

from backend.services import llm, rag, storage
from backend.services.chunking import chunk_segments, evenly_spaced_batches, fit_chars, scaled_chars
from backend.services.grading import normalize

log = logging.getLogger("intellidocs.study")

QUIZ_TYPES = ["mcq", "tf", "fill", "short", "mixed"]
DIFFICULTIES = {
    "easy": "Easy: direct recall of facts stated in the text.",
    "medium": "Medium: understanding - paraphrased questions that need comprehension of the text.",
    "hard": "Hard: application and inference - combine several facts from the text; distractors must be subtle.",
}
SYSTEM = ("You are an expert teacher who writes study material STRICTLY from the TEXT supplied. "
          "Never use outside knowledge and never invent facts. Reply with a single JSON object only.")
BATCH_CHARS = 5000


# ----------------------------------------------------------------------------- grounding
def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 2}


def grounded(evidence: str, context: str, threshold: float = 0.6) -> bool:
    """True if most meaningful words of the quoted evidence really occur in the source context."""
    ev = _words(evidence or "")
    if len(ev) < 2:
        return False
    return len(ev & _words(context)) / len(ev) >= threshold


def _clean(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


# ----------------------------------------------------------------------------- context selection
def _batches(user_id: int, doc, n_batches: int, topic: str) -> list[list[dict]]:
    if topic.strip():
        hits, _ = rag.retrieve(user_id, doc, topic.strip(), k=8)
        if not hits:
            raise llm.LLMError(f"Nothing in this document matches the topic '{topic}'. Try a different topic.")
        return [hits]
    segments = storage.load_segments(user_id, doc["folder"])
    sample = storage.full_text(segments[:3])
    batch_chars = fit_chars(BATCH_CHARS, out_tokens=900)  # leave room for the JSON answer inside the context window
    chunks = chunk_segments(segments, scaled_chars(sample, min(1500, batch_chars)), ranges=storage.use_ranges(doc["content_type"]))
    return evenly_spaced_batches(chunks, n_batches, scaled_chars(sample, batch_chars))


# ----------------------------------------------------------------------------- quiz
_SCHEMAS = {
    "mcq": ('multiple-choice questions, each with exactly 4 plausible options and exactly one correct option. '
            'Never use "all of the above". JSON: {"questions":[{"question":"...","options":["A","B","C","D"],'
            '"answer_index":0,"explanation":"...","evidence":"..."}]}'),
    "tf": ('true/false statements (about half true, half false; false ones must be a subtle change of a stated fact). '
           'JSON: {"questions":[{"question":"statement","answer":true,"explanation":"...","evidence":"..."}]}'),
    "fill": ('fill-in-the-blank sentences taken from the text, with the blank written as _____ and a 1-3 word answer. '
             'JSON: {"questions":[{"question":"sentence with _____","answer":"word","accepted":["synonym"],'
             '"explanation":"...","evidence":"..."}]}'),
    "short": ('short-answer questions answerable in 1-2 sentences, with a model answer. '
              'JSON: {"questions":[{"question":"...","answer":"model answer","explanation":"...","evidence":"..."}]}'),
}


def _quiz_prompt(qtype: str, count: int, difficulty: str, context: str, topic: str) -> list[dict]:
    focus = f" Focus on the topic: {topic}." if topic else ""
    user = (f"Write {count} {_SCHEMAS[qtype]}\n{DIFFICULTIES[difficulty]}{focus}\n"
            'Every item needs "evidence": an exact short quote (max 200 characters) copied from the TEXT that proves the answer, '
            'and a 1-2 sentence "explanation". Write in the same language as the TEXT.\n\nTEXT:\n' + context)
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def _parse_question(item: dict, qtype: str, context: str, rng: random.Random) -> dict | None:
    if not isinstance(item, dict):
        return None
    question, evidence = _clean(item.get("question")), _clean(item.get("evidence"))
    if len(question) < 8 or not grounded(evidence, context):
        return None
    base = {"type": qtype, "question": question, "explanation": _clean(item.get("explanation")), "evidence": evidence[:300]}
    if qtype == "mcq":
        options = [_clean(o) for o in item.get("options", []) if _clean(o)]
        if len(options) != 4 or len({normalize(o) for o in options}) != 4:
            return None
        raw = item.get("answer_index", item.get("answer"))
        try:
            idx = int(raw) if str(raw).strip().lstrip("-").isdigit() else "ABCD".index(str(raw).strip().upper()[:1])
        except ValueError:
            return None
        if not 0 <= idx < 4:
            return None
        correct = options[idx]
        rng.shuffle(options)
        return {**base, "options": options, "answer": options.index(correct)}
    if qtype == "tf":
        ans = item.get("answer")
        if isinstance(ans, str):
            ans = {"true": True, "false": False}.get(ans.strip().lower())
        if not isinstance(ans, bool):
            return None
        return {**base, "answer": ans}
    if qtype == "fill":
        answer = _clean(item.get("answer"))
        if not answer or "_" not in question or len(answer.split()) > 5:
            return None
        accepted = [_clean(a) for a in item.get("accepted", []) if _clean(a)][:4] if isinstance(item.get("accepted"), list) else []
        return {**base, "answer": answer, "accepted": accepted}
    answer = _clean(item.get("answer"))
    return {**base, "answer": answer} if len(answer) >= 3 else None


def _collect(qtype: str, count: int, difficulty: str, batches: list[list[dict]], topic: str, rng) -> tuple[list[dict], int]:
    got, seen, dropped = [], set(), 0
    attempts = 0
    while len(got) < count and attempts < len(batches) + 2:
        batch = batches[attempts % len(batches)]
        attempts += 1
        context = "\n\n".join(c["text"] for c in batch)
        need = min(count - len(got) + 1, 6)
        raw = llm.chat(_quiz_prompt(qtype, need, difficulty, context, topic), task="quiz", json_mode=True, temperature=0.4)
        data = llm.parse_json(raw)
        items = data.get("questions", []) if isinstance(data, dict) else data if isinstance(data, list) else []
        for item in items:
            q = _parse_question(item, qtype, context, rng)
            if q is None:
                dropped += 1
                continue
            key = normalize(q["question"])
            if key in seen:
                continue
            seen.add(key)
            got.append(q)
    return got[:count], dropped


def generate_quiz(user_id: int, doc, qtype: str, n: int, difficulty: str, topic: str = "") -> tuple[list[dict], list[str]]:
    if qtype not in QUIZ_TYPES or difficulty not in DIFFICULTIES:
        raise ValueError("Invalid quiz options.")
    rng = random.Random()
    plan = ([(t, n // 4 + (1 if i < n % 4 else 0)) for i, t in enumerate(["mcq", "tf", "fill", "short"])]
            if qtype == "mixed" else [(qtype, n)])
    batches = _batches(user_id, doc, max(1, math.ceil(n / 5)), topic)
    questions, dropped, warnings = [], 0, []
    for t, count in plan:
        if count <= 0:
            continue
        got, d = _collect(t, count, difficulty, batches, topic, rng)
        questions += got
        dropped += d
    if not questions:
        raise llm.LLMError("The AI model could not produce valid questions from this text. "
                           "Try again, choose fewer questions, or use a larger model.")
    for i, q in enumerate(questions, 1):
        q["id"] = f"q{i}"
    if len(questions) < n:
        warnings.append(f"Only {len(questions)} of {n} requested questions could be verified against the source text.")
    if dropped:
        warnings.append(f"{dropped} generated question(s) were discarded because they could not be matched to the source text.")
    return questions, warnings


def public_view(questions: list[dict]) -> list[dict]:
    """Questions as shown to the learner: no answers, explanations or evidence."""
    out = []
    for q in questions:
        item = {"id": q["id"], "type": q["type"], "question": q["question"]}
        if q["type"] == "mcq":
            item["options"] = q["options"]
        out.append(item)
    return out


# ----------------------------------------------------------------------------- flashcards
def _card_prompt(count: int, context: str, topic: str) -> list[dict]:
    focus = f" Focus on the topic: {topic}." if topic else ""
    user = (f"Create {count} flashcards from the TEXT. Mix: key terms with definitions, important concepts, formulae and facts.{focus} "
            '"front" is a question or term (max 150 characters); "back" is the answer or explanation (max 400 characters); '
            '"topic" is a 1-3 word subject label; "evidence" is an exact short quote from the TEXT that supports the card. '
            'Write in the same language as the TEXT. JSON: {"cards":[{"front":"...","back":"...","topic":"...","evidence":"..."}]}'
            "\n\nTEXT:\n" + context)
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def generate_flashcards(user_id: int, doc, count: int, topic: str = "") -> tuple[list[dict], list[str]]:
    batches = _batches(user_id, doc, max(1, math.ceil(count / 8)), topic)
    cards, seen, dropped, attempts = [], set(), 0, 0
    while len(cards) < count and attempts < len(batches) + 2:
        batch = batches[attempts % len(batches)]
        attempts += 1
        context = "\n\n".join(c["text"] for c in batch)
        raw = llm.chat(_card_prompt(min(count - len(cards) + 2, 10), context, topic), task="flashcards",
                       json_mode=True, temperature=0.3)
        data = llm.parse_json(raw)
        items = data.get("cards", []) if isinstance(data, dict) else data if isinstance(data, list) else []
        for item in items:
            if not isinstance(item, dict):
                dropped += 1
                continue
            front, back = _clean(item.get("front")), _clean(item.get("back"))
            if len(front) < 2 or len(back) < 2 or not grounded(_clean(item.get("evidence")), context, 0.5):
                dropped += 1
                continue
            key = normalize(front)
            if key in seen:
                continue
            seen.add(key)
            cards.append({"front": front[:300], "back": back[:800], "topic": _clean(item.get("topic"))[:40] or "General"})
    if not cards:
        raise llm.LLMError("The AI model could not produce valid flashcards from this text. Try again or use a larger model.")
    warnings = []
    if len(cards) < count:
        warnings.append(f"Only {min(len(cards), count)} of {count} requested flashcards could be verified against the source text.")
    return cards[:count], warnings
