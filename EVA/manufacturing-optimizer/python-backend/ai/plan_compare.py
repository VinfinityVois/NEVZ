"""
plan_compare.py — метрики плана, сравнение до/после в %, горизонты, импорт ЖЦ из Excel.

Резервы (float) считаются в cpm/critical_path.py:
  Total Float TF = LS - ES = LF - EF
  Free Float  FF = min(ES successors) - EF  (или TF, если нет successors)
  is_critical  ⇔  |TF| < 1e-6

Этот модуль НЕ пересчитывает CPM — берёт готовый plan из AIEngine / Scheduler
и строит сводки + процентные дельты.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from copy import deepcopy
import io
import logging
import re

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Горизонты планирования (дни от start_date)
# ---------------------------------------------------------------------------
HORIZON_DAYS: Dict[str, int] = {
    "day": 1,
    "week": 7,
    "month": 30,
    "quarter": 90,       # три месяца
    "three_months": 90,  # алиас
    "half_year": 182,
    "year": 365,
}

HORIZON_ALIASES = {
    "день": "day",
    "неделя": "week",
    "месяц": "month",
    "квартал": "quarter",
    "3месяца": "quarter",
    "три_месяца": "quarter",
    "полгода": "half_year",
    "год": "year",
}


def normalize_horizon(horizon: Optional[str]) -> str:
    if not horizon:
        return "year"
    h = str(horizon).strip().lower().replace(" ", "_").replace("-", "_")
    h = HORIZON_ALIASES.get(h, h)
    if h not in HORIZON_DAYS:
        logger.warning("Unknown horizon %r, fallback year", horizon)
        return "year"
    return h


def horizon_window(
    horizon: str,
    start_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Окно планирования: start / end / days."""
    h = normalize_horizon(horizon)
    days = HORIZON_DAYS[h]
    if start_date:
        try:
            start = datetime.fromisoformat(start_date.replace("Z", "")[:10])
        except Exception:
            start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=days)
    return {
        "horizon": h,
        "days": days,
        "start_date": start.strftime("%Y-%m-%d"),
        "end_date": end.strftime("%Y-%m-%d"),
    }


def filter_tasks_by_horizon(
    tasks: List[Dict[str, Any]],
    horizon: str,
    start_date: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Оставляет задачи, пересекающие окно горизонта.
    Если у задачи нет дат — оставляем (не теряем граф); фильтр мягкий.
    """
    win = horizon_window(horizon, start_date)
    try:
        w0 = datetime.fromisoformat(win["start_date"])
        w1 = datetime.fromisoformat(win["end_date"])
    except Exception:
        return list(tasks)

    out: List[Dict] = []
    for t in tasks:
        s = t.get("start_date") or t.get("planned_start") or t.get("es_date")
        e = t.get("end_date") or t.get("planned_end") or t.get("ef_date")
        # относительные дни ES/EF после CPM
        es = t.get("es")
        ef = t.get("ef")
        if s or e:
            try:
                ts = datetime.fromisoformat(str(s)[:10]) if s else None
                te = datetime.fromisoformat(str(e)[:10]) if e else ts
                if ts is None and te is None:
                    out.append(t)
                    continue
                if ts is None:
                    ts = te
                if te is None:
                    te = ts
                # пересечение интервалов
                if te >= w0 and ts <= w1:
                    out.append(t)
            except Exception:
                out.append(t)
        elif es is not None or ef is not None:
            # дни от старта проекта
            try:
                es_f = float(es if es is not None else 0)
                ef_f = float(ef if ef is not None else es_f)
                if ef_f >= 0 and es_f <= win["days"]:
                    out.append(t)
            except Exception:
                out.append(t)
        else:
            out.append(t)
    return out if out else list(tasks)


# ---------------------------------------------------------------------------
# Метрики плана (для сводки и %)
# ---------------------------------------------------------------------------
def _num(x: Any, default: float = 0.0) -> float:
    try:
        if x is None:
            return default
        return float(x)
    except Exception:
        return default


def _first_present(data: Dict[str, Any], keys: List[str]) -> Any:
    for key in keys:
        value = data.get(key)
        if value is not None and value != "":
            return value
    return None


def _task_interval(task: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    """Возвращает интервал задачи в днях относительно начала плана."""
    start = _first_present(task, ["start_day", "es"])
    end = _first_present(task, ["end_day", "ef"])
    if start is not None:
        try:
            start_value = float(start)
            end_value = float(end) if end is not None else None
            if end_value is None:
                duration = _first_present(task, ["duration_days", "duration"])
                end_value = start_value + max(_num(duration), 0.0)
            if end_value >= start_value:
                return start_value, end_value
        except (TypeError, ValueError):
            pass

    start_text = _first_present(task, ["start", "start_date", "planned_start", "es_date"])
    end_text = _first_present(task, ["end", "end_date", "planned_end", "ef_date"])
    if start_text is None and end_text is None:
        return None
    try:
        start_dt = datetime.fromisoformat(str(start_text).replace("Z", "+00:00")) if start_text else None
        end_dt = datetime.fromisoformat(str(end_text).replace("Z", "+00:00")) if end_text else None
        if start_dt is None:
            start_dt = end_dt
        if end_dt is None:
            duration = _first_present(task, ["duration_days", "duration"])
            end_dt = start_dt + timedelta(days=max(_num(duration), 0.0))
        elif len(str(end_text).strip()) == 10:
            # Дата без времени трактуется как полный календарный день.
            end_dt = end_dt + timedelta(days=1)
        if start_dt is None or end_dt is None or end_dt < start_dt:
            return None
        return start_dt.timestamp() / 86400.0, end_dt.timestamp() / 86400.0
    except (TypeError, ValueError, OverflowError):
        return None


def _plan_duration_days(plan: Dict[str, Any], tasks: List[Dict[str, Any]]) -> Optional[float]:
    for value in (
        plan.get("total_duration_days"),
        plan.get("project_duration_days"),
        plan.get("project_duration"),
        (plan.get("cpm_stats") or {}).get("project_duration")
        if isinstance(plan.get("cpm_stats"), dict) else None,
    ):
        if value is not None:
            try:
                return round(max(float(value), 0.0), 4)
            except (TypeError, ValueError):
                continue

    intervals = [_task_interval(task) for task in tasks if isinstance(task, dict)]
    intervals = [item for item in intervals if item is not None]
    if intervals:
        return round(max(item[1] for item in intervals) - min(item[0] for item in intervals), 4)
    return None


def _post_metrics(tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Шесть постов в пределах общего временного окна сравниваемого плана."""
    all_intervals = [
        interval for task in tasks if isinstance(task, dict)
        for interval in [_task_interval(task)] if interval is not None
    ]
    all_intervals_known = bool(tasks) and len(all_intervals) == len(tasks)
    project_start = min((item[0] for item in all_intervals), default=None)
    project_end = max((item[1] for item in all_intervals), default=None)
    project_span = (
        max(0.0, project_end - project_start)
        if all_intervals_known and project_start is not None and project_end is not None else None
    )

    result = []
    for post_id in range(1, 7):
        post_tasks = [
            task for task in tasks
            if isinstance(task, dict)
            and str(task.get("post", task.get("post_id", ""))) == str(post_id)
        ]
        intervals = [
            interval for task in post_tasks
            for interval in [_task_interval(task)] if interval is not None
        ]
        work_days = 0.0
        for task in post_tasks:
            raw = _first_present(task, ["duration_days", "duration"])
            if raw is not None:
                work_days += max(_num(raw), 0.0)
            else:
                interval = _task_interval(task)
                if interval is not None:
                    work_days += max(0.0, interval[1] - interval[0])

        covered = 0.0
        overlap_days = 0.0
        if intervals:
            ordered = sorted(intervals, key=lambda item: (item[0], item[1]))
            union_start, union_end = ordered[0]
            for start, end in ordered[1:]:
                if start <= union_end:
                    union_end = max(union_end, end)
                else:
                    covered += union_end - union_start
                    union_start, union_end = start, end
            covered += union_end - union_start
            interval_work = sum(max(0.0, end - start) for start, end in ordered)
            overlap_days = max(0.0, interval_work - covered)

        idle = max(0.0, project_span - covered) if project_span is not None else None
        utilization = (
            covered / project_span * 100.0
            if project_span is not None and project_span > 1e-12
            else (0.0 if project_span == 0 else None)
        )
        result.append({
            "post": post_id,
            "operations_count": len(post_tasks),
            "scheduled_work_days": round(work_days, 4),
            "span_days": round(project_span, 4) if project_span is not None else None,
            "idle_days": round(idle, 4) if idle is not None else None,
            "utilization_pct": round(utilization, 2) if utilization is not None else None,
            "overlap_days": round(overlap_days, 4) if all_intervals_known else None,
            "intervals_known": all_intervals_known and len(intervals) == len(post_tasks),
        })
    return result

def extract_plan_metrics(plan: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Единая сводка из ответа build_plan / CPM без подмены отсутствующих данных нулями."""
    plan = plan or {}
    tasks = plan.get("tasks") or plan.get("scheduled_tasks") or []
    if not isinstance(tasks, list):
        tasks = []
    tasks = [task for task in tasks if isinstance(task, dict)]

    duration = _plan_duration_days(plan, tasks)
    crit_ids = (
        plan.get("critical_path_ids")
        or [
            task.get("id") for task in (plan.get("critical_path") or [])
            if isinstance(task, dict) and task.get("id") is not None
        ]
        or []
    )
    critical_path_known = "critical_path_ids" in plan or "critical_path" in plan
    crit_ids = [str(value) for value in crit_ids]

    floats = []
    zero_float = 0
    for task in tasks:
        raw = task.get("total_float")
        if raw is None:
            raw = task.get("time_reserve")
        if raw is None:
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        floats.append(value)
        if abs(value) < 1e-6:
            zero_float += 1

    gaps = plan.get("gaps")
    if isinstance(gaps, dict):
        gap_count = gaps.get("count")
        if gap_count is None:
            gap_count = len(gaps.get("gaps") or [])
    elif isinstance(gaps, list):
        gap_count = len(gaps)
    else:
        gap_count = None

    proposals = plan.get("bridge_proposals", plan.get("proposals"))
    if isinstance(proposals, dict):
        proposal_count = proposals.get("count")
        if proposal_count is None:
            proposal_count = len(proposals.get("proposals") or [])
    elif isinstance(proposals, list):
        proposal_count = len(proposals)
    else:
        proposal_count = None

    leveling = plan.get("leveling") or {}
    if not isinstance(leveling, dict):
        leveling = {}
    posts = _post_metrics(tasks)
    known_utilization = [
        item["utilization_pct"] for item in posts
        if item["utilization_pct"] is not None and item["operations_count"] > 0
    ]
    total_post_idle = (
        round(sum(item["idle_days"] for item in posts if item["idle_days"] is not None), 4)
        if any(item["idle_days"] is not None for item in posts) else None
    )
    resource_conflicts = plan.get("resource_conflicts_count")
    if resource_conflicts is None and (
        "post_conflicts" in plan or "brigade_conflicts" in plan
    ):
        resource_conflicts = (
            len(plan.get("post_conflicts") or [])
            + len(plan.get("brigade_conflicts") or [])
        )

    overdue_count = None
    overdue_known = False
    overdue = 0
    for task in tasks:
        due = _first_present(task, ["due_date", "deadline", "required_end", "target_end"])
        end = _first_present(task, ["end", "end_date", "planned_end"])
        if due is None or end is None:
            continue
        try:
            due_text = str(due).strip()
            end_text = str(end).strip()
            due_dt = datetime.fromisoformat(due_text.replace("Z", "+00:00"))
            end_dt = datetime.fromisoformat(end_text.replace("Z", "+00:00"))
            if len(due_text) == 10:
                due_dt += timedelta(days=1)
            if len(end_text) == 10:
                end_dt += timedelta(days=1)
            overdue += int(end_dt > due_dt)
            overdue_known = True
        except (TypeError, ValueError):
            continue
    if overdue_known:
        overdue_count = overdue

    raw_max_brigade_load = plan.get("max_brigade_load")
    if raw_max_brigade_load is None:
        raw_max_brigade_load = leveling.get("max_load")
    if raw_max_brigade_load is None and isinstance(plan.get("stats"), dict):
        raw_max_brigade_load = plan["stats"].get("max_brigade_load")

    return {
        "project_duration_days": duration,
        "tasks_count": len(tasks),
        "critical_tasks_count": len(crit_ids) if critical_path_known else (zero_float if floats else None),
        "critical_path_ids": crit_ids,
        "zero_float_count": zero_float if floats else None,
        "avg_total_float": round(sum(floats) / len(floats), 4) if floats else None,
        "min_total_float": round(min(floats), 4) if floats else None,
        "gaps_count": int(gap_count) if gap_count is not None else None,
        "bridge_proposals_count": int(proposal_count) if proposal_count is not None else None,
        "leveled": bool(leveling.get("leveled", plan.get("leveled", False))),
        "max_brigade_load": _num(raw_max_brigade_load) if raw_max_brigade_load is not None else None,
        "resource_conflicts_count": int(resource_conflicts) if resource_conflicts is not None else None,
        "overdue_tasks_count": overdue_count,
        "max_post_utilization_pct": round(max(known_utilization), 2) if known_utilization else None,
        "total_post_idle_days": total_post_idle,
        "posts": posts,
        "plan_id": plan.get("plan_id") or plan.get("id"),
        "plan_version": plan.get("version"),
        "generated_at": plan.get("generated_at"),
        "horizon": plan.get("horizon"),
        "formula_note": {
            "total_float": "TF = LS - ES = LF - EF",
            "critical": "is_critical ⇔ |TF| ≈ 0",
            "post_utilization": "covered post intervals / overall plan time window × 100%",
            "post_idle": "overall plan time window - covered post intervals",
        },
    }


def _task_changes(before: Dict[str, Any], after: Dict[str, Any]) -> List[Dict[str, Any]]:
    def task_map(plan: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        tasks = plan.get("tasks") or plan.get("scheduled_tasks") or []
        result = {}
        for task in tasks if isinstance(tasks, list) else []:
            if not isinstance(task, dict):
                continue
            key = task.get("id", task.get("op_number"))
            if key is not None:
                result[str(key)] = task
        return result

    old_tasks, new_tasks = task_map(before), task_map(after)
    changes = []
    for task_id in sorted(set(old_tasks) | set(new_tasks)):
        old = old_tasks.get(task_id)
        new = new_tasks.get(task_id)
        if old is None:
            changes.append({"task_id": task_id, "change_type": "added", "changes": {}})
            continue
        if new is None:
            changes.append({"task_id": task_id, "change_type": "removed", "changes": {}})
            continue
        fields = {}
        for field in ("post", "brigade_id", "start", "end", "start_day", "end_day"):
            old_value, new_value = old.get(field), new.get(field)
            if old_value != new_value:
                fields[field] = {"before": old_value, "after": new_value}
        if fields:
            changes.append({"task_id": task_id, "change_type": "modified", "changes": fields})
    return changes


def _pct_change(before: float, after: float) -> Optional[float]:
    """Процент изменения: (after - before) / |before| * 100. None если before=0."""
    if before is None or after is None:
        return None
    b, a = float(before), float(after)
    if abs(b) < 1e-12:
        if abs(a) < 1e-12:
            return 0.0
        return None  # нельзя делить
    return round((a - b) / abs(b) * 100.0, 2)


def compare_plans(
    before: Dict[str, Any],
    after: Dict[str, Any],
    *,
    labels: Tuple[str, str] = ("before", "after"),
) -> Dict[str, Any]:
    """Сравнивает планы по одинаковым метрикам и показывает изменения назначений."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("Оба плана должны быть объектами")

    before_is_metrics = "tasks" not in before and "scheduled_tasks" not in before
    after_is_metrics = "tasks" not in after and "scheduled_tasks" not in after
    m0 = before if before_is_metrics else extract_plan_metrics(before)
    m1 = after if after_is_metrics else extract_plan_metrics(after)

    metric_config = [
        ("project_duration_days", "Длительность цикла (дн)", "lower"),
        ("tasks_count", "Количество операций", "neutral"),
        ("critical_tasks_count", "Критические операции", "lower"),
        ("zero_float_count", "Операции без резерва", "lower"),
        ("gaps_count", "Разрывы цепочки", "lower"),
        ("bridge_proposals_count", "Предложения связей", "neutral"),
        ("max_brigade_load", "Максимальная загрузка бригады", "neutral"),
        ("avg_total_float", "Средний временной резерв (дн)", "higher"),
        ("max_post_utilization_pct", "Максимальная загрузка поста (%)", "neutral"),
        ("total_post_idle_days", "Суммарный простой постов (дн)", "lower"),
        ("resource_conflicts_count", "Конфликты ресурсов", "lower"),
        ("overdue_tasks_count", "Просроченные операции", "lower"),
    ]

    rows = []
    for key, label, direction in metric_config:
        old_value, new_value = m0.get(key), m1.get(key)
        if old_value is None and new_value is None:
            continue
        try:
            old_num = float(old_value) if old_value is not None else None
            new_num = float(new_value) if new_value is not None else None
        except (TypeError, ValueError):
            continue
        delta = round(new_num - old_num, 4) if old_num is not None and new_num is not None else None
        pct = _pct_change(old_num, new_num) if old_num is not None and new_num is not None else None
        if direction == "lower":
            improvement = "better" if delta is not None and delta < -1e-9 else "worse" if delta is not None and delta > 1e-9 else "unchanged" if delta is not None else "unknown"
        elif direction == "higher":
            improvement = "better" if delta is not None and delta > 1e-9 else "worse" if delta is not None and delta < -1e-9 else "unchanged" if delta is not None else "unknown"
        else:
            improvement = "unchanged" if delta is not None and abs(delta) <= 1e-9 else "changed" if delta is not None else "unknown"
        rows.append({
            "metric": key,
            "label_ru": label,
            "direction": direction,
            labels[0]: old_num,
            labels[1]: new_num,
            "delta": delta,
            "pct_change": pct,
            "improvement": improvement,
        })

    before_posts = {item["post"]: item for item in m0.get("posts", []) if isinstance(item, dict) and item.get("post") is not None}
    after_posts = {item["post"]: item for item in m1.get("posts", []) if isinstance(item, dict) and item.get("post") is not None}
    posts_comparison = []
    for post_id in range(1, 7):
        old = before_posts.get(post_id, {})
        new = after_posts.get(post_id, {})
        posts_comparison.append({
            "post": post_id,
            "before": old,
            "after": new,
            "utilization_delta_pct": (
                round(new["utilization_pct"] - old["utilization_pct"], 2)
                if old.get("utilization_pct") is not None and new.get("utilization_pct") is not None
                else None
            ),
            "idle_delta_days": (
                round(new["idle_days"] - old["idle_days"], 4)
                if old.get("idle_days") is not None and new.get("idle_days") is not None
                else None
            ),
        })

    changed_operations = _task_changes(before, after) if not before_is_metrics and not after_is_metrics else []
    duration_row = next((row for row in rows if row["metric"] == "project_duration_days"), None)
    summary = []
    if duration_row and duration_row["delta"] is not None:
        if duration_row["improvement"] == "better":
            summary.append(f"Длительность цикла сокращена на {abs(duration_row['delta']):.2f} дн.")
        elif duration_row["improvement"] == "worse":
            summary.append(f"Длительность цикла увеличилась на {duration_row['delta']:.2f} дн.")
        else:
            summary.append("Длительность цикла не изменилась.")
    improved_posts = sum(1 for item in posts_comparison if item["utilization_delta_pct"] is not None and item["utilization_delta_pct"] < -0.01)
    worsened_posts = sum(1 for item in posts_comparison if item["utilization_delta_pct"] is not None and item["utilization_delta_pct"] > 0.01)
    if improved_posts or worsened_posts:
        summary.append(f"Загрузка снизилась на {improved_posts} постах и выросла на {worsened_posts} постах.")
    summary.append(f"Изменено назначений/интервалов: {len(changed_operations)}.")

    return {
        "success": True,
        labels[0]: m0,
        labels[1]: m1,
        "comparison": rows,
        "posts_comparison": posts_comparison,
        "changed_operations": changed_operations,
        "summary_ru": " ".join(summary),
        "compared_at": datetime.now().isoformat(),
    }


# ---------------------------------------------------------------------------
# Импорт плана ЖЦ из Excel (основной формат для сравнения)
# ---------------------------------------------------------------------------
_COL_MAP = {
    "op_number": ["op_number", "номер", "номер операции", "operation", "id", "№", "no"],
    "name": ["name", "название", "наименование", "операция", "work"],
    "duration": ["duration", "длительность", "duration_days", "дн", "days"],
    "labor_hours": ["labor_hours", "трудоёмкость", "трудоемкость", "часы"],
    "people_count": ["people_count", "люди", "чел", "people"],
    "prev_ops": ["prev_ops", "prev", "предшественники", "предшествующие"],
    "next_ops": ["next_ops", "next", "последующие"],
    "brigade_id": ["brigade_id", "бригада", "brigade"],
    "post": ["post", "пост"],
    "drawing": ["drawing", "чертёж", "чертеж"],
    "start_date": ["start_date", "начало", "план начало", "planned_start"],
    "end_date": ["end_date", "окончание", "конец", "planned_end"],
    "status": ["status", "статус"],
}


def _norm_header(h: Any) -> str:
    s = str(h or "").strip().lower().replace("ё", "е")
    s = re.sub(r"\s+", " ", s)
    return s


def _resolve_columns(headers: List[str]) -> Dict[str, int]:
    normalized = [_norm_header(h) for h in headers]
    mapping: Dict[str, int] = {}
    for field, aliases in _COL_MAP.items():
        for i, h in enumerate(normalized):
            if h in aliases or any(a == h for a in aliases):
                mapping[field] = i
                break
    return mapping


def _parse_list_cell(val: Any) -> List[int]:
    if val is None or (isinstance(val, float) and str(val) == "nan"):
        return []
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return [int(val)]
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "-"):
        return []
    # JSON list?
    if s.startswith("["):
        try:
            import json
            data = json.loads(s)
            return [int(x) for x in data]
        except Exception:
            pass
    parts = re.split(r"[,;/\s]+", s)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        try:
            out.append(int(float(p.replace("T", ""))))
        except Exception:
            continue
    return out


def tasks_from_excel_bytes(content: bytes, sheet_name: Optional[str] = None) -> Dict[str, Any]:
    """
    Читает Excel-план ЖЦ → список tasks для CPM / compare.
    PDF/Word: отдельный путь (см. tasks_from_document_stub).
    """
    try:
        import pandas as pd
    except ImportError:
        return {"success": False, "error": "pandas не установлен", "tasks": []}

    try:
        xl = pd.ExcelFile(io.BytesIO(content))
        sheet = sheet_name or xl.sheet_names[0]
        df = pd.read_excel(xl, sheet_name=sheet, dtype=object)
    except Exception as e:
        return {"success": False, "error": f"Не удалось прочитать Excel: {e}", "tasks": []}

    if df.empty:
        return {"success": False, "error": "Пустой лист", "tasks": []}

    headers = [str(c) for c in df.columns]
    col = _resolve_columns(headers)
    if "op_number" not in col and "name" not in col:
        return {
            "success": False,
            "error": "Не найдены колонки номера/названия операции",
            "headers": headers,
            "tasks": [],
        }

    tasks: List[Dict[str, Any]] = []
    for _, row in df.iterrows():
        def cell(field: str, default=None):
            if field not in col:
                return default
            v = row.iloc[col[field]]
            if v is None or (isinstance(v, float) and str(v) == "nan"):
                return default
            return v

        op = cell("op_number")
        name = cell("name")
        if op is None and name is None:
            continue
        try:
            op_number = int(float(str(op).replace("T", "").strip())) if op is not None else None
        except Exception:
            op_number = None
        if op_number is None and not name:
            continue

        duration = cell("duration")
        labor = cell("labor_hours")
        people = cell("people_count") or 1
        try:
            people = int(float(people))
        except Exception:
            people = 1
        if duration is not None:
            try:
                duration_days = float(duration)
            except Exception:
                duration_days = 1.0
        elif labor is not None:
            try:
                duration_days = float(labor) / max(people, 1) / 8.0
            except Exception:
                duration_days = 1.0
        else:
            duration_days = 1.0

        tid = str(op_number if op_number is not None else name)
        tasks.append({
            "id": tid,
            "op_number": op_number if op_number is not None else tid,
            "name": str(name or f"Оп. {tid}"),
            "duration_days": max(duration_days, 0.01),
            "duration": max(duration_days, 0.01),
            "dependencies": [str(x) for x in _parse_list_cell(cell("prev_ops"))],
            "prev_ops": _parse_list_cell(cell("prev_ops")),
            "next_ops": _parse_list_cell(cell("next_ops")),
            "brigade_id": cell("brigade_id"),
            "post": cell("post"),
            "drawing": cell("drawing"),
            "start_date": str(cell("start_date"))[:10] if cell("start_date") is not None else None,
            "end_date": str(cell("end_date"))[:10] if cell("end_date") is not None else None,
            "status": str(cell("status") or "pending"),
            "labor_hours": float(labor) if labor is not None else None,
            "people_count": people,
        })

    return {
        "success": True,
        "source": "excel",
        "sheet": sheet,
        "tasks_count": len(tasks),
        "tasks": tasks,
        "mapped_columns": {k: headers[i] for k, i in col.items()},
    }


def tasks_from_document_stub(filename: str, content: bytes) -> Dict[str, Any]:
    """
    PDF / Word — заготовка.
    Excel обрабатывается tasks_from_excel_bytes.
    """
    lower = (filename or "").lower()
    if lower.endswith((".xlsx", ".xls", ".xlsm")):
        return tasks_from_excel_bytes(content)
    if lower.endswith(".csv"):
        try:
            import pandas as pd
            df = pd.read_csv(io.BytesIO(content))
            buf = io.BytesIO()
            df.to_excel(buf, index=False)
            return tasks_from_excel_bytes(buf.getvalue())
        except Exception as e:
            return {"success": False, "error": str(e), "tasks": []}
    if lower.endswith((".docx", ".doc")):
        return {
            "success": False,
            "error": "Импорт Word в разработке: выгрузите таблицу операций в Excel",
            "tasks": [],
            "hint": "Колонки: op_number, name, duration, prev_ops, next_ops",
        }
    if lower.endswith(".pdf"):
        return {
            "success": False,
            "error": "Импорт PDF в разработке: используйте Excel-таблицу плана ЖЦ",
            "tasks": [],
        }
    return {"success": False, "error": f"Неизвестный формат: {filename}", "tasks": []}


# In-memory snapshots (процесс API; для production — таблица БД)
_SNAPSHOTS: Dict[str, Dict[str, Any]] = {}


def save_snapshot(name: str, plan: Dict[str, Any], meta: Optional[Dict] = None) -> Dict[str, Any]:
    key = (name or "default").strip() or "default"
    metrics = extract_plan_metrics(plan)
    _SNAPSHOTS[key] = {
        "name": key,
        "saved_at": datetime.now().isoformat(),
        "plan": plan,
        "metrics": metrics,
        "meta": meta or {},
    }
    return {"success": True, "name": key, "metrics": metrics, "saved_at": _SNAPSHOTS[key]["saved_at"]}


def get_snapshot(name: str) -> Optional[Dict[str, Any]]:
    return _SNAPSHOTS.get((name or "default").strip() or "default")


def list_snapshots() -> List[Dict[str, Any]]:
    return [
        {"name": v["name"], "saved_at": v["saved_at"], "metrics": v["metrics"]}
        for v in _SNAPSHOTS.values()
    ]
