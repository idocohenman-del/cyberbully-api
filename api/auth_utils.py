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
TOKEN_TTL_HOURS = int(os.getenv("TOKEN_TTL_HOURS", "72"))              # guardians (v1 used 72h)
# Child phones run unattended and the installed app has no token refresh: a short child token
# silently pauses protection until the child signs in again. 30 days by default.
CHILD_TOKEN_TTL_HOURS = int(os.getenv("CHILD_TOKEN_TTL_HOURS", "720"))

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__truncate_error=False)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_token(user_id: str, role: str) -> str:
    hours   = CHILD_TOKEN_TTL_HOURS if role == "child" else TOKEN_TTL_HOURS
    expire  = datetime.now(timezone.utc) + timedelta(hours=hours)
    payload = {"sub": user_id, "role": role, "exp": expire}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
