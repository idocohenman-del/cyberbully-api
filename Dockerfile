FROM python:3.10-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt gdown

# CPU-only PyTorch + ML inference deps (separate layer for caching)
RUN pip install --no-cache-dir numpy transformers accelerate huggingface_hub
# onnxruntime runs the compressed int8 model (colab/export_onnx.py) in ~4x less memory than torch
RUN pip install --no-cache-dir onnxruntime "tokenizers<1"
# (tokenizers 1.x renamed Tokenizer.encode; the ONNX path in api/predictor.py uses the 0.x API)
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

# Optional: sentencepiece (+ protobuf) is needed ONLY if the chosen model is DeBERTa-v3
# (microsoft/deberta-v3-base uses a SentencePiece tokenizer; transformers may need it to
# load or convert that tokenizer). RoBERTa and DistilBERT don't need it, so it's off by
# default to keep the image small. Turn on with:
#   docker build --build-arg INSTALL_SENTENCEPIECE=1 .
# or on Render add the env var INSTALL_SENTENCEPIECE=1 (Render passes env vars to the
# Docker build as build args) and redeploy.
ARG INSTALL_SENTENCEPIECE=0
RUN if [ "$INSTALL_SENTENCEPIECE" = "1" ]; then \
        pip install --no-cache-dir sentencepiece protobuf; \
    fi

COPY api/ ./api/
COPY src/ ./src/
# (api/ no longer imports src/; it is copied only for the old training scripts)
# cache-bust: force rebuild of app layers

COPY start.sh ./start.sh
RUN chmod +x ./start.sh

EXPOSE 8000

CMD ["./start.sh"]
