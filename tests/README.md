# API tests

They run against a throwaway SQLite database and a stubbed classifier, so no model
and no internet are needed. Nothing touches the real database or Render.

## Run on Windows (PowerShell), from the project folder

```powershell
cd C:\B.Sc\Projects\CyberBullying_2.0
git pull
git checkout v2-server-decides
.\.venv\Scripts\Activate.ps1
pip install pytest httpx        # once; httpx is what FastAPI's TestClient uses
python -m pytest tests -q
```

All tests should pass. If one fails, copy the output and send it over.

What is covered: register/login (case-insensitive email), password rules, family join
(rejected without a registered ID, client "skip" flag ignored), ID numbers stored as
HMAC and shown masked, `POST /alerts/monitor` (safe messages not stored, flagged ones
trimmed to 280 chars, push cooldown, severity 3 always pushes, same sender 3x escalates),
the old `POST /alerts` ignoring the phone's verdict, `GET /alerts` response shape
(including rows from the old server), read/delete limited to your own family, and
migrating an old v1 database file.
