"""Password hashing, validation, session tokens and login throttling."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import threading
import time

try:  # bcrypt is the primary algorithm (listed in requirements.txt)
    import bcrypt  # type: ignore
except ImportError:  # pragma: no cover - only if the dependency is missing
    bcrypt = None

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")


def _prehash(password: str) -> bytes:
    # bcrypt only looks at the first 72 bytes and rejects NUL; a SHA-256 prehash avoids both issues.
    return base64.b64encode(hashlib.sha256(password.encode("utf-8")).digest())


def hash_password(password: str) -> str:
    if bcrypt is not None:
        return bcrypt.hashpw(_prehash(password), bcrypt.gensalt(rounds=12)).decode("ascii")
    # Fallback only when bcrypt is not installed: scrypt (also a memory-hard, salted KDF).
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        if stored.startswith("scrypt$"):
            _, salt_b64, dk_b64 = stored.split("$")
            salt, expected = base64.b64decode(salt_b64), base64.b64decode(dk_b64)
            dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
            return hmac.compare_digest(dk, expected)
        if bcrypt is None:
            return False
        return bcrypt.checkpw(_prehash(password), stored.encode("ascii"))
    except Exception:
        return False


# A valid hash used to equalise timing when the e-mail does not exist.
DUMMY_HASH = hash_password("not-a-real-password-" + secrets.token_hex(8))


def validate_password(password: str) -> list[str]:
    errors = []
    if len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
    if len(password) > 128:
        errors.append("Password must be at most 128 characters long.")
    if not re.search(r"[a-z]", password):
        errors.append("Password must contain a lowercase letter.")
    if not re.search(r"[A-Z]", password):
        errors.append("Password must contain an uppercase letter.")
    if not re.search(r"\d", password):
        errors.append("Password must contain a digit.")
    return errors


def validate_email(email: str) -> bool:
    return bool(EMAIL_RE.match(email)) and len(email) <= 254


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Only the SHA-256 of a session token is stored, so a DB leak does not leak live sessions."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class LoginThrottle:
    """In-memory lock-out: 5 failed logins per e-mail within 10 minutes -> locked for 10 minutes."""

    def __init__(self, max_failures: int = 5, window: int = 600) -> None:
        self.max_failures, self.window = max_failures, window
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str) -> list[float]:
        now = time.time()
        recent = [t for t in self._fails.get(key, []) if now - t < self.window]
        self._fails[key] = recent
        return recent

    def is_locked(self, email: str) -> bool:
        with self._lock:
            return len(self._recent(email.lower())) >= self.max_failures

    def record_failure(self, email: str) -> None:
        with self._lock:
            self._recent(email.lower()).append(time.time())

    def reset(self, email: str) -> None:
        with self._lock:
            self._fails.pop(email.lower(), None)


throttle = LoginThrottle()
