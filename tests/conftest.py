"""Test setup: a throwaway SQLite database and fixed secrets, set BEFORE `api` is imported.

Two modes:
  * real stack (fastapi, sqlalchemy, python-jose, passlib, httpx installed): everything runs,
    including the HTTP end-to-end files test_api.py / test_v3_api.py;
  * no stack (a sandbox without those packages): tests/_fakes/ is put on sys.path. The
    HTTP end-to-end files run through a fake TestClient (an approximation of FastAPI) on an
    in-memory fake database, the two migration tests are skipped, and the test_direct_*.py
    files call the route functions directly.
"""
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
os.environ["ID_HMAC_KEY"] = "test-hmac-key-" + "y" * 40   # >= 32 chars, else secrets_store ignores it
os.environ["MODEL_DIR"] = str(Path(_TMP, "no-model"))  # no model: the classifier is stubbed per test
os.environ.pop("MODEL_ID", None)
os.environ.pop("ALLOW_UNVERIFIED_JOIN", None)
os.environ.pop("SECRETS_FILE", None)
os.environ["BACKGROUND_JOBS"] = "0"      # no digest/retention thread during tests

try:
    import fastapi.testclient  # noqa: F401
    import httpx  # noqa: F401
    import jose  # noqa: F401
    import passlib  # noqa: F401
    import sqlalchemy  # noqa: F401
    HAVE_STACK = True
except ImportError:
    HAVE_STACK = False
    for _m in [m for m in sys.modules if m.split(".")[0] in ("fastapi", "sqlalchemy", "jose", "passlib")]:
        del sys.modules[_m]
    sys.path.insert(0, str(Path(__file__).resolve().parent / "_fakes"))

E2E_FILES = {"test_api.py", "test_v3_api.py", "test_round3_api.py"}


def pytest_report_header(config):
    return ("cyberbully tests: REAL stack (fastapi/sqlalchemy)" if HAVE_STACK else
            "cyberbully tests: FAKE stack (tests/_fakes): HTTP tests run through a fake TestClient; "
            "migration tests skipped")


def pytest_collection_modifyitems(config, items):
    if HAVE_STACK:
        return
    skip = pytest.mark.skip(reason="starts the real app in a subprocess on a real SQLite file: needs "
                                   "fastapi, sqlalchemy, python-jose, passlib and httpx")
    for item in items:
        if Path(str(item.fspath)).name in E2E_FILES and "migration" in item.name:
            item.add_marker(skip)


from fastapi.testclient import TestClient  # noqa: E402  (real, or tests/_fakes/fastapi/testclient.py)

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

    def _push(tok, title, body, data=None):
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


# ── direct-call harness (tests/test_direct_*.py; runs with real or fake packages) ──

@pytest.fixture
def srv(monkeypatch):
    from directlib import Api
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    security._hits.clear()
    getattr(alerts_mod, "_seen", {}).clear()     # batch-monitor resend cache
    monkeypatch.setattr(api.classifier, "classify", lambda text: SAFE)
    pushes = []
    monkeypatch.setattr(alerts_mod, "send_push",
                        lambda tok, title, body, data=None: pushes.append((tok, title, body)))
    monkeypatch.setattr(checkins_mod, "send_push",
                        lambda tok, title, body, data=None: pushes.append((tok, title, body)))
    a_data = []     # the `data` of each alert push (tests/test_direct_get_alert.py)
    _orig = alerts_mod.send_push

    def _push_with_data(tok, title, body, data=None):
        a_data.append(data)
        _orig(tok, title, body, data=data)
    monkeypatch.setattr(alerts_mod, "send_push", _push_with_data)
    a = Api(pushes)
    a.push_data = a_data

    def classify_with(fn):
        monkeypatch.setattr(api.classifier, "classify", fn)
    a.classify_with = classify_with
    yield a
