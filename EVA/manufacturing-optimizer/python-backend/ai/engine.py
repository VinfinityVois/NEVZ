"""
AI Engine — главный оркестратор системы планирования НЭВЗ.
Лёгкий, быстрый, без тяжёлых нейросетей в реальном времени.
"""
from .gap_detector import GapDetector
from .gap_bridger import GapBridger
from typing import Dict, List, Optional, Any
from datetime import datetime
from time import perf_counter
import logging

logger = logging.getLogger(__name__)

# Импорты модулей ИИ
from .scheduler import Scheduler
from .optimizer import Optimizer
from .anomaly_detector import AnomalyDetector
from .bottleneck_analyzer import BottleneckAnalyzer

# Prediction/actual feedback is handled by MLMonitoringStore (one ledger for
# version analytics and chronological training diagnostics); the older
# ai.learning repository is intentionally not instantiated by the live engine.

from .path_intelligence.path_finder import PathFinder
from .path_intelligence.gantt_gap_analyzer import GanttGapAnalyzer


# Predictor пока опциональный
try:
    from .predictor import Predictor
    HAS_PREDICTOR = True
except ImportError:
    HAS_PREDICTOR = False


class AIEngine:
    """
    Главный ИИ-движок для НЭВЗ.
    
    Возможности:
    - Построение планов (год / полгода / месяц)
    - Автоматическое распределение бригад и сотрудников
    - Обнаружение сбоев и критических ситуаций
    - Перестроение плана с минимальными изменениями
    - Поиск узких мест и оптимизация загрузки
    """

    def __init__(self, config: Optional[Dict] = None):
        self.config = config or {}
        
        self.scheduler = Scheduler(self.config)
        self.optimizer = Optimizer(self.config)
        self.anomaly_detector = AnomalyDetector(self.config)
        self.bottleneck_analyzer = BottleneckAnalyzer(self.config)
        self.gap_detector = GapDetector()
        self.gap_bridger = GapBridger()
        
        self.path_finder = PathFinder()
        self.gantt_analyzer = GanttGapAnalyzer()
        
        self.predictor = Predictor(self.config) if HAS_PREDICTOR else None
        self.last_plan: Optional[Dict] = None
        self.last_analysis: Optional[Dict] = None
        self.last_anomalies: Optional[Dict] = None

    def build_plan(
        self,
        tasks: List[Dict],
        resources: List[Dict],
        brigades: List[Dict],
        horizon: str = "year",          # year | half_year | month
        start_date: Optional[str] = None,
        constraints: Optional[Dict] = None,
        do_leveling: bool = True
    ) -> Dict[str, Any]:
        """
        Строит оптимальный план на заданный горизонт.
        
        Шаги:
        1. Распределение задач по бригадам (Optimizer)
        2. Построение расписания + Critical Path (Scheduler)
        3. Анализ узких мест (BottleneckAnalyzer)
        """
        logger.info(f"Building plan | horizon={horizon} | tasks={len(tasks)} | brigades={len(brigades)}")
        
        constraints = constraints or {}

        # --- Разрывы цепочки (detect + auto-bridge) ---
        ops_for_gaps = []
        for t in tasks:
            prev = t.get("prev_ops")
            if prev is None and t.get("dependencies"):
                prev = [
                    str(d).lstrip("T") if str(d).upper().startswith("T") else str(d)
                    for d in (t.get("dependencies") or [])
                ]
            ops_for_gaps.append({
                "op_number": str(t.get("op_number") or t.get("id", "")).lstrip("T"),
                "id": t.get("id"),
                "name": t.get("name"),
                "prev_ops": [str(x).lstrip("T") for x in (prev or [])],
                "next_ops": [str(x).lstrip("T") for x in (t.get("next_ops") or [])],
                "drawing": t.get("drawing"),
                "post": t.get("post"),
                "status": t.get("status"),
            })

        stage_started = perf_counter()
        logger.info("[AI-PLAN] stage=dependency_diagnostics started tasks=%d", len(tasks))
        gap_report = self.gap_detector.detect(ops_for_gaps)
        logger.info(
            "[AI-PLAN] stage=dependency_diagnostics completed seconds=%.2f gaps=%d components=%d",
            perf_counter() - stage_started,
            gap_report.get("total", 0),
            gap_report.get("components_count", 0),
        )

        stage_started = perf_counter()
        logger.info("[AI-PLAN] stage=gap_bridging started")
        bridge = self.gap_bridger.propose(ops_for_gaps, gap_report.get("gaps", []))
        logger.info(
            "[AI-PLAN] stage=gap_bridging completed seconds=%.2f proposals=%d auto=%d",
            perf_counter() - stage_started,
            bridge.get("count", 0),
            len(bridge.get("auto_apply") or []),
        )

        if bridge.get("auto_apply"):
            ops_for_gaps = self.gap_bridger.apply_links(ops_for_gaps, bridge["auto_apply"])
            fix_map = {str(o["op_number"]): o for o in ops_for_gaps}
            for t in tasks:
                key = str(t.get("op_number") or t.get("id", "")).lstrip("T")
                if key in fix_map:
                    prevs = fix_map[key].get("prev_ops", [])
                    t["prev_ops"] = prevs
                    t["next_ops"] = fix_map[key].get("next_ops", [])
                    t["dependencies"] = [
                        (p if str(p).upper().startswith("T") else f"T{p}") for p in prevs
                    ]

        # ===== НОВОЕ: Анализ графа операций на разрывы =====
        def _norm_id(value):
            """Убирает префикс T и приводит к int."""
            if value is None:
                return None
            text = str(value).strip()
            if text.upper().startswith("T"):
                text = text[1:].strip()
            try:
                return int(float(text))
            except (ValueError, TypeError):
                return None

        def _norm_list(values):
            return [v for v in (_norm_id(x) for x in (values or [])) if v is not None]

        operations = []
        for t in tasks:
            op_num = _norm_id(t.get("id", t.get("op_number")))
            if op_num is None:
                continue
            operations.append({
                "op_number": op_num,
                "name": t.get("name"),
                "prev_ops": _norm_list(t.get("dependencies", t.get("prev_ops", []))),
                "next_ops": _norm_list(t.get("next_ops", [])),
                "drawing": t.get("drawing"),
                "post": t.get("post"),
                "brigade_id": t.get("brigade_id"),
                "duration": t.get("duration", t.get("duration_days", 0)),
                "cost": t.get("cost", 0),
                "risk": t.get("risk", 0),
                "setup_time": t.get("setup_time", 0),
            })

        stage_started = perf_counter()
        logger.info("[AI-PLAN] stage=path_search started nodes=%d", len(operations))
        # Dependency gaps have already been analyzed and bridged above.
        # Re-running the path finder's own bridge pass rebuilt the full graph
        # once for every auto-applied edge and duplicated the same analysis.
        path_result = self.path_finder.find_best_paths(
            operations=operations,
            auto_bridge=False,
        )
        logger.info(
            "[AI-PLAN] stage=path_search completed seconds=%.2f paths=%d",
            perf_counter() - stage_started,
            len(path_result.get("paths") or []),
        )

        if path_result.get("bridges_applied", 0) > 0:
            logger.info(f"Auto-bridged {path_result['bridges_applied']} gaps")

        graph_gaps = path_result.get("gaps", {})
        # ===== КОНЕЦ НОВОГО =====

        # 1. Оптимизация распределения ресурсов и бригад
        allocation = self.optimizer.allocate(
            tasks=tasks,
            resources=resources,
            brigades=brigades,
            constraints=constraints
        )

        # 2. Построение расписания + критический путь + leveling
        plan = self.scheduler.build_schedule(
            tasks=tasks,
            allocation=allocation,
            horizon=horizon,
            start_date=start_date,
            constraints=constraints,
            brigades=brigades,
            do_leveling=do_leveling
        )

        # ===== НОВОЕ: Сверка Ганта с графом =====
        if plan.get("tasks"):
            time_gaps = self.gantt_analyzer.analyze(
                plan=plan,
                graph=path_result.get("graph", {}).get("graph", {}),
                operations=operations,
            )
            plan["time_gaps"] = time_gaps
            if time_gaps:
                logger.warning(f"Found {len(time_gaps)} time gaps in Gantt vs graph")
        # ===== КОНЕЦ НОВОГО =====

        # 3. Анализ узких мест
        bottlenecks = self.bottleneck_analyzer.analyze(
            plan=plan,
            resources=resources,
            brigades=brigades
        )


        leveling_info = plan.get("leveling") or {}
        plan["leveled"] = bool(
            leveling_info.get("leveled")
            or plan.get("stats", {}).get("leveling_applied")
        )
        plan["leveling"] = {
            **leveling_info,
            "leveled": plan["leveled"],
            "reason": leveling_info.get("reason")
            or (
                "applied" if plan["leveled"]
                else "no_overload_or_no_float_or_empty_brigades"
            ),
        }

        # Собираем итоговый результат
        plan["allocation"] = allocation
        plan["bottlenecks"] = bottlenecks
        plan["horizon"] = horizon
        plan["generated_at"] = datetime.now().isoformat()
        plan["stats"] = {
            "total_tasks": len(tasks),
            "critical_tasks": plan.get("cpm_stats", {}).get("critical_tasks_count", 0),
            "bottlenecks_count": len(bottlenecks),
            "critical_bottlenecks": len([b for b in bottlenecks if b["severity"] == "critical"]),
            "leveling_applied": plan.get("leveling", {}).get("leveled", False),
            "graph_gaps_total": graph_gaps.get("summary", {}).get("total_gaps", 0),
            "graph_gaps_critical": graph_gaps.get("summary", {}).get("critical", 0),
            "bridges_applied": path_result.get("bridges_applied", 0),
        }

        plan["graph_analysis"] = path_result
        plan["components_used"] = [
            "dependency_gap_detector",
            "dependency_gap_bridger",
            "critical_path_finder",
            "resource_optimizer",
            "scheduler",
            "gantt_consistency_analyzer",
            "bottleneck_analyzer",
        ]

        plan["gaps"] = gap_report
        plan["bridge_proposals"] = bridge
        plan["chain_fixed_auto"] = len(bridge.get("auto_apply") or [])

        self.last_plan = plan
        self.last_analysis = {
            "bottlenecks": bottlenecks,
            "allocation": allocation
        }

        logger.info(
            f"Plan built | duration={plan.get('total_duration_days')}d | "
            f"critical={plan['stats']['critical_tasks']} | "
            f"bottlenecks={plan['stats']['bottlenecks_count']}"
        )
        return plan

    def detect_and_replan(
        self,
        current_plan: Dict,
        actual_data: Dict,
        resources: List[Dict],
        brigades: List[Dict]
    ) -> Dict[str, Any]:
        """
        Главный метод реагирования на критические ситуации.
        
        1. Обнаруживает отклонения и сбои (AnomalyDetector)
        2. Если критично — перестраивает план с минимальными изменениями
        3. Повторно анализирует узкие места
        """
        logger.info("Running anomaly detection + replan check...")

        # 1. Поиск аномалий / срывов
        anomalies = self.anomaly_detector.detect(
            plan=current_plan,
            actual=actual_data
        )
        self.last_anomalies = anomalies

        if not anomalies.get("has_critical"):
            return {
                "status": "ok",
                "message": anomalies.get("message", "Критических отклонений не обнаружено"),
                "anomalies": anomalies,
                "new_plan": None,
                "recommendations": self.get_recommendations(current_plan)
            }

        # 2. Перестроение с минимальными изменениями
        logger.warning(
            f"Critical anomalies detected: {len(anomalies.get('affected_tasks', []))} tasks. Replanning..."
        )

        new_plan = self.scheduler.replan_minimal(
            original_plan=current_plan,
            anomalies=anomalies,
            resources=resources,
            brigades=brigades
        )

        # 3. Повторная оптимизация только затронутых частей (если нужно)
        new_plan = self.optimizer.reoptimize_affected(
            plan=new_plan,
            affected_tasks=anomalies.get("affected_tasks", []),
            resources=resources,
            brigades=brigades
        )

        # 4. Новый анализ узких мест
        new_bottlenecks = self.bottleneck_analyzer.analyze(
            plan=new_plan,
            resources=resources,
            brigades=brigades
        )
        new_plan["bottlenecks"] = new_bottlenecks

        self.last_plan = new_plan

        return {
            "status": "replanned",
            "message": "План перестроен с минимальными изменениями",
            "anomalies": anomalies,
            "changes_summary": new_plan.get("changes_summary", {}),
            "new_plan": new_plan,
            "recommendations": self.get_recommendations(new_plan)
        }

    def get_recommendations(self, plan: Optional[Dict] = None) -> List[Dict]:
        """
        Возвращает рекомендации по улучшению текущего плана.
        Берёт данные из bottleneck-ов + перегрузки.
        """

        plan = plan or self.last_plan
        if not plan:
            return []

        recommendations = []

        # Из узких мест
        for bn in plan.get("bottlenecks", []):
            recommendations.append({
                "type": bn.get("type", "bottleneck"),
                "severity": bn.get("severity", "medium"),
                "message": bn.get("message"),
                "suggestion": bn.get("suggestion"),
                "task_id": bn.get("task_id"),
                "brigade_id": bn.get("brigade_id"),
                "source": "bottleneck_analyzer"
            })

        # Перегрузка бригад (дополнительно)
        try:
            overloaded = self.optimizer.find_overloaded(plan)
            for item in overloaded:
                recommendations.append({
                    "type": "overload",
                    "severity": "high",
                    "message": f"Бригада {item.get('brigade_name', item.get('brigade_id'))} "
                               f"перегружена на {item.get('overload_percent', '?')}%",
                    "suggestion": "Перераспределить задачи или добавить людей",
                    "brigade_id": item.get("brigade_id"),
                    "source": "optimizer"
                })
        except Exception as e:
            logger.debug(f"find_overloaded failed: {e}")

        # Сортируем по важности
        severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        recommendations.sort(key=lambda x: severity_order.get(x["severity"], 9))

        # Разрывы цепочки и предложения связей
        src = plan or self.last_plan or {}
        for g in (src.get("gaps") or {}).get("gaps") or []:
            recommendations.append({
                "type": "chain_gap",
                "severity": g.get("severity", "medium"),
                "message": g.get("message"),
                "suggestion": "Проверьте prev/next или примите предложенную связь",
                "op_number": g.get("op_number"),
                "task_id": g.get("op_number"),
                "source": "gap_detector",
            })
        for p in (src.get("bridge_proposals") or {}).get("need_confirm") or []:
            recommendations.append({
                "type": "bridge_proposal",
                "severity": "medium",
                "message": p.get("message"),
                "suggestion": "; ".join(p.get("reasons") or []),
                "from": p.get("from"),
                "to": p.get("to"),
                "confidence": p.get("confidence"),
                "source": "gap_bridger",
            })

        # Сортируем по важности
        severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        recommendations.sort(key=lambda x: severity_order.get(x["severity"], 9))

        return recommendations

    def explain_decision(self, decision_id: str = None) -> Dict:
        """
        Простое объяснение последнего решения.
        Позже можно расширить через explainability-модули.
        """
        return {
            "decision_id": decision_id or "last",
            "explanation": "Решение принято на основе критического пути, "
                           "минимизации изменений плана и текущей загрузки бригад",
            "factors": [
                "critical_path",
                "resource_availability",
                "minimal_disruption",
                "brigade_load"
            ],
            "last_plan_generated_at": self.last_plan.get("generated_at") if self.last_plan else None,
            "last_anomalies_status": self.last_anomalies.get("status") if self.last_anomalies else None
        }

    def get_status(self) -> Dict[str, Any]:
        """Статус всех подключённых модулей AI и фактически загруженных ML-артефактов."""
        predictor_ok = self.predictor is not None
        delay_ok = bool(
            getattr(self.predictor, "delay_model", None)
            or getattr(self.predictor, "model", None)
            or getattr(self.predictor, "is_ready", False)
        ) if predictor_ok else False
        # IsolationForest хранится в Predictor.anomaly_model.
        # AnomalyDetector — отдельный rule-based модуль и не является обученной ML-моделью.
        anomaly_ml_ok = bool(getattr(self.predictor, "anomaly_model", None)) if predictor_ok else False

        module_availability = {
            "scheduler": self.scheduler is not None,
            "resource_optimizer": self.optimizer is not None,
            "rule_anomaly_detector": self.anomaly_detector is not None,
            "bottleneck_analyzer": self.bottleneck_analyzer is not None,
            "dependency_gap_detector": self.gap_detector is not None,
            "dependency_gap_bridger": self.gap_bridger is not None,
            "critical_path_finder": self.path_finder is not None,
            "gantt_consistency_analyzer": self.gantt_analyzer is not None,
            "ml_predictor": predictor_ok,
            "ml_delay_model": delay_ok,
            "ml_anomaly_model": anomaly_ml_ok,
        }
        modules = {
            key: {
                "available": bool(available),
                "kind": (
                    "trained_model" if key.startswith("ml_") and key.endswith("_model")
                    else "ml_runtime" if key == "ml_predictor"
                    else "rule_based" if key == "rule_anomaly_detector"
                    else "planning_engine"
                ),
            }
            for key, available in module_availability.items()
        }

        return {
            "has_plan": self.last_plan is not None,
            "plan_horizon": self.last_plan.get("horizon") if self.last_plan else None,
            "project_duration_days": (
                (self.last_plan.get("total_duration_days")
                 or self.last_plan.get("project_duration_days"))
                if self.last_plan else None
            ),
            "plan_duration_days": (
                (self.last_plan.get("total_duration_days")
                 or self.last_plan.get("project_duration_days"))
                if self.last_plan else None
            ),
            "critical_tasks": (
                self.last_plan.get("stats", {}).get("critical_tasks")
                if self.last_plan else 0
            ),
            "bottlenecks": (
                len(self.last_plan.get("bottlenecks", []))
                if self.last_plan else 0
            ),
            "last_anomalies_status": (
                self.last_anomalies.get("status")
                if self.last_anomalies else "unknown"
            ),
            "generated_at": (
                self.last_plan.get("generated_at")
                if self.last_plan else None
            ),
            "modules": modules,
            "models": {
                "predictor_available": predictor_ok,
                "delay_model_loaded": delay_ok,
                "anomaly_model_loaded": anomaly_ml_ok,
                "rule_anomaly_detector_available": self.anomaly_detector is not None,
            },
        }