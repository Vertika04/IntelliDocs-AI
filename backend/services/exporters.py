"""Build downloadable TXT / CSV / PDF files. All text is UTF-8 so Indian-language text survives.

PDF needs a Unicode font that contains the glyphs of the text. Latin text works with common system fonts;
Indian scripts need a Noto font placed in assets/fonts/ (see README → Fonts). If no suitable font exists
the API reports a clear message and TXT remains available.
"""
from __future__ import annotations

import csv
import glob
import io
import logging
import os
import re
from functools import lru_cache
from pathlib import Path

from backend.config import ROOT_DIR, get_settings

log = logging.getLogger("intellidocs.export")


class PdfUnavailable(Exception):
    pass


# ----------------------------------------------------------------------------- text builders
def header(title: str, lines: list[str] | None = None) -> str:
    out = [title, "=" * min(len(title), 70)]
    out += lines or []
    return "\n".join(out) + "\n\n"


def quiz_txt(title: str, questions: list[dict], include_answers: bool = True) -> str:
    out = [header(f"Quiz: {title}")]
    for i, q in enumerate(questions, 1):
        out.append(f"{i}. {q['question']}")
        if q["type"] == "mcq":
            for j, opt in enumerate(q["options"]):
                out.append(f"   {'ABCD'[j]}) {opt}")
        elif q["type"] == "tf":
            out.append("   (True / False)")
        if include_answers:
            ans = q["options"][q["answer"]] if q["type"] == "mcq" else ("True" if q["answer"] is True else "False") if q["type"] == "tf" else q["answer"]
            out.append(f"   Answer: {ans}")
            if q.get("explanation"):
                out.append(f"   Explanation: {q['explanation']}")
        out.append("")
    return "\n".join(out)


def flashcards_txt(title: str, cards: list[dict]) -> str:
    out = [header(f"Flashcards: {title}")]
    for i, c in enumerate(cards, 1):
        out += [f"{i}. FRONT: {c['front']}", f"   BACK:  {c['back']}", f"   Topic: {c['topic']}   Status: {c['status']}", ""]
    return "\n".join(out)


def flashcards_csv(cards: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["front", "back", "topic", "status"])
    for c in cards:
        w.writerow([_csv_safe(c["front"]), _csv_safe(c["back"]), _csv_safe(c["topic"]), c["status"]])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")  # BOM so Excel opens Indian-language text correctly


def _csv_safe(value: str) -> str:
    """Neutralise spreadsheet formula injection."""
    return "'" + value if value[:1] in "=+-@\t\r" else value


def chat_txt(title: str, messages: list[dict]) -> str:
    out = [header(f"Chat about: {title}")]
    for m in messages:
        who = "You" if m["role"] == "user" else "IntelliDocs AI"
        out.append(f"{who}: {m['content']}")
        for s in m.get("sources", []):
            out.append(f"   [source: {s.get('label', '')}] {s.get('excerpt', '')[:160]}")
        out.append("")
    return "\n".join(out)


def to_bytes(text: str) -> bytes:
    return text.encode("utf-8")


# ----------------------------------------------------------------------------- PDF
def _font_candidates() -> list[str]:
    paths: list[str] = []
    configured = get_settings().pdf_font_path
    if configured:
        paths.append(configured)
    paths += sorted(glob.glob(str(ROOT_DIR / "assets" / "fonts" / "*.ttf")) + glob.glob(str(ROOT_DIR / "assets" / "fonts" / "*.otf")))
    windir = os.environ.get("WINDIR", r"C:\Windows")
    paths += [os.path.join(windir, "Fonts", n) for n in ("Nirmala.ttf", "arial.ttf", "segoeui.ttf", "calibri.ttf")]
    paths += ["/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf",
              "/System/Library/Fonts/Supplemental/Arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf",
              "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"]
    return [p for p in paths if p and os.path.isfile(p)]


@lru_cache(maxsize=32)
def _cmap(path: str) -> frozenset:
    from fontTools.ttLib import TTFont
    font = TTFont(path, fontNumber=0, lazy=True)
    return frozenset(font.getBestCmap().keys())


def _needed(text: str) -> set[int]:
    return {ord(c) for c in text if not c.isspace() and ord(c) >= 32}


def _pick_fonts(text: str) -> list[str]:
    """Primary font covering the most characters, plus fallbacks to cover the rest."""
    need = _needed(text)
    cands = []
    for p in _font_candidates():
        try:
            cands.append((p, _cmap(p)))
        except Exception:  # noqa: BLE001 - unreadable / collection font
            continue
    if not cands:
        raise PdfUnavailable("No usable font was found for PDF export. Use TXT, or see README → Fonts.")
    cands.sort(key=lambda c: -len(need & c[1]))
    chosen, missing = [cands[0][0]], need - cands[0][1]
    for p, cm in cands[1:]:
        if not missing:
            break
        if missing & cm:
            chosen.append(p)
            missing -= cm
    if missing:
        sample = "".join(chr(c) for c in sorted(missing)[:8])
        raise PdfUnavailable("PDF export needs a font that contains these characters "
                             f"(e.g. {sample!r}). Add a Noto font for this script to assets/fonts/ (see README → Fonts) "
                             "or download the TXT version instead.")
    return chosen


def text_to_pdf(title: str, body: str) -> bytes:
    from fpdf import FPDF
    from fpdf.errors import FPDFException

    fonts = _pick_fonts(title + "\n" + body)
    pdf = FPDF(format="A4")
    pdf.set_margins(18, 18, 18)
    pdf.set_auto_page_break(True, 18)
    names = []
    for i, path in enumerate(fonts):
        name = f"F{i}"
        pdf.add_font(name, "", path)
        names.append(name)
    pdf.set_font(names[0], size=11)
    if len(names) > 1:
        pdf.set_fallback_fonts(names[1:])
    try:
        pdf.set_text_shaping(True)  # needs `uharfbuzz`; gives correct conjuncts for Indic scripts
    except Exception:  # noqa: BLE001
        log.info("Text shaping unavailable (install uharfbuzz for best Indian-language PDFs)")
    pdf.add_page()
    pdf.set_font(size=16)
    pdf.multi_cell(0, 9, title, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    for raw in body.splitlines():
        line = raw.rstrip()
        if not line.strip():
            pdf.ln(4)
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)", line)
        size = 11
        if heading:
            size = {1: 15, 2: 13, 3: 12}.get(len(heading.group(1)), 11)
            line = heading.group(2)
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        pdf.set_font(size=size)
        try:
            pdf.multi_cell(0, size * 0.55, line, new_x="LMARGIN", new_y="NEXT")
        except FPDFException:  # a very long unbroken token: wrap by character
            pdf.multi_cell(0, size * 0.55, line, new_x="LMARGIN", new_y="NEXT", wrapmode="CHAR")
    return bytes(pdf.output())
