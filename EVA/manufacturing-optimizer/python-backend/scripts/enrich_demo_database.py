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
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

SEED_VERSION = "2026-12-demo-schedule-v2"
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
            return {
                "status": "already_current",
                "operations": int(conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]),
                "in_progress": int(conn.execute("SELECT COUNT(*) FROM operations WHERE status='in_progress'").fetchone()[0]),
                "blocked": int(conn.execute("SELECT COUNT(*) FROM operations WHERE status='blocked'").fetchone()[0]),
                "schedule": int(conn.execute("SELECT COUNT(*) FROM brigade_schedule").fetchone()[0]),
                "groups": int(conn.execute("SELECT COUNT(*) FROM brigade_groups").fetchone()[0]),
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

        return {
            "status": "updated",
            "operations": int(conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]),
            "in_progress": int(conn.execute("SELECT COUNT(*) FROM operations WHERE status='in_progress'").fetchone()[0]),
            "blocked": int(conn.execute("SELECT COUNT(*) FROM operations WHERE status='blocked'").fetchone()[0]),
            "schedule": schedule_count,
            "groups": groups_created_or_reused,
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
