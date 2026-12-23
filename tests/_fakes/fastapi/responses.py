"""Fake fastapi.responses: just enough for exception handlers (api/errors.py)."""


class JSONResponse:
    def __init__(self, content=None, status_code=200, headers=None, **kw):
        self.content, self.status_code, self.headers = content, status_code, dict(headers or {})
