# API changes, v3 (branch `app-features`) — contract for the Flutter app (App Agent B)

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

## Test alerts (night round)
- `POST /alerts/test` (C, device token or access token, 6/hour) → `{status, alert_id, notified_guardians, model_ok, model_flagged}`. No body: the server runs the model on a fixed sample (proves the model is up) and stores ONE alert with `is_test: true`, `categories: ["test"]`, severity 1, `source_app: "CyberBully Guard test"`; the child's previous test alert is replaced. Every guardian gets a "Test alert" push (regardless of quiet hours). 400 if the child is not linked.
- `GET /alerts` items carry `is_test` (default false). Test alerts are left out of the digest, senders, wellbeing, insights, catch-up, repeat counting, push cooldown and retraining feedback.

## Open an alert from a push (night round 4)
- `GET /alerts/{alert_id}` (G) → one `AlertResponse` of the guardian's family (404 otherwise). Registered after `/alerts/digest` and `/alerts/senders`.
- Alert pushes (and test-alert pushes) now carry FCM `data`: `{"type": "alert", "alert_id": "<id>"}`. Ids only, never message text. `fcm.send_push(token, title, body, data=None)`; other pushes are unchanged.

## Protection health (night round 5)
- The "Protection may be off" push now carries `data {"type": "protection", "child_id", "state": "off"|"silent"}` so the app opens that child's protection history.
- `protection_state`: notification access on but `listener_connected: false` (from the heartbeat) = `attention` with a reason ("Android paused the message listener..."). Never pushes; older apps (null) are unaffected.

## Hebrew (night round 6)
English stays the default and the fallback. Category keys, enum values (`state`, `trend`, `status`, `band`...), ids and error `detail` strings stay English.
- **Responses:** send `Accept-Language` on every request (`he` / `he-IL` / `iw` → Hebrew; anything else or none → English; the first supported language in the header wins). Translated text fields: `GET /alerts/{id}/explain` (headline, description, confidence, severity label + reasons, suggestions, caveat), `GET /alerts/{id}/coach` (every text field + resource name/when), `GET /alerts/digest` (title, body, `first_name` fallback, band_labels), `GET /alerts/senders` (`child_first_name` fallback), `GET /reports/wellbeing` (summary[], `first_name` fallback), `GET /reports/insights` (insights[], bands[].label, "Unknown app"), `GET /family/members` (`protection_reasons`), `GET /family/devices` (device name fallback, protection reasons), `GET /family/audit` (actor_name fallback), `GET /checkins/templates` (text), `GET /checkins/pending` (`from` fallback). `POST /checkins` with a `template_id` stores the template in the sender's language; `POST /alerts/test` stores its marker text in the phone's language.
- **Pushes:** `PUT /auth/fcm-token` takes optional **`language`** (`"en"`/`"he"`, a tag like `"he-IL"` is fine, ≤16 chars) → stored in `users.language`. Without it the request's `Accept-Language` is used; with neither, the stored value is unchanged (NULL = English). Response adds `language` (the stored one). `POST /auth/login` with `Accept-Language` also updates it. Every push (alerts, test alert, check-ins, help, daily summary, catch-up, protection health) is written per recipient in that recipient's language; the child's check-in push uses the child's language. Push `data` is unchanged (ids only).
- **App todo:** send `language` (the phone/app locale, `he` or `en`) in `PUT /auth/fcm-token` at every token registration and whenever the user's language changes; send `Accept-Language` on all calls.
- `protection` objects (members list, devices) add **`reason_codes`** next to `reasons` (same order): `not_reported`, `access_off`, `stale`, `listener_paused`, `battery_optimized`, `queue_backlog`; `/family/members` children add `protection_reason_codes`. Match on these instead of English text (e.g. `contains('listener')` breaks in Hebrew).

## Error codes (night server5)
Error bodies of the errors below add a stable machine **`code`** next to `detail`: `{"detail": "invite code not found", "code": "invite_not_found"}`. `detail` is unchanged (old apps keep matching its words); **new app code should switch on `code`**, which never changes and is never translated. Errors without a code (FastAPI's own 404/405/422 validation errors, a few others) are unchanged. 429s from the rate limiter and the per-account login lock also send a **`Retry-After`** header (seconds).

| code | status | where | detail (unchanged) |
|---|---|---|---|
| `invalid_credentials` | 401 | POST /auth/login | invalid credentials |
| `login_locked` | 429 | POST /auth/login (10 failed logins for this email in 15 min) | too many failed logins for this account, try again later |
| `rate_limited` | 429 | any rate-limited route (login, register, join, help, test alert, ...) | too many requests, slow down |
| `email_taken` | 409 | POST /auth/register | email already registered |
| `invalid_role` | 400 | POST /auth/register | role must be 'guardian' or 'child' |
| `invalid_refresh_token` | 401 | POST /auth/refresh | invalid refresh token |
| `refresh_reused` | 401 | POST /auth/refresh (old token reused after the 60 s grace: all sessions ended) | refresh token already used or revoked, please sign in again |
| `session_expired` | 401 | POST /auth/refresh | session expired, please sign in again |
| `wrong_password` | 401 | PUT /auth/password, POST /auth/delete-account | current password is wrong / password is wrong |
| `same_password` | 400 | PUT /auth/password | the new password must be different |
| `invalid_token` | 401 | every authenticated route | invalid or expired token |
| `session_revoked` | 401 | every authenticated route (password change / sign out everywhere) | session revoked, please sign in again |
| `user_not_found` | 401 | every authenticated route (account deleted) | user not found |
| `device_revoked` | 401 | child-phone routes with a device token | device token revoked, please sign in again |
| `device_scope` | 403 | child-phone routes with a device token | this device token cannot do that |
| `guardian_only` | 403 | guardian routes called by a child | guardians only / only guardians can create a family / only guardian accounts can join as a guardian |
| `child_only` | 403 | child routes called by a guardian | children only / only child accounts can join a family / only child apps can send ... |
| `owner_only` | 403 | guardian invite / removing another guardian | only the guardian who created the family ... / only the owner can remove another guardian |
| `no_family` | 404 (400 on POST /family/registered-children) | guardian routes before POST /family/create | no family created yet |
| `invite_not_found` | 404 | POST /family/join, POST /family/guardians/join | invite code not found / invite code not found or expired |
| `profile_missing` | 403 | POST /family/join | Your guardian has to add your profile (name + ID) before you can join. |
| `id_mismatch` | 403 | POST /family/join | Your ID number does not match any child registered by the guardian. ... |
| `already_in_family` | 409 | POST /family/join (child in another family), POST /family/guardians/join | You are already linked to another family. ... / You already belong to another family. ... |
| `already_owner` | 400 | POST /family/guardians/join with your own family's code | you already own this family |
| `not_linked` | 400 (404 on GET /family/child-status) | child-phone routes (monitor, test alert, help, child-config...), GET /family/child-status | child is not linked to any family - use POST /family/join first / not linked to any family |
| `child_not_in_family` | 404 | child_id of another family (check-ins, reports, remove child...) | child not found in your family |
| `checkins_disabled` | 409 | POST /checkins | check-ins are switched off in the family settings |
| `checkin_daily_limit` | 429 | POST /checkins | at most 5 check-ins per child per day |
| `already_answered` | 409 | POST /checkins/{id}/reply | already answered |
| `not_found` | 404 | one alert / check-in / device / session / registered child / guardian by id | ... not found |
| `invalid_settings` | 422 | PUT /family/settings | readable reason |
| `too_many_children` | 409 | POST /family/registered-children (max 20 per family, `MAX_REGISTERED_CHILDREN`) | a family can register at most 20 children; remove one first |
| `payload_too_large` | 413 | any request with a body over 1 MB (`MAX_BODY_BYTES`) | request body too large |
| `model_unavailable` | 503 | POST /alerts/monitor(/batch), POST /classify | the model is not available right now, try again shortly (**changed**: used to include the server's model folder) |
| `model_error` | 500 | POST /classify | Model error (**changed**: used to include the exception text) |

**App todo:** in `api_core.dart` read `code` from the error JSON into `ApiException.code`; in `child_onboarding.dart` / `friendly_errors.dart` switch on `code` first and keep the substring checks only as a fallback for older servers. Show "wait N minutes" from `Retry-After` on 429.

## Weekly summary push (night server5)
- New family settings (GET/PUT `/family/settings`): **`weekly_summary`** (bool, default `false`) and **`weekly_day`** (0 = Monday ... 6 = Sunday, default 6; 422 `invalid_settings` otherwise). The push goes out at **`digest_hour`** local time on that day (same timezone fields as the daily summary).
- Every guardian device gets title "Weekly summary" and body "This week: N alerts (M high risk) — tap for the summary" (variants for 0/1 alerts and no high-risk ones), in each guardian's language. A quiet week still sends "This week: no alerts" (the family opted in). Counts = the last 7 days, test alerts and false alarms left out.
- Push **`data`: `{"type": "weekly"}`** (no ids, no text): open the weekly wellbeing report (`GET /reports/wellbeing?days=7`).
- Quiet hours (and school hours with `hold_pushes`) hold it; it goes out at the first job run after them, at most 36 h after the weekly moment, once per week.
- **App todo:** a "Weekly summary" switch + weekday picker in the notification settings; handle `type: "weekly"` in the push tap router.

## Small fixes (night server5)
- **Push token ownership:** `PUT /auth/fcm-token` now takes the token away from any OTHER account that had it (one phone = the last account that registered there). Before, a phone passed from guardian to child kept receiving the guardian's alert pushes if the sign-out never reached the server.
- **`GET /alerts/digest`** leaves out alerts marked `false_positive`, like the daily push (BUG-DIG-1).
- **Check-in pushes carry `data`** (ids only): guardian→child check-in `{"type": "checkin", "checkin_id"}` (child app opens the reply sheet); child's answer `{"type": "checkin_reply", "checkin_id", "child_id"}`; "I need help" `{"type": "help", "checkin_id", "child_id"}` (guardian app opens that child's signals). **App todo:** route these in the push-tap handler.
- **Dead push tokens are forgotten:** when Firebase answers "unregistered" (app removed / token rotated) the server clears that user's `fcm_token` and does not count the push. So `notified_guardians` (help button) is 0 when no guardian phone can be reached, and the child app's "call your guardian" fallback shows. The app already re-sends its token on start (`PUT /auth/fcm-token`), which restores it.
- `GET /auth/export` → `account.language` (stored push language, "en" when unset).
- A correct login clears that account's failed-login count (10 failures still lock it for 15 min, `login_locked`).

## Not done yet
- Dart method stubs in `lib/services/api_service.dart` were NOT added (ran out of time). B: add them from this table.
