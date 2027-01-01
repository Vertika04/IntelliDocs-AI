"""Retrieval-Augmented Generation: chunk -> embed -> local vector index -> retrieve.

* Dense retrieval uses Ollama embeddings and FAISS (falls back to NumPy when FAISS is not installed).
* If the embedding model is not available the index silently degrades to BM25 keyword search and says so.
* Every index lives inside the owning user's document folder, so documents never mix.
"""
from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter

import numpy as np

from backend.services import llm, storage
from backend.services.chunking import chunk_segments, scaled_chars

try:
    import faiss  # type: ignore
except ImportError:  # optional dependency
    faiss = None

log = logging.getLogger("intellidocs.rag")
CHUNK_CHARS = 1000


def _index_dir(user_id: int, doc):
    return storage.doc_dir(user_id, doc["folder"]) / "index"


def build_index(user_id: int, doc) -> dict:
    segments = storage.load_segments(user_id, doc["folder"])
    sample = storage.full_text(segments[:3])
    chunks = chunk_segments(segments, scaled_chars(sample, CHUNK_CHARS), ranges=storage.use_ranges(doc["content_type"]))
    if not chunks:
        raise llm.LLMError("This document has no text to index.")
    meta = {"mode": "lexical", "n_chunks": len(chunks), "embed_error": ""}
    vectors = None
    try:
        vecs: list[list[float]] = []
        texts = [c["text"] for c in chunks]
        for i in range(0, len(texts), 16):
            vecs.extend(llm.embed(texts[i:i + 16]))
        vectors = np.asarray(vecs, dtype="float32")
        vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
        meta["mode"] = "dense"
    except llm.LLMError as exc:
        meta["embed_error"] = str(exc)
        log.warning("Embedding unavailable, using keyword retrieval: %s", exc)
    d = _index_dir(user_id, doc)
    d.mkdir(parents=True, exist_ok=True)
    (d / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    vec_path = d / "vectors.npy"
    if vectors is not None:
        np.save(vec_path, vectors)
    elif vec_path.exists():
        vec_path.unlink()
    return meta


def _load(user_id: int, doc, rebuild: bool = False):
    d = _index_dir(user_id, doc)
    if rebuild or not (d / "chunks.json").exists():
        build_index(user_id, doc)
    chunks = json.loads((d / "chunks.json").read_text(encoding="utf-8"))
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    vectors = np.load(d / "vectors.npy") if (d / "vectors.npy").exists() else None
    return chunks, meta, vectors


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _bm25(chunks: list[dict], query: str, k: int, k1: float = 1.5, b: float = 0.75) -> list[tuple[int, float]]:
    docs = [_tokens(c["text"]) for c in chunks]
    avg = sum(len(d) for d in docs) / max(1, len(docs))
    df: Counter = Counter()
    for d in docs:
        df.update(set(d))
    q = [t for t in _tokens(query) if len(t) > 1]
    scores = []
    for i, d in enumerate(docs):
        tf = Counter(d)
        s = 0.0
        for t in q:
            if t in tf:
                idf = math.log(1 + (len(docs) - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * len(d) / max(avg, 1)))
        scores.append((i, s))
    scores.sort(key=lambda x: -x[1])
    return [(i, s) for i, s in scores[:k] if s > 0]


def _dense(vectors: np.ndarray, query_vec: np.ndarray, k: int) -> list[tuple[int, float]]:
    q = query_vec.astype("float32").reshape(1, -1)
    q /= max(float(np.linalg.norm(q)), 1e-9)
    k = min(k, vectors.shape[0])
    if faiss is not None:
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        scores, ids = index.search(q, k)
        return [(int(i), float(s)) for i, s in zip(ids[0], scores[0]) if i >= 0]
    sims = (vectors @ q.T).ravel()
    order = np.argsort(-sims)[:k]
    return [(int(i), float(sims[i])) for i in order]


def retrieve(user_id: int, doc, query: str, k: int = 5) -> tuple[list[dict], str]:
    """Return (chunks with scores, mode) where mode is 'dense' or 'keyword'."""
    chunks, meta, vectors = _load(user_id, doc)
    hits: list[tuple[int, float]] = []
    mode = "keyword"
    if meta["mode"] == "dense" and vectors is not None:
        try:
            qv = np.asarray(llm.embed([query])[0], dtype="float32")
            if qv.shape[0] == vectors.shape[1]:
                hits, mode = _dense(vectors, qv, k), "dense"
        except llm.LLMError as exc:
            log.warning("Query embedding failed, falling back to keywords: %s", exc)
    if not hits:
        hits = _bm25(chunks, query, k)
        mode = "keyword"
    return [{**chunks[i], "score": round(s, 4)} for i, s in hits], mode


def best_excerpt(text: str, query: str, width: int = 400) -> str:
    """A window of `text` centred on the first query word that occurs in it (so citations show the relevant passage)."""
    if len(text) <= width:
        return text
    lowered = text.lower()
    positions = [lowered.find(t) for t in sorted(set(_tokens(query)), key=len, reverse=True) if len(t) > 3 and t in lowered]
    center = min(positions) if positions else 0
    start = max(0, min(center - width // 4, len(text) - width))
    snippet = text[start:start + width].strip()
    return ("… " if start > 0 else "") + snippet + (" …" if start + width < len(text) else "")
