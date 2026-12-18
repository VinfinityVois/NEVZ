import sqlite3

from ai.training_manager import MLTrainingManager, _passes_delay_quality_gate


def test_manager_creates_registry_and_reports_empty_state(tmp_path):
    db = tmp_path / "manufacturing.db"
    manager = MLTrainingManager(str(db), str(tmp_path / "models"))
    status = manager.status()
    assert status["enabled"] in (True, False)
    assert status["dataset_kind"] == "production"
    assert status["versions"] == []
    with sqlite3.connect(db) as conn:
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
    assert {"ml_training_runs", "ml_model_versions", "ml_training_state"} <= tables


def test_manager_skips_training_without_minimum_real_samples(tmp_path, monkeypatch):
    db = tmp_path / "manufacturing.db"
    manager = MLTrainingManager(str(db), str(tmp_path / "models"))
    monkeypatch.setattr(manager, "_load_samples", lambda: [])
    result = manager.run()
    assert result["status"] == "skipped"
    assert result["promoted"] is False
    assert "минимум" in result["message"]
    assert manager.history(1)[0]["status"] == "skipped"


def test_demo_database_is_marked_as_synthetic_and_never_promoted(tmp_path):
    demo_dir = tmp_path / "data" / "demo"
    demo_dir.mkdir(parents=True)
    db = demo_dir / "manufacturing_demo.db"
    manager = MLTrainingManager(str(db), str(tmp_path / "models"))
    assert manager.status()["dataset_kind"] == "synthetic_demo"



def test_manager_exposes_next_daily_run(tmp_path):
    db = tmp_path / "manufacturing.db"
    manager = MLTrainingManager(str(db), str(tmp_path / "models"))
    status = manager.status()
    assert status["schedule_timezone"] == "UTC"
    assert status["next_run_at"]


def test_manager_prevents_parallel_training_runs(tmp_path):
    db = tmp_path / "manufacturing.db"
    manager = MLTrainingManager(str(db), str(tmp_path / "models"))
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO ml_training_state(key,value) VALUES('training_lock_until',?)",
            ("9999-12-31T00:00:00+00:00",),
        )
    result = manager.run()
    assert result["status"] == "busy"
    assert result["promoted"] is False


def test_demo_model_cannot_be_rolled_back_into_production(tmp_path):
    demo_dir = tmp_path / "data" / "demo"
    demo_dir.mkdir(parents=True)
    db = demo_dir / "manufacturing_demo.db"
    manager = MLTrainingManager(str(db), str(tmp_path / "models"))
    try:
        manager.rollback("v20261218T020000Z-r1")
    except ValueError as exc:
        assert "только для производственной" in str(exc)
    else:
        raise AssertionError("demo model rollback must be rejected")



def test_candidate_must_beat_naive_baseline_and_active_model():
    assert _passes_delay_quality_gate(1.0, 1.4, 1.2)
    assert not _passes_delay_quality_gate(1.4, 1.4, 1.8)
    assert not _passes_delay_quality_gate(1.3, 1.5, 1.2)
    assert _passes_delay_quality_gate(1.0, 1.4, None)


def test_candidate_quality_gate_rejects_non_finite_metrics():
    assert not _passes_delay_quality_gate(float("nan"), 1.4, None)
    assert not _passes_delay_quality_gate(1.0, float("inf"), None)


def test_training_run_persists_train_validation_overfit_diagnostics(tmp_path, monkeypatch):
    import json
    import numpy as np
    import ai.training_manager as training_manager

    class ConstantModel:
        def predict(self, features):
            return np.zeros(len(features), dtype=float)

    class FakePredictor:
        def __init__(self, config=None):
            self.delay_model = None
            self.anomaly_model = None

        @staticmethod
        def _task_features(row, is_critical=False):
            return np.asarray([float(row["x"])], dtype=float)

        def train_delay_model(self, rows, save=True):
            self.delay_model = ConstantModel()
            return {"success": True, "r2_train": 1.0}

    db = tmp_path / "manufacturing.db"
    manager = MLTrainingManager(str(db), str(tmp_path / "models"))
    samples = []
    for index in range(50):
        samples.append({
            "operation_id": index + 1,
            "op_number": str(index + 1),
            "actual_end": f"2026-01-{index + 1:02d}",
            "actual_delay_days": 0.0 if index < 40 else 2.0,
            "duration_days": 1.0,
            "duration": 1.0,
            "labor_hours": 8.0,
            "people_count": 1.0,
            "priority": 2.0,
            "deps_count": 0.0,
            "next_count": 0.0,
            "time_reserve": 0.0,
            "post": 1,
            "is_critical": False,
            "x": index,
        })
    monkeypatch.setattr(manager, "_load_samples", lambda: samples)
    monkeypatch.setattr(training_manager, "Predictor", FakePredictor)
    monkeypatch.setattr(training_manager, "HAS_SKLEARN", True)

    result = manager.run(force=True)
    assert result["status"] == "rejected"
    with sqlite3.connect(db) as conn:
        metrics_json = conn.execute(
            "SELECT metrics_json FROM ml_model_versions ORDER BY created_at DESC LIMIT 1"
        ).fetchone()[0]
    metrics = json.loads(metrics_json)
    assert metrics["train_mae"] == 0.0
    assert metrics["validation_mae"] == 2.0
    assert metrics["overfit_warning"] is True
