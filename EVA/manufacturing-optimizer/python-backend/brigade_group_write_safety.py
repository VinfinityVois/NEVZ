"""Validation helpers for brigade-group writes."""


class BrigadeGroupWriteValidationError(ValueError):
    """Raised when a brigade-group payload is invalid."""


_ALLOWED_FIELDS = {"name", "description"}


def validate_brigade_group_payload(data, *, creating=False):
    """Validate create/update payloads without accessing the database."""
    if not isinstance(data, dict):
        raise BrigadeGroupWriteValidationError("Ожидается объект с параметрами группы")

    unknown = set(data) - _ALLOWED_FIELDS
    if unknown:
        raise BrigadeGroupWriteValidationError(
            "Неизвестные поля: " + ", ".join(sorted(str(field) for field in unknown))
        )

    if not creating and not data:
        raise BrigadeGroupWriteValidationError("Не указаны поля для обновления группы")

    payload = {"description": ""} if creating else {}
    for field, value in data.items():
        if field == "name":
            if not isinstance(value, str) or not value.strip():
                raise BrigadeGroupWriteValidationError("Название группы не может быть пустым")
            value = value.strip()
            if len(value) > 120:
                raise BrigadeGroupWriteValidationError("Название группы не должно превышать 120 символов")
        elif field == "description":
            if value is None:
                value = ""
            if not isinstance(value, str):
                raise BrigadeGroupWriteValidationError("Описание группы должно быть строкой")
            if len(value) > 2000:
                raise BrigadeGroupWriteValidationError("Описание группы не должно превышать 2000 символов")
        payload[field] = value

    if creating and not payload.get("name"):
        raise BrigadeGroupWriteValidationError("Название группы обязательно")

    return payload
