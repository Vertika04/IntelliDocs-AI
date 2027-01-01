"""Text chunking helpers shared by summarisation, translation, RAG, quizzes and flashcards."""
from __future__ import annotations

import re

_SENTENCE_END = re.compile(r"(?<=[.!?।॥؟])\s+")


def non_latin_ratio(text: str) -> float:
    letters = [c for c in text[:5000] if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if ord(c) > 0x024F) / len(letters)


def scaled_chars(text: str, base: int) -> int:
    """Indic / Arabic scripts use many more tokens per character, so use smaller chunks for them."""
    return max(400, int(base * (0.4 if non_latin_ratio(text) > 0.3 else 1.0)))


def fit_chars(base: int, out_tokens: int = 500, tokens_per_char: float = 0.3) -> int:
    """Largest prompt text (in Latin-script characters) that still leaves room for the answer.

    Ollama silently cuts anything that does not fit in the context window (LLM_NUM_CTX), which
    produces half-finished or nonsense answers. With a small window we therefore shrink the input.
    """
    from backend.config import get_settings
    ctx = get_settings().llm_num_ctx
    return max(300, min(base, int((ctx - out_tokens - 250) / tokens_per_char)))


def translation_chunk_chars(source_non_latin: bool, target_non_latin: bool) -> int:
    """Chunk size for translation so that input + translated output fit in the context window.

    Indian scripts need about one token per character, Latin text about 0.3 - so English -> Hindi
    output is ~3x longer in tokens than its input. Small models also translate short pieces better.
    """
    from backend.config import get_settings
    ctx = get_settings().llm_num_ctx
    per_char = (1.0 if source_non_latin else 0.3) + (1.0 if target_non_latin else 0.33)
    return max(250, min(700, int((ctx - 350) / per_char)))


def _split_long(paragraph: str, max_chars: int) -> list[str]:
    pieces, cur = [], ""
    for sent in _SENTENCE_END.split(paragraph):
        while len(sent) > max_chars:  # one enormous "sentence": cut on word boundaries
            cut = sent.rfind(" ", 0, max_chars)
            cut = cut if cut > max_chars // 2 else max_chars
            if cur:
                pieces.append(cur)
                cur = ""
            pieces.append(sent[:cut].strip())
            sent = sent[cut:].strip()
        if not sent:
            continue
        if cur and len(cur) + 1 + len(sent) > max_chars:
            pieces.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        pieces.append(cur)
    return pieces


def split_text(text: str, max_chars: int = 3000) -> list[str]:
    """Split on paragraph boundaries, falling back to sentences, never exceeding max_chars."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces: list[str] = []
    for p in paragraphs:
        pieces.extend([p] if len(p) <= max_chars else _split_long(p, max_chars))
    chunks, cur = [], ""
    for piece in pieces:
        if not cur:
            cur = piece
        elif len(cur) + 2 + len(piece) <= max_chars:
            cur += "\n\n" + piece
        else:
            chunks.append(cur)
            cur = piece
    if cur:
        chunks.append(cur)
    return chunks


def chunk_segments(segments: list[dict], max_chars: int = 1000, ranges: bool = False) -> list[dict]:
    """Chunk labelled segments (pages, slides, transcript windows) keeping the source label.

    Returns [{"index", "text", "label"}]. With ranges=True a chunk spanning pages reads 'p.3 – p.4'.
    """
    out: list[dict] = []
    buf: list[str] = []
    size = 0
    first = last = ""

    def flush():
        nonlocal buf, size, first, last
        if buf:
            label = first if (not ranges or first == last) else f"{first} – {last}"
            out.append({"index": len(out), "text": "\n\n".join(buf), "label": label})
        buf, size, first, last = [], 0, "", ""

    for seg in segments:
        label = seg.get("label") or ""
        for part in split_text(seg.get("text", ""), max_chars):
            if buf and size + len(part) + 2 > max_chars:
                flush()
            if not buf:
                first = label
            last = label
            buf.append(part)
            size += len(part) + 2
    flush()
    return out


def evenly_spaced_batches(chunks: list[dict], n_batches: int, batch_chars: int) -> list[list[dict]]:
    """Pick `n_batches` windows of consecutive chunks spread evenly over the document."""
    if not chunks:
        return []
    avg = max(1, sum(len(c["text"]) for c in chunks) // len(chunks))
    per = max(1, min(len(chunks), batch_chars // avg))
    n_batches = max(1, n_batches)
    span = len(chunks) - per
    starts = [0] if n_batches == 1 or span <= 0 else [round(i * span / (n_batches - 1)) for i in range(n_batches)]
    return [chunks[s:s + per] for s in starts]
