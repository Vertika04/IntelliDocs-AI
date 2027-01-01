"""SSRF-safe URL validation and fetching.

* only http/https, no credentials in the URL, only common web ports
* every hostname is resolved and ALL addresses must be public (no loopback, private, link-local,
  cloud-metadata, multicast or reserved ranges)
* redirects are followed manually and every hop is validated again
* response size and time are capped
* robots.txt is honoured

Residual risk: DNS can in theory change between our check and the connection (DNS rebinding).
For a locally run study tool this is acceptable; a hosted deployment should additionally use an egress proxy.
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests

from backend.config import get_settings
from backend.services.ingestion.common import IngestionError

USER_AGENT = "IntelliDocsAI/1.0 (personal study assistant)"
ALLOWED_PORTS = {80, 443, 8080, 8443}
BLOCKED_SUFFIXES = (".local", ".internal", ".localhost", ".lan", ".home", ".corp")
MAX_BYTES = 8 * 1024 * 1024


class UnsafeURL(IngestionError):
    pass


def _check_ip(ip: ipaddress._BaseAddress) -> None:
    if not ip.is_global or ip.is_multicast:
        raise UnsafeURL("For safety, IntelliDocs only fetches public websites. "
                        "Addresses on your own computer or private network are blocked.")


def validate_public_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        raise UnsafeURL("Please enter a URL.")
    if "://" not in url:
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise UnsafeURL("Only http:// and https:// links are supported.")
    host = parsed.hostname
    if not host:
        raise UnsafeURL("This does not look like a valid URL.")
    if parsed.username or parsed.password:
        raise UnsafeURL("URLs containing a username or password are not allowed.")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError:
        raise UnsafeURL("This URL has an invalid port.")
    if get_settings().allow_private_urls:
        return url
    if port not in ALLOWED_PORTS:
        raise UnsafeURL(f"Port {port} is not allowed.")
    lowered = host.lower().rstrip(".")
    if lowered == "localhost" or lowered.endswith(BLOCKED_SUFFIXES):
        raise UnsafeURL("For safety, IntelliDocs only fetches public websites.")
    try:  # IP literal?
        _check_ip(ipaddress.ip_address(lowered.strip("[]")))
        return url
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(lowered, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise IngestionError("Could not find this website. Check the address and your internet connection.")
    if not infos:
        raise IngestionError("Could not resolve this website.")
    for info in infos:
        _check_ip(ipaddress.ip_address(info[4][0].split("%")[0]))
    return url


@dataclass
class Fetched:
    url: str
    content_type: str
    body: bytes


def fetch(url: str, *, max_bytes: int = MAX_BYTES, timeout: int = 15, max_redirects: int = 5) -> Fetched:
    session = requests.Session()
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,text/plain;q=0.8"}
    current = validate_public_url(url)
    for _ in range(max_redirects + 1):
        try:
            resp = session.get(current, headers=headers, timeout=timeout, stream=True, allow_redirects=False)
        except requests.exceptions.SSLError:
            raise IngestionError("The website's security certificate could not be verified.")
        except requests.Timeout:
            raise IngestionError("The website took too long to respond.")
        except requests.RequestException:
            raise IngestionError("Could not connect to this website.")
        try:
            if resp.is_redirect and resp.headers.get("Location"):
                current = validate_public_url(urljoin(current, resp.headers["Location"]))
                continue
            if resp.status_code in (401, 403, 429):
                raise IngestionError("This website requires a login or blocks automated access, so it cannot be read.")
            if resp.status_code == 404:
                raise IngestionError("The page was not found (404).")
            if resp.status_code >= 400:
                raise IngestionError(f"The website returned an error ({resp.status_code}).")
            declared = resp.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise IngestionError("The page is too large to process.")
            chunks, size = [], 0
            for chunk in resp.iter_content(65536):
                size += len(chunk)
                if size > max_bytes:
                    raise IngestionError("The page is too large to process.")
                chunks.append(chunk)
            ctype = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
            return Fetched(current, ctype, b"".join(chunks))
        finally:
            resp.close()
    raise IngestionError("The website redirected too many times.")


def robots_allows(url: str) -> bool:
    """True if robots.txt permits our user agent (or robots.txt cannot be read)."""
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        res = fetch(robots_url, max_bytes=300_000, timeout=8, max_redirects=2)
        parser = RobotFileParser()
        parser.parse(res.body.decode("utf-8", errors="ignore").splitlines())
        return parser.can_fetch("IntelliDocsAI", url)
    except Exception:  # missing robots.txt, network error, unsafe redirect: do not block
        return True
