"""Regression tests for consistent IsolationForest feature construction."""

from ai.predictor import Predictor


def test_training_and_live_anomaly_features_use_same_measurements():
    completed_operation = {
        "duration_days": 4,
        "actual_duration_days": 6,
        "labor_hours": 64,
        "people_count": 2,
    }
    active_operation = {
        "duration_days": 4,
        "elapsed_days": 6,
        "labor_hours": 64,
        "people_count": 2,
    }

    train_vector, train_details = Predictor._anomaly_feature_vector(completed_operation)
    live_vector, live_details = Predictor._anomaly_feature_vector(active_operation)

    assert train_vector == live_vector
    assert train_details == live_details
    assert train_details["schedule_ratio"] == 1.5
    assert train_details["labor_intensity"] == 1.0
    assert train_details["people_density"] == 0.5


def test_anomaly_feature_vector_handles_missing_values_without_nan():
    vector, details = Predictor._anomaly_feature_vector({
        "duration_days": 0,
        "labor_hours": None,
        "people_count": 0,
    })

    assert len(vector) == 3
    assert all(value == value for value in vector)
    assert all(value >= 0 for value in vector)
    assert set(details) == {"schedule_ratio", "labor_intensity", "people_density"}
