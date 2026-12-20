"""Test setup: a throwaway SQLite database and fixed secrets, set BEFORE `api` is imported."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="cbg-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP, 'test.db').as_posix()}"
os.environ["JWT_SECRET"] = "test-secret-" + "x" * 40
os.environ["ID_HMAC_KEY"] = "test-hmac-key"
os.environ["MODEL_DIR"] = str(Path(_TMP, "no-model"))  # no model: the classifier is stubbed per test
os.environ.pop("MODEL_ID", None)
os.environ.pop("ALLOW_UNVERIFIED_JOIN", None)
os.environ["BACKGROUND_JOBS"] = "0"      # no digest/retention thread during tests

from fastapi.testclient import TestClient  # noqa: E402

import api.classifier  # noqa: E402
import api.routers.alerts as alerts_mod  # noqa: E402
import api.routers.checkins as checkins_mod  # noqa: E402
from api import security  # noqa: E402
from api.database import Base, SessionLocal, engine  # noqa: E402
from api.main import app  # noqa: E402

SAFE = {"prob_bully": 0.05, "categories": {}, "flagged": [], "severity": 0}


def verdict(*cats, severity=2, prob=0.95):
    return {"prob_bully": prob, "categories": {c: prob for c in cats}, "flagged": list(cats),
            "severity": severity}


@pytest.fixture
def client(monkeypatch):
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    security._hits.clear()                      # rate limiter state
    monkeypatch.setattr(api.classifier, "classify", lambda text: SAFE)
    pushes = []
    pushes_to = []    # (device token, title): which guardian/child device got each push

    def _push(tok, title, body):
        pushes.append((title, body))
        pushes_to.append((tok, title))
    monkeypatch.setattr(alerts_mod, "send_push", _push)
    monkeypatch.setattr(checkins_mod, "send_push", _push)
    with TestClient(app) as c:
        c.pushes_to = pushes_to
        c.pushes = pushes
        yield c


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.close()


# ── helpers ───────────────────────────────────────────────────────────────────

def register(c, email, role, id_number="000000000", first="Test"):
    r = c.post("/auth/register", json={"email": email, "password": "password123", "role": role,
                                       "first_name": first, "last_name": "User", "id_number": id_number})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def family_with_child(c, prefix="a", child_id="123456789"):
    """Guardian + family + registered child + joined child. Returns (guardian_headers, child_headers)."""
    g = register(c, f"{prefix}-guardian@example.com", "guardian", "111111111", "Parent")
    code = c.post("/family/create", headers=g).json()["invite_code"]
    r = c.post("/family/registered-children", headers=g,
               json={"first_name": "Kid", "last_name": "User", "id_number": child_id})
    assert r.status_code == 201, r.text
    k = register(c, f"{prefix}-child@example.com", "child", child_id, "Kid")
    r = c.post("/family/join", headers=k, json={"invite_code": code})
    assert r.status_code == 200, r.text
    c.put("/auth/fcm-token", headers=g, json={"fcm_token": "guardian-device"})
    return g, k
