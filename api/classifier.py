"""Loads the model once and exposes classify() to the routes.

Where the model comes from, in order:
  1. MODEL_ID  - a Hugging Face Hub repo, e.g. "idocohenman-del/cyberbully-roberta"
  2. MODEL_DIR - a local folder (the old Google-Drive download still works)
"""
import logging
import os
import threading
from pathlib import Path

from .predictor import Predictor

log = logging.getLogger(__name__)

_predictor = None
_load_error = None
_lock = threading.Lock()

_MODEL_ID = os.getenv("MODEL_ID", "").strip()
_MODEL_DIR = Path(os.getenv(
    "MODEL_DIR",
    str(Path(__file__).parent.parent / "models" / "distilbert_colab" / "distilbert_cyberbullying"),
))


def _get_predictor() -> Predictor:
    global _predictor, _load_error
    if _predictor is not None:
        return _predictor
    with _lock:
        if _predictor is not None:
            return _predictor
        if _load_error is not None:
            raise _load_error
        source = _MODEL_ID or str(_MODEL_DIR)
        if not _MODEL_ID and not _MODEL_DIR.exists():
            _load_error = FileNotFoundError(
                f"No model: set MODEL_ID (Hugging Face repo) or put the model in {_MODEL_DIR}")
            raise _load_error
        try:
            _predictor = Predictor(source)
        except Exception as exc:
            _load_error = exc
            raise
    return _predictor


def classify(text: str) -> dict:
    return _get_predictor().predict(text)


def is_model_ready() -> bool:
    try:
        _get_predictor()
        return True
    except Exception:
        return False
