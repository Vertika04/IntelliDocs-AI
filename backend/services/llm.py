"""Thin client for a local Ollama server (chat + embeddings).

Everything that talks to a model goes through this module so it can be swapped or mocked in tests.
Nothing here needs the internet once the models have been pulled.
"""
from __future__ import annotations

import json
import logging
import re
import time

import requests

from backend.config import get_settings

log = logging.getLogger("intellidocs.llm")


class LLMError(Exception):
    """Base error for model problems; the message is safe to show to the user."""


class LLMUnavailable(LLMError):
    """Ollama is not running, or the requested model is not installed."""


def _url(path: str) -> str:
    return get_settings().ollama_url + path


def _raise_for(resp: requests.Response, model: str) -> None:
    if resp.status_code == 404:
        raise LLMUnavailable(f"The model '{model}' is not installed. Run:  ollama pull {model}")
    if resp.status_code >= 400:
        detail = ""
        try:
            detail = resp.json().get("error", "")
        except Exception:
            detail = resp.text[:200]
        if "memory" in detail.lower():
            raise LLMError("The model needs more memory than this computer has free. "
                           "Try a smaller model (see README → Hardware) or close other programs.")
        raise LLMError(f"The AI model returned an error: {detail or resp.status_code}")


def chat(messages: list[dict], *, task: str = "general", json_mode: bool = False,
         temperature: float = 0.2, model: str | None = None, max_tokens: int | None = None) -> str:
    """Send a chat request and return the assistant text.

    `task` is used to choose the model (translation may use a different one) and for logging.
    `max_tokens` caps the answer length so a small model cannot ramble for minutes.
    """
    s = get_settings()
    model = model or (s.translate_model if task == "translate" else s.llm_model)
    options = {"temperature": temperature, "num_ctx": s.llm_num_ctx}
    if max_tokens:
        options["num_predict"] = max_tokens
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "keep_alive": "20m",  # keep the model in memory between chunks instead of reloading it each time
        "options": options,
    }
    if json_mode:
        payload["format"] = "json"
    started = time.monotonic()
    try:
        resp = requests.post(_url("/api/chat"), json=payload, timeout=s.llm_timeout)
    except requests.ConnectionError:
        raise LLMUnavailable("Cannot reach Ollama at " + s.ollama_url +
                             ". Install it from https://ollama.com and make sure it is running (`ollama serve`).")
    except requests.Timeout:
        raise LLMError("The AI model took too long to answer. Try a smaller model or a shorter document.")
    _raise_for(resp, model)
    try:
        text = (resp.json()["message"]["content"] or "").strip()
    except (KeyError, ValueError):
        raise LLMError("Unexpected response from the AI model.")
    log.info("model call finished: task=%s model=%s took %.1fs, %d chars", task, model, time.monotonic() - started, len(text))
    return text


def embed(texts: list[str]) -> list[list[float]]:
    """Return one embedding vector per text using the configured embedding model."""
    s = get_settings()
    if not texts:
        return []
    try:
        resp = requests.post(_url("/api/embed"), json={"model": s.embed_model, "input": texts},
                             timeout=s.llm_timeout)
        if resp.status_code == 404 and "not found" not in resp.text.lower():
            # Older Ollama versions only have the legacy single-text endpoint.
            out = []
            for t in texts:
                r = requests.post(_url("/api/embeddings"), json={"model": s.embed_model, "prompt": t},
                                  timeout=s.llm_timeout)
                _raise_for(r, s.embed_model)
                out.append(r.json()["embedding"])
            return out
    except requests.ConnectionError:
        raise LLMUnavailable("Cannot reach Ollama at " + s.ollama_url + ".")
    except requests.Timeout:
        raise LLMError("The embedding model took too long to answer.")
    _raise_for(resp, s.embed_model)
    try:
        vectors = resp.json()["embeddings"]
    except (KeyError, ValueError):
        raise LLMError("Unexpected response from the embedding model.")
    if len(vectors) != len(texts):
        raise LLMError("Embedding model returned an unexpected number of vectors.")
    return vectors


def status() -> dict:
    """Health information for the Settings page. Never raises."""
    s = get_settings()
    info = {"ollama_url": s.ollama_url, "llm_model": s.llm_model, "translate_model": s.translate_model,
            "embed_model": s.embed_model, "reachable": False, "installed_models": [],
            "llm_installed": False, "embed_installed": False}
    try:
        resp = requests.get(_url("/api/tags"), timeout=3)
        resp.raise_for_status()
        names = [m.get("name", "") for m in resp.json().get("models", [])]
        info["reachable"] = True
        info["installed_models"] = names

        def has(model: str) -> bool:
            return any(n == model or n.split(":")[0] == model.split(":")[0] and ":" not in model
                       for n in names)

        info["llm_installed"] = has(s.llm_model)
        info["embed_installed"] = has(s.embed_model)
    except Exception as exc:  # noqa: BLE001
        info["error"] = str(exc)[:200]
    return info


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)


def parse_json(text: str):
    """Parse JSON from a model reply, tolerating code fences and surrounding prose. Returns None on failure."""
    text = _FENCE.sub("", text.strip())
    try:
        return json.loads(text)
    except ValueError:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start, end = text.find(open_c), text.rfind(close_c)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except ValueError:
                continue
    return None
