"""Validation for brigade task and schedule writes."""
from __future__ import annotations

import math
from datetime import date
from typing import Any, Dict, Iterable, List, Mapping


class BrigadeTaskValidationError(ValueError):
    def __init__(self, errors: Iterable[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


_PRIORITIES = {"low", "medium", "high", "critical"}
_STATUSES = {"pending", "in_progress", "completed"}


def validate_task_payload(
    data: Mapping[str, Any],
    *,
    creating: bool,
    schedule: bool = False,
) -> None:
    """Validate user-controlled fields before a task/schedule write."""
    errors: List[str] = []

    allowed = {
        "brigade_id", "title", "description", "priority", "assigned_worker_id",
        "due_date", "estimated_hours", "actual_hours", "status",
    }
    if schedule:
        allowed.add("scheduled_date")
    else:
        allowed.add("task_type")

    unknown = set(data) - allowed
    if unknown:
        errors.append("Недопустимые поля задачи: " + ", ".join(sorted(unknown)))

    if "brigade_id" in data:
        brigade_id = data["brigade_id"]
        if isinstance(brigade_id, bool) or not isinstance(brigade_id, int) or brigade_id <= 0:
            errors.append("ID бригады должен быть положительным целым числом")

    if creating or "title" in data:
        title = data.get("title")
        if not isinstance(title, str) or not title.strip():
            errors.append("Название задачи обязательно")
        elif len(title.strip()) > 200:
            errors.append("Название задачи не должно превышать 200 символов")

    if "description" in data:
        description = data["description"]
        if description is not None and not isinstance(description, str):
            errors.append("Описание задачи должно быть строкой")
        elif description is not None and len(description) > 4000:
            errors.append("Описание задачи не должно превышать 4000 символов")

    if "priority" in data:
        priority = data["priority"]
        if not isinstance(priority, str) or priority not in _PRIORITIES:
            errors.append("Недопустимый приоритет задачи")

    if "status" in data:
        status = data["status"]
        if not isinstance(status, str) or status not in _STATUSES:
            errors.append("Недопустимый статус задачи")

    if "task_type" in data:
        task_type = data["task_type"]
        if not isinstance(task_type, str) or not task_type.strip() or len(task_type) > 64:
            errors.append("Тип задачи должен быть непустой строкой длиной до 64 символов")

    if "assigned_worker_id" in data:
        worker_id = data["assigned_worker_id"]
        if worker_id is not None and (
            isinstance(worker_id, bool) or not isinstance(worker_id, int) or worker_id <= 0
        ):
            errors.append("ID назначенного работника должен быть положительным целым числом")

    for field in ("estimated_hours", "actual_hours"):
        if field not in data:
            continue
        value = data[field]
        if isinstance(value, bool):
            errors.append(f"{field}: требуется конечное неотрицательное число")
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            errors.append(f"{field}: требуется конечное неотрицательное число")
            continue
        if not math.isfinite(number) or number < 0:
            errors.append(f"{field}: требуется конечное неотрицательное число")

    dates: Dict[str, date] = {}
    date_fields = ("scheduled_date", "due_date") if schedule else ("due_date",)
    for field in date_fields:
        if field not in data:
            continue
        value = data[field]
        if value in (None, ""):
            dates[field] = None
            continue
        if not isinstance(value, str):
            errors.append(f"{field}: дата должна иметь формат ГГГГ-ММ-ДД")
            continue
        try:
            parsed = date.fromisoformat(value)
            if parsed.isoformat() != value:
                raise ValueError("non-canonical date")
            dates[field] = parsed
        except ValueError:
            errors.append(f"{field}: дата должна иметь формат ГГГГ-ММ-ДД")

    if schedule and creating and not dates.get("scheduled_date"):
        errors.append("Дата планирования обязательна")
    scheduled = dates.get("scheduled_date")
    due = dates.get("due_date")
    if scheduled and due and due < scheduled:
        errors.append("Срок выполнения не может быть раньше даты планирования")

    if errors:
        raise BrigadeTaskValidationError(errors[:50])
