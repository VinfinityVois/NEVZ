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
from production.config_store import (  # noqa: E402
    default_config_path,
    load_calendar_config,
    save_calendar_config,
)

SEED_VERSION = "2026-12-demo-schedule-v3"
PLANT_TIMEZONE = timezone(timedelta(hours=3), "Europe/Moscow")
BACKUP_SUFFIX = ".before-demo-schedule-v3.bak"
ACTIVE_SHIFT_IDS = ("S1", "S2", "S3", "S4")

COMPANION_BRIGADES = (
    ("Бригада сборки тележек", "Вторая сменная команда сборки тележечных узлов", 8, 0.92, "high",
     "Слесарь-сборщик", ("сборка тележек", "ходовые части")),
    ("Бригада механической обработки", "Токарная, фрезерная обработка и подгонка", 8, 0.90, "high",
     "Оператор станков", ("токарная обработка", "фрезерование")),
    ("Бригада кабельных систем", "Кабельные трассы, жгуты и электрические соединения", 8, 0.93, "critical",
     "Электромонтажник", ("кабельные системы", "электрические жгуты")),
    ("Бригада гидравлики", "Гидравлические узлы, трубопроводы и испытания", 6, 0.90, "medium",
     "Слесарь-гидравлик", ("гидравлика", "герметичность")),
    ("Бригада испытаний", "Функциональные и приемочные испытания", 6, 0.97, "critical",
     "Инженер-испытатель", ("функциональные испытания", "приемка")),
    ("Бригада маркировки и упаковки", "Маркировка, комплектование и финальная подготовка", 6, 0.89, "medium",
     "Комплектовщик", ("маркировка", "упаковка")),
)

COMPANION_WORKERS = (
    ("Баранов Андрей Михайлович", "Борисов Кирилл Сергеевич", "Волков Дмитрий Павлович", "Гончаров Игорь Алексеевич"),
    ("Гусев Роман Викторович", "Данилов Артём Сергеевич", "Дорофеев Павел Николаевич", "Зорин Михаил Игоревич"),
    ("Карпов Денис Олегович", "Киселёв Евгений Андреевич", "Комаров Никита Валерьевич", "Крылов Олег Сергеевич"),
    ("Макаров Матвей Викторович", "Медведев Алексей Юрьевич", "Назаров Тимур Павлович", "Осипов Сергей Ильич"),
    ("Панфилов Арсений Максимович", "Рыбаков Владислав Петрович", "Савельев Максим Евгеньевич", "Сидоров Кирилл Дмитриевич"),
    ("Смирнов Даниил Андреевич", "Тарасов Иван Валерьевич", "Федоров Антон Сергеевич", "Яковлев Артём Олегович"),
)

GROUP_SPECS = (
    (
        "Группа тележечного оборудования",
        "Две сменные пары бригад постов 1–2",
        ("Бригада тележечного оборудования", "Бригада сборки тележек",
         "Бригада механической сборки", "Бригада механической обработки"),
    ),
    (
        "Группа монтажа систем",
        "Электромонтаж, кабельные системы, пневматика и гидравлика · посты 3–4",
        ("Бригада электрического монтажа", "Бригада кабельных систем",
         "Бригада пневматики", "Бригада гидравлики"),
    ),
    (
        "Группа контроля и отделки",
        "ОТК, испытания, отделка и маркировка · посты 5–6",
        ("Бригада ОТК", "Бригада испытаний",
         "Бригада отделочных работ", "Бригада маркировки и упаковки"),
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
    "Бригада сборки тележек": (
        "Осмотр тележки", "Сборка рамы", "Монтаж ходовых частей",
        "Регулировка узлов", "Контроль крепежа", "Передача на испытания",
    ),
    "Бригада механической обработки": (
        "Подготовка заготовок", "Токарная обработка", "Фрезерование",
        "Сверление и расточка", "Подгонка деталей", "Контроль размеров",
    ),
    "Бригада кабельных систем": (
        "Комплектование кабеля", "Подготовка жгутов", "Прокладка трасс",
        "Монтаж разъёмов", "Подключение шкафов", "Проверка цепей",
    ),
    "Бригада гидравлики": (
        "Комплектование гидроузлов", "Монтаж трубопроводов", "Установка арматуры",
        "Подключение приводов", "Проверка герметичности", "Опрессовка",
    ),
    "Бригада испытаний": (
        "Подготовка стенда", "Проверка механики", "Проверка электрики",
        "Функциональный прогон", "Контроль параметров", "Протокол испытаний",
    ),
    "Бригада маркировки и упаковки": (
        "Проверка комплектности", "Нанесение маркировки", "Подготовка упаковки",
        "Защита поверхностей", "Комплектование документов", "Передача изделия",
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


def _ensure_companion_brigades(conn: sqlite3.Connection) -> tuple[list[dict[str, Any]], dict[int, list[dict[str, Any]]]]:
    """Create missing companion teams and top up each to four workers."""
    brigade_columns = {row[1] for row in conn.execute("PRAGMA table_info(brigades)")}
    worker_columns = {row[1] for row in conn.execute("PRAGMA table_info(workers)")}
    brigades_by_name = {
        str(row["name"]): dict(row)
        for row in conn.execute("SELECT * FROM brigades ORDER BY id").fetchall()
    }

    for name, description, capacity, efficiency, importance, _position, _skills in COMPANION_BRIGADES:
        if name in brigades_by_name:
            continue
        values = {"name": name}
        optional = {
            "description": description,
            "current_load": 0.0,
            "max_capacity": capacity,
            "efficiency_rating": efficiency,
            "importance": importance,
        }
        values.update({key: value for key, value in optional.items() if key in brigade_columns})
        columns = list(values)
        placeholders = ", ".join("?" for _ in columns)
        cursor = conn.execute(
            f"INSERT INTO brigades ({', '.join(columns)}) VALUES ({placeholders})",
            [values[key] for key in columns],
        )
        brigade_id = int(cursor.lastrowid)
        brigades_by_name[name] = {"id": brigade_id, "name": name}

    for index, (name, description, capacity, efficiency, importance, position, skills) in enumerate(COMPANION_BRIGADES):
        brigade_id = int(brigades_by_name[name]["id"])
        current_workers = conn.execute(
            "SELECT id, name FROM workers WHERE brigade_id = ? ORDER BY id",
            (brigade_id,),
        ).fetchall()
        missing = max(0, 4 - len(current_workers))
        for worker_index, worker_name in enumerate(COMPANION_WORKERS[index][:missing]):
            values = {
                "name": worker_name,
                "brigade_id": brigade_id,
                "is_brigadier": 1 if len(current_workers) == 0 and worker_index == 0 else 0,
                "position": position,
                "role": "worker",
                "skills": json.dumps(list(skills), ensure_ascii=False),
                "status": "online" if worker_index < 3 else "offline",
                "login": None,
                "password": None,
            }
            values = {key: value for key, value in values.items() if key in worker_columns}
            columns = list(values)
            placeholders = ", ".join("?" for _ in columns)
            conn.execute(
                f"INSERT INTO workers ({', '.join(columns)}) VALUES ({placeholders})",
                [values[key] for key in columns],
            )

    brigade_rows = conn.execute("SELECT id, name FROM brigades ORDER BY id").fetchall()
    brigades = [dict(row) for row in brigade_rows]
    workers_by_brigade: dict[int, list[dict[str, Any]]] = {}
    for brigade in brigades:
        worker_rows = conn.execute(
            "SELECT * FROM workers WHERE brigade_id = ? ORDER BY is_brigadier DESC, id",
            (int(brigade["id"]),),
        ).fetchall()
        workers_by_brigade[int(brigade["id"])] = [dict(row) for row in worker_rows]
    return brigades, workers_by_brigade


def _ensure_brigade_tasks(
    conn: sqlite3.Connection,
    reference_day: date,
    brigades: list[dict[str, Any]],
    workers_by_brigade: dict[int, list[dict[str, Any]]],
) -> int:
    """Ensure every demo brigade has one visible task without duplicating old rows."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(brigade_tasks)")}
    created = 0
    for brigade in brigades:
        brigade_id = int(brigade["id"])
        exists = conn.execute(
            "SELECT id FROM brigade_tasks WHERE brigade_id = ? AND title LIKE ? LIMIT 1",
            (brigade_id, "Контрольный обход бригады%"),
        ).fetchone()
        if exists:
            continue
        workers = workers_by_brigade.get(brigade_id, [])
        worker_id = int(workers[0]["id"]) if workers else None
        values = {
            "brigade_id": brigade_id,
            "title": f"Контрольный обход бригады №{brigade_id}",
            "description": "СИНТЕТИЧЕСКАЯ ДЕМО-ЗАДАЧА. Проверка очереди задач и карточки бригады.",
            "priority": "high",
            "status": "completed" if brigade_id % 3 == 0 else "in_progress",
            "task_type": "main",
            "assigned_worker_id": worker_id,
            "due_date": (reference_day + timedelta(days=1)).isoformat(),
            "estimated_hours": 2.0,
            "actual_hours": 1.0 if brigade_id % 3 == 0 else 0.8,
        }
        values = {key: value for key, value in values.items() if key in columns}
        names = list(values)
        conn.execute(
            f"INSERT INTO brigade_tasks ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
            [values[key] for key in names],
        )
        created += 1
    return created


def _default_demo_profile() -> dict[str, Any]:
    shifts = []
    for index in range(6):
        start_hour = index * 4
        end_hour = (start_hour + 4) % 24
        shifts.append({
            "id": f"S{index + 1}",
            "name": f"Смена {index + 1}",
            "start": f"{start_hour:02d}:00",
            "end": f"{end_hour:02d}:00",
            "breaks": [{"start_minute": 110, "end_minute": 130}],
        })
    return {
        "timezone": "Europe/Moscow",
        "shifts_by_weekday": {str(day): json.loads(json.dumps(shifts, ensure_ascii=False)) for day in range(7)},
        "exceptions": {},
    }


def _ensure_demo_calendar_profiles(db_path: Path, brigade_ids: list[int]) -> int:
    """Restore missing demo calendar sidecars/profiles without replacing user settings."""
    config_path = default_config_path(str(db_path))
    config = load_calendar_config(config_path)
    created_config = not isinstance(config, dict)
    if created_config:
        plant = _default_demo_profile()
        config = {
            "plant_calendar": plant,
            "post_calendars": {},
            "brigade_calendars": {},
            "equipment_calendars": {},
            "maintenance": [],
            "hours_per_day": None,
            "planning_horizon_days": 90,
            "inherit_plant_calendar_for_brigades": False,
            "allow_brigade_reassignment": True,
            "operation_policies": {},
        }
    else:
        for key in ("post_calendars", "brigade_calendars", "equipment_calendars", "operation_policies"):
            if not isinstance(config.get(key), dict):
                config[key] = {}
        if not isinstance(config.get("maintenance"), list):
            config["maintenance"] = []
        config.setdefault("planning_horizon_days", 90)
        config.setdefault("inherit_plant_calendar_for_brigades", True)
        config.setdefault("allow_brigade_reassignment", True)

    plant = config.get("plant_calendar")
    if not isinstance(plant, dict) or not plant.get("shifts_by_weekday"):
        plant = _default_demo_profile()
        config["plant_calendar"] = plant
        created_config = True

    post_profiles = config.setdefault("post_calendars", {})
    for post_id in range(1, 7):
        key = str(post_id)
        if key not in post_profiles:
            post_profiles[key] = json.loads(json.dumps(plant, ensure_ascii=False))
            created_config = True

    brigade_profiles = config.setdefault("brigade_calendars", {})
    added_brigade_profiles = 0
    for brigade_id in brigade_ids:
        key = str(brigade_id)
        if key not in brigade_profiles:
            brigade_profiles[key] = json.loads(json.dumps(plant, ensure_ascii=False))
            added_brigade_profiles += 1
            created_config = True

    if created_config:
        save_calendar_config(config_path, config)
    return added_brigade_profiles


def _assign_operation_states(
    cursor: sqlite3.Cursor,
    reference_day: date,
    workers_by_brigade: dict[int, list[dict[str, Any]]],
) -> None:
    day = reference_day.isoformat()

    # The demo intentionally exposes a busy in-progress queue and a separate
    # blocked queue over four current shift slots.
    cursor.execute(
        """UPDATE operations
           SET status = 'pending', actual_start = NULL, actual_end = NULL,
               assigned_workers = '[]'
           WHERE date(start_date) = ? AND shift_id IN (?, ?, ?, ?)""",
        (day, *ACTIVE_SHIFT_IDS),
    )

    for shift_id in ACTIVE_SHIFT_IDS:
        for post in (1, 2, 4, 5):
            row = cursor.execute(
                """SELECT op_number, brigade_id, people_count, start_date
                   FROM operations
                   WHERE date(start_date) = ? AND shift_id = ? AND post = ?
                   ORDER BY op_number LIMIT 1""",
                (day, shift_id, post),
            ).fetchone()
            if row is None:
                continue
            brigade_id = int(row["brigade_id"]) if row["brigade_id"] is not None else post
            crew = workers_by_brigade.get(brigade_id, [])
            people = max(1, int(row["people_count"] or 1))
            assigned = [int(worker["id"]) for worker in crew[:min(people, len(crew))]]
            cursor.execute(
                """UPDATE operations
                   SET status = 'in_progress',
                       actual_start = COALESCE(actual_start, start_date),
                       actual_end = NULL,
                       assigned_workers = ?
                   WHERE op_number = ?""",
                (json.dumps(assigned), int(row["op_number"])),
            )

        for post in (3, 6):
            row = cursor.execute(
                """SELECT op_number, notes
                   FROM operations
                   WHERE date(start_date) = ? AND shift_id = ? AND post = ?
                   ORDER BY op_number LIMIT 1""",
                (day, shift_id, post),
            ).fetchone()
            if row is None:
                continue
            note = str(row["notes"] or "").strip()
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
                (note, int(row["op_number"])),
            )




def _populate_schedule(
    cursor: sqlite3.Cursor,
    reference_day: date,
    brigades: list[dict[str, Any]],
    workers_by_brigade: dict[int, list[dict[str, Any]]],
) -> int:
    """Create one shift assignment for each real operation in the 7-day window."""
    cursor.execute(
        "DELETE FROM brigade_schedule WHERE description LIKE '%SYNTHETIC-DEMO-SCHEDULE-V2%'"
    )
    cursor.execute(
        "DELETE FROM brigade_schedule WHERE description LIKE '%SYNTHETIC-DEMO-SCHEDULE-V3%'"
    )
    cursor.execute(
        "DELETE FROM brigade_schedule WHERE description = ?",
        ("СИНТЕТИЧЕСКАЯ ДЕМО-ЗАПИСЬ расписания.",),
    )

    operation_rows = cursor.execute(
        """SELECT op_number, post, brigade_id, shift_id, name, status,
                  people_count, assigned_workers, priority, notes,
                  start_date, end_date
           FROM operations
           WHERE date(start_date) BETWEEN ? AND ?
             AND status IN ('pending', 'in_progress', 'blocked')
           ORDER BY start_date, post, op_number""",
        (reference_day.isoformat(), (reference_day + timedelta(days=6)).isoformat()),
    ).fetchall()

    brigade_names = {int(item["id"]): str(item["name"]) for item in brigades}
    inserted = 0
    for operation in operation_rows:
        brigade_id = int(operation["brigade_id"] or 0)
        if brigade_id not in workers_by_brigade:
            continue
        shift_id = str(operation["shift_id"] or "S1")
        shift_index = int(shift_id[1:]) - 1 if shift_id.startswith("S") and shift_id[1:].isdigit() else 0
        if shift_index not in range(len(SHIFT_SLOTS)):
            raise ValueError(f"Некорректная смена в операции {operation['op_number']}: {shift_id}")
        slot_id, start_time, end_time = SHIFT_SLOTS[shift_index]
        work_day = date.fromisoformat(str(operation["start_date"])[:10])
        brigade_name = brigade_names.get(brigade_id, f"Бригада {brigade_id}")
        templates = BRIGADE_WORK.get(
            brigade_name,
            tuple(f"Производственное задание · этап {index + 1}" for index in range(6)),
        )
        workers = workers_by_brigade.get(brigade_id, [])
        reserve_index = (work_day.toordinal() + brigade_id) % len(workers) if workers else None
        active_workers = [
            worker for index, worker in enumerate(workers)
            if index != reserve_index
        ] or workers[:]
        fallback_worker = active_workers[min(shift_index // 2, len(active_workers) - 1)] if active_workers else None

        status = str(operation["status"] or "pending")
        assigned_ids = _json_int_list(operation["assigned_workers"])
        assigned_worker_id = (
            assigned_ids[0] if assigned_ids else
            (int(fallback_worker["id"]) if fallback_worker and status != "blocked" else None)
        )
        assigned_name = next(
            (str(worker["name"]) for worker in workers if int(worker["id"]) == assigned_worker_id),
            "не назначен",
        )
        reserve_name = str(workers[reserve_index]["name"]) if reserve_index is not None else "не назначен"
        title = f"{templates[shift_index]} · {slot_id} ({start_time}–{end_time})"
        description = (
            f"SYNTHETIC-DEMO-SCHEDULE-V3 · операция {operation['op_number']} · "
            f"{slot_id} {start_time}–{end_time}. Исполнитель: {assigned_name}. "
            f"Резерв бригады на день: {reserve_name}. "
            "Синтетическое учебное расписание, не фактический производственный наряд."
        )
        cursor.execute(
            """INSERT INTO brigade_schedule(
                brigade_id, title, description, scheduled_date, due_date,
                priority, priority_order, status, assigned_worker_id,
                estimated_hours, actual_hours
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                brigade_id,
                title,
                description,
                work_day.isoformat(),
                work_day.isoformat(),
                str(operation["priority"] or "medium"),
                1 if str(operation["priority"] or "").lower() == "critical" else 2,
                status,
                assigned_worker_id,
                4.0,
                1.0 if status == "in_progress" else 0.0,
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
    """Create a 7-day demo snapshot without overwriting a manually saved plan."""
    plan_path = default_plan_path(str(db_path))
    expected_schedule_rows = int(conn.execute(
        "SELECT COUNT(*) FROM brigade_schedule WHERE description LIKE '%SYNTHETIC-DEMO-SCHEDULE-V3%'"
    ).fetchone()[0])
    existing = load_latest_calendar_plan(plan_path)
    if existing is not None:
        existing_plan = existing.get("plan") if isinstance(existing, dict) else {}
        existing_tasks = existing_plan.get("tasks", []) if isinstance(existing_plan, dict) else []
        metadata = existing.get("metadata") if isinstance(existing, dict) else {}
        is_demo_snapshot = bool(
            (isinstance(metadata, dict) and metadata.get("synthetic_demo") is True)
            or (isinstance(existing_plan, dict) and existing_plan.get("synthetic_demo") is True)
            or (
                isinstance(metadata, dict)
                and metadata.get("source") == "ai-optimization"
                and metadata.get("automatically_saved") is True
            )
        )
        if (
            isinstance(existing_plan, dict)
            and existing_plan.get("calendar_aware") is True
            and isinstance(existing_tasks, list)
            and existing_tasks
            and not is_demo_snapshot
        ):
            return {"status": "preserved", "tasks": len(existing_tasks)}
        if (
            isinstance(metadata, dict)
            and metadata.get("schedule_seed_version") == SEED_VERSION
            and isinstance(existing_tasks, list)
            and len(existing_tasks) == expected_schedule_rows
        ):
            return {"status": "preserved", "tasks": len(existing_tasks)}
        # Old synthetic snapshots stay in archive history; a new v3 snapshot is appended.

    schedule_rows = conn.execute(
        """SELECT id, brigade_id, title, description, scheduled_date, due_date,
                  priority, status, assigned_worker_id, estimated_hours, actual_hours
           FROM brigade_schedule
           WHERE description LIKE ?
           ORDER BY scheduled_date, brigade_id, id""",
        ("%SYNTHETIC-DEMO-SCHEDULE-V3%",),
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
    active_task_ids = {str(task["id"]) for task in tasks}
    for task in tasks:
        task["dependencies"] = [
            dependency for dependency in task["dependencies"]
            if dependency in active_task_ids
        ]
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

        # Only after the database is positively identified as synthetic do we
        # create its migration backup or make any persistent changes.
        backup_path = Path(str(path) + BACKUP_SUFFIX)
        if not backup_path.exists():
            shutil.copy2(path, backup_path)

        if metadata.get("schedule_seed_version") == SEED_VERSION:
            current_brigade_ids = [
                int(row[0]) for row in conn.execute("SELECT id FROM brigades ORDER BY id").fetchall()
            ]
            added_calendar_profiles = _ensure_demo_calendar_profiles(path, current_brigade_ids)
            calendar_plan = _ensure_demo_calendar_plan(conn, path)
            return {
                "status": "already_current",
                "operations": int(conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]),
                "in_progress": int(conn.execute("SELECT COUNT(*) FROM operations WHERE status='in_progress'").fetchone()[0]),
                "blocked": int(conn.execute("SELECT COUNT(*) FROM operations WHERE status='blocked'").fetchone()[0]),
                "schedule": int(conn.execute("SELECT COUNT(*) FROM brigade_schedule").fetchone()[0]),
                "groups": int(conn.execute("SELECT COUNT(*) FROM brigade_groups").fetchone()[0]),
                "brigades": int(conn.execute("SELECT COUNT(*) FROM brigades").fetchone()[0]),
                "workers": int(conn.execute("SELECT COUNT(*) FROM workers").fetchone()[0]),
                "calendar_profiles_added": added_calendar_profiles,
                "calendar_plan": str(calendar_plan["status"]),
                "calendar_plan_tasks": int(calendar_plan["tasks"]),
            }

        reference_day_text = metadata.get("reference_day")
        reference_day = date.fromisoformat(reference_day_text) if reference_day_text else date.today()

        conn.execute("BEGIN IMMEDIATE")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(operations)")}
        if "shift_id" not in columns:
            conn.execute("ALTER TABLE operations ADD COLUMN shift_id TEXT")

        brigades, workers_by_brigade = _ensure_companion_brigades(conn)
        if len(brigades) < 12:
            raise ValueError(f"Демо-сценарий ожидает 12 бригад, найдено {len(brigades)}")
        brigade_ids_by_name = {str(row["name"]): int(row["id"]) for row in brigades}

        # Reassign synthetic operations across the two specialist teams mapped to
        # each post. Each post still has its own sequential dependency chain.
        post_pairs = {
            1: ("Бригада тележечного оборудования", "Бригада сборки тележек"),
            2: ("Бригада механической сборки", "Бригада механической обработки"),
            3: ("Бригада электрического монтажа", "Бригада кабельных систем"),
            4: ("Бригада пневматики", "Бригада гидравлики"),
            5: ("Бригада ОТК", "Бригада испытаний"),
            6: ("Бригада отделочных работ", "Бригада маркировки и упаковки"),
        }
        brigade_pairs = {
            post: (brigade_ids_by_name[names[0]], brigade_ids_by_name[names[1]])
            for post, names in post_pairs.items()
        }
        for row in conn.execute(
            "SELECT op_number, post, shift_id FROM operations WHERE post BETWEEN 1 AND 6"
        ).fetchall():
            shift_text = str(row["shift_id"] or "S1")
            shift_index = int(shift_text[1:]) - 1 if shift_text.startswith("S") and shift_text[1:].isdigit() else 0
            target_brigade = brigade_pairs[int(row["post"])][shift_index % 2]
            conn.execute(
                "UPDATE operations SET brigade_id = ? WHERE op_number = ?",
                (target_brigade, int(row["op_number"])),
            )

        groups_created_or_reused = 0
        for group_name, group_description, member_names in GROUP_SPECS:
            missing = [name for name in member_names if name not in brigade_ids_by_name]
            if missing:
                raise ValueError("Не найдены бригады для группы: " + ", ".join(missing))
            member_ids = [brigade_ids_by_name[name] for name in member_names]
            _ensure_group(conn.cursor(), group_name, group_description, member_ids)
            groups_created_or_reused += 1

        _assign_operation_states(conn.cursor(), reference_day, workers_by_brigade)
        brigade_tasks_created = _ensure_brigade_tasks(
            conn, reference_day, brigades, workers_by_brigade
        )
        schedule_count = _populate_schedule(conn.cursor(), reference_day, brigades, workers_by_brigade)

        # Add missing brigade profiles from the plant calendar while
        # retaining every already configured user profile and policy.
        added_calendar_profiles = _ensure_demo_calendar_profiles(
            path, [int(brigade["id"]) for brigade in brigades]
        )

        # A readable, moderate shift load: every team has four workers and
        # receives six 4-hour schedule blocks across the seven-day preview.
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
            "brigades": int(conn.execute("SELECT COUNT(*) FROM brigades").fetchone()[0]),
            "workers": int(conn.execute("SELECT COUNT(*) FROM workers").fetchone()[0]),
            "calendar_profiles_added": added_calendar_profiles,
            "brigade_tasks_created": brigade_tasks_created,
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
