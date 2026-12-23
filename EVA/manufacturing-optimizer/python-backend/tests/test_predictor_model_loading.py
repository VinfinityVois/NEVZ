from pathlib import Path

import pytest

import ai.predictor as predictor_module
from ai.predictor import Predictor, resolve_model_dir


def test_default_model_directory_is_anchored_to_predictor_package():
    expected = Path(predictor_module.__file__).resolve().parent / "models" / "saved"
    assert resolve_model_dir() == expected.resolve()


def test_relative_model_directory_is_anchored_to_backend_root():
    backend_root = Path(predictor_module.__file__).resolve().parents[1]
    assert resolve_model_dir("var/nevz-models") == (backend_root / "var" / "nevz-models").resolve()


def test_anomaly_model_load_is_not_blocked_by_broken_delay_artifact(tmp_path, monkeypatch):
    (tmp_path / "delay_model.joblib").write_bytes(b"broken-delay-artifact")
    (tmp_path / "anomaly_model.joblib").write_bytes(b"valid-anomaly-artifact")

    class FakeIsolationForest:
        def predict(self, values):
            return [1 for _ in values]

        def decision_function(self, values):
            return [0.0 for _ in values]

    def fake_load(path):
        if Path(path).name == "delay_model.joblib":
            raise ValueError("incompatible delay artifact")
        return FakeIsolationForest()

    monkeypatch.setattr(predictor_module, "HAS_SKLEARN", True)
    monkeypatch.setattr(predictor_module.joblib, "load", fake_load)

    predictor = Predictor(config={"model_dir": str(tmp_path)})

    assert predictor.delay_model is None
    assert "incompatible delay artifact" in predictor._model_load_errors["delay_model"]
    assert isinstance(predictor.anomaly_model, FakeIsolationForest)
    assert predictor._model_load_errors["anomaly_model"] is None


def test_missing_artifact_reports_explicit_path(tmp_path, monkeypatch):
    monkeypatch.setattr(predictor_module, "HAS_SKLEARN", True)
    monkeypatch.setattr(predictor_module.joblib, "load", lambda path: pytest.fail("missing file must not be loaded"))

    predictor = Predictor(config={"model_dir": str(tmp_path)})

    assert "delay_model.joblib" in predictor._model_load_errors["delay_model"]
    assert "anomaly_model.joblib" in predictor._model_load_errors["anomaly_model"]
