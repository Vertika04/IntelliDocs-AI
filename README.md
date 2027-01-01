# IntelliDocs AI - Your Personal AI Study Assistant

Streamlit + FastAPI + SQLite + Ollama (local open-source models). Upload PDF/DOCX/PPTX/TXT, paste a website or YouTube link
(or plain text), then **summarize, translate (20 Indian languages), chat with the document (RAG), take auto-generated quizzes
and study flashcards** - all saved per user.

## Quick start

Requires Python 3.10+ (3.11/3.12 recommended).

```bash
# 1. in the project folder
python -m venv .venv
.venv\Scripts\activate            # Windows      (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt

# 2. local AI (free): install Ollama from https://ollama.com, then (one-time downloads, internet needed)
ollama pull qwen2.5:3b            # chat, summaries, quizzes, flashcards, translation (~2 GB)
ollama pull nomic-embed-text      # embeddings for document chat (~270 MB)

# 3. run everything
python run.py                     # API on :8000, app on http://localhost:8501
```
Or run separately: `uvicorn backend.main:app --port 8000` and `streamlit run frontend/app.py`.
Open http://localhost:8501 -> **Sign up** -> **Log in**. Settings -> "AI engine status" shows what is missing.

Optional: copy `.env.example` to `.env` to change models, limits and paths.

## Features
| Area | What it does |
|---|---|
| Auth | Sign-up first, then login. bcrypt hashes, hashed session tokens (7 days), logout, 5-failure lockout, every query scoped to the user |
| Inputs | PDF, DOCX, PPTX, TXT, MD, website URL, YouTube captions, pasted text. Validates type, size (25 MB), empty/corrupt/password-protected files |
| Summaries | short, medium, detailed, bullets, section-wise, definitions, takeaways, terms, topics. Map-reduce over chunks for long documents; saved, cached, regenerate, TXT/PDF |
| Translation | 20 languages, auto/manual source, chunked whole-document translation, summaries too, history, TXT/PDF |
| Chat | RAG: chunks -> Ollama embeddings -> FAISS (NumPy fallback; BM25 keyword fallback) -> answer with numbered sources/page or timestamp; honest "not in the document" |
| Quiz | MCQ, true/false, fill-blank, short answer, mixed; easy/medium/hard; topic focus; one-at-a-time or all; server-side scoring, explanations, retakes, attempt history |
| Flashcards | generate, flip, next/prev, shuffle, topic + status filters, known / needs revision, saved sets, CSV/TXT export |
| Library | search/filter documents, delete (removes files, index and derived data), history page, dashboard stats and activity |

## Honest limitations (please read)
* **Quality depends on your local model.** Small (3B) models make mistakes. Quizzes and flashcards must quote evidence that is verified against the source text and unverifiable items are dropped, but this does not guarantee every answer is correct.
* **Translation tiers** (shown in the UI): 🟢 supported (Hindi, English, Bengali, Telugu, Marathi, Tamil, Urdu, Gujarati, Kannada, Malayalam, Punjabi), 🟡 limited (Odia, Assamese, Sanskrit), 🔴 experimental (Kashmiri, Konkani, Manipuri, Bodo, Dogri, Santali - blocked until the user acknowledges it). These tiers are a conservative guide, **not benchmark results; translation quality was not tested here** because no model was available. For better Indian-language output set `TRANSLATE_MODEL` to a larger multilingual model (e.g. `ollama pull aya-expanse:8b`) and `EMBED_MODEL=bge-m3` for non-English documents. The app flags output not written in the expected script.
* Source-language auto-detection is script-based (Devanagari is guessed as Hindi even if it is Marathi) - choose manually when it matters.
* **YouTube** needs internet and a video with captions; it never processes audio. YouTube may block caption requests from some networks/IPs (the app says so).
* **Websites**: only public pages; robots.txt is honoured; JavaScript-only pages and logins cannot be read. SSRF protections block localhost/private/metadata addresses and re-check every redirect. A small DNS-rebinding window remains in theory (acceptable for local use).
* **Scanned PDFs** need optional OCR: install the Tesseract program (+ language packs, e.g. `hin`), `pip install pytesseract pypdfium2`, set `OCR_LANGUAGES=eng+hin`. Without it you get a clear message. OCR is limited to 40 pages.
* **PDF export of Indian languages** needs a font containing the script. Put Noto fonts (e.g. `NotoSansDevanagari-Regular.ttf`, plus `NotoSans-Regular.ttf`) in `assets/fonts/` (free from fonts.google.com/noto). Without one you get a clear message; TXT always works. `uharfbuzz` gives correct conjunct shaping.
* Sessions live in the browser tab: refreshing the page logs you out (by design, no cookies are stored).
* Login lock-out is in memory and resets when the API restarts. SQLite + one API process is intended for personal/class use, not public hosting.

## Hardware
Minimum: 8 GB RAM, no GPU, ~3B model - works but long documents take minutes. Recommended: 16 GB RAM or GPU with 6+ GB VRAM and a 7-8B model. Internet is needed only to download models and for website/YouTube import. `LLM_NUM_CTX` (default 4096) trades memory for context.

## Project layout
```
backend/   main.py, config.py, db.py, security.py, deps.py
  routers/   auth, documents, summaries, translation, chat, quizzes, flashcards, history(+stats), exports
  services/  llm (Ollama), ingestion/{files,web,youtube,safe_url}, chunking, sections, summarizer,
             translator, languages, rag, study (quiz+flashcards), grading, exporters, storage
frontend/  app.py, api_client.py, components.py, styles.py, views/*.py (one file per page)
tests/     61 tests (unittest/pytest) - real API on a test port with a fake AI model
data/      created at runtime: SQLite DB, uploaded files, vector indexes, logs (git-ignored)
```
API docs while running: http://localhost:8000/docs

## Tests
```bash
python -m unittest discover -s tests -t .     # or: pip install pytest && pytest
```
The suite starts the real FastAPI app with a deterministic fake AI model, so it covers auth, validation, ingestion (PDF/DOCX/PPTX/TXT/OCR), SSRF rules, summaries (incl. long documents), translation rules, RAG retrieval, quiz grading, flashcards, exports, history and **cross-user data isolation**. It does **not** exercise a real LLM, real websites or YouTube.

## Security notes
No secrets in code (config via env/.env). Passwords: bcrypt (SHA-256 prehash). Session tokens are random and stored only as SHA-256. Uploaded files live under `data/users/<id>/docs/<random>/` and are never served statically. Other users' resources return 404. CSV exports neutralise spreadsheet-formula injection. Errors are logged to `data/logs/` without leaking stack traces to clients.
