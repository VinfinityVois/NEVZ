"""Brigade membership capacity checks for transactional writes."""
from __future__ import annotations

from typing import Any, Optional


class BrigadeCapacityError(ValueError):
    def __init__(self, brigade_id: int, current: int, capacity: int):
        self.brigade_id = brigade_id
        self.current = current
        self.capacity = capacity
        super().__init__(
            f"Бригада {brigade_id} заполнена: {current} из {capacity} сотрудников"
        )


def ensure_brigade_has_capacity(
    cursor: Any,
    brigade_id: int,
    *,
    excluding_worker_id: Optional[int] = None,
) -> None:
    """Raise when adding a worker would exceed the brigade's configured headcount."""
    brigade = cursor.execute(
        "SELECT max_capacity FROM brigades WHERE id = ?", (brigade_id,)
    ).fetchone()
    if not brigade:
        raise LookupError(f"Бригада {brigade_id} не найдена")

    if excluding_worker_id is None:
        row = cursor.execute(
            "SELECT COUNT(*) FROM workers WHERE brigade_id = ?", (brigade_id,)
        ).fetchone()
    else:
        row = cursor.execute(
            "SELECT COUNT(*) FROM workers WHERE brigade_id = ? AND id != ?",
            (brigade_id, excluding_worker_id),
        ).fetchone()

    current = int(row[0] or 0)
    capacity = int(brigade[0] or 0)
    if current >= capacity:
        raise BrigadeCapacityError(brigade_id, current, capacity)


def ensure_capacity_not_below_occupancy(
    cursor: Any,
    brigade_id: int,
    new_capacity: int,
) -> None:
    """Prevent reducing the configured headcount below current membership."""
    row = cursor.execute(
        "SELECT COUNT(*) FROM workers WHERE brigade_id = ?", (brigade_id,)
    ).fetchone()
    current = int(row[0] or 0)
    if new_capacity < current:
        raise BrigadeCapacityError(brigade_id, current, new_capacity)
