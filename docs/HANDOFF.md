# Handoff: where the model work stands (2026-12-20, 23:35)

## Results so far (eval/gold.csv, 500 hand-written messages)
| | Old DistilBERT (live) | Run 2: roberta v2.1 |
|---|---|---|
| Harmful caught | 26% | **76%** |
| Safe wrongly flagged | 9% | 10% |
| Friendly banter flagged | 21% | 13% |
| Threat / exclusion / sexual / self-harm caught | 9 / 21 / 14 / 24% | 69 / 78 / 76 / 73% |

v2.1 is saved in Drive: `MyDrive/CyberBullying_2.0/models/roberta_v2_1` (with thresholds.json, metrics.json, gold_predictions.csv).

**Main error found:** the model treats teen texting style as bullying. Safe messages written with "u / ur / ill" get flagged 21% of the time, other safe messages 3.7% (e.g. "ill call u after dinner" got threat 0.99).

## Run 3 (v2.3): started 23:23 in Colab
Notebook: `colab/train_v2_3.ipynb` (built by `colab/build_nb_v2_3.py`). It runs inside the train_v2_1 Colab session through a loader cell.
New data:
- `data_new/synthetic_safe_teen.csv`: 4k friendly teen-style texts (fixes the style bias).
- `data_new/synthetic_contrast.csv`: 3.2k harmful messages, each with a near-identical harmless twin.
- UC Berkeley Measuring Hate Speech (CC-BY-4.0) + Civil Comments + Gen-Z slang negatives.
- Grouped 70/15/15 split; anything close to gold or gold_slang is removed from training.

Output: `MyDrive/CyberBullying_2.0/models/roberta_v2_3/` (model, thresholds.json, report.md).

## Deploy plan (Ido approved deploying on its own once a model beats the live one and checks pass)
No tokens needed:
1. Share the winning Drive model folder as "anyone with the link".
2. On Render, set `MODEL_DRIVE_URL` = that folder URL and `MODEL_DIR=/data/<folder name>` (start.sh uses gdown to download it). Leave `MODEL_ID` unset.
3. Merge `v2-server-decides` → `main`; Render auto-deploys from main.
4. Check `/health` (model_ready true), then run `eval/run_gold_live.py`.

Secrets: `api/secrets_store.py` generates JWT and ID keys on first boot and stores them beside the DB, so nobody has to type them.
Rollback: put MODEL_DIR / MODEL_DRIVE_URL back to the old values (`/data/distilbert_cyberbullying` + old URL), or revert the merge.

## App agents (separate branches, NOT part of the deploy)
- Backend features: branch `app-features` (docs/FEATURES.md, docs/API_CHANGES.md).
- Flutter UI + battery: `/home/claude/app`, branch `frontend-power` (docs/FRONTEND.md).

Review both before merging. The Flutter app needs a rebuild in Android Studio.


## LIVE since 2026-12-22 00:20 (Israel time): model v2.5
- Model `roberta_v2_5_onnx` (int8, 125 MB), Kaggle notebook idocohen220/notebook1a1929199e (colab/kaggle_v2_5.ipynb). Served from branch `model-v2.5` @ b1a6c93 (2 parts), MODEL_SHA256=6623d614...; MODEL_DIR=/data/roberta_v2_5_onnx. Thresholds: insult .40, exclusion .84, threat .52, sexual .50, self_harm .68, identity_hate .46.
- Server-code results (v2.4 -> v2.5): gold 91.5/3.4 -> 89.5/1.5 (caught/false alarms %), slang 88.3/16.7 -> 90.0/6.7, blind2 72.7/10.9 -> 80.3/10.9. 11/12 live smoke tests ("ur a menace 😂" still flagged).
- gold_blind2 errors were seen after this run: write a new blind set (gold_blind3) before run 6.
- ROLLBACK to v2.4: MODEL_DIR=/data/roberta_v2_4_onnx, MODEL_URLS=the model-v2.4 @ e9c82bc part URLs, MODEL_SHA256=b517e8e8472f7e0aa351f8195e3fcc0c64d19742104df42c89cd9f69b2ecb489 (the v2.4 files are still on the disk, so no download).

## Previous: model v2.4 (2026-12-21 22:39)
- Model `roberta_v2_4_onnx` (int8, 125 MB), trained on Kaggle (notebook idocohen220/notebooka6e9ee5c7d, colab/kaggle_v2_4.ipynb).
- Served from the `model-v2.4` branch of this repo (2 parts, raw.githubusercontent pinned to commit e9c82bc). Env: MODEL_DIR=/data/roberta_v2_4_onnx, MODEL_URLS=<the two part URLs>, MODEL_SHA256=b517e8e8472f... (start.sh -> api/fetch_model.py checks it).
- Live code results: gold 91.5% caught, 0% everyday-safe and 8% banter wrongly flagged; slang 88.3%; blind 83.3% / 3.1% (v2.3: 77.3% / 6.2%). 12/12 live smoke tests correct.
- Persistent disk since 2026-12-21 23:00: 1 GB Render disk at /data ($0.25/mo). DATABASE_URL=sqlite:////data/cyberbully.db; server keys in /data/.server_secrets.json; the model is downloaded once and reused. Verified: the next deploy skipped the download and reused the keys.
- Fixed and deployed: REP-1 (wellbeing by_day now includes today), AUTH-1 (atomic refresh rotation; logout-all also closes the 60 s reuse window). 399 tests pass.
- Follow-up: on newest SQLAlchemy/FastAPI in a fresh venv, 96 tests (mostly test_routes_contract) fail on main too; the tests use tests/_fakes by default. Check before upgrading libraries.
- ROLLBACK to v2.3: delete MODEL_URLS and set MODEL_DIR=/data/roberta_v2_3_onnx (MODEL_DRIVE_URL still points at the v2.3 Drive folder).

## Previous: LIVE since 2026-12-21 03:30 (Israel time)
- Production = `main` @ 7743ba7, model `roberta_v2_3_onnx` (int8, 125 MB). Env: MODEL_DIR=/data/roberta_v2_3_onnx, MODEL_DRIVE_URL=Drive folder 15fgRgSTuecQpk6H4GK-zWExgq7308Rek (view-only link).
- int8 check on gold: caught 86.1%, safe wrongly flagged 3.4% (the full model: 84.1% / 4.4%).
- 10/10 live smoke tests correct (threat, exclusion, sexual, self-harm, identity, insult, 3 safe).
- Bugs fixed during the deploy: newer gdown saves folders flat (start.sh now downloads into MODEL_DIR); torch import pushed memory past 512 MB (the ONNX path now uses only onnxruntime + tokenizers); tokenizer.json carried pad-to-96 (now disabled).
- ROLLBACK: MODEL_DIR=/data/distilbert_cyberbullying, MODEL_DRIVE_URL=https://drive.google.com/drive/folders/1RXlTDP8I5tvAA1_MDBRJsQ9L6TNffUzR
- The disk is not persistent: the model re-downloads (~5 s) and the SQLite DB resets on every deploy (DATABASE_URL is not set to /data). Worth fixing: add a Render disk.
