"""Unit tests for api/predictor.py. No torch, no transformers, no download needed:
the model, tokenizer and (if torch is not installed) torch itself are faked.

    python -m pytest tests/test_predictor.py -q
    python tests/test_predictor.py          # also works without pytest
"""
import json
import logging
import math
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from api import predictor as P  # noqa: E402  (imports no torch at module level)
from api.predictor import CATEGORIES, Predictor, clean  # noqa: E402


# ── fakes ─────────────────────────────────────────────────────────────────────

class _Vec(list):
    def tolist(self):
        return list(self)


def _fake_torch():
    t = types.ModuleType("torch")

    class _NoGrad:
        def __enter__(self): return self
        def __exit__(self, *a): return False

    t.no_grad = _NoGrad
    t.sigmoid = lambda v: _Vec(1 / (1 + math.exp(-x)) for x in v)

    def softmax(v, dim=-1):
        e = [math.exp(x - max(v)) for x in v]
        return _Vec(x / sum(e) for x in e)
    t.softmax = softmax
    t.set_num_threads = lambda n: None
    return t


try:
    import torch  # noqa: F401
except ImportError:
    sys.modules["torch"] = _fake_torch()
# Predictor.predict does `import torch`; always use the fake so logits can be plain lists.
_REAL_TORCH = sys.modules.get("torch")


def logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)   # 0.0 / 1.0 probabilities in fixtures
    return math.log(p / (1 - p))


class FakeConfig:
    def __init__(self, labels, problem_type="multi_label_classification", str_keys=False):
        self.num_labels = len(labels)
        self.id2label = {(str(i) if str_keys else i): l for i, l in enumerate(labels)}
        self.problem_type = problem_type


class FakeModel:
    """Returns fixed logits; records nothing else."""
    def __init__(self, cfg, logits):
        self.config, self._logits = cfg, list(logits)

    def __call__(self, **enc):
        return types.SimpleNamespace(logits=[_Vec(self._logits)])


class FakeTokenizer:
    def __init__(self):
        self.calls = []

    def __call__(self, text, **kw):
        self.calls.append((text, kw))
        return {"input_ids": [0]}


def make(probs, labels=CATEGORIES, folder=None, problem_type="multi_label_classification", str_keys=False):
    cfg = FakeConfig(labels, problem_type, str_keys)
    model = FakeModel(cfg, [logit(p) for p in probs])
    tok = FakeTokenizer()
    src = folder or tempfile.mkdtemp(prefix="cbg-model-")
    return Predictor(src, token="", model=model, tokenizer=tok), tok


def folder_with_thresholds(th):
    d = tempfile.mkdtemp(prefix="cbg-model-")
    Path(d, "thresholds.json").write_text(json.dumps(th))
    return d


def _with_fake_torch(fn):
    def run(*a, **k):
        saved = sys.modules.get("torch")
        sys.modules["torch"] = _fake_torch()
        try:
            return fn(*a, **k)
        finally:
            if saved is not None:
                sys.modules["torch"] = saved
    run.__name__ = fn.__name__
    return run


# ── clean() ───────────────────────────────────────────────────────────────────

def test_clean_strips_sender_prefix():
    assert clean("Dana: you're so annoying") == "you're so annoying"
    assert clean("Dana @ Class 7B: nobody likes you") == "nobody likes you"
    # only the first prefix goes; later colons stay
    assert clean("Dana: note: bring snacks") == "note: bring snacks"
    assert clean("no prefix here") == "no prefix here"
    assert clean("Dana: hi", strip_sender=False) == "Dana: hi"


def test_clean_does_not_eat_long_prefix_or_times():
    long_name = "the quick brown fox jumps over lazy dogs: hello"  # 39 chars, varied letters
    assert clean(long_name) == long_name           # > 30 chars is not a sender name
    assert clean("10:30 practice?") == "10:30 practice?"   # no space after the colon


def test_clean_urls_mentions_repeats_whitespace():
    assert clean("look https://evil.example/x?y=1 lol") == "look http lol"
    assert clean("see www.site.com now") == "see http now"
    assert clean("@dana_22 you're out") == "@user you're out"
    assert clean("noooooooo wayyyyy") == "nooo wayyy"
    assert clean("sooo") == "sooo"                  # 3 repeats is left alone
    assert clean("  a \n\t b  ") == "a b"


def test_clean_keeps_emoji_and_punctuation():
    assert clean("Dana: you're a 🤡!!! 😂😂") == "you're a 🤡!!! 😂😂"
    assert clean("😭😭😭😭😭") == "😭😭😭"           # emoji runs are shortened, not removed


def test_clean_non_string():
    assert clean(None) == "" and clean(123) == ""


# ── severity logic ────────────────────────────────────────────────────────────

def cats(**kw):
    d = {c: 0.01 for c in CATEGORIES}
    d.update(kw)
    return d


TH = {c: 0.5 for c in CATEGORIES}


def test_severity_safe_mild_and_levels():
    assert P.verdict_multi(cats(), TH)["severity"] == 0
    v = P.verdict_multi(cats(insult=0.40), TH)         # leaning harmful, below threshold
    assert v["flagged"] == [] and v["severity"] == 1
    assert P.verdict_multi(cats(insult=0.34), TH)["severity"] == 0
    for c in ("insult", "exclusion", "identity_hate"):
        assert P.verdict_multi(cats(**{c: 0.9}), TH)["severity"] == 2, c
    for c in ("threat", "sexual", "self_harm"):
        assert P.verdict_multi(cats(**{c: 0.9}), TH)["severity"] == 3, c


def test_severity_is_max_over_flagged_and_prob_is_max():
    v = P.verdict_multi(cats(insult=0.9, threat=0.6), TH)
    assert set(v["flagged"]) == {"insult", "threat"} and v["severity"] == 3
    assert v["prob_bully"] == 0.9


def test_unknown_category_defaults_to_severity_2():
    v = P.verdict_multi({"doxxing": 0.9}, {})
    assert v["flagged"] == ["doxxing"] and v["severity"] == 2


def test_binary_verdict():
    assert P.verdict_binary(0.9, 0.85)["flagged"] == ["bullying"]
    assert P.verdict_binary(0.9, 0.85)["severity"] == 2
    assert P.verdict_binary(0.5, 0.85) == {"prob_bully": 0.5, "categories": {"bullying": 0.5},
                                           "flagged": [], "severity": 0}


# ── thresholds ────────────────────────────────────────────────────────────────

def test_per_category_threshold_applies():
    th = dict(TH, insult=0.8, threat=0.3)
    v = P.verdict_multi(cats(insult=0.7, threat=0.35), th)
    assert v["flagged"] == ["threat"]
    assert P.verdict_multi(cats(insult=0.8), th)["flagged"] == ["insult"]   # >= threshold


def test_parse_thresholds_formats_and_bad_values():
    assert P.parse_thresholds({"thresholds": {"insult": 0.4}}, ["insult"]) == {"insult": 0.4}
    out = P.parse_thresholds({"insult": 0.4, "extra": 0.9, "threat": 7, "sexual": "x"},
                             ["insult", "threat", "sexual", "self_harm"])
    assert out == {"insult": 0.4, "threat": 0.5, "sexual": 0.5, "self_harm": 0.5}
    assert P.parse_thresholds(["nope"], ["insult"]) == {"insult": 0.5}


def test_env_override():
    os.environ["BULLY_THRESHOLD_INSULT"] = "0.66"
    os.environ["BULLY_THRESHOLD_THREAT"] = "2"       # invalid, ignored
    try:
        out = P.env_threshold_overrides({"insult": 0.4, "threat": 0.3})
    finally:
        del os.environ["BULLY_THRESHOLD_INSULT"], os.environ["BULLY_THRESHOLD_THREAT"]
    assert out == {"insult": 0.66, "threat": 0.3}


def test_missing_thresholds_falls_back_with_warning(caplog=None):
    folder = tempfile.mkdtemp(prefix="cbg-model-")   # no thresholds.json
    records = []
    h = logging.Handler()
    h.emit = records.append
    P.log.addHandler(h)
    try:
        th = P.load_thresholds(folder, CATEGORIES)
    finally:
        P.log.removeHandler(h)
    assert th == {c: 0.5 for c in CATEGORIES}
    assert any(r.levelno == logging.WARNING and "thresholds.json" in r.getMessage() for r in records)


def test_broken_thresholds_json_does_not_crash():
    d = tempfile.mkdtemp(prefix="cbg-model-")
    Path(d, "thresholds.json").write_text("{not json")
    assert P.load_thresholds(d, ["insult"]) == {"insult": 0.5}


def test_hub_thresholds_download_passes_token():
    seen = {}
    d = tempfile.mkdtemp()
    Path(d, "thresholds.json").write_text(json.dumps({"insult": 0.42}))
    fake_hub = types.ModuleType("huggingface_hub")

    def hf_hub_download(repo_id, filename, cache_dir=None, token=None):
        seen.update(repo_id=repo_id, filename=filename, token=token)
        return str(Path(d, filename))
    fake_hub.hf_hub_download = hf_hub_download
    saved = sys.modules.get("huggingface_hub")
    sys.modules["huggingface_hub"] = fake_hub
    try:
        th = P.load_thresholds("someone/private-repo", ["insult"], token="hf_secret")
    finally:
        if saved is not None:
            sys.modules["huggingface_hub"] = saved
        else:
            del sys.modules["huggingface_hub"]
    assert th == {"insult": 0.42}
    assert seen == {"repo_id": "someone/private-repo", "filename": "thresholds.json", "token": "hf_secret"}


def test_hub_error_falls_back():
    fake_hub = types.ModuleType("huggingface_hub")

    def hf_hub_download(*a, **k):
        raise PermissionError("401 Unauthorized")
    fake_hub.hf_hub_download = hf_hub_download
    saved = sys.modules.get("huggingface_hub")
    sys.modules["huggingface_hub"] = fake_hub
    try:
        assert P.load_thresholds("someone/private-repo", ["insult"]) == {"insult": 0.5}
    finally:
        if saved is not None:
            sys.modules["huggingface_hub"] = saved
        else:
            del sys.modules["huggingface_hub"]


# ── Predictor end-to-end with a fake model ────────────────────────────────────

@_with_fake_torch
def test_predictor_maps_logits_to_labels_in_config_order():
    th = {"insult": 0.7, "exclusion": 0.5, "threat": 0.3, "sexual": 0.5, "self_harm": 0.5, "identity_hate": 0.5}
    probs = [0.65, 0.1, 0.35, 0.05, 0.02, 0.01]          # same order as CATEGORIES
    pr, tok = make(probs, folder=folder_with_thresholds(th))
    assert pr.multi_label and pr.labels == CATEGORIES and pr.thresholds == th
    v = pr.predict("Dana: you're so dumb 🤡")
    assert v["flagged"] == ["threat"] and v["severity"] == 3            # insult 0.65 < its 0.7
    assert abs(v["categories"]["insult"] - 0.65) < 1e-6
    assert abs(v["prob_bully"] - 0.65) < 1e-6
    text, kw = tok.calls[0]
    assert text == "you're so dumb 🤡"                                    # cleaned before tokenising
    assert kw["max_length"] == 96 and kw["truncation"] is True


@_with_fake_torch
def test_predictor_label_order_comes_from_config_not_constant():
    labels = list(reversed(CATEGORIES))                  # identity_hate first
    pr, _ = make([0.9, 0, 0, 0, 0, 0], labels=labels, str_keys=True)
    assert pr.labels == labels
    v = pr.predict("text")
    assert v["flagged"] == ["identity_hate"]


@_with_fake_torch
def test_predictor_without_thresholds_uses_half():
    pr, _ = make([0.55, 0.45, 0, 0, 0, 0])
    assert pr.thresholds == {c: 0.5 for c in CATEGORIES}
    assert pr.predict("hello")["flagged"] == ["insult"]


@_with_fake_torch
def test_predictor_generic_labels_assume_training_order():
    pr, _ = make([0, 0, 0.9, 0, 0, 0], labels=[f"LABEL_{i}" for i in range(6)])
    assert pr.labels == CATEGORIES and pr.predict("x")["flagged"] == ["threat"]


@_with_fake_torch
def test_predictor_binary_old_model():
    cfg = FakeConfig(["LABEL_0", "LABEL_1"], problem_type=None)
    pr = Predictor(tempfile.mkdtemp(), token="", model=FakeModel(cfg, [0.0, 3.0]), tokenizer=FakeTokenizer())
    assert not pr.multi_label and pr.max_length == 128
    v = pr.predict("you suck")
    assert v["flagged"] == ["bullying"] and v["severity"] == 2 and "bullying" in v["categories"]


@_with_fake_torch
def test_predictor_empty_text():
    pr, tok = make([0.9] * 6)
    assert pr.predict("   ") == {"prob_bully": 0.0, "categories": {}, "flagged": [], "severity": 0}
    assert tok.calls == []


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception as exc:
            failed += 1
            print("FAIL", fn.__name__, type(exc).__name__, exc)
    print(f"{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
