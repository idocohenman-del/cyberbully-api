# CyberBully App: API server

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white) ![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white) [![Live API](https://img.shields.io/badge/live%20API-docs-brightgreen)](https://cyberbully-api-pnmm.onrender.com/docs) ![License: MIT](https://img.shields.io/badge/license-MIT-blue)

![Real responses from the deployed /classify endpoint](docs/cyberbully.png)

Backend for CyberBully App (shown on the phone as CyberBully Guard): a Flutter app on a child's Android phone reads incoming chat notifications, and this server decides whether a message is cyberbullying. If it is, the server sends the guardian an alert by category and severity.

**Live API:** https://cyberbully-api-pnmm.onrender.com  
**Interactive docs:** https://cyberbully-api-pnmm.onrender.com/docs

---

## How it works (v2)

```
child's phone ──POST /alerts/monitor──▶ server
  (messaging apps only:                  │ 1. classify the text (multi-label model)
   text + app + sender)                  │ 2. categories + severity, repeat-sender check
                                         │ 3. safe → nothing stored, just the verdict
                                         │ 4. harmful → store alert (≤280 chars) + FCM push
guardian's phone ◀──── push ─────────────┘
```

* **The server decides.** The phone only sends the message, so a modified app can't fake or hide alerts.
* **Safe messages are never stored.** Harmful ones keep at most 280 characters and are deleted after `ALERT_RETENTION_DAYS` (default 30). Guardians can delete any alert sooner.
* **Repeat senders escalate.** 3 flagged messages from the same sender within 24 hours raise the severity by one.
* **Push rules.** High severity (3) always pushes, marked URGENT. Lower severities push at most once per child and app every 5 minutes.

## Categories and severity

A message can have several categories.

| Category | What it covers | Base severity |
|---|---|---|
| `insult` | name-calling, mocking looks or ability | 2 |
| `exclusion` | isolation, rumours, humiliation, kicking out of groups | 2 |
| `identity_hate` | race, religion, gender, LGBT, disability | 2 |
| `threat` | intimidation, blackmail, doxxing | 3 |
| `sexual` | sexual harassment, pressure for pictures, sextortion | 3 |
| `self_harm` | telling someone to hurt or kill themselves | 3 |

| Severity | Meaning | Guardian gets |
|---|---|---|
| 0 | safe | nothing |
| 1 | mild teasing (model leaning harmful, below threshold) | nothing on its own |
| 2 | clear bullying | alert + push (rate-limited) |
| 3 | high risk | alert + **URGENT** push, every time |

---

## API Endpoints

| Method | Path | Who | What |
|---|---|---|---|
| POST | `/auth/register` | anyone | create a guardian or child account |
| POST | `/auth/login` | anyone | get a JWT |
| PUT | `/auth/fcm-token` | logged in | save the device's push token (and optional push `language`: `en`/`he`) |
| POST | `/family/create` | guardian | create a family and invite code |
| POST | `/family/join` | child | join with an invite code (must match a registered child) |
| GET | `/family/members` | family | list members |
| DELETE | `/family/members/{child_id}` | guardian | remove a child |
| GET | `/family/child-status` | child | linked or not |
| POST/GET/DELETE | `/family/registered-children` | guardian | children allowed to join |
| **POST** | **`/alerts/monitor`** | child | send one notification; the server classifies and decides |
| POST | `/alerts` | child | kept for older app versions: runs the same server-side check, and ignores any verdict the phone sends |
| GET | `/alerts` | guardian | the family's alerts |
| PUT | `/alerts/{id}/read` | guardian (own family) | mark as read |
| **DELETE** | **`/alerts/{id}`** | guardian (own family) | delete an alert now |
| POST | `/classify` | public, rate-limited (60/min) | classify text without storing it (demo) |

`/alerts/monitor` body:

```json
{ "text": "nobody wants you here", "source_app": "WhatsApp", "sender": "Dana" }
```

Response: `{"flagged": true, "severity": 2, "categories": ["exclusion"], "repeated": false, ...}`

**Hebrew:** text written for guardians (pushes, alert explanations, the conversation coach, summaries and reports) comes in English or Hebrew: responses follow the `Accept-Language` header, pushes follow each user's stored `language` (sent in `PUT /auth/fcm-token`). English is the default and fallback; the model itself still reads English messages only. See `api/i18n.py` and `docs/API_CHANGES.md`.

---

## Running Locally

```bash
pip install -r api/requirements.txt
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install transformers numpy huggingface_hub
export JWT_SECRET=$(python -c "import secrets;print(secrets.token_hex(32))")
export MODEL_ID=<hugging-face-repo>      # or MODEL_DIR=/path/to/model
uvicorn api.main:app --reload
```

With Docker: `docker build -t cyberbully-api . && docker run -p 8000:8000 --env-file .env cyberbully-api`

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `MODEL_ID` | – | Hugging Face Hub repo of the model (preferred) |
| `MODEL_DIR` | `models/distilbert_colab/...` | Local model folder, used if `MODEL_ID` is not set |
| `JWT_SECRET` | – | **Required**, at least 32 characters. Without it, tokens only last until the next restart |
| `ID_HMAC_KEY` | falls back to `JWT_SECRET` | Key for hashing children's ID numbers (only a keyed hash and the last 3 digits are stored) |
| `ALERT_RETENTION_DAYS` | `30` | Alerts older than this are deleted |
| `BULLY_THRESHOLD` | `0.85` | Only used with the old binary model. The v2 model uses per-category thresholds from `thresholds.json` |
| `ALLOW_UNVERIFIED_JOIN` | off | Set to `1` for local testing only. Lets a child join without matching a registered child |
| `FIREBASE_SERVICE_ACCOUNT` | – | Firebase service-account JSON, base64-encoded |
| `DATABASE_URL` | `sqlite:///./cyberbully.db` | SQLAlchemy URL |
| `TOKEN_TTL_HOURS` | `24` | JWT lifetime |
| `MODEL_DRIVE_URL` | – | Old Google Drive download (start.sh), for the v1 model only |
| `MAX_BODY_BYTES` | `1048576` | Requests with a bigger body get 413 `payload_too_large` |
| `MAX_REGISTERED_CHILDREN` | `20` | Children a family can pre-register |

Daily check-up: the server logs one line at startup and once a day, counts only:
`ops: disk_used_pct=NN db_bytes=N model_dir=<name> users=N alerts_30d=N` (search the Render logs for `ops:`).
Errors carry a machine `code` next to `detail`; see docs/API_CHANGES.md "Error codes".

---

## Training

Training notebooks are in `colab/` (Colab, T4 GPU). The live model is **v2.5** (`colab/kaggle_v2_5.ipynb`, trained on a Kaggle T4), compressed with `colab/export_onnx.py`. v2.4 added 3.5k written slang and coded-harm messages (`data_new/generator/phenomena.py`); v2.5 adds 5.8k more aimed at v2.4's errors: quiet threats, indirect self-harm pushes, organised exclusion, image abuse, and harmless look-alikes (`phenomena2.py`).

* **Base model:** `cardiffnlp/twitter-roberta-base`, fine-tuned multi-label on the 6 categories above (2 epochs, max 96 tokens).
* **Data (160k training rows):**
  * Cleaned public datasets: Jigsaw, Davidson, HateXplain, Dynamically Generated Hate, Wikipedia aggression/attack.
  * Google **Civil Comments**.
  * UC Berkeley **Measuring Hate Speech** (CC-BY-4.0).
  * Gen-Z slang examples as safe hard negatives.
  * ~17k written teen-chat messages, including 4k friendly texts in teen style and 3.2k **contrast pairs** (each harmful message next to a near-identical harmless twin).
* **Split:** 70/15/15, stratified by label and source, with near-duplicates grouped (MinHash) so copies never straddle splits. Anything close to a test set is removed from training.
* **Cleaning rules:**
  * The same text with conflicting labels is dropped (2,087 conflicts in the Wikipedia sets alone).
  * Mislabelled "nothate" insults are relabelled, and casual swearing isn't counted as bullying.
  * Each source is capped so no source dominates.
* **Thresholds:** one per category, calibrated on validation (never on a test set), saved to `thresholds.json`.
* **Serving:** int8 ONNX (125 MB, down from 499 MB) via `onnxruntime`, so it fits a 512 MB Render instance. The int8 model matches the full model on the gold set (86.1% vs 84.1% caught, 3.4% vs 4.4% false alarms).

## Evaluation

The test sets are written in the style of teen chat notifications and never used for training: `eval/gold.csv` (500 messages), `eval/gold_slang.csv` (120 slang-heavy messages) `eval/gold_blind.csv` (130, compared v2.3 with v2.4) and `eval/gold_blind2.csv` (130, compares v2.4 with v2.5).

| Model | Harmful caught (gold) | Safe wrongly flagged | Friendly banter flagged | Slang set: caught |
|---|---|---|---|---|
| v1 DistilBERT (binary) | 26% | 9% | 21% | 7% |
| v2.1 RoBERTa | 75% | 10% | 13% | 62% |
| v2.3 RoBERTa (int8) | 86% | 3.4% | 10% | 72% |
| v2.4 RoBERTa (int8) | 91.5% | 0% | 8% | 88% |
| **v2.5 RoBERTa (live, int8)** | **89.5%** | **1.7%** | **1.1%** | **90%** |

v2.4 and v2.5 numbers are measured through the live server code (`api/predictor.py`, int8). Blind sets: `gold_blind.csv` (written after v2.3) gave v2.3 77.3% caught / 6.2% false alarms and v2.4 83.3% / 3.1%; it was then used for v2.5's error analysis, so it no longer counts. `gold_blind2.csv` (written before v2.5's data, never looked at for errors) is the fair test: v2.4 **72.7%** caught / 10.9% false alarms, v2.5 **80.3%** / 10.9%. Slang false alarms fell from 16.7% to 6.7%.

Per category on gold (v2.3, F1): insult 0.80 · exclusion 0.83 · threat 0.80 · sexual 0.71 · self-harm 0.82 · identity hate 0.80.

What helped most:
* **Contrast pairs.** Threat F1 went from 0.58 to 0.80.
* **Friendly teen-style texts.** v2.1 flagged 21% of safe messages written with "u / ur / ill", against 3.7% of other safe messages. It had learned "texting style = bullying".

Known weak spots: coded slang ("u want smoke", "sewerslide"), image-based abuse, and gaming trash talk. The next run targets them.

Caveat: the test sets and the synthetic training data were written by the same author, so scores run somewhat optimistic until people re-label a sample (`eval/audit_100.csv`).

---

## Database Schema

Tables: `users`, `families`, `registered_children`, `family_members`, `alerts`. All primary keys are UUID strings. Alerts store categories, severity, sender, a repeat flag and whether a push was sent. See `api/models.py`.

## License

MIT, see [LICENSE](LICENSE).

## Authors

- **Ido Cohen** — Backend, ML, deployment
- **Shiraz Mor Yosef** — Frontend (Flutter), UI/UX

B.Sc. in Computer Science — College of Law and Business (CLB)  
Supervisor: Dr. Saeid Asli
