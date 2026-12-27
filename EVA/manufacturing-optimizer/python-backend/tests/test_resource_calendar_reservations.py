from datetime import datetime

import pytest

from production.calendar import ProductionCalendarError, WorkingInterval
from production.resource_calendar import reserve_intervals, subtract_intervals


def interval(start_hour, end_hour):
    day = datetime(2026, 12, 24)
    return WorkingInterval(
        day.replace(hour=start_hour),
        day.replace(hour=end_hour),
    )


def test_reservations_remain_sorted_when_a_task_is_inserted_out_of_order():
    reservations = {"brigade:1": [interval(8, 9), interval(12, 13)]}

    reserve_intervals(reservations, ["brigade:1"], [interval(10, 11)])

    assert [(item.start.hour, item.end.hour) for item in reservations["brigade:1"]] == [
        (8, 9), (10, 11), (12, 13)
    ]


def test_reservation_conflict_is_detected_without_partial_mutation():
    reservations = {
        "post:1": [interval(8, 10)],
        "brigade:1": [interval(12, 13)],
    }
    before = {key: list(value) for key, value in reservations.items()}

    with pytest.raises(ProductionCalendarError, match="Ресурс post:1 уже занят"):
        reserve_intervals(
            reservations,
            ["post:1", "brigade:1"],
            [interval(9, 11)],
        )

    assert reservations == before


def test_subtract_intervals_accepts_sorted_reservations_and_merges_adjacent_blocks():
    available = [interval(8, 18)]
    blocked = [interval(10, 11), interval(11, 12), interval(14, 15)]

    result = subtract_intervals(available, blocked)

    assert [(item.start.hour, item.end.hour) for item in result] == [
        (8, 10), (12, 14), (15, 18)
    ]


def test_subtract_intervals_sorts_external_unsorted_blocks():
    result = subtract_intervals(
        [interval(8, 18)],
        [interval(14, 15), interval(10, 11)],
    )

    assert [(item.start.hour, item.end.hour) for item in result] == [
        (8, 10), (11, 14), (15, 18)
    ]
