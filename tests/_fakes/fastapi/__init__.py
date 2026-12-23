"""Fake FastAPI: decorators record routes and return the function unchanged."""
from . import params, status  # noqa: F401


class HTTPException(Exception):
    def __init__(self, status_code, detail=None, headers=None):
        super().__init__(status_code, detail)
        self.status_code, self.detail, self.headers = status_code, detail, headers


class Request:
    def __init__(self, headers=None, client_host="127.0.0.1"):
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.client = type("C", (), {"host": client_host})()
        self.state = type("State", (), {})()


def Depends(dependency=None, *, use_cache=True):   # noqa: N802
    return params.Depends(dependency)


def Query(default=..., **kw):   # noqa: N802
    return params.Query(default, **kw)


def Body(default=..., **kw):    # noqa: N802
    return params.Body(default, **kw)


class _Route:
    def __init__(self, method, path, endpoint, kw):
        self.path, self.methods, self.endpoint, self.kw = path, {method}, endpoint, kw
        self.dependencies = kw.get("dependencies") or []


class APIRouter:
    def __init__(self, prefix="", tags=None, **kw):
        self.prefix, self.routes = prefix, []

    def api_route(self, path, methods, **kw):
        def deco(fn):
            for m in methods:
                self.routes.append(_Route(m.upper(), self.prefix + path, fn, kw))
            return fn
        return deco

    def get(self, path, **kw):
        return self.api_route(path, ["GET"], **kw)

    def post(self, path, **kw):
        return self.api_route(path, ["POST"], **kw)

    def put(self, path, **kw):
        return self.api_route(path, ["PUT"], **kw)

    def delete(self, path, **kw):
        return self.api_route(path, ["DELETE"], **kw)

    def patch(self, path, **kw):
        return self.api_route(path, ["PATCH"], **kw)


class FastAPI(APIRouter):
    def __init__(self, title="", description="", version="", lifespan=None, **kw):
        super().__init__()
        self.title, self.version, self.router = title, version, self
        self.router.lifespan_context = lifespan
        self.exception_handlers = {}

    def exception_handler(self, exc_class):
        def deco(fn):
            self.exception_handlers[exc_class] = fn
            return fn
        return deco

    def add_middleware(self, cls, **kw):     # the fake TestClient does not run middleware
        self.middleware = getattr(self, "middleware", []) + [(cls, kw)]

    def add_exception_handler(self, exc_class, fn):
        self.exception_handlers[exc_class] = fn

    def include_router(self, router, prefix=""):
        self.routes.extend(router.routes)
