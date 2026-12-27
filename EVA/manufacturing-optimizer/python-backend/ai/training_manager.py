"""Safe, versioned ML retraining manager for NEVZ.

Training uses only validated operation facts. Candidate artifacts are isolated from
the active predictor until a chronological holdout evaluation has passed.
"""
from __future__ import annotations

import json
import hashlib
import logging
import math
import shutil
import sqlite3
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from ai.predictor import HAS_SKLEARN, Predictor
from ai.training_data_pipeline import MIN_TRAINING_SAMPLES

logger = logging.getLogger(__name__)
MIN_SAMPLES = MIN_TRAINING_SAMPLES
HOLDOUT_FRACTION = 0.2
_TRAINING_LOCK = threading.Lock()
MODEL_REGISTRY_SCHEMA = """
CREATE TABLE IF NOT EXISTS ml_training_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    dataset_kind TEXT NOT NULL,
    samples_total INTEGER NOT NULL DEFAULT 0,
    samples_train INTEGER NOT NULL DEFAULT 0,
    samples_validation INTEGER NOT NULL DEFAULT 0,
    candidate_mae REAL,
    active_mae REAL,
    promoted INTEGER NOT NULL DEFAULT 0,
    model_version TEXT,
    message TEXT
);
CREATE TABLE IF NOT EXISTS ml_model_versions (
    version TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    dataset_kind TEXT NOT NULL,
    samples_total INTEGER NOT NULL,
    validation_mae REAL,
    validation_baseline_mae REAL,
    artifact_dir TEXT NOT NULL,
    metrics_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ml_training_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _mae(actual: np.ndarray, predicted: np.ndarray) -> float:
    return float(np.mean(np.abs(actual - predicted)))


def _rmse(actual: np.ndarray, predicted: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(actual - predicted))))


def _passes_delay_quality_gate(candidate_mae: float, baseline_mae: float,
                               active_mae: Optional[float]) -> bool:
    """Candidate must beat the naive baseline and not regress the active model."""
    values = [candidate_mae, baseline_mae]
    if active_mae is not None:
        values.append(active_mae)
    if not all(math.isfinite(float(value)) for value in values):
        return False
    beats_baseline = candidate_mae < baseline_mae - 1e-9
    does_not_regress_active = active_mae is None or candidate_mae <= active_mae + 1e-9
    return beats_baseline and does_not_regress_active


class MLTrainingManager:
    """Coordinates candidate training, holdout evaluation and safe promotion."""

    def __init__(self, db_path: str, model_dir: str, predictor: Optional[Predictor] = None):
        self.db_path = str(Path(db_path).expanduser().resolve())
        self.model_dir = Path(model_dir).expanduser().resolve()
        self.versions_dir = self.model_dir / "versions"
        self.versions_dir.mkdir(parents=True, exist_ok=True)
        self.predictor = predictor
        self._ensure_schema()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self):
        with self._connect() as conn:
            conn.executescript(MODEL_REGISTRY_SCHEMA)

    def _dataset_kind(self) -> str:
        normalized = self.db_path.replace("\\", "/").lower()
        return "synthetic_demo" if "/data/demo/" in normalized or "manufacturing_demo" in normalized else "production"

    def _load_samples(self) -> List[Dict[str, Any]]:
        from ai.training_data_pipeline import load_operations_from_db, build_samples_from_rows
        rows = load_operations_from_db(self.db_path)
        samples, _ = build_samples_from_rows(rows)
        # Stable chronological ordering makes the holdout representative of newer work.
        samples.sort(key=lambda row: str(row.get("actual_end") or ""))
        return samples

    def status(self) -> Dict[str, Any]:
        with self._connect() as conn:
            state = {r["key"]: r["value"] for r in conn.execute("SELECT key,value FROM ml_training_state")}
            latest = conn.execute("SELECT * FROM ml_training_runs ORDER BY id DESC LIMIT 1").fetchone()
            versions = conn.execute(
                "SELECT version,created_at,status,dataset_kind,samples_total,validation_mae,validation_baseline_mae,metrics_json FROM ml_model_versions ORDER BY created_at DESC LIMIT 10"
            ).fetchall()
        now = datetime.now(timezone.utc)
        next_run = now.replace(hour=2, minute=0, second=0, microsecond=0)
        if next_run <= now:
            from datetime import timedelta
            next_run += timedelta(days=1)
        return {
            "enabled": HAS_SKLEARN,
            "dataset_kind": self._dataset_kind(),
            "schedule": "daily at 02:00 UTC",
            "schedule_timezone": "UTC",
            "last_run_at": state.get("last_run_at"),
            "next_run_at": next_run.isoformat(),
            "active_version": state.get("active_version"),
            "latest_run": dict(latest) if latest else None,
            "versions": [dict(row) for row in versions],
            "min_samples": MIN_SAMPLES,
        }

    def history(self, limit: int = 30) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM ml_training_runs ORDER BY id DESC LIMIT ?", (max(1, min(int(limit), 100)),)
            )]

    def run(self, force: bool = False) -> Dict[str, Any]:
        if not _TRAINING_LOCK.acquire(blocking=False):
            return {"success": False, "status": "busy", "promoted": False,
                    "message": "Обучение уже выполняется в другом запросе"}
        try:
            return self._run_once(force=force)
        finally:
            _TRAINING_LOCK.release()

    def _run_once(self, force: bool = False) -> Dict[str, Any]:
        started = _utc_now()
        dataset_kind = self._dataset_kind()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            lock_row = conn.execute(
                "SELECT value FROM ml_training_state WHERE key='training_lock_until'"
            ).fetchone()
            lock_until = lock_row["value"] if lock_row else None
            if lock_until and lock_until > started:
                return {
                    "success": False, "status": "busy", "promoted": False,
                    "dataset_kind": dataset_kind,
                    "message": "Обучение уже выполняется в другом процессе",
                }
            from datetime import timedelta
            lease_until = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
            conn.execute(
                "INSERT OR REPLACE INTO ml_training_state(key,value) VALUES('training_lock_until',?)",
                (lease_until,),
            )
            cursor = conn.execute(
                "INSERT INTO ml_training_runs(started_at,status,dataset_kind,message) VALUES(?,?,?,?)",
                (started, "running", dataset_kind, "Сбор и проверка фактических данных"),
            )
            run_id = cursor.lastrowid

        try:
            if not HAS_SKLEARN:
                raise RuntimeError("scikit-learn не установлен")
            samples = self._load_samples()
            total = len(samples)
            # Include every model input as well as the target and event date.
            # A correction to labour, crew size, priority or post must trigger retraining.
            fingerprint_payload = [
                {
                    "operation": str(row.get("op_number") or row.get("operation_id") or ""),
                    "actual_end": str(row.get("actual_end") or ""),
                    "delay": round(float(row.get("actual_delay_days") or 0.0), 8),
                    "duration": round(float(row.get("duration_days") or row.get("duration") or 0.0), 8),
                    "labor_hours": round(float(row.get("labor_hours") or 0.0), 8),
                    "people_count": round(float(row.get("people_count") or 0.0), 8),
                    "priority": round(float(row.get("priority") or 0.0), 8),
                    "deps_count": round(float(row.get("deps_count") or 0.0), 8),
                    "next_count": round(float(row.get("next_count") or 0.0), 8),
                    "time_reserve": round(float(row.get("time_reserve") or row.get("total_float") or 0.0), 8),
                    "post": round(float(row.get("post") or 0.0), 8),
                    "is_critical": bool(row.get("is_critical")),
                }
                for row in samples
            ]
            dataset_fingerprint = hashlib.sha256(
                json.dumps(fingerprint_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            with self._connect() as conn:
                previous = conn.execute(
                    "SELECT value FROM ml_training_state WHERE key='dataset_fingerprint'"
                ).fetchone()
            if previous and previous["value"] == dataset_fingerprint and not force:
                return self._finish(
                    run_id, "skipped", total, 0, 0, None, None, False, None,
                    "Новых или изменённых фактических данных нет; действующая модель сохранена",
                )
            if total < MIN_SAMPLES:
                return self._finish(run_id, "skipped", total, 0, 0, None, None, False, None,
                                    f"Недостаточно фактов: {total}; требуется минимум {MIN_SAMPLES}")

            split_at = max(20, int(math.floor(total * (1.0 - HOLDOUT_FRACTION))))
            if total - split_at < 5:
                return self._finish(run_id, "skipped", total, split_at, total-split_at, None, None, False, None,
                                    "Недостаточно примеров для независимой проверки")
            train_rows, validation_rows = samples[:split_at], samples[split_at:]
            y_valid = np.asarray([float(row["actual_delay_days"]) for row in validation_rows], dtype=float)

            with tempfile.TemporaryDirectory(prefix="nevz-ml-candidate-") as tmp:
                candidate = Predictor(config={"model_dir": tmp})
                trained = candidate.train_delay_model(train_rows, save=True)
                if not trained.get("success") or candidate.delay_model is None:
                    raise RuntimeError(trained.get("message", "Не удалось обучить модель-кандидат"))
                X_valid = np.vstack([
                    candidate._task_features(row, is_critical=bool(row.get("is_critical")))
                    for row in validation_rows
                ])
                candidate_predictions = np.maximum(0.0, candidate.delay_model.predict(X_valid))
                candidate_mae = _mae(y_valid, candidate_predictions)
                candidate_rmse = _rmse(y_valid, candidate_predictions)

                # Explicit train-vs-holdout diagnostics: a high train score alone
                # is not evidence of generalization.
                X_train = np.vstack([
                    candidate._task_features(row, is_critical=bool(row.get("is_critical")))
                    for row in train_rows
                ])
                y_train = np.asarray([float(row["actual_delay_days"]) for row in train_rows], dtype=float)
                train_predictions = np.maximum(0.0, candidate.delay_model.predict(X_train))
                train_mae = _mae(y_train, train_predictions)
                train_rmse = _rmse(y_train, train_predictions)
                overfit_gap = max(0.0, candidate_mae - train_mae)
                overfit_ratio = candidate_mae / max(train_mae, 1e-9)
                overfit_warning = overfit_gap > 0.25 and overfit_ratio > 1.5

                # A simple median predictor is the minimum baseline every candidate
                # must beat; training R² alone is never a promotion criterion.
                baseline_value = max(0.0, float(np.median([
                    float(row["actual_delay_days"]) for row in train_rows
                ])))
                baseline_predictions = np.full(y_valid.shape, baseline_value, dtype=float)
                baseline_mae = _mae(y_valid, baseline_predictions)

                active_mae = None
                if self.predictor is not None and self.predictor.delay_model is not None:
                    active_predictions = np.maximum(0.0, self.predictor.delay_model.predict(X_valid))
                    active_mae = _mae(y_valid, active_predictions)

                anomaly_metrics = {"available": False, "evaluation": "unsupervised_holdout_diagnostics"}
                if candidate.anomaly_model is not None:
                    X_anomaly_valid = np.asarray([
                        candidate._anomaly_feature_vector(row)[0] for row in validation_rows
                    ], dtype=float)
                    anomaly_scores = candidate.anomaly_model.decision_function(X_anomaly_valid)
                    anomaly_predictions = candidate.anomaly_model.predict(X_anomaly_valid)
                    anomaly_metrics = {
                        "available": True,
                        "evaluation": "unsupervised_holdout_diagnostics",
                        "validation_samples": int(len(X_anomaly_valid)),
                        "anomaly_count": int(np.sum(anomaly_predictions == -1)),
                        "anomaly_rate": round(float(np.mean(anomaly_predictions == -1)), 6),
                        "score_p05": round(float(np.percentile(anomaly_scores, 5)), 6),
                        "score_median": round(float(np.median(anomaly_scores)), 6),
                        "score_p95": round(float(np.percentile(anomaly_scores, 95)), 6),
                        "accuracy": None,
                        "note": "Без размеченных аномалий accuracy не рассчитывается",
                    }

                # Promotion requires beating the naive baseline and not regressing
                # against the currently active production model.
                beats_baseline = candidate_mae < baseline_mae - 1e-9
                does_not_regress_active = active_mae is None or candidate_mae <= active_mae + 1e-9
                quality_gate_passed = _passes_delay_quality_gate(
                    candidate_mae, baseline_mae, active_mae
                )
                promoted = dataset_kind != "synthetic_demo" and quality_gate_passed
                version = datetime.now(timezone.utc).strftime("v%Y%m%dT%H%M%SZ") + ("-demo" if dataset_kind == "synthetic_demo" else "-prod") + f"-r{run_id}"
                version_dir = self.versions_dir / version
                shutil.copytree(tmp, version_dir)

                metrics = {
                    "candidate_mae": round(candidate_mae, 6),
                    "candidate_rmse": round(candidate_rmse, 6),
                    "baseline_mae": round(baseline_mae, 6),
                    "active_mae": round(active_mae, 6) if active_mae is not None else None,
                    "beats_baseline": beats_baseline,
                    "does_not_regress_active": does_not_regress_active,
                    "quality_gate_passed": quality_gate_passed,
                    "validation_samples": len(validation_rows),
                    "train_samples": len(train_rows),
                    "r2_train": trained.get("r2_train"),
                    "train_mae": round(train_mae, 6),
                    "train_rmse": round(train_rmse, 6),
                    "validation_mae": round(candidate_mae, 6),
                    "validation_rmse": round(candidate_rmse, 6),
                    "overfit_gap_mae": round(overfit_gap, 6),
                    "overfit_ratio_mae": round(overfit_ratio, 6),
                    "overfit_warning": overfit_warning,
                    "holdout_fraction": HOLDOUT_FRACTION,
                    "anomaly_detection": anomaly_metrics,
                }
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO ml_model_versions(version,created_at,status,dataset_kind,samples_total,validation_mae,validation_baseline_mae,artifact_dir,metrics_json) VALUES(?,?,?,?,?,?,?,?,?)",
                        (version, _utc_now(), "candidate", dataset_kind, total, candidate_mae, baseline_mae, str(version_dir), json.dumps(metrics)),
                    )

                if promoted:
                    # Keep artifacts versioned; only replace the active model after validation.
                    for name in ("delay_model.joblib", "delay_train_meta.json", "anomaly_model.joblib"):
                        source = version_dir / name
                        if source.exists():
                            target = self.model_dir / name
                            temp_target = target.with_suffix(target.suffix + ".candidate")
                            shutil.copy2(source, temp_target)
                            temp_target.replace(target)
                    if self.predictor is not None:
                        self.predictor._load_models()
                    with self._connect() as conn:
                        conn.execute("UPDATE ml_model_versions SET status='active' WHERE version=?", (version,))
                        conn.execute("UPDATE ml_model_versions SET status='superseded' WHERE status='active' AND version<>?", (version,))
                        conn.execute("INSERT OR REPLACE INTO ml_training_state(key,value) VALUES('active_version',?)", (version,))
                else:
                    with self._connect() as conn:
                        conn.execute("UPDATE ml_model_versions SET status=? WHERE version=?", ("candidate_only" if dataset_kind == "synthetic_demo" else "rejected", version))

                with self._connect() as conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO ml_training_state(key,value) VALUES('dataset_fingerprint',?)",
                        (dataset_fingerprint,),
                    )
                return self._finish(
                    run_id, "promoted" if promoted else ("candidate_only" if dataset_kind == "synthetic_demo" else "rejected"), total, len(train_rows), len(validation_rows),
                    candidate_mae, active_mae, promoted, version,
                    ("Кандидат опубликован: MAE лучше базового прогноза" if promoted else (
                        "Демо-кандидат сохранён отдельно и не заменяет производственную модель" if dataset_kind == "synthetic_demo"
                        else ("Кандидат не превзошёл медианный baseline; активная версия сохранена" if not beats_baseline
                              else "Кандидат хуже действующей модели; активная версия сохранена")
                    )),
                )
        except Exception as exc:
            logger.exception("NEVZ ML training run failed")
            return self._finish(run_id, "failed", 0, 0, 0, None, None, False, None, str(exc))

    def rollback(self, version: str) -> Dict[str, Any]:
        """Restore a previously published production model version."""
        if self._dataset_kind() != "production":
            raise ValueError("Откат доступен только для производственной модели")
        if not version or not all(ch.isalnum() or ch in "T:_-" for ch in version):
            raise ValueError("Некорректный идентификатор версии")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM ml_model_versions WHERE version=? AND dataset_kind='production'",
                (version,),
            ).fetchone()
        if row is None or row["status"] not in ("active", "superseded"):
            raise ValueError("Версия не найдена или не может быть восстановлена")
        artifact_dir = Path(row["artifact_dir"]).resolve()
        if artifact_dir.parent != self.versions_dir.resolve() or not artifact_dir.is_dir():
            raise ValueError("Каталог артефактов версии недоступен или находится вне реестра")
        if not (artifact_dir / "delay_model.joblib").is_file():
            raise ValueError("В версии отсутствует файл модели задержек")
        for name in ("delay_model.joblib", "delay_train_meta.json", "anomaly_model.joblib"):
            source = artifact_dir / name
            if source.exists():
                target = self.model_dir / name
                temporary = target.with_suffix(target.suffix + ".rollback")
                shutil.copy2(source, temporary)
                temporary.replace(target)
        if self.predictor is not None:
            self.predictor.model_dir = self.model_dir
            self.predictor.delay_model = None
            self.predictor.anomaly_model = None
            self.predictor._load_models()
        with self._connect() as conn:
            conn.execute("UPDATE ml_model_versions SET status='superseded' WHERE status='active'")
            conn.execute("UPDATE ml_model_versions SET status='active' WHERE version=?", (version,))
            conn.execute(
                "INSERT OR REPLACE INTO ml_training_state(key,value) VALUES('active_version',?)",
                (version,),
            )
        return {"success": True, "version": version, "message": f"Версия {version} восстановлена"}

    def _finish(self, run_id, status, total, train_count, valid_count, candidate_mae, active_mae,
                promoted, version, message):
        finished = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """UPDATE ml_training_runs SET finished_at=?,status=?,samples_total=?,samples_train=?,
                   samples_validation=?,candidate_mae=?,active_mae=?,promoted=?,model_version=?,message=? WHERE id=?""",
                (finished, status, total, train_count, valid_count, candidate_mae, active_mae,
                 int(bool(promoted)), version, message, run_id),
            )
            conn.execute("INSERT OR REPLACE INTO ml_training_state(key,value) VALUES('last_run_at',?)", (finished,))
            conn.execute("DELETE FROM ml_training_state WHERE key='training_lock_until'")
        return {
            "success": status in ("promoted", "rejected", "skipped"),
            "status": status, "run_id": run_id, "samples_total": total,
            "samples_train": train_count, "samples_validation": valid_count,
            "candidate_mae": candidate_mae, "active_mae": active_mae,
            "promoted": bool(promoted), "model_version": version, "message": message,
            "dataset_kind": self._dataset_kind(),
        }
