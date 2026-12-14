"""Explicit working-time calendar primitives.

No default shifts, weekdays, holidays, or breaks are assumed. Callers must
supply concrete working intervals from an approved production calendar.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable


class ProductionCalendarError(ValueError):
    """Raised when a working calendar or requested duration is invalid."""


@dataclass(frozen=True, order=True)
class WorkingInterval:
    """A half-open working interval [start, end)."""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.start, datetime) or not isinstance(self.end, datetime):
            raise ProductionCalendarError("Границы рабочего интервала должны быть datetime")
        if (self.start.tzinfo is None) != (self.end.tzinfo is None):
            raise ProductionCalendarError("Начало и окончание интервала должны одинаково задавать часовой пояс")
        if self.end <= self.start:
            raise ProductionCalendarError("Окончание интервала должно быть позже начала")


class ProductionCalendar:
    """Calendar built only from explicitly supplied working intervals."""

    def __init__(self, intervals: Iterable[WorkingInterval]) -> None:
        supplied = list(intervals)
        if not supplied:
            raise ProductionCalendarError("Календарь не задан: необходимо передать рабочие интервалы")
        if not all(isinstance(item, WorkingInterval) for item in supplied):
            raise ProductionCalendarError("Календарь должен содержать только WorkingInterval")

        aware = supplied[0].start.tzinfo is not None
        if any((item.start.tzinfo is not None) != aware for item in supplied):
            raise ProductionCalendarError("Нельзя смешивать интервалы с часовым поясом и без него")
        ordered = sorted(supplied, key=lambda item: item.start)
        for previous, current in zip(ordered, ordered[1:]):
            if current.start < previous.end:
                raise ProductionCalendarError("Рабочие интервалы не должны пересекаться")
        self._intervals = tuple(ordered)

    @property
    def intervals(self) -> tuple[WorkingInterval, ...]:
        return self._intervals

    def next_working_start(self, moment: datetime) -> datetime:
        if not isinstance(moment, datetime):
            raise ProductionCalendarError("Момент должен иметь тип datetime")
        aware = moment.tzinfo is not None
        if any((item.start.tzinfo is not None) != aware for item in self._intervals):
            raise ProductionCalendarError("Момент и календарь должны одинаково задавать часовой пояс")
        for interval in self._intervals:
            if interval.start <= moment < interval.end:
                return moment
            if moment < interval.start:
                return interval.start
        raise ProductionCalendarError("После указанного момента в календаре нет рабочих интервалов")

    def add_working_time(self, start: datetime, duration: timedelta) -> datetime:
        if not isinstance(duration, timedelta) or duration <= timedelta(0):
            raise ProductionCalendarError("Рабочая длительность должна быть положительной")
        cursor = self.next_working_start(start)
        remaining = duration
        for interval in self._intervals:
            if interval.end <= cursor:
                continue
            segment_start = max(cursor, interval.start)
            available = interval.end - segment_start
            if remaining <= available:
                return segment_start + remaining
            remaining -= available
            cursor = interval.end
        raise ProductionCalendarError("Недостаточно заданных рабочих интервалов для завершения операции")

    def working_time_between(self, start: datetime, end: datetime) -> timedelta:
        if not isinstance(start, datetime) or not isinstance(end, datetime):
            raise ProductionCalendarError("Границы периода должны иметь тип datetime")
        if (start.tzinfo is None) != (end.tzinfo is None):
            raise ProductionCalendarError("Границы периода должны одинаково задавать часовой пояс")
        if end < start:
            raise ProductionCalendarError("Окончание периода раньше начала")
        aware = start.tzinfo is not None
        if (end.tzinfo is not None) != aware or any(
            (item.start.tzinfo is not None) != aware for item in self._intervals
        ):
            raise ProductionCalendarError("Границы периода и календарь должны одинаково задавать часовой пояс")
        total = timedelta(0)
        for interval in self._intervals:
            left, right = max(start, interval.start), min(end, interval.end)
            if right > left:
                total += right - left
        return total
