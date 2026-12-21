# Minimal fakes (only used when the real packages are missing)

`tests/conftest.py` puts this folder first on `sys.path` ONLY if `fastapi`, `sqlalchemy`,
`jose`, `passlib` or `httpx` cannot be imported (e.g. a sandbox without them). On a
machine with `pip install -r requirements.txt pytest httpx` the real packages are used
and this folder is ignored.

They implement just enough for the `tests/test_direct_*.py` tests, which call the route
functions directly (no HTTP): an in-memory SQLAlchemy subset (query/filter/order_by/
limit/first/all/count/delete/update, NULL semantics, autoflush off, naive datetimes
after commit like SQLite), FastAPI decorators/HTTPException/Depends/Query, HS256 JWT,
and a fast password hash. The HTTP end-to-end tests (`test_api.py`, `test_v3_api.py`)
are skipped in that mode.
