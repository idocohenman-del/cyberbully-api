"""Fake TestClient: dispatches requests straight to the recorded route functions.

An APPROXIMATION of FastAPI, good enough to run tests/test_api.py, test_v3_api.py and
test_round3_api.py where FastAPI is not installed: path params, JSON bodies parsed into the
endpoint's pydantic models (422 on ValidationError), query params with int/bool coercion and
Query(ge/le) checks, nested Depends (generator dependencies closed after the request),
route-level dependencies (rate limits), HTTPBearer, response_model serialisation, and a
minimal /openapi.json. The real run (`pip install -r requirements.txt pytest httpx`) is
authoritative.
"""
import asyncio
import inspect
import json
import re
import typing
from datetime import date, datetime
from urllib.parse import parse_qsl, urlsplit

from pydantic import BaseModel, TypeAdapter, ValidationError

from . import HTTPException, Request, params


class _Resp:
    def __init__(self, status_code, data):
        self.status_code = status_code
        self._data = data
        self.text = json.dumps(data, default=str)
        self.headers = {"content-type": "application/json"}

    def json(self):
        return json.loads(self.text)


def _encode(v):
    if isinstance(v, BaseModel):
        return v.model_dump(mode="json")
    if isinstance(v, dict):
        return {k: _encode(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_encode(x) for x in v]
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def _template_regex(path):
    return re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", path) + "$")


def _is_model(ann):
    return inspect.isclass(ann) and issubclass(ann, BaseModel)


def _coerce(value, ann, name):
    origin = typing.get_origin(ann)
    if origin is typing.Union:
        args = [a for a in typing.get_args(ann) if a is not type(None)]
        ann = args[0] if args else str
    if ann is int:
        try:
            return int(value)
        except ValueError:
            raise _Invalid(name, "Input should be a valid integer")
    if ann is bool:
        return str(value).lower() in ("1", "true", "yes", "on")
    if ann is float:
        return float(value)
    return value


class _Invalid(Exception):
    def __init__(self, field, msg):
        self.detail = [{"loc": ["query", field], "msg": msg, "type": "value_error"}]


class TestClient:
    __test__ = False

    def __init__(self, app, **kw):
        self.app = app

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    # ── public API ────────────────────────────────────────────────────────────
    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)

    def put(self, url, **kw):
        return self.request("PUT", url, **kw)

    def delete(self, url, **kw):
        return self.request("DELETE", url, **kw)

    def patch(self, url, **kw):
        return self.request("PATCH", url, **kw)

    def request(self, method, url, json=None, headers=None, params=None, data=None, **kw):
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query.update({k: str(v) for k, v in (params or {}).items()})
        path = parts.path
        if method == "GET" and path == "/openapi.json":
            return _Resp(200, self._openapi())
        route, pathp = None, {}
        for r in self.app.routes:
            m = _template_regex(r.path).match(path)
            if m and method in r.methods:
                route, pathp = r, m.groupdict()
                break
        if route is None:
            allowed = any(_template_regex(r.path).match(path) for r in self.app.routes)
            return _Resp(405 if allowed else 404, {"detail": "Method Not Allowed" if allowed else "Not Found"})
        req = Request(headers=headers or {}, client_host="testclient")
        cleanups = []
        try:
            for d in route.dependencies:
                self._call(d.dependency, req, pathp, query, json, cleanups)
            result = self._call(route.endpoint, req, pathp, query, json, cleanups)
            status = route.kw.get("status_code", 200)
            rm = route.kw.get("response_model")
            if rm is not None:
                ta = TypeAdapter(rm)
                result = ta.dump_python(ta.validate_python(_encode_models(result), from_attributes=True),
                                        mode="json")
            return _Resp(status, _encode(result))
        except HTTPException as exc:
            handler = self._handler_for(exc)
            if handler is not None:          # app.exception_handler(...) (api/errors.py)
                out = handler(req, exc)
                if inspect.iscoroutine(out):
                    out = asyncio.run(out)
                resp = _Resp(out.status_code, out.content)
                resp.headers.update({k.lower(): v for k, v in (out.headers or {}).items()})
                return resp
            resp = _Resp(exc.status_code, {"detail": exc.detail})
            resp.headers.update({k.lower(): v for k, v in (exc.headers or {}).items()})
            return resp
        except ValidationError as exc:
            return _Resp(422, {"detail": json_safe(exc.errors())})
        except _Invalid as exc:
            return _Resp(422, {"detail": exc.detail})
        finally:
            for gen in reversed(cleanups):
                try:
                    next(gen)
                except StopIteration:
                    pass

    def _handler_for(self, exc):
        handlers = getattr(self.app, "exception_handlers", {}) or {}
        for cls in type(exc).__mro__:
            if cls in handlers:
                return handlers[cls]
        return None

    # ── dependency injection ─────────────────────────────────────────────────
    def _call(self, fn, req, pathp, query, body, cleanups):
        kwargs = {}
        try:
            hints = typing.get_type_hints(fn)
        except Exception:
            hints = {}
        for name, p in inspect.signature(fn).parameters.items():
            ann = hints.get(name, p.annotation)
            d = p.default
            if isinstance(d, params.Depends):
                dep = d.dependency
                if inspect.isfunction(dep) or inspect.ismethod(dep):
                    kwargs[name] = self._call(dep, req, pathp, query, body, cleanups)
                else:
                    kwargs[name] = self._call_obj(dep, req, pathp, query, body, cleanups)
            elif ann is Request or name == "request":
                kwargs[name] = req
            elif name in pathp:
                kwargs[name] = _coerce(pathp[name], ann, name)
            elif _is_model(ann):
                kwargs[name] = ann.model_validate(body if body is not None else {})
            elif isinstance(d, params.Body):
                if body is None and d.default is ...:
                    raise _Invalid(name, "Field required")
                kwargs[name] = body if body is not None else d.default
            else:
                default = d.default if isinstance(d, params.Query) else d
                if name in query:
                    v = _coerce(query[name], ann, name)
                    if isinstance(d, params.Query):
                        ge, le = d.kw.get("ge"), d.kw.get("le")
                        if ge is not None and v < ge or le is not None and v > le:
                            raise _Invalid(name, f"Input should be between {ge} and {le}")
                    kwargs[name] = v
                elif default is inspect.Parameter.empty or default is ...:
                    raise _Invalid(name, "Field required")
                else:
                    kwargs[name] = default
        out = fn(**kwargs)
        if inspect.isgenerator(out):
            val = next(out)
            cleanups.append(out)
            return val
        return out

    def _call_obj(self, obj, req, pathp, query, body, cleanups):
        # class instances used as dependencies (HTTPBearer): called with the request
        if hasattr(obj, "auto_error"):
            return obj(req)
        return self._call(obj, req, pathp, query, body, cleanups)

    def _openapi(self):
        paths = {}
        for r in self.app.routes:
            for m in r.methods:
                paths.setdefault(r.path, {})[m.lower()] = {"summary": r.endpoint.__name__}
        return {"openapi": "3.1.0", "paths": paths}


def _encode_models(v):
    return v


def json_safe(errors):
    out = []
    for e in errors:
        e = dict(e)
        e.pop("ctx", None)
        e.pop("url", None)
        e["loc"] = ["body", *e.get("loc", ())]
        out.append(e)
    return out
