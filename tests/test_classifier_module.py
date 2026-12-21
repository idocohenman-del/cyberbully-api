"""api/classifier.py: model source naming, /health privacy, missing model, retry after failure."""
import pytest

import api.classifier as C


def test_normalise_model_id():
    for raw in ("user/repo", " https://huggingface.co/user/repo/tree/main ", "huggingface.co/user/repo/",
                "/user/repo/"):
        assert C._normalise_model_id(raw) == "user/repo"
    assert C._normalise_model_id("") == ""


def test_public_model_source_hides_server_path(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "_MODEL_ID", "")
    monkeypatch.setattr(C, "_MODEL_DIR", tmp_path / "secret" / "roberta_v2_3")
    assert C.model_source(public=True) == "local:roberta_v2_3"
    assert str(tmp_path) in C.model_source()


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "_predictor", None)
    monkeypatch.setattr(C, "_load_error", None)
    monkeypatch.setattr(C, "_load_error_at", 0.0)
    monkeypatch.setattr(C, "_MODEL_ID", "")
    monkeypatch.setattr(C, "_MODEL_DIR", tmp_path / "model")
    return tmp_path / "model"


def test_missing_model_is_503_type(fresh):
    with pytest.raises(FileNotFoundError):        # routes turn FileNotFoundError into 503
        C.classify("hi")
    assert C.is_model_ready() is False


def test_failed_load_is_retried_after_delay(fresh, monkeypatch):
    fresh.mkdir()
    t = [100.0]
    monkeypatch.setattr(C.time, "monotonic", lambda: t[0])
    attempts = []

    class Boom:
        def __init__(self, *a, **k):
            attempts.append(1)
            raise OSError("hub down")
    monkeypatch.setattr(C, "Predictor", Boom)
    for _ in range(3):
        with pytest.raises(C.ModelUnavailable):
            C._get_predictor()
    assert len(attempts) == 1                      # cached error inside the retry window
    t[0] += C.RETRY_AFTER_S + 1

    class Ok:
        def __init__(self, *a, **k):
            attempts.append(1)

        def predict(self, text):
            return {"prob_bully": 0.0, "categories": {}, "flagged": [], "severity": 0}
    monkeypatch.setattr(C, "Predictor", Ok)
    assert C.classify("hi")["severity"] == 0 and len(attempts) == 2


def test_load_error_message_has_no_token(fresh, monkeypatch):
    monkeypatch.setattr(C, "_MODEL_ID", "user/private")
    monkeypatch.setattr(C, "_HF_TOKEN", "hf_SECRET_TOKEN")

    class Boom:
        def __init__(self, *a, **k):
            raise OSError("401")
    monkeypatch.setattr(C, "Predictor", Boom)
    with pytest.raises(C.ModelUnavailable) as ei:
        C._get_predictor()
    assert "hf_SECRET_TOKEN" not in str(ei.value)
