"""
Predictor — прогноз задержек и рисков с использованием лёгкого ML.
Использует scikit-learn (быстро, без GPU).
"""

from typing import Dict, List, Optional, Any, Tuple
from collections import defaultdict
from pathlib import Path
import logging
import joblib
import json
from datetime import datetime
import numpy as np

import threading
import os

logger = logging.getLogger(__name__)

# NumPy 2.x can pickle a BitGenerator class into a pipeline artifact. Older
# NumPy versions (the NEVZ runtime currently pins 1.26.x) expect a string name
# and reject that class during joblib.load(). Keep this compatibility shim
# temporary and scoped to deserialization; never rewrite or retrain artifacts.
_NUMPY_PICKLE_COMPAT_LOCK = threading.RLock()


def _joblib_load_with_numpy_compat(path: Path):
    try:
        from numpy.random import _pickle as numpy_pickle
    except ImportError:
        return joblib.load(path)

    with _NUMPY_PICKLE_COMPAT_LOCK:
        original_bit_generator_ctor = getattr(numpy_pickle, "__bit_generator_ctor", None)
        original_generator_ctor = getattr(numpy_pickle, "__generator_ctor", None)
        original_randomstate_ctor = getattr(numpy_pickle, "__randomstate_ctor", None)

        def compatible_bit_generator_ctor(value="MT19937"):
            if isinstance(value, np.random.BitGenerator):
                return value
            if isinstance(value, type) and issubclass(value, np.random.BitGenerator):
                return value()

            # NumPy 2.x artifacts may serialize either the class object or its
            # fully-qualified repr. Resolve both to the matching NumPy 1.26 class.
            if isinstance(value, str):
                name = value.strip()
                if name.startswith("<class '") and name.endswith("'>"):
                    name = name[8:-2]
                name = name.rsplit(".", 1)[-1].strip().strip("\\'\\\"")
                candidate = getattr(np.random, name, None)
                if isinstance(candidate, type) and issubclass(candidate, np.random.BitGenerator):
                    return candidate()

            if original_bit_generator_ctor is None:
                raise ValueError(f"Unknown NumPy BitGenerator: {value!r}")
            return original_bit_generator_ctor(value)

        def compatible_generator_ctor(bit_generator_name="MT19937", bit_generator_ctor=None):
            bit_generator = compatible_bit_generator_ctor(bit_generator_name)
            return np.random.Generator(bit_generator)

        def compatible_randomstate_ctor(bit_generator_name="MT19937", bit_generator_ctor=None):
            bit_generator = compatible_bit_generator_ctor(bit_generator_name)
            return np.random.RandomState(bit_generator)

        try:
            if original_bit_generator_ctor is not None:
                numpy_pickle.__bit_generator_ctor = compatible_bit_generator_ctor
            if original_generator_ctor is not None:
                numpy_pickle.__generator_ctor = compatible_generator_ctor
            if original_randomstate_ctor is not None:
                numpy_pickle.__randomstate_ctor = compatible_randomstate_ctor
            return joblib.load(path)
        finally:
            if original_bit_generator_ctor is not None:
                numpy_pickle.__bit_generator_ctor = original_bit_generator_ctor
            if original_generator_ctor is not None:
                numpy_pickle.__generator_ctor = original_generator_ctor
            if original_randomstate_ctor is not None:
                numpy_pickle.__randomstate_ctor = original_randomstate_ctor



# ML-зависимости
SKLEARN_IMPORT_ERROR = None
try:
    from sklearn.ensemble import GradientBoostingRegressor, IsolationForest
    from sklearn.preprocessing import StandardScaler
    from sklearn.pipeline import Pipeline
    HAS_SKLEARN = True
except Exception as exc:
    HAS_SKLEARN = False
    SKLEARN_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"
    logger.warning("scikit-learn недоступен — предиктор работает в эвристическом режиме: %s", SKLEARN_IMPORT_ERROR)


def resolve_model_dir(configured: Optional[str] = None) -> Path:
    """Resolve model artifacts consistently and prefer an explicit runtime override."""
    configured_value = configured or os.environ.get("NEVZ_MODEL_DIR")
    if configured_value and str(configured_value).strip():
        path = Path(str(configured_value)).expanduser()
        if not path.is_absolute():
            path = Path(__file__).resolve().parents[1] / path
        return path.resolve()

    backend_root = Path(__file__).resolve().parents[1]
    package_default = (Path(__file__).resolve().parent / "models" / "saved").resolve()
    candidates = (
        package_default,
        (backend_root / "models" / "saved").resolve(),
        (backend_root / "data" / "models" / "saved").resolve(),
        (backend_root.parent / "data" / "models" / "saved").resolve(),
    )
    for candidate in candidates:
        if (candidate / "delay_model.joblib").is_file() or (candidate / "anomaly_model.joblib").is_file():
            return candidate
    return package_default


class Predictor:
    """
    Лёгкий предиктор с поддержкой ML:
    - Прогноз задержки работы
    - Оценка риска срыва проекта
    - Прогноз загрузки бригад
    - Простой anomaly detection (IsolationForest)
    """

    def __init__(self, config: Optional[Dict] = None):
        self.config = config or {}
        self.model_dir = resolve_model_dir(self.config.get("model_dir"))
        self.model_dir.mkdir(parents=True, exist_ok=True)

        self.delay_model = None          # GradientBoostingRegressor
        self.anomaly_model = None        # IsolationForest
        self.scaler = None

        self._delay_train_meta = {}
        self._model_load_errors = {
            "delay_model": SKLEARN_IMPORT_ERROR,
            "anomaly_model": SKLEARN_IMPORT_ERROR,
        }
        self._delay_meta_load_error = None

        self.default_delay_factor = self.config.get("default_delay_factor", 1.15)
        self._load_models()

    # ------------------------------------------------------------------
    # Загрузка / сохранение моделей
    # ------------------------------------------------------------------
    def get_delay_explanation(self):
        from .explainability.feature_importance import build_explanation_payload
        if self.delay_model is None:
            return {
                "available": False,
                "message": "Модель задержек не загружена",
                "features": [],
            }
        meta = getattr(self, "_delay_train_meta", None) or {}
        return build_explanation_payload(
            self.delay_model,
            r2_train=meta.get("r2_train"),
            samples=meta.get("samples"),
        )

    def _load_models(self):
        """Load both artifacts independently and keep actionable diagnostics."""
        delay_path = self.model_dir / "delay_model.joblib"
        anomaly_path = self.model_dir / "anomaly_model.joblib"
        self._model_load_errors = {"delay_model": None, "anomaly_model": None}
        self._delay_meta_load_error = None

        if not HAS_SKLEARN:
            reason = SKLEARN_IMPORT_ERROR or "scikit-learn не установлен"
            self._model_load_errors = {"delay_model": reason, "anomaly_model": reason}
            return

        def load_artifact(path: Path, model_name: str, required_methods: Tuple[str, ...]):
            if not path.is_file():
                self._model_load_errors[model_name] = f"Файл артефакта не найден: {path}"
                return None
            try:
                model = _joblib_load_with_numpy_compat(path)
                missing = [method for method in required_methods if not callable(getattr(model, method, None))]
                if missing:
                    raise TypeError(f"В артефакте отсутствуют методы: {', '.join(missing)}")
                logger.info("Загружена ML-модель %s из %s", model_name, path)
                return model
            except Exception as exc:
                self._model_load_errors[model_name] = f"{type(exc).__name__}: {exc}"
                logger.exception("Не удалось загрузить ML-модель %s из %s", model_name, path)
                return None

        # A broken delay artifact must not block IsolationForest from loading.
        self.delay_model = load_artifact(delay_path, "delay_model", ("predict",))
        self.anomaly_model = load_artifact(
            anomaly_path, "anomaly_model", ("predict", "decision_function")
        )

        meta_path = self.model_dir / "delay_train_meta.json"
        if self.delay_model is not None and meta_path.is_file():
            try:
                with open(meta_path, encoding="utf-8") as f:
                    self._delay_train_meta = json.load(f)
            except Exception as exc:
                self._delay_meta_load_error = f"{type(exc).__name__}: {exc}"
                logger.warning("Не удалось загрузить метаданные модели задержек: %s", self._delay_meta_load_error)

    def save_models(self):
        """Сохранить текущие модели на диск"""
        if not HAS_SKLEARN:
            return
        try:
            if self.delay_model is not None:
                joblib.dump(self.delay_model, self.model_dir / "delay_model.joblib")
                meta = getattr(self, "_delay_train_meta", None) or {}
                with open(self.model_dir / "delay_train_meta.json", "w", encoding="utf-8") as f:
                    json.dump(meta, f, ensure_ascii=False, indent=2)
            if self.anomaly_model is not None:
                joblib.dump(self.anomaly_model, self.model_dir / "anomaly_model.joblib")
            logger.info("Модели сохранены")
        except Exception as e:
            logger.error(f"Ошибка сохранения моделей: {e}")

    # ------------------------------------------------------------------
    # Признаки (feature engineering)
    # ------------------------------------------------------------------

    # Имена признаков строго в том же порядке, что и в _task_features —
    # без этого feature_importances_ будет указывать не на то поле.
    # Признаки только из реальных полей operations / sample pipeline.
    # skills_count убран: в operations нет required_skills — не выдумываем.
    FEATURE_NAMES = [
        "duration", "priority", "deps_count", "people_count",
        "labor_hours", "total_float", "post", "is_critical",
        "progress", "duration_x_critical",
    ]
    FEATURE_LABELS = {
        "duration": "плановая длительность (дн)",
        "priority": "приоритет",
        "deps_count": "число предшественников",
        "people_count": "численность",
        "labor_hours": "трудоёмкость (ч)",
        "total_float": "резерв времени",
        "post": "пост",
        "is_critical": "критический путь",
        "progress": "прогресс выполнения",
        "duration_x_critical": "длительность × крит. путь",
    }

    def _task_features(self, task: Dict, is_critical: bool = False) -> np.ndarray:
        """
        Числовые признаки из реальных полей операции.
        Порядок = FEATURE_NAMES (обучение и predict должны совпадать).
        """
        duration = float(task.get("duration_days", task.get("duration", 0)) or 0)
        if duration <= 0:
            labor = float(task.get("labor_hours", 0) or 0)
            people = max(float(task.get("people_count", 1) or 1), 1.0)
            duration = labor / (people * 8.0) if labor > 0 else 0.0

        pr = task.get("priority", 2)
        try:
            priority = float(pr)
        except Exception:
            priority = {"low": 1, "medium": 2, "normal": 2, "high": 3, "critical": 4}.get(
                str(pr).lower(), 2
            )

        deps = task.get("dependencies") or task.get("prev_ops") or []
        if isinstance(deps, str):
            try:
                import json as _json
                deps = _json.loads(deps)
            except Exception:
                deps = [x for x in deps.split(",") if x.strip()] if deps else []
        deps_count = float(task.get("deps_count") if task.get("deps_count") is not None else len(deps or []))
        people_count = float(task.get("people_count", 1) or 1)
        labor_hours = float(task.get("labor_hours", 0) or 0)
        float_val = float(task.get("total_float", task.get("time_reserve", 0)) or 0)
        post = float(task.get("post", 0) or 0)
        progress = float(task.get("progress", 0.0) or 0.0)
        crit = 1.0 if is_critical or task.get("is_critical") else 0.0

        return np.array([
            duration,
            priority,
            deps_count,
            people_count,
            labor_hours,
            float_val,
            post,
            crit,
            progress,
            duration * (1.5 if crit else 1.0),
        ], dtype=float)

    def get_global_feature_importance(self) -> List[Dict[str, Any]]:
        """
        Глобальная важность признаков обученной модели прогноза задержек
        (sklearn feature_importances_ у GradientBoostingRegressor).

        Это НЕ per-предсказание объяснение (для этого нужен SHAP) — это
        ответ на вопрос "на какие факторы модель в среднем опирается
        сильнее всего, обучившись на всей истории". Честно, дёшево,
        без тяжёлых зависимостей — но не путать с тем, "почему именно
        для этой задачи получилась такая цифра".
        """
        if not HAS_SKLEARN or self.delay_model is None:
            return []
        if not hasattr(self.delay_model, "feature_importances_"):
            return []

        importances = self.delay_model.feature_importances_
        result = [
            {
                "feature": name,
                "label": self.FEATURE_LABELS.get(name, name),
                "importance": round(float(imp), 4)
            }
            for name, imp in zip(self.FEATURE_NAMES, importances)
        ]
        return sorted(result, key=lambda x: x["importance"], reverse=True)

    def _explain_prediction(self, task: Dict, feature_values: np.ndarray, top_n: int = 3) -> Dict[str, Any]:
        """
        Локальное объяснение конкретного прогноза: берём глобальную
        важность признаков модели и показываем, какие из ТОП-важных
        признаков и какими именно значениями обладает конкретная задача.

        Это приближение, а не точная атрибуция (как в SHAP), но оно
        честно отвечает на "почему модель вообще смотрит на такие вещи"
        и "где эта задача стоит по самым весомым для модели признакам" —
        достаточно для доверия к цифре без подключения SHAP/LIME.
        """
        global_importance = self.get_global_feature_importance()
        if not global_importance:
            return {"top_factors": [], "note": "Важность признаков недоступна"}

        top_factors = []
        for item in global_importance[:top_n]:
            idx = self.FEATURE_NAMES.index(item["feature"])
            value = float(feature_values[idx])

            if item["feature"] == "is_critical":
                value_str = "да" if value >= 0.5 else "нет"
            elif item["feature"] in ("duration", "duration_x_critical"):
                value_str = f"{value:.1f} дн"
            elif item["feature"] == "total_float":
                value_str = f"{value:.1f} дн резерва"
            elif item["feature"] == "progress":
                value_str = f"{value * 100:.0f}%"
            else:
                value_str = f"{value:.1f}"

            top_factors.append({
                "feature": item["feature"],
                "label": item["label"],
                "importance": item["importance"],
                "value": value_str
            })

        return {"top_factors": top_factors}

    # ------------------------------------------------------------------
    # Основные методы прогноза
    # ------------------------------------------------------------------

    def _record_prediction_feedback(self, task: Dict, prediction: Dict[str, Any]) -> None:
        """Best-effort prediction ledger write; inference must never depend on storage."""
        db_path = self.config.get("db_path")
        if not db_path or not Path(str(db_path)).is_file():
            return
        try:
            import sqlite3
            from .ml_monitoring import MLMonitoringStore

            model_version = "heuristic"
            if prediction.get("method") == "ml":
                try:
                    with sqlite3.connect(str(db_path), timeout=5) as conn:
                        row = conn.execute(
                            "SELECT value FROM ml_training_state WHERE key='active_version'"
                        ).fetchone()
                except sqlite3.Error:
                    row = None
                model_version = row[0] if row else "unversioned"
            task_id = str(task.get("id") or "").strip()
            op_number = task.get("op_number")
            if not op_number and task_id.upper().startswith("T") and task_id[1:].isdigit():
                op_number = task_id[1:]
            MLMonitoringStore(str(db_path)).record_prediction({
                **task,
                "operation_id": task.get("id"),
                "op_number": op_number,
                "predicted_delay_days": prediction.get("expected_delay_days", 0),
                "model_version": model_version,
                "features": {
                    "method": prediction.get("method"),
                    "risk_level": prediction.get("risk_level"),
                },
            })
        except Exception:
            logger.debug("ML prediction feedback write skipped", exc_info=True)

    def predict_task_delay(
        self,
        task: Dict,
        is_critical: bool = False,
        historical: Optional[List[Dict]] = None
    ) -> Dict[str, Any]:
        """
        Прогноз возможной задержки одной работы.
        Сначала пробует ML-модель, иначе — эвристику.
        """
        base_duration = float(task.get("duration_days", task.get("duration", 5)))

        # --- ML-прогноз ---
        if HAS_SKLEARN and self.delay_model is not None:
            try:
                features = self._task_features(task, is_critical).reshape(1, -1)
                predicted_delay = float(self.delay_model.predict(features)[0])
                predicted_delay = max(0.0, predicted_delay)

                predicted_duration = base_duration + predicted_delay
                risk = "high" if predicted_delay > 3 else "medium" if predicted_delay > 1 else "low"

                result = {
                    "task_id": task["id"],
                    "base_duration": base_duration,
                    "predicted_duration": round(predicted_duration, 1),
                    "expected_delay_days": round(predicted_delay, 1),
                    "risk_level": risk,
                    "method": "ml",
                    "explanation": self._explain_prediction(task, features[0])
                }
                self._record_prediction_feedback(task, result)
                return result
            except Exception as e:
                logger.debug(f"ML-прогноз не удался, fallback: {e}")

        # --- Эвристический fallback ---
        risk_multiplier = 1.0
        if is_critical:
            risk_multiplier += 0.12
        if base_duration >= 10:
            risk_multiplier += 0.15
        if len(task.get("required_skills", []) or []) > 2:
            risk_multiplier += 0.05
        if task.get("total_float", 5) < 1.5:
            risk_multiplier += 0.1

        predicted_duration = base_duration * risk_multiplier
        expected_delay = predicted_duration - base_duration

        result = {
            "task_id": task["id"],
            "base_duration": base_duration,
            "predicted_duration": round(predicted_duration, 1),
            "expected_delay_days": round(max(0, expected_delay), 1),
            "risk_level": "high" if expected_delay > 3 else "medium" if expected_delay > 1 else "low",
            "method": "heuristic"
        }
        self._record_prediction_feedback(task, result)
        return result

    def predict_project_risk(self, plan: Dict) -> Dict[str, Any]:
        """Общая оценка риска срыва срока проекта"""
        tasks = plan.get("tasks", [])
        critical_ids = set(plan.get("critical_path_ids", []))

        if not tasks:
            return {"risk_score": 0, "level": "low", "message": "Нет задач"}

        critical_tasks = [t for t in tasks if t["id"] in critical_ids]
        long_critical = [t for t in critical_tasks if t.get("duration", t.get("duration_days", 0)) >= 8]

        # Суммарный ожидаемый delay по критическим работам + запоминаем
        # худшую по прогнозу задачу, чтобы объяснить, ПОЧЕМУ риск такой,
        # а не только показать голую цифру.
        total_expected_delay = 0.0
        worst_task = None
        worst_pred = None
        for t in critical_tasks:
            pred = self.predict_task_delay(t, is_critical=True)
            total_expected_delay += pred["expected_delay_days"]
            if worst_pred is None or pred["expected_delay_days"] > worst_pred["expected_delay_days"]:
                worst_pred = pred
                worst_task = t

        risk_score = 0.0
        risk_score += len(critical_tasks) * 0.7
        risk_score += len(long_critical) * 1.4
        risk_score += plan.get("stats", {}).get("bottlenecks_count", 0) * 0.5
        risk_score += total_expected_delay * 0.35

        if risk_score >= 12:
            level, message = "high", "Высокий риск срыва срока"
        elif risk_score >= 6:
            level, message = "medium", "Умеренный риск"
        else:
            level, message = "low", "Риск низкий"

        top_risk_driver = None
        if worst_task is not None and worst_pred is not None and worst_pred["expected_delay_days"] > 0:
            top_risk_driver = {
                "task_id": worst_task["id"],
                "name": worst_task.get("name") or worst_task.get("op_number") or worst_task["id"],
                "expected_delay_days": worst_pred["expected_delay_days"],
                "explanation": worst_pred.get("explanation", {})
            }

        return {
            "risk_score": round(risk_score, 1),
            "level": level,
            "message": message,
            "critical_tasks_count": len(critical_tasks),
            "long_critical_count": len(long_critical),
            "expected_total_delay_days": round(total_expected_delay, 1),
            "top_risk_driver": top_risk_driver
        }

    def predict_brigade_load(
        self,
        plan: Dict,
        brigades: List[Dict],
        days_ahead: int = 14
    ) -> List[Dict]:
        """Прогноз загрузки бригад"""
        results = []
        tasks = plan.get("tasks", [])

        load = defaultdict(float)
        for t in tasks:
            b_id = str(t.get("brigade_id", "unknown"))
            load[b_id] += float(t.get("duration", t.get("duration_days", 0)))

        for b in brigades:
            b_id = str(b["id"])
            capacity = float(b.get("capacity", 12))
            current_load = load.get(b_id, 0)
            ratio = current_load / capacity if capacity > 0 else 0

            results.append({
                "brigade_id": b_id,
                "brigade_name": b.get("name", b_id),
                "predicted_load": round(current_load, 1),
                "capacity": capacity,
                "utilization": round(ratio, 2),
                "status": "overloaded" if ratio > 1.05 else "high" if ratio > 0.85 else "normal"
            })
        return results

    @staticmethod
    def _anomaly_feature_vector(task: Dict) -> Tuple[List[float], Dict[str, float]]:
        """Build the same measurable feature vector for training and inference."""
        duration = max(float(task.get("duration_days", task.get("duration", 0)) or 0), 0.1)
        labor_hours = max(float(task.get("labor_hours", 0) or 0), 0.0)
        people_count = max(float(task.get("people_count", 1) or 1), 1.0)
        elapsed_days = max(float(
            task.get("elapsed_days", task.get("actual_duration_days", 0)) or 0
        ), 0.0)
        schedule_ratio = elapsed_days / duration
        expected_labor = duration * people_count * 8.0
        labor_intensity = labor_hours / expected_labor if expected_labor > 0 else 0.0
        people_density = people_count / duration
        vector = [schedule_ratio, labor_intensity, people_density]
        details = {
            "schedule_ratio": round(schedule_ratio, 4),
            "labor_intensity": round(labor_intensity, 4),
            "people_density": round(people_density, 4),
        }
        return vector, details

    # ------------------------------------------------------------------
    # Anomaly detection (IsolationForest)
    # ------------------------------------------------------------------

    def detect_anomalies_ml(
        self,
        tasks_actual: List[Dict],
        contamination: float = 0.1,
        min_samples: int = 10
    ) -> List[Dict]:
        """
        Поиск операций с аномальным поведением через IsolationForest.

        Признаки считаются из реальных, измеримых характеристик работы:
          - schedule_ratio: во сколько раз уже прошедшее время превышает
            плановую длительность (>1 значит работа уже не укладывается
            в срок, хотя формально ещё не завершена)
          - labor_intensity: фактические labor_hours относительно
            "ожидаемых" (duration_days * people_count * 8ч) — сильное
            отклонение говорит либо о недооценке трудоёмкости при
            планировании, либо о проблеме на месте
          - people_density: people_count относительно длительности —
            подозрительно большие бригады на короткие работы (и наоборот)

        Раньше здесь использовались две фичи progress/(1-progress), которые
        линейно зависимы друг от друга — на таких данных IsolationForest
        физически не может найти ничего осмысленного, только выбросы по
        единственной реальной оси. Сейчас признаки независимы и опираются
        на реальные поля из operations, а не на несуществующий "progress".
        """
        if not HAS_SKLEARN or not tasks_actual:
            return []

        if len(tasks_actual) < min_samples:
            logger.info(
                f"Недостаточно операций для anomaly detection: "
                f"{len(tasks_actual)} < {min_samples}"
            )
            return []

        try:
            features = []
            ids = []
            meta = []
            for index, task in enumerate(tasks_actual):
                vector, details = self._anomaly_feature_vector(task)
                features.append(vector)
                ids.append(task.get("id", task.get("operation_id", index)))
                meta.append(details)

            X = np.asarray(features, dtype=float)
            # Prefer the versioned model trained on completed operation history.
            # Fall back to a local fit only when no compatible saved model exists.
            model = self.anomaly_model
            if model is None or getattr(model, "n_features_in_", X.shape[1]) != X.shape[1]:
                model = IsolationForest(
                    contamination=contamination,
                    random_state=42,
                    n_estimators=150
                )
                model.fit(X)
            preds = model.predict(X)
            scores = model.decision_function(X)

            anomalies = []
            for i, pred in enumerate(preds):
                if pred == -1:
                    reason_parts = []
                    if meta[i]["schedule_ratio"] > 1.2:
                        reason_parts.append("сильно вышла за плановый срок")
                    if meta[i]["labor_intensity"] > 1.5:
                        reason_parts.append("трудозатраты сильно выше плана")
                    elif meta[i]["labor_intensity"] < 0.3:
                        reason_parts.append("трудозатраты подозрительно ниже плана")
                    reason = "; ".join(reason_parts) or "нетипичное сочетание признаков"

                    anomalies.append({
                        "task_id": ids[i],
                        "anomaly_score": float(scores[i]),
                        "type": "ml_anomaly",
                        "message": f"AI считает операцию аномальной: {reason}",
                        **meta[i]
                    })
            return anomalies
        except Exception as e:
            logger.warning(f"ML anomaly detection failed: {e}")
            return []

    # ------------------------------------------------------------------
    # Обучение модели задержек (на исторических данных)
    # ------------------------------------------------------------------

    def train_delay_model(
        self,
        historical: List[Dict],
        save: bool = True
    ) -> Dict[str, Any]:
        """
        Обучение GradientBoostingRegressor на исторических данных.
        
        historical — список словарей вида:
        {
            "duration_days": 8,
            "priority": 3,
            "required_skills": [...],
            "dependencies": [...],
            "total_float": 2.0,
            "is_critical": True,
            "progress": 1.0,
            "actual_delay_days": 2.5          # ← целевая переменная
        }
        """

        # Train anomaly detection on the same measurable features used at inference.
        try:
            if HAS_SKLEARN and len(historical) >= 20:
                X_anom = np.asarray([
                    self._anomaly_feature_vector(row)[0] for row in historical
                ], dtype=float)
                self.anomaly_model = IsolationForest(
                    contamination=0.1,
                    random_state=42,
                    n_estimators=150,
                )
                self.anomaly_model.fit(X_anom)
                logger.info(
                    "Anomaly model (IsolationForest) trained on %s samples",
                    len(X_anom),
                )
        except Exception as e:
            logger.warning("Anomaly model training skipped: %s", e)
            

        if not HAS_SKLEARN:
            return {"success": False, "message": "scikit-learn не установлен"}

        if len(historical) < 20:
            return {
                "success": False,
                "message": f"Мало данных для обучения ({len(historical)}). Нужно хотя бы 20–30 записей."
            }

        X, y = [], []
        for row in historical:
            is_crit = bool(row.get("is_critical", False))
            feat = self._task_features(row, is_critical=is_crit)
            X.append(feat)
            y.append(float(row.get("actual_delay_days", 0)))

        X = np.array(X)
        y = np.array(y)

        model = GradientBoostingRegressor(
            n_estimators=120,
            max_depth=4,
            learning_rate=0.08,
            random_state=42
        )
        model.fit(X, y)
        self.delay_model = model

        train_score = model.score(X, y)

        self._delay_train_meta = {
            "r2_train": round(float(train_score), 3),
            "samples": int(len(historical)),
            "trained_at": datetime.now().isoformat(),
        }

        if save:
            self.save_models()

        from .explainability.feature_importance import (
            extract_feature_importances,
            build_explanation_payload,
        )

        return {
            "success": True,
            "samples": len(historical),
            "r2_train": round(float(train_score), 3),
            "message": "Модель прогноза задержек обучена",
            "feature_importances": extract_feature_importances(model),
            "explanation": build_explanation_payload(
                model,
                r2_train=round(float(train_score), 3),
                samples=len(historical),
            ),
        }