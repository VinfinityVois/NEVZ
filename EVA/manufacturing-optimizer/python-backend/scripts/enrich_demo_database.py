#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Idempotently enrich the isolated NEVZ synthetic demo database.

This script refuses to touch any database that is not explicitly marked
`synthetic_demo` in demo_metadata. It never trains, replaces or deletes ML
artifacts and does not modify production databases.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from production.plan_store import (  # noqa: E402
    default_plan_path,
    load_latest_calendar_plan,
    save_calendar_plan,
)

SEED_VERSION = "2026-12-demo-schedule-v2"
PLANT_TIMEZONE = timezone(timedelta(hours=3), "Europe/Moscow")
BACKUP_SUFFIX = ".before-demo-schedule-v2.bak"

GROUP_SPECS = (
    (
        "Группа тележечного оборудования",
        "Специализированные бригады постов 1–2",
        ("Бригада тележечного оборудования", "Бригада механической сборки"),
    ),
    (
        "Группа монтажа систем",
        "Электромонтаж и пневматика · посты 3–4",
        ("Бригада электрического монтажа", "Бригада пневматики"),
    ),
    (
        "Группа контроля и отделки",
        "ОТК и отделочные работы · посты 5–6",
        ("Бригада ОТК", "Бригада отделочных работ"),
    ),
)

SHIFT_SLOTS = (
    ("S1", "00:00", "04:00"),
    ("S2", "04:00", "08:00"),
    ("S3", "08:00", "12:00"),
    ("S4", "12:00", "16:00"),
    ("S5", "16:00", "20:00"),
    ("S6", "20:00", "00:00"),
)

BRIGADE_WORK = {
    "Бригада тележечного оборудования": (
        "Приёмка тележечного узла", "Подготовка узлов", "Сборка рамы",
        "Монтаж ходовых частей", "Контроль крепежа", "Передача на испытания",
    ),
    "Бригада механической сборки": (
        "Дефектация деталей", "Механическая обработка", "Подгонка сопряжений",
        "Сборка механических узлов", "Регулировка механизмов", "Контроль геометрии",
    ),
    "Бригада электрического монтажа": (
        "Проверка кабельного комплекта", "Монтаж электрических жгутов",
        "Подключение шкафов", "Проверка цепей управления",
        "Маркировка кабелей", "Электрические испытания",
    ),
    "Бригада пневматики": (
        "Проверка пневмокомплекта", "Монтаж магистралей", "Установка арматуры",
        "Подключение исполнительных механизмов", "Проверка герметичности",
        "Пневматические испытания",
    ),
    "Бригада ОТК": (
        "Входной контроль", "Проверка сборочных размеров", "Контроль крепежа",
        "Проверка электрических цепей", "Функциональные испытания", "Приёмка сменного этапа",
    ),
    "Бригада отделочных работ": (
        "Подготовка поверхности", "Зачистка и обработка", "Грунтование",
        "Финишная отделка", "Контроль покрытия", "Маркировка и передача",
    ),
}


def _metadata(cursor: sqlite3.Cursor) -> dict[str, str]:
    cursor.execute("SELECT key, value FROM demo_metadata")
    return {str(row[0]): str(row[1]) for row in cursor.fetchall()}


def _ensure_group(
    cursor: sqlite3.Cursor,
    name: str,
    description: str,
    brigade_ids: list[int],
) -> int:
    row = cursor.execute(
        "SELECT id FROM brigade_groups WHERE name = ? COLLATE NOCASE",
        (name,),
    ).fetchone()
    if row:
        group_id = int(row[0])
        cursor.execute(
            "UPDATE brigade_groups SET description = ? WHERE id = ?",
            (description, group_id),
        )
    else:
        cursor.execute(
            "INSERT INTO brigade_groups(name, description) VALUES (?, ?)",
            (name, description),
        )
        group_id = int(cursor.lastrowid)

    for brigade_id in brigade_ids:
        cursor.execute(
            "INSERT OR IGNORE INTO brigade_group_members(group_id, brigade_id) VALUES (?, ?)",
            (group_id, brigade_id),
        )
    return group_id


def _assign_operation_states(
    cursor: sqlite3.Cursor,
    reference_day: date,
    workers_by_brigade: dict[int, list[int]],
) -> None:
    day = reference_day.isoformat()
    in_progress_posts = (1, 2, 4, 5)
    blocked_posts = (3, 6)

    for post in in_progress_posts:
        rows = cursor.execute(
            """SELECT op_number, brigade_id, people_count, start_date
               FROM operations
               WHERE date(start_date) = ? AND shift_id = 'S1' AND post = ?""",
            (day, post),
        ).fetchall()
        for row in rows:
            brigade_id = int(row[1]) if row[1] is not None else post
            crew = workers_by_brigade.get(brigade_id, [])
            people = max(1, int(row[2] or 1))
            assigned = crew[:min(people, len(crew))]
            cursor.execute(
                """UPDATE operations
                   SET status = 'in_progress',
                       actual_start = COALESCE(actual_start, start_date),
                       actual_end = NULL,
                       assigned_workers = ?
                   WHERE op_number = ?""",
                (json.dumps(assigned), int(row[0])),
            )

    for post in blocked_posts:
        rows = cursor.execute(
            """SELECT op_number, notes
               FROM operations
               WHERE date(start_date) = ? AND shift_id = 'S2' AND post = ?""",
            (day, post),
        ).fetchall()
        for row in rows:
            note = str(row[1] or "").strip()
            marker = "SYNTHETIC-DEMO-BLOCK"
            if marker not in note:
                note = (note + " " if note else "") + (
                    marker + ": демонстрационная задержка комплектующих; "
                    "операция ожидает подтверждения комплекта."
                )
            cursor.execute(
                """UPDATE operations
                   SET status = 'blocked',
                       actual_start = NULL,
                       actual_end = NULL,
                       assigned_workers = '[]',
                       notes = ?
                   WHERE op_number = ?""",
                (note, int(row[0])),
            )


def _populate_schedule(
    cursor: sqlite3.Cursor,
    reference_day: date,
    brigades: list[dict[str, Any]],
    workers_by_brigade: dict[int, list[dict[str, Any]]],
) -> int:
    # Replace only rows created by this migration or the generic v1 demo seed.
    cursor.execute(
        "DELETE FROM brigade_schedule WHERE description LIKE '%SYNTHETIC-DEMO-SCHEDULE-V2%'"
    )
    cursor.execute(
        "DELETE FROM brigade_schedule WHERE description = ?",
        ("СИНТЕТИЧЕСКАЯ ДЕМО-ЗАПИСЬ расписания.",),
    )

    inserted = 0
    for brigade_index, brigade in enumerate(brigades):
        brigade_id = int(brigade["id"])
        brigade_name = str(brigade["name"])
        templates = BRIGADE_WORK.get(
            brigade_name,
            tuple(f"Производственное задание · этап {index + 1}" for index in range(6)),
        )
        workers = workers_by_brigade.get(brigade_id, [])

        for day_offset in range(7):
            work_day = reference_day + timedelta(days=day_offset)
            # One rotating reserve per brigade and day. Three active workers
            # each cover two adjacent 4-hour shifts (8 hours per worker/day).
            reserve_index = (day_offset + brigade_index) % len(workers) if workers else None
            active_workers = [
                worker for index, worker in enumerate(workers)
                if index != reserve_index
            ]
            if not active_workers:
                active_workers = workers[:]

            for shift_index, (shift_id, start_time, end_time) in enumerate(SHIFT_SLOTS):
                worker = active_workers[min(shift_index // 2, len(active_workers) - 1)] if active_workers else None
                worker_id = int(worker["id"]) if worker else None
                title = f"{templates[shift_index]} · {shift_id} ({start_time}–{end_time})"
                reserve_name = str(workers[reserve_index]["name"]) if reserve_index is not None else "не назначен"
                worker_name = str(worker["name"]) if worker else "не назначен"
                description = (
                    f"SYNTHETIC-DEMO-SCHEDULE-V2 · {shift_id} {start_time}–{end_time}. "
                    f"Исполнитель: {worker_name}. Резерв бригады на день: {reserve_name}. "
                    "Синтетическое учебное расписание, не фактический производственный наряд."
                )
                is_current_slot = day_offset == 0 and shift_index == 0
                cursor.execute(
                    """INSERT INTO brigade_schedule(
                        brigade_id, title, description, scheduled_date, due_date,
                        priority, priority_order, status, assigned_worker_id,
                        estimated_hours, actual_hours
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        brigade_id, title, description,
                        work_day.isoformat(), work_day.isoformat(),
                        "high" if shift_index in (1, 3) else "medium",
                        2 if shift_index in (1, 3) else 3,
                        "in_progress" if is_current_slot else "pending",
                        worker_id, 4.0, 1.0 if is_current_slot else 0.0,
                    ),
                )
                inserted += 1
    return inserted


def _plant_iso(value: str | None) -> str | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=PLANT_TIMEZONE)
    return parsed.isoformat(timespec="seconds")


def _json_int_list(value: Any) -> list[int]:
    try:
        payload = json.loads(value or "[]") if isinstance(value, str) else value
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(payload, list):
        return []
    result: list[int] = []
    for item in payload:
        try:
            number = int(item)
        except (TypeError, ValueError):
            continue
        if number not in result:
            result.append(number)
    return result


def _ensure_demo_calendar_plan(
    conn: sqlite3.Connection,
    db_path: Path,
) -> dict[str, int | str]:
    """Create the 7-day calendar snapshot only when no saved user plan exists."""
    plan_path = default_plan_path(str(db_path))
    existing = load_latest_calendar_plan(plan_path)
    if existing is not None:
        existing_plan = existing.get("plan") if isinstance(existing, dict) else {}
        existing_tasks = existing_plan.get("tasks", []) if isinstance(existing_plan, dict) else []
        if (
            isinstance(existing_plan, dict)
            and existing_plan.get("calendar_aware") is True
            and isinstance(existing_tasks, list)
            and existing_tasks
        ):
            return {"status": "preserved", "tasks": len(existing_tasks)}
        # Keep the older snapshot in history and append a valid calendar-aware demo plan.

    schedule_rows = conn.execute(
        """SELECT id, brigade_id, title, description, scheduled_date, due_date,
                  priority, status, assigned_worker_id, estimated_hours, actual_hours
           FROM brigade_schedule
           WHERE description LIKE ?
           ORDER BY scheduled_date, brigade_id, id""",
        ("%SYNTHETIC-DEMO-SCHEDULE-V2%",),
    ).fetchall()
    if not schedule_rows:
        raise ValueError("Не найдены строки SYNTHETIC-DEMO-SCHEDULE-V2 для календарного плана")

    operations = conn.execute(
        """SELECT op_number, post, prev_ops, next_ops, name, duration, people_count,
                  brigade_id, status, priority, start_date, end_date,
                  assigned_workers, notes, shift_id
           FROM operations
           WHERE status IN ('pending', 'in_progress', 'blocked')
             AND start_date IS NOT NULL AND end_date IS NOT NULL
           ORDER BY start_date, brigade_id, op_number"""
    ).fetchall()
    operation_by_slot: dict[tuple[str, str, int], sqlite3.Row] = {}
    for operation in operations:
        operation_brigade = operation["brigade_id"]
        if operation_brigade is None:
            continue
        slot_key = (
            str(operation["start_date"])[:10],
            str(operation["shift_id"] or ""),
            int(operation_brigade),
        )
        operation_by_slot[slot_key] = operation

    brigade_rows = conn.execute("SELECT id, name FROM brigades ORDER BY id").fetchall()
    worker_rows = conn.execute("SELECT id, name, brigade_id FROM workers ORDER BY brigade_id, id").fetchall()
    worker_names = {int(row["id"]): str(row["name"]) for row in worker_rows}
    brigades_payload = [
        {"id": int(row["id"]), "name": str(row["name"])}
        for row in brigade_rows
    ]
    workers_payload = [
        {"id": int(row["id"]), "name": str(row["name"]), "brigade_id": int(row["brigade_id"])}
        for row in worker_rows if row["brigade_id"] is not None
    ]

    tasks: list[dict[str, Any]] = []
    for scheduled in schedule_rows:
        title = str(scheduled["title"] or "")
        slot = next((item for item in SHIFT_SLOTS if f"· {item[0]} (" in title), None)
        if slot is None:
            raise ValueError(f"Не удалось определить смену для демо-записи: {title}")
        shift_id, start_clock, end_clock = slot
        work_day = date.fromisoformat(str(scheduled["scheduled_date"]))
        brigade_id = int(scheduled["brigade_id"])
        operation = operation_by_slot.get((work_day.isoformat(), shift_id, brigade_id))

        if operation is not None:
            op_number = int(operation["op_number"])
            start_iso = _plant_iso(operation["start_date"])
            end_iso = _plant_iso(operation["end_date"])
            name = str(operation["name"] or title)
            status = str(operation["status"] or scheduled["status"] or "pending")
            post = int(operation["post"] or brigade_id)
            duration_hours = float(operation["duration"] or 0)
            people_count = max(1, int(operation["people_count"] or 1))
            assigned_workers = _json_int_list(operation["assigned_workers"])
            if status != "blocked" and not assigned_workers and scheduled["assigned_worker_id"] is not None:
                assigned_workers = [int(scheduled["assigned_worker_id"])]
            prev_ops = _json_int_list(operation["prev_ops"])
            next_ops = _json_int_list(operation["next_ops"])
            description = str(operation["notes"] or scheduled["description"] or "")
            priority = str(operation["priority"] or scheduled["priority"] or "medium")
            task_id = f"T{op_number}"
        else:
            start_dt = datetime.combine(work_day, time.fromisoformat(start_clock), tzinfo=PLANT_TIMEZONE)
            end_day = work_day + timedelta(days=1) if end_clock <= start_clock else work_day
            end_dt = datetime.combine(end_day, time.fromisoformat(end_clock), tzinfo=PLANT_TIMEZONE)
            start_iso = start_dt.isoformat(timespec="seconds")
            end_iso = end_dt.isoformat(timespec="seconds")
            op_number = None
            name = title
            status = str(scheduled["status"] or "pending")
            post = brigade_id
            duration_hours = float(scheduled["estimated_hours"] or 0)
            people_count = 1
            assigned_workers = (
                [int(scheduled["assigned_worker_id"])]
                if scheduled["assigned_worker_id"] is not None and status != "blocked" else []
            )
            prev_ops, next_ops = [], []
            description = str(scheduled["description"] or "")
            priority = str(scheduled["priority"] or "medium")
            task_id = f"DEMO-SCHEDULE-{int(scheduled['id'])}"

        if not start_iso or not end_iso:
            continue
        assigned_worker_id = assigned_workers[0] if assigned_workers else None
        tasks.append({
            "id": task_id,
            "op_number": op_number,
            "name": name,
            "description": description,
            "status": status,
            "post": post,
            "brigade_id": brigade_id,
            "priority": priority,
            "shift_id": shift_id,
            "start": start_iso,
            "end": end_iso,
            "segments": [{"start": start_iso, "end": end_iso}],
            "duration_hours": duration_hours,
            "people_count": people_count,
            "assigned_worker_id": assigned_worker_id,
            "assigned_workers": assigned_workers,
            "assigned_worker_names": [worker_names[item] for item in assigned_workers if item in worker_names],
            "prev_ops": prev_ops,
            "next_ops": next_ops,
            "dependencies": [f"T{item}" for item in prev_ops],
            "resource_keys": [f"brigade:{brigade_id}", f"post:{post}"],
            "source_schedule_id": int(scheduled["id"]),
        })

    if not tasks:
        raise ValueError("Календарный план демо-данных не содержит задач с датами")
    tasks.sort(key=lambda item: (item["start"], item["brigade_id"], item["shift_id"]))
    plan = {
        "calendar_aware": True,
        "calendar_timezone": "Europe/Moscow",
        "planning_horizon_days": 7,
        "hours_per_workday": 8.0,
        "hours_per_shift": 4.0,
        "shift_count": len(SHIFT_SLOTS),
        "start": min(task["start"] for task in tasks),
        "end": max(task["end"] for task in tasks),
        "task_count": len(tasks),
        "total_work_hours": round(sum(float(task["duration_hours"] or 0) for task in tasks), 2),
        "brigades": brigades_payload,
        "workers": workers_payload,
        "tasks": tasks,
        "synthetic_demo": True,
        "source": "brigade_schedule",
    }
    snapshot = save_calendar_plan(
        plan_path,
        plan,
        {
            "source": "synthetic-demo-seed",
            "schedule_seed_version": SEED_VERSION,
            "synthetic_demo": True,
            "task_count": len(tasks),
        },
    )
    return {"status": "created", "tasks": len(tasks), "snapshot_id": str(snapshot["id"])}



def enrich_demo_database(db_path: str | Path) -> dict[str, int | str]:
    path = Path(db_path).expanduser().resolve()
    if path.name != "manufacturing_demo.db" or path.parent.name.lower() != "demo":
        raise ValueError("Отказ: разрешена только data/demo/manufacturing_demo.db")

    if not path.is_file():
        raise FileNotFoundError(f"Демо-БД не найдена: {path}")

    backup_path = Path(str(path) + BACKUP_SUFFIX)
    if not backup_path.exists():
        shutil.copy2(path, backup_path)

    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        table = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='demo_metadata'"
        ).fetchone()
        if not table:
            raise ValueError("В БД отсутствует demo_metadata; файл не подтверждён как демобаза")

        metadata = _metadata(conn.cursor())
        if metadata.get("dataset_type") != "synthetic_demo":
            raise ValueError("Отказ: demo_metadata.dataset_type не равен synthetic_demo")

        if metadata.get("schedule_seed_version") == SEED_VERSION:
            calendar_plan = _ensure_demo_calendar_plan(conn, path)
            return {
                "status": "already_current",
                "operations": int(conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]),
                "in_progress": int(conn.execute("SELECT COUNT(*) FROM operations WHERE status='in_progress'").fetchone()[0]),
                "blocked": int(conn.execute("SELECT COUNT(*) FROM operations WHERE status='blocked'").fetchone()[0]),
                "schedule": int(conn.execute("SELECT COUNT(*) FROM brigade_schedule").fetchone()[0]),
                "groups": int(conn.execute("SELECT COUNT(*) FROM brigade_groups").fetchone()[0]),
                "calendar_plan": str(calendar_plan["status"]),
                "calendar_plan_tasks": int(calendar_plan["tasks"]),
            }

        reference_day_text = metadata.get("reference_day")
        reference_day = date.fromisoformat(reference_day_text) if reference_day_text else date.today()

        conn.execute("BEGIN IMMEDIATE")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(operations)")}
        if "shift_id" not in columns:
            conn.execute("ALTER TABLE operations ADD COLUMN shift_id TEXT")

        brigade_rows = conn.execute("SELECT id, name FROM brigades ORDER BY id").fetchall()
        if len(brigade_rows) < 6:
            raise ValueError(f"Демо-сценарий ожидает 6 бригад, найдено {len(brigade_rows)}")
        brigades = [dict(row) for row in brigade_rows[:6]]
        brigade_ids_by_name = {str(row["name"]): int(row["id"]) for row in brigade_rows}
        workers_by_brigade: dict[int, list[dict[str, Any]]] = {}
        for brigade in brigades:
            worker_rows = conn.execute(
                """SELECT id, name, is_brigadier
                   FROM workers WHERE brigade_id = ?
                   ORDER BY is_brigadier DESC, name, id""",
                (int(brigade["id"]),),
            ).fetchall()
            workers_by_brigade[int(brigade["id"])] = [dict(row) for row in worker_rows]

        groups_created_or_reused = 0
        for group_name, group_description, member_names in GROUP_SPECS:
            missing = [name for name in member_names if name not in brigade_ids_by_name]
            if missing:
                raise ValueError("Не найдены бригады для группы: " + ", ".join(missing))
            member_ids = [brigade_ids_by_name[name] for name in member_names]
            _ensure_group(conn.cursor(), group_name, group_description, member_ids)
            groups_created_or_reused += 1

        _assign_operation_states(conn.cursor(), reference_day, {
            brigade_id: [int(worker["id"]) for worker in workers]
            for brigade_id, workers in workers_by_brigade.items()
        })
        schedule_count = _populate_schedule(conn.cursor(), reference_day, brigades, workers_by_brigade)

        # A readable, moderate daily load: six 4-hour shifts = 24 crew-hours
        # against four employees × 8 hours = 32 capacity-hours (75%).
        for brigade in brigades:
            brigade_id = int(brigade["id"])
            worker_count = len(workers_by_brigade.get(brigade_id, []))
            scheduled_hours = float(conn.execute(
                """SELECT COALESCE(SUM(estimated_hours), 0)
                   FROM brigade_schedule WHERE brigade_id = ? AND scheduled_date = ?""",
                (brigade_id, reference_day.isoformat()),
            ).fetchone()[0])
            capacity_hours = max(1.0, worker_count * 8.0)
            load = min(100.0, round(scheduled_hours / capacity_hours * 100.0, 1))
            conn.execute("UPDATE brigades SET current_load = ? WHERE id = ?", (load, brigade_id))

        conn.execute(
            "INSERT OR REPLACE INTO demo_metadata(key, value) VALUES ('schedule_seed_version', ?)",
            (SEED_VERSION,),
        )
        conn.commit()
        calendar_plan = _ensure_demo_calendar_plan(conn, path)

        return {
            "status": "updated",
            "operations": int(conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]),
            "in_progress": int(conn.execute("SELECT COUNT(*) FROM operations WHERE status='in_progress'").fetchone()[0]),
            "blocked": int(conn.execute("SELECT COUNT(*) FROM operations WHERE status='blocked'").fetchone()[0]),
            "schedule": schedule_count,
            "groups": groups_created_or_reused,
            "calendar_plan": str(calendar_plan["status"]),
            "calendar_plan_tasks": int(calendar_plan["tasks"]),
        }
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Заполнить тестовое расписание синтетической демо-БД NEVZ")
    parser.add_argument("--db", required=True, help="Путь к data/demo/manufacturing_demo.db")
    args = parser.parse_args()
    result = enrich_demo_database(args.db)
    print("[OK] Состояние синтетической демобазы:")
    for key, value in result.items():
        print(f"  {key}: {value}")
    print(f"  backup: {args.db}{BACKUP_SUFFIX}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
