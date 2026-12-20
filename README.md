# CyberBully Guard — API Server

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white) ![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white) [![Live API](https://img.shields.io/badge/live%20API-docs-brightgreen)](https://cyberbully-api-pnmm.onrender.com/docs) ![License: MIT](https://img.shields.io/badge/license-MIT-blue)

![Real responses from the deployed /classify endpoint](docs/cyberbully.png)

Backend for CyberBully Guard: a Flutter app on a child's Android phone reads incoming chat notifications, and this server decides whether a message is cyberbullying. If it is, the server sends the guardian an alert by category and severity.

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
| PUT | `/auth/fcm-token` | logged in | save the device's push token |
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

---

## Training (v2)

The notebook is `colab/train_v2.ipynb`: open it in Colab, choose the T4 GPU and run all cells.

* **Base model:** `cardiffnlp/twitter-roberta-base`, fine-tuned multi-label on the 6 categories above.
* **Data:** public datasets listed in `config/datasets.yaml`, plus `data_new/synthetic_train.csv` (3,000 written teen-chat messages labelled by category). The synthetic rows are repeated 4× per epoch because they're closest to real use.
* **Cleaning rules:**
  * The same text with different labels in two sources is dropped. The Wikipedia aggression and attack sets alone had 2,087 such conflicts.
  * In the Dynamically Generated Hate set, "nothate" rows that are plain insults ("blonde people suck") are not used as safe.
  * Davidson's "offensive" class (casual swearing) is dropped. It taught the old model that "holy shit that goal was insane" is bullying.
  * Each source is capped at 6k safe + 6k harmful, so ~230k Wikipedia comments no longer dominate.
* **Thresholds:** one per category, calibrated on the dev split (never on the gold set) and saved to `thresholds.json` next to the weights.

The raw datasets and the old `model/classifier.pkl` stay out of git (see `.gitignore`).

## Evaluation

The yardstick is `eval/gold.csv`: 500 messages written in the style of teen chat notifications, never used for training (see `eval/README.md`).

**v1 model (DistilBERT, binary):** v1 claimed 87% recall, measured on a test split of its own Wikipedia/Twitter data. On realistic messages it did far worse:

| Test | v1 result |
|---|---|
| Manual live test, 18 harmful messages (exclusion, threats, self-harm pushes, "fat pig") | caught **3 / 18** |
| Same test, 8 safe messages | 1 false alarm ("lmao you're such an idiot, love you bro") |
| Gold set recall / precision / F1 | TBD after training (the notebook scores v1 and v2 side by side) |

**v2 model:**

| Category | Recall | Precision | F1 |
|---|---|---|---|
| insult | TBD after training | TBD | TBD |
| exclusion | TBD | TBD | TBD |
| threat | TBD | TBD | TBD |
| sexual | TBD | TBD | TBD |
| self_harm | TBD | TBD | TBD |
| identity_hate | TBD | TBD | TBD |
| **any harmful vs safe** | TBD | TBD | TBD |

Caveat: the gold set and the synthetic training data were written by the same author, so gold scores will run somewhat optimistic until people re-label a sample.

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
