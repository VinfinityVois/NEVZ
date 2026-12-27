from types import SimpleNamespace

from ai.engine import AIEngine


def _engine(delay_model=None, anomaly_model=None):
    engine = AIEngine.__new__(AIEngine)
    engine.scheduler = object()
    engine.optimizer = object()
    engine.anomaly_detector = object()
    engine.bottleneck_analyzer = object()
    engine.gap_detector = object()
    engine.gap_bridger = object()
    engine.path_finder = object()
    engine.gantt_analyzer = object()
    engine.predictor = SimpleNamespace(
        delay_model=delay_model,
        anomaly_model=anomaly_model,
        model_dir="test-model-dir",
        FEATURE_NAMES=("duration", "labor_hours"),
    )
    engine.last_plan = None
    engine.last_anomalies = None
    return engine


def test_engine_reports_isolation_forest_from_predictor_not_rule_detector():
    engine = _engine(delay_model=object(), anomaly_model=object())

    status = engine.get_status()

    assert status["models"]["predictor_available"] is True
    assert status["models"]["delay_model_loaded"] is True
    assert status["models"]["anomaly_model_loaded"] is True
    assert status["models"]["rule_anomaly_detector_available"] is True
    assert status["modules"]["ml_anomaly_model"]["available"] is True
    assert status["modules"]["rule_anomaly_detector"]["kind"] == "rule_based"


def test_rule_anomaly_detector_is_not_reported_as_trained_ml_model():
    engine = _engine()

    status = engine.get_status()

    assert status["models"]["rule_anomaly_detector_available"] is True
    assert status["models"]["anomaly_model_loaded"] is False
    assert status["modules"]["rule_anomaly_detector"]["available"] is True
    assert status["modules"]["ml_anomaly_model"]["available"] is False


def test_engine_exposes_all_planning_components():
    status = _engine().get_status()

    expected = {
        "scheduler",
        "resource_optimizer",
        "rule_anomaly_detector",
        "bottleneck_analyzer",
        "dependency_gap_detector",
        "dependency_gap_bridger",
        "critical_path_finder",
        "gantt_consistency_analyzer",
        "ml_predictor",
        "ml_delay_model",
        "ml_anomaly_model",
    }
    assert expected <= set(status["modules"])
    assert all(status["modules"][name]["available"] for name in expected if not name.startswith("ml_"))
