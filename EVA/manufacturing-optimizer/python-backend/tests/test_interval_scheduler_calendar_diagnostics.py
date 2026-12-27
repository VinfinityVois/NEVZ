from datetime import datetime

import pytest

from production.calendar import WorkingInterval
from production.interval_scheduler import IntervalScheduler, IntervalSchedulingError


def _two_eight_hour_shifts():
    return [
        WorkingInterval(datetime(2026, 12, 24, 8), datetime(2026, 12, 24, 16)),
        WorkingInterval(datetime(2026, 12, 25, 8), datetime(2026, 12, 25, 16)),
    ]


def _scheduler(allow_reassignment=True):
    calendar = _two_eight_hour_shifts()
    return IntervalScheduler(
        plant_calendar=calendar,
        brigade_calendars={"1": calendar, "2": calendar},
        allow_brigade_reassignment=allow_reassignment,
    )


def _operation(policy):
    return {
        "id": "200506",
        "op_number": "200506",
        "duration_hours": 10,
        "brigade_candidates": ["1", "2"],
        "interruption_policy": policy,
    }


def test_continuous_operation_explains_why_no_brigade_fits_one_shift():
    scheduler = _scheduler()

    with pytest.raises(IntervalSchedulingError) as caught:
        scheduler.build(
            [_operation("continuous")],
            datetime(2026, 12, 24, 8),
        )

    message = str(caught.value)
    assert "Операция 200506" in message
    assert "Требуется 10.00 ч" in message
    assert "максимум непрерывно 8.00 ч" in message
    assert "Прерываемая" in message


def test_interruptible_operation_can_resume_in_the_next_shift():
    scheduler = _scheduler()

    result = scheduler.build(
        [_operation("interruptible")],
        datetime(2026, 12, 24, 8),
    )

    task = result["tasks"][0]
    assert task["id"] == "200506"
    assert task["interruption_policy"] == "interruptible"
    assert len(task["segments"]) == 2
    assert task["duration_hours"] == 10
    assert task["segments"][0]["start"].startswith("2026-12-24T08:00:00")
    assert task["segments"][1]["start"].startswith("2026-12-25T08:00:00")


def test_scheduler_handles_a_large_single_resource_plan():
    start = datetime(2026, 12, 1, 8)
    calendar = [
        WorkingInterval(
            start + timedelta(days=day),
            start + timedelta(days=day, hours=8),
        )
        for day in range(120)
    ]
    scheduler = IntervalScheduler(
        plant_calendar=calendar,
        post_calendars={"1": calendar},
        brigade_calendars={"1": calendar},
        allow_brigade_reassignment=False,
    )
    tasks = [
        {
            "id": f"T{number}",
            "op_number": number,
            "post": 1,
            "brigade_id": "1",
            "duration_hours": 1,
            "dependencies": [],
        }
        for number in range(1, 501)
    ]

    result = scheduler.build(tasks, start)

    assert result["task_count"] == 500
    assert len(result["tasks"]) == 500
    assert result["tasks"][0]["start"].startswith("2026-12-01T08:00:00")
    assert result["tasks"][-1]["end"] > result["tasks"][0]["end"]


def test_unspecified_operation_policy_resumes_after_a_shift_break():
    calendar = [
        WorkingInterval(datetime(2026, 12, 24, 8), datetime(2026, 12, 24, 10)),
        WorkingInterval(datetime(2026, 12, 24, 10, 20), datetime(2026, 12, 24, 12, 20)),
    ]
    scheduler = IntervalScheduler(
        plant_calendar=calendar,
        brigade_calendars={"1": calendar},
        allow_brigade_reassignment=False,
    )

    result = scheduler.build(
        [{"id": "200506", "op_number": "200506", "brigade_id": "1", "duration_hours": 3.49}],
        datetime(2026, 12, 24, 8),
    )

    task = result["tasks"][0]
    assert task["interruption_policy"] == "interruptible"
    assert len(task["segments"]) == 2
    assert task["duration_hours"] == 3.49
    assert task["segments"][0]["end"].startswith("2026-12-24T10:00:00")
    assert task["segments"][1]["start"].startswith("2026-12-24T10:20:00")
