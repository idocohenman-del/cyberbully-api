"""Call the route functions directly (no HTTP), one fresh DB session per "request".

Works with the real packages and with tests/_fakes. Validation that FastAPI does from
the signature (Query ge/le, request-body parsing) is NOT exercised here; the HTTP
end-to-end tests cover that. Pydantic request models are real in both modes.
"""
import inspect
from contextlib import contextmanager

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from api.database import SessionLocal
from api.dependencies import get_current_user


def _fill_defaults(fn, kw, req=None):
    from api.i18n import get_lang, header_lang
    for name, p in inspect.signature(fn).parameters.items():
        if name in kw or p.default is inspect.Parameter.empty:
            continue
        d = p.default
        if type(d).__name__ == "Depends":
            if getattr(d, "dependency", None) in (get_lang, header_lang):   # Accept-Language
                kw[name] = d.dependency(req)
            continue
        if type(d).__module__.startswith("fastapi") and hasattr(d, "default"):
            v = d.default
            kw[name] = None if v is ... or type(v).__name__ == "PydanticUndefinedType" else v
    return kw


class Api:
    def __init__(self, pushes):
        self.pushes = pushes          # [(device_token, title, body)]

    @contextmanager
    def session(self):
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    def user(self, token, db):
        return get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), db)

    @staticmethod
    def request(ip="127.0.0.1", headers=None):
        from conftest import HAVE_STACK
        from fastapi import Request
        if HAVE_STACK:
            raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
            return Request({"type": "http", "headers": raw, "client": (ip, 1234)})
        return Request(headers=headers, client_host=ip)

    def call(self, fn, token=None, **kw):
        """Runs the route like FastAPI would for its auth dependency: get_current_user, or
        a route-specific one such as child_device_auth("monitor") (device tokens)."""
        params = inspect.signature(fn).parameters
        with self.session() as db:
            try:
                if "db" in params:
                    kw["db"] = db
                req = kw.pop("request", None) or self.request()
                if "request" in params:
                    kw["request"] = req
                if token is not None and "current_user" in params:
                    dep = getattr(params["current_user"].default, "dependency", None)
                    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
                    if dep is None or dep is get_current_user:
                        kw["current_user"] = self.user(token, db)
                    else:
                        kw["current_user"] = dep(request=req, credentials=creds, db=db)
                return fn(**_fill_defaults(fn, kw, req))
            except HTTPException:
                db.rollback()
                raise

    def fail(self, fn, token=None, **kw):
        """Expect an HTTPException; returns (status_code, detail)."""
        with pytest.raises(HTTPException) as ei:
            self.call(fn, token, **kw)
        return ei.value.status_code, ei.value.detail

    # ── DB access for assertions / time travel ────────────────────────────────
    def rows(self, model, *conds):
        with self.session() as db:
            q = db.query(model)
            if conds:
                q = q.filter(*conds)
            return q.all()

    def count(self, model, *conds):
        return len(self.rows(model, *conds))

    def set(self, model, row_id, **values):
        with self.session() as db:
            row = db.query(model).filter(model.id == row_id).first()
            assert row is not None, f"{model.__name__} {row_id} not found"
            for k, v in values.items():
                setattr(row, k, v)
            db.commit()

    def run(self, fn, *a, **kw):
        """Run a plain function that takes a session first (jobs, retention)."""
        with self.session() as db:
            return fn(db, *a, **kw)

    def all_stored_values(self):
        """Every column value of every row in every table, as strings (privacy scans)."""
        from api import models
        out = []
        with self.session() as db:
            for obj in vars(models).values():
                if isinstance(obj, type) and hasattr(obj, "__tablename__"):
                    for row in db.query(obj).all():
                        out += [str(v) for k, v in vars(row).items() if not k.startswith("_") and v is not None]
        return out


# ── domain helpers ───────────────────────────────────────────────────────────

def register(srv, email, role, id_number="000000000", first="Test", password="password123"):
    from api.routers import auth
    from api.schemas import RegisterRequest
    r = srv.call(auth.register, body=RegisterRequest(email=email, password=password, role=role,
                                                     first_name=first, last_name="User",
                                                     id_number=id_number))
    return r


def login(srv, email, password="password123", device=None):
    from api.routers import auth
    from api.schemas import LoginRequest
    return srv.call(auth.login, body=LoginRequest(email=email, password=password, device=device))


def family_with_child(srv, prefix="a", child_id="123456789", fcm="guardian-device"):
    """Guardian + family + registered child + joined child. Returns a dict of tokens and ids."""
    from api.routers import auth, family
    from api.schemas import FamilyJoinRequest, FCMTokenUpdate, RegisteredChildRequest
    g = register(srv, f"{prefix}-guardian@example.com", "guardian", "111111111", "Parent")
    fam = srv.call(family.create_family, g.access_token)
    srv.call(family.add_registered_child, g.access_token,
             body=RegisteredChildRequest(first_name="Kid", last_name="User", id_number=child_id))
    k = register(srv, f"{prefix}-child@example.com", "child", child_id, "Kid")
    srv.call(family.join_family, k.access_token, body=FamilyJoinRequest(invite_code=fam.invite_code))
    if fcm:
        srv.call(auth.update_fcm_token, g.access_token, body=FCMTokenUpdate(fcm_token=fcm))
    return {"g": g.access_token, "k": k.access_token, "g_id": g.user_id, "k_id": k.user_id,
            "family_id": fam.family_id, "invite": fam.invite_code, "g_resp": g, "k_resp": k}


def monitor(srv, child_token, text="u r dumb", app="WhatsApp", sender=None):
    from api.routers import alerts
    from api.schemas import MonitorRequest
    return srv.call(alerts.monitor, child_token, body=MonitorRequest(text=text, source_app=app, sender=sender))


def verdict(*cats, severity=2, prob=0.95):
    return {"prob_bully": prob, "categories": {c: prob for c in cats}, "flagged": list(cats),
            "severity": severity}


SAFE = {"prob_bully": 0.05, "categories": {}, "flagged": [], "severity": 0}
