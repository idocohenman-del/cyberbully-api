"""The int8 ONNX path of api/predictor.py (MODEL_DIR/model.onnx), with a fake onnxruntime
session and a fake transformers tokenizer/config. torch must never be imported on this path
(it does not fit next to the model on the 512 MB Render instance)."""
import json
import math
import os
import sys
import types

import numpy as np
import pytest

from api import predictor as P
from api.predictor import CATEGORIES, Predictor, clean


def _logit(p):
    return math.log(p / (1 - p))


class FakeTok:
    """tokenizers.Tokenizer: encode(text).ids with <s>=0 ... </s>=2, optional padding."""
    def __init__(self):
        self.calls, self.pad_to = [], None

    def encode(self, text):
        self.calls.append(text)
        ids = [0] + [10 + i for i in range(len(text.split()))] + [2]
        if self.pad_to and len(ids) < self.pad_to:
            ids = ids + [1] * (self.pad_to - len(ids))
        return types.SimpleNamespace(ids=ids, attention_mask=[1 if i != 1 else 0 for i in ids])

    def no_padding(self):
        self.pad_to = None


class FakeSession:
    instances = []

    def __init__(self, path, opts=None, providers=None):
        self.path, self.opts, self.providers, self.feeds = path, opts, providers, []
        self.logits = None
        FakeSession.instances.append(self)

    def run(self, outputs, feeds):
        self.feeds.append(feeds)
        return [np.array([self.logits], dtype=np.float32)]


@pytest.fixture
def onnx_env(monkeypatch, tmp_path):
    FakeSession.instances.clear()
    ort = types.ModuleType("onnxruntime")
    ort.SessionOptions = lambda: types.SimpleNamespace(intra_op_num_threads=None, enable_cpu_mem_arena=True)
    ort.InferenceSession = FakeSession
    tok = FakeTok()
    tk = types.ModuleType("tokenizers")
    loaded = []
    tk.Tokenizer = types.SimpleNamespace(from_file=lambda path: loaded.append(path) or tok)
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    monkeypatch.setitem(sys.modules, "tokenizers", tk)
    monkeypatch.setitem(sys.modules, "torch", None)          # import torch -> ImportError
    monkeypatch.setitem(sys.modules, "transformers", None)   # ~300 MB: must not load on this path
    for k in [k for k in list(os.environ) if k.startswith("BULLY_THRESHOLD") or k == "MAX_LENGTH"]:
        monkeypatch.delenv(k)
    d = tmp_path / "roberta_int8"
    d.mkdir()
    (d / "model.onnx").write_bytes(b"fake")
    (d / "tokenizer.json").write_text("{}")

    def make(multi=True, thresholds=None, labels=CATEGORIES, pad_to=None):
        tok.pad_to = pad_to
        if multi:
            cfg = {"id2label": {str(i): l for i, l in enumerate(labels)},
                   "problem_type": "multi_label_classification"}
        else:
            cfg = {"id2label": {"0": "SAFE", "1": "BULLYING"}, "problem_type": "single_label_classification"}
        (d / "config.json").write_text(json.dumps(cfg))
        if thresholds is not None:
            (d / "thresholds.json").write_text(json.dumps(thresholds))
        p = Predictor(str(d))
        assert loaded[-1].endswith("tokenizer.json")
        return p, FakeSession.instances[-1], tok
    return make


def test_onnx_file_selects_onnx_session_on_cpu(onnx_env):
    p, sess, _ = onnx_env()
    assert p._onnx is sess and sess.path.endswith("model.onnx")
    assert sess.providers == ["CPUExecutionProvider"] and sess.opts.intra_op_num_threads == 1
    assert sess.opts.enable_cpu_mem_arena is False
    assert p.multi_label and p.labels == CATEGORIES and p.max_length == P.MULTI_MAX_LENGTH


def test_onnx_multilabel_sigmoid_and_thresholds(onnx_env):
    p, sess, tok = onnx_env(thresholds={"insult": 0.6, "threat": 0.3})
    probs = {"insult": 0.7, "exclusion": 0.1, "threat": 0.35, "sexual": 0.05, "self_harm": 0.02,
             "identity_hate": 0.4}
    sess.logits = [_logit(probs[c]) for c in CATEGORIES]
    r = p.predict("Dana: you are SOOOOO dumb http://x.y @noa")
    assert set(r["flagged"]) == {"insult", "threat"}          # identity_hate 0.4 < default 0.5
    assert r["severity"] == 3                                 # threat
    for c in CATEGORIES:
        assert abs(r["categories"][c] - probs[c]) < 1e-5
    feeds = sess.feeds[-1]
    assert set(feeds) == {"input_ids", "attention_mask"}
    assert all(v.dtype == np.int64 and v.shape[0] == 1 for v in feeds.values())
    assert tok.calls[-1] == clean("Dana: you are SOOOOO dumb http://x.y @noa")


def test_onnx_truncates_to_max_length_keeping_closing_token(onnx_env):
    p, sess, _ = onnx_env()
    sess.logits = [0.0] * 6
    p.predict(" ".join(["w"] * 300))
    ids = sess.feeds[-1]["input_ids"][0].tolist()
    assert len(ids) == 96 and ids[0] == 0 and ids[-1] == 2


def test_onnx_ignores_padding_saved_in_tokenizer_json(onnx_env):
    """A tokenizer.json saved with training-time padding must not feed pad ids as real
    tokens (the mask sent is all ones)."""
    p, sess, _ = onnx_env(pad_to=96)
    sess.logits = [0.0] * 6
    p.predict("short text")
    ids = sess.feeds[-1]["input_ids"][0].tolist()
    mask = sess.feeds[-1]["attention_mask"][0].tolist()
    assert 1 not in ids or all(m == 0 for i, m in zip(ids, mask) if i == 1)


def test_onnx_mild_and_safe(onnx_env):
    p, sess, _ = onnx_env(thresholds={c: 0.5 for c in CATEGORIES})
    sess.logits = [_logit(0.4)] + [_logit(0.01)] * 5
    r = p.predict("hmm")
    assert r["flagged"] == [] and r["severity"] == 1          # leaning harmful, never alerts alone
    sess.logits = [_logit(0.01)] * 6
    assert p.predict("see you at 5")["severity"] == 0


def test_onnx_binary_softmax(onnx_env):
    p, sess, _ = onnx_env(multi=False)
    assert not p.multi_label and p.max_length == P.BINARY_MAX_LENGTH
    sess.logits = [0.0, math.log(9.0)]                        # softmax -> 0.9 bullying
    r = p.predict("x")
    assert abs(r["prob_bully"] - 0.9) < 1e-6 and r["flagged"] == ["bullying"]   # 0.9 >= 0.85
    sess.logits = [0.0, 0.0]
    assert p.predict("x")["flagged"] == []


def test_onnx_empty_text_never_runs_model(onnx_env):
    p, sess, _ = onnx_env()
    assert p.predict("   ") == {"prob_bully": 0.0, "categories": {}, "flagged": [], "severity": 0}
    assert p.predict(None)["severity"] == 0 and sess.feeds == []


def test_onnx_missing_thresholds_and_env_override(onnx_env, monkeypatch):
    monkeypatch.setenv("BULLY_THRESHOLD_INSULT", "0.9")
    p, sess, _ = onnx_env(thresholds=None)
    assert p.thresholds["insult"] == 0.9 and p.thresholds["threat"] == 0.5


def test_injected_model_wins_over_onnx_file(onnx_env, tmp_path):
    """Tests/tools that inject model+tokenizer must not be switched to ONNX."""
    onnx_env()
    d = tmp_path / "roberta_int8"
    cfg = types.SimpleNamespace(id2label={0: "SAFE", 1: "BULLYING"}, num_labels=2, problem_type=None)
    p = Predictor(str(d), model=types.SimpleNamespace(config=cfg), tokenizer=FakeTok())
    assert p._onnx is None


def test_no_onnx_file_goes_to_torch_path(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "torch", None)
    with pytest.raises(ImportError):
        Predictor(str(tmp_path))           # no model.onnx -> torch path -> torch missing


# ── clean() extras ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    ("Noa: אתה מפגר 😡", "אתה מפגר 😡"),                    # Hebrew + emoji survive
    ("meet at 5:30 ok", "meet at 5:30 ok"),                  # a time is not a sender prefix
    ("www.example.com you loser", "http you loser"),
    ("noooooooo", "nooo"),
    ("a\n\n b\t c", "a b c"),
])
def test_clean_more_cases(raw, expected):
    assert clean(raw) == expected


def test_threshold_boundaries():
    v = P.verdict_multi({"insult": 0.5}, {"insult": 0.5})
    assert v["flagged"] == ["insult"]                      # >= threshold flags
    assert P.parse_thresholds({"insult": 0, "threat": 1, "sexual": "x"}, ["insult", "threat", "sexual"]) == \
        {"insult": 0.5, "threat": 0.5, "sexual": 0.5}
    assert P.verdict_binary(0.85)["flagged"] == ["bullying"] and P.verdict_binary(0.849)["flagged"] == []
