"""Deterministic interval scheduler respecting calendars and shared resources.

The scheduler is pure: it does not read or write SQLite and does not invent
shift hours. Callers provide explicit plant/post/brigade/equipment calendars.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from heapq import heappop, heappush, merge
from typing import Any, Mapping, Sequence

from production.calendar import WorkingInterval, ProductionCalendarError
from production.resource_calendar import intersect_calendars, subtract_intervals, reserve_intervals
from production.resource_balancer import choose_brigade


class IntervalSchedulingError(ValueError):
    """Invalid task graph, missing availability or impossible schedule."""


def _parse_datetime(value: Any, label: str) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError as exc:
            raise IntervalSchedulingError(f"{label}: некорректная дата/время") from exc
    raise IntervalSchedulingError(f"{label}: требуется дата/время ISO 8601")


def _task_duration(task: Mapping[str, Any], hours_per_day: float | None) -> float:
    raw = task.get("duration_hours")
    try:
        if raw is not None:
            if isinstance(raw, bool):
                raise ValueError("boolean duration")
            duration = float(raw)
        else:
            days = task.get("duration_days", task.get("duration"))
            if days is None or hours_per_day is None:
                raise IntervalSchedulingError(
                    f"Операция {task.get('id')}: задайте duration_hours либо duration_days и hours_per_day"
                )
            if isinstance(days, bool) or isinstance(hours_per_day, bool):
                raise ValueError("boolean duration")
            duration = float(days) * float(hours_per_day)
    except (TypeError, ValueError) as exc:
        raise IntervalSchedulingError(f"Операция {task.get('id')}: некорректная длительность") from exc
    if duration <= 0 or duration != duration or duration == float("inf"):
        raise IntervalSchedulingError(f"Операция {task.get('id')}: длительность должна быть конечной и положительной")
    return duration


def _topological_order(tasks: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    by_id: dict[str, Mapping[str, Any]] = {}
    order_index: dict[str, int] = {}
    for index, task in enumerate(tasks):
        task_id = str(task.get("id", "")).strip()
        if not task_id:
            raise IntervalSchedulingError("У каждой операции должен быть непустой ID")
        if task_id in by_id:
            raise IntervalSchedulingError(f"Повторяется ID операции {task_id}")
        by_id[task_id] = task
        order_index[task_id] = index

    known_task_ids = set(by_id)
    dependencies: dict[str, set[str]] = {}
    followers: dict[str, list[str]] = {task_id: [] for task_id in by_id}
    indegree: dict[str, int] = {}
    for task_id, task in by_id.items():
        raw = task.get("dependencies", task.get("prev_ops", [])) or []
        if isinstance(raw, str):
            raise IntervalSchedulingError(f"Операция {task_id}: зависимости должны быть списком ID")
        if not isinstance(raw, (list, tuple, set)):
            raise IntervalSchedulingError(f"Операция {task_id}: зависимости должны быть списком ID")
        deps = {str(value) for value in raw}
        unknown = deps - known_task_ids
        if unknown:
            raise IntervalSchedulingError(f"Операция {task_id}: неизвестные зависимости {sorted(unknown)}")
        if task_id in deps:
            raise IntervalSchedulingError(f"Операция {task_id}: зависимость на саму себя")
        dependencies[task_id] = deps
        indegree[task_id] = len(deps)
        for dep in deps:
            followers[dep].append(task_id)

    ready: list[tuple[int, int, str]] = []
    for task_id, degree in indegree.items():
        if degree == 0:
            try:
                raw_priority = by_id[task_id].get("priority", 1)
                if raw_priority is None:
                    raw_priority = 1
                if isinstance(raw_priority, bool):
                    raise ValueError("priority must be an integer")
                priority = int(raw_priority)
                if priority <= 0 or float(raw_priority) != priority:
                    raise ValueError("priority must be a positive integer")
            except (TypeError, ValueError) as exc:
                raise IntervalSchedulingError(f"Операция {task_id}: приоритет должен быть положительным целым числом") from exc
            # Convention: 1 = critical/highest priority; larger values are lower priority.
            heappush(ready, (priority, order_index[task_id], task_id))
    result: list[Mapping[str, Any]] = []
    while ready:
        _, _, task_id = heappop(ready)
        result.append(by_id[task_id])
        for follower in followers[task_id]:
            indegree[follower] -= 1
            if indegree[follower] == 0:
                try:
                    raw_priority = by_id[follower].get("priority", 1)
                    if raw_priority is None:
                        raw_priority = 1
                    if isinstance(raw_priority, bool):
                        raise ValueError("priority must be an integer")
                    priority = int(raw_priority)
                    if priority <= 0 or float(raw_priority) != priority:
                        raise ValueError("priority must be a positive integer")
                except (TypeError, ValueError) as exc:
                    raise IntervalSchedulingError(f"Операция {follower}: приоритет должен быть положительным целым числом") from exc
                heappush(ready, (priority, order_index[follower], follower))
    if len(result) != len(tasks):
        cyclic = sorted(task_id for task_id, degree in indegree.items() if degree > 0)
        raise IntervalSchedulingError(f"В графе операций обнаружен цикл: {cyclic}")
    return result


def _allocate_contiguous(
    intervals: Sequence[WorkingInterval], earliest: datetime, duration: timedelta, task_id: str
) -> WorkingInterval:
    for interval in intervals:
        start = max(interval.start, earliest)
        if start < interval.end and interval.end - start >= duration:
            return WorkingInterval(start, start + duration)
    raise IntervalSchedulingError(
        f"Операция {task_id}: нет непрерывного доступного интервала длительностью "
        f"{duration.total_seconds() / 3600:g} ч"
    )


def _allocate_interruptible(
    intervals: Sequence[WorkingInterval], earliest: datetime, duration: timedelta, task_id: str
) -> list[WorkingInterval]:
    remaining = duration
    result: list[WorkingInterval] = []
    for interval in intervals:
        start = max(interval.start, earliest)
        if start >= interval.end:
            continue
        available = interval.end - start
        used = min(available, remaining)
        if used > timedelta(0):
            result.append(WorkingInterval(start, start + used))
            remaining -= used
        if remaining <= timedelta(0):
            return result
    raise IntervalSchedulingError(
        f"Операция {task_id}: недостаточно рабочего времени для прерываемого выполнения"
    )


class IntervalScheduler:
    """Schedule a DAG over explicit shared resource calendars."""

    def __init__(
        self,
        plant_calendar: Sequence[WorkingInterval],
        post_calendars: Mapping[str, Sequence[WorkingInterval]] | None = None,
        brigade_calendars: Mapping[str, Sequence[WorkingInterval]] | None = None,
        equipment_calendars: Mapping[str, Sequence[WorkingInterval]] | None = None,
        maintenance: Mapping[str, Sequence[WorkingInterval]] | None = None,
        hours_per_day: float | None = None,
        allow_brigade_reassignment: bool = False,
    ) -> None:
        if not plant_calendar:
            raise IntervalSchedulingError("Не задан производственный календарь предприятия")
        self.plant = list(plant_calendar)
        self.posts = {str(k): list(v) for k, v in (post_calendars or {}).items()}
        self.brigades = {str(k): list(v) for k, v in (brigade_calendars or {}).items()}
        self.equipment = {str(k): list(v) for k, v in (equipment_calendars or {}).items()}
        self.maintenance = {str(k): list(v) for k, v in (maintenance or {}).items()}
        if hours_per_day is not None and (
            isinstance(hours_per_day, bool) or hours_per_day <= 0 or hours_per_day != hours_per_day
        ):
            raise IntervalSchedulingError("hours_per_day должен быть положительным числом")
        all_intervals = list(self.plant)
        for calendar in (*self.posts.values(), *self.brigades.values(), *self.equipment.values()):
            all_intervals.extend(calendar)
        for calendar in self.maintenance.values():
            all_intervals.extend(calendar)
        if all_intervals:
            aware = all_intervals[0].start.tzinfo is not None
            if any((item.start.tzinfo is not None) != aware for item in all_intervals):
                raise IntervalSchedulingError("Все календари ресурсов должны одинаково задавать часовой пояс")
        self.calendar_is_aware = bool(self.plant and self.plant[0].start.tzinfo is not None)
        self.hours_per_day = hours_per_day
        if not isinstance(allow_brigade_reassignment, bool):
            raise IntervalSchedulingError("allow_brigade_reassignment должен быть логическим значением")
        self.allow_brigade_reassignment = allow_brigade_reassignment
        self._base_availability_cache: dict[tuple[str, ...], list[WorkingInterval]] = {}

    def _resources_for(
        self, task: Mapping[str, Any], *, include_brigade: bool = True
    ) -> list[str]:
        resources: list[str] = []
        post = task.get("post_id", task.get("post"))
        if post is not None:
            key = str(post)
            if key not in self.posts:
                raise IntervalSchedulingError(f"Для поста {key} не задан календарь")
            resources.append(f"post:{key}")
        brigade = task.get("brigade_id")
        if include_brigade and brigade is not None:
            key = str(brigade)
            if key not in self.brigades:
                raise IntervalSchedulingError(f"Для бригады {key} не задан календарь")
            resources.append(f"brigade:{key}")
        equipment_ids = task.get("resource_ids", []) or []
        if not isinstance(equipment_ids, list):
            raise IntervalSchedulingError(f"Операция {task.get('id')}: resource_ids должен быть списком")
        for value in equipment_ids:
            key = str(value)
            if key not in self.equipment:
                raise IntervalSchedulingError(f"Для оборудования {key} не задан календарь")
            resources.append(f"equipment:{key}")
        return resources

    def _base_availability(self, resources: Sequence[str]) -> list[WorkingInterval]:
        cache_key = tuple(sorted(set(resources)))
        cached = self._base_availability_cache.get(cache_key)
        if cached is not None:
            return cached

        calendars = [self.plant]
        for resource in cache_key:
            kind, key = resource.split(":", 1)
            calendars.append({
                "post": self.posts,
                "brigade": self.brigades,
                "equipment": self.equipment,
            }[kind][key])
        available = intersect_calendars(*calendars)
        # A shared maintenance window blocks only the resource to which it belongs.
        for resource in cache_key:
            blocks = self.maintenance.get(resource, [])
            if blocks:
                available = subtract_intervals(available, blocks)
        self._base_availability_cache[cache_key] = available
        return available

    @staticmethod
    def _merge_reservations(
        resources: Sequence[str],
        reservations: Mapping[str, Sequence[WorkingInterval]],
    ) -> Sequence[WorkingInterval]:
        sorted_lists = [
            reservations[resource]
            for resource in resources
            if reservations.get(resource)
        ]
        if not sorted_lists:
            return ()
        if len(sorted_lists) == 1:
            return sorted_lists[0]
        # Each resource list is already sorted by reserve_intervals. Merge them
        # in O(total reservations * log(resource count)) without sorting the
        # growing combined list on every operation.
        return merge(*sorted_lists, key=lambda item: item.start)

    def _availability_after_reservations(
        self,
        resources: Sequence[str],
        reservations: Mapping[str, Sequence[WorkingInterval]],
    ) -> list[WorkingInterval]:
        available = self._base_availability(resources)
        blocked = self._merge_reservations(resources, reservations)
        return subtract_intervals(available, blocked) if blocked else available

    def _select_brigade(
        self,
        task: Mapping[str, Any],
        common_resources: Sequence[str],
        reservations: Mapping[str, Sequence[WorkingInterval]],
        earliest: datetime,
        policy: str,
        reservation_hours: Mapping[str, float],
    ) -> tuple[str | None, list[str], list[WorkingInterval]]:
        raw_candidates = task.get("brigade_candidates")
        if raw_candidates is not None and not isinstance(raw_candidates, (list, tuple, set)):
            raise IntervalSchedulingError(
                f"Операция {task.get('id')}: brigade_candidates должен быть списком ID"
            )
        candidates = [str(value) for value in (raw_candidates or self.brigades.keys())]
        preferred = str(task.get("brigade_id")) if task.get("brigade_id") is not None else None
        if preferred and preferred in self.brigades and preferred not in candidates:
            candidates.insert(0, preferred)
        candidates = list(dict.fromkeys(value for value in candidates if value in self.brigades))

        if not candidates:
            raw_people_count = task.get("people_count")
            try:
                needs_people = raw_people_count is not None and float(raw_people_count) > 0
            except (TypeError, ValueError) as exc:
                raise IntervalSchedulingError(
                    f"Операция {task.get('id')}: people_count должен быть положительным числом"
                ) from exc
            needs_brigade = preferred is not None or bool(raw_candidates) or needs_people
            if needs_brigade:
                raise IntervalSchedulingError(
                    f"Операция {task.get('id')}: нет доступных календарей бригад для автоматического назначения"
                )
            return None, list(common_resources), self._availability_after_reservations(
                common_resources, reservations
            )

        if policy == "phase_boundary":
            raw_phases = task.get("phases_hours")
            if not isinstance(raw_phases, list) or not raw_phases:
                raise IntervalSchedulingError(
                    f"Операция {task.get('id')}: для phase_boundary задайте непустой phases_hours"
                )
            phases = []
            for index, value in enumerate(raw_phases, start=1):
                if isinstance(value, bool):
                    raise IntervalSchedulingError(
                        f"Операция {task.get('id')}: некорректная длительность этапа {index}"
                    )
                try:
                    phase = float(value)
                except (TypeError, ValueError) as exc:
                    raise IntervalSchedulingError(
                        f"Операция {task.get('id')}: некорректная длительность этапа {index}"
                    ) from exc
                if phase <= 0 or phase != phase or phase == float("inf"):
                    raise IntervalSchedulingError(
                        f"Операция {task.get('id')}: некорректная длительность этапа {index}"
                    )
                phases.append(phase)
            duration_hours = sum(phases)
        else:
            phases = None
            duration_hours = _task_duration(task, self.hours_per_day)

        availability_by_brigade = {}
        for brigade_id in candidates:
            resources = [*common_resources, f"brigade:{brigade_id}"]
            availability_by_brigade[brigade_id] = self._availability_after_reservations(
                resources, reservations
            )
        reservations_by_brigade = {
            brigade_id: reservations.get(f"brigade:{brigade_id}", [])
            for brigade_id in candidates
        }
        selected = choose_brigade(
            candidates,
            availability_by_brigade,
            reservations_by_brigade,
            earliest,
            policy=policy,
            duration_hours=duration_hours,
            phases_hours=phases,
            preferred_brigade=preferred,
            booked_hours_by_brigade=reservation_hours,
        )
        if selected is None:
            candidate_details = []
            for brigade_id, windows in availability_by_brigade.items():
                usable = [
                    max(0.0, (item.end - max(item.start, earliest)).total_seconds() / 3600)
                    for item in windows if item.end > earliest
                ]
                longest_window = max(usable, default=0.0)
                total_available = sum(usable)
                candidate_details.append(
                    f"{brigade_id}: максимум непрерывно {longest_window:.2f} ч, "
                    f"всего доступно {total_available:.2f} ч"
                )
            details = "; ".join(candidate_details) or "нет календарей кандидатов"
            if policy == "continuous":
                recommendation = (
                    "Правило «Непрерывная» требует разместить всю работу в одном рабочем интервале. "
                    "Если технологически допустимо продолжение после окончания смены, задайте "
                    "для операции правило «Прерываемая»; иначе проверьте длительность операции, "
                    "графики смен и календарный горизонт."
                )
            elif policy == "phase_boundary":
                recommendation = (
                    "Проверьте длительности этапов: каждый этап должен целиком помещаться "
                    "в отдельный доступный рабочий интервал."
                )
            else:
                recommendation = (
                    "Проверьте суммарное рабочее время кандидатов, зависимости, обслуживание "
                    "ресурсов и календарный горизонт."
                )
            raise IntervalSchedulingError(
                f"Операция {task.get('op_number') or task.get('id')}: ни одна из доступных бригад "
                f"не может выполнить работу в заданном календарном горизонте. "
                f"Требуется {duration_hours:.2f} ч; правило: {policy}. "
                f"Доступность бригад: {details}. {recommendation}"
            )
        resources = [*common_resources, f"brigade:{selected}"]
        return selected, resources, availability_by_brigade[selected]

    def build(self, tasks: Sequence[Mapping[str, Any]], start_at: datetime | str) -> dict[str, Any]:
        if not tasks:
            raise IntervalSchedulingError("Нет операций для планирования")
        start = _parse_datetime(start_at, "start_at")
        if (start.tzinfo is not None) != self.calendar_is_aware:
            raise IntervalSchedulingError("start_at и календарь должны одинаково задавать часовой пояс")
        ordered = _topological_order(tasks)
        reservations: dict[str, list[WorkingInterval]] = {}
        reservation_hours: dict[str, float] = {}
        finished: dict[str, datetime] = {}
        scheduled: list[dict[str, Any]] = []

        def reserve_task_resources(
            resource_keys: Sequence[str], intervals: Sequence[WorkingInterval]
        ) -> None:
            reserve_intervals(reservations, resource_keys, intervals)
            booked = sum((item.end - item.start).total_seconds() / 3600 for item in intervals)
            for resource_key in resource_keys:
                if resource_key.startswith("brigade:"):
                    brigade_id = resource_key.split(":", 1)[1]
                    reservation_hours[brigade_id] = reservation_hours.get(brigade_id, 0.0) + booked

        task_ids = {str(task["id"]) for task in tasks}

        for task in ordered:
            task_id = str(task["id"])
            deps = task.get("dependencies", task.get("prev_ops", [])) or []
            dependency_finish = max((finished[str(dep)] for dep in deps), default=start)
            earliest = max(start, dependency_finish)
            if task.get("earliest_start"):
                earliest = max(earliest, _parse_datetime(task["earliest_start"], f"{task_id}.earliest_start"))
            policy = str(task.get("interruption_policy", "interruptible")).strip().lower()
            if policy not in ("continuous", "interruptible", "phase_boundary"):
                raise IntervalSchedulingError(
                    f"Операция {task_id}: неизвестная политика прерывания {policy!r}"
                )

            if self.allow_brigade_reassignment:
                common_resources = self._resources_for(task, include_brigade=False)
                selected_brigade, resources, available = self._select_brigade(
                    task, common_resources, reservations, earliest, policy, reservation_hours
                )
                if selected_brigade is not None:
                    task = {**dict(task), "brigade_id": selected_brigade}
            else:
                resources = self._resources_for(task)
                available = self._availability_after_reservations(resources, reservations)

            segments: list[WorkingInterval] = []
            if policy == "continuous":
                duration = timedelta(hours=_task_duration(task, self.hours_per_day))
                segments = [_allocate_contiguous(available, earliest, duration, task_id)]
                reserve_task_resources(resources, segments)
            elif policy == "interruptible":
                duration = timedelta(hours=_task_duration(task, self.hours_per_day))
                segments = _allocate_interruptible(available, earliest, duration, task_id)
                reserve_task_resources(resources, segments)
            elif policy == "phase_boundary":
                phases = task.get("phases_hours")
                if not isinstance(phases, list) or not phases:
                    raise IntervalSchedulingError(
                        f"Операция {task_id}: для phase_boundary задайте непустой phases_hours"
                    )
                phase_total = 0.0
                for phase_index, raw_hours in enumerate(phases, start=1):
                    if isinstance(raw_hours, bool):
                        raise IntervalSchedulingError(f"Операция {task_id}: некорректная длительность этапа {phase_index}")
                    try:
                        phase_value = float(raw_hours)
                    except (TypeError, ValueError) as exc:
                        raise IntervalSchedulingError(f"Операция {task_id}: некорректная длительность этапа {phase_index}") from exc
                    if phase_value <= 0 or phase_value != phase_value or phase_value == float("inf"):
                        raise IntervalSchedulingError(f"Операция {task_id}: некорректная длительность этапа {phase_index}")
                    phase_total += phase_value
                if task.get("duration_hours") is not None or task.get("duration_days") is not None or task.get("duration") is not None:
                    declared_total = _task_duration(task, self.hours_per_day)
                    if abs(phase_total - declared_total) > 0.01:
                        raise IntervalSchedulingError(
                            f"Операция {task_id}: сумма этапов ({phase_total:g} ч) "
                            f"не совпадает с длительностью операции ({declared_total:g} ч)"
                        )
                phase_segments: list[WorkingInterval] = []
                phase_cursor = earliest
                for phase_index, raw_hours in enumerate(phases, start=1):
                    if isinstance(raw_hours, bool):
                        raise IntervalSchedulingError(f"Операция {task_id}: некорректная длительность этапа {phase_index}")
                    try:
                        hours = float(raw_hours)
                    except (TypeError, ValueError) as exc:
                        raise IntervalSchedulingError(f"Операция {task_id}: некорректная длительность этапа {phase_index}") from exc
                    if hours <= 0 or hours != hours or hours == float("inf"):
                        raise IntervalSchedulingError(f"Операция {task_id}: некорректная длительность этапа {phase_index}")
                    current_available = self._base_availability(resources)
                    current_blocked = self._merge_reservations(resources, reservations)
                    if current_blocked:
                        current_available = subtract_intervals(current_available, current_blocked)
                    segment = _allocate_contiguous(
                        current_available, phase_cursor, timedelta(hours=hours), f"{task_id} (этап {phase_index})"
                    )
                    reserve_task_resources(resources, [segment])
                    phase_segments.append(segment)
                    phase_cursor = segment.end
                segments = phase_segments
            else:
                raise IntervalSchedulingError(
                    f"Операция {task_id}: неизвестная политика прерывания {policy!r}"
                )

            task_start, task_end = segments[0].start, segments[-1].end
            finished[task_id] = task_end
            scheduled.append({
                **dict(task),
                "id": task_id,
                "start": task_start.isoformat(),
                "end": task_end.isoformat(),
                "duration_hours": round(sum(
                    (segment.end - segment.start).total_seconds() / 3600 for segment in segments
                ), 6),
                "elapsed_hours": round((task_end - task_start).total_seconds() / 3600, 6),
                "segments": [
                    {"start": segment.start.isoformat(), "end": segment.end.isoformat()}
                    for segment in segments
                ],
                "resource_keys": resources,
                "interruption_policy": policy,
                "dependency_ids": [str(dep) for dep in deps],
            })

        scheduled.sort(key=lambda item: (item["start"], item["id"]))
        project_start = min(datetime.fromisoformat(item["start"]) for item in scheduled)
        project_end = max(datetime.fromisoformat(item["end"]) for item in scheduled)
        return {
            "tasks": scheduled,
            "start": project_start.isoformat(),
            "end": project_end.isoformat(),
            "total_elapsed_hours": round((project_end - project_start).total_seconds() / 3600, 6),
            "total_work_hours": round(sum(item["duration_hours"] for item in scheduled), 6),
            "task_count": len(scheduled),
            "calendar_aware": True,
            "resource_conflicts_count": 0,
        }
