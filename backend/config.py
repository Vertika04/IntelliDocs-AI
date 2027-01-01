"""Central configuration. All values come from environment variables (or a local .env file).

No secrets are hard-coded anywhere in the project. See `.env.example` for every option.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Tiny .env reader. Values already present in the real environment win."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    ollama_url: str
    llm_model: str
    translate_model: str
    embed_model: str
    llm_timeout: int
    llm_num_ctx: int
    max_upload_mb: int
    max_text_chars: int
    session_days: int
    allow_private_urls: bool
    ocr_languages: str
    ocr_max_pages: int
    backend_url: str
    pdf_font_path: str

    @property
    def db_path(self) -> Path:
        return self.data_dir / "intellidocs.db"

    @property
    def users_dir(self) -> Path:
        return self.data_dir / "users"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    _load_dotenv(ROOT_DIR / ".env")
    llm_model = os.environ.get("LLM_MODEL", "qwen2.5:3b")
    return Settings(
        data_dir=Path(os.environ.get("INTELLIDOCS_DATA_DIR", ROOT_DIR / "data")).resolve(),
        ollama_url=os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/"),
        llm_model=llm_model,
        translate_model=os.environ.get("TRANSLATE_MODEL", llm_model),
        embed_model=os.environ.get("EMBED_MODEL", "nomic-embed-text"),
        llm_timeout=_int("LLM_TIMEOUT_SECONDS", 600),
        llm_num_ctx=_int("LLM_NUM_CTX", 4096),
        max_upload_mb=_int("MAX_UPLOAD_MB", 25),
        max_text_chars=_int("MAX_TEXT_CHARS", 2_000_000),
        session_days=_int("SESSION_DAYS", 7),
        allow_private_urls=_bool("ALLOW_PRIVATE_URLS", False),
        ocr_languages=os.environ.get("OCR_LANGUAGES", "eng"),
        ocr_max_pages=_int("OCR_MAX_PAGES", 40),
        backend_url=os.environ.get("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/"),
        pdf_font_path=os.environ.get("PDF_FONT_PATH", ""),
    )
