"""Admin API for the versioned NEVZ ML training manager."""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from auth_api import require_admin
from ai.training_manager import MLTrainingManager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai/ml-training", tags=["ML Training"], dependencies=[Depends(require_admin)])


def _manager() -> MLTrainingManager:
    db_path = os.environ.get("NEVZ_DB_PATH", "").strip()
    if not db_path:
        from ai_endpoints import get_db_path
        db_path = get_db_path()
    from ai_endpoints import get_engine
    engine = get_engine()
    predictor = getattr(engine, "predictor", None)
    if predictor is None:
        raise HTTPException(status_code=503, detail="ML Predictor недоступен")

    normalized_db = Path(db_path).expanduser().resolve().as_posix().lower()
    is_demo = "/data/demo/" in normalized_db or "manufacturing_demo" in normalized_db
    if is_demo:
        # Keep synthetic registry/artifacts separate and never compare them to
        # or promote them over the production predictor.
        demo_model_dir = Path(predictor.model_dir).expanduser().resolve() / "demo"
        return MLTrainingManager(db_path, str(demo_model_dir), predictor=None)
    return MLTrainingManager(db_path, str(predictor.model_dir), predictor=predictor)


@router.get("/status")
def ml_training_status():
    return _manager().status()


@router.get("/history")
def ml_training_history(limit: int = 30):
    return {"runs": _manager().history(limit)}


@router.post("/rollback")
def ml_training_rollback(payload: dict):
    version = str(payload.get("version") or "").strip()
    try:
        return _manager().rollback(version)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception:
        logger.exception("ML model rollback failed")
        raise HTTPException(status_code=500, detail="Не удалось восстановить версию модели")


@router.post("/run")
def ml_training_run(payload: dict | None = None):
    payload = payload or {}
    return _manager().run(force=payload.get("force") is True)


async def daily_ml_training_loop():
    """Run at 02:00 UTC once per day; data-quality checks may safely skip a run."""
    while True:
        now = datetime.now(timezone.utc)
        next_run = datetime.combine(now.date(), time(2, 0), tzinfo=timezone.utc)
        if next_run <= now:
            next_run += timedelta(days=1)
        await asyncio.sleep(max(1.0, (next_run - now).total_seconds()))
        try:
            result = await asyncio.to_thread(_manager().run)
            logger.info("Daily NEVZ ML training: %s", result)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Daily NEVZ ML training failed")


@router.get("/analytics")
def ml_training_analytics(period: str = "month", limit: int = 24):
    """Historical MAE/RMSE trends and error breakdown by production dimensions."""
    from ai.ml_monitoring import MLMonitoringStore
    manager = _manager()
    try:
        return MLMonitoringStore(manager.db_path).analytics(period=period, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/prediction")
def ml_training_record_prediction(payload: dict):
    """Persist a prediction so it can later be matched with the operation outcome."""
    from ai.ml_monitoring import MLMonitoringStore
    manager = _manager()
    try:
        payload = dict(payload)
        payload.setdefault("model_version", manager.status().get("active_version") or "unversioned")
        return MLMonitoringStore(manager.db_path).record_prediction(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/feedback")
def ml_training_record_feedback(payload: dict):
    """Attach a completed operation fact to all saved predictions for that operation."""
    from ai.ml_monitoring import MLMonitoringStore
    manager = _manager()
    try:
        return MLMonitoringStore(manager.db_path).record_actual(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/compare-versions")
def ml_training_compare_versions(limit: int = 20):
    """Compare registered production artifacts on the same chronological holdout."""
    from ai.ml_monitoring import compare_model_versions
    manager = _manager()
    try:
        return compare_model_versions(manager.db_path, str(manager.model_dir), limit=limit)
    except Exception:
        logger.exception("ML version comparison failed")
        raise HTTPException(status_code=500, detail="Не удалось сравнить версии на общем holdout")
