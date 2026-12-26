"""Isolated in-memory production simulation for the NEVZ admin demo.

The simulator never writes operation statuses or timestamps to the production DB.
It runs against a copied plan and exposes a deterministic virtual clock.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import RLock
from typing import Any


class LiveProductionSimulator:
    SPEEDS = (1, 10, 60, 600)

    def __init__(self) -> None:
        self._lock = RLock()
        self._state = "stopped"
        self._speed = 60
        self._virtual_time = None
        self._tasks: dict[str, dict[str, Any]] = {}
        self._brigades: list[dict[str, Any]] = []
        self._events: list[dict[str, Any]] = []
        self._unavailable: dict[str, datetime] = {}
        self._holds: dict[str, datetime] = {}
        self._last_error = None
        self._auto_events = False
        self._next_auto_event_at = None
        self._auto_event_index = 0

    def start(self, plan: dict[str, Any], speed: int = 60, auto_events: bool = False) -> dict[str, Any]:
        if speed not in self.SPEEDS:
            raise ValueError(f"Скорость должна быть одной из {self.SPEEDS}")
        source_tasks = plan.get("tasks") or []
        if not source_tasks:
            raise ValueError("В выбранной базе нет операций для симуляции")

        now = datetime.now(timezone.utc).replace(microsecond=0)
        tasks: dict[str, dict[str, Any]] = {}
        for source in source_tasks:
            task_id = str(source.get("id") or source.get("op_number") or "").strip()
            if not task_id or task_id in tasks:
                continue
            people = max(1, int(source.get("people_count") or 1))
            duration_hours = source.get("duration_hours")
            if duration_hours is not None and float(duration_hours or 0) > 0:
                normalized_duration_hours = float(duration_hours)
            else:
                duration_days = source.get("duration_days")
                if duration_days is not None and float(duration_days or 0) > 0:
                    # duration_days is expressed in 8-hour working days, not hours.
                    normalized_duration_hours = float(duration_days) * 8.0
                else:
                    labor = float(source.get("labor_hours") or 0)
                    normalized_duration_hours = labor / people if labor > 0 else 1.0
            duration_minutes = max(1.0, normalized_duration_hours * 60.0)
            dependencies = source.get("dependencies") or source.get("prev_ops") or []
            if isinstance(dependencies, (str, int)):
                dependencies = [dependencies]
            dependencies = [str(value) for value in dependencies]
            source_status = str(source.get("status") or "pending").strip().lower()
            completed = source_status == "completed"
            blocked = source_status == "blocked"
            source_progress = source.get("progress", source.get("progress_percent", 0))
            try:
                progress = max(0.0, min(99.9, float(source_progress or 0)))
            except (TypeError, ValueError):
                progress = 0.0
            if completed:
                progress = 100.0
            elif blocked:
                progress = 0.0
            remaining_minutes = 0.0 if completed else duration_minutes * (1.0 - progress / 100.0)
            is_in_progress = source_status == "in_progress"
            waiting_reason = (
                str(source.get("blocked_reason") or "Операция заблокирована в исходном плане")
                if blocked else None
            )
            tasks[task_id] = {
                "id": task_id,
                "op_number": source.get("op_number") or self._number_from_id(task_id),
                "name": str(source.get("name") or f"Операция {task_id}"),
                "post": self._optional_int(source.get("post")),
                "shift_id": str(source.get("shift_id") or "S1"),
                "scheduled_start": source.get("start_date"),
                "scheduled_end": source.get("end_date"),
                "brigade_id": str(source.get("brigade_id")) if source.get("brigade_id") is not None else None,
                "dependencies": dependencies,
                "priority": int(source.get("priority") or 3),
                "people_count": people,
                "labor_hours": float(source.get("labor_hours") or 0),
                "duration_minutes": duration_minutes,
                "remaining_minutes": remaining_minutes,
                "progress": progress,
                "status": "completed" if completed else "blocked" if blocked else "in_progress" if is_in_progress else "pending",
                "actual_start": source.get("actual_start") or (self._iso(now) if is_in_progress else None),
                "actual_end": source.get("actual_end") if completed else None,
                "waiting_reason": waiting_reason,
            }

        if not tasks:
            raise ValueError("Не удалось распознать операции в плане")
        known_ids = set(tasks)
        for task in tasks.values():
            task["dependencies"] = [dep for dep in task["dependencies"] if dep in known_ids]

        with self._lock:
            self._tasks = tasks
            self._brigades = [dict(item) for item in (plan.get("brigades") or [])]
            self._events = []
            self._unavailable = {}
            self._holds = {}
            self._virtual_time = now
            self._speed = speed
            self._auto_events = bool(auto_events)
            self._auto_event_index = 0
            self._next_auto_event_at = now + timedelta(hours=4) if self._auto_events else None
            self._state = "running"
            self._last_error = None
            self._schedule_ready_locked()
            self._record_event_locked("simulation_started", "Симуляция запущена", {
                "operations": len(tasks), "speed": speed
            })
            return self._snapshot_locked()

    async def run_clock(self) -> None:
        try:
            while True:
                await asyncio.sleep(0.5)
                with self._lock:
                    if self._state != "running":
                        return
                    virtual_minutes = 0.5 * self._speed / 60.0
                    self._advance_locked(virtual_minutes)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
                self._state = "paused"
                self._record_event_locked("simulation_error", "Симуляция приостановлена из-за ошибки", {
                    "error": str(exc)
                })

    def pause(self) -> dict[str, Any]:
        with self._lock:
            if self._state == "running":
                self._state = "paused"
                self._record_event_locked("paused", "Симуляция приостановлена")
            return self._snapshot_locked()

    def resume(self) -> dict[str, Any]:
        with self._lock:
            if self._state == "paused":
                self._state = "running"
                self._record_event_locked("resumed", "Симуляция продолжена")
            return self._snapshot_locked()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if self._state != "stopped":
                self._state = "stopped"
                self._record_event_locked("stopped", "Симуляция остановлена")
            return self._snapshot_locked()

    def step(self, minutes: float = 60) -> dict[str, Any]:
        if minutes <= 0 or minutes > 10080:
            raise ValueError("Шаг должен быть от 0 до 10080 виртуальных минут")
        with self._lock:
            if self._state != "paused":
                raise ValueError("Пошаговое выполнение доступно только на паузе")
            self._advance_locked(float(minutes))
            self._record_event_locked("manual_step", f"Время перемещено на {minutes:g} мин.")
            return self._snapshot_locked()

    def set_speed(self, speed: int) -> dict[str, Any]:
        if speed not in self.SPEEDS:
            raise ValueError(f"Скорость должна быть одной из {self.SPEEDS}")
        with self._lock:
            self._speed = speed
            self._record_event_locked("speed_changed", f"Скорость изменена: {speed}×")
            return self._snapshot_locked()

    def inject_event(
        self,
        event_type: str,
        target_id: str,
        duration_minutes: float = 120,
    ) -> dict[str, Any]:
        allowed = {"post_failure", "brigade_unavailable", "material_delay", "operation_delay"}
        if event_type not in allowed:
            raise ValueError(f"Неизвестный тип события: {event_type}")
        if duration_minutes <= 0 or duration_minutes > 43200:
            raise ValueError("Длительность события должна быть от 1 до 43200 минут")
        target_id = str(target_id).strip()
        with self._lock:
            if self._state not in ("running", "paused"):
                raise ValueError("Сначала запустите симуляцию")
            if event_type in ("post_failure", "brigade_unavailable"):
                prefix = "post:" if event_type == "post_failure" else "brigade:"
                resource_key = prefix + target_id
                until = self._virtual_time + timedelta(minutes=duration_minutes)
                self._unavailable[resource_key] = max(until, self._unavailable.get(resource_key, until))
                label = "Аварийный простой поста" if event_type == "post_failure" else "Отсутствие бригады"
                self._record_event_locked(event_type, label, {
                    "target_id": target_id, "duration_minutes": duration_minutes,
                    "until": self._iso(until)
                })
            else:
                if target_id not in self._tasks:
                    raise ValueError(f"Операция {target_id} не найдена")
                task = self._tasks[target_id]
                if task["status"] == "completed":
                    raise ValueError("Нельзя менять длительность уже завершённой операции")
                if event_type == "operation_delay":
                    task["duration_minutes"] += duration_minutes
                    if task["status"] == "in_progress":
                        task["remaining_minutes"] += duration_minutes
                    else:
                        task["remaining_minutes"] += duration_minutes
                    label = "Увеличение длительности операции"
                else:
                    until = self._virtual_time + timedelta(minutes=duration_minutes)
                    self._holds[target_id] = max(until, self._holds.get(target_id, until))
                    label = "Задержка комплектующих"
                self._record_event_locked(event_type, label, {
                    "target_id": target_id, "duration_minutes": duration_minutes
                })
            return self._snapshot_locked()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_locked()

    def _advance_locked(self, minutes: float) -> None:
        remaining = max(0.0, minutes)
        epsilon = 1e-6
        self._schedule_ready_locked()
        while remaining > epsilon:
            active = [task for task in self._tasks.values() if task["status"] == "in_progress"]
            working = [
                task for task in active
                if not (
                    task.get("post") is not None
                    and self._is_unavailable_locked("post:" + str(task["post"]))
                )
                and not (
                    task.get("brigade_id") is not None
                    and self._is_unavailable_locked("brigade:" + str(task["brigade_id"]))
                )
                and not (
                    self._holds.get(task["id"]) is not None
                    and self._virtual_time < self._holds[task["id"]]
                )
            ]
            boundaries = [remaining]
            if working:
                boundaries.append(min(task["remaining_minutes"] for task in working))
            for until in list(self._unavailable.values()) + list(self._holds.values()):
                delta = (until - self._virtual_time).total_seconds() / 60.0
                if delta > epsilon:
                    boundaries.append(delta)
            if self._next_auto_event_at is not None:
                until_event = (self._next_auto_event_at - self._virtual_time).total_seconds() / 60.0
                if until_event > epsilon:
                    boundaries.append(until_event)
            chunk = min(value for value in boundaries if value > epsilon)
            for task in working:
                task["remaining_minutes"] = max(0.0, task["remaining_minutes"] - chunk)
                task["progress"] = min(
                    99.9,
                    max(0.0, 100.0 * (1.0 - task["remaining_minutes"] / task["duration_minutes"]))
                )
            self._virtual_time += timedelta(minutes=chunk)
            remaining -= chunk
            completed_any = False
            for task in working:
                if task["remaining_minutes"] <= epsilon:
                    completed_any = True
                    task["remaining_minutes"] = 0.0
                    task["progress"] = 100.0
                    task["status"] = "completed"
                    task["actual_end"] = self._iso(self._virtual_time)
                    task["waiting_reason"] = None
                    self._record_event_locked("operation_completed", f"Завершена операция #{task['op_number']}", {
                        "task_id": task["id"], "op_number": task["op_number"]
                    })
            for key, until in list(self._unavailable.items()):
                if self._virtual_time >= until:
                    self._unavailable.pop(key, None)
                    self._record_event_locked("resource_restored", f"Ресурс снова доступен: {key}", {"resource": key})
            for task_id, until in list(self._holds.items()):
                if self._virtual_time >= until:
                    self._holds.pop(task_id, None)
                    self._record_event_locked("material_available", f"Комплектующие поступили для операции {task_id}", {"task_id": task_id})
            if self._next_auto_event_at is not None and self._virtual_time >= self._next_auto_event_at:
                self._trigger_auto_event_locked()
            if completed_any:
                self._schedule_ready_locked()
            if chunk <= epsilon:
                break
        self._schedule_ready_locked()
        if self._tasks and all(task["status"] == "completed" for task in self._tasks.values()):
            if self._state == "running":
                self._state = "completed"
                self._record_event_locked("simulation_completed", "Все операции завершены")
    def _trigger_auto_event_locked(self) -> None:
        """Детерминированные демонстрационные сбои с автоматическим восстановлением."""
        index = self._auto_event_index
        post_id = (index % 6) + 1
        duration = 35 + (index % 4) * 15
        key = f"post:{post_id}"
        self._unavailable[key] = self._virtual_time + timedelta(minutes=duration)
        self._record_event_locked(
            "auto_post_failure",
            f"Автособытие: кратковременный простой поста {post_id} · {duration} мин.",
            {"resource": key, "duration_minutes": duration, "automatic": True},
        )
        self._auto_event_index += 1
        self._next_auto_event_at = self._virtual_time + timedelta(hours=4)

    def _schedule_ready_locked(self) -> None:
        occupied_posts = {
            str(task["post"]) for task in self._tasks.values()
            if task["status"] == "in_progress" and task.get("post") is not None
        }
        occupied_brigades = {
            str(task["brigade_id"]) for task in self._tasks.values()
            if task["status"] == "in_progress" and task.get("brigade_id") is not None
        }
        ordered = sorted(
            self._tasks.values(),
            key=lambda task: (task["priority"], int(task.get("op_number") or 0), task["id"])
        )
        for task in ordered:
            if task["status"] != "pending":
                continue
            missing = [dep for dep in task["dependencies"] if self._tasks.get(dep, {}).get("status") != "completed"]
            if missing:
                task["waiting_reason"] = "Ожидает операции: " + ", ".join(missing[:4])
                continue
            hold_until = self._holds.get(task["id"])
            if hold_until and self._virtual_time < hold_until:
                task["waiting_reason"] = "Ожидает комплектующие"
                continue
            post = str(task["post"]) if task.get("post") is not None else None
            brigade = str(task["brigade_id"]) if task.get("brigade_id") is not None else None
            if post and (post in occupied_posts or self._is_unavailable_locked("post:" + post)):
                task["waiting_reason"] = "Пост занят или недоступен"
                continue
            if brigade and (brigade in occupied_brigades or self._is_unavailable_locked("brigade:" + brigade)):
                task["waiting_reason"] = "Бригада занята или недоступна"
                continue
            task["status"] = "in_progress"
            task["actual_start"] = self._iso(self._virtual_time)
            task["waiting_reason"] = None
            if post:
                occupied_posts.add(post)
            if brigade:
                occupied_brigades.add(brigade)
            self._record_event_locked("operation_started", f"Начата операция #{task['op_number']}", {
                "task_id": task["id"], "op_number": task["op_number"],
                "post": task.get("post"), "brigade_id": task.get("brigade_id")
            })

    def _is_unavailable_locked(self, key: str) -> bool:
        until = self._unavailable.get(key)
        if until is None:
            return False
        if self._virtual_time >= until:
            self._unavailable.pop(key, None)
            self._record_event_locked("resource_restored", f"Ресурс снова доступен: {key}", {"resource": key})
            return False
        return True

    def _snapshot_locked(self) -> dict[str, Any]:
        tasks = deepcopy(list(self._tasks.values()))
        dependency_blocked_ids = {
            task["id"] for task in tasks
            if task["status"] == "pending"
            and bool(task.get("waiting_reason") and task["waiting_reason"].startswith("Ожидает операции"))
        }
        counts = {
            "total": len(tasks),
            "completed": sum(task["status"] == "completed" for task in tasks),
            "in_progress": sum(task["status"] == "in_progress" for task in tasks),
            "pending": sum(task["status"] == "pending" and task["id"] not in dependency_blocked_ids for task in tasks),
            "blocked": sum(task["status"] == "blocked" for task in tasks) + len(dependency_blocked_ids),
        }
        posts = []
        for post_id in range(1, 7):
            assigned = [task for task in tasks if task.get("post") == post_id]
            active = [task for task in assigned if task["status"] == "in_progress"]
            blocked = [task for task in assigned if task["status"] == "blocked" or task["id"] in dependency_blocked_ids]
            unavailable = self._is_unavailable_locked("post:" + str(post_id))
            posts.append({
                "id": post_id, "name": f"Пост {post_id}",
                "status": "maintenance" if unavailable else "busy" if active else "blocked" if blocked else "idle",
                "active_operations": len(active), "blocked_operations": len(blocked),
                "completed_operations": sum(task["status"] == "completed" for task in assigned),
                "operations_total": len(assigned),
                "load_percent": round(min(100.0, len(active) * 100.0), 1),
                "active_task_ids": [task["id"] for task in active],
                "shift_ids": sorted({task.get("shift_id") for task in assigned if task.get("shift_id")}),
            })
        shifts = []
        for shift_index in range(1, 7):
            shift_id = f"S{shift_index}"
            assigned = [task for task in tasks if task.get("shift_id") == shift_id]
            active = [task for task in assigned if task["status"] == "in_progress"]
            blocked = [task for task in assigned if task["status"] == "blocked" or task["id"] in dependency_blocked_ids]
            dates = {str(task.get("scheduled_start") or "")[:10] for task in assigned if task.get("scheduled_start")}
            planned_hours = sum(float(task.get("duration_minutes") or 0) for task in assigned) / 60.0
            available_hours = max(1.0, len(dates) * 4.0 * 6.0)
            active_load_percent = round(min(100.0, len(active) / 6.0 * 100.0), 1)
            shifts.append({
                "id": shift_id, "name": f"Смена {shift_index}",
                "operations_total": len(assigned), "active_operations": len(active),
                "completed_operations": sum(task["status"] == "completed" for task in assigned),
                "blocked_operations": len(blocked),
                "planned_hours": round(planned_hours, 1),
                "available_hours": round(available_hours, 1),
                "planned_load_percent": round(min(100.0, planned_hours / available_hours * 100.0), 1),
                "load_percent": active_load_percent,
                "active_load_percent": active_load_percent,
            })
        brigades = []
        for brigade in self._brigades:
            brigade_id = str(brigade.get("id"))
            assigned = [task for task in tasks if str(task.get("brigade_id")) == brigade_id]
            active = [task for task in assigned if task["status"] == "in_progress"]
            blocked = [task for task in assigned if task["status"] == "blocked" or task["id"] in dependency_blocked_ids]
            unavailable = self._is_unavailable_locked("brigade:" + brigade_id)
            brigades.append({
                "id": brigade_id, "name": brigade.get("name") or f"Бригада {brigade_id}",
                "status": "unavailable" if unavailable else "busy" if active else "blocked" if blocked else "idle",
                "active_operations": len(active), "blocked_operations": len(blocked),
                "completed_operations": sum(task["status"] == "completed" for task in assigned),
                "operations_total": len(assigned),
                "load_percent": round(min(100.0, len(active) * 100.0), 1),
                "workers": brigade.get("current_load"),
            })
        return {
            "state": self._state,
            "speed": self._speed,
            "automatic_events": self._auto_events,
            "virtual_time": self._iso(self._virtual_time),
            "clock_mode": "virtual_continuous",
            "calendar_note": "Плановая загрузка рассчитана по шести сменам. Виртуальное время пока непрерывное: реальные перерывы и календарные окна ещё не останавливают операции.",
            "counts": counts,
            "progress_percent": round(100 * (counts["completed"] + sum(task["progress"] / 100.0 for task in tasks if task["status"] == "in_progress")) / counts["total"], 1) if counts["total"] else 0,
            "posts": posts,
            "shifts": shifts,
            "brigades": brigades,
            "tasks": sorted(
                tasks,
                key=lambda task: (
                    0 if task["status"] == "in_progress" else
                    1 if task["status"] == "blocked" else
                    2 if task["status"] == "pending" else 3,
                    int(task.get("op_number") or 0),
                )
            )[:120],
            # Compact status overlay for every operation. The detailed task list above
            # stays capped for the simulator UI, while other admin modules can merge
            # virtual statuses without loading or mutating the source database.
            "task_states": [
                {
                    "id": task["id"],
                    "op_number": task.get("op_number"),
                    "name": task.get("name"),
                    "status": task["status"],
                    "progress": round(float(task.get("progress") or 0), 2),
                    "actual_start": task.get("actual_start"),
                    "actual_end": task.get("actual_end"),
                    "waiting_reason": task.get("waiting_reason"),
                    "brigade_id": task.get("brigade_id"),
                    "post": task.get("post"),
                    "remaining_minutes": round(float(task.get("remaining_minutes") or 0), 2),
                }
                for task in tasks
            ],
            "tasks_total": len(tasks),
            "tasks_visible": min(120, len(tasks)),
            "events": deepcopy(list(reversed(self._events[-60:]))),
            "last_error": self._last_error,
            "database_is_untouched": True,
        }

    def _record_event_locked(self, event_type: str, message: str, details: dict[str, Any] | None = None) -> None:
        self._events.append({
            "type": event_type, "message": message,
            "at": self._iso(self._virtual_time), "details": details or {}
        })
        if len(self._events) > 300:
            self._events = self._events[-300:]

    @staticmethod
    def _optional_int(value: Any) -> int | None:
        if value in (None, ""):
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _number_from_id(value: str) -> int | None:
        digits = "".join(char for char in value if char.isdigit())
        return int(digits) if digits else None

    @staticmethod
    def _iso(value: datetime | None) -> str | None:
        return value.isoformat(timespec="seconds") if value else None
