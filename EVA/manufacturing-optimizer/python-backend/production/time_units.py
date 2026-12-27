"""Canonical duration conversions for NEVZ.

The legacy operations.duration database column and API field are HOURS.
AI/CPM scheduling uses an 8-hour workday-equivalent internally so its
relative ES/EF values remain compatible with existing scheduling algorithms.
Actual calendar/shift intervals are handled by production.calendar.
"""
from __future__ import annotations

import math

HOURS_PER_WORKDAY = 8.0


def _finite_non_negative(value: float, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite non-negative number") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{name} must be a finite non-negative number")
    return number


def hours_to_workdays(hours: float, hours_per_workday: float = HOURS_PER_WORKDAY) -> float:
    value = _finite_non_negative(hours, "hours")
    divisor = _finite_non_negative(hours_per_workday, "hours_per_workday")
    if divisor <= 0:
        raise ValueError("hours_per_workday must be greater than zero")
    return value / divisor


def workdays_to_hours(workdays: float, hours_per_workday: float = HOURS_PER_WORKDAY) -> float:
    value = _finite_non_negative(workdays, "workdays")
    multiplier = _finite_non_negative(hours_per_workday, "hours_per_workday")
    if multiplier <= 0:
        raise ValueError("hours_per_workday must be greater than zero")
    return value * multiplier


def operation_duration_hours(
    duration_hours: float | None = None,
    *,
    legacy_duration: float | None = None,
    labor_hours: float | None = None,
    people_count: float | None = None,
    default: float = 0.0,
) -> float:
    """Resolve operation duration in hours, preferring explicit stored duration."""
    for candidate in (duration_hours, legacy_duration):
        if candidate is None or candidate == "":
            continue
        value = _finite_non_negative(candidate, "duration_hours")
        if value > 0:
            return value

    labor = _finite_non_negative(labor_hours or 0, "labor_hours")
    people = _finite_non_negative(people_count or 1, "people_count")
    if people <= 0:
        people = 1.0
    if labor > 0:
        return labor / people
    return _finite_non_negative(default, "default")
