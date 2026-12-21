"""
Text classifier used by the API.

Supports two kinds of model folders (or Hugging Face Hub repos):

* the original binary DistilBERT (2 labels: safe / bullying), and
* the new multi-label model, whose config.json has
  problem_type == "multi_label_classification" and one label per category
  (insult, exclusion, threat, sexual, self_harm, identity_hate).
  thresholds.json next to the weights holds a calibrated threshold per
  category. If it is missing, every category falls back to 0.5 (with a
  warning in the log) instead of crashing.

Every prediction returns the same shape, so the routes do not care which
model is loaded:

    {"prob_bully": float, "categories": {name: prob}, "flagged": [names],
     "severity": 0-3}

Environment knobs (all optional):
    HF_TOKEN                   token for a private Hugging Face repo
    HF_HOME                    download cache (on Render: /data/hf, the persistent disk)
    MAX_LENGTH                 tokenizer max_length; default 96 for multi-label (as trained), 128 binary
    BULLY_THRESHOLD            binary (old DistilBERT) threshold, default 0.85
    BULLY_THRESHOLD_<CATEGORY> override one multi-label threshold, e.g. BULLY_THRESHOLD_INSULT=0.6
"""
import json
import types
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
MILD_LEVEL = 0.35          # below threshold but leaning harmful -> severity 1 (never alerts alone)
BINARY_THRESHOLD = float(os.getenv("BULLY_THRESHOLD", "0.85"))
MULTI_MAX_LENGTH = 96      # the v2 notebooks train and calibrate with max_length=96
BINARY_MAX_LENGTH = 128    # the old DistilBERT was trained with 128

# "Dana: you're so..." or "Dana @ Class 7B: ..." at the start of a notification
_SENDER_PREFIX = re.compile(r"^\s*[^:\n]{1,30}?:\s+(?=\S)")
_URL = re.compile(r"https?://\S+|www\.\S+")
_MENTION = re.compile(r"@\w+")
_REPEAT = re.compile(r"(.)\1{3,}")
_GENERIC_LABEL = re.compile(r"^LABEL_\d+$")


def clean(text: str, strip_sender: bool = True) -> str:
    """Normalise a notification before it reaches the model.

    Unlike the old cleaner this keeps punctuation and emoji (they carry tone),
    and only removes things that add noise: URLs, @handles, the "Name: "
    prefix that messaging apps add to notifications, and long letter runs.
    Must stay identical to clean() in the training notebooks.
    """
    if not isinstance(text, str):
        return ""
    if strip_sender:
        text = _SENDER_PREFIX.sub("", text, count=1)
    text = _URL.sub(" http ", text)
    text = _MENTION.sub("@user", text)
    text = _REPEAT.sub(r"\1\1\1", text)
    return re.sub(r"\s+", " ", text).strip()


# ── pure helpers (no torch; unit-tested in tests/test_predictor.py) ───────────

def labels_from_config(cfg) -> list:
    """Label names in logit order. Tolerates string keys in id2label and, for a
    6-label model saved without names (LABEL_0..LABEL_5), assumes CATEGORIES order."""
    id2label = {int(k): v for k, v in (getattr(cfg, "id2label", None) or {}).items()}
    n = int(getattr(cfg, "num_labels", len(id2label)))
    labels = [id2label.get(i, f"LABEL_{i}") for i in range(n)]
    if n == len(CATEGORIES) and all(_GENERIC_LABEL.match(l) for l in labels):
        log.warning("config.json has no label names; assuming the training order %s", CATEGORIES)
        labels = list(CATEGORIES)
    return labels


def is_multi_label(cfg, labels) -> bool:
    if getattr(cfg, "problem_type", None) == "multi_label_classification":
        return True
    # problem_type lost (e.g. config re-saved by hand) but the labels are our categories
    if len(labels) > 2 and set(labels) <= set(CATEGORIES):
        log.warning("problem_type is %r but labels are categories: treating as multi-label",
                    getattr(cfg, "problem_type", None))
        return True
    return False


def parse_thresholds(raw, labels) -> dict:
    """Turn the content of thresholds.json into {label: threshold}.

    Accepts {"insult": 0.42, ...} or {"thresholds": {...}} (metrics.json style).
    Unknown keys and bad values are ignored with a warning; labels the file
    does not mention get DEFAULT_THRESHOLD.
    """
    if isinstance(raw, dict) and isinstance(raw.get("thresholds"), dict):
        raw = raw["thresholds"]
    out = {lab: DEFAULT_THRESHOLD for lab in labels}
    if not isinstance(raw, dict):
        log.warning("thresholds.json is not a JSON object; using %.2f for every category",
                    DEFAULT_THRESHOLD)
        return out
    unknown = sorted(set(raw) - set(labels))
    if unknown:
        log.warning("thresholds.json has keys the model does not output, ignored: %s", unknown)
    missing = [lab for lab in labels if lab not in raw]
    if missing:
        log.warning("thresholds.json has no value for %s; using %.2f", missing, DEFAULT_THRESHOLD)
    for lab in labels:
        if lab not in raw:
            continue
        try:
            v = float(raw[lab])
        except (TypeError, ValueError):
            v = -1.0
        if 0.0 < v < 1.0:
            out[lab] = v
        else:
            log.warning("threshold for %s is %r (must be between 0 and 1); using %.2f",
                        lab, raw[lab], DEFAULT_THRESHOLD)
    return out


def env_threshold_overrides(thresholds: dict) -> dict:
    """BULLY_THRESHOLD_<CATEGORY>=0.6 on Render overrides one category without retraining."""
    out = dict(thresholds)
    for lab in out:
        v = os.getenv(f"BULLY_THRESHOLD_{lab.upper()}")
        if v:
            try:
                f = float(v)
                if 0.0 < f < 1.0:
                    out[lab] = f
                    log.info("threshold for %s overridden by env: %.2f", lab, f)
                    continue
            except ValueError:
                pass
            log.warning("ignoring BULLY_THRESHOLD_%s=%r (must be between 0 and 1)", lab.upper(), v)
    return out


def load_thresholds(source: str, labels, token=None, cache_dir=None) -> dict:
    """thresholds.json from a local model folder or a (possibly private) Hub repo.
    Never raises: anything wrong means 0.5 per category plus a logged warning."""
    raw = None
    where = None
    local = Path(source)
    try:
        if local.is_dir():
            f = local / "thresholds.json"
            if f.exists():
                raw, where = json.loads(f.read_text(encoding="utf-8")), str(f)
        else:
            from huggingface_hub import hf_hub_download

            path = hf_hub_download(source, "thresholds.json", cache_dir=cache_dir, token=token)
            raw, where = json.loads(Path(path).read_text(encoding="utf-8")), f"{source}/thresholds.json"
    except Exception as exc:  # missing file, 401 on a private repo without token, bad JSON...
        log.warning("could not read thresholds.json from %s (%s: %s)", source, type(exc).__name__, exc)
        raw = None
    if raw is None:
        log.warning("thresholds.json not found for %s: using %.2f for every category",
                    source, DEFAULT_THRESHOLD)
        return env_threshold_overrides({lab: DEFAULT_THRESHOLD for lab in labels})
    log.info("thresholds loaded from %s", where)
    return env_threshold_overrides(parse_thresholds(raw, labels))


def verdict_multi(cats: dict, thresholds: dict) -> dict:
    """Probabilities per category -> flagged categories + severity 0-3."""
    flagged = [c for c, p in cats.items() if p >= thresholds.get(c, DEFAULT_THRESHOLD)]
    severity = max((BASE_SEVERITY.get(c, 2) for c in flagged), default=0)
    top = max(cats.values(), default=0.0)
    # Below threshold but clearly leaning one way: mild, never alerts on its own.
    if not flagged and top >= MILD_LEVEL:
        severity = 1
    return {"prob_bully": float(top), "categories": cats, "flagged": flagged, "severity": severity}


def verdict_binary(p_bully: float, threshold: float = None) -> dict:
    threshold = BINARY_THRESHOLD if threshold is None else threshold
    flagged = ["bullying"] if p_bully >= threshold else []
    return {"prob_bully": float(p_bully), "categories": {"bullying": float(p_bully)},
            "flagged": flagged, "severity": 2 if flagged else 0}


# ── the model wrapper ─────────────────────────────────────────────────────────

class Predictor:
    def __init__(self, source: str, token: str = None, model=None, tokenizer=None):
        """source: local folder or Hub repo id. model/tokenizer can be injected (tests)."""
        cache = os.getenv("HF_HOME") or None
        token = token if token is not None else (os.getenv("HF_TOKEN", "").strip() or None)
        self._onnx = None
        onnx_file = Path(source) / "model.onnx" if Path(source).is_dir() else None
        if (model is None or tokenizer is None) and onnx_file is not None and onnx_file.exists():
            # Compressed int8 ONNX model (colab/export_onnx.py): ~4x smaller, fits a 512 MB server.
            # Deliberately no torch / transformers import here: those alone cost ~300 MB of RAM.
            import onnxruntime as ort
            from tokenizers import Tokenizer

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 1
            opts.enable_cpu_mem_arena = False      # lower peak memory on a small box
            self._onnx = ort.InferenceSession(str(onnx_file), opts, providers=["CPUExecutionProvider"])
            tokenizer = Tokenizer.from_file(str(Path(source) / "tokenizer.json"))
            for off in ("no_padding", "no_truncation"):   # tokenizer.json may carry the notebook's pad-to-96
                if hasattr(tokenizer, off):              # setting; we cut ourselves, keeping </s>
                    getattr(tokenizer, off)()
            raw = json.loads((Path(source) / "config.json").read_text())
            id2label = raw.get("id2label") or {}
            model = types.SimpleNamespace(config=types.SimpleNamespace(
                id2label=id2label, num_labels=len(id2label) or raw.get("num_labels", 2),
                problem_type=raw.get("problem_type")))
        if model is None or tokenizer is None:
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer

            kw = {"cache_dir": cache}
            if token:
                kw["token"] = token   # private Hub repo
            tokenizer = AutoTokenizer.from_pretrained(source, **kw)
            model = AutoModelForSequenceClassification.from_pretrained(source, **kw)
            model.eval()
            torch.set_num_threads(max(1, os.cpu_count() or 1))
        self._tok, self._model = tokenizer, model

        cfg = self._model.config
        self.labels = labels_from_config(cfg)
        self.multi_label = is_multi_label(cfg, self.labels)
        default_len = MULTI_MAX_LENGTH if self.multi_label else BINARY_MAX_LENGTH
        self.max_length = int(os.getenv("MAX_LENGTH", default_len))
        if self.multi_label:
            unknown = [l for l in self.labels if l not in CATEGORIES]
            if unknown:
                log.warning("model outputs labels the app does not know: %s (severity 2 assumed)", unknown)
            self.thresholds = load_thresholds(source, self.labels, token=token, cache_dir=cache)
        else:
            self.thresholds = {}
        log.info("Model loaded from %s (%s, labels=%s, max_length=%d, thresholds=%s)", source,
                 "multi-label" if self.multi_label else "binary", self.labels, self.max_length,
                 self.thresholds or f"binary {BINARY_THRESHOLD}")

    def predict(self, text: str) -> dict:
        cleaned = clean(text)
        if not cleaned:
            return {"prob_bully": 0.0, "categories": {}, "flagged": [], "severity": 0}

        if self._onnx is not None:
            import numpy as np

            enc = self._tok.encode(cleaned)
            ids, mask = list(enc.ids), list(enc.attention_mask)
            if len(ids) > self.max_length:              # keep the closing </s> when cutting
                ids = ids[: self.max_length - 1] + ids[-1:]
                mask = mask[: self.max_length]
            logits = self._onnx.run(None, {"input_ids": np.array([ids], dtype=np.int64),
                                           "attention_mask": np.array([mask], dtype=np.int64)})[0][0]
            if not self.multi_label:
                e = np.exp(logits - logits.max())
                return verdict_binary(float((e / e.sum())[1]))
            probs = (1 / (1 + np.exp(-logits))).tolist()
            return verdict_multi({lab: float(p) for lab, p in zip(self.labels, probs)}, self.thresholds)

        import torch

        enc = self._tok(cleaned, return_tensors="pt", truncation=True, max_length=self.max_length)
        with torch.no_grad():
            logits = self._model(**enc).logits[0]

        if not self.multi_label:
            probs = torch.softmax(logits, dim=-1).tolist()
            return verdict_binary(float(probs[1]))

        probs = torch.sigmoid(logits).tolist()
        cats = {lab: float(p) for lab, p in zip(self.labels, probs)}
        return verdict_multi(cats, self.thresholds)
