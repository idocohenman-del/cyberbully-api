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
