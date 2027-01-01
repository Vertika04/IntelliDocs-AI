"""Extract text from uploaded PDF, DOCX, PPTX, TXT and MD files with clear errors for bad input."""
from __future__ import annotations

import io
import logging
import shutil
import zipfile
from pathlib import Path

from backend.config import get_settings
from backend.services.chunking import split_text
from backend.services.ingestion.common import Extracted, IngestionError

log = logging.getLogger("intellidocs.ingest")

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".pptx"}
OLE_MAGIC = b"\xd0\xcf\x11\xe0"  # old Office format, also used for password-protected OOXML files
MIN_CHARS_PER_PAGE = 40          # below this average a PDF is treated as scanned


# ----------------------------------------------------------------------------- validation
def validate_upload(filename: str, data: bytes) -> str:
    """Check extension, size, emptiness and magic bytes. Returns the normalised extension."""
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise IngestionError(f"Unsupported file type '{ext or 'unknown'}'. Supported: PDF, DOCX, PPTX, TXT, MD.")
    if not data:
        raise IngestionError("The file is empty.")
    if len(data) > get_settings().max_upload_bytes:
        raise IngestionError(f"The file is larger than the {get_settings().max_upload_mb} MB limit.")
    head = data[:8]
    if ext == ".pdf" and b"%PDF" not in data[:1024]:
        raise IngestionError("This file is not a valid PDF (its contents do not look like a PDF).")
    if ext in {".docx", ".pptx"}:
        if head.startswith(OLE_MAGIC):
            raise IngestionError("This file is password-protected or in an old Office format. "
                                 "Remove the password / save it as .docx or .pptx and upload again.")
        if not zipfile.is_zipfile(io.BytesIO(data)):
            raise IngestionError("The file is corrupted or is not a real " + ext.upper().lstrip(".") + " file.")
    return ext


# ----------------------------------------------------------------------------- text files
def decode_text(data: bytes) -> str:
    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise IngestionError("This looks like a binary file, not a text file.")
    for enc in ("utf-8-sig", "utf-16"):
        try:
            if enc == "utf-16" and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
                continue
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("cp1252", errors="replace")


def extract_txt(data: bytes) -> Extracted:
    text = decode_text(data).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise IngestionError("The text file is empty.")
    parts = split_text(text, 3500)
    return Extracted("", [{"label": f"Part {i}", "text": p} for i, p in enumerate(parts, 1)], "txt",
                     page_count=len(parts))


# ----------------------------------------------------------------------------- PDF
def ocr_available() -> bool:
    if not shutil.which("tesseract"):
        return False
    try:
        import pypdfium2  # noqa: F401
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return True


def _ocr_pages(data: bytes, page_numbers: list[int]) -> dict[int, str]:
    import pypdfium2 as pdfium
    import pytesseract

    out: dict[int, str] = {}
    pdf = pdfium.PdfDocument(data)
    langs = get_settings().ocr_languages
    for n in page_numbers:
        image = pdf[n].render(scale=2.5).to_pil()
        out[n] = pytesseract.image_to_string(image, lang=langs).strip()
    return out


def extract_pdf(data: bytes) -> Extracted:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                ok = reader.decrypt("")
            except Exception:
                ok = 0
            if not ok:
                raise IngestionError("This PDF is password-protected. Remove the password and upload it again.")
        n_pages = len(reader.pages)
    except IngestionError:
        raise
    except Exception as exc:  # corrupted xref tables, truncated files, ...
        log.info("PDF open failed: %s", exc)
        raise IngestionError("This PDF is corrupted or cannot be read.")
    if n_pages == 0:
        raise IngestionError("The PDF has no pages.")

    texts: list[str] = []
    for page in reader.pages:
        try:
            texts.append((page.extract_text() or "").strip())
        except Exception:
            texts.append("")

    notes: list[str] = []
    ocr_used = False
    total = sum(len(t) for t in texts)
    if total / n_pages < MIN_CHARS_PER_PAGE:
        # Looks scanned (images only). Try OCR when the optional tools are installed.
        if not ocr_available():
            raise IngestionError(
                "This PDF looks like a scanned document (no selectable text) and OCR is not installed. "
                "Install Tesseract OCR plus `pip install pytesseract pypdfium2` (see README → OCR), "
                "or upload a text-based PDF.")
        max_pages = get_settings().ocr_max_pages
        todo = [i for i, t in enumerate(texts) if len(t) < 20][:max_pages]
        try:
            for i, txt in _ocr_pages(data, todo).items():
                texts[i] = txt
        except Exception as exc:
            log.warning("OCR failed: %s", exc)
            raise IngestionError("OCR failed on this scanned PDF. Check that Tesseract is installed correctly.")
        ocr_used = True
        notes.append(f"Scanned PDF: text recognised with OCR on {len(todo)} page(s); accuracy may vary.")
        if sum(1 for t in texts if len(t) < 20) > 0 and n_pages > max_pages:
            notes.append(f"OCR was limited to the first {max_pages} pages.")

    segments = [{"label": f"p.{i}", "text": t} for i, t in enumerate(texts, 1) if t.strip()]
    if not segments:
        raise IngestionError("No readable text could be extracted from this PDF.")
    title = ""
    try:
        title = (reader.metadata.title or "").strip() if reader.metadata else ""
    except Exception:
        pass
    return Extracted(title, segments, "pdf", page_count=n_pages, ocr_used=ocr_used, notes=notes)


# ----------------------------------------------------------------------------- DOCX
def extract_docx(data: bytes) -> Extracted:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception:
        raise IngestionError("This DOCX file is corrupted or cannot be read.")

    segments: list[dict] = []
    label, lines = "Start", []

    def flush():
        nonlocal lines
        body = "\n".join(lines).strip()
        if body:
            segments.append({"label": label, "text": body})
        lines = []

    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = Paragraph(child, document)
            text = para.text.strip()
            if not text:
                lines.append("")
                continue
            style = (para.style.name if para.style is not None else "") or ""
            if style.startswith("Heading") or style == "Title":
                flush()
                label = text[:80]
                lines.append(f"## {text}")
            else:
                prefix = "- " if "List" in style else ""
                lines.append(prefix + text)
        elif tag == "tbl":
            table = Table(child, document)
            for row in table.rows:
                cells = []
                for cell in row.cells:
                    t = cell.text.strip().replace("\n", " ")
                    if t and (not cells or cells[-1] != t):  # merged cells repeat their text
                        cells.append(t)
                if cells:
                    lines.append(" | ".join(cells))
            lines.append("")
    flush()
    if not segments:
        raise IngestionError("No readable text was found in this DOCX file.")
    title = ""
    try:
        title = (document.core_properties.title or "").strip()
    except Exception:
        pass
    return Extracted(title, segments, "docx", page_count=len(segments))


# ----------------------------------------------------------------------------- PPTX
def _shape_text(shape, out: list[str]) -> None:
    if getattr(shape, "shapes", None) is not None and shape.shape_type == 6:  # group
        for sub in shape.shapes:
            _shape_text(sub, out)
        return
    if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        for p in shape.text_frame.paragraphs:
            t = "".join(r.text for r in p.runs).strip()
            if t:
                out.append(t)
    if getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells if c.text.strip()]
            if cells:
                out.append(" | ".join(cells))


def extract_pptx(data: bytes) -> Extracted:
    from pptx import Presentation

    try:
        prs = Presentation(io.BytesIO(data))
    except Exception:
        raise IngestionError("This PPTX file is corrupted or cannot be read.")
    segments: list[dict] = []
    title = ""
    for i, slide in enumerate(prs.slides, 1):
        lines: list[str] = []
        for shape in slide.shapes:
            _shape_text(shape, lines)
        try:
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    lines.append("Notes: " + notes)
        except Exception:
            pass
        if i == 1 and not title:
            try:
                title = (slide.shapes.title.text or "").strip() if slide.shapes.title is not None else ""
            except Exception:
                pass
        if lines:
            segments.append({"label": f"Slide {i}", "text": "\n".join(lines)})
    if not segments:
        raise IngestionError("No readable text was found in this presentation (slides may contain only images).")
    return Extracted(title, segments, "pptx", page_count=len(prs.slides))


# ----------------------------------------------------------------------------- dispatcher
def extract(filename: str, data: bytes) -> Extracted:
    ext = validate_upload(filename, data)
    if ext == ".pdf":
        result = extract_pdf(data)
    elif ext == ".docx":
        result = extract_docx(data)
    elif ext == ".pptx":
        result = extract_pptx(data)
    else:
        result = extract_txt(data)
        result.content_type = "md" if ext == ".md" else "txt"
    if not result.title:
        result.title = Path(filename).stem[:150] or "Untitled"
    return result
