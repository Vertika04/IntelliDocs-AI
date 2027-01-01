"""Test harness: runs the real FastAPI app on a free port (tmp data dir) with the AI model replaced by a fake."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import zlib

import numpy as np
import requests

SAMPLE_TEXT = (
    "Photosynthesis is the process by which green plants convert light energy into chemical energy. "
    "Chlorophyll is the green pigment that absorbs sunlight in the chloroplasts. "
    "The light reactions produce ATP and NADPH in the thylakoid membranes. "
    "The Calvin cycle uses ATP and NADPH to fix carbon dioxide into glucose in the stroma. "
    "Oxygen is released as a by-product when water molecules are split during the light reactions. "
    "Respiration is the opposite process, in which cells break down glucose to release energy."
)
PASSWORD = "Str0ngPass!"


def _sentences(context: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", context) if len(s.strip()) > 30]


class FakeLLM:
    """Deterministic stand-in for Ollama. Produces output grounded in the prompt text."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.translate_output = "यह एक परीक्षण अनुवाद है।"
        self.fail_embed = False

    def chat(self, messages, *, task="general", json_mode=False, temperature=0.2, model=None, max_tokens=None):
        user = messages[-1]["content"]
        self.calls.append({"task": task, "user": user, "system": messages[0]["content"]})
        if task == "summary":
            body = user.split("TEXT:\n", 1)[-1]
            return "SUMMARY: " + body[:90].replace("\n", " ")
        if task == "translate":
            return self.translate_output
        if task == "chat":
            ctx = user.split("CONTEXT:\n", 1)[-1].split("\n\nQUESTION:", 1)[0]
            return "According to the document [1]: " + ctx[:120].replace("\n", " ")
        context = user.split("TEXT:\n", 1)[-1]
        sents = _sentences(context)
        if task == "flashcards":
            cards = [{"front": s.split()[0] + " " + s.split()[1] + "?", "back": s, "topic": "Biology", "evidence": s}
                     for s in sents]
            return json.dumps({"cards": cards})
        if task == "quiz":
            items = []
            for i, s in enumerate(sents):
                words = s.split()
                if "multiple-choice" in user:
                    items.append({"question": f"Which statement is stated in the text? ({i})", "options": [s[:60], "Wrong A", "Wrong B", "Wrong C"],
                                  "answer_index": 0, "explanation": "Stated in text.", "evidence": s})
                elif "true/false" in user:
                    items.append({"question": s, "answer": True, "explanation": "Stated in text.", "evidence": s})
                elif "fill-in-the-blank" in user:
                    items.append({"question": " ".join(words[:2]) + " _____ " + " ".join(words[3:]), "answer": words[2],
                                  "accepted": [], "explanation": "Stated in text.", "evidence": s})
                else:
                    items.append({"question": f"Explain: {' '.join(words[:6])}?", "answer": s, "explanation": "Stated in text.", "evidence": s})
            # one hallucinated item whose evidence is not in the source - must be discarded
            items.append({"question": "What is the capital of France?", "options": ["Paris", "Rome", "Oslo", "Bern"],
                          "answer_index": 0, "answer": "Paris", "explanation": "x", "evidence": "Paris is the capital city of France"})
            return json.dumps({"questions": items})
        return "ok"

    def embed(self, texts):
        if self.fail_embed:
            from backend.services import llm
            raise llm.LLMUnavailable("embedding model missing")
        out = []
        for t in texts:
            v = np.zeros(64, dtype="float32")
            for tok in re.findall(r"\w+", t.lower()):
                v[zlib.crc32(tok.encode()) % 64] += 1.0
            out.append(v.tolist())
        return out


class Server:
    """Starts the real app in a background thread."""

    def __init__(self, **env: str) -> None:
        self.env = env
        self.fake = FakeLLM()

    def start(self) -> "Server":
        self.tmp = tempfile.mkdtemp(prefix="intellidocs_test_")
        self._old = {k: os.environ.get(k) for k in ["INTELLIDOCS_DATA_DIR", "MAX_UPLOAD_MB", *self.env]}
        os.environ["INTELLIDOCS_DATA_DIR"] = self.tmp
        os.environ["MAX_UPLOAD_MB"] = "1"
        os.environ.update(self.env)
        from backend.config import get_settings
        get_settings.cache_clear()
        from backend.services import llm
        self._orig = (llm.chat, llm.embed)
        llm.chat, llm.embed = self.fake.chat, self.fake.embed
        import uvicorn
        from backend.main import app
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        for _ in range(100):
            try:
                if requests.get(self.url + "/health", timeout=1).ok:
                    return self
            except requests.RequestException:
                time.sleep(0.1)
        raise RuntimeError("test server did not start")

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)
        from backend.services import llm
        llm.chat, llm.embed = self._orig
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        from backend.config import get_settings
        get_settings.cache_clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --- helpers -----------------------------------------------------------------
    def signup(self, email: str, name: str = "Test User", password: str = PASSWORD):
        return requests.post(self.url + "/auth/signup", json={"name": name, "email": email, "password": password,
                                                             "confirm_password": password})

    def login(self, email: str, password: str = PASSWORD):
        return requests.post(self.url + "/auth/login", json={"email": email, "password": password})

    def user(self, email: str) -> "Client":
        assert self.signup(email).status_code == 201
        r = self.login(email)
        assert r.status_code == 200, r.text
        return Client(self, r.json()["token"])


class Client:
    def __init__(self, server: Server, token: str) -> None:
        self.s, self.token = server, token

    def req(self, method: str, path: str, **kw):
        return requests.request(method, self.s.url + path, headers={"Authorization": f"Bearer {self.token}"}, timeout=60, **kw)

    def get(self, path, **kw):
        return self.req("GET", path, **kw)

    def post(self, path, **kw):
        return self.req("POST", path, **kw)

    def delete(self, path, **kw):
        return self.req("DELETE", path, **kw)

    def patch(self, path, **kw):
        return self.req("PATCH", path, **kw)

    def add_text(self, text: str = SAMPLE_TEXT, title: str = "Photosynthesis notes") -> dict:
        r = self.post("/documents/text", json={"title": title, "text": text})
        assert r.status_code == 201, r.text
        return r.json()
