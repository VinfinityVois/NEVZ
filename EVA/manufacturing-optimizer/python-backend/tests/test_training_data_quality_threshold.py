from datetime import datetime, timedelta

from ai.training_data_pipeline import MIN_TRAINING_SAMPLES, build_samples_from_rows


def _completed_rows(count):
    start = datetime(2026, 1, 1)
    rows = []
    for index in range(count):
        planned_end = start + timedelta(days=index + 1)
        actual_end = planned_end + timedelta(hours=index % 4)
        rows.append({
            "id": index + 1,
            "op_number": 300000 + index,
            "name": f"Demo operation {index + 1}",
            "status": "completed",
            "duration": 8.0,
            "labor_hours": 16.0,
            "people_count": 2,
            "priority": "high",
            "post": index % 6 + 1,
            "brigade_id": index % 6 + 1,
            "start_date": start.isoformat(),
            "end_date": planned_end.isoformat(),
            "actual_start": start.isoformat(),
            "actual_end": actual_end.isoformat(),
        })
    return rows


def test_data_quality_uses_the_same_minimum_as_versioned_training_manager():
    assert MIN_TRAINING_SAMPLES == 40
    _, below = build_samples_from_rows(_completed_rows(MIN_TRAINING_SAMPLES - 1))
    _, at_threshold = build_samples_from_rows(_completed_rows(MIN_TRAINING_SAMPLES))

    assert below["trainable_samples"] == 39
    assert below["ready_to_train"] is False
    assert below["min_samples_recommended"] == MIN_TRAINING_SAMPLES
    assert at_threshold["trainable_samples"] == 40
    assert at_threshold["ready_to_train"] is True
