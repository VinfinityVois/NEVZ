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
