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



def test_model_dir_uses_explicit_environment_override(tmp_path, monkeypatch):
    expected = tmp_path / "custom-models"
    monkeypatch.setenv("NEVZ_MODEL_DIR", str(expected))
    assert resolve_model_dir() == expected.resolve()


def test_model_dir_finds_artifact_in_legacy_backend_location(tmp_path, monkeypatch):
    package_dir = tmp_path / "backend" / "ai"
    package_dir.mkdir(parents=True)
    artifact_dir = tmp_path / "backend" / "models" / "saved"
    artifact_dir.mkdir(parents=True)
    (artifact_dir / "delay_model.joblib").write_bytes(b"existing-model")

    monkeypatch.setattr(predictor_module, "__file__", str(package_dir / "predictor.py"))
    monkeypatch.delenv("NEVZ_MODEL_DIR", raising=False)

    assert resolve_model_dir() == artifact_dir.resolve()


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



def test_joblib_numpy_compat_accepts_bitgenerator_class_and_restores_pickle_hooks(tmp_path, monkeypatch):
    import numpy as np
    from numpy.random import _pickle as numpy_pickle

    artifact = tmp_path / "delay_model.joblib"
    artifact.write_bytes(b"fake-artifact")
    original_generator_ctor = numpy_pickle.__generator_ctor
    original_bit_generator_ctor = numpy_pickle.__bit_generator_ctor

    class FakeDelayModel:
        def predict(self, values):
            return [0 for _ in values]

    def fake_load(_path):
        generator = numpy_pickle.__generator_ctor(np.random.MT19937)
        assert isinstance(generator, np.random.Generator)
        assert isinstance(generator.bit_generator, np.random.MT19937)
        class_repr = "<class 'numpy.random._mt19937.MT19937'>"
        generator_from_repr = numpy_pickle.__generator_ctor(class_repr)
        assert isinstance(generator_from_repr.bit_generator, np.random.MT19937)
        bit_generator = numpy_pickle.__bit_generator_ctor(np.random.MT19937)
        assert isinstance(bit_generator, np.random.MT19937)
        return FakeDelayModel()

    monkeypatch.setattr(predictor_module.joblib, "load", fake_load)

    loaded = predictor_module._joblib_load_with_numpy_compat(artifact)

    assert isinstance(loaded, FakeDelayModel)
    assert numpy_pickle.__generator_ctor is original_generator_ctor
    assert numpy_pickle.__bit_generator_ctor is original_bit_generator_ctor


def test_missing_artifact_reports_explicit_path(tmp_path, monkeypatch):
    monkeypatch.setattr(predictor_module, "HAS_SKLEARN", True)
    monkeypatch.setattr(predictor_module.joblib, "load", lambda path: pytest.fail("missing file must not be loaded"))

    predictor = Predictor(config={"model_dir": str(tmp_path)})

    assert "delay_model.joblib" in predictor._model_load_errors["delay_model"]
    assert "anomaly_model.joblib" in predictor._model_load_errors["anomaly_model"]
