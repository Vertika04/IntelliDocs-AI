"""YouTube links -> metadata + captions/transcript (never audio/video).

Only videos that expose captions can be processed. We never pretend to have watched a video.
Needs an internet connection (captions are fetched from YouTube via the youtube-transcript-api package).
"""
from __future__ import annotations

import html
import logging
import re
from urllib.parse import parse_qs, urlparse

import requests

from backend.services.ingestion.common import Extracted, IngestionError

log = logging.getLogger("intellidocs.youtube")

_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com",
          "www.youtube-nocookie.com", "youtu.be", "www.youtu.be"}


def parse_video_id(url: str) -> str | None:
    url = (url or "").strip()
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host not in _HOSTS:
        return None
    vid = None
    if host.endswith("youtu.be"):
        vid = parsed.path.lstrip("/").split("/")[0]
    elif parsed.path == "/watch":
        vid = (parse_qs(parsed.query).get("v") or [""])[0]
    else:
        m = re.match(r"^/(?:shorts|embed|live|v)/([^/?#]+)", parsed.path)
        vid = m.group(1) if m else None
    return vid if vid and _ID.match(vid) else None


def fetch_metadata(video_id: str) -> dict:
    """Title/channel via YouTube's public oEmbed endpoint. Returns {} if unavailable."""
    try:
        r = requests.get("https://www.youtube.com/oembed",
                         params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"},
                         timeout=10)
        if r.ok:
            data = r.json()
            return {"title": data.get("title", ""), "channel": data.get("author_name", "")}
    except Exception as exc:  # noqa: BLE001
        log.info("oEmbed failed: %s", exc)
    return {}


def _get(item, key):
    return item.get(key) if isinstance(item, dict) else getattr(item, key, None)


_FRIENDLY = {
    "TranscriptsDisabled": "Captions are disabled for this video, so it cannot be processed.",
    "NoTranscriptFound": "No captions were found in a supported language for this video.",
    "VideoUnavailable": "This video is unavailable (private, deleted or region-blocked).",
    "VideoUnplayable": "This video cannot be played, so no captions are available.",
    "AgeRestricted": "This video is age-restricted; captions cannot be retrieved.",
    "RequestBlocked": "YouTube is blocking caption requests from this network. Try again later or from another network.",
    "IpBlocked": "YouTube is blocking caption requests from this network. Try again later or from another network.",
    "TooManyRequests": "YouTube is rate-limiting caption requests. Please try again later.",
}


def fetch_transcript(video_id: str, prefer: tuple[str, ...] = ("en", "hi")) -> tuple[list[tuple[float, str]], str, bool]:
    """Return ([(start_seconds, text)], language_code, is_auto_generated)."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        raise IngestionError("The 'youtube-transcript-api' package is not installed (pip install youtube-transcript-api).")
    try:
        if hasattr(YouTubeTranscriptApi, "list_transcripts"):      # versions < 1.0
            transcripts = YouTubeTranscriptApi.list_transcripts(video_id)
        else:                                                       # versions >= 1.0
            transcripts = YouTubeTranscriptApi().list(video_id)
        try:
            chosen = transcripts.find_transcript(list(prefer))
        except Exception:  # noqa: BLE001 - preferred languages missing: use any available transcript
            chosen = next(iter(transcripts), None)
        if chosen is None:
            raise IngestionError(_FRIENDLY["NoTranscriptFound"])
        fetched = chosen.fetch()
        items = [(float(_get(x, "start") or 0), html.unescape(str(_get(x, "text") or ""))) for x in fetched]
        return items, getattr(chosen, "language_code", "?"), bool(getattr(chosen, "is_generated", False))
    except IngestionError:
        raise
    except Exception as exc:  # noqa: BLE001 - the library raises many specific classes
        name = type(exc).__name__
        log.info("transcript fetch failed: %s", name)
        raise IngestionError(_FRIENDLY.get(name, f"Could not retrieve captions for this video ({name}). "
                                                  "Check your internet connection and that the video has captions."))


def _stamp(seconds: float) -> str:
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def build_segments(items: list[tuple[float, str]], window_chars: int = 600) -> list[dict]:
    segments, buf, start = [], [], 0.0
    size = 0
    for t, text in items:
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        if not buf:
            start = t
        buf.append(text)
        size += len(text) + 1
        if size >= window_chars:
            segments.append({"label": _stamp(start), "text": " ".join(buf)})
            buf, size = [], 0
    if buf:
        segments.append({"label": _stamp(start), "text": " ".join(buf)})
    return segments


def extract_youtube(url: str, prefer: tuple[str, ...] = ("en", "hi")) -> tuple[Extracted, str]:
    vid = parse_video_id(url)
    if not vid:
        raise IngestionError("This is not a valid YouTube video link (watch, youtu.be, shorts or embed links work).")
    meta = fetch_metadata(vid)
    items, lang, auto = fetch_transcript(vid, prefer)
    segments = build_segments(items)
    if not segments or sum(len(s["text"]) for s in segments) < 50:
        raise IngestionError("The captions for this video are empty or too short to process.")
    notes = [f"Transcript language: {lang} ({'auto-generated captions' if auto else 'uploaded captions'}). "
             "Auto-generated captions can contain recognition errors."]
    if meta.get("channel"):
        notes.insert(0, f"Channel: {meta['channel']}")
    title = meta.get("title") or f"YouTube video {vid}"
    return Extracted(title, segments, "youtube", page_count=len(segments), notes=notes), f"https://www.youtube.com/watch?v={vid}"
