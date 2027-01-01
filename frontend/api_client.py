"""HTTP client for the FastAPI backend. Contains no Streamlit code so it is easy to test."""
from __future__ import annotations

import os

import requests

BACKEND_URL = os.environ.get("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _detail(resp: requests.Response) -> str:
    try:
        d = resp.json().get("detail", "")
    except Exception:  # noqa: BLE001
        return resp.text[:300] or f"Server error ({resp.status_code})"
    if isinstance(d, list):  # FastAPI validation errors
        return " ".join(str(x.get("msg", x)) for x in d)
    return str(d) or f"Server error ({resp.status_code})"


class Api:
    def __init__(self, token: str | None = None):
        self.token = token

    def _req(self, method: str, path: str, *, timeout: int = 60, **kw) -> requests.Response:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            resp = requests.request(method, BACKEND_URL + path, headers=headers, timeout=timeout, **kw)
        except requests.ConnectionError:
            raise ApiError(0, f"Cannot reach the IntelliDocs backend at {BACKEND_URL}. Is it running? (python run.py)")
        except requests.Timeout:
            raise ApiError(0, "The request took too long. Large documents can take several minutes on a laptop - please try again.")
        if resp.status_code >= 400:
            raise ApiError(resp.status_code, _detail(resp))
        return resp

    def get(self, path, **params):
        return self._req("GET", path, params=params or None).json()

    def post(self, path, json=None, timeout: int = 1800, **kw):
        return self._req("POST", path, json=json, timeout=timeout, **kw).json()

    def patch(self, path, json=None):
        return self._req("PATCH", path, json=json).json()

    def delete(self, path):
        return self._req("DELETE", path).json()

    def download(self, path, **params) -> tuple[bytes, str]:
        r = self._req("GET", path, params=params or None, timeout=120)
        return r.content, r.headers.get("content-disposition", "")

    # auth
    def signup(self, name, email, password, confirm):
        return self.post("/auth/signup", {"name": name, "email": email, "password": password, "confirm_password": confirm})

    def login(self, email, password):
        return self.post("/auth/login", {"email": email, "password": password})

    def logout(self):
        return self.post("/auth/logout")

    # documents
    def documents(self, q="", source_type="", limit=100):
        return self.get("/documents", q=q, source_type=source_type, limit=limit)

    def upload(self, name: str, data: bytes):
        return self.post("/documents/upload", files={"file": (name, data)})

    def add_url(self, url):
        return self.post("/documents/url", {"url": url})

    def add_youtube(self, url):
        return self.post("/documents/youtube", {"url": url})

    def add_text(self, title, text):
        return self.post("/documents/text", {"title": title, "text": text})

    def doc_text(self, doc_id, max_chars=0):
        return self.get(f"/documents/{doc_id}/text", max_chars=max_chars)

    def patch_card(self, card_id, status):
        return self.patch(f"/flashcards/cards/{card_id}", {"status": status})
