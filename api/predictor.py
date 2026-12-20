"""
Text classifier used by the API.

Supports two kinds of model folders (or Hugging Face Hub repos):

* the original binary DistilBERT (2 labels: safe / bullying), and
* the new multi-label model, whose config.json has
  problem_type == "multi_label_classification" and one label per category
  (insult, exclusion, threat, sexual, self_harm, identity_hate).
  An optional thresholds.json next to the weights holds a calibrated
  threshold per category.

Every prediction returns the same shape, so the routes do not care which
model is loaded:

    {"prob_bully": float, "categories": {name: prob}, "flagged": [names],
     "severity": 0-3}
"""
import json
import logging
import os
import re
from pathlib import Path

log = logging.getLogger(__name__)

CATEGORIES = ["insult", "exclusion", "threat", "sexual", "self_harm", "identity_hate"]

# How serious each category is on its own. 3 = tell the parent right away.
BASE_SEVERITY = {
    "insult": 2,
    "exclusion": 2,
    "identity_hate": 2,
    "threat": 3,
    "sexual": 3,
    "self_harm": 3,
}

DEFAULT_THRESHOLD = 0.5
BINARY_THRESHOLD = float(os.getenv("BULLY_THRESHOLD", "0.85"))

# "Dana: you're so..." or "Dana @ Class 7B: ..." at the start of a notification
_SENDER_PREFIX = re.compile(r"^\s*[^:\n]{1,30}?:\s+(?=\S)")
_URL = re.compile(r"https?://\S+|www\.\S+")
_MENTION = re.compile(r"@\w+")
_REPEAT = re.compile(r"(.)\1{3,}")


def clean(text: str, strip_sender: bool = True) -> str:
    """Normalise a notification before it reaches the model.

    Unlike the old cleaner this keeps punctuation and emoji (they carry tone),
    and only removes things that add noise: URLs, @handles, the "Name: "
    prefix that messaging apps add to notifications, and long letter runs.
    """
    if not isinstance(text, str):
        return ""
    if strip_sender:
        text = _SENDER_PREFIX.sub("", text, count=1)
    text = _URL.sub(" http ", text)
    text = _MENTION.sub("@user", text)
    text = _REPEAT.sub(r"\1\1\1", text)
    return re.sub(r"\s+", " ", text).strip()


class Predictor:
    def __init__(self, source: str):
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        cache = os.getenv("HF_HOME") or None
        self._tok = AutoTokenizer.from_pretrained(source, cache_dir=cache)
        self._model = AutoModelForSequenceClassification.from_pretrained(source, cache_dir=cache)
        self._model.eval()
        torch.set_num_threads(max(1, os.cpu_count() or 1))

        cfg = self._model.config
        self.multi_label = getattr(cfg, "problem_type", None) == "multi_label_classification"
        self.labels = [cfg.id2label[i] for i in range(cfg.num_labels)]
        self.thresholds = {c: DEFAULT_THRESHOLD for c in self.labels}
        th_file = Path(source) / "thresholds.json"
        if th_file.exists():
            self.thresholds.update(json.loads(th_file.read_text()))
        else:
            try:  # thresholds.json stored in a Hub repo
                from huggingface_hub import hf_hub_download

                path = hf_hub_download(source, "thresholds.json", cache_dir=cache)
                self.thresholds.update(json.loads(Path(path).read_text()))
            except Exception:
                pass
        log.info("Model loaded from %s (%s, labels=%s)", source,
                 "multi-label" if self.multi_label else "binary", self.labels)

    def predict(self, text: str) -> dict:
        import torch

        cleaned = clean(text)
        if not cleaned:
            return {"prob_bully": 0.0, "categories": {}, "flagged": [], "severity": 0}

        enc = self._tok(cleaned, return_tensors="pt", truncation=True, max_length=128)
        with torch.no_grad():
            logits = self._model(**enc).logits[0]

        if not self.multi_label:
            probs = torch.softmax(logits, dim=-1).tolist()
            p = float(probs[1])
            flagged = ["bullying"] if p >= BINARY_THRESHOLD else []
            return {"prob_bully": p, "categories": {"bullying": p},
                    "flagged": flagged, "severity": 2 if flagged else 0}

        probs = torch.sigmoid(logits).tolist()
        cats = {lab: float(p) for lab, p in zip(self.labels, probs)}
        flagged = [c for c, p in cats.items() if p >= self.thresholds.get(c, DEFAULT_THRESHOLD)]
        severity = max((BASE_SEVERITY.get(c, 2) for c in flagged), default=0)
        # Below threshold but clearly leaning one way: mild, never alerts on its own.
        if not flagged and max(cats.values(), default=0) >= 0.35:
            severity = 1
        return {"prob_bully": max(cats.values(), default=0.0), "categories": cats,
                "flagged": flagged, "severity": severity}
