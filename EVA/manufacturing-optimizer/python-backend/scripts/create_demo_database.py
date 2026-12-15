#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Создание изолированной демонстрационной БД NEVZ.

Рабочая manufacturing.db не открывается и не изменяется.
Запуск из python-backend:
    .venv\\Scripts\\python.exe scripts\\create_demo_database.py
    .venv\\Scripts\\python.exe scripts\\create_demo_database.py --reset
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

# Используем ту же схему, что и рабочий backend, но отдельное подключение к файлу.
BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))
from db_unified import SQL_CREATE_TABLES  # noqa: E402

DEMO_DIR = BASE_DIR / "data" / "demo"
DEMO_DB = DEMO_DIR / "manufacturing_demo.db"
DEMO_CALENDAR = DEMO_DIR / "production_calendar.json"
REFERENCE_DAY = date(2026, 12, 15)

BRIGADES = [
    ("Бригада тележечного оборудования", "Монтаж и обслуживание тележечных узлов", 8, 0.94, "high"),
    ("Бригада механической сборки", "Механическая сборка и подгонка узлов", 10, 0.91, "high"),
    ("Бригада электрического монтажа", "Электромонтаж и подключение оборудования", 8, 0.96, "critical"),
    ("Бригада пневматики", "Пневматические системы и трубопроводы", 6, 0.89, "medium"),
    ("Бригада ОТК", "Контроль качества и приемочные испытания", 5, 0.98, "critical"),
    ("Бригада отделочных работ", "Подготовка и отделка поверхностей", 7, 0.87, "medium"),
]

WORKER_NAMES = [
    "Андреев Илья Сергеевич", "Белов Максим Олегович", "Васильев Павел Игоревич",
    "Громов Артём Николаевич", "Демидов Кирилл Андреевич", "Егоров Денис Павлович",
    "Жуков Роман Викторович", "Зайцев Михаил Сергеевич", "Ильин Алексей Дмитриевич",
    "Калинин Иван Олегович", "Лебедев Никита Андреевич", "Морозов Сергей Петрович",
    "Никитин Антон Евгеньевич", "Орлов Дмитрий Максимович", "Павлов Егор Ильич",
    "Романов Владислав Сергеевич", "Соколов Тимофей Андреевич", "Титов Арсений Олегович",
    "Уваров Константин Игоревич", "Фомин Ярослав Денисович", "Харитонов Олег Петрович",
    "Цветков Матвей Сергеевич", "Чернов Владимир Андреевич", "Широков Евгений Павлович",
]

OPERATION_TEMPLATES = [
    (1, "Входной контроль комплектующих", "ОТК", 3.0, 2, 1.5, "high", "Контроль качества"),
    (1, "Подготовка тележечного узла", "ТБ", 12.0, 3, 4.0, "high", "Участок тележек"),
    (2, "Разборка и дефектация узла", "МР", 18.0, 3, 6.0, "critical", "Сборочный пост"),
    (2, "Механическая обработка деталей", "МР", 24.0, 4, 6.0, "high", "Механический участок"),
    (3, "Монтаж кронштейнов и крепежа", "КШ", 10.0, 2, 5.0, "medium", "Сборочный пост"),
    (3, "Прокладка электрических жгутов", "ЭЛ", 16.0, 3, 5.3, "high", "Электромонтажный пост"),
    (4, "Монтаж пневматических магистралей", "ПН", 14.0, 2, 7.0, "high", "Пневматический пост"),
    (4, "Подключение и проверка цепей", "ЭЛ", 12.0, 2, 6.0, "critical", "Электромонтажный пост"),
    (5, "Контроль момента затяжки", "ОТК", 4.0, 2, 2.0, "high", "Контрольный пост"),
    (5, "Функциональные испытания узла", "ОТК", 8.0, 3, 2.7, "critical", "Испытательный пост"),
    (6, "Подготовка поверхности", "ОТД", 10.0, 2, 5.0, "low", "Отделочный участок"),
    (6, "Финишная приемка и маркировка", "ОТК", 3.0, 2, 1.5, "medium", "Контрольный пост"),
]

def build_demo_calendar_config() -> dict:
    """Реалистичный трехсменный календарь; JSON хранится рядом с demo SQLite."""
    day_shift = {
        "id": "day", "name": "Дневная", "start": "07:00", "end": "15:30",
        "breaks": [{"start_minute": 240, "end_minute": 270}],
    }
    evening_shift = {
        "id": "evening", "name": "Вечерняя", "start": "15:30", "end": "00:00",
        "breaks": [{"start_minute": 240, "end_minute": 270}],
    }
    night_shift = {
        "id": "night", "name": "Ночная", "start": "00:00", "end": "07:00",
        "breaks": [{"start_minute": 180, "end_minute": 210}],
    }
    saturday_shift = {
        "id": "saturday-day", "name": "Субботняя", "start": "07:00", "end": "13:00",
        "breaks": [{"start_minute": 180, "end_minute": 210}],
    }
    plant = {
        "timezone": "Europe/Moscow",
        "shifts_by_weekday": {
            str(day): [day_shift, evening_shift, night_shift] for day in range(5)
        } | {"5": [saturday_shift]},
        "exceptions": {
            "2026-12-31": None,
            "2027-01-01": None,
            "2027-01-02": [saturday_shift],
        },
    }
    clone = lambda value: json.loads(json.dumps(value, ensure_ascii=False))
    return {
        "plant_calendar": plant,
        "post_calendars": {str(post): clone(plant) for post in range(1, 7)},
        "brigade_calendars": {str(brigade): clone(plant) for brigade in range(1, 7)},
        "equipment_calendars": {},
        "maintenance": [
            {
                "resource_key": "post:3",
                "start": "2026-12-20T08:00",
                "end": "2026-12-20T14:00",
            },
            {
                "resource_key": "brigade:4",
                "start": "2026-12-22T15:30",
                "end": "2026-12-22T19:30",
            },
        ],
        "hours_per_day": None,
        "planning_horizon_days": 90,
        "inherit_plant_calendar_for_brigades": False,
        "allow_brigade_reassignment": True,
        "operation_policies": {
            "1008": {"interruption_policy": "phase_boundary", "phases_hours": [2.0, 2.0, 2.0]},
            "1010": {"interruption_policy": "phase_boundary", "phases_hours": [1.5, 1.2]},
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Создать изолированную демонстрационную БД NEVZ")
    parser.add_argument("--reset", action="store_true", help="пересоздать только manufacturing_demo.db")
    args = parser.parse_args()

    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    if DEMO_DB.exists() and not args.reset:
        print(f"[STOP] Демобаза уже существует: {DEMO_DB}")
        print("Для пересоздания именно демобазы повторите запуск с --reset.")
        return 2
    if DEMO_DB.exists():
        DEMO_DB.unlink()
    if args.reset and DEMO_CALENDAR.exists():
        DEMO_CALENDAR.unlink()

    rng = random.Random(20261215)
    conn = sqlite3.connect(str(DEMO_DB))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        for table_sql in SQL_CREATE_TABLES.values():
            conn.execute(table_sql)

        conn.execute("""CREATE TABLE demo_metadata (
            key TEXT PRIMARY KEY, value TEXT NOT NULL
        )""")
        conn.executemany(
            "INSERT INTO demo_metadata(key, value) VALUES (?, ?)",
            [
                ("dataset_type", "synthetic_demo"),
                ("generated_at", datetime.now().isoformat(timespec="seconds")),
                ("reference_day", REFERENCE_DAY.isoformat()),
                ("description", "Синтетический сценарий NEVZ; не является фактической производственной статистикой."),
            ],
        )

        brigade_ids = {}
        for name, description, capacity, efficiency, importance in BRIGADES:
            cur = conn.execute(
                """INSERT INTO brigades(name, description, current_load, max_capacity,
                   efficiency_rating, importance) VALUES (?, ?, 0, ?, ?, ?)""",
                (name, description, capacity, efficiency, importance),
            )
            brigade_ids[name] = cur.lastrowid

        brigade_names = list(brigade_ids)
        for index, name in enumerate(WORKER_NAMES):
            brigade_name = brigade_names[index % len(brigade_names)]
            brigade_id = brigade_ids[brigade_name]
            position = (
                "Контролер ОТК" if brigade_name.endswith("ОТК") else
                "Электромонтажник" if "электрического" in brigade_name else
                "Слесарь-сборщик" if "сборки" in brigade_name else
                "Слесарь-монтажник"
            )
            skills = {
                "Бригада тележечного оборудования": ["тележечное оборудование", "монтаж"],
                "Бригада механической сборки": ["механическая сборка", "подгонка"],
                "Бригада электрического монтажа": ["электромонтаж", "электрические испытания"],
                "Бригада пневматики": ["пневматика", "трубопроводы"],
                "Бригада ОТК": ["контроль качества", "испытания"],
                "Бригада отделочных работ": ["подготовка поверхности", "отделка"],
            }[brigade_name]
            status = "busy" if index % 5 == 0 else ("online" if index % 5 in (1, 2) else "offline")
            conn.execute(
                """INSERT INTO workers(name, position, role, brigade_id, skills, status,
                   login, password, is_brigadier) VALUES (?, ?, 'worker', ?, ?, ?, NULL, NULL, ?)""",
                (name, position, brigade_id, json.dumps(skills, ensure_ascii=False),
                 status, 1 if index % 4 == 0 else 0),
            )

        # 6 независимых технологических цепочек, по 12 операций в каждой.
        # Первые 7 операций каждой цепочки — завершённая история с actual_start/actual_end.
        operation_id_by_number = {}
        op_number = 1001
        completed_count = 0
        for chain_index in range(6):
            previous_number = None
            chain_start = date(2026, 9, 1) + timedelta(days=chain_index * 2)
            for step_index, (post, title, brigade_code, labor, people, duration,
                             priority, location) in enumerate(OPERATION_TEMPLATES):
                number = op_number
                op_number += 1
                code_to_brigade = {
                    "ТБ": "Бригада тележечного оборудования",
                    "МР": "Бригада механической сборки",
                    "КШ": "Бригада механической сборки",
                    "ЭЛ": "Бригада электрического монтажа",
                    "ПН": "Бригада пневматики",
                    "ОТК": "Бригада ОТК",
                    "ОТД": "Бригада отделочных работ",
                }
                brigade_id = brigade_ids[code_to_brigade[brigade_code]]
                is_completed = step_index < 7
                planned_start = chain_start + timedelta(days=step_index * 2)
                planned_end = planned_start + timedelta(days=max(1, round(duration / 8)))
                delay_days = rng.choice([-1, 0, 0, 1, 2, 3]) if is_completed else 0
                actual_start = planned_start + timedelta(days=rng.choice([-1, 0, 0, 1])) if is_completed else None
                actual_end = planned_end + timedelta(days=delay_days) if is_completed else None
                status = "completed" if is_completed else ("in_progress" if step_index == 7 else "pending")
                prev_ops = [previous_number] if previous_number is not None else []
                next_ops = [number + 1] if step_index < len(OPERATION_TEMPLATES) - 1 else []
                note = "СИНТЕТИЧЕСКИЕ ДЕМО-ДАННЫЕ. Не использовать как фактический отчет." 
                conn.execute(
                    """INSERT INTO operations(
                        post, op_number, prev_ops, next_ops, name, drawing, labor_hours,
                        people_count, duration, brigade_id, location, time_reserve, status,
                        priority, start_date, end_date, actual_start, actual_end, assigned_workers, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        post, number, json.dumps(prev_ops), json.dumps(next_ops),
                        f"{title} · заказ ДЕМО-{chain_index + 1:02d}", f"NEVZ-DEMO-{post:02d}",
                        labor, people, duration, brigade_id, location,
                        round(rng.uniform(0.5, 4.0), 1), status, priority,
                        planned_start.isoformat(), planned_end.isoformat(),
                        actual_start.isoformat() if actual_start else None,
                        actual_end.isoformat() if actual_end else None,
                        "[]", note,
                    ),
                )
                operation_id_by_number[number] = conn.execute(
                    "SELECT id FROM operations WHERE op_number = ?", (number,)
                ).fetchone()[0]
                if is_completed:
                    completed_count += 1
                previous_number = number

        # Создаем связанный набор фактов для анализа, но помечаем его как синтетический.
        conn.execute(
            """CREATE TABLE IF NOT EXISTS demo_training_labels (
                op_number INTEGER PRIMARY KEY,
                actual_delay_days REAL NOT NULL,
                source TEXT NOT NULL CHECK(source = 'synthetic_demo')
            )"""
        )
        for row in conn.execute(
            """SELECT op_number, start_date, end_date, actual_end
               FROM operations WHERE status = 'completed' AND actual_end IS NOT NULL"""
        ).fetchall():
            planned_end = date.fromisoformat(row["end_date"])
            actual_end = date.fromisoformat(row["actual_end"])
            conn.execute(
                "INSERT INTO demo_training_labels(op_number, actual_delay_days, source) VALUES (?, ?, 'synthetic_demo')",
                (row["op_number"], (actual_end - planned_end).days),
            )

        # Обновляем загрузку бригад по фактическому числу активных назначенных операций.
        conn.execute("""
            UPDATE brigades
               SET current_load = MIN(100, (
                   SELECT COUNT(*) * 18.0 FROM operations
                    WHERE operations.brigade_id = brigades.id
                      AND operations.status IN ('pending', 'in_progress')
               ))
        """)
        conn.commit()

        # Конфигурация календаря лежит рядом с демобазой, поэтому при
        # NEVZ_DB_PATH переключаются одновременно SQLite и календарные профили.
        DEMO_CALENDAR.write_text(
            json.dumps(build_demo_calendar_config(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        counts = {
            "brigades": conn.execute("SELECT COUNT(*) FROM brigades").fetchone()[0],
            "workers": conn.execute("SELECT COUNT(*) FROM workers").fetchone()[0],
            "operations": conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0],
            "completed_with_actual_end": conn.execute(
                "SELECT COUNT(*) FROM operations WHERE status='completed' AND actual_end IS NOT NULL"
            ).fetchone()[0],
            "training_labels": conn.execute("SELECT COUNT(*) FROM demo_training_labels").fetchone()[0],
        }
        print("[OK] Изолированная демонстрационная БД создана:")
        print(f"     {DEMO_DB}")
        for key, value in counts.items():
            print(f"     {key}: {value}")
        print(f"     calendar_config: {DEMO_CALENDAR}")
        print("     Тип данных: synthetic_demo (синтетические, не производственные факты)")
        print("     Рабочая manufacturing.db не затрагивалась.")
        return 0
    except Exception:
        conn.rollback()
        conn.close()
        if DEMO_DB.exists():
            DEMO_DB.unlink()
        raise
    finally:
        try:
            conn.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
