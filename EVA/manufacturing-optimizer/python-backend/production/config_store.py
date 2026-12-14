"""Atomic JSON persistence for administrator-owned production calendar profiles.

Calendar configuration is stored beside the existing manufacturing database
(or at NEVZ_CALENDAR_CONFIG_PATH). This deliberately avoids SQLite migrations.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

MAX_CONFIG_BYTES = 1024 * 1024
_LOCK = threading.RLock()


class CalendarConfigStoreError(ValueError):
    """Calendar configuration cannot be read or safely persisted."""


def default_config_path(database_path: str) -> Path:
    override = os.environ.get("NEVZ_CALENDAR_CONFIG_PATH")
    path = Path(override).expanduser() if override else Path(database_path).expanduser().resolve().with_name(
        "production_calendar.json"
    )
    return path.resolve()


def load_calendar_config(path: str | Path) -> dict[str, Any] | None:
    target = Path(path)
    with _LOCK:
        if not target.exists():
            return None
        try:
            size = target.stat().st_size
            if size > MAX_CONFIG_BYTES:
                raise CalendarConfigStoreError("Файл календаря превышает допустимый размер")
            raw = target.read_text(encoding="utf-8")
            data = json.loads(raw)
        except CalendarConfigStoreError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise CalendarConfigStoreError("Не удалось прочитать конфигурацию календаря") from exc
        if not isinstance(data, dict):
            raise CalendarConfigStoreError("Корень конфигурации календаря должен быть объектом")
        return data


def save_calendar_config(path: str | Path, data: dict[str, Any]) -> None:
    if not isinstance(data, dict):
        raise CalendarConfigStoreError("Конфигурация календаря должна быть объектом")
    try:
        payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise CalendarConfigStoreError("Конфигурация календаря содержит неподдерживаемые значения") from exc
    encoded = payload.encode("utf-8")
    if len(encoded) > MAX_CONFIG_BYTES:
        raise CalendarConfigStoreError("Конфигурация календаря превышает 1 МиБ")

    target = Path(path)
    parent = target.parent
    with _LOCK:
        try:
            parent.mkdir(parents=True, exist_ok=True)
            handle = tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                prefix=f".{target.name}.",
                suffix=".tmp",
                dir=str(parent),
                delete=False,
            )
            temp_path = Path(handle.name)
            try:
                with handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_path, target)
            finally:
                if temp_path.exists():
                    temp_path.unlink()
        except OSError as exc:
            raise CalendarConfigStoreError("Не удалось атомарно сохранить конфигурацию календаря") from exc
