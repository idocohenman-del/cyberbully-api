"""Server secrets (JWT signing key, ID-number HMAC key) without anyone typing them.

Order: the environment variable if it is set and long enough; otherwise a random value
created once and kept in a 0600 file NEXT TO THE DATABASE. Keeping it beside the database
means it lives exactly as long as the data it protects: a fresh database gets fresh keys,
and an existing database keeps the keys its ID hashes were made with.

Trade-off: someone who steals the whole data folder gets the key too. Setting the env vars
on the host (Render) is still the stronger option; this is the safe default when they are not.
"""
import json
import logging
import os
import secrets
import threading
from pathlib import Path

log = logging.getLogger(__name__)
_lock = threading.Lock()


def _store_path() -> Path:
    explicit = os.getenv("SECRETS_FILE")
    if explicit:
        return Path(explicit)
    url = os.getenv("DATABASE_URL", "sqlite:///./cyberbully.db")
    if url.startswith("sqlite:///"):
        return Path(url[len("sqlite:///"):]).expanduser().resolve().parent / ".server_secrets.json"
    return Path(".server_secrets.json").resolve()


def get_secret(env_name: str, min_len: int = 32) -> str:
    val = os.getenv(env_name, "")
    if len(val) >= min_len:
        return val
    if val:
        # Set but too short: ignored. Say so loudly (never the value): if someone "fixes" the
        # length later, the key changes and every hash made with the stored key stops matching.
        log.warning("%s is set but shorter than %d characters: IGNORED, using the key stored "
                    "beside the database instead", env_name, min_len)
    path = _store_path()
    with _lock:
        data = {}
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            pass
        except Exception as exc:  # corrupt file: never silently replace keys that hashes depend on
            raise RuntimeError(f"cannot read {path}: {exc}") from exc
        if len(data.get(env_name, "")) < min_len:
            data[env_name] = secrets.token_urlsafe(48)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            # Created 0600 from the start (a write_text + chmod leaves it world-readable for a moment).
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o600)    # a leftover .tmp keeps its old mode under O_CREAT
            with os.fdopen(fd, "w") as fh:
                fh.write(json.dumps(data))
            os.replace(tmp, path)
            log.warning("%s not set: generated one and stored it in %s", env_name, path)
        return data[env_name]
