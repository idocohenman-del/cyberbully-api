"""Pure helpers for opaque tokens and client IPs (no FastAPI import; unit-tested)."""
import hashlib
import hmac
import secrets


def new_token(nbytes: int = 48) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """Refresh tokens and invite codes are stored as SHA-256: they are long random
    values, so no salt or slow hash is needed, and a DB leak does not leak sessions."""
    return hashlib.sha256((token or "").encode()).hexdigest()


def same_hash(a: str, b: str) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a, b)


def new_code(length: int = 10) -> str:
    """Human-typeable code without look-alike characters (no 0/O, 1/I/L)."""
    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def client_ip(forwarded_for, peer: str, trusted_hops: int = 0) -> str:
    """The caller's IP for rate limiting.

    trusted_hops = 0: the FIRST X-Forwarded-For entry. The caller can write that entry,
    so a fake header gets around the rate limits (only for local runs without a proxy).
    trusted_hops = N: each trusted proxy appends the address it saw, so the real
    client is the Nth entry from the right. Set TRUSTED_PROXY_HOPS only after
    checking how many proxies sit in front of the app (see docs/FEATURES.md):
    too high a number makes everyone share one proxy IP and one rate limit."""
    parts = [p.strip() for p in (forwarded_for or "").split(",") if p.strip()]
    if not parts:
        return peer or "?"
    if trusted_hops <= 0:
        return parts[0]
    return parts[-trusted_hops] if len(parts) >= trusted_hops else parts[0]
