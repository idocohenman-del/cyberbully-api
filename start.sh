#!/bin/bash
set -e

# The model is downloaded straight into MODEL_DIR (see below)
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
    if [ -n "${MODEL_URLS:-}" ]; then
        # Plain HTTPS download (e.g. the model-v2.4 branch on GitHub), checked against MODEL_SHA256
        echo "Downloading model from MODEL_URLS..."
        MODEL_DIR="$MODEL_DIR" python -m api.fetch_model
    elif [ -n "$MODEL_DRIVE_URL" ]; then
        echo "Downloading model from Google Drive (one-time per disk)..."
        # Download straight into MODEL_DIR. Newer gdown writes the folder's files flat into -O,
        # older gdown made a sub-folder: handle both so MODEL_DIR always holds the model files.
        mkdir -p "$MODEL_DIR"
        gdown --folder "$MODEL_DRIVE_URL" -O "$MODEL_DIR"
        if [ ! -f "$MODEL_DIR/config.json" ]; then
            cfg=$(find "$MODEL_DIR" -mindepth 2 -maxdepth 2 -name config.json | head -1)
            if [ -n "$cfg" ]; then mv "$(dirname "$cfg")"/* "$MODEL_DIR"/; fi
        fi
        echo "Model download complete: $(ls "$MODEL_DIR" | tr '\n' ' ')"
    else
        echo "WARNING: MODEL_DRIVE_URL is not set — classify endpoint will be unavailable."
    fi
else
    echo "Model already present at $MODEL_DIR — skipping download."
fi

exec python -m uvicorn api.main:app --host 0.0.0.0 --port "${PORT:-8000}"
