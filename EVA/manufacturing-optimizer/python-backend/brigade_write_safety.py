"""Validation helpers for administrator brigade writes.

The module is intentionally independent from FastAPI and SQLite so its rules
can be tested without opening the application's operational database.
"""
import math


class BrigadeWriteValidationError(ValueError):
    """Raised when a brigade payload is invalid."""


_ALLOWED_FIELDS = {
    "name",
    "description",
    "max_capacity",
    "efficiency_rating",
    "importance",
}
_IMPORTANCE_VALUES = {"critical", "high", "medium", "low"}


def validate_brigade_payload(data, *, creating=False):
    """Validate and normalize a brigade create/update payload.

    current_load is deliberately not writable here: it is a calculated value
    maintained by the application, not an administrator-entered setting.
    """
    if not isinstance(data, dict):
        raise BrigadeWriteValidationError("Ожидается объект с параметрами бригады")

    unknown = set(data) - _ALLOWED_FIELDS
    if unknown:
        raise BrigadeWriteValidationError(
            "Неизвестные поля: " + ", ".join(sorted(str(field) for field in unknown))
        )

    if not creating and not data:
        raise BrigadeWriteValidationError("Не указаны поля для обновления")

    payload = {}
    if creating:
        payload = {
            "description": "",
            "max_capacity": 10,
            "efficiency_rating": 1.0,
            "importance": "medium",
        }

    for field, value in data.items():
        if field == "name":
            if not isinstance(value, str) or not value.strip():
                raise BrigadeWriteValidationError("Название бригады не может быть пустым")
            value = value.strip()
            if len(value) > 120:
                raise BrigadeWriteValidationError("Название бригады не должно превышать 120 символов")
        elif field == "description":
            if value is None:
                value = ""
            if not isinstance(value, str):
                raise BrigadeWriteValidationError("Описание бригады должно быть строкой")
            if len(value) > 2000:
                raise BrigadeWriteValidationError("Описание бригады не должно превышать 2000 символов")
        elif field == "max_capacity":
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 50:
                raise BrigadeWriteValidationError("Вместимость должна быть целым числом от 1 до 50")
        elif field == "efficiency_rating":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise BrigadeWriteValidationError("Эффективность должна быть числом от 0 до 2")
            if not math.isfinite(value) or not 0 <= value <= 2:
                raise BrigadeWriteValidationError("Эффективность должна быть конечным числом от 0 до 2")
            value = float(value)
        elif field == "importance":
            if not isinstance(value, str) or value not in _IMPORTANCE_VALUES:
                raise BrigadeWriteValidationError(
                    "Важность должна быть одной из: critical, high, medium, low"
                )
        payload[field] = value

    if creating and ("name" not in payload or not payload["name"]):
        raise BrigadeWriteValidationError("Название бригады обязательно")

    return payload
