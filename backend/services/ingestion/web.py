"""Fetch a web page safely and extract its main readable text."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from backend.services.ingestion import files, safe_url
from backend.services.ingestion.common import Extracted, IngestionError

NOISE_TAGS = ["script", "style", "noscript", "nav", "header", "footer", "aside", "form", "iframe",
              "svg", "canvas", "button", "select", "dialog", "template"]
NOISE_RE = re.compile(
    r"(?:^|[\s_-])(ad|ads|advert|advertisement|adsbygoogle|banner|cookie|cookies|consent|popup|modal|"
    r"newsletter|sidebar|share|sharing|social|promo|related|comments?|breadcrumbs?|menu|navbar|footer|masthead)"
    r"(?:$|[\s_-])", re.I)
NOISE_CONTAINERS = {"div", "section", "ul", "ol", "span", "table", "figure", "p", "li", "a"}
BLOCK_TAGS = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "blockquote", "td", "th", "dd", "dt"]


def _clean(soup: BeautifulSoup) -> None:
    for tag in soup.find_all(NOISE_TAGS):
        tag.decompose()
    for tag in soup.find_all(NOISE_CONTAINERS):
        if getattr(tag, "decomposed", False):
            continue
        ident = " ".join(tag.get("class", [])) + " " + (tag.get("id") or "")
        if ident.strip() and NOISE_RE.search(ident):
            if tag.find(["article", "main"]):  # never delete a wrapper around the real content
                continue
            tag.decompose()


def _page_title(soup: BeautifulSoup) -> str:
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        return og["content"].strip()
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    h1 = soup.find("h1")
    return h1.get_text(" ", strip=True) if h1 else ""


def extract_html(html: bytes | str, url: str) -> Extracted:
    soup = BeautifulSoup(html, "html.parser")
    title = _page_title(soup)
    _clean(soup)
    root = None
    articles = soup.find_all("article")
    if articles:
        root = max(articles, key=lambda a: len(a.get_text(" ", strip=True)))
    if root is None or len(root.get_text(" ", strip=True)) < 400:
        root = soup.find("main") or soup.find(attrs={"role": "main"}) or root or soup.body or soup

    segments: list[dict] = []
    label, lines, seen = title or "Page", [], set()

    def flush():
        nonlocal lines
        if sum(len(l) for l in lines) > 0 and any(not l.startswith("## ") for l in lines):
            segments.append({"label": label[:80], "text": "\n\n".join(lines)})
        lines = []

    for el in root.find_all(BLOCK_TAGS):
        if el.name in {"li", "td", "th", "dd", "dt", "blockquote"} and el.find(BLOCK_TAGS):
            continue  # container of other blocks; its children are visited separately
        text = el.get_text(" ", strip=True)
        text = re.sub(r"\s+", " ", text)
        if not text or text in seen:
            continue
        if el.name.startswith("h") and len(el.name) == 2:
            flush()
            label = text
            lines.append(f"## {text}")
            seen.add(text)
            continue
        if len(text) < 25 and el.name != "li":
            continue
        seen.add(text)
        lines.append(("- " + text) if el.name == "li" else text)
    flush()

    total = sum(len(s["text"]) for s in segments)
    if total < 200:
        raise IngestionError("Could not find readable text on this page. It may need JavaScript, "
                             "require a login, or contain mostly images.")
    return Extracted(title or url, segments, "web", page_count=len(segments))


def extract_url(url: str) -> Extracted:
    url = safe_url.validate_public_url(url)
    if not safe_url.robots_allows(url):
        raise IngestionError("This website's robots.txt asks automated tools not to read this page, so IntelliDocs will not fetch it.")
    res = safe_url.fetch(url)
    if res.content_type == "application/pdf":
        extracted = files.extract_pdf(res.body)
        extracted.title = extracted.title or res.url
        return extracted
    if res.content_type and not (res.content_type.startswith("text/") or "html" in res.content_type or "xml" in res.content_type):
        raise IngestionError(f"This link points to '{res.content_type}', which is not a readable web page.")
    if res.content_type == "text/plain":
        text = files.decode_text(res.body).strip()
        if not text:
            raise IngestionError("The page is empty.")
        return Extracted(res.url, [{"label": "Text", "text": text}], "web")
    return extract_html(res.body, res.url)
