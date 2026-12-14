"""Validation and atomic persistence for administrator operation imports.

This module deliberately has no dependency on the application's canonical database.
Callers supply the active SQLite connection and the current operation/brigade data.
"""
from __future__ import annotations

import json
import math
from collections import deque
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple


class OperationImportValidationError(ValueError):
    """Raised when an import batch would create inconsistent operation data."""

    def __init__(self, errors: Sequence[str]):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def _references(value: Any, label: str, errors: List[str]) -> List[int]:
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
    result: List[int] = []
    seen = set()
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
            errors.append(f"{label}: номер связанной операции должен быть положительным целым числом")
            continue
        if item in seen:
            errors.append(f"{label}: повторяется ссылка на операцию {item}")
            continue
        seen.add(item)
        result.append(item)
    return result


def validate_import_batch(
    operations: Sequence[Mapping[str, Any]],
    existing_operations: Mapping[int, Mapping[str, Any]],
    brigade_ids: Iterable[int],
) -> None:
    """Validate identifiers, references, numeric values and dependency cycles."""
    errors: List[str] = []
    valid_brigade_ids = set(brigade_ids)
    batch: Dict[int, Mapping[str, Any]] = {}

    for index, operation in enumerate(operations, start=1):
        number = operation.get("op_number")
        if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
            errors.append(f"Строка импорта {index}: номер операции должен быть положительным целым числом")
            continue
        if number in batch:
            errors.append(f"Операция {number}: дубликат номера внутри файла")
        batch[number] = operation

        name = operation.get("name")
        if not isinstance(name, str) or not name.strip():
            errors.append(f"Операция {number}: не задано наименование")

        post = operation.get("post")
        if post is not None and (
            isinstance(post, bool) or not isinstance(post, int) or not 1 <= post <= 6
        ):
            errors.append(f"Операция {number}: пост должен быть целым числом от 1 до 6")

        brigade_id = operation.get("brigade_id")
        if brigade_id is not None and (
            isinstance(brigade_id, bool)
            or not isinstance(brigade_id, int)
            or brigade_id not in valid_brigade_ids
        ):
            errors.append(f"Операция {number}: указанная бригада не существует")

        people = operation.get("people_count", 1)
        if isinstance(people, bool) or not isinstance(people, int) or people < 1:
            errors.append(f"Операция {number}: количество работников должно быть положительным целым числом")

        for field in ("labor_hours", "duration", "time_reserve"):
            value = operation.get(field, 0)
            if isinstance(value, bool):
                errors.append(f"Операция {number}: поле {field} должно быть конечным неотрицательным числом")
                continue
            try:
                numeric = float(value)
            except (TypeError, ValueError):
                errors.append(f"Операция {number}: поле {field} должно быть конечным неотрицательным числом")
                continue
            if not math.isfinite(numeric) or numeric < 0:
                errors.append(f"Операция {number}: поле {field} должно быть конечным неотрицательным числом")

    all_numbers = set(existing_operations) | set(batch)
    graph: Dict[int, set] = {number: set() for number in all_numbers}

    merged: Dict[int, Mapping[str, Any]] = dict(existing_operations)
    merged.update(batch)

    for number, operation in merged.items():
        prev = _references(operation.get("prev_ops", []), f"Операция {number}, предшественники", errors)
        nxt = _references(operation.get("next_ops", []), f"Операция {number}, последователи", errors)
        for ref in prev + nxt:
            if ref not in all_numbers:
                errors.append(f"Операция {number}: ссылка на отсутствующую операцию {ref}")
        for ref in prev:
            if ref in graph:
                graph[ref].add(number)
        for ref in nxt:
            if ref in graph:
                graph[number].add(ref)

    # Kahn's algorithm avoids recursion limits on large imported plans.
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
        errors.append("Граф зависимостей содержит цикл")

    if errors:
        # Keep the response useful without allowing an enormous error payload.
        raise OperationImportValidationError(errors[:100])


def persist_operations_atomically(conn, operations: Sequence[Mapping[str, Any]]) -> Tuple[int, int]:
    """Insert/update the complete batch in one SQLite transaction or roll it all back."""
    imported = 0
    updated = 0
    try:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        existing_numbers = {
            row[0] for row in cursor.execute("SELECT op_number FROM operations").fetchall()
        }
        for operation in operations:
            number = operation["op_number"]
            values = (
                operation.get("post"),
                json.dumps(operation.get("prev_ops", []), ensure_ascii=False),
                json.dumps(operation.get("next_ops", []), ensure_ascii=False),
                operation["name"],
                operation.get("drawing", ""),
                float(operation.get("labor_hours", 0)),
                operation.get("people_count", 1),
                float(operation.get("duration", 0)),
                operation.get("brigade_id"),
                operation.get("location", ""),
                float(operation.get("time_reserve", 0)),
                operation.get("status", "pending"),
                operation.get("priority", "medium"),
            )
            if number in existing_numbers:
                cursor.execute(
                    """UPDATE operations
                       SET post=?, prev_ops=?, next_ops=?, name=?, drawing=?,
                           labor_hours=?, people_count=?, duration=?, brigade_id=?,
                           location=?, time_reserve=?, status=?, priority=?,
                           updated_at=CURRENT_TIMESTAMP
                       WHERE op_number=?""",
                    values + (number,),
                )
                updated += 1
            else:
                cursor.execute(
                    """INSERT INTO operations
                       (post, op_number, prev_ops, next_ops, name, drawing, labor_hours,
                        people_count, duration, brigade_id, location, time_reserve, status, priority)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (values[0], number) + values[1:],
                )
                existing_numbers.add(number)
                imported += 1
        conn.commit()
        return imported, updated
    except Exception:
        conn.rollback()
        raise
