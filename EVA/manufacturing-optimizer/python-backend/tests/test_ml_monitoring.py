from datetime import datetime, timedelta, timezone

from ai.ml_monitoring import MLMonitoringStore


def _completed(operation_id=11, op_number="OP-11", delay=2.0):
    planned_end_dt = datetime.now(timezone.utc) - timedelta(days=3)
    actual_end_dt = planned_end_dt + timedelta(days=delay)
    actual_start_dt = actual_end_dt - timedelta(days=3)
    end = actual_end_dt.isoformat()
    start = actual_start_dt.isoformat()
    planned_end = planned_end_dt.isoformat()
    return {
        "id": operation_id,
        "op_number": op_number,
        "name": "Контрольная операция",
        "status": "completed",
        "duration": 3,
        "labor_hours": 48,
        "people_count": 2,
        "post": 2,
        "brigade_id": 7,
        "shift": "night",
        "operation_type": "assembly",
        "start_date": start,
        "end_date": planned_end,
        "actual_start": start,
        "actual_end": end,
    }


def test_prediction_is_matched_with_completed_operation_and_analytics(tmp_path):
    store = MLMonitoringStore(str(tmp_path / "manufacturing.db"))
    store.record_prediction({
        "id": 11, "op_number": "OP-11", "predicted_delay_days": 1.0,
        "model_version": "v1", "post": 2, "shift": "night",
        "brigade_id": 7, "operation_type": "assembly",
    })
    result = store.record_actual(_completed(delay=2.0))

    assert result["accepted"] is True
    assert result["matched_predictions"] == 1
    analytics = store.analytics(period="month")
    assert analytics["matched_prediction_samples"] == 1
    assert analytics["trend"][0]["mae"] == 1.0
    assert analytics["trend"][0]["rmse"] == 1.0
    assert analytics["dimensions"]["post"][0]["key"] == "2"
    assert analytics["dimensions"]["shift"][0]["key"] == "night"
    assert analytics["dimensions"]["brigade_id"][0]["key"] == "7"
    assert analytics["dimensions"]["operation_type"][0]["key"] == "assembly"


def test_early_completion_keeps_negative_actual_delay(tmp_path):
    store = MLMonitoringStore(str(tmp_path / "manufacturing.db"))
    store.record_prediction({"id": 12, "predicted_delay_days": 0.0, "model_version": "v1"})
    store.record_actual(_completed(operation_id=12, op_number="OP-12", delay=-1.0))
    analytics = store.analytics(period="day")
    assert analytics["trend"][0]["mae"] == 1.0
    assert analytics["trend"][0]["bias"] == 1.0


def test_feedback_without_saved_prediction_is_not_counted_as_prediction_accuracy(tmp_path):
    store = MLMonitoringStore(str(tmp_path / "manufacturing.db"))
    result = store.record_actual(_completed(operation_id=13, op_number="OP-13"))
    assert result["matched_predictions"] == 0
    analytics = store.analytics()
    assert analytics["matched_prediction_samples"] == 0
    assert analytics["completed_feedback_records"] == 1
    assert analytics["unmatched_feedback_records"] == 1


def test_invalid_prediction_values_are_rejected(tmp_path):
    store = MLMonitoringStore(str(tmp_path / "manufacturing.db"))
    for value in (-1, float("nan"), float("inf")):
        try:
            store.record_prediction({"id": 1, "predicted_delay_days": value})
        except ValueError:
            pass
        else:
            raise AssertionError("invalid predicted delay must be rejected")


def test_registered_versions_are_compared_on_identical_chronological_holdout(tmp_path):
    import sqlite3
    import joblib
    import numpy as np
    from sklearn.dummy import DummyRegressor
    from ai.ml_monitoring import compare_model_versions
    from ai.training_manager import MLTrainingManager

    db = tmp_path / "manufacturing.db"
    model_root = tmp_path / "models"
    manager = MLTrainingManager(str(db), str(model_root))
    with sqlite3.connect(db) as conn:
        conn.execute("""
            CREATE TABLE operations (
                id INTEGER PRIMARY KEY, op_number TEXT, status TEXT,
                actual_start TEXT, actual_end TEXT, end_date TEXT,
                duration REAL, labor_hours REAL, people_count INTEGER,
                post INTEGER, priority TEXT, prev_ops TEXT, next_ops TEXT,
                time_reserve REAL, brigade_id INTEGER
            )
        """)
        for index in range(10):
            actual_end = datetime(2026, 1, index + 10, tzinfo=timezone.utc)
            plan_end = actual_end - timedelta(days=1)
            actual_start = actual_end - timedelta(days=3)
            conn.execute(
                """INSERT INTO operations
                (id,op_number,status,actual_start,actual_end,end_date,duration,
                 labor_hours,people_count,post,priority,prev_ops,next_ops,time_reserve,brigade_id)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (index + 1, str(index + 1), "completed", actual_start.isoformat(),
                 actual_end.isoformat(), plan_end.isoformat(), 3, 48, 2, 1,
                 "medium", "[]", "[]", 0, 5),
            )
        for version in ("v1", "v2"):
            artifact = model_root / "versions" / version
            artifact.mkdir(parents=True)
            model = DummyRegressor(strategy="constant", constant=1.0)
            model.fit(np.zeros((2, 10)), np.ones(2))
            joblib.dump(model, artifact / "delay_model.joblib")
            conn.execute(
                """INSERT INTO ml_model_versions
                (version,created_at,status,dataset_kind,samples_total,artifact_dir,metrics_json)
                VALUES(?,?,?,?,?,?,?)""",
                (version, "2026-02-01T00:00:00+00:00", "superseded",
                 "production", 10, str(artifact), "{}"),
            )

    result = compare_model_versions(str(db), str(model_root))
    assert result["holdout_samples"] == 2
    assert len(result["versions"]) == 2
    assert all(item["available"] for item in result["versions"])
    assert result["versions"][0]["samples"] == result["versions"][1]["samples"] == 2
    assert result["versions"][0]["mae"] == result["versions"][1]["mae"]


def test_predictor_logs_task_prediction_and_matches_t_prefixed_operation_id(tmp_path):
    import sqlite3
    import joblib
    import numpy as np
    from sklearn.dummy import DummyRegressor
    from ai.predictor import Predictor

    db = tmp_path / "manufacturing.db"
    sqlite3.connect(db).close()
    predictor = Predictor(config={
        "model_dir": str(tmp_path / "models"),
        "db_path": str(db),
    })
    model = DummyRegressor(strategy="constant", constant=1.5)
    model.fit(np.zeros((2, 10)), np.ones(2))
    predictor.delay_model = model
    predictor._explain_prediction = lambda task, features: {}

    result = predictor.predict_task_delay({
        "id": "T123", "duration_days": 3, "labor_hours": 48,
        "people_count": 2, "post": 1, "priority": 2,
    })
    assert result["expected_delay_days"] == 1.5
    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT operation_id,op_number,model_version FROM ml_prediction_feedback"
        ).fetchone()
    assert row == ("T123", "123", "unversioned")

    store = MLMonitoringStore(str(db))
    feedback = _completed(operation_id=123, op_number="123", delay=2.0)
    matched = store.record_actual(feedback)
    assert matched["matched_predictions"] == 1
