"""Fake passlib CryptContext: salted PBKDF2 with few rounds (tests only)."""
import hashlib
import hmac
import os


class CryptContext:
    def __init__(self, schemes=None, deprecated=None, **kw):
        self.calls = 0

    def hash(self, secret):
        salt = os.urandom(8).hex()
        return f"fake$${salt}$" + hashlib.pbkdf2_hmac("sha256", secret.encode(), salt.encode(), 1000).hex()

    def verify(self, secret, hashed):
        self.calls += 1
        try:
            _, _, salt, digest = hashed.split("$")
        except (ValueError, AttributeError):
            raise ValueError("hash could not be identified")
        cand = hashlib.pbkdf2_hmac("sha256", (secret or "").encode(), salt.encode(), 1000).hex()
        return hmac.compare_digest(cand, digest)
