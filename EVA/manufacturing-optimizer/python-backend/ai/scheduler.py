"""
Scheduler — построение и перестроение планов.
Использует Critical Path Method + Resource Leveling.
Фокус: минимальные изменения при сбоях.
"""

from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
from copy import deepcopy
import logging

logger = logging.getLogger(__name__)

from production.model import (analyze_post_conflicts, analyze_brigade_conflicts, apply_resource_constraints, calculate_resource_critical_path)
from production.time_units import workdays_to_hours

# Импорты из cpm (настоящий CPM)
try:
    from cpm.critical_path import CriticalPathCalculator, calculate_critical_path
    from cpm.resource_leveling import ResourceLeveler
    from cpm.graph_builder import GraphBuilder
    HAS_CPM = True
except ImportError:
    HAS_CPM = False
    logger.warning("Модуль cpm не найден. Используется упрощённый планировщик.")


def build_optimization_comparison(
    start: datetime,
    project_end: str,
    cpm_result: Dict[str, Any],
    final_tasks: List[Dict],
    scheduled_tasks: List[Dict],
) -> Dict[str, Any]:
    """Compare CPM duration before resource leveling with the final resource schedule."""
    baseline_days = cpm_result.get("project_duration_days")
    if baseline_days is None:
        baseline_days = max(
            (float(task.get("ef", 0) or 0) for task in cpm_result.get("tasks", [])),
            default=0.0,
        )
    optimized_days = max(
        (float(task.get("ef", 0) or 0) for task in final_tasks),
        default=0.0,
    )
    baseline_days = max(0.0, float(baseline_days or 0))
    optimized_days = max(0.0, float(optimized_days or 0))
    available = bool(scheduled_tasks) and baseline_days > 0
    saved_days = baseline_days - optimized_days if available else None

    return {
        "available": available,
        "basis": "cpm_before_resource_leveling_vs_resource_constrained_schedule",
        "baseline_label": "CPM до выравнивания ресурсов",
        "optimized_label": "После выравнивания ресурсов",
        "baseline_duration_days": baseline_days if available else None,
        "optimized_duration_days": optimized_days if available else None,
        "baseline_duration_hours": workdays_to_hours(baseline_days) if available else None,
        "optimized_duration_hours": workdays_to_hours(optimized_days) if available else None,
        "saved_duration_days": saved_days,
        "saved_duration_hours": (
            workdays_to_hours(abs(saved_days)) * (1 if saved_days >= 0 else -1)
            if saved_days is not None else None
        ),
        "duration_unit": "working_hours",
        "hours_per_workday": 8.0,
        "saved_percent": (
            (saved_days / baseline_days) * 100
            if saved_days is not None and baseline_days > 0 else None
        ),
        "source_at": start.isoformat() if available else None,
        "sink_before_at": (
            start + timedelta(days=baseline_days)
        ).isoformat() if available else None,
        "sink_after_at": project_end if available else None,
        "tasks_compared": len(scheduled_tasks),
        "is_historical_baseline": False,
    }


class Scheduler:
    def __init__(self, config: Optional[Dict] = None):
        self.config = config or {}
        self.cpm_calculator = CriticalPathCalculator() if HAS_CPM else None
        self.leveler = ResourceLeveler(
            max_extension_days=self.config.get("max_extension_days", 7.0)
        ) if HAS_CPM else None

    def build_schedule(
        self,
        tasks: List[Dict],
        allocation: Dict,
        horizon: str = "year",
        start_date: Optional[str] = None,
        constraints: Optional[Dict] = None,
        brigades: Optional[List[Dict]] = None,
        do_leveling: bool = True
    ) -> Dict[str, Any]:
        """
        Строит расписание с использованием Critical Path Method.
        
        1. Назначает бригады из allocation
        2. Считает критический путь (ES/EF/LS/LF/Float)
        3. (Опционально) выравнивает загрузку бригад
        4. Переводит относительные дни в реальные даты
        """
        start = datetime.fromisoformat(start_date) if start_date else datetime.now().replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        constraints = constraints or {}
        brigades = brigades or []

        # 1. Проставляем brigade_id из allocation
        tasks_with_brigades = self._apply_allocation(tasks, allocation)

        if not HAS_CPM:
            return self._fallback_schedule(tasks_with_brigades, start, horizon)

        # 2. Расчёт критического пути
        cpm_result = self.cpm_calculator.calculate(tasks_with_brigades)

        # 3. Resource Leveling (если нужно)
        if do_leveling and brigades:
            leveled = self.leveler.level(
                cpm_result=cpm_result,
                brigades=brigades,
                capacity_per_brigade=self._get_capacities(brigades)
            )
            final_tasks = leveled["tasks"]
            was_leveled = bool(leveled.get("leveled", False))
            leveling_info = {
                "leveled": was_leveled,
                "moved_tasks": leveled.get("moved_tasks", []),
                "shifts": leveled.get("moved_tasks", []),
                "extension_days": leveled.get("extension_days", 0),
                "message": leveled.get("message"),
                "reason": (
                    "applied"
                    if was_leveled
                    else (leveled.get("message") or "no_overload_or_no_float")
                ),
            }
        else:
            final_tasks = cpm_result["tasks"]
            if not brigades:
                reason = "no_brigades_or_capacity"
                msg = "Нет бригад — leveling пропущен"
            elif not do_leveling:
                reason = "do_leveling_false"
                msg = "Leveling отключён"
            else:
                reason = "skipped"
                msg = "Leveling пропущен"
            leveling_info = {
                "leveled": False,
                "moved_tasks": [],
                "shifts": [],
                "extension_days": 0,
                "message": msg,
                "reason": reason,
            }

       
        # 4. Учитываем совместную занятость постов и бригад, сохраняя зависимости.
        final_tasks, post_leveling = apply_resource_constraints(final_tasks, tasks_with_brigades)
        final_tasks, critical_path_info = calculate_resource_critical_path(final_tasks, tasks_with_brigades)

        # 5. Переводим скорректированные относительные дни в реальные даты.
        scheduled_tasks = self._to_real_dates(final_tasks, start)
        post_conflicts = analyze_post_conflicts(scheduled_tasks)
        brigade_conflicts = analyze_brigade_conflicts(scheduled_tasks)

        project_end = max(t["end"] for t in scheduled_tasks) if scheduled_tasks else start.isoformat()

        optimization_comparison = build_optimization_comparison(
            start=start,
            project_end=project_end,
            cpm_result=cpm_result,
            final_tasks=final_tasks,
            scheduled_tasks=scheduled_tasks,
        )

        return {
            "tasks": scheduled_tasks,
            "optimization_comparison": optimization_comparison,
            "post_conflicts": post_conflicts,
            "post_conflicts_count": len(post_conflicts),
            "brigade_conflicts": brigade_conflicts,
            "brigade_conflicts_count": len(brigade_conflicts),
            "resource_conflicts_count": len(post_conflicts) + len(brigade_conflicts),
            "post_leveling": post_leveling,
            "resource_leveling": post_leveling,
            "critical_path_basis": critical_path_info["basis"],
            "resource_critical_path": critical_path_info,
            "resource_critical_path_ids": critical_path_info["critical_task_ids"],
            "critical_path": [t for t in scheduled_tasks if t.get("is_critical")],
            "critical_path_ids": critical_path_info["critical_task_ids"],
            "start_date": start.isoformat(),
            "end_date": project_end if isinstance(project_end, str) else project_end,
            "horizon": horizon,
            "total_duration_days": post_leveling["new_duration_days"],
            "cpm_duration_days": cpm_result["project_duration_days"],
            "leveling": leveling_info,
            "leveled": bool(leveling_info.get("leveled", False)),
            "cpm_stats": {
                "total_tasks": cpm_result["total_tasks"],
                "critical_tasks_count": critical_path_info["critical_tasks_count"],
                "cpm_critical_tasks_count": cpm_result["critical_tasks_count"]
            },
            "generated_at": datetime.now().isoformat()
        }

    def replan_minimal(
        self,
        original_plan: Dict,
        anomalies: Dict,
        resources: List[Dict],
        brigades: List[Dict]
    ) -> Dict[str, Any]:
        """
        Перестраивает план с МИНИМАЛЬНЫМИ изменениями.
        
        Стратегия:
        1. Берём исходные задачи
        2. Увеличиваем duration или сдвигаем только затронутые работы
        3. Полностью пересчитываем CPM только на изменённом наборе
        4. Стараемся сохранить назначения бригад
        """
        plan = deepcopy(original_plan)
        tasks = deepcopy(plan.get("tasks", []))
        task_map = {t["id"]: t for t in tasks}

        affected_ids = set(anomalies.get("affected_tasks", []))
        delays = anomalies.get("delays", {})  # {task_id: extra_days}

        changes = {
            "moved_tasks": [],
            "duration_increased": [],
            "reassigned_brigades": [],
            "reason": anomalies.get("reasons", [])
        }

        # 1. Применяем задержки к затронутым задачам
        for task_id in affected_ids:
            task = task_map.get(task_id)
            if not task:
                continue

            extra_days = delays.get(task_id, anomalies.get("default_delay_days", 3))

            # Вариант A: увеличиваем длительность (если работа уже идёт)
            if task.get("status") in ("in_progress", "started"):
                old_duration = task.get("duration", task.get("duration_days", 1))
                task["duration"] = old_duration + extra_days
                task["duration_days"] = task["duration"]
                changes["duration_increased"].append({
                    "task_id": task_id,
                    "old_duration": old_duration,
                    "new_duration": task["duration"]
                })
            else:
                # Вариант B: просто сдвигаем (будет пересчитано через CPM)
                changes["moved_tasks"].append({
                    "task_id": task_id,
                    "extra_days": extra_days
                })

            task["status"] = "rescheduled"
            task["replan_reason"] = "anomaly"

        # 2. Полный пересчёт критического пути на обновлённых задачах
        # Убираем старые es/ef/ls/lf, оставляем только duration и dependencies
        clean_tasks = []
        for t in tasks:
            clean = {
                "id": t["id"],
                "name": t.get("name"),
                "duration_days": t.get("duration", t.get("duration_days", 1)),
                "dependencies": t.get("dependencies", []),
                "brigade_id": t.get("brigade_id"),
                "priority": t.get("priority", 1),
                "status": t.get("status", "planned")
            }
            clean_tasks.append(clean)

        # 3. Строим новый план через CPM
        allocation = plan.get("allocation", {"task_to_brigade": {}})
        # Сохраняем старые назначения
        for t in clean_tasks:
            if t["id"] not in allocation.get("task_to_brigade", {}):
                allocation.setdefault("task_to_brigade", {})[t["id"]] = t.get("brigade_id")

        new_plan = self.build_schedule(
            tasks=clean_tasks,
            allocation=allocation,
            horizon=plan.get("horizon", "year"),
            start_date=plan.get("start_date"),
            brigades=brigades,
            do_leveling=True
        )

        new_plan["changes_summary"] = changes
        new_plan["replanned_at"] = datetime.now().isoformat()
        new_plan["replan_reason"] = anomalies.get("reasons", ["Критическое отклонение"])
        new_plan["original_end_date"] = plan.get("end_date")
        new_plan["status"] = "replanned"

        return new_plan

    # ==================== Вспомогательные методы ====================

    def _apply_allocation(self, tasks: List[Dict], allocation: Dict) -> List[Dict]:
        """Проставляет brigade_id из результата Optimizer"""
        task_to_brigade = allocation.get("task_to_brigade", {})
        result = []
        for t in tasks:
            t = deepcopy(t)
            if t["id"] in task_to_brigade:
                t["brigade_id"] = task_to_brigade[t["id"]]
            result.append(t)
        return result

    def _to_real_dates(self, tasks: List[Dict], start: datetime) -> List[Dict]:
        """Переводит относительные дни (es/ef) в ISO-даты"""
        result = []
        for t in tasks:
            t = deepcopy(t)
            es = t.get("es", 0)
            ef = t.get("ef", es + t.get("duration", 1))

            t["start"] = (start + timedelta(days=es)).isoformat()
            t["end"] = (start + timedelta(days=ef)).isoformat()
            t["start_day"] = es
            t["end_day"] = ef
            result.append(t)
        return result

    def _get_capacities(self, brigades: List[Dict]) -> Dict[str, float]:
        """Ёмкость бригады в тех же единицах, что duration задач (часы/день)."""
        caps = {}
        for b in brigades:
            raw = b.get("capacity")
            if raw is None:
                raw = b.get("max_load")
            if raw is None:
                seats = b.get("max_capacity") or b.get("workers_count") or 4
                raw = float(seats) * 8.0  # места × 8ч
            caps[str(b["id"])] = float(raw)
        return caps

    def _fallback_schedule(
        self,
        tasks: List[Dict],
        start: datetime,
        horizon: str
    ) -> Dict[str, Any]:
        """Упрощённое последовательное расписание без CPM.

        Даже в fallback-режиме сохраняем зависимости и проверяем занятость
        постов. Параллельное планирование здесь намеренно не выполняется.
        """
        relative_tasks = []
        current_day = 0.0
        for task in tasks:
            duration = float(task.get("duration_days", task.get("duration", 5)))
            if duration <= 0:
                raise ValueError(f"Некорректная длительность операции {task.get('id')}")
            relative_tasks.append({
                **deepcopy(task),
                "duration": duration,
                "es": current_day,
                "ef": current_day + duration,
                "is_critical": True,
                "status": "planned",
            })
            current_day += duration

        adjusted_tasks, post_leveling = apply_resource_constraints(relative_tasks, tasks)
        adjusted_tasks, critical_path_info = calculate_resource_critical_path(adjusted_tasks, tasks)
        scheduled = self._to_real_dates(adjusted_tasks, start)
        post_conflicts = analyze_post_conflicts(scheduled)
        brigade_conflicts = analyze_brigade_conflicts(scheduled)
        end_day = max((task.get("ef", 0) for task in adjusted_tasks), default=0.0)
        project_end = start + timedelta(days=end_day)

        return {
            "leveled": False,
            "tasks": scheduled,
            "post_conflicts": post_conflicts,
            "post_conflicts_count": len(post_conflicts),
            "brigade_conflicts": brigade_conflicts,
            "brigade_conflicts_count": len(brigade_conflicts),
            "resource_conflicts_count": len(post_conflicts) + len(brigade_conflicts),
            "post_leveling": post_leveling,
            "resource_leveling": post_leveling,
            "critical_path_basis": critical_path_info["basis"],
            "resource_critical_path": critical_path_info,
            "resource_critical_path_ids": critical_path_info["critical_task_ids"],
            "critical_path": [t for t in scheduled if t.get("is_critical")],
            "critical_path_ids": critical_path_info["critical_task_ids"],
            "start_date": start.isoformat(),
            "end_date": project_end.isoformat(),
            "horizon": horizon,
            "total_duration_days": post_leveling["new_duration_days"],
            "leveling": {"leveled": False, "message": "Fallback mode"},
            "generated_at": datetime.now().isoformat()
        }
