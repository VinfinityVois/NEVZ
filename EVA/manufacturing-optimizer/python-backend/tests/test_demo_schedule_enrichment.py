import sqlite3
from datetime import date, datetime, timedelta

import pytest

from scripts.enrich_demo_database import BACKUP_SUFFIX, enrich_demo_database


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
            assigned_workers TEXT, notes TEXT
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
    for shift_id, hours in (("S1", 0), ("S2", 4)):
        start = (datetime.combine(reference_day, datetime.min.time()) + timedelta(hours=hours)).isoformat()
        end = (datetime.combine(reference_day, datetime.min.time()) + timedelta(hours=hours + 4)).isoformat()
        for post in range(1, 7):
            conn.execute(
                """INSERT INTO operations(
                    op_number, post, brigade_id, people_count, status, start_date,
                    end_date, actual_start, actual_end, shift_id, assigned_workers, notes
                ) VALUES (?, ?, ?, 2, 'pending', ?, ?, NULL, NULL, ?, '[]', 'synthetic demo')""",
                (operation_number, post, post, start, end, shift_id),
            )
            operation_number += 1
    conn.commit()
    conn.close()
    return reference_day


def test_demo_enrichment_creates_balanced_schedule_groups_and_states(tmp_path):
    db_path = tmp_path / "demo" / "manufacturing_demo.db"
    _make_demo_db(db_path)

    result = enrich_demo_database(db_path)

    assert result["status"] == "updated"
    assert result["operations"] == 12
    assert result["in_progress"] == 4
    assert result["blocked"] == 2
    assert result["schedule"] == 7 * 6 * 6
    assert result["groups"] == 3
    assert (tmp_path / "demo" / ("manufacturing_demo.db" + BACKUP_SUFFIX)).is_file()

    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM brigade_groups").fetchone()[0] == 3
    assert conn.execute("SELECT COUNT(*) FROM brigade_group_members").fetchone()[0] == 6
    assert conn.execute(
        "SELECT COUNT(*) FROM brigade_schedule WHERE assigned_worker_id IS NOT NULL"
    ).fetchone()[0] == 252
    assert conn.execute(
        "SELECT COUNT(DISTINCT assigned_worker_id) FROM brigade_schedule"
    ).fetchone()[0] == 18
    assert conn.execute(
        "SELECT MIN(current_load), MAX(current_load) FROM brigades"
    ).fetchone() == (75.0, 75.0)
    conn.close()

    again = enrich_demo_database(db_path)
    assert again["status"] == "already_current"
    assert again["schedule"] == 252


def test_demo_enrichment_refuses_non_demo_paths(tmp_path):
    with pytest.raises(ValueError, match="только data/demo"):
        enrich_demo_database(tmp_path / "production" / "manufacturing.db")
