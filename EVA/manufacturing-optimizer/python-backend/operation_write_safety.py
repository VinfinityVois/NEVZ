"""Validation for ordinary operation create/update API writes.

The module is database-agnostic: callers pass the current operation snapshot and
valid brigade IDs from the same SQLite transaction used for persistence.
"""
from __future__ import annotations

import json
import math
from collections import deque
from datetime import date
from typing import Any, Dict, Iterable, List, Mapping, Sequence


class OperationWriteValidationError(ValueError):
    """Raised when an operation write would violate data integrity."""


def _parse_references(value: Any, label: str, errors: List[str]) -> List[int]:
    if value is None or value == "":
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            errors.append(f"{label}: повреждённый список зависимостей")
            return []
    if not isinstance(value, (list, tuple)):
        errors.append(f"{label}: зависимости должны быть списком")
        return []

    references: List[int] = []
    seen = set()
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
            errors.append(f"{label}: ссылка должна быть положительным целым номером операции")
            continue
        if item in seen:
            errors.append(f"{label}: повторяется ссылка на операцию {item}")
            continue
        seen.add(item)
        references.append(item)
    return references


def _valid_date(value: Any, field: str, errors: List[str]):
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        errors.append(f"{field}: дата должна иметь формат ГГГГ-ММ-ДД")
        return None
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError("non-canonical ISO date")
        return parsed
    except ValueError:
        errors.append(f"{field}: дата должна иметь формат ГГГГ-ММ-ДД")
        return None


def remove_operation_dependencies(
    operation_number: int,
    remaining_operations: Sequence[Mapping[str, Any]],
) -> List[tuple[int, str, str]]:
    """Return dependency updates that remove references to a deleted operation.

    Invalid stored dependency data aborts the deletion instead of silently
    discarding relationships that cannot be parsed safely.
    """
    errors: List[str] = []
    updates: List[tuple[int, str, str]] = []
    for operation in remaining_operations:
        operation_id = operation.get("id")
        if isinstance(operation_id, bool) or not isinstance(operation_id, int):
            errors.append("Не удалось определить ID операции при очистке зависимостей")
            continue
        previous = _parse_references(
            operation.get("prev_ops", []),
            f"Операция {operation.get('op_number')}, предшественники",
            errors,
        )
        following = _parse_references(
            operation.get("next_ops", []),
            f"Операция {operation.get('op_number')}, последователи",
            errors,
        )
        cleaned_previous = [item for item in previous if item != operation_number]
        cleaned_following = [item for item in following if item != operation_number]
        if cleaned_previous != previous or cleaned_following != following:
            updates.append((
                operation_id,
                json.dumps(cleaned_previous, ensure_ascii=False),
                json.dumps(cleaned_following, ensure_ascii=False),
            ))

    if errors:
        raise OperationWriteValidationError(errors[:100])
    return updates



def get_operation_delete_blockers(conn: Any, operation_id: int) -> Dict[str, int]:
    """Count durable records that must be preserved before deleting an operation.

    Both tables use ON DELETE CASCADE in the current schema. A non-zero count
    therefore blocks deletion to prevent silent loss of execution history or
    AI training records.
    """
    if isinstance(operation_id, bool) or not isinstance(operation_id, int) or operation_id <= 0:
        raise ValueError("operation_id must be a positive integer")

    cursor = conn.cursor()
    existing_tables = {
        row[0]
        for row in cursor.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name IN ('operation_history', 'ai_training_data')"
        ).fetchall()
    }
    blockers: Dict[str, int] = {}
    for table in ("operation_history", "ai_training_data"):
        if table not in existing_tables:
            continue
        count = cursor.execute(
            f"SELECT COUNT(*) FROM {table} WHERE operation_id = ?",
            (operation_id,),
        ).fetchone()[0]
        if count:
            blockers[table] = int(count)
    return blockers


def validate_operation_write(
    operation: Mapping[str, Any],
    existing_operations: Sequence[Mapping[str, Any]],
    brigade_ids: Iterable[int],
    *,
    exclude_operation_id: int | None = None,
    validate_post: bool = True,
) -> None:
    """Validate the target operation and the resulting dependency graph."""
    errors: List[str] = []
    valid_brigade_ids = set(brigade_ids)

    number = operation.get("op_number")
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        errors.append("Номер операции должен быть положительным целым числом")

    name = operation.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append("Не задано наименование операции")

    post = operation.get("post")
    if validate_post and post is not None and (
        isinstance(post, bool) or not isinstance(post, int) or not 1 <= post <= 6
    ):
        errors.append("Пост должен быть целым числом от 1 до 6")

    brigade_id = operation.get("brigade_id")
    if brigade_id is not None and (
        isinstance(brigade_id, bool)
        or not isinstance(brigade_id, int)
        or brigade_id not in valid_brigade_ids
    ):
        errors.append("Указанная бригада не существует")

    people_count = operation.get("people_count", 1)
    if (
        isinstance(people_count, bool)
        or not isinstance(people_count, int)
        or not 1 <= people_count <= 20
    ):
        errors.append("Количество работников должно быть целым числом от 1 до 20")

    for field in ("labor_hours", "duration", "time_reserve"):
        value = operation.get(field, 0)
        if isinstance(value, bool):
            errors.append(f"{field}: требуется конечное неотрицательное число")
            continue
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            errors.append(f"{field}: требуется конечное неотрицательное число")
            continue
        if not math.isfinite(numeric) or numeric < 0:
            errors.append(f"{field}: требуется конечное неотрицательное число")

    allowed_statuses = {"pending", "in_progress", "completed", "blocked"}
    status = operation.get("status", "pending")
    if not isinstance(status, str) or status not in allowed_statuses:
        errors.append("Недопустимый статус операции")

    allowed_priorities = {"low", "medium", "high", "critical"}
    priority = operation.get("priority", "medium")
    if not isinstance(priority, str) or priority not in allowed_priorities:
        errors.append("Недопустимый приоритет операции")

    start_date = _valid_date(operation.get("start_date"), "Дата начала", errors)
    end_date = _valid_date(operation.get("end_date"), "Дата окончания", errors)
    actual_start = _valid_date(operation.get("actual_start"), "Фактическая дата начала", errors)
    actual_end = _valid_date(operation.get("actual_end"), "Фактическая дата окончания", errors)
    if start_date and end_date and end_date < start_date:
        errors.append("Дата окончания не может быть раньше даты начала")
    if actual_start and actual_end and actual_end < actual_start:
        errors.append("Фактическая дата окончания не может быть раньше фактической даты начала")

    # Build the resulting graph after replacing the current operation (if any).
    graph_operations: Dict[int, Mapping[str, Any]] = {}
    for existing in existing_operations:
        if exclude_operation_id is not None and existing.get("id") == exclude_operation_id:
            continue
        existing_number = existing.get("op_number")
        if isinstance(existing_number, int) and not isinstance(existing_number, bool):
            graph_operations[existing_number] = existing

    if isinstance(number, int) and not isinstance(number, bool) and number > 0:
        if number in graph_operations:
            errors.append(f"Операция с номером {number} уже существует")
        graph_operations[number] = operation

    graph = {node: set() for node in graph_operations}
    for node, item in graph_operations.items():
        previous = _parse_references(
            item.get("prev_ops", []), f"Операция {node}, предшественники", errors
        )
        following = _parse_references(
            item.get("next_ops", []), f"Операция {node}, последователи", errors
        )
        for reference in previous + following:
            if reference not in graph_operations:
                errors.append(f"Операция {node}: ссылка на отсутствующую операцию {reference}")
        for reference in previous:
            if reference in graph:
                graph[reference].add(node)
        for reference in following:
            if reference in graph:
                graph[node].add(reference)

    indegree = {node: 0 for node in graph}
    for successors in graph.values():
        for successor in successors:
            indegree[successor] += 1
    ready = deque(node for node, degree in indegree.items() if degree == 0)
    visited = 0
    while ready:
        node = ready.popleft()
        visited += 1
        for successor in graph[node]:
            indegree[successor] -= 1
            if indegree[successor] == 0:
                ready.append(successor)
    if visited != len(graph):
        errors.append("Граф зависимостей операций содержит цикл")

    if errors:
        raise OperationWriteValidationError(errors[:100])
