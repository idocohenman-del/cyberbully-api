# v3 features (branch `app-features`)

Status: code complete and compiling; 43 new pure-logic tests pass here (`pytest tests/test_v3_logic.py --noconftest`).
`tests/test_v3_api.py` (~30 end-to-end tests) was written and hand-traced but NOT run: this sandbox has no
FastAPI/SQLAlchemy. Run `python -m pytest tests -q` on Windows before merging.

## Review: weaknesses found
1. Access token lived 24h with no refresh: the child's phone silently stopped monitoring after a day. No logout, no revocation, no password change.
2. Rate limiter keyed on the first X-Forwarded-For entry, which the caller controls (spoofable); its memory grew forever.
3. Login skipped bcrypt for unknown emails (timing leak of registered emails).
4. One guardian per family; invite code never rotatable; `/family/join` not rate-limited; a child could join two families (alerts went to whichever was found first); `remove_child` unlinked a registration in any family.
5. Alerts: only read/unread, no workflow, no false-positive feedback, no filters/paging.
6. No per-family control: every app monitored, fixed sensitivity, pushes at 3 a.m.
7. Retention only for alerts and only on startup/GET; no account deletion or export; no audit trail.

## Upgrades
- **Sessions.** Rotating refresh tokens (SHA-256 stored, 60-day sliding, reuse detection), `token_version` claim so password change / "log out everywhere" / deletion revoke every access token; old v2 tokens keep working. Keeps the child's monitoring alive without a 1-year JWT.
- **Alert workflow + feedback.** new/seen/resolved/false_positive with a guardian note. Resolved/false-positive stores labels and scores for retraining; the message text is copied only when the guardian ticks "share", and is deleted if the alert is deleted. Gives the model lead real-world error data.
- **Per-family settings.** Sensitivity per category (off/low/normal/high; threat and self-harm can't be off), quiet hours, urgent-only mode, monitored apps (also served to the phone so it never forwards switched-off apps: battery and privacy), shorter retention. Severity 3 always pushes immediately.
- **Daily digest.** Background job (every 10 min) sends one summary push per day at the family's hour instead of a push storm; also `GET /alerts/digest` for an in-app card.
- **Multi-guardian families.** One-time 48h co-guardian code; both parents see alerts and get pushes; owner deletion hands the family to the co-guardian.
- **Audit log** of guardian actions (no message text), 180-day retention.
- **Account deletion and data export** (GDPR-style), password-confirmed.
- **Hardening.** Opt-in trusted-proxy IP for rate limits, limiter memory sweep, timing-safe login, join rate limit, one family per child, invite rotation, retention for every new table, new indexes.
- **Per-sender trends** (`/alerts/senders`): who keeps going, last 7 days vs previous 7.

## New features
- **Weekly wellbeing report** (`/reports/wellbeing`): counts by category, severity and day, trend vs the previous period, repeat senders, help requests, plain-language summary. Numbers only, no text or sender names: a calm weekly picture instead of a feed of scary messages.
- **Check-ins and "I need help" button**: guardian sends a gentle template check-in (max 5/day), child answers with one tap (OK / want to talk / need help); child can press "I need help" any time, which always pushes. Push bodies never carry the text (FCM is a third party).
- **Explain this alert** (`/alerts/{id}/explain`): which category fired, how confident, why this severity (base, repeat escalation), suggested next steps per category, and a caveat. Builds trust and reduces panic.

## Left to do / for Ido to decide
- Run `tests/test_v3_api.py` locally; fix anything it finds.
- Dart stubs in `api_service.dart` not written (B can build from docs/API_CHANGES.md).
- `TRUSTED_PROXY_HOPS`: leave 0 (old behaviour) until you check Render's X-Forwarded-For; 1 fixes spoofing only if Render is the only proxy.
- Retention for shared feedback text (180 days, `FEEDBACK_RETENTION_DAYS`), and whether a child's export should include the flagged messages (it does now, without guardian notes).
- Whether guardians may turn categories fully off; email escalation not built (would send data to a mail provider).
- Shorten `TOKEN_TTL_HOURS` to 1 once the app uses /auth/refresh. Keep one web worker (digest job) or move it to a Render cron (`python -m api.jobs`).
