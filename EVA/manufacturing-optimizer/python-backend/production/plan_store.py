"""Versioned, atomic JSON snapshots for calendar-aware production plans.

Snapshots are kept outside SQLite so preview/saving a plan never mutates
operation records or requires a database migration.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

# План на несколько тысяч операций вместе с аналитикой занимает 5 МиБ и более.
MAX_PLAN_BYTES = 12 * 1024 * 1024
MAX_STORE_BYTES = 25 * 1024 * 1024
MAX_SNAPSHOTS = 20
_LOCK = threading.RLock()


class CalendarPlanStoreError(ValueError):
    """A saved production-plan snapshot is invalid or cannot be persisted."""


def default_plan_path(database_path: str) -> Path:
    override = os.environ.get("NEVZ_CALENDAR_PLAN_PATH")
    path = Path(override).expanduser() if override else Path(database_path).expanduser().resolve().with_name(
        "production_schedule_plans.json"
    )
    return path.resolve()


def _read_store(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"version": 1, "snapshots": []}
    try:
        if path.stat().st_size > MAX_STORE_BYTES:
            raise CalendarPlanStoreError("Архив планов превышает допустимый размер")
        data = json.loads(path.read_text(encoding="utf-8"))
    except CalendarPlanStoreError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CalendarPlanStoreError("Не удалось прочитать архив производственных планов") from exc
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("snapshots"), list):
        raise CalendarPlanStoreError("Формат архива производственных планов повреждён")
    return data


def _write_store(path: Path, data: dict[str, Any]) -> None:
    try:
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise CalendarPlanStoreError("План содержит неподдерживаемые значения") from exc
    encoded = payload.encode("utf-8")
    if len(encoded) > MAX_STORE_BYTES:
        raise CalendarPlanStoreError("Архив производственных планов превышает 25 МиБ")
    temp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n",
            prefix=f".{path.name}.", suffix=".tmp",
            dir=str(path.parent), delete=False,
        )
        temp_path = Path(handle.name)
        try:
            with handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, path)
        finally:
            if temp_path.exists():
                temp_path.unlink()
    except OSError as exc:
        raise CalendarPlanStoreError("Не удалось атомарно сохранить архив производственных планов") from exc


def save_calendar_plan(
    path: str | Path,
    plan: dict[str, Any],
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(plan, dict) or not isinstance(plan.get("tasks"), list):
        raise CalendarPlanStoreError("Сохраняемый план должен содержать массив tasks")
    if metadata is not None and not isinstance(metadata, dict):
        raise CalendarPlanStoreError("metadata должна быть объектом")
    target = Path(path)
    with _LOCK:
        store = _read_store(target)
        snapshot = {
            "id": uuid4().hex,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "metadata": metadata if metadata is not None else {},
            "plan": plan,
        }
        try:
            encoded_snapshot = json.dumps(snapshot, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise CalendarPlanStoreError("План содержит неподдерживаемые значения") from exc
        if len(encoded_snapshot) > MAX_PLAN_BYTES:
            raise CalendarPlanStoreError("Один снимок плана превышает 5 МиБ")
        snapshots = [*store["snapshots"], snapshot][-MAX_SNAPSHOTS:]
        while snapshots:
            encoded = json.dumps(
                {"version": 1, "snapshots": snapshots},
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
            if len(encoded) <= MAX_STORE_BYTES:
                break
            snapshots.pop(0)
        if not snapshots:
            raise CalendarPlanStoreError("Не удалось разместить снимок в архиве планов")
        _write_store(target, {"version": 1, "snapshots": snapshots})
        return snapshot


def load_latest_calendar_plan(path: str | Path) -> dict[str, Any] | None:
    with _LOCK:
        store = _read_store(Path(path))
        return store["snapshots"][-1] if store["snapshots"] else None


def list_calendar_plan_snapshots(path: str | Path) -> list[dict[str, Any]]:
    with _LOCK:
        store = _read_store(Path(path))
        return [
            {
                "id": item.get("id"),
                "created_at": item.get("created_at"),
                "metadata": item.get("metadata") or {},
                "task_count": len((item.get("plan") or {}).get("tasks") or []),
                "start": (item.get("plan") or {}).get("start"),
                "end": (item.get("plan") or {}).get("end"),
            }
            for item in reversed(store["snapshots"])
        ]


def get_calendar_plan_snapshot(path: str | Path, snapshot_id: str) -> dict[str, Any] | None:
    with _LOCK:
        store = _read_store(Path(path))
        return next(
            (item for item in store["snapshots"] if item.get("id") == snapshot_id),
            None,
        )
