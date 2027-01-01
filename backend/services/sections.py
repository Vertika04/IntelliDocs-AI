"""Detect chapters / sections so 'section-wise' summaries work for PDFs, DOCX, web pages and slides."""
from __future__ import annotations

import re

HEADING_RE = re.compile(
    r"^(?:#{1,3}\s+\S.*"
    r"|(?:chapter|unit|module|section|part|lesson)\s+(?:\d+|[IVXLC]+)\b.{0,80}"
    r"|\d{1,2}(?:\.\d{1,2}){0,2}\.?\s+[A-Z][^.!?:;]{2,80})$",
    re.I,
)
MAX_SECTIONS = 30


def _clean_title(line: str) -> str:
    return re.sub(r"^#{1,3}\s+", "", line).strip()[:100]


def split_sections(segments: list[dict], group_chars: int = 6000) -> list[dict]:
    """Return [{"title", "text"}]. Uses headings when found, otherwise groups consecutive pages."""
    sections: list[dict] = []
    cur_title, cur_lines = None, []

    def flush():
        nonlocal cur_title, cur_lines
        body = "\n".join(cur_lines).strip()
        if body:
            sections.append({"title": cur_title or "Introduction", "text": body})
        cur_title, cur_lines = None, []

    for seg in segments:
        for line in seg.get("text", "").splitlines():
            stripped = line.strip()
            if stripped and len(stripped) <= 120 and HEADING_RE.match(stripped):
                flush()
                cur_title = _clean_title(stripped)
            else:
                cur_lines.append(line)
    flush()

    # merge tiny sections into their predecessor
    merged: list[dict] = []
    for sec in sections:
        if merged and len(sec["text"]) < 300:
            merged[-1]["text"] += f"\n\n{sec['title']}\n{sec['text']}"
        else:
            merged.append(sec)
    sections = merged

    if len(sections) < 2:  # no usable headings: group consecutive segments by size
        sections, buf, size, first, last = [], [], 0, "", ""
        for seg in segments:
            if buf and size + len(seg["text"]) > group_chars:
                sections.append({"title": first if first == last else f"{first} – {last}", "text": "\n\n".join(buf)})
                buf, size, first = [], 0, ""
            if not buf:
                first = seg.get("label") or "Part"
            last = seg.get("label") or first
            buf.append(seg["text"])
            size += len(seg["text"])
        if buf:
            sections.append({"title": first if first == last else f"{first} – {last}", "text": "\n\n".join(buf)})

    while len(sections) > MAX_SECTIONS:  # combine neighbours to keep the number of model calls bounded
        sections = [
            {"title": f"{sections[i]['title']} / {sections[i + 1]['title']}" if i + 1 < len(sections) else sections[i]["title"],
             "text": sections[i]["text"] + ("\n\n" + sections[i + 1]["text"] if i + 1 < len(sections) else "")}
            for i in range(0, len(sections), 2)
        ]
    return sections
