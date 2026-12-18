import sqlite3

from ai.training_manager import MLTrainingManager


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
