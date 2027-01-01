"""Map-reduce summarisation that works for short notes and book-length documents."""
from __future__ import annotations

import logging

from backend.services import llm
from backend.services.chunking import fit_chars, scaled_chars, split_text
from backend.services.sections import split_sections
from backend.services.storage import full_text

MODES = ["short", "medium", "detailed", "bullets", "sections", "definitions", "takeaways", "terms", "topics"]

MODE_INSTRUCTIONS = {
    "short": "Write a short summary of 3-4 sentences.",
    "medium": "Write a medium-length summary of 2-3 paragraphs (roughly 150-250 words).",
    "detailed": "Write a detailed, well-structured summary with short Markdown headings and paragraphs "
                "covering every major point, argument and example.",
    "bullets": "Write a bullet-point summary of 8-12 concise bullets. Each bullet must be a complete fact.",
    "definitions": "List the important definitions that appear in the text, one per line as "
                   "'**Term** - definition'. Include only definitions actually stated in the text. "
                   "If there are none, say: No explicit definitions found.",
    "takeaways": "List 5-8 key takeaways as a numbered list.",
    "terms": "List the important terms and keywords with a one-line explanation each, based only on the text.",
    "topics": "Outline the main topics and their subtopics as a nested Markdown bullet list.",
}

SYSTEM = ("You are IntelliDocs AI, a careful study assistant. Use ONLY the text provided. "
          "Never invent facts, numbers, names or quotes; if something is not in the text, leave it out. "
          "Write in the same language as the text. Output Markdown only, with no preamble or closing remarks.")

MAP_INSTRUCTION = ("Extract the key facts, definitions, important terms, topics and conclusions from this part of a "
                   "document as concise bullet notes. Keep names, numbers and formulas exactly. Use only the text.")

log = logging.getLogger("intellidocs.summary")

SINGLE_PASS_CHARS = 6000
NOTE_BUDGET_CHARS = 8000
MAX_MAP_CALLS = 12  # each call can take a minute or more on a laptop CPU, so keep long documents bounded


def _final_chars(text: str) -> int:
    """How much text one final summary call may read (shrinks automatically for a small LLM_NUM_CTX)."""
    return scaled_chars(text, fit_chars(SINGLE_PASS_CHARS, out_tokens=700))


def _note_chars(text: str) -> int:
    return scaled_chars(text, fit_chars(NOTE_BUDGET_CHARS, out_tokens=700))


def _ask(instruction: str, text: str, temperature: float = 0.2, max_tokens: int = 700) -> str:
    out = llm.chat(
        [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"{instruction}\n\nTEXT:\n{text}"}],
        task="summary", temperature=temperature, max_tokens=max_tokens)
    if not out:
        raise llm.LLMError("The AI model returned an empty answer. Please try again.")
    return out


def _condense_notes(text: str) -> str:
    """Reduce step: recursively shrink notes until they fit one model call."""
    for _ in range(4):
        if len(text) <= _note_chars(text):
            return text
        parts = split_text(text, scaled_chars(text, fit_chars(6000, out_tokens=500)))
        log.info("Condensing notes (%d parts)...", len(parts))
        text = "\n\n".join(_ask("Condense these notes. Keep every distinct fact, definition, term and number.", p, max_tokens=500)
                           for p in parts)
    return text[: _note_chars(text) * 2]


def _notes_for(text: str) -> str:
    chunk = scaled_chars(text, fit_chars(3500, out_tokens=500))
    chunks = split_text(text, chunk)
    if len(chunks) > MAX_MAP_CALLS:  # very long document: use bigger chunks to bound the number of calls
        chunks = split_text(text, max(chunk, len(text) // MAX_MAP_CALLS + 1))
    notes = []
    for n, c in enumerate(chunks, 1):
        log.info("Reading part %d of %d of the document - the first part is slowest while the model loads...", n, len(chunks))
        notes.append(_ask(MAP_INSTRUCTION, c, max_tokens=500))
    return _condense_notes("\n\n".join(notes))


def summarize(segments: list[dict], mode: str, title: str = "") -> str:
    if mode not in MODES:
        raise ValueError(f"Unknown summary mode: {mode}")
    text = full_text(segments)
    if not text.strip():
        raise llm.LLMError("There is no text to summarise.")
    if mode == "sections":
        return _section_summary(segments)
    instruction = MODE_INSTRUCTIONS[mode]
    source = text if len(text) <= _final_chars(text) else _notes_for(text)
    log.info("Writing the final '%s' summary...", mode)
    return _ask(instruction, source, max_tokens=1000 if mode == "detailed" else 700)


def _section_summary(segments: list[dict]) -> str:
    sections = split_sections(segments)
    parts = []
    for sec in sections:
        body = sec["text"]
        if len(body) > _final_chars(body):
            body = _notes_for(body)
        summary = _ask("Summarise this section in 2-4 sentences.", body, max_tokens=300)
        parts.append(f"### {sec['title']}\n{summary}")
    return "\n\n".join(parts)
