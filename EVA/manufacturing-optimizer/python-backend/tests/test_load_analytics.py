from datetime import datetime

from production.calendar import WorkingInterval
from production.load_analytics import calculate_load_analytics


def interval(start_hour, end_hour):
    day = datetime(2026, 12, 24)
    return WorkingInterval(day.replace(hour=start_hour), day.replace(hour=end_hour))


def test_shift_load_analytics_aggregates_bookings_across_each_window():
    calendar = [interval(8, 16)]
    tasks = [
        {
            "id": "T1",
            "segments": [{"start": "2026-12-24T09:00:00", "end": "2026-12-24T11:00:00"}],
            "resource_keys": ["brigade:1"],
        },
        {
            "id": "T2",
            "segments": [{"start": "2026-12-24T13:00:00", "end": "2026-12-24T15:00:00"}],
            "resource_keys": ["brigade:1"],
        },
    ]
    shifts = [
        ("S1", interval(8, 12)),
        ("S2", interval(12, 16)),
    ]

    result = calculate_load_analytics(
        tasks,
        {"brigade:1": calendar},
        bucket_windows=shifts,
    )

    assert result["bucket_count"] == 2
    assert [(row["bucket_label"], row["available_hours"], row["booked_hours"])
            for row in result["buckets"]] == [
        ("S1", 4.0, 2.0),
        ("S2", 4.0, 2.0),
    ]
    assert result["resources"][0]["booked_hours"] == 4.0


def test_shift_windows_are_sorted_chronologically_and_keep_labels():
    calendar = [interval(8, 16)]
    shifts = [
        ("S2", interval(12, 16)),
        ("S1", interval(8, 12)),
    ]

    result = calculate_load_analytics(
        [{"id": "T1", "start": "2026-12-24T08:00:00",
          "end": "2026-12-24T10:00:00", "resource_keys": ["post:1"]}],
        {"post:1": calendar},
        bucket_windows=shifts,
    )

    assert [row["bucket_label"] for row in result["buckets"]] == ["S1", "S2"]
    assert [row["booked_hours"] for row in result["buckets"]] == [2.0, 0.0]


def test_default_hour_buckets_are_still_returned_without_shift_windows():
    calendar = [interval(8, 16)]
    result = calculate_load_analytics(
        [{"id": "T1", "start": "2026-12-24T09:00:00",
          "end": "2026-12-24T11:00:00", "resource_keys": ["post:1"]}],
        {"post:1": calendar},
        bucket_hours=4,
    )

    assert result["bucket_count"] == 1
    assert result["buckets"][0]["booked_hours"] == 2.0
    assert "bucket_label" not in result["buckets"][0]
