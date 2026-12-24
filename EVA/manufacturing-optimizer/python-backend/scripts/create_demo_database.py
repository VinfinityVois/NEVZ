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
REFERENCE_DAY = date.today()
HISTORICAL_DAYS = 14
PLANNING_HORIZON_DAYS = 90

# По две специализированные бригады на каждый из шести постов.
BRIGADES = [
    ("Бригада тележечного оборудования", "Монтаж и обслуживание тележечных узлов", 8, 0.94, "high"),
    ("Бригада механической сборки", "Механическая сборка и подгонка узлов", 10, 0.91, "high"),
    ("Бригада электрического монтажа", "Электромонтаж и подключение оборудования", 8, 0.96, "critical"),
    ("Бригада пневматики", "Пневматические системы и трубопроводы", 6, 0.89, "medium"),
    ("Бригада ОТК", "Контроль качества и приемочные испытания", 5, 0.98, "critical"),
    ("Бригада отделочных работ", "Подготовка и отделка поверхностей", 7, 0.87, "medium"),
    ("Бригада сборки тележек", "Вторая сменная команда сборки тележечных узлов", 8, 0.92, "high"),
    ("Бригада механической обработки", "Токарная, фрезерная обработка и подгонка", 8, 0.90, "high"),
    ("Бригада кабельных систем", "Кабельные трассы, жгуты и электрические соединения", 8, 0.93, "critical"),
    ("Бригада гидравлики", "Гидравлические узлы, трубопроводы и испытания", 6, 0.90, "medium"),
    ("Бригада испытаний", "Функциональные и приемочные испытания", 6, 0.97, "critical"),
    ("Бригада маркировки и упаковки", "Маркировка, комплектование и финальная подготовка", 6, 0.89, "medium"),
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
    "Баранов Андрей Михайлович", "Борисов Кирилл Сергеевич", "Волков Дмитрий Павлович",
    "Гончаров Игорь Алексеевич", "Гусев Роман Викторович", "Данилов Артём Сергеевич",
    "Дорофеев Павел Николаевич", "Зорин Михаил Игоревич", "Карпов Денис Олегович",
    "Киселёв Евгений Андреевич", "Комаров Никита Валерьевич", "Крылов Олег Сергеевич",
    "Макаров Матвей Викторович", "Медведев Алексей Юрьевич", "Назаров Тимур Павлович",
    "Осипов Сергей Ильич", "Панфилов Арсений Максимович", "Рыбаков Владислав Петрович",
    "Савельев Максим Евгеньевич", "Сидоров Кирилл Дмитриевич", "Смирнов Даниил Андреевич",
    "Тарасов Иван Валерьевич", "Федоров Антон Сергеевич", "Яковлев Артём Олегович",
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
    """Шесть непрерывных четырехчасовых смен с короткими перерывами."""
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
    plant = {
        "timezone": "Europe/Moscow",
        "shifts_by_weekday": {str(day): shifts for day in range(7)},
        "exceptions": {},
    }
    clone = lambda value: json.loads(json.dumps(value, ensure_ascii=False))
    return {
        "plant_calendar": plant,
        "post_calendars": {str(post): clone(plant) for post in range(1, 7)},
        "brigade_calendars": {str(brigade): clone(plant) for brigade in range(1, len(BRIGADES) + 1)},
        "equipment_calendars": {},
        "maintenance": [
            {"resource_key": "post:3", "start": (datetime.combine(REFERENCE_DAY + timedelta(days=8), datetime.min.time()) + timedelta(hours=8)).isoformat(), "end": (datetime.combine(REFERENCE_DAY + timedelta(days=8), datetime.min.time()) + timedelta(hours=10)).isoformat()},
            {"resource_key": "brigade:4", "start": (datetime.combine(REFERENCE_DAY + timedelta(days=15), datetime.min.time()) + timedelta(hours=16)).isoformat(), "end": (datetime.combine(REFERENCE_DAY + timedelta(days=15), datetime.min.time()) + timedelta(hours=18)).isoformat()},
        ],
        "hours_per_day": None,
        "planning_horizon_days": PLANNING_HORIZON_DAYS,
        "inherit_plant_calendar_for_brigades": False,
        "allow_brigade_reassignment": True,
        "operation_policies": {},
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
                ("planning_horizon_days", str(PLANNING_HORIZON_DAYS)),
                ("shift_count", "6"),
                ("description", f"Синтетический сценарий NEVZ: 6 постов × 6 смен, 12 бригад, 48 работников; {HISTORICAL_DAYS} дней истории и {PLANNING_HORIZON_DAYS} дней плана; не является фактической производственной статистикой НЭВЗ."),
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
        workers_by_brigade = {brigade_id: [] for brigade_id in brigade_ids.values()}
        for index, name in enumerate(WORKER_NAMES):
            brigade_name = brigade_names[index % len(brigade_names)]
            brigade_id = brigade_ids[brigade_name]
            brigade_profiles = {
                "Бригада тележечного оборудования": ("Слесарь-монтажник", ["тележечное оборудование", "монтаж"]),
                "Бригада механической сборки": ("Слесарь-сборщик", ["механическая сборка", "подгонка"]),
                "Бригада электрического монтажа": ("Электромонтажник", ["электромонтаж", "электрические испытания"]),
                "Бригада пневматики": ("Слесарь-монтажник", ["пневматика", "трубопроводы"]),
                "Бригада ОТК": ("Контролер ОТК", ["контроль качества", "испытания"]),
                "Бригада отделочных работ": ("Отделочник", ["подготовка поверхности", "отделка"]),
                "Бригада сборки тележек": ("Слесарь-сборщик", ["сборка тележек", "ходовые части"]),
                "Бригада механической обработки": ("Оператор станков", ["токарная обработка", "фрезерование"]),
                "Бригада кабельных систем": ("Электромонтажник", ["кабельные системы", "электрические жгуты"]),
                "Бригада гидравлики": ("Слесарь-гидравлик", ["гидравлика", "герметичность"]),
                "Бригада испытаний": ("Инженер-испытатель", ["функциональные испытания", "приемка"]),
                "Бригада маркировки и упаковки": ("Комплектовщик", ["маркировка", "упаковка"]),
            }
            position, skills = brigade_profiles[brigade_name]
            status = "busy" if index % 5 == 0 else ("online" if index % 5 in (1, 2) else "offline")
            worker_cursor = conn.execute(
                """INSERT INTO workers(name, position, role, brigade_id, skills, status,
                   login, password, is_brigadier) VALUES (?, ?, 'worker', ?, ?, ?, NULL, NULL, ?)""",
                (name, position, brigade_id, json.dumps(skills, ensure_ascii=False),
                 status, 1 if index % 4 == 0 else 0),
            )
            workers_by_brigade[brigade_id].append(worker_cursor.lastrowid)

        # Группы и связи нужны для проверки UI управления ресурсами.
        group_specs = [
            ("Группа тележечного оборудования", "Две пары бригад постов 1–2", [brigade_names[0], brigade_names[6], brigade_names[1], brigade_names[7]]),
            ("Группа монтажа систем", "Электромонтаж, кабельные системы, пневматика и гидравлика", [brigade_names[2], brigade_names[8], brigade_names[3], brigade_names[9]]),
            ("Группа контроля и отделки", "ОТК, испытания, отделка и маркировка", [brigade_names[4], brigade_names[10], brigade_names[5], brigade_names[11]]),
        ]
        for group_name, group_description, members in group_specs:
            group_cursor = conn.execute(
                "INSERT INTO brigade_groups(name, description) VALUES (?, ?)",
                (group_name, group_description),
            )
            group_id = group_cursor.lastrowid
            conn.executemany(
                "INSERT INTO brigade_group_members(group_id, brigade_id) VALUES (?, ?)",
                [(group_id, brigade_ids[brigade_name]) for brigade_name in members],
            )

        # Несколько отдельных задач и записей расписания для старого рабочего места бригады.
        for brigade_id in range(1, len(BRIGADES) + 1):
            worker_id = workers_by_brigade[brigade_id][0]
            conn.execute(
                """INSERT INTO brigade_tasks(
                    brigade_id, title, description, priority, status, task_type,
                    assigned_worker_id, due_date, estimated_hours, actual_hours
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    brigade_id, f"Контрольный обход бригады №{brigade_id}",
                    "СИНТЕТИЧЕСКАЯ ДЕМО-ЗАДАЧА. Проверка интерфейса задач.",
                    "high", "completed" if brigade_id % 3 == 0 else "in_progress",
                    "main", worker_id, (REFERENCE_DAY + timedelta(days=1)).isoformat(),
                    2.0, 1.0 if brigade_id % 3 == 0 else 0.8,
                ),
            )
            conn.execute(
                """INSERT INTO brigade_schedule(
                    brigade_id, title, description, scheduled_date, due_date,
                    priority, priority_order, status, assigned_worker_id,
                    estimated_hours, actual_hours
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    brigade_id, f"Плановая проверка оборудования · бригада {brigade_id}",
                    "СИНТЕТИЧЕСКАЯ ДЕМО-ЗАПИСЬ расписания.",
                    REFERENCE_DAY.isoformat(), (REFERENCE_DAY + timedelta(days=1)).isoformat(),
                    "medium", 2, "pending", worker_id, 1.5, 0.0,
                ),
            )

        # Базовый тестовый план: шесть постов и шесть четырехчасовых смен.
        # 14 дней истории дают 504 синтетических факта; 90 дней вперед —
        # 3 240 открытых операций. Скрипт enrich_demo_database.py затем
        # переводит 16 операций в работу и 8 в блокировку для UI-тестирования.
        columns = {row[1] for row in conn.execute("PRAGMA table_info(operations)")}
        if "shift_id" not in columns:
            conn.execute("ALTER TABLE operations ADD COLUMN shift_id TEXT")
        operation_number = 200000
        previous_by_post = {post: None for post in range(1, 7)}
        brigade_pairs_by_post = {
            1: (brigade_ids["Бригада тележечного оборудования"], brigade_ids["Бригада сборки тележек"]),
            2: (brigade_ids["Бригада механической сборки"], brigade_ids["Бригада механической обработки"]),
            3: (brigade_ids["Бригада электрического монтажа"], brigade_ids["Бригада кабельных систем"]),
            4: (brigade_ids["Бригада пневматики"], brigade_ids["Бригада гидравлики"]),
            5: (brigade_ids["Бригада ОТК"], brigade_ids["Бригада испытаний"]),
            6: (brigade_ids["Бригада отделочных работ"], brigade_ids["Бригада маркировки и упаковки"]),
        }
        for day_index in range(-HISTORICAL_DAYS, PLANNING_HORIZON_DAYS):
            work_date = REFERENCE_DAY + timedelta(days=day_index)
            for shift_index in range(6):
                shift_start = datetime.combine(work_date, datetime.min.time()) + timedelta(hours=shift_index * 4)
                for post in range(1, 7):
                    number = operation_number
                    operation_number += 1
                    previous_number = previous_by_post[post]
                    is_completed = day_index < 0
                    is_in_progress = day_index == 0 and shift_index == 0 and post in (2, 4, 5)

                    # Вариативность нужна для проверки загрузки, очередей и аналитических графиков.
                    assigned_brigade_id = brigade_pairs_by_post[post][shift_index % 2]
                    people_count = rng.choice((2, 3, 4))
                    duration_hours = round(rng.uniform(2.4, 3.8), 2)
                    labor_hours = round(duration_hours * people_count, 2)
                    time_reserve = round(rng.uniform(0.35, 1.8), 2)

                    actual_start_offset = rng.choice((0, 5, 10, 15))
                    actual_extra_minutes = rng.choice((0, 5, 10, 20, 30, 45))
                    actual_start = (
                        shift_start + timedelta(minutes=actual_start_offset)
                        if is_completed or is_in_progress else None
                    )
                    actual_end = (
                        actual_start + timedelta(hours=duration_hours, minutes=actual_extra_minutes)
                        if is_completed and actual_start else None
                    )

                    # Заполняем обе стороны цепочки зависимостей.
                    if previous_number is not None:
                        conn.execute(
                            "UPDATE operations SET next_ops = ? WHERE op_number = ?",
                            (json.dumps([number]), previous_number),
                        )

                    title = [
                        "Подготовка узла", "Механическая сборка", "Монтаж электрических систем",
                        "Монтаж пневматики", "Контроль качества", "Финишная сборка и приемка"
                    ][post - 1]
                    priority = "critical" if post in (3, 5) else "high" if post in (1, 2, 4) else "medium"
                    note = "СИНТЕТИЧЕСКИЕ ДЕМО-ДАННЫЕ. Не является фактической статистикой НЭВЗ."
                    planned_end = shift_start + timedelta(hours=duration_hours)
                    conn.execute(
                        """INSERT INTO operations(
                            post, op_number, prev_ops, next_ops, name, drawing, labor_hours,
                            people_count, duration, brigade_id, location, time_reserve, status,
                            priority, start_date, end_date, actual_start, actual_end,
                            assigned_workers, notes, shift_id
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            post, number,
                            json.dumps([previous_number] if previous_number is not None else []),
                            "[]", f"{title} · {work_date.isoformat()} · смена {shift_index + 1}",
                            f"NEVZ-DEMO-POST-{post}", labor_hours, people_count, duration_hours, assigned_brigade_id,
                            f"Производственный сектор {post}", time_reserve,
                            "completed" if is_completed else ("in_progress" if is_in_progress else "pending"), priority,
                            shift_start.isoformat(timespec="seconds"),
                            planned_end.isoformat(timespec="seconds"),
                            actual_start.isoformat(timespec="seconds") if actual_start else None,
                            actual_end.isoformat(timespec="seconds") if actual_end else None,
                            json.dumps(
                                rng.sample(workers_by_brigade[assigned_brigade_id], k=min(people_count, len(workers_by_brigade[assigned_brigade_id])))
                                if is_in_progress else [],
                            ), note, f"S{shift_index + 1}",
                        ),
                    )
                    previous_by_post[post] = number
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
            planned_end = datetime.fromisoformat(row["end_date"])
            actual_end = datetime.fromisoformat(row["actual_end"])
            conn.execute(
                "INSERT INTO demo_training_labels(op_number, actual_delay_days, source) VALUES (?, ?, 'synthetic_demo')",
                (row["op_number"], (actual_end - planned_end).total_seconds() / 86400.0),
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
            "posts": conn.execute("SELECT COUNT(DISTINCT post) FROM operations").fetchone()[0],
            "shift_slots": conn.execute("SELECT COUNT(DISTINCT shift_id) FROM operations").fetchone()[0],
            "planning_days": conn.execute("SELECT COUNT(DISTINCT substr(start_date,1,10)) FROM operations").fetchone()[0],
            "workers": conn.execute("SELECT COUNT(*) FROM workers").fetchone()[0],
            "operations": conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0],
            "completed_with_actual_end": conn.execute(
                "SELECT COUNT(*) FROM operations WHERE status='completed' AND actual_end IS NOT NULL"
            ).fetchone()[0],
            "in_progress": conn.execute("SELECT COUNT(*) FROM operations WHERE status='in_progress'").fetchone()[0],
            "pending": conn.execute("SELECT COUNT(*) FROM operations WHERE status='pending'").fetchone()[0],
            "brigade_groups": conn.execute("SELECT COUNT(*) FROM brigade_groups").fetchone()[0],
            "brigade_tasks": conn.execute("SELECT COUNT(*) FROM brigade_tasks").fetchone()[0],
            "brigade_schedule": conn.execute("SELECT COUNT(*) FROM brigade_schedule").fetchone()[0],
            "training_labels": conn.execute("SELECT COUNT(*) FROM demo_training_labels").fetchone()[0],
        }
        print("[OK] Изолированная демонстрационная БД создана:")
        print(f"     {DEMO_DB}")
        for key, value in counts.items():
            print(f"     {key}: {value}")
        print(f"     calendar_config: {DEMO_CALENDAR}")
        print(f"     Горизонт: {HISTORICAL_DAYS} дней истории + {PLANNING_HORIZON_DAYS} дней плана; 6 постов × 6 смен; 12 бригад × 4 сотрудника")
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
