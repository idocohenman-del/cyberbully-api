# Deploying v2 (multi-label model)

Live service on Render: `cyberbully-api` (srv-d7s4eolckfvc73aekgdg).
Env vars there today: `FIREBASE_SERVICE_ACCOUNT`, `MODEL_DIR`, `MODEL_DRIVE_URL`.
Missing for v2: `JWT_SECRET`, `ID_HMAC_KEY`, `MODEL_ID`, `HF_TOKEN`.

## 1. Upload the model (Colab, after training)

Add a Colab secret `HF_TOKEN` (a WRITE token from huggingface.co/settings/tokens). Then run:

```python
!wget -q https://raw.githubusercontent.com/idocohenman-del/cyberbully-api/v2-server-decides/scripts/upload_model_to_hf.py
!python upload_model_to_hf.py /content/drive/MyDrive/CyberBullying_2.0/models/roberta_v2_1 --repo IdoCohen220/cyberbully-roberta-v2
```

The repo is private by default. The script prints the `MODEL_ID` to use.

## 2. Render env vars: set them BEFORE the first v2 deploy

| Key | Value |
|---|---|
| `JWT_SECRET` | 48+ random chars. Without it, everyone is logged out on each restart. |
| `ID_HMAC_KEY` | 48+ random chars. **Never change it after the first deploy**: ID hashes depend on it. |
| `MODEL_ID` | `IdoCohen220/cyberbully-roberta-v2` |
| `HF_TOKEN` | a READ token (the repo is private) |
| `HF_HOME` | `/data/hf` (already in render.yaml) |
| `ALERT_RETENTION_DAYS` | `30` |

Generate a secret: `python -c "import secrets;print(secrets.token_urlsafe(48))"`

## 3. Merge and deploy

```bash
git checkout main && git merge --no-ff v2-server-decides && git push origin main
```

Render builds automatically. The first boot downloads the model (~500 MB) into `/data/hf`.

## 4. Smoke tests

```bash
curl https://<service>.onrender.com/health          # model_ready: true, model_source: IdoCohen220/...
curl -X POST https://<service>.onrender.com/classify -H "Content-Type: application/json" \
     -d '{"text":"nobody wants you here, just leave the group"}'   # flagged: exclusion
python eval/run_gold_live.py --base https://<service>.onrender.com
```

## 5. Rollback

Delete `MODEL_ID` on Render and redeploy. `MODEL_DIR` still points to the old DistilBERT on the disk.
If the v2 code itself is the problem: `git revert -m 1 <merge commit>` on main.
