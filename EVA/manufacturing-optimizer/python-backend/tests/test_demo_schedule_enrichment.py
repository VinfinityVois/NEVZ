import json
import sqlite3
from datetime import date, datetime, timedelta

import pytest

from production.plan_store import (
    default_plan_path,
    load_latest_calendar_plan,
    save_calendar_plan,
)
from scripts.enrich_demo_database import BACKUP_SUFFIX, SHIFT_SLOTS, enrich_demo_database


BRIGADE_NAMES = [
    "Бригада тележечного оборудования",
    "Бригада механической сборки",
    "Бригада электрического монтажа",
    "Бригада пневматики",
    "Бригада ОТК",
    "Бригада отделочных работ",
]


def _make_demo_db(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE demo_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE brigades (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, current_load REAL DEFAULT 0
        );
        CREATE TABLE workers (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, brigade_id INTEGER,
            is_brigadier INTEGER DEFAULT 0
        );
        CREATE TABLE brigade_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT, brigade_id INTEGER, title TEXT,
            description TEXT, priority TEXT, status TEXT, task_type TEXT,
            assigned_worker_id INTEGER, due_date TEXT, estimated_hours REAL,
            actual_hours REAL
        );
        CREATE TABLE brigade_groups (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, description TEXT
        );
        CREATE TABLE brigade_group_members (
            group_id INTEGER, brigade_id INTEGER, PRIMARY KEY(group_id, brigade_id)
        );
        CREATE TABLE operations (
            op_number INTEGER PRIMARY KEY, post INTEGER, brigade_id INTEGER,
            people_count INTEGER, status TEXT, start_date TEXT, end_date TEXT,
            actual_start TEXT, actual_end TEXT, shift_id TEXT,
            assigned_workers TEXT, notes TEXT, name TEXT, prev_ops TEXT,
            next_ops TEXT, duration REAL, priority TEXT
        );
        CREATE TABLE brigade_schedule (
            id INTEGER PRIMARY KEY AUTOINCREMENT, brigade_id INTEGER, title TEXT,
            description TEXT, scheduled_date TEXT, due_date TEXT, priority TEXT,
            priority_order INTEGER, status TEXT, assigned_worker_id INTEGER,
            estimated_hours REAL, actual_hours REAL
        );
        """
    )
    reference_day = date.today()
    conn.executemany(
        "INSERT INTO demo_metadata(key, value) VALUES (?, ?)",
        [
            ("dataset_type", "synthetic_demo"),
            ("reference_day", reference_day.isoformat()),
        ],
    )
    for brigade_id, name in enumerate(BRIGADE_NAMES, start=1):
        conn.execute(
            "INSERT INTO brigades(id, name, current_load) VALUES (?, ?, 0)",
            (brigade_id, name),
        )
        for worker_index in range(4):
            worker_id = (brigade_id - 1) * 4 + worker_index + 1
            conn.execute(
                "INSERT INTO workers(id, name, brigade_id, is_brigadier) VALUES (?, ?, ?, ?)",
                (worker_id, f"Сотрудник {worker_id}", brigade_id, 1 if worker_index == 0 else 0),
            )

    operation_number = 1
    for day_offset in range(7):
        work_day = reference_day + timedelta(days=day_offset)
        for shift_id, start_clock, _end_clock in SHIFT_SLOTS:
            start_dt = datetime.combine(work_day, datetime.min.time()) + timedelta(
                hours=int(start_clock[:2]), minutes=int(start_clock[3:])
            )
            end_dt = start_dt + timedelta(hours=3)
            for post in range(1, 7):
                conn.execute(
                    """INSERT INTO operations(
                        op_number, post, brigade_id, people_count, status, start_date,
                        end_date, actual_start, actual_end, shift_id, assigned_workers,
                        notes, name, prev_ops, next_ops, duration, priority
                    ) VALUES (?, ?, ?, 2, 'pending', ?, ?, NULL, NULL, ?, '[]',
                              'synthetic demo', ?, '[]', '[]', 3.0, 'high')""",
                    (
                        operation_number, post, post, start_dt.isoformat(timespec="seconds"),
                        end_dt.isoformat(timespec="seconds"), shift_id,
                        f"Операция {operation_number}",
                    ),
                )
                operation_number += 1
    conn.commit()
    conn.close()
    return reference_day


def test_demo_enrichment_creates_balanced_schedule_groups_and_states(tmp_path, monkeypatch):
    db_path = tmp_path / "demo" / "manufacturing_demo.db"
    _make_demo_db(db_path)
    calendar_path = db_path.with_name("production_calendar.json")
    plant_profile = {
        "timezone": "Europe/Moscow",
        "shifts_by_weekday": {"0": [{"id": "S1", "name": "Custom", "start": "08:00", "end": "12:00", "breaks": []}]},
        "exceptions": {},
    }
    original_profile = {**plant_profile, "custom_owner_note": "keep-this-profile"}
    calendar_path.write_text(json.dumps({
        "plant_calendar": plant_profile,
        "post_calendars": {},
        "brigade_calendars": {str(index): original_profile for index in range(1, 7)},
        "equipment_calendars": {},
        "maintenance": [],
        "planning_horizon_days": 90,
        "allow_brigade_reassignment": True,
    }, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("NEVZ_CALENDAR_CONFIG_PATH", str(calendar_path))

    result = enrich_demo_database(db_path)

    assert result["status"] == "updated"
    assert result["operations"] == 252
    assert result["in_progress"] == 16
    assert result["blocked"] == 8
    assert result["schedule"] == 7 * 6 * 6
    assert result["groups"] == 3
    assert result["brigades"] == 12
    assert result["workers"] == 48
    assert result["brigade_tasks_created"] == 12
    assert result["calendar_profiles_added"] == 6
    assert result["calendar_plan"] == "created"
    assert result["calendar_plan_tasks"] == 252
    assert (tmp_path / "demo" / ("manufacturing_demo.db" + BACKUP_SUFFIX)).is_file()

    plan_path = tmp_path / "demo" / "production_schedule_plans.json"
    snapshot = load_latest_calendar_plan(plan_path)
    assert snapshot is not None
    plan = snapshot["plan"]
    assert plan["calendar_aware"] is True
    assert plan["calendar_timezone"] == "Europe/Moscow"
    assert len(plan["tasks"]) == 252
    assert len({task["op_number"] for task in plan["tasks"]}) == 252
    assert len(plan["brigades"]) == 12
    assert len(plan["workers"]) == 48
    assert sum(task["status"] == "in_progress" for task in plan["tasks"]) == 16
    assert sum(task["status"] == "blocked" for task in plan["tasks"]) == 8
    assert len({task["assigned_worker_id"] for task in plan["tasks"] if task["assigned_worker_id"] is not None}) == 48

    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM brigade_groups").fetchone()[0] == 3
    assert conn.execute("SELECT COUNT(*) FROM brigade_group_members").fetchone()[0] == 12
    assert conn.execute("SELECT COUNT(*) FROM brigades").fetchone()[0] == 12
    assert conn.execute("SELECT COUNT(*) FROM workers").fetchone()[0] == 48
    assert conn.execute("SELECT COUNT(*) FROM brigade_tasks").fetchone()[0] == 12
    assert conn.execute(
        "SELECT COUNT(*) FROM brigade_schedule WHERE assigned_worker_id IS NOT NULL"
    ).fetchone()[0] == 244
    assert conn.execute(
        "SELECT COUNT(DISTINCT assigned_worker_id) FROM brigade_schedule"
    ).fetchone()[0] == 48
    assert conn.execute(
        "SELECT MIN(current_load), MAX(current_load) FROM brigades"
    ).fetchone() == (37.5, 37.5)
    conn.close()

    saved_calendar = json.loads(calendar_path.read_text(encoding="utf-8"))
    assert saved_calendar["brigade_calendars"]["1"]["custom_owner_note"] == "keep-this-profile"
    assert saved_calendar["brigade_calendars"]["12"] == plant_profile
    assert set(saved_calendar["post_calendars"]) == {str(index) for index in range(1, 7)}
    assert saved_calendar["plant_calendar"] == plant_profile

    first_snapshot_id = snapshot["id"]
    again = enrich_demo_database(db_path)
    assert again["status"] == "already_current"
    assert again["schedule"] == 252
    assert again["brigades"] == 12
    assert again["workers"] == 48
    assert again["calendar_plan"] == "preserved"
    assert load_latest_calendar_plan(plan_path)["id"] == first_snapshot_id

    # A missing sidecar is restored on the next launch without reseeding SQLite.
    plan_path.unlink()
    repaired = enrich_demo_database(db_path)
    assert repaired["status"] == "already_current"
    assert repaired["calendar_plan"] == "created"
    assert repaired["calendar_plan_tasks"] == 252
    assert len(load_latest_calendar_plan(plan_path)["plan"]["tasks"]) == 252



def test_demo_enrichment_preserves_a_manual_calendar_plan_snapshot(tmp_path):
    db_path = tmp_path / "demo" / "manufacturing_demo.db"
    _make_demo_db(db_path)
    plan_path = default_plan_path(str(db_path))
    manual_plan = {
        "calendar_aware": True,
        "start": "2026-12-24T08:00:00+03:00",
        "end": "2026-12-24T09:00:00+03:00",
        "tasks": [{"id": "MANUAL-PLAN-ENTRY", "duration_hours": 1.0}],
    }
    saved = save_calendar_plan(plan_path, manual_plan, {"source": "administrator-manual"})

    result = enrich_demo_database(db_path)

    calendar_path = db_path.with_name("production_calendar.json")
    restored_calendar = json.loads(calendar_path.read_text(encoding="utf-8"))
    assert set(restored_calendar["post_calendars"]) == {str(index) for index in range(1, 7)}
    assert set(restored_calendar["brigade_calendars"]) == {str(index) for index in range(1, 13)}
    assert restored_calendar["allow_brigade_reassignment"] is True

    latest = load_latest_calendar_plan(plan_path)
    assert latest["id"] == saved["id"]
    assert latest["metadata"]["source"] == "administrator-manual"
    assert latest["plan"]["tasks"][0]["id"] == "MANUAL-PLAN-ENTRY"
    assert result["calendar_plan"] == "preserved"


def test_demo_enrichment_rebuilds_an_automatically_saved_stale_ai_plan(tmp_path):
    db_path = tmp_path / "demo" / "manufacturing_demo.db"
    _make_demo_db(db_path)
    plan_path = default_plan_path(str(db_path))
    stale_plan = {
        "calendar_aware": True,
        "tasks": [{"id": "T-OLD", "duration_hours": 1.0}],
        "synthetic_demo": False,
    }
    save_calendar_plan(
        plan_path,
        stale_plan,
        {"source": "ai-optimization", "automatically_saved": True},
    )

    result = enrich_demo_database(db_path)

    latest = load_latest_calendar_plan(plan_path)
    assert result["calendar_plan"] == "created"
    assert result["calendar_plan_tasks"] == 252
    assert latest["metadata"]["schedule_seed_version"] == "2026-12-demo-schedule-v3"
    assert latest["metadata"]["synthetic_demo"] is True
    assert len(latest["plan"]["tasks"]) == 252


def test_demo_enrichment_refuses_non_demo_paths(tmp_path):
    with pytest.raises(ValueError, match="только data/demo"):
        enrich_demo_database(tmp_path / "production" / "manufacturing.db")
