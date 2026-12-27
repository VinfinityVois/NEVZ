"""Calendar-aware production load analytics for Gantt and admin dashboards."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Mapping, Sequence

from production.calendar import WorkingInterval


class LoadAnalyticsError(ValueError):
    """Invalid analytics input."""


def _dt(value: Any) -> datetime:
    try:
        return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise LoadAnalyticsError(f"Некорректная дата/время: {value!r}") from exc


def _task_segments(task: Mapping[str, Any]) -> list[WorkingInterval]:
    raw = task.get("segments")
    if raw:
        result = [WorkingInterval(_dt(item["start"]), _dt(item["end"])) for item in raw]
    else:
        if not task.get("start") or not task.get("end"):
            return []
        result = [WorkingInterval(_dt(task["start"]), _dt(task["end"]))]
    return result


def _resource_names(task: Mapping[str, Any]) -> list[str]:
    raw = task.get("resource_keys")
    if raw is not None:
        return [str(item) for item in raw]
    result = []
    if task.get("post") is not None or task.get("post_id") is not None:
        result.append(f"post:{task.get('post_id', task.get('post'))}")
    if task.get("brigade_id") is not None:
        result.append(f"brigade:{task['brigade_id']}")
    return result



def _overlap_seconds_by_window(
    intervals: Sequence[WorkingInterval],
    windows: Sequence[WorkingInterval],
) -> list[float]:
    """Aggregate interval overlap against ordered, non-overlapping windows.

    A previous implementation scanned every booking for every shift bucket.
    This two-pointer walk keeps the work close to O(intervals + windows).
    """
    ordered = list(intervals)
    if any(left.start > right.start for left, right in zip(ordered, ordered[1:])):
        ordered.sort(key=lambda item: item.start)

    totals: list[float] = []
    first_possible = 0
    for window in windows:
        while first_possible < len(ordered) and ordered[first_possible].end <= window.start:
            first_possible += 1
        cursor = first_possible
        seconds = 0.0
        while cursor < len(ordered) and ordered[cursor].start < window.end:
            item = ordered[cursor]
            left = max(window.start, item.start)
            right = min(window.end, item.end)
            if right > left:
                seconds += (right - left).total_seconds()
            cursor += 1
        totals.append(seconds)
    return totals


def calculate_load_analytics(
    tasks: Sequence[Mapping[str, Any]],
    calendars: Mapping[str, Sequence[WorkingInterval]],
    bucket_hours: int = 24,
    bucket_windows: Sequence[tuple[str, WorkingInterval]] | None = None,
) -> dict[str, Any]:
    """Calculate booked/available hours by resource and fixed-hour bucket."""
    if isinstance(bucket_hours, bool) or not isinstance(bucket_hours, int) or bucket_hours <= 0:
        raise LoadAnalyticsError("bucket_hours должен быть положительным целым числом")
    resources = set(calendars)
    bookings: dict[str, list[WorkingInterval]] = defaultdict(list)
    actual_hours_by_resource: dict[str, float] = defaultdict(float)
    actual_task_count_by_resource: dict[str, int] = defaultdict(int)
    for task in tasks:
        segments = _task_segments(task)
        task_resources = _resource_names(task)
        for resource in task_resources:
            if resource not in calendars:
                raise LoadAnalyticsError(f"Не задан календарь ресурса {resource}")
            bookings[resource].extend(segments)
        actual_value = task.get("actual_hours")
        if actual_value is not None:
            if isinstance(actual_value, bool):
                raise LoadAnalyticsError(f"Фактические часы операции {task.get('id')} не могут быть логическим значением")
            try:
                actual_hours = float(actual_value)
            except (TypeError, ValueError) as exc:
                raise LoadAnalyticsError(f"Некорректные фактические часы операции {task.get('id')}") from exc
            if actual_hours < 0 or actual_hours != actual_hours or actual_hours == float("inf"):
                raise LoadAnalyticsError(f"Фактические часы операции {task.get('id')} должны быть конечными и неотрицательными")
            for resource in task_resources:
                actual_hours_by_resource[resource] += actual_hours
                actual_task_count_by_resource[resource] += 1

    output = []
    all_buckets: set[datetime] = set()
    bucket_delta = timedelta(hours=bucket_hours)
    for resource in sorted(resources):
        calendar = list(calendars[resource])
        booked = sorted(bookings.get(resource, []), key=lambda item: item.start)
        if booked:
            for segment in booked:
                midnight = segment.start.replace(hour=0, minute=0, second=0, microsecond=0)
                elapsed = (segment.start - midnight).total_seconds()
                bucket_index = int(elapsed // (bucket_hours * 3600))
                cursor = midnight + bucket_delta * bucket_index
                while cursor < segment.end:
                    all_buckets.add(cursor)
                    cursor += bucket_delta
        output.append((resource, calendar, booked))

    if bucket_windows is not None:
        windows = [(str(label), window) for label, window in bucket_windows]
        if any(not isinstance(window, WorkingInterval) for _, window in windows):
            raise LoadAnalyticsError("Окна сменной аналитики должны быть WorkingInterval")
        windows.sort(key=lambda item: item[1].start)
    else:
        windows = [
            (None, WorkingInterval(bucket_start, bucket_start + bucket_delta))
            for bucket_start in sorted(all_buckets)
        ]

    # Calculate each resource's overlap arrays once. The result construction
    # below only reads the precomputed values and no longer rescans all task
    # segments for every (shift, resource) pair.
    window_metrics = []
    for resource, calendar, booked in output:
        available_seconds = _overlap_seconds_by_window(
            calendar, [window for _, window in windows]
        )
        booked_seconds = _overlap_seconds_by_window(
            booked, [window for _, window in windows]
        )
        window_metrics.append((resource, available_seconds, booked_seconds))

    bucket_rows = []
    for index, (label, window) in enumerate(windows):
        for resource, available_by_window, booked_by_window in window_metrics:
            available_hours = available_by_window[index] / 3600
            booked_hours = booked_by_window[index] / 3600
            utilization = (booked_hours / available_hours * 100) if available_hours else None
            row = {
                "resource": resource,
                "bucket_start": window.start.isoformat(),
                "bucket_end": window.end.isoformat(),
                "available_hours": round(available_hours, 4),
                "booked_hours": round(booked_hours, 4),
                "utilization_percent": round(utilization, 2) if utilization is not None else None,
                "overloaded": booked_hours > available_hours + 1e-8,
            }
            if label is not None:
                row["bucket_label"] = label
            bucket_rows.append(row)

    totals = []
    for resource, calendar, booked in output:
        available_seconds = sum((item.end - item.start).total_seconds() for item in calendar)
        booked_seconds = sum((item.end - item.start).total_seconds() for item in booked)
        available_hours = available_seconds / 3600
        booked_hours = booked_seconds / 3600
        actual_hours = actual_hours_by_resource.get(resource)
        totals.append({
            "resource": resource,
            "available_hours": round(available_hours, 4),
            "booked_hours": round(booked_hours, 4),
            "utilization_percent": round(booked_hours / available_hours * 100, 2) if available_hours else None,
            "actual_hours": round(actual_hours, 4) if actual_task_count_by_resource.get(resource) else None,
            "actual_task_count": actual_task_count_by_resource.get(resource, 0),
            "variance_hours": round(actual_hours - booked_hours, 4) if actual_task_count_by_resource.get(resource) else None,
            "overloaded": booked_hours > available_hours + 1e-8,
        })

    return {
        "resources": totals,
        "buckets": bucket_rows,
        "resource_count": len(resources),
        "bucket_count": len(windows),
        "overloaded_resources": [item["resource"] for item in totals if item["overloaded"]],
        "calendar_aware": True,
    }
