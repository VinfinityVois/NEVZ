"""Production ML observability: prediction/outcome ledger and historical metrics."""
from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional


SCHEMA = """
CREATE TABLE IF NOT EXISTS ml_prediction_feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    operation_id TEXT,
    op_number TEXT,
    predicted_at TEXT NOT NULL,
    model_version TEXT,
    predicted_delay_days REAL,
    actual_delay_days REAL,
    completed_at TEXT,
    post TEXT,
    shift TEXT,
    brigade_id TEXT,
    operation_type TEXT,
    features_json TEXT NOT NULL DEFAULT '{}',
    source TEXT NOT NULL DEFAULT 'prediction',
    UNIQUE(operation_id, op_number, model_version)
);
CREATE INDEX IF NOT EXISTS idx_ml_feedback_predicted_at
    ON ml_prediction_feedback(predicted_at);
CREATE INDEX IF NOT EXISTS idx_ml_feedback_completed_at
    ON ml_prediction_feedback(completed_at);
CREATE INDEX IF NOT EXISTS idx_ml_feedback_version
    ON ml_prediction_feedback(model_version);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _finite_nonnegative(value: Any, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field}: ожидается число")
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"{field}: значение должно быть конечным и неотрицательным")
    return result


def _period_key(value: str, period: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if period == "day":
        return parsed.date().isoformat()
    if period == "week":
        year, week, _ = parsed.isocalendar()
        return f"{year}-W{week:02d}"
    return f"{parsed.year:04d}-{parsed.month:02d}"


class MLMonitoringStore:
    def __init__(self, db_path: str):
        self.db_path = str(Path(db_path).expanduser().resolve())
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def record_prediction(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        predicted = _finite_nonnegative(payload.get("predicted_delay_days"), "predicted_delay_days")
        operation_id = str(payload.get("operation_id") or payload.get("id") or "").strip() or None
        op_number = str(payload.get("op_number") or "").strip() or None
        version = str(payload.get("model_version") or "unknown").strip()
        if not operation_id and not op_number:
            raise ValueError("Нужен operation_id или op_number для связи прогноза с фактом")
        fields = {
            "post": payload.get("post"),
            "shift": payload.get("shift") or payload.get("shift_id"),
            "brigade_id": payload.get("brigade_id"),
            "operation_type": payload.get("operation_type") or payload.get("type"),
        }
        features = payload.get("features") or {}
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO ml_prediction_feedback
                (operation_id,op_number,predicted_at,model_version,predicted_delay_days,
                 post,shift,brigade_id,operation_type,features_json,source)
                VALUES(?,?,?,?,?,?,?,?,?,?, 'prediction')
                ON CONFLICT(operation_id,op_number,model_version) DO UPDATE SET
                    predicted_at=excluded.predicted_at,
                    predicted_delay_days=excluded.predicted_delay_days,
                    post=COALESCE(excluded.post,ml_prediction_feedback.post),
                    shift=COALESCE(excluded.shift,ml_prediction_feedback.shift),
                    brigade_id=COALESCE(excluded.brigade_id,ml_prediction_feedback.brigade_id),
                    operation_type=COALESCE(excluded.operation_type,ml_prediction_feedback.operation_type),
                    features_json=excluded.features_json""",
                (operation_id, op_number, str(payload.get("predicted_at") or _now()),
                 version, predicted, fields["post"], fields["shift"], fields["brigade_id"],
                 fields["operation_type"], json.dumps(features, ensure_ascii=False, default=str)),
            )
        return {"success": True, "recorded": True, "operation_id": operation_id,
                "op_number": op_number, "model_version": version}

    def record_actual(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        from ai.training_data_pipeline import row_to_sample
        sample = row_to_sample(payload)
        if sample is None:
            return {"success": True, "accepted": False,
                    "detail": "Для обратной связи нужны completed, actual_end и плановая длительность"}
        operation_id = str(sample.get("operation_id") or payload.get("id") or "").strip() or None
        op_number = str(sample.get("op_number") or "").strip() or None
        actual = float(sample["actual_delay_days"])
        if not math.isfinite(actual):
            raise ValueError("actual_delay_days: значение должно быть конечным")
        completed_at = str(sample.get("actual_end") or _now())
        fields = {
            "post": payload.get("post"),
            "shift": payload.get("shift") or payload.get("shift_id"),
            "brigade_id": payload.get("brigade_id"),
            "operation_type": payload.get("operation_type") or payload.get("type"),
        }
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id FROM ml_prediction_feedback
                   WHERE (operation_id=? AND ? IS NOT NULL)
                      OR (op_number=? AND ? IS NOT NULL)""",
                (operation_id, operation_id, op_number, op_number),
            ).fetchall()
            if rows:
                conn.execute(
                    """UPDATE ml_prediction_feedback SET actual_delay_days=?,completed_at=?,
                       post=COALESCE(post,?),shift=COALESCE(shift,?),
                       brigade_id=COALESCE(brigade_id,?),operation_type=COALESCE(operation_type,?)
                       WHERE (operation_id=? AND ? IS NOT NULL)
                          OR (op_number=? AND ? IS NOT NULL)""",
                    (actual, completed_at, fields["post"], fields["shift"], fields["brigade_id"],
                     fields["operation_type"], operation_id, operation_id, op_number, op_number),
                )
            else:
                conn.execute(
                    """INSERT INTO ml_prediction_feedback
                    (operation_id,op_number,predicted_at,model_version,actual_delay_days,
                     completed_at,post,shift,brigade_id,operation_type,features_json,source)
                    VALUES(?,?,?, 'untracked', ?,?,?,?,?,?,?, 'actual_without_prediction')""",
                    (operation_id, op_number, completed_at, actual, completed_at,
                     fields["post"], fields["shift"], fields["brigade_id"], fields["operation_type"],
                     json.dumps(sample, ensure_ascii=False, default=str)),
                )
            count = conn.execute(
                "SELECT COUNT(*) FROM ml_prediction_feedback WHERE actual_delay_days IS NOT NULL"
            ).fetchone()[0]
        return {"success": True, "accepted": True, "operation_id": operation_id,
                "op_number": op_number, "actual_delay_days": actual,
                "matched_predictions": len(rows), "feedback_records": int(count)}

    def analytics(self, period: str = "month", limit: int = 24) -> Dict[str, Any]:
        if period not in ("day", "week", "month"):
            raise ValueError("period должен быть day, week или month")
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(
                """SELECT * FROM ml_prediction_feedback
                   WHERE predicted_delay_days IS NOT NULL AND actual_delay_days IS NOT NULL
                   ORDER BY completed_at DESC LIMIT 10000"""
            )]
            total_actual = conn.execute(
                "SELECT COUNT(*) FROM ml_prediction_feedback WHERE actual_delay_days IS NOT NULL"
            ).fetchone()[0]
            unmatched_actual = conn.execute(
                """SELECT COUNT(*) FROM ml_prediction_feedback
                   WHERE actual_delay_days IS NOT NULL AND predicted_delay_days IS NULL"""
            ).fetchone()[0]
        buckets = defaultdict(list)
        for row in rows:
            key = _period_key(row.get("completed_at") or row["predicted_at"], period)
            buckets[key].append(row)
        trend = []
        for key in sorted(buckets)[-max(1, min(int(limit), 120)):]:
            group = buckets[key]
            errors = [float(r["predicted_delay_days"]) - float(r["actual_delay_days"]) for r in group]
            trend.append({
                "period": key, "samples": len(group),
                "mae": round(sum(abs(e) for e in errors) / len(errors), 6),
                "rmse": round(math.sqrt(sum(e * e for e in errors) / len(errors)), 6),
                "bias": round(sum(errors) / len(errors), 6),
            })

        dimensions = {}
        for field in ("post", "shift", "brigade_id", "operation_type"):
            groups = defaultdict(list)
            for row in rows:
                label = row.get(field)
                if label not in (None, ""):
                    groups[str(label)].append(float(row["predicted_delay_days"]) - float(row["actual_delay_days"]))
            dimensions[field] = [
                {"key": key, "samples": len(errors),
                 "mae": round(sum(abs(e) for e in errors) / len(errors), 6),
                 "rmse": round(math.sqrt(sum(e * e for e in errors) / len(errors)), 6),
                 "bias": round(sum(errors) / len(errors), 6)}
                for key, errors in sorted(groups.items())
            ]
        return {
            "period": period, "trend": trend, "dimensions": dimensions,
            "matched_prediction_samples": len(rows), "completed_feedback_records": int(total_actual),
            "unmatched_feedback_records": int(unmatched_actual),
            "dimension_availability": {
                field: bool(dimensions[field]) for field in dimensions
            },
            "note": "Метрики считаются только по операциям, для которых сохранены и прогноз, и фактический результат.",
        }


def compare_model_versions(db_path: str, model_dir: str, limit: int = 20) -> Dict[str, Any]:
    """Evaluate every production artifact on one identical chronological holdout."""
    import joblib
    import numpy as np
    from ai.predictor import Predictor
    from ai.training_data_pipeline import load_operations_from_db, build_samples_from_rows

    root = Path(model_dir).expanduser().resolve()
    with sqlite3.connect(db_path, timeout=30) as conn:
        conn.row_factory = sqlite3.Row
        versions = [dict(r) for r in conn.execute(
            """SELECT version,status,dataset_kind,artifact_dir,metrics_json
               FROM ml_model_versions WHERE dataset_kind='production'
               ORDER BY created_at DESC LIMIT ?""",
            (max(1, min(int(limit), 50)),),
        )]
    samples, _ = build_samples_from_rows(load_operations_from_db(db_path))
    samples.sort(key=lambda row: str(row.get("actual_end") or ""))
    if len(samples) < 10:
        return {"success": True, "samples": len(samples), "holdout_samples": 0,
                "versions": [], "message": "Недостаточно завершённых операций для общего holdout"}
    split_at = max(1, int(math.floor(len(samples) * 0.8)))
    holdout = samples[split_at:]
    actual = np.asarray([float(row["actual_delay_days"]) for row in holdout], dtype=float)
    predictor = Predictor(config={"model_dir": str(root)})
    X = np.vstack([
        predictor._task_features(row, is_critical=bool(row.get("is_critical")))
        for row in holdout
    ])
    evaluated = []
    for version in versions:
        artifact_dir = Path(version["artifact_dir"]).resolve()
        if artifact_dir.parent != (root / "versions").resolve():
            continue
        model_path = artifact_dir / "delay_model.joblib"
        if not model_path.is_file():
            evaluated.append({"version": version["version"], "status": version["status"],
                              "available": False, "reason": "Артефакт модели отсутствует"})
            continue
        try:
            model = joblib.load(model_path)
            predicted = np.maximum(0.0, model.predict(X))
            errors = predicted - actual
            evaluated.append({
                "version": version["version"], "status": version["status"],
                "available": True, "samples": int(len(actual)),
                "mae": round(float(np.mean(np.abs(errors))), 6),
                "rmse": round(float(np.sqrt(np.mean(np.square(errors)))), 6),
                "bias": round(float(np.mean(errors)), 6),
            })
        except Exception as exc:
            evaluated.append({"version": version["version"], "status": version["status"],
                              "available": False, "reason": str(exc)})
    evaluated.sort(key=lambda item: (not item.get("available", False), item.get("mae", float("inf"))))
    return {
        "success": True, "dataset_kind": "production",
        "total_samples": len(samples), "holdout_samples": len(holdout),
        "holdout_from": holdout[0].get("actual_end"),
        "holdout_to": holdout[-1].get("actual_end"),
        "versions": evaluated,
        "note": "Все доступные версии оценены на одном и том же последнем хронологическом holdout; это обеспечивает прямую сопоставимость.",
    }
