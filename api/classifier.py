"""Loads the model once and exposes classify() to the routes.

Where the model comes from, in order:
  1. MODEL_ID  - a Hugging Face Hub repo, e.g. "IdoCohen220/cyberbully-roberta-v2"
                 (private repo: also set HF_TOKEN, a read token)
  2. MODEL_DIR - a local folder (the old Google-Drive download still works)

Rollback to the old model = remove MODEL_ID on Render; MODEL_DIR still points at
the DistilBERT folder on the persistent disk.
"""
import logging
import os
import threading
import time
from pathlib import Path

from .predictor import Predictor

log = logging.getLogger(__name__)

RETRY_AFTER_S = float(os.getenv("MODEL_RETRY_SECONDS", "60"))


class ModelUnavailable(FileNotFoundError):
    """Model could not be loaded. Subclass of FileNotFoundError so the routes,
    which already turn FileNotFoundError into HTTP 503, keep working."""


_predictor = None
_load_error = None
_load_error_at = 0.0
_lock = threading.Lock()


def _normalise_model_id(v: str) -> str:
    v = (v or "").strip().strip("/")
    for prefix in ("https://huggingface.co/", "http://huggingface.co/", "huggingface.co/"):
        if v.startswith(prefix):
            v = v[len(prefix):]
    parts = v.split("/")
    return "/".join(parts[:2]) if len(parts) >= 2 else v   # drop /tree/main etc.


_MODEL_ID = _normalise_model_id(os.getenv("MODEL_ID", ""))
_HF_TOKEN = os.getenv("HF_TOKEN", "").strip() or None
_MODEL_DIR = Path(os.getenv(
    "MODEL_DIR",
    str(Path(__file__).parent.parent / "models" / "distilbert_colab" / "distilbert_cyberbullying"),
))


def model_source(public: bool = False) -> str:
    """Repo id or local folder. public=True (for /health) shows only the folder name."""
    if _MODEL_ID:
        return _MODEL_ID
    return f"local:{_MODEL_DIR.name}" if public else str(_MODEL_DIR)


def _get_predictor() -> Predictor:
    global _predictor, _load_error, _load_error_at
    if _predictor is not None:
        return _predictor
    with _lock:
        if _predictor is not None:
            return _predictor
        # A failed load (Hub down, bad token) is retried after RETRY_AFTER_S instead of
        # keeping the model off until the next restart.
        if _load_error is not None and time.monotonic() - _load_error_at < RETRY_AFTER_S:
            raise _load_error
        source = model_source()
        if not _MODEL_ID and not _MODEL_DIR.exists():
            _load_error = ModelUnavailable(
                f"No model: set MODEL_ID (Hugging Face repo) or put the model in {_MODEL_DIR}")
            _load_error_at = time.monotonic()
            raise _load_error
        try:
            _predictor = Predictor(source, token=_HF_TOKEN)
            _load_error = None
        except Exception as exc:
            hint = " (private repo? set HF_TOKEN)" if _MODEL_ID and not _HF_TOKEN else ""
            log.error("Model load from %s failed: %s: %s%s", source, type(exc).__name__, exc, hint)
            _load_error = ModelUnavailable(f"Model could not be loaded from {source}{hint}")
            _load_error.__cause__ = exc
            _load_error_at = time.monotonic()
            raise _load_error
    return _predictor


def classify(text: str) -> dict:
    return _get_predictor().predict(text)


def is_model_ready() -> bool:
    try:
        _get_predictor()
        return True
    except Exception:
        return False
