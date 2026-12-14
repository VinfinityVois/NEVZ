"""Availability operations for plant, post, brigade and equipment calendars."""
from __future__ import annotations

from datetime import datetime
from typing import Iterable, Sequence

from production.calendar import WorkingInterval, ProductionCalendarError


def _validate(intervals: Iterable[WorkingInterval]) -> list[WorkingInterval]:
    items = sorted(list(intervals), key=lambda item: item.start)
    if not all(isinstance(item, WorkingInterval) for item in items):
        raise ProductionCalendarError("Ожидаются рабочие интервалы")
    for left, right in zip(items, items[1:]):
        if right.start < left.end:
            raise ProductionCalendarError("Интервалы доступности пересекаются")
    return items


def intersect_calendars(*calendars: Sequence[WorkingInterval]) -> list[WorkingInterval]:
    """Return the intersection of all calendars; an empty input means no availability."""
    if not calendars:
        return []
    current = _validate(calendars[0])
    for calendar in calendars[1:]:
        other = _validate(calendar)
        intersections: list[WorkingInterval] = []
        i = j = 0
        while i < len(current) and j < len(other):
            left = max(current[i].start, other[j].start)
            right = min(current[i].end, other[j].end)
            if right > left:
                intersections.append(WorkingInterval(left, right))
            if current[i].end <= other[j].end:
                i += 1
            else:
                j += 1
        current = intersections
        if not current:
            break
    return current


def subtract_intervals(
    available: Sequence[WorkingInterval],
    blocked: Sequence[WorkingInterval],
) -> list[WorkingInterval]:
    """Subtract maintenance, reservations or other blocks from availability."""
    source = _validate(available)
    raw_exclusions = sorted(list(blocked), key=lambda item: item.start)
    if not all(isinstance(item, WorkingInterval) for item in raw_exclusions):
        raise ProductionCalendarError("Блокировки должны быть рабочими интервалами")
    exclusions: list[WorkingInterval] = []
    for item in raw_exclusions:
        if exclusions and item.start <= exclusions[-1].end:
            previous = exclusions.pop()
            exclusions.append(WorkingInterval(previous.start, max(previous.end, item.end)))
        else:
            exclusions.append(item)
    result: list[WorkingInterval] = []
    j = 0
    for interval in source:
        cursor = interval.start
        while j < len(exclusions) and exclusions[j].end <= cursor:
            j += 1
        k = j
        while k < len(exclusions) and exclusions[k].start < interval.end:
            block = exclusions[k]
            if block.start > cursor:
                result.append(WorkingInterval(cursor, min(block.start, interval.end)))
            cursor = max(cursor, block.end)
            if cursor >= interval.end:
                break
            k += 1
        if cursor < interval.end:
            result.append(WorkingInterval(cursor, interval.end))
    return result


def reserve_intervals(
    reservations: dict[str, list[WorkingInterval]],
    resource_ids: Sequence[str],
    intervals: Sequence[WorkingInterval],
) -> None:
    """Atomically validate then reserve intervals for every named resource."""
    ids = [str(value) for value in resource_ids if value is not None]
    if len(ids) != len(set(ids)):
        raise ProductionCalendarError("Один и тот же ресурс указан несколько раз")
    for resource_id in ids:
        existing = reservations.get(resource_id, [])
        for candidate in intervals:
            if any(candidate.start < item.end and item.start < candidate.end for item in existing):
                raise ProductionCalendarError(f"Ресурс {resource_id} уже занят в выбранный период")
    for resource_id in ids:
        reservations.setdefault(resource_id, []).extend(intervals)
        reservations[resource_id].sort(key=lambda item: item.start)
