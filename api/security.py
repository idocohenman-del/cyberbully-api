"""Small security helpers: ID-number protection and a simple rate limiter."""
import hashlib
import hmac
import os
import time
from collections import defaultdict, deque

from fastapi import Request
from .errors import ApiError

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

from .crypto_util import client_ip  # noqa: E402

TRUSTED_PROXY_HOPS = int(os.getenv("TRUSTED_PROXY_HOPS", "1"))   # Render: one proxy appends the real client IP   # see crypto_util.client_ip
_hits: dict = defaultdict(deque)
_last_sweep = [0.0]


def _sweep(now: float, max_age: int = 3600):
    """Drop idle keys so the dict does not grow forever (every IP ever seen)."""
    if now - _last_sweep[0] < 300:
        return
    _last_sweep[0] = now
    for key in [k for k, q in _hits.items() if not q or now - q[-1] > max_age]:
        _hits.pop(key, None)


def is_limited(bucket: str, key: str, limit: int, per_seconds: int) -> bool:
    """True if (bucket, key) already has `limit` hits in the window. Does not count a hit."""
    now = time.monotonic()
    q = _hits[(bucket, key)]
    while q and now - q[0] > per_seconds:
        q.popleft()
    return len(q) >= limit


def hit(bucket: str, key: str, limit: int, per_seconds: int) -> bool:
    """Count one request for (bucket, key). False = over the limit (not counted)."""
    now = time.monotonic()
    _sweep(now)
    q = _hits[(bucket, key)]
    while q and now - q[0] > per_seconds:
        q.popleft()
    if len(q) >= limit:
        return False
    q.append(now)
    return True


def retry_after(bucket: str, key: str, per_seconds: int) -> int:
    """Whole seconds until the oldest hit of (bucket, key) leaves the window (>= 1)."""
    q = _hits.get((bucket, key))
    if not q:
        return 1
    return max(1, int(per_seconds - (time.monotonic() - q[0])) + 1)


def reset(bucket: str, key: str) -> None:
    """Forget the hits of (bucket, key), e.g. failed logins after a correct one."""
    _hits.pop((bucket, key), None)


def rate_limit(bucket: str, limit: int, per_seconds: int):
    def dep(request: Request):
        ip = client_ip(request.headers.get("x-forwarded-for"),
                       request.client.host if request.client else "?", TRUSTED_PROXY_HOPS)
        if not hit(bucket, ip, limit, per_seconds):
            raise ApiError(429, "too many requests, slow down", "rate_limited",
                           headers={"Retry-After": str(retry_after(bucket, ip, per_seconds))})
    return dep
