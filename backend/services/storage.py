"""File storage. Uploaded files and derived data live under data/users/<user_id>/docs/<random folder>.

Nothing in this tree is ever served statically; files are only reachable through authenticated API calls.
"""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from backend.config import get_settings


def new_folder_name() -> str:
    return uuid.uuid4().hex


def doc_dir(user_id: int, folder: str) -> Path:
    base = (get_settings().users_dir / str(int(user_id)) / "docs").resolve()
    path = (base / folder).resolve()
    if base not in path.parents:  # defence against path traversal
        raise ValueError("Invalid document folder")
    return path


def save_original(user_id: int, folder: str, data: bytes, ext: str) -> None:
    d = doc_dir(user_id, folder)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"original{ext}").write_bytes(data)


def save_segments(user_id: int, folder: str, segments: list[dict]) -> None:
    d = doc_dir(user_id, folder)
    d.mkdir(parents=True, exist_ok=True)
    (d / "segments.json").write_text(json.dumps(segments, ensure_ascii=False), encoding="utf-8")


def load_segments(user_id: int, folder: str) -> list[dict]:
    path = doc_dir(user_id, folder) / "segments.json"
    if not path.is_file():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def full_text(segments: list[dict]) -> str:
    return "\n\n".join(s["text"] for s in segments if s.get("text"))


def delete_doc_dir(user_id: int, folder: str) -> None:
    d = doc_dir(user_id, folder)
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)


def delete_user_tree(user_id: int) -> None:
    base = (get_settings().users_dir / str(int(user_id))).resolve()
    if base.exists() and get_settings().users_dir.resolve() in base.parents:
        shutil.rmtree(base, ignore_errors=True)


def use_ranges(content_type: str) -> bool:
    """Whether chunk labels should read like 'p.3–p.5' (paged/timed sources) or just the first label."""
    return content_type in {"pdf", "pptx", "youtube"}
