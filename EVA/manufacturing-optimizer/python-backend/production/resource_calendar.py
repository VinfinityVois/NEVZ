"""Availability operations for plant, post, brigade and equipment calendars."""
from __future__ import annotations

from bisect import bisect_left
from datetime import datetime
from typing import Iterable, Sequence

from production.calendar import WorkingInterval, ProductionCalendarError


def _ordered_by_start(intervals: Iterable[WorkingInterval]) -> list[WorkingInterval]:
    items = list(intervals)
    if not all(isinstance(item, WorkingInterval) for item in items):
        raise ProductionCalendarError("Ожидаются рабочие интервалы")
    # Reservations are maintained in sorted order. Avoid sorting the growing
    # list again on every scheduled operation (which turns large plans quadratic).
    if any(left.start > right.start for left, right in zip(items, items[1:])):
        items.sort(key=lambda item: item.start)
    return items


def _validate(intervals: Iterable[WorkingInterval]) -> list[WorkingInterval]:
    items = _ordered_by_start(intervals)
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
    raw_exclusions = _ordered_by_start(blocked)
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
    """Validate and insert reservations while keeping each resource list sorted."""
    ids = [str(value) for value in resource_ids if value is not None]
    if len(ids) != len(set(ids)):
        raise ProductionCalendarError("Один и тот же ресурс указан несколько раз")
    if not ids or not intervals:
        return

    candidates = _ordered_by_start(intervals)
    for left, right in zip(candidates, candidates[1:]):
        if right.start < left.end:
            raise ProductionCalendarError("Резервируемые интервалы одного ресурса пересекаются")

    # Validate all resources before mutating any reservation list.
    for resource_id in ids:
        existing = reservations.get(resource_id, [])
        for candidate in candidates:
            position = bisect_left(existing, candidate.start, key=lambda item: item.start)
            previous = existing[position - 1] if position else None
            following = existing[position] if position < len(existing) else None
            if ((previous is not None and previous.end > candidate.start) or
                    (following is not None and following.start < candidate.end)):
                raise ProductionCalendarError(f"Ресурс {resource_id} уже занят в выбранный период")

    # Most tasks are assigned in chronological order, so append is O(1).
    # If a dependency/priority causes an earlier slot, insert at its sorted position.
    for resource_id in ids:
        existing = reservations.setdefault(resource_id, [])
        for candidate in candidates:
            if not existing or candidate.start >= existing[-1].start:
                existing.append(candidate)
            else:
                position = bisect_left(existing, candidate.start, key=lambda item: item.start)
                existing.insert(position, candidate)
