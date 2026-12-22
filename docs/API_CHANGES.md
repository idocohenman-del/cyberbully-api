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

## Not done yet
- Dart method stubs in `lib/services/api_service.dart` were NOT added (ran out of time). B: add them from this table.
