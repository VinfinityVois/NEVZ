"""Calendar-aware brigade selection for interval scheduling.

The balancer is deliberately deterministic: it chooses the brigade with the
earliest feasible completion, then the lowest already-booked load. A current
assignment is retained as a tie-breaker, not allowed to override availability.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from math import isfinite
from typing import Mapping, Sequence

from production.calendar import WorkingInterval


def _completion_window(
    intervals: Sequence[WorkingInterval],
    earliest: datetime,
    policy: str,
    duration_hours: float,
    phases_hours: Sequence[float] | None,
) -> tuple[datetime, datetime] | None:
    if not isfinite(duration_hours) or duration_hours <= 0:
        return None

    if policy == "continuous":
        duration = timedelta(hours=duration_hours)
        for interval in intervals:
            start = max(interval.start, earliest)
            end = start + duration
            if start < interval.end and end <= interval.end:
                return start, end
        return None

    if policy == "interruptible":
        remaining = timedelta(hours=duration_hours)
        first_start: datetime | None = None
        for interval in intervals:
            start = max(interval.start, earliest)
            if start >= interval.end:
                continue
            used = min(interval.end - start, remaining)
            if used <= timedelta(0):
                continue
            if first_start is None:
                first_start = start
            finish = start + used
            remaining -= used
            if remaining <= timedelta(0):
                return first_start, finish
        return None

    if policy == "phase_boundary":
        if not phases_hours:
            return None
        cursor = earliest
        first_start: datetime | None = None
        for raw_phase in phases_hours:
            try:
                phase_hours = float(raw_phase)
            except (TypeError, ValueError):
                return None
            if not isfinite(phase_hours) or phase_hours <= 0:
                return None
            duration = timedelta(hours=phase_hours)
            for interval in intervals:
                start = max(interval.start, cursor)
                end = start + duration
                if start < interval.end and end <= interval.end:
                    if first_start is None:
                        first_start = start
                    cursor = end
                    break
            else:
                return None
        if first_start is None:
            return None
        return first_start, cursor

    return None


def choose_brigade(
    candidates: Sequence[str],
    availability_by_brigade: Mapping[str, Sequence[WorkingInterval]],
    reservations_by_brigade: Mapping[str, Sequence[WorkingInterval]],
    earliest: datetime,
    *,
    policy: str,
    duration_hours: float,
    phases_hours: Sequence[float] | None = None,
    preferred_brigade: str | None = None,
    booked_hours_by_brigade: Mapping[str, float] | None = None,
) -> str | None:
    """Choose the feasible brigade with the best calendar/load score.

    Score order:
      1. earliest completion time,
      2. earliest start time,
      3. lowest booked hours in that brigade,
      4. preferred/current brigade,
      5. stable brigade ID.
    """
    ranked: list[tuple[datetime, datetime, float, int, str]] = []
    for raw_id in candidates:
        brigade_id = str(raw_id)
        available = availability_by_brigade.get(brigade_id, ())
        window = _completion_window(
            available, earliest, policy, duration_hours, phases_hours
        )
        if window is None:
            continue
        start, finish = window
        booked_hours = (
            float(booked_hours_by_brigade.get(brigade_id, 0.0))
            if booked_hours_by_brigade is not None
            else sum(
                max(0.0, (item.end - item.start).total_seconds() / 3600)
                for item in reservations_by_brigade.get(brigade_id, ())
            )
        )
        preferred_rank = 0 if brigade_id == str(preferred_brigade) else 1
        ranked.append((finish, start, booked_hours, preferred_rank, brigade_id))

    if not ranked:
        return None
    ranked.sort()
    return ranked[0][4]
