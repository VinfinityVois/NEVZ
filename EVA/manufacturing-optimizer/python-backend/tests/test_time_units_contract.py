import sqlite3

import pytest

import db_adapter
from ai.scheduler import build_optimization_comparison
from ai.training_data_pipeline import planned_duration_days
from production.time_units import (
    HOURS_PER_WORKDAY,
    hours_to_workdays,
    operation_duration_hours,
    workdays_to_hours,
)


def test_hours_and_workday_equivalents_round_trip():
    assert HOURS_PER_WORKDAY == 8.0
    assert hours_to_workdays(8) == 1
    assert hours_to_workdays(4) == 0.5
    assert workdays_to_hours(1.25) == 10


def test_time_conversion_rejects_invalid_values():
    for value in (float("nan"), float("inf"), -1):
        with pytest.raises(ValueError):
            hours_to_workdays(value)
    with pytest.raises(ValueError):
        hours_to_workdays(4, 0)


def test_operation_duration_prefers_legacy_hours_then_labor_fallback():
    assert operation_duration_hours(legacy_duration=6, labor_hours=24, people_count=4) == 6
    assert operation_duration_hours(legacy_duration=0, labor_hours=24, people_count=4) == 6
    assert operation_duration_hours(legacy_duration=0, labor_hours=0, people_count=4) == 0


def test_training_pipeline_converts_legacy_duration_hours_to_workdays():
    assert planned_duration_days({"duration": 8}) == 1
    assert planned_duration_days({"duration_hours": 4}) == 0.5
    assert planned_duration_days({"labor_hours": 16, "people_count": 2}) == 1
    assert planned_duration_days({"duration_days": 0.25, "duration": 24}) == 0.25


def _adapter_connection():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript(
        """
        CREATE TABLE operations (
            id INTEGER PRIMARY KEY,
            op_number INTEGER,
            name TEXT,
            prev_ops TEXT,
            next_ops TEXT,
            duration REAL,
            labor_hours REAL,
            people_count INTEGER,
            start_date TEXT,
            end_date TEXT,
            shift_id TEXT,
            demo_shift_id TEXT,
            priority TEXT,
            brigade_id INTEGER,
            status TEXT,
            post INTEGER
        );
        CREATE TABLE brigades (
            id INTEGER PRIMARY KEY,
            name TEXT,
            max_capacity REAL,
            efficiency_rating REAL
        );
        CREATE TABLE workers (id INTEGER PRIMARY KEY, brigade_id INTEGER);
        INSERT INTO brigades VALUES (1, 'Бригада 1', 10, 1.0);
        INSERT INTO workers VALUES (1, 1);
        INSERT INTO operations VALUES
          (1, 101, 'Операция 101', '[]', '[]', 8, 24, 3, NULL, NULL, NULL, NULL, 'medium', 1, 'pending', 1),
          (2, 102, 'Операция 102', '[]', '[]', 0, 8, 2, NULL, NULL, NULL, NULL, 'high', 1, 'pending', 1);
        """
    )
    return connection


def test_db_adapter_exposes_hours_and_eight_hour_workday_equivalent(monkeypatch):
    connection = _adapter_connection()
    monkeypatch.setattr(db_adapter, "get_db", lambda: connection)

    plan = db_adapter.build_ai_plan_from_db()
    by_id = {task["id"]: task for task in plan["tasks"]}

    assert by_id["T101"]["duration_hours"] == 8
    assert by_id["T101"]["duration_days"] == 1
    assert by_id["T102"]["duration_hours"] == 4
    assert by_id["T102"]["duration_days"] == 0.5
    assert plan["total_duration_hours"] == 12
    assert plan["total_duration_days"] == 1.5
    assert plan["duration_unit"] == "hours"


def test_db_adapter_historical_fallback_converts_actual_hours_to_workdays(monkeypatch):
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.executescript(
        """
        CREATE TABLE ai_training_data (
            id INTEGER PRIMARY KEY,
            duration REAL,
            labor_hours REAL,
            people_count INTEGER,
            actual_duration REAL,
            actual_delay_days REAL,
            time_reserve REAL,
            total_float REAL,
            is_critical INTEGER
        );
        INSERT INTO ai_training_data VALUES
          (1, 8, 24, 3, 12, NULL, 0.5, 0.5, 1),
          (2, 8, 24, 3, NULL, 0.25, 0.2, 0.2, 0);
        """
    )
    monkeypatch.setattr(db_adapter, "get_db", lambda: connection)

    historical = db_adapter.get_historical_for_ml()

    assert historical[0]["duration_hours"] == 8
    assert historical[0]["duration_days"] == 1
    assert historical[0]["actual_delay_days"] == 0.5
    assert historical[1]["actual_delay_days"] == 0.25


def test_resource_comparison_reports_working_hours_not_24_hour_calendar_hours():
    from datetime import datetime

    result = build_optimization_comparison(
        start=datetime.fromisoformat("2026-12-01T00:00:00"),
        project_end="2026-12-03T00:00:00",
        cpm_result={"project_duration_days": 2, "tasks": []},
        final_tasks=[{"id": "A", "ef": 1.5}],
        scheduled_tasks=[{"id": "A"}],
    )
    assert result["baseline_duration_hours"] == 16
    assert result["optimized_duration_hours"] == 12
    assert result["saved_duration_hours"] == 4
