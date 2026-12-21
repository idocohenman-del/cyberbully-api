# Test report: CyberBully Guard backend (branch `tests-suite`, 2026-12-21)

Branch `tests-suite` = `app-features` (Round 3, `8c032e3`) + `origin/main` (`2299961`, what is
deployed) merged, plus the tests. Both merges were clean. Tests target that combined state,
because that is what ships when `app-features` goes to production.

## 1. What ran here, and the results

This sandbox has no fastapi, sqlalchemy, python-jose, passlib, httpx, torch or transformers
(and installs are off). `tests/conftest.py` now detects this and puts `tests/_fakes/` on the path:

- an in-memory SQLAlchemy subset with SQL NULL rules, autoflush off, column defaults applied at
  flush, and naive datetimes after commit (like SQLite);
- a fake FastAPI with a fake `TestClient` that sends each request straight to the route function.
  It parses path, query and body (422 on bad input), resolves `Depends` (including the rate limits
  and `child_device_auth`), applies `HTTPBearer` and `response_model`, and serves `/openapi.json`;
- HS256 JWT (stdlib only) and a fast password hash.

On a machine that has the real packages, `tests/_fakes/` is never used.

**Command:** `python3 -m pytest tests -q -p no:cacheprovider`
**Result:** **391 passed, 2 skipped, 6 xfailed** (Python 3.13, about 1 s).

- The 2 skipped tests are the migration tests. They start the real app in a subprocess on a real SQLite file.
- Each of the 6 xfails is a confirmed bug. They are written as `xfail(strict=True)` tests, so a fix turns them into XPASS, which fails the run. Remove the marker when that happens.

| File | Result | What it covers |
|---|---|---|
| test_api.py (existing, HTTP) | 13 passed, 1 skipped | v2: register/login, join, ID hashing, monitor, cooldown, repeat, old endpoint, scoping |
| test_v3_api.py (existing, HTTP) | 28 passed, 1 skipped | v3 sessions, workflow, settings, co-guardians, check-ins, reports, delete/export |
| test_round3_api.py (existing, HTTP) | 17 passed | Round 3 devices, batch, help alias, health, catch-up, coach, insights, openapi |
| test_predictor.py, test_v3_logic.py, test_round3_logic.py (existing) | 22 + 43 + 20 passed | pure logic |
| **test_direct_auth.py (new)** | 22 passed, 2 xfailed | register/login, user enumeration, JWT checks, refresh rotation and reuse, 10-session cap, logout, password change, sessions, rate limiter and XFF |
| **test_direct_family.py (new)** | 19 passed | join verification, invite rotation, co-guardian flows, cross-family isolation for every guardian route |
| **test_direct_alerts.py (new)** | 30 passed, 1 xfailed | server decides, 280-char trim, safe messages never stored, repeat escalation, cooldown, quiet hours, workflow and feedback opt-in, filters and paging, retention, digest, classify, no message text in logs |
| **test_direct_checkins_reports_account.py (new)** | 13 passed, 1 xfailed | check-ins, help button, wellbeing, delete account, export |
| **test_direct_round3.py (new)** | 21 passed, 2 xfailed | device tokens (scopes, hashing, revocation, 3-phone cap), heartbeat and health, batch (dedupe, posted_at, partial failure), /alerts/help, catch-up, school hours, coach and insights |
| **test_security_helpers.py (new)** | 14 passed | id_hash, masked, is_hashed; secrets_store (env var, persistence, 0600 and never world-readable, corrupt file, short env key) |
| **test_predictor_onnx.py (new)** | 16 passed | ONNX path with fake onnxruntime/tokenizers, no torch or transformers import, sigmoid/softmax, thresholds, truncation keeps `</s>`, padding, clean() |
| **test_start_sh.py (new)** | 9 passed | `bash -n`, onnx/safetensors skip, Drive download into MODEL_DIR, old-gdown subfolder flattening, MODEL_ID, gdown failure stops boot |
| **test_classifier_module.py (new)** | 5 passed | model id normalising, /health hides the path, 503 type, retry after a failed load, no token in errors |
| **test_routes_contract.py (new)** | 99 passed | every documented route exists; every route the app calls exists; app status words |

**Sanity check of the harness (mutation test).** I planted 8 bugs one at a time and the suite
caught every one, failing 1 to 7 tests each:
- trim limit 300;
- alert lookup without the family filter;
- REPEAT_COUNT 4;
- token_version check removed;
- an already-linked registration can be reused;
- feedback text stored without opt-in;
- message text in the log line;
- safe messages stored.

The existing HTTP tests had never run anywhere before. They ran here through the fake client and
all pass. Treat that as a strong hint, not proof: the real run below is what counts.

Static checks:
- `py_compile` passes on all 95 tracked .py files.
- No syntax or stdlib feature newer than Python 3.10 is used. The Dockerfile uses `python:3.10-slim`. I checked with `ast feature_version=(3,10)` plus a PEP 701 f-string scan.
- Unused imports in `api/auth_utils.py` (`JWTError`, `logging`, `secrets`). Trivial.

## 2. Run on Ido's PC (authoritative)

```powershell
cd C:\B.Sc\Projects\CyberBullying_2.0
git fetch origin
git checkout tests-suite
.\.venv\Scripts\Activate.ps1
pip install -r api\requirements.txt pytest httpx numpy
python -m pytest tests -q
```

Expect the same counts: 393 collected, 6 xfailed. With the real packages the 2 migration tests
run too.

- `test_start_sh.py` and the two 0600 permission tests skip on Windows. To run them, use WSL or Linux.
- With real bcrypt the run takes about 30-60 s.
- If anything fails only on the PC, it is a gap in the fakes or a real FastAPI/SQLAlchemy difference. Send the output.

Flutter tests (not run, no SDK here): copy `flutter_tests\*.dart` into the app's `test\` folder,
then run `flutter test`. See `flutter_tests/README.md`. Two of those tests check the
app/server contract.

## 3. Bugs, by severity

### High
1. **OPS-1: child protection pauses daily in production right now.**
   - Where: `api/auth_utils.py:15` on main.
   - `TOKEN_TTL_HOURS` defaults to 24 (v1 used 72). The installed app has no refresh. On a 401, Pipeline.kt holds the queue until the child signs in again.
   - Fix now: set `TOKEN_TTL_HOURS=720` (or at least 72) in the Render environment.
   - Fix for good: ship Round 3 device tokens together with the app's refresh handling.
2. **BUG-BATCH-1: push storm for queued batches.**
   - Where: `api/routers/alerts.py:147-149`.
   - The cooldown looks for pushed alerts with `timestamp >= now-5min`. Batch alerts are stamped with the phone's `posted_at`, up to 24 h old.
   - Result: a queued batch of N insults from one app sends N pushes. Measured: 6 messages gave 6 pushes.
   - Fix: add a `pushed_at` column and use it for the cooldown, or push at most once per batch.
   - Test: `test_direct_round3::test_batch_of_late_messages_does_not_push_storm`.
3. **BUG-SEC-1: unlimited password guessing.**
   - Where: `api/routers/auth.py:80` (login), with the limiter key from `api/crypto_util.py:39`.
   - Login is limited per "IP" only. With `TRUSTED_PROXY_HOPS=0` (the default) that IP is the first X-Forwarded-For entry, which the caller writes.
   - Fix: inside `login()`, also count attempts per email (e.g. `security.hit("login_email", email, 20, 900)`, then 429). Set `TRUSTED_PROXY_HOPS=1` once Render's header is checked.
   - Test: `test_password_guessing_limited_per_account`.

### Medium
4. **BUG-AUTH-1: old refresh token survives "log out everywhere".**
   - Where: `api/routers/auth.py:103`.
   - A refresh token rotated less than 60 s before "log out everywhere" or a password change still gets a new session through the grace path.
   - Fix: in the grace path, check that the replacement session is still active, or store `token_version` on the RefreshToken.
5. **BUG-POL-1: `utc_offset_minutes` does nothing unless `timezone` is null.**
   - Where: `api/policy.py:118`, with `api/timeutil.py:31`.
   - `timezone` defaults to `Asia/Jerusalem`, so quiet hours and the digest for a family abroad run on Israel time. docs/API_CHANGES.md tells the app to send `utc_offset_minutes`.
   - Fix: when the update has `utc_offset_minutes` but no `timezone`, set `timezone=None`.
6. **BUG-ONNX-1: padding in tokenizer.json (fixed in this branch, deployed main still has it).**
   - Where: `api/predictor.py:222-226`.
   - `tokenizers.Tokenizer.from_file` keeps any padding saved in tokenizer.json, and predict() sends an all-ones mask. Padded ids would count as real tokens.
   - Fix (in this branch): `tokenizer.no_padding()`.
   - Action: merge this into main, or check that the deployed tokenizer.json has `"padding": null`.
7. **SEC-2: secrets_store (fixed in this branch).**
   - Where: `api/secrets_store.py:34-60`.
   - The key file was written with the default umask and chmod-ed afterwards, so it was briefly world-readable. Measured mode before the chmod: 0666 under umask 0.
   - An env key shorter than 32 characters was ignored without saying so: the log only said "not set".
   - Fix (in this branch): the file is created 0600 with `os.open`, and a too-short key logs "set but shorter than 32: IGNORED".
   - Action: check the Render logs. If `ID_HMAC_KEY` is set but short, it is not being used. Never lengthen it later, or every stored ID hash stops matching.
8. **BUG-REP-1: wellbeing `by_day` leaves out today.**
   - Where: `api/reports.py:111`.
   - The loop covers the `days` dates starting at the start date. Today's alerts are counted in `alerts_total` but missing from the chart.
   - Fix: iterate `range(days + 1)`, or build the dates backwards from `end`.

### Low
9. **BUG-DEV-1:** a password change does not revoke the phone's device token (`api/routers/auth.py:153`). Logout-all does revoke it. Revoke it in `change_password` for child accounts, or document the behaviour.
10. **BUG-DIG-1:** the in-app `GET /alerts/digest` counts alerts marked false_positive (`api/routers/alerts.py:329`); the daily push leaves them out. Filter them the same way.
11. **Batch load and dedupe:** `/alerts/monitor/batch` allows 40 batches/min × 50 items, so 2000 model runs per minute per IP on a 512 MB box. The resend cache `_seen` is in memory, so a restart turns resends into duplicate alerts. Lower the limit or count items, not requests.
12. **`GET /alerts?status=open` returns 422** (`api/routers/alerts.py:303`). Round 3 accepts `open` only on PUT. Map `open` to `new,seen` in the filter.
13. **Reuse detection only lasts 7 days.** Rotated refresh tokens are deleted 7 days after use (`api/retention.py:51`), so a stolen token replayed after that gets a plain 401 and other sessions stay open.
14. **Secret keys can be lost on a non-SQLite database.** With a non-SQLite `DATABASE_URL`, secrets_store writes beside the CWD (`api/secrets_store.py:29`), which is temporary on Render. Keys would change every deploy. Set the env vars before any move to Postgres.
15. **Python 3.10 date parsing:** `parse_iso` (`api/timeutil.py:28`) on the Docker image's Python 3.10 only accepts 0, 3 or 6 fraction digits. The app and Kotlin send those. These tests ran on 3.13, which is more lenient.

### Flutter (static review of /home/claude/app, branch frontend-power)
- The copy has no `pubspec.yaml`, and `lib/firebase_options.dart` is missing (normally created by flutterfire), so it cannot build from that copy. Expected on the PC; check that the files are there before building.
- Every relative import resolves. Classes used by `api_service.dart` (AlertExplanation, CoachPlan, FamilySettings, ChildDevice and others) exist in `lib/models/family.dart`.
- Null-safety: the `!` uses are behind null checks. The hard `as String` casts are on fields the server always sends (`id`, `access_token`, `role`, `user_id`, `family_id`).
- The app was being edited while I reviewed it (uncommitted changes, see below).

## 4. API mismatches between the app and the server

**Committed app (`65826a4`) vs v3 server.** Each was a real mismatch; each is fixed by Round 3:

| App call | Problem on v3 | Round 3 |
|---|---|---|
| `PUT /alerts/{id}/status {"status":"open"}` (Undo/Reopen) | 422: Literal new/seen/resolved/false_positive | `open` accepted, stored as `seen` |
| `POST /alerts/help {note}` | route missing; server had `POST /checkins/help {kind, note}` | alias added |
| `POST /alerts/monitor/batch`, `POST /devices/heartbeat` (Pipeline.kt) | missing (app fell back / hid it) | added |
| `GET /family/members` children[] `last_heartbeat_at`, `protection_on` | missing (null on the app side) | added |
| refresh token not stored; child pipeline uses the 24 h access token | protection stops daily | app working tree stores refresh_token and pairs a device token |

**App working tree (uncommitted, 2026-12-21) vs `tests-suite`.**
- All 47 (method, path) calls in `api_service.dart` and Pipeline.kt exist on the server (`test_routes_contract.py`).
- I checked request and response fields for: login `device`, status/note/share_text, help note (≤200 on both sides), heartbeat keys, batch item keys and the `incomplete` handling (Pipeline.kt now keeps unfinished items), settings/limits, coach (resources: name/contact/region/when), insights (`insights`, `apps`, `bands`), devices (`protection`, `paired`).
- Remaining:
  - the `GET /alerts?status=open` filter (bug 12; the app does not use it today);
  - check-in reply note: server limit 140, app limit not seen;
  - production `main` has none of the v3/Round 3 routes. The app must keep gating features through `/openapi.json` (`ServerFeatures`), which it does.

## 5. What I changed outside tests
- `api/secrets_store.py`: the key file is created 0600, and a too-short env key logs a warning (bug 7).
- `api/predictor.py`: `tokenizer.no_padding()` on the ONNX path (bug 6).
- `tests/conftest.py`: picks the fake or the real stack. `ID_HMAC_KEY` for tests is now ≥ 32 characters (a shorter one was ignored).
