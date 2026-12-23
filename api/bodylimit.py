"""Refuse oversized request bodies before they are read into memory (plain ASGI middleware).

The biggest legitimate body is POST /alerts/monitor/batch: 50 x 2000 characters, at most
~400 KB of UTF-8 even in emoji. MAX_BODY_BYTES (default 1 MB) leaves room for that.

  * Content-Length over the limit -> 413 {"detail": "request body too large", "code": "payload_too_large"}
  * no Content-Length (chunked) -> the body is counted while it streams; past the limit the
    app sees a client disconnect and the request is dropped.
"""
import json
import os

MAX_BODY_BYTES = int(os.getenv("MAX_BODY_BYTES", str(1024 * 1024)))
TOO_LARGE = {"detail": "request body too large", "code": "payload_too_large"}


class BodySizeLimit:
    def __init__(self, app, max_bytes: int = None):
        self.app = app
        self.max_bytes = MAX_BODY_BYTES if max_bytes is None else max_bytes

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        length = None
        for k, v in scope.get("headers") or []:
            if k.lower() == b"content-length":
                try:
                    length = int(v)
                except ValueError:
                    length = None
                break
        if length is not None and length > self.max_bytes:
            return await _reject(send)

        seen = [0]

        async def counted():
            msg = await receive()
            if msg.get("type") == "http.request":
                seen[0] += len(msg.get("body") or b"")
                if seen[0] > self.max_bytes:
                    return {"type": "http.disconnect"}
            return msg
        return await self.app(scope, counted, send)


async def _reject(send):
    body = json.dumps(TOO_LARGE).encode()
    await send({"type": "http.response.start", "status": 413,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})
