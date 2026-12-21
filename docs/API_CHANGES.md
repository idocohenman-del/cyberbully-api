# API changes, v3 + Round 3 (branch `app-features`) — contract for the Flutter app

All additive: existing request/response shapes are unchanged; old app versions keep working.
Auth = `Authorization: Bearer <access_token>`. G = guardian only, C = child only.

## Sessions (fixes: the child's monitoring silently stopped when the 24h token expired)
| Method | Path | Body | Response |
|---|---|---|---|
| POST | /auth/register, /auth/login | login adds optional `device` (≤60) | TokenResponse + **`refresh_token`, `expires_in`** (s) |
| POST | /auth/refresh | `{refresh_token}` | TokenResponse with a NEW refresh token (rotation). Store it before anything else; serialize refreshes (single-flight). A reused old token after 60 s ends all sessions. |
| POST | /auth/logout | `{refresh_token, fcm_token?}` (no auth needed) | `{status}` |
| POST | /auth/logout-all | – (auth) | `{status}`; every token of the user stops working |
| PUT | /auth/password | `{current_password, new_password}` | TokenResponse (new session; other sessions ended) |
| GET | /auth/sessions | – | `[{id, device, created_at, last_used_at, expires_at}]` |
| DELETE | /auth/sessions/{id} | – | `{status:"revoked"}` |
| POST | /auth/delete-account | `{password, confirm:"DELETE"}` | `{status:"deleted", family: "deleted"/"transferred to the other guardian"/"left"/null}` |
| GET | /auth/export | – | JSON of everything stored for the account (rate-limited 5/h) |

App todo: on 401 from any call, try /auth/refresh once, then retry; if refresh fails, go to login.
The child token used by `monitor()` must also refresh (store `child_refresh_token`).

## Alerts
- `GET /alerts` (G) new optional query: `status` (comma list of new,seen,resolved,false_positive), `child_id`, `since`, `before` (ISO 8601, paging), `min_severity` 0-3, `limit` 1-500. Each alert has new fields **`status`, `guardian_note`, `scores`** ({category: prob}).
- `PUT /alerts/{id}/status` (G) `{status, note? ≤200, share_text?: bool=false}` → `{status, feedback_recorded, text_shared}`. Show a checkbox "Share this message to improve detection" (default OFF) for false_positive/resolved.
- `GET /alerts/{id}/explain` (G) → `{alert_id, headline, categories:[{category, description, confidence, score}], severity:{level,label,reasons[]}, suggestions[], caveat}`. No message text.
- `GET /alerts/digest?hours=24` (G) → `{total, children:[{child_id, first_name, alerts, high, unseen, by_category}], title, body, since, hours}`.
- `GET /alerts/senders?days=30&child_id=` (G) → `[{sender, child_id, child_first_name, alerts, last_7_days, previous_7_days, trend, max_severity, by_category, first_seen, last_seen}]`.
- `POST /alerts/monitor` response may add `skipped:"app_not_monitored"` and `notified: now|cooldown|deferred`.

## Family settings, co-guardians, audit
- `GET /family/settings` (G) → `{settings, limits}`; `PUT /family/settings` (G) partial body, 422 with readable `detail` on bad values. Settings keys: `sensitivity{category: off|low|normal|high}` (threat/self_harm cannot be off), `push_mode` instant|urgent_only, `quiet_hours{enabled,start "HH:MM",end}`, `daily_digest`, `digest_hour` 0-23, `timezone` (IANA), `utc_offset_minutes` (send `DateTime.now().timeZoneOffset.inMinutes`), `monitored_apps` [names as Android labels; empty = all], `retention_days` 1..30, `checkins_enabled`.
- `GET /family/child-config` (C) → `{monitored_apps, checkins_enabled, help_button, server_time}`. **Power work:** filter notifications on the phone with `monitored_apps` so switched-off apps are never sent (saves battery + data). Refresh it on app start / once a day.
- `POST /family/invite/rotate` (G) → `{family_id, invite_code}`.
- `GET /family/guardians` (G) → `{family_id, guardians:[{id, first_name, last_name, email, is_owner, is_me}], invite_pending, invite_expires_at}`.
- `POST /family/guardians/invite` (owner) → `{code, expires_at}` (one-time, 48h; cannot be read back).
- `POST /family/guardians/join` (G) `{code}` → `{status, family_id, invite_code}`; 409 if the guardian already has children in their own family.
- `DELETE /family/guardians/{id}` (owner removes, or co-guardian leaves with own id).
- `GET /family/audit?limit=100&before=` (G) → `[{id, action, actor_id, actor_name, target_id, detail, created_at}]`.
- `POST /family/join` (C) now 409 if the child is already in another family; rate-limited.

## Check-ins and help button
- `GET /checkins/templates` (G) → `[{id, text}]`
- `POST /checkins` (G) `{child_id, template_id? | message? ≤200}` → check-in + `pushed`. Max 5/child/day (429). 409 if disabled in settings.
- `GET /checkins?child_id=&days=30` (G) → list incl. the child's own signals; `PUT /checkins/{id}/ack` (G).
- `GET /checkins/pending` (C) → `[{id, from, message, created_at}]`; `POST /checkins/{id}/reply` (C) `{response: ok|talk|help, note? ≤140}` → `{status, notified_guardians}`.
- `POST /checkins/help` (C) `{kind: ok|help, note?}` → `{id, status, notified_guardians}`. "help" always pushes. If `notified_guardians == 0`, tell the child to call their guardian.
- `GET /checkins/mine` (C) → recent signals with `acknowledged`.
- Pushes never contain the guardian's text or the child's note; the app fetches them.

## Reports
- `GET /reports/wellbeing?days=7&child_id=` (G) → `{period, children:[{child_id, first_name, alerts_total, previous_period_total, trend, by_category, by_severity, by_day[{date, alerts}], top_apps, distinct_senders, repeat_senders, reviewed, false_positives, help_requests, checkins_sent, checkins_answered, ok_signals, summary[]}], retention_days, comparison_complete}`. No text, no sender names.

## Round 3: child device tokens
The native sender on the child's phone used the 24 h access token, so protection paused every day.
Now the phone pairs once and sends with a **device token** (`cbgd_...`): only its SHA-256 is stored; scoped to
`monitor`, `heartbeat`, `help`, `config` (it cannot read alerts or anything else); no timer expiry; revoked by
the guardian, by the child signing out, by "sign out everywhere", by the child being removed from the family,
or by pairing a 4th phone (max 3 per child). It stops working if the child moves to another family.

| Method | Path | Auth | Body | Response |
|---|---|---|---|---|
| POST | /devices/register | child access token | `{name? ≤60, replaces? (old device_id)}` | `{device_id, device_token, scopes, created_at}` (201). Token shown once. 400 if not linked. |
| POST | /devices/heartbeat | device token or child access token | `{notification_access, listener_connected, battery_optimization_exempt, queued, sent_since_last, last_sent_at, app_version, android_sdk}` | `{status, protection, config:{monitored_apps, checkins_enabled}, server_time}` |
| DELETE | /devices/me | device token | – | `{status:"revoked"}` (400 with an access token) |
| GET | /family/devices | G | – | `[{id, child_id, child_first_name, name, paired, created_at, last_used_at, last_heartbeat_at, app_version, android_sdk, protection:{state, protection_on, reasons[]}}]` |
| DELETE | /family/devices/{id} | G | – | `{status:"revoked"}` |

`protection.state`: `on` / `attention` (works; battery optimisation on or ≥20 queued) / `off` (notification access off) /
`silent` (no heartbeat for 14 h) / `unknown` (never reported). `GET /family/members` children[] gained
`protection_on`, `protection`, `protection_reasons`, `last_heartbeat_at`, `devices` (best phone wins).

## Round 3: final app ↔ server mapping
Every call in the Flutter app (`lib/services/api_service.dart`, `Pipeline.kt`) and where it lands. "Alias" = a thin
route added for the app's name; the canonical route stays.

| App call | Server route | Notes |
|---|---|---|
| `POST /auth/register`, `/auth/login` | same | login sends `device:"Android phone"`; app stores `refresh_token` |
| (any 401) | `POST /auth/refresh` | single-flight in ApiService; retry once; then login screen |
| `POST /auth/logout`, `/auth/logout-all`, `/auth/delete-account` | same | settings screen |
| `PUT /auth/fcm-token` | same | |
| `POST /alerts/monitor` | same | now also accepts the device token |
| `POST /alerts/monitor/batch` | **new** | `{items:[{client_id, posted_at, text, source_app?, sender?}]}` (1–50) → `{results:[{client_id, flagged, severity, ...,"duplicate"?}], incomplete}`. `posted_at` (clamped to 24 h) becomes the alert time. A resent `client_id` returns the earlier verdict (no duplicate alert/push). Model failure mid-batch → partial results + `incomplete:true`; the phone retries the rest. |
| `POST /devices/heartbeat` | **new** | see above |
| `POST /alerts/help` `{note? ≤200}` | **alias** of `POST /checkins/help {kind:"help"}` | note cut to 140; always pushes; device token OK, so "I need help" works even if the child's sign-in ran out |
| `PUT /alerts/{id}/status` `{status:"open"\|resolved\|false_positive, note?, share_text?}` | same | **`open` added** = "reopen", stored as `seen` |
| `GET /alerts?limit=&before=&child_id=&min_severity=` | same | |
| `PUT /alerts/{id}/read`, `DELETE /alerts/{id}` | same | |
| `GET /alerts/{id}/explain` | same | alert detail "Why this alert?" |
| `GET /alerts/{id}/coach?age_band=8-10\|11-13\|14-17` | **new** | conversation coach (templates; age band kept on the guardian's phone only) |
| `GET /family/settings`, `PUT /family/settings` | same | **new keys** `school_hours{enabled, days[0=Mon..6=Sun], start, end, hold_pushes}`, `catchup_push`, `health_alerts`; `limits` gained `weekdays`, `app_names` |
| `GET /family/child-config` | same | now also accepts the device token |
| `POST /family/invite/rotate`, `GET/POST/DELETE /family/guardians...` | same | guardians screen |
| `GET /family/devices`, `DELETE /family/devices/{id}` | **new** | children's phones screen |
| `GET/POST /checkins`, `PUT /checkins/{id}/ack`, `GET /checkins/templates` | same | guardian check-ins |
| `GET /checkins/pending`, `POST /checkins/{id}/reply`, `POST /checkins/help {kind:"ok"}` | same | child home |
| `GET /reports/wellbeing` | same | reports screen, tab 1 |
| `GET /reports/insights?days=7..90&child_id=` | **new** | reports screen, tab 2 (per-app and time-of-day patterns) |
| `GET /openapi.json` | FastAPI | the app hides UI for routes the server doesn't have |

FCM pushes now set Android `visibility=private` (lock screen shows only the app name).

## Not done yet
- Shorten `TOKEN_TTL_HOURS` to 1 once the Round 3 app is installed everywhere (the app refreshes now; older
  app versions would sign out every hour).
