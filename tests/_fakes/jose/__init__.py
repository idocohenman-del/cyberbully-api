"""Fake python-jose: HS256 JWT with exp check, stdlib only."""
import base64
import hashlib
import hmac
import json
import time
from datetime import datetime


class JWTError(Exception):
    pass


class ExpiredSignatureError(JWTError):
    pass


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class jwt:   # noqa: N801  (module-like namespace, as in jose)
    @staticmethod
    def encode(claims, key, algorithm="HS256"):
        if algorithm != "HS256":
            raise JWTError("fake jose only does HS256")
        c = {k: (int(v.timestamp()) if isinstance(v, datetime) else v) for k, v in claims.items()}
        head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
        body = _b64(json.dumps(c, separators=(",", ":")).encode())
        sig = hmac.new(key.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
        return f"{head}.{body}.{_b64(sig)}"

    @staticmethod
    def decode(token, key, algorithms=None):
        try:
            head, body, sig = token.split(".")
            header = json.loads(_unb64(head))
            claims = json.loads(_unb64(body))
        except Exception as exc:
            raise JWTError(f"malformed token: {exc}")
        if header.get("alg") not in (algorithms or ["HS256"]) or header.get("alg") != "HS256":
            raise JWTError("algorithm not allowed")
        good = hmac.new(key.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(good, _unb64(sig)):
            raise JWTError("signature verification failed")
        if "exp" in claims and time.time() >= float(claims["exp"]):
            raise ExpiredSignatureError("token expired")
        return claims
