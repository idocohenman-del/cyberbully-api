#!/bin/bash
set -e

# gdown downloads into /data/<folder-name>, so MODEL_DIR points there directly
MODEL_DIR="${MODEL_DIR:-/data/distilbert_cyberbullying}"
MODEL_DRIVE_URL="${MODEL_DRIVE_URL:-}"

# Hugging Face cache on the persistent disk, so the model downloads once, not every deploy
export HF_HOME="${HF_HOME:-/data/hf}"
mkdir -p "$HF_HOME" 2>/dev/null || true

# MODEL_ID set → the API loads it from the Hugging Face Hub itself; no Drive download.
if [ -n "${MODEL_ID:-}" ]; then
    echo "Using model $MODEL_ID from the Hugging Face Hub (cached in $HF_HOME)."
# Otherwise: download the old model from Google Drive on first boot
elif [ ! -f "$MODEL_DIR/model.safetensors" ] && [ ! -f "$MODEL_DIR/model.onnx" ]; then
    echo "Model not found at $MODEL_DIR"
    if [ -n "$MODEL_DRIVE_URL" ]; then
        echo "Downloading model from Google Drive (one-time per disk)..."
        mkdir -p /data
        gdown --folder "$MODEL_DRIVE_URL" -O /data
        echo "Model download complete."
    else
        echo "WARNING: MODEL_DRIVE_URL is not set — classify endpoint will be unavailable."
    fi
else
    echo "Model already present at $MODEL_DIR — skipping download."
fi

exec python -m uvicorn api.main:app --host 0.0.0.0 --port "${PORT:-8000}"
