"""Configurable weekly and exception-based production shift calendars.

The module contains no database or application imports. Schedules are explicit:
an empty weekday means no planned work, never an inferred default shift.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ShiftCalendarError(ValueError):
    """Invalid shift template or calendar definition."""


def _parse_clock(value: str) -> time:
    if not isinstance(value, str):
        raise ShiftCalendarError("Время смены должно быть строкой HH:MM")
    try:
        parsed = time.fromisoformat(value)
    except ValueError as exc:
        raise ShiftCalendarError(f"Некорректное время {value!r}; ожидается HH:MM") from exc
    if parsed.second or parsed.microsecond or parsed.tzinfo:
        raise ShiftCalendarError("Время смены задаётся в формате HH:MM без часового пояса")
    return parsed


@dataclass(frozen=True)
class ShiftBreak:
    """Break offsets, in minutes from the shift start."""
    start_minute: int
    end_minute: int

    def __post_init__(self) -> None:
        if isinstance(self.start_minute, bool) or isinstance(self.end_minute, bool):
            raise ShiftCalendarError("Границы перерыва должны быть целыми минутами")
        if not isinstance(self.start_minute, int) or not isinstance(self.end_minute, int):
            raise ShiftCalendarError("Границы перерыва должны быть целыми минутами")
        if self.start_minute < 0 or self.end_minute <= self.start_minute:
            raise ShiftCalendarError("Перерыв должен иметь положительную длительность")


@dataclass(frozen=True)
class ShiftTemplate:
    id: str
    name: str
    start: str
    end: str
    breaks: tuple[ShiftBreak, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ShiftCalendarError("У смены должен быть непустой ID")
        if not isinstance(self.name, str) or not self.name.strip():
            raise ShiftCalendarError("У смены должно быть название")
        start = _parse_clock(self.start)
        end = _parse_clock(self.end)
        start_min = start.hour * 60 + start.minute
        end_min = end.hour * 60 + end.minute
        duration = (end_min - start_min) % 1440
        if duration == 0:
            raise ShiftCalendarError("Смена не может длиться 0 или 24 часа; задайте несколько смен")
        if duration > 24 * 60:
            raise ShiftCalendarError("Длительность смены не может превышать 24 часа")
        normalized = tuple(sorted(self.breaks, key=lambda item: item.start_minute))
        previous_end = 0
        for item in normalized:
            if not isinstance(item, ShiftBreak):
                raise ShiftCalendarError("Перерывы должны быть объектами ShiftBreak")
            if item.end_minute > duration:
                raise ShiftCalendarError("Перерыв выходит за пределы смены")
            if item.start_minute < previous_end:
                raise ShiftCalendarError("Перерывы смены не должны пересекаться")
            previous_end = item.end_minute
        object.__setattr__(self, "breaks", normalized)

    @property
    def duration_minutes(self) -> int:
        start = _parse_clock(self.start)
        end = _parse_clock(self.end)
        return ((end.hour * 60 + end.minute) - (start.hour * 60 + start.minute)) % 1440

    def window_for(self, shift_date: date, tzinfo=None) -> tuple[datetime, datetime]:
        start_clock = _parse_clock(self.start)
        start = datetime.combine(shift_date, start_clock, tzinfo=tzinfo)
        return start, start + timedelta(minutes=self.duration_minutes)

    def intervals_for(self, shift_date: date, tzinfo=None) -> list[tuple[datetime, datetime]]:
        start, finish = self.window_for(shift_date, tzinfo)
        segments: list[tuple[datetime, datetime]] = []
        cursor = start
        for pause in self.breaks:
            pause_start = start + timedelta(minutes=pause.start_minute)
            pause_end = start + timedelta(minutes=pause.end_minute)
            if pause_start > cursor:
                segments.append((cursor, pause_start))
            cursor = pause_end
        if cursor < finish:
            segments.append((cursor, finish))
        return segments


@dataclass(frozen=True)
class CalendarException:
    """A date override. shifts=None means explicitly closed."""
    shifts: tuple[ShiftTemplate, ...] | None

    def __post_init__(self) -> None:
        if self.shifts is not None and not all(isinstance(x, ShiftTemplate) for x in self.shifts):
            raise ShiftCalendarError("Исключение календаря содержит некорректную смену")


class WeeklyShiftCalendar:
    """Seven-day weekly template with date overrides and explicit closures."""

    def __init__(
        self,
        shifts_by_weekday: Mapping[int, Iterable[ShiftTemplate]],
        exceptions: Mapping[date, CalendarException] | None = None,
        timezone_name: str | None = None,
    ) -> None:
        if not isinstance(shifts_by_weekday, Mapping):
            raise ShiftCalendarError("График должен быть словарём день недели → смены")
        normalized: dict[int, tuple[ShiftTemplate, ...]] = {}
        for weekday, shifts in shifts_by_weekday.items():
            if isinstance(weekday, bool) or not isinstance(weekday, int) or weekday not in range(7):
                raise ShiftCalendarError("День недели должен быть числом от 0 (понедельник) до 6 (воскресенье)")
            items = tuple(shifts)
            if not all(isinstance(item, ShiftTemplate) for item in items):
                raise ShiftCalendarError("График содержит некорректный шаблон смены")
            ids = [item.id for item in items]
            if len(ids) != len(set(ids)):
                raise ShiftCalendarError(f"В дне недели {weekday} повторяется ID смены")
            normalized[weekday] = items
        self._weekly = normalized
        self._exceptions = dict(exceptions or {})
        self.timezone_name = timezone_name
        self._tzinfo = None
        if timezone_name:
            try:
                self._tzinfo = ZoneInfo(timezone_name)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                # Windows installations may not ship the IANA database.
                # Moscow has been UTC+03:00 year-round; retain that exact plant zone.
                if timezone_name == "Europe/Moscow":
                    self._tzinfo = timezone(timedelta(hours=3), "Europe/Moscow")
                else:
                    raise ShiftCalendarError(f"Неизвестный часовой пояс: {timezone_name}") from exc
        for day, override in self._exceptions.items():
            if not isinstance(day, date) or not isinstance(override, CalendarException):
                raise ShiftCalendarError("Исключения должны иметь формат date → CalendarException")

    @property
    def shifts_by_weekday(self) -> dict[int, tuple[ShiftTemplate, ...]]:
        return dict(self._weekly)

    @property
    def exceptions(self) -> dict[date, CalendarException]:
        return dict(self._exceptions)

    def shift_windows(
        self, start_date: date, end_date: date
    ) -> list[tuple[date, str, str, datetime, datetime]]:
        """Return full shift windows (including break periods) for shift-level analytics."""
        if end_date < start_date:
            raise ShiftCalendarError("Конец периода календаря раньше начала")
        result = []
        day = start_date
        while day <= end_date:
            override = self._exceptions.get(day)
            shifts = (override.shifts or ()) if override is not None else self._weekly.get(day.weekday(), ())
            for shift in shifts:
                start, end = shift.window_for(day, self._tzinfo)
                result.append((day, shift.id, shift.name, start, end))
            day += timedelta(days=1)
        result.sort(key=lambda item: item[3])
        for previous, current in zip(result, result[1:]):
            if current[3] < previous[4]:
                raise ShiftCalendarError(
                    f"Смены пересекаются: {previous[3].isoformat()}–{previous[4].isoformat()} "
                    f"и {current[3].isoformat()}–{current[4].isoformat()}"
                )
        return result

    def intervals(self, start_date: date, end_date: date) -> list[tuple[datetime, datetime]]:
        if not isinstance(start_date, date) or not isinstance(end_date, date):
            raise ShiftCalendarError("Период календаря должен задаваться датами")
        if end_date < start_date:
            raise ShiftCalendarError("Конец периода календаря раньше начала")
        result: list[tuple[datetime, datetime]] = []
        day = start_date
        while day <= end_date:
            override = self._exceptions.get(day)
            if override is not None:
                shifts = override.shifts or ()
            else:
                shifts = self._weekly.get(day.weekday(), ())
            for shift in shifts:
                result.extend(shift.intervals_for(day, self._tzinfo))
            day += timedelta(days=1)
        result.sort(key=lambda item: item[0])
        for previous, current in zip(result, result[1:]):
            if current[0] < previous[1]:
                raise ShiftCalendarError(
                    f"Смены пересекаются: {previous[0].isoformat()}–{previous[1].isoformat()} "
                    f"и {current[0].isoformat()}–{current[1].isoformat()}"
                )
        return result

    def to_dict(self) -> dict:
        def serialize_shift(shift: ShiftTemplate) -> dict:
            return {
                "id": shift.id,
                "name": shift.name,
                "start": shift.start,
                "end": shift.end,
                "breaks": [
                    {"start_minute": item.start_minute, "end_minute": item.end_minute}
                    for item in shift.breaks
                ],
            }
        return {
            "shifts_by_weekday": {
                str(day): [serialize_shift(item) for item in shifts]
                for day, shifts in sorted(self._weekly.items())
            },
            "timezone": self.timezone_name,
            "exceptions": {
                day.isoformat(): None if override.shifts is None else [
                    serialize_shift(item) for item in override.shifts
                ]
                for day, override in sorted(self._exceptions.items())
            },
        }
