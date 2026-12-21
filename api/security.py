"""Small security helpers: ID-number protection and a simple rate limiter."""
import hashlib
import hmac
import os
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

# ── Israeli ID numbers ────────────────────────────────────────────────────────
# Stored as an HMAC so they can still be matched (guardian registers a child,
# the child's account has to match) but a database leak doesn't expose them.
# Only the last 3 digits are kept in clear, for display.

from .secrets_store import get_secret

# ID_HMAC_KEY from the environment, else a random one stored beside the database.
# Never the public "dev-only-key" default: that would make the hashes trivially reversible.
_ID_KEY = get_secret("ID_HMAC_KEY").encode()


def id_hash(id_number: str) -> str:
    digits = "".join(ch for ch in (id_number or "") if ch.isdigit())
    if not digits:
        return ""
    return hmac.new(_ID_KEY, digits.encode(), hashlib.sha256).hexdigest()


def id_last3(id_number: str) -> str:
    digits = "".join(ch for ch in (id_number or "") if ch.isdigit())
    return digits[-3:] if digits else ""


def is_hashed(value: str) -> bool:
    return bool(value) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def masked(last3: str) -> str:
    return f"******{last3}" if last3 else ""


# ── rate limiting ─────────────────────────────────────────────────────────────
# One process on Render, so an in-memory sliding window is enough.

_hits: dict = defaultdict(deque)


def client_ip(request: Request) -> str:
    """Render's proxy APPENDS the real client address to X-Forwarded-For, so the last entry is
    trustworthy; the first one is whatever the caller wrote (spoofable)."""
    xff = request.headers.get("x-forwarded-for", "")
    if xff.strip():
        return xff.split(",")[-1].strip()
    return request.client.host if request.client else "?"


def hit(key, limit: int, per_seconds: int) -> None:
    """Count one attempt for `key`; HTTP 429 when the sliding window is full."""
    now = time.monotonic()
    q = _hits[key]
    while q and now - q[0] > per_seconds:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "too many requests, slow down")
    q.append(now)


def rate_limit(bucket: str, limit: int, per_seconds: int):
    def dep(request: Request):
        hit((bucket, client_ip(request)), limit, per_seconds)
    return dep
