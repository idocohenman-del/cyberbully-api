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
- ~~Dart stubs in `api_service.dart`~~ done in Round 3.
- `TRUSTED_PROXY_HOPS`: leave 0 (old behaviour) until you check Render's X-Forwarded-For; 1 fixes spoofing only if Render is the only proxy.
- Retention for shared feedback text (180 days, `FEEDBACK_RETENTION_DAYS`), and whether a child's export should include the flagged messages (it does now, without guardian notes).
- Whether guardians may turn categories fully off; email escalation not built (would send data to a mail provider).
- Shorten `TOKEN_TTL_HOURS` to 1 once the app uses /auth/refresh. Keep one web worker (digest job) or move it to a Render cron (`python -m api.jobs`).


# Round 3 (branch `app-features` + app branch `frontend-power`)

Status: backend compiles; 20 new pure-logic tests pass here (`pytest tests/test_round3_logic.py --noconftest`).
`tests/test_round3_api.py` (17 end-to-end tests) was written and hand-traced but NOT run (no FastAPI in the
sandbox): run `python -m pytest tests -q` before merging. The Flutter/Kotlin side is uncompiled (no SDK).

**Protection that never pauses (device tokens).** The child's phone used to send with the 24 h access token, so
protection quietly stopped every day until the child opened the app. The phone now pairs once after sign-in and the
native sender uses a long-lived device token: hashed at rest, scoped to monitor/heartbeat/help/config only, and
revocable by the guardian ("Children's phones" screen), by signing out, or by "sign out everywhere". A revoked
token is never silently replaced: the child must sign in with the password, so a guardian's "remove this phone"
sticks. The UI side now uses rotating refresh tokens, so nobody gets signed out after 24 h either.

**Protection health watch.** Every ~6 h the phone reports booleans and counters only (notification access,
battery optimisation, queue size). Guardians see "Protected / could be better / off / not checking in" per child,
and get one push when notification access is switched off or a phone is silent for over a day (not during quiet
hours, once per problem). This closes the most common real-world gap: a teen quietly turning off access.

**Conversation coach** (`GET /alerts/{id}/coach`). Each alert gets age-appropriate (8-10 / 11-13 / 14-17) ways to
start the conversation, what to listen for, what to avoid, next steps, what to do if the child isn't ready, and
support numbers (ERAN 1201, the National Child Online Protection Center 105, police 100) for urgent categories.
Template-based and deterministic: no external AI, the message is never quoted, and the age band is stored on the
guardian's phone only. It turns an alert from "something scary happened" into "here is what to say tonight".

**Per-app and time-of-day risk insights** (`GET /reports/insights`). Counts by app, time band (night, morning,
school hours, afternoon, evening, after 22:00), hour of day and weekday, with plain-language lines such as "Most
alerts come from Instagram, mostly after 22:00 (80%)" and "a phone-free bedtime can help". False alarms are left
out, and nothing about message text or senders is returned. Batch sends now carry the time the phone saw the
message, so the patterns stay correct when messages were queued offline.

**School-hours aware, catch-up notifications.** Families can set school days and hours. Insights and the daily
summary show what happened during school ("2 during school hours, 1 after 22:00"), and optionally non-urgent
pushes are held until school ends. Whatever quiet hours or school hours held back now arrives as one catch-up push
when the window ends; before, it waited for the daily summary or, with no summary enabled, never pushed at all.
Severity 3 and "I need help" are never held.

**App alignment.** Thin routes for what the app calls: `POST /alerts/monitor/batch` (idempotent on `client_id`,
partial results on model failure), `POST /devices/heartbeat` (its reply carries the app filter, so the phone
drops switched-off apps before anything is queued), `POST /alerts/help`, status `open` = reopen. FCM pushes use
Android private visibility. The app now has screens for the status workflow (note + explicit "share this message"
opt-in), "Why this alert?", the coach, family settings, guardians, children's phones, check-ins and both reports.

### For Ido
- Run `python -m pytest tests -q` (Windows venv). Rebuild the app in Android Studio and fix compile errors
  (the diff is hand-checked only). Test on a phone: sign in as child, check `/family/devices` shows it paired,
  turn notification access off and run `python -m api.jobs` to see the health push.
- After the new app is on every phone, set `TOKEN_TTL_HOURS=1` on Render.
- Support numbers in the coach are Israeli; change `RESOURCES` in `api/coach.py` if you deploy elsewhere.
