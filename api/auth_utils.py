import os
from datetime import datetime, timedelta, timezone
from jose import jwt, JWTError
from passlib.context import CryptContext

import logging
import secrets

from .secrets_store import get_secret

# JWT_SECRET from the environment, else a random one stored beside the database
# (never a guessable default; survives restarts so users stay logged in).
SECRET_KEY = get_secret("JWT_SECRET")
ALGORITHM       = "HS256"
TOKEN_TTL_HOURS = int(os.getenv("TOKEN_TTL_HOURS", "72"))              # guardians
# Child phones run unattended, and apps installed before refresh tokens existed never refresh:
# a short child token silently pauses protection. 30 days by default.
CHILD_TOKEN_TTL_HOURS = int(os.getenv("CHILD_TOKEN_TTL_HOURS", "720"))
# Refresh tokens: the child's phone must stay signed in for monitoring to keep working,
# so sessions slide: every refresh issues a new token valid for another REFRESH_TTL_DAYS.
REFRESH_TTL_DAYS = int(os.getenv("REFRESH_TTL_DAYS", "60"))

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__truncate_error=False)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


_DUMMY_HASH = None


def burn_password_check(plain: str) -> None:
    """Run bcrypt on a dummy hash so 'no such email' takes as long as 'wrong
    password' and response times don't reveal which emails are registered."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = pwd_context.hash("dummy-password-for-timing")
    try:
        pwd_context.verify(plain or "", _DUMMY_HASH)
    except Exception:
        pass


def create_token(user_id: str, role: str, token_version: int = 0) -> str:
    """Access token. `tv` must match users.token_version, so bumping it (password
    change, "log out everywhere", account deletion) revokes every access token."""
    now     = datetime.now(timezone.utc)
    expire  = now + timedelta(hours=CHILD_TOKEN_TTL_HOURS if role == "child" else TOKEN_TTL_HOURS)
    payload = {"sub": user_id, "role": role, "exp": expire, "iat": now,
               "typ": "access", "tv": int(token_version or 0)}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
