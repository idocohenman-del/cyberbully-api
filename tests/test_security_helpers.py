"""ID-number protection (id_hash, id_last3, masked, is_hashed) and api/secrets_store.py
(env var or a random key persisted 0600 beside the database)."""
import hashlib
import hmac
import importlib
import json
import logging
import os
import stat
import sys

import pytest

from api import secrets_store, security


# ── ID numbers ───────────────────────────────────────────────────────────────

def test_id_hash_normalises_digits_and_is_keyed():
    h = security.id_hash("123456789")
    assert security.is_hashed(h)
    assert security.id_hash("123-456-789") == security.id_hash(" 123 456 789 ") == h
    assert security.id_hash("123456780") != h
    assert h != hashlib.sha256(b"123456789").hexdigest()            # keyed, not a plain hash
    assert h == hmac.new(security._ID_KEY, b"123456789", hashlib.sha256).hexdigest()


def test_id_hash_empty_and_non_digits():
    assert security.id_hash("") == security.id_hash(None) == security.id_hash("abc") == ""


def test_id_last3_and_masked():
    assert security.id_last3("123-456-789") == "789"
    assert security.id_last3("12") == "12" and security.id_last3("") == ""
    assert security.masked("789") == "******789" and security.masked("") == ""


def test_is_hashed():
    assert security.is_hashed("a" * 64)
    assert not security.is_hashed("A" * 64) and not security.is_hashed("123456789")
    assert not security.is_hashed("") and not security.is_hashed(None)


def test_id_key_is_never_the_old_public_default():
    assert security._ID_KEY != b"dev-only-key" and len(security._ID_KEY) >= 32


# ── secrets_store ────────────────────────────────────────────────────────────

@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.delenv("SECRETS_FILE", raising=False)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'db' / 'app.db').as_posix()}")
    for k in ("CBG_TEST_A", "CBG_TEST_B"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path / "db" / ".server_secrets.json"


def test_env_var_wins_when_long_enough(store, monkeypatch):
    monkeypatch.setenv("CBG_TEST_A", "e" * 32)
    assert secrets_store.get_secret("CBG_TEST_A") == "e" * 32
    assert not store.exists()


def test_generated_secret_persists_beside_database(store):
    a = secrets_store.get_secret("CBG_TEST_A")
    assert len(a) >= 32 and store.exists()
    assert secrets_store.get_secret("CBG_TEST_A") == a          # same value next start
    b = secrets_store.get_secret("CBG_TEST_B")
    assert b != a and json.loads(store.read_text()) == {"CBG_TEST_A": a, "CBG_TEST_B": b}
    assert not store.with_suffix(".tmp").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_secrets_file_is_0600(store):
    secrets_store.get_secret("CBG_TEST_A")
    assert stat.S_IMODE(store.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_secret_never_on_disk_readable_by_others(store, monkeypatch):
    """Even for a moment: the temp file must be created 0600, not chmod-ed after the write."""
    seen = []
    real_replace = os.replace

    def spy_replace(src, dst):
        seen.append(stat.S_IMODE(os.stat(src).st_mode))
        return real_replace(src, dst)

    real_chmod = os.chmod

    def spy_chmod(p, mode, *a, **k):
        seen.append(stat.S_IMODE(os.stat(p).st_mode))      # mode BEFORE the chmod
        return real_chmod(p, mode, *a, **k)
    monkeypatch.setattr(os, "replace", spy_replace)
    monkeypatch.setattr(os, "chmod", spy_chmod)
    old = os.umask(0)
    try:
        secrets_store.get_secret("CBG_TEST_A")
    finally:
        os.umask(old)
    assert seen and all(m & 0o077 == 0 for m in seen), [oct(m) for m in seen]


def test_corrupt_store_raises_instead_of_replacing_keys(store):
    store.parent.mkdir(parents=True)
    store.write_text("{not json")
    with pytest.raises(RuntimeError):
        secrets_store.get_secret("CBG_TEST_A")
    assert store.read_text() == "{not json"


def test_short_stored_value_is_regenerated(store):
    store.parent.mkdir(parents=True)
    store.write_text(json.dumps({"CBG_TEST_A": "short", "CBG_TEST_B": "k" * 40}))
    a = secrets_store.get_secret("CBG_TEST_A")
    assert len(a) >= 32 and json.loads(store.read_text())["CBG_TEST_B"] == "k" * 40


def test_secrets_file_override(tmp_path, monkeypatch):
    f = tmp_path / "custom" / "s.json"
    monkeypatch.setenv("SECRETS_FILE", str(f))
    monkeypatch.delenv("CBG_TEST_A", raising=False)
    secrets_store.get_secret("CBG_TEST_A")
    assert f.exists()


def test_short_env_var_is_reported_not_silently_ignored(store, monkeypatch, caplog):
    """An ID_HMAC_KEY set on Render but shorter than 32 chars is ignored. The log must say so
    clearly, otherwise someone 'fixes' the length later and every stored ID hash stops matching."""
    monkeypatch.setenv("CBG_TEST_A", "too-short")
    caplog.set_level(logging.WARNING)
    v = secrets_store.get_secret("CBG_TEST_A")
    assert v != "too-short"
    assert "too short" in caplog.text.lower() or "shorter than" in caplog.text.lower()
    assert "too-short" not in caplog.text                     # never log the secret itself


def test_postgres_url_falls_back_to_cwd(monkeypatch, tmp_path):
    monkeypatch.delenv("SECRETS_FILE", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db")
    monkeypatch.chdir(tmp_path)
    assert secrets_store._store_path() == (tmp_path / ".server_secrets.json").resolve()
