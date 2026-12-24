"""
AI Endpoints — API для работы с ИИ-движком планирования НЭВЗ.
"""

from typing import List, Dict, Optional, Any
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone as datetime_timezone
from fastapi import APIRouter, HTTPException, Body, UploadFile, File, Depends
from pydantic import BaseModel, Field, StrictBool, StrictInt
import json
import asyncio
import logging
import os
import sqlite3
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger(__name__)

from auth_api import require_admin
from production.model import SixPostProductionModel, ProductionModelError, ProductionPost
from production.time_units import hours_to_workdays, operation_duration_hours
from production.calendar import ProductionCalendar, ProductionCalendarError, WorkingInterval
from production.shift_manager import (CalendarException, ShiftBreak, ShiftCalendarError, ShiftTemplate, WeeklyShiftCalendar)
from production.interval_scheduler import IntervalScheduler, IntervalSchedulingError
from production.load_analytics import calculate_load_analytics
from production.config_store import (CalendarConfigStoreError, default_config_path, load_calendar_config, save_calendar_config)
from production.plan_store import (
    CalendarPlanStoreError, default_plan_path, save_calendar_plan,
    load_latest_calendar_plan, list_calendar_plan_snapshots, get_calendar_plan_snapshot,
)
from production.resource_calendar import intersect_calendars, subtract_intervals
from production.live_simulator import LiveProductionSimulator
from ai.qwen_gateway import get_qwen_config, complete_chat, check_connection

# --- Real-data ML pipeline (no synthetic rows) ---
try:
    from ai.training_data_pipeline import (
        load_operations_from_db,
        build_samples_from_rows,
        sync_samples_to_training_table,
        load_samples_from_training_table,
        analyze_operations,
        row_to_sample,
    )
except ImportError:
    try:
        from training_data_pipeline import (
            load_operations_from_db,
            build_samples_from_rows,
            sync_samples_to_training_table,
            load_samples_from_training_table,
            analyze_operations,
            row_to_sample,
        )
    except ImportError:
        load_operations_from_db = None
        build_samples_from_rows = None
        sync_samples_to_training_table = None
        load_samples_from_training_table = None
        analyze_operations = None
        row_to_sample = None
        logger.warning("training_data_pipeline not found — /ai/data/quality & train-from-db limited")


# --- Plan compare / horizons / lifecycle import ---
try:
    from ai.plan_compare import (
        normalize_horizon,
        horizon_window,
        filter_tasks_by_horizon,
        extract_plan_metrics,
        compare_plans,
        tasks_from_document_stub,
        save_snapshot,
        get_snapshot,
        list_snapshots,
        HORIZON_DAYS,
    )
except ImportError:
    try:
        from plan_compare import (
            normalize_horizon,
            horizon_window,
            filter_tasks_by_horizon,
            extract_plan_metrics,
            compare_plans,
            tasks_from_document_stub,
            save_snapshot,
            get_snapshot,
            list_snapshots,
            HORIZON_DAYS,
        )
    except ImportError:
        normalize_horizon = None
        horizon_window = None
        filter_tasks_by_horizon = None
        extract_plan_metrics = None
        compare_plans = None
        tasks_from_document_stub = None
        save_snapshot = None
        get_snapshot = None
        list_snapshots = None
        HORIZON_DAYS = {
            "day": 1, "week": 7, "month": 30, "quarter": 90,
            "half_year": 182, "year": 365,
        }
        logger.warning("plan_compare not found — /ai/plan/* limited")



try:
    from db_adapter import build_ai_plan_from_db, get_historical_for_ml
except ImportError:
    build_ai_plan_from_db = None
    get_historical_for_ml = None
    
# Импорт ИИ-движка
try:
    from ai import AIEngine
    from ai.engine import AIEngine as Engine
except ImportError:
    try:
        from python_backend.ai import AIEngine
    except ImportError:
        AIEngine = None
        logger.error("AI Engine не найден. Проверьте установку пакета ai.")

# router = APIRouter(prefix="/ai", tags=["AI"], dependencies=[Depends(require_admin)])
# 
# Глобальный экземпляр движка (можно заменить на dependency injection)
_engine: Optional[AIEngine] = None


# def get_db_path() -> str:
#     """Единый путь к manufacturing.db — тот же, что у api.py / db_unified"""
#     here = os.path.dirname(os.path.abspath(__file__))
#     # api/ → python-backend → manufacturing-optimizer/data/manufacturing.db
#     candidates = [
#         os.path.join(here, "..", "..", "data", "manufacturing.db"),  # EVA/.../data/
#         os.path.join(here, "..", "data", "manufacturing.db"),         # python-backend/data/
#         os.path.join(here, "..", "manufacturing.db"),
#         os.path.join(here, "manufacturing.db"),
#         "manufacturing.db",
#     ]
#     for c in candidates:
#         path = os.path.normpath(c)
#         if os.path.exists(path):
#             logger.info(f"DB path: {path}")
#             return path
#     # fallback — как в db_unified
#     fallback = os.path.normpath(os.path.join(here, "..", "..", "data", "manufacturing.db"))
#     logger.warning(f"DB not found, using fallback: {fallback}")
#     return fallback
def get_db_path() -> str:
    """Тот же manufacturing.db, что у API. Явный путь имеет приоритет."""
    configured_path = os.environ.get("NEVZ_DB_PATH", "").strip()
    if configured_path:
        # Не откатываемся к рабочей БД при ошибке demo path.
        return os.path.abspath(os.path.expanduser(configured_path))

    here = os.path.dirname(os.path.abspath(__file__))
    # __file__ = .../python-backend/api/ai_endpoints.py  ИЛИ  .../python-backend/ai_endpoints.py
    candidates = [
        # EVA/manufacturing-optimizer/data/manufacturing.db
        os.path.normpath(os.path.join(here, "..", "..", "data", "manufacturing.db")),
        # если ai_endpoints лежит в python-backend/ (не в api/)
        os.path.normpath(os.path.join(here, "..", "data", "manufacturing.db")),
        os.path.normpath(os.path.join(here, "data", "manufacturing.db")),
        os.path.normpath(os.path.join(here, "..", "manufacturing.db")),
        os.path.normpath(os.path.join(here, "manufacturing.db")),
    ]
    for path in candidates:
        if os.path.isfile(path):
            logger.info("DB path: %s", path)
            return path

    # ЖЁСТКО: вставь путь из Get-ChildItem, если candidates пустые
    hardcoded = r"C:\MYDESK\code\NEVZ\EVA\manufacturing-optimizer\data\manufacturing.db"
    if os.path.isfile(hardcoded):
        return hardcoded

    logger.warning("DB not found, fallback %s", candidates[0])
    return candidates[0]

def get_engine() -> AIEngine:
    global _engine
    if _engine is None:
        if AIEngine is None:
            raise HTTPException(status_code=503, detail="AI Engine недоступен")
        _engine = AIEngine(config={
            "db_path": get_db_path(),
            "max_extension_days": 7.0,
            "delay_threshold_days": 2.0,
            "critical_delay_days": 5.0,
        })
    return _engine


# ====================== Pydantic-модели ======================

class TaskIn(BaseModel):
    id: str
    name: str
    duration_days: float = Field(..., gt=0)
    post: Optional[int] = Field(None, ge=1, le=6, description="Номер производственного поста: 1..6")
    dependencies: List[str] = []
    priority: int = 1
    required_skills: List[str] = []
    brigade_id: Optional[str] = None
    op_number: Optional[str] = None
    shift_id: Optional[str] = None
    operation_type: Optional[str] = None


class BrigadeIn(BaseModel):
    id: str
    name: str
    skills: List[str] = []
    capacity: float = 12.0


class ResourceIn(BaseModel):
    id: str
    name: str
    type: str = "equipment"
    capacity: float = 1.0


class BuildPlanRequest(BaseModel):
    tasks: List[TaskIn]
    brigades: List[BrigadeIn]
    resources: List[ResourceIn] = []
    horizon: str = Field(
        "year",
        pattern="^(day|week|month|quarter|three_months|half_year|year)$",
        description="day|week|month|quarter(3 months)|half_year|year — year is default priority",
    )
    start_date: Optional[str] = None
    do_leveling: bool = True
    constraints: Optional[Dict[str, Any]] = None


class ProductionPostIn(BaseModel):
    id: StrictInt = Field(..., ge=1, le=6)
    name: str = Field(..., min_length=1, max_length=120)
    is_active: StrictBool = True
    description: str = Field("", max_length=1000)
    capacity_hours_per_shift: Optional[float] = Field(None, gt=0)
    allowed_operation_types: List[str] = Field(default_factory=list)


class ProductionPostsValidationRequest(BaseModel):
    posts: List[ProductionPostIn] = Field(..., min_items=6, max_items=6)


class CalendarIntervalIn(BaseModel):
    start: datetime
    end: datetime


class CalendarPreviewRequest(BaseModel):
    intervals: List[CalendarIntervalIn] = Field(..., min_items=1)
    start: datetime
    duration_hours: float = Field(..., gt=0)

class ShiftBreakIn(BaseModel):
    start_minute: int = Field(..., ge=0)
    end_minute: int = Field(..., gt=0)


class ShiftTemplateIn(BaseModel):
    id: str = Field(..., min_length=1, max_length=80)
    name: str = Field(..., min_length=1, max_length=120)
    start: str
    end: str
    breaks: List[ShiftBreakIn] = Field(default_factory=list)


class WeeklyCalendarIn(BaseModel):
    timezone: str = Field("Europe/Moscow", min_length=1, max_length=80)
    shifts_by_weekday: Dict[int, List[ShiftTemplateIn]] = Field(default_factory=dict)
    exceptions: Dict[str, Optional[List[ShiftTemplateIn]]] = Field(default_factory=dict)


class MaintenanceIntervalIn(BaseModel):
    resource_key: str = Field(..., min_length=1, max_length=160)
    start: datetime
    end: datetime


class ProductionCalendarConfigIn(BaseModel):
    plant_calendar: WeeklyCalendarIn
    post_calendars: Dict[str, WeeklyCalendarIn] = Field(default_factory=dict)
    brigade_calendars: Dict[str, WeeklyCalendarIn] = Field(default_factory=dict)
    equipment_calendars: Dict[str, WeeklyCalendarIn] = Field(default_factory=dict)
    maintenance: List[MaintenanceIntervalIn] = Field(default_factory=list)
    hours_per_day: Optional[float] = Field(None, gt=0)
    planning_horizon_days: int = Field(90, ge=1, le=730)
    inherit_plant_calendar_for_brigades: bool = True
    allow_brigade_reassignment: StrictBool = False
    operation_policies: Dict[str, Dict[str, Any]] = Field(default_factory=dict)


class IntervalScheduleRequest(ProductionCalendarConfigIn):
    start_at: datetime
    end_date: date
    tasks: List[Dict[str, Any]] = Field(..., min_items=1, max_items=10000)
    include_load_analytics: bool = True


class CalendarPlanSaveRequest(BaseModel):
    plan: Dict[str, Any]
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ActualTaskIn(BaseModel):
    id: str
    status: str  # planned | in_progress | completed | blocked | delayed
    progress: float = Field(0.0, ge=0.0, le=1.0)
    actual_start: Optional[str] = None
    actual_end: Optional[str] = None
    reported_at: Optional[str] = None
    delay_reason: Optional[str] = None
    blocked_by: Optional[str] = None


class DetectReplanRequest(BaseModel):
    current_plan: Dict[str, Any]
    actual_tasks: List[ActualTaskIn]
    brigades: List[BrigadeIn] = []
    resources: List[ResourceIn] = []
    timestamp: Optional[str] = None


# ====================== Эндпоинты ======================
router = APIRouter(prefix="/ai", tags=["AI"], dependencies=[Depends(require_admin)])
@router.get("/posts")
def production_posts():
    """Конфигурация шести производственных постов (без изменения БД)."""
    model = SixPostProductionModel()
    return {"count": 6, "posts": [asdict(post) for post in model.posts]}


@router.post("/posts/validate")
def validate_production_posts(req: ProductionPostsValidationRequest):
    """Проверить черновик конфигурации шести постов без сохранения."""
    try:
        posts = [
            ProductionPost(
                id=item.id,
                name=item.name.strip(),
                is_active=item.is_active,
                description=item.description.strip(),
                capacity_hours_per_shift=item.capacity_hours_per_shift,
                allowed_operation_types=tuple(item.allowed_operation_types),
            )
            for item in req.posts
        ]
        model = SixPostProductionModel(posts)
        return {
            "success": True,
            "count": len(model.posts),
            "posts": [asdict(post) for post in model.posts],
            "persisted": False,
        }
    except ProductionModelError as exc:
        raise HTTPException(status_code=422, detail=str(exc))



def _resolve_calendar_timezone(name: str):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        if name == "Europe/Moscow":
            return datetime_timezone(timedelta(hours=3), "Europe/Moscow")
        raise ShiftCalendarError(f"Неизвестный часовой пояс: {name}") from exc


def _calendar_profile_to_calendar(profile: WeeklyCalendarIn) -> WeeklyShiftCalendar:
    shifts = {}
    for weekday, templates in profile.shifts_by_weekday.items():
        if weekday not in range(7):
            raise ShiftCalendarError("День недели должен быть от 0 до 6")
        shifts[weekday] = [
            ShiftTemplate(
                id=item.id,
                name=item.name,
                start=item.start,
                end=item.end,
                breaks=tuple(
                    ShiftBreak(start_minute=pause.start_minute, end_minute=pause.end_minute)
                    for pause in item.breaks
                ),
            )
            for item in templates
        ]

    exceptions = {}
    for raw_date, templates in profile.exceptions.items():
        try:
            exception_date = date.fromisoformat(raw_date)
        except ValueError as exc:
            raise ShiftCalendarError(f"Некорректная дата исключения: {raw_date}") from exc
        if templates is None:
            exceptions[exception_date] = CalendarException(None)
        else:
            exceptions[exception_date] = CalendarException(tuple(
                ShiftTemplate(
                    id=item.id,
                    name=item.name,
                    start=item.start,
                    end=item.end,
                    breaks=tuple(
                        ShiftBreak(start_minute=pause.start_minute, end_minute=pause.end_minute)
                        for pause in item.breaks
                    ),
                )
                for item in templates
            ))
    return WeeklyShiftCalendar(shifts, exceptions, timezone_name=profile.timezone)


def _calendar_profile_to_intervals(
    profile: WeeklyCalendarIn, start_date: date, end_date: date
) -> list[WorkingInterval]:
    calendar = _calendar_profile_to_calendar(profile)
    intervals = calendar.intervals(start_date, end_date)
    for exception_date in calendar.exceptions:
        if exception_date < start_date or exception_date > end_date:
            # Validate both neighboring dates too: an override may contain a
            # night shift that overlaps the next day's regular/exception shift.
            calendar.intervals(
                exception_date - timedelta(days=1),
                exception_date + timedelta(days=1),
            )
    return [WorkingInterval(start, end) for start, end in intervals]


def _calendar_profile_to_shift_windows(
    profile: WeeklyCalendarIn, start_date: date, end_date: date
) -> list[tuple[str, WorkingInterval]]:
    calendar = _calendar_profile_to_calendar(profile)
    return [
        (
            f"{name} · {shift_date.isoformat()}",
            WorkingInterval(start, end),
        )
        for shift_date, shift_id, name, start, end
        in calendar.shift_windows(start_date, end_date)
    ]


@router.get("/calendar/config")
def get_production_calendar_config():
    try:
        config = load_calendar_config(default_config_path(get_db_path()))
        return {"success": True, "configured": config is not None, "config": config}
    except CalendarConfigStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.put("/calendar/config")
def save_production_calendar_config(req: ProductionCalendarConfigIn):
    profiles = [
        req.plant_calendar, *req.post_calendars.values(),
        *req.brigade_calendars.values(), *req.equipment_calendars.values(),
    ]
    if len({item.timezone for item in profiles}) != 1:
        raise HTTPException(status_code=422, detail="Все календари ресурсов должны использовать один часовой пояс предприятия")
    try:
        timezone = _resolve_calendar_timezone(req.plant_calendar.timezone)
        for raw_id in req.post_calendars:
            if not raw_id.isdigit() or int(raw_id) not in range(1, 7) or raw_id != str(int(raw_id)):
                raise ShiftCalendarError(f"ID поста должен быть каноническим числом от 1 до 6: {raw_id}")
        validation_start = date(2026, 1, 5)
        validation_end = validation_start + timedelta(days=20)
        for profile in profiles:
            _calendar_profile_to_intervals(profile, validation_start, validation_end)
        for operation_id, rule in req.operation_policies.items():
            policy = rule.get("interruption_policy", "interruptible")
            if policy not in ("continuous", "interruptible", "phase_boundary"):
                raise ShiftCalendarError(f"Операция {operation_id}: неизвестная политика прерывания {policy}")
            if policy == "phase_boundary":
                phases = rule.get("phases_hours")
                if not isinstance(phases, list) or not phases or any(
                    not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0
                    for value in phases
                ):
                    raise ShiftCalendarError(f"Операция {operation_id}: задайте положительные phases_hours")
        valid_resources = (
            {f"post:{key}" for key in req.post_calendars}
            | {f"brigade:{key}" for key in req.brigade_calendars}
            | {f"equipment:{key}" for key in req.equipment_calendars}
        )
        maintenance = []
        for item in req.maintenance:
            if item.resource_key not in valid_resources:
                raise ShiftCalendarError(f"Технический перерыв ссылается на неизвестный ресурс {item.resource_key}")
            start = item.start.replace(tzinfo=timezone) if item.start.tzinfo is None else item.start.astimezone(timezone)
            end = item.end.replace(tzinfo=timezone) if item.end.tzinfo is None else item.end.astimezone(timezone)
            if end <= start:
                raise ShiftCalendarError("Окончание технического перерыва должно быть позже начала")
            maintenance.append({"resource_key": item.resource_key, "start": start.isoformat(), "end": end.isoformat()})
        payload = req.model_dump(mode="json")
        payload["maintenance"] = maintenance
        save_calendar_config(default_config_path(get_db_path()), payload)
        return {
            "success": True, "configured": True, "persisted": True,
            "storage": "json-sidecar", "timezone": req.plant_calendar.timezone,
            "post_calendars": len(req.post_calendars),
            "brigade_calendars": len(req.brigade_calendars),
            "equipment_calendars": len(req.equipment_calendars),
        }
    except (ShiftCalendarError, CalendarConfigStoreError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/calendar/interval-schedule")
def build_interval_schedule(req: IntervalScheduleRequest):
    try:
        timezone = _resolve_calendar_timezone(req.plant_calendar.timezone)
        start_at = req.start_at.replace(tzinfo=timezone) if req.start_at.tzinfo is None else req.start_at.astimezone(timezone)
        if req.end_date < start_at.date():
            raise ShiftCalendarError("end_date не может быть раньше start_at")
        requested_horizon_days = (req.end_date - start_at.date()).days
        if requested_horizon_days > req.planning_horizon_days:
            raise ShiftCalendarError(
                f"Горизонт запроса ({requested_horizon_days} дней) превышает "
                f"настроенный предел ({req.planning_horizon_days} дней)"
            )
        if requested_horizon_days > 730:
            raise ShiftCalendarError("Максимальный горизонт календарного планирования — 730 дней")
        profiles = [
            req.plant_calendar, *req.post_calendars.values(),
            *req.brigade_calendars.values(), *req.equipment_calendars.values(),
        ]
        if any(profile.timezone != req.plant_calendar.timezone for profile in profiles):
            raise ShiftCalendarError("Все календари ресурсов должны использовать один часовой пояс предприятия")
        calendar_start = start_at.date() - timedelta(days=1)
        calendar_end = req.end_date + timedelta(days=1)
        plant = _calendar_profile_to_intervals(req.plant_calendar, calendar_start, calendar_end)
        raw_shift_windows = _calendar_profile_to_shift_windows(
            req.plant_calendar, calendar_start, req.end_date
        )
        plant_shift_windows = []
        for label, window in raw_shift_windows:
            clipped_start = max(window.start, start_at)
            if window.end > clipped_start:
                plant_shift_windows.append((
                    label,
                    WorkingInterval(clipped_start, window.end),
                ))
        if not plant_shift_windows:
            raise ShiftCalendarError("В заданном горизонте нет рабочих смен предприятия")
        analytics_horizon = WorkingInterval(
            start_at,
            max(window.end for _, window in plant_shift_windows),
        )
        plant = intersect_calendars(plant, [analytics_horizon])
        posts = {}
        for raw_id, profile in req.post_calendars.items():
            try:
                post_id = int(raw_id)
            except (TypeError, ValueError) as exc:
                raise ShiftCalendarError(f"Некорректный ID поста: {raw_id}") from exc
            if post_id not in range(1, 7):
                raise ShiftCalendarError("Календарь поста должен иметь ID от 1 до 6")
            posts[str(post_id)] = _calendar_profile_to_intervals(profile, calendar_start, calendar_end)
        brigades = {
            str(key): _calendar_profile_to_intervals(profile, calendar_start, calendar_end)
            for key, profile in req.brigade_calendars.items()
        }
        equipment = {
            str(key): _calendar_profile_to_intervals(profile, calendar_start, calendar_end)
            for key, profile in req.equipment_calendars.items()
        }
        if req.inherit_plant_calendar_for_brigades:
            for task in req.tasks:
                brigade_ids = [task.get("brigade_id")]
                if req.allow_brigade_reassignment:
                    raw_candidates = task.get("brigade_candidates", [])
                    if not isinstance(raw_candidates, (list, tuple, set)):
                        raise ShiftCalendarError(
                            f"Операция {task.get('id')}: brigade_candidates должен быть списком ID"
                        )
                    brigade_ids.extend(raw_candidates)
                for brigade_id in brigade_ids:
                    if brigade_id is None:
                        continue
                    normalized_id = str(brigade_id).strip()
                    if not normalized_id:
                        raise ShiftCalendarError(
                            f"Операция {task.get('id')}: ID бригады не может быть пустым"
                        )
                    if normalized_id not in brigades:
                        brigades[normalized_id] = list(plant)
        valid_resources = (
            {f"post:{key}" for key in posts}
            | {f"brigade:{key}" for key in brigades}
            | {f"equipment:{key}" for key in equipment}
        )
        maintenance = {}
        for item in req.maintenance:
            if item.resource_key not in valid_resources:
                raise ShiftCalendarError(f"Технический перерыв ссылается на неизвестный ресурс {item.resource_key}")
            block_start = item.start.replace(tzinfo=timezone) if item.start.tzinfo is None else item.start.astimezone(timezone)
            block_end = item.end.replace(tzinfo=timezone) if item.end.tzinfo is None else item.end.astimezone(timezone)
            if block_end <= block_start:
                raise ShiftCalendarError("Окончание технического перерыва должно быть позже начала")
            maintenance.setdefault(item.resource_key, []).append(WorkingInterval(block_start, block_end))
        for operation_id, rule in req.operation_policies.items():
            policy = rule.get("interruption_policy", "continuous")
            if policy not in ("continuous", "interruptible", "phase_boundary"):
                raise ShiftCalendarError(f"Операция {operation_id}: неизвестная политика прерывания {policy}")
            if policy == "phase_boundary":
                phases = rule.get("phases_hours")
                if not isinstance(phases, list) or not phases or any(
                    not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0
                    for value in phases
                ):
                    raise ShiftCalendarError(f"Операция {operation_id}: задайте положительные phases_hours")
        scheduled_tasks = []
        for raw_task in req.tasks:
            task = dict(raw_task)
            operation_id = str(task.get("id", ""))
            rule = req.operation_policies.get(operation_id)
            if rule:
                task["interruption_policy"] = rule.get("interruption_policy", "interruptible")
                if task["interruption_policy"] == "phase_boundary":
                    task["phases_hours"] = rule.get("phases_hours", [])
            scheduled_tasks.append(task)
        scheduler = IntervalScheduler(
            plant_calendar=plant, post_calendars=posts,
            brigade_calendars=brigades, equipment_calendars=equipment,
            maintenance=maintenance, hours_per_day=req.hours_per_day,
            allow_brigade_reassignment=req.allow_brigade_reassignment,
        )
        result = scheduler.build(scheduled_tasks, start_at)
        response = {
            "success": True, "plan": result,
            "calendar_range": {"start": calendar_start.isoformat(), "end": calendar_end.isoformat()},
            "timezone": req.plant_calendar.timezone,
            "persisted": False, "scheduler_integrated": True,
        }
        if req.include_load_analytics:
            analytics_calendars = {}
            for kind, profiles in (
                ("post", posts), ("brigade", brigades), ("equipment", equipment)
            ):
                for key, resource_intervals in profiles.items():
                    resource_key = f"{kind}:{key}"
                    combined = intersect_calendars(
                        plant, resource_intervals, [analytics_horizon]
                    )
                    analytics_calendars[resource_key] = subtract_intervals(
                        combined, maintenance.get(resource_key, [])
                    )
            response["load_analytics"] = calculate_load_analytics(
                result["tasks"], analytics_calendars, bucket_windows=plant_shift_windows
            )
        return response
    except (ShiftCalendarError, IntervalSchedulingError, ProductionCalendarError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/calendar/load-analytics")
def preview_calendar_load(req: IntervalScheduleRequest):
    response = build_interval_schedule(req)
    return {
        "success": response["success"],
        "load_analytics": response.get("load_analytics", {}),
        "plan_summary": {
            "start": response["plan"]["start"], "end": response["plan"]["end"],
            "task_count": response["plan"]["task_count"],
            "total_work_hours": response["plan"]["total_work_hours"],
        },
        "persisted": False,
    }


@router.get("/calendar/plan/latest")
def get_latest_calendar_plan():
    try:
        snapshot = load_latest_calendar_plan(default_plan_path(get_db_path()))
        return {"success": True, "snapshot": snapshot, "persisted": snapshot is not None}
    except CalendarPlanStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/calendar/plan/history")
def get_calendar_plan_history():
    try:
        snapshots = list_calendar_plan_snapshots(default_plan_path(get_db_path()))
        return {"success": True, "snapshots": snapshots}
    except CalendarPlanStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/calendar/plan/{snapshot_id}")
def get_calendar_plan_version(snapshot_id: str):
    try:
        snapshot = get_calendar_plan_snapshot(default_plan_path(get_db_path()), snapshot_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="Версия производственного плана не найдена")
        return {"success": True, "snapshot": snapshot}
    except CalendarPlanStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/calendar/plan/save")
def save_calendar_plan_version(req: CalendarPlanSaveRequest):
    plan = req.plan
    tasks = plan.get("tasks")
    if plan.get("calendar_aware") is not True:
        raise HTTPException(status_code=422, detail="Сохранять можно только план, рассчитанный календарным планировщиком")
    if not isinstance(tasks, list) or not tasks:
        raise HTTPException(status_code=422, detail="В плане должен быть непустой массив tasks")
    if not plan.get("start") or not plan.get("end"):
        raise HTTPException(status_code=422, detail="В плане должны быть указаны начало и окончание")
    try:
        snapshot = save_calendar_plan(
            default_plan_path(get_db_path()), plan, req.metadata
        )
        return {
            "success": True,
            "persisted": True,
            "storage": "json-sidecar",
            "snapshot": {
                "id": snapshot["id"],
                "created_at": snapshot["created_at"],
                "task_count": len(tasks),
                "start": plan.get("start"),
                "end": plan.get("end"),
            },
        }
    except CalendarPlanStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/calendar/preview")
def preview_production_calendar(req: CalendarPreviewRequest):
    """Проверить рабочие интервалы и рассчитать окончание операции.

    Endpoint не сохраняет календарь и не меняет расписание или БД.
    Длительность задаётся явно в рабочих часах.
    """
    try:
        calendar = ProductionCalendar([
            WorkingInterval(start=item.start, end=item.end)
            for item in req.intervals
        ])
        duration = timedelta(hours=req.duration_hours)
        finish = calendar.add_working_time(req.start, duration)
        return {
            "success": True,
            "start": req.start.isoformat(),
            "finish": finish.isoformat(),
            "duration_hours": req.duration_hours,
            "working_hours_in_calendar": calendar.working_time_between(
                req.start, finish
            ).total_seconds() / 3600,
            "intervals": [
                {"start": item.start.isoformat(), "end": item.end.isoformat()}
                for item in calendar.intervals
            ],
            "persisted": False,
            "scheduler_integrated": False,
        }
    except (ProductionCalendarError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))

@router.get("/status")
def ai_status():
    """Текущий статус ИИ-движка и подключённых подсистем."""
    engine = get_engine()
    engine_status = engine.get_status()
    modules = dict(engine_status.get("modules") or {})

    try:
        from ai.training_manager import MLTrainingManager as _MLTrainingManager
        training_available = _MLTrainingManager is not None
    except Exception:
        training_available = False

    try:
        from ai.ml_monitoring import MLMonitoringStore as _MLMonitoringStore
        feedback_available = _MLMonitoringStore is not None
    except Exception:
        feedback_available = False

    modules.update({
        "scenario_simulator": {
            "available": bool(HAS_SIMULATOR),
            "kind": "simulation",
        },
        "versioned_ml_training": {
            "available": bool(training_available),
            "kind": "training_lifecycle",
        },
        "ml_prediction_feedback": {
            "available": bool(feedback_available and getattr(engine, "predictor", None) is not None),
            "kind": "observability",
        },
    })
    engine_status["modules"] = modules
    return {
        "status": "ok",
        "engine": engine_status,
        "timestamp": datetime.now().isoformat()
    }


@router.post("/build-plan")
def build_plan(req: BuildPlanRequest):
    """
    Построить план:
    - распределение бригад
    - Critical Path
    - Resource Leveling
    - анализ узких мест
    - окно горизонта day|week|month|quarter|half_year|year
    """
    engine = get_engine()

    try:
        tasks = [t.dict() for t in req.tasks]
        post_model = SixPostProductionModel()
        for task in tasks:
            post_model.validate_assignment(task.get("post"))
        brigades = [b.dict() for b in req.brigades]
        resources = [r.dict() for r in req.resources]

        horizon = req.horizon
        if normalize_horizon:
            horizon = normalize_horizon(req.horizon)
        if filter_tasks_by_horizon:
            tasks = filter_tasks_by_horizon(tasks, horizon, req.start_date)

        plan = engine.build_plan(
            tasks=tasks,
            resources=resources,
            brigades=brigades,
            horizon=horizon,
            start_date=req.start_date,
            constraints=req.constraints,
            do_leveling=req.do_leveling
        )
        plan["horizon"] = horizon
        if horizon_window:
            plan["horizon_window"] = horizon_window(horizon, req.start_date)
        if extract_plan_metrics:
            plan["metrics"] = extract_plan_metrics(plan)

        return {
            "success": True,
            "plan": plan,
            "recommendations": engine.get_recommendations(plan),
            "metrics": plan.get("metrics"),
        }
    except ProductionModelError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.exception("Ошибка построения плана")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/detect-and-replan")
def detect_and_replan(req: DetectReplanRequest):
    """
    Обнаружить аномалии и при необходимости перестроить план
    с минимальными изменениями.
    """
    engine = get_engine()

    try:
        actual_data = {
            "timestamp": req.timestamp or datetime.now().isoformat(),
            "tasks": [t.dict() for t in req.actual_tasks]
        }

        result = engine.detect_and_replan(
            current_plan=req.current_plan,
            actual_data=actual_data,
            resources=[r.dict() for r in req.resources],
            brigades=[b.dict() for b in req.brigades]
        )

        return {
            "success": True,
            **result
        }
    except Exception as e:
        logger.exception("Ошибка detect-and-replan")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/recommendations")
def get_recommendations(plan: Dict[str, Any] = Body(...)):
    """Получить рекомендации по существующему плану"""
    engine = get_engine()
    try:
        recs = engine.get_recommendations(plan)
        return {"success": True, "recommendations": recs}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/bottlenecks")
def analyze_bottlenecks(
    plan: Dict[str, Any] = Body(...),
    brigades: List[BrigadeIn] = Body([]),
    resources: List[ResourceIn] = Body([])
):
    """Только анализ узких мест (без перестроения)"""
    engine = get_engine()
    try:
        bottlenecks = engine.bottleneck_analyzer.analyze(
            plan=plan,
            brigades=[b.dict() for b in brigades],
            resources=[r.dict() for r in resources]
        )
        return {"success": True, "bottlenecks": bottlenecks}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/explain")
def explain_last_decision(decision_id: Optional[str] = None):
    try:
        engine = get_engine()
        fi = engine.predictor.get_delay_explanation()
        return {
            "status": "ok",
            "decision_id": decision_id,
            "feature_importance": fi,
            "note": "Глобальная важность признаков delay_model (не локальный SHAP по одной задаче)",
        }
    except Exception as e:
        logger.exception("explain")
        return {"status": "error", "decision_id": decision_id, "detail": str(e), "features": []}

@router.get("/explain/feature-importance")
def explain_feature_importance():
    try:
        engine = get_engine()   # ← как в /ai/status, /train и т.д.
        if engine is None or getattr(engine, "predictor", None) is None:
            return {
                "status": "error",
                "available": False,
                "message": "Predictor не инициализирован",
                "features": [],
            }
        payload = engine.predictor.get_delay_explanation()
        return {"status": "ok", **payload}
    except Exception as e:
        logger.exception("explain feature-importance")
        return {
            "status": "error",
            "available": False,
            "detail": str(e),
            "message": str(e),
            "features": [],
        }
# ====================== Синхронизация данных ======================


# ====================== Данные и обучение (только факты из operations) ======================

@router.get("/data/quality")
def data_quality():
    """
    Анализ operations: сколько строк реально пригодно для ML.
    Ничего не выдумывает — только счётчики по БД.
    """
    path = get_db_path()
    if load_operations_from_db is None or analyze_operations is None:
        return {
            "status": "error",
            "message": "training_data_pipeline не установлен",
            "db_path": path,
            "trainable_samples": 0,
            "ready_to_train": False,
        }
    try:
        rows = load_operations_from_db(path)
        report = analyze_operations(rows)
        return {"status": "ok", "db_path": path, **report}
    except Exception as e:
        logger.exception("data_quality")
        return {"status": "error", "message": str(e), "trainable_samples": 0, "ready_to_train": False}


@router.post("/sync-training-data")
def sync_training_data():
    """
    Синхронизирует ai_training_data ТОЛЬКО из completed + actual_end.
    Без seed и без случайных задержек.
    """
    path = get_db_path()
    if load_operations_from_db is None or build_samples_from_rows is None:
        return {"success": False, "error": "training_data_pipeline не установлен", "samples": 0}
    try:
        rows = load_operations_from_db(path)
        samples, analysis = build_samples_from_rows(rows)
        n = sync_samples_to_training_table(path, samples)
        return {
            "success": True,
            "samples": n,
            "analysis": analysis,
            "message": analysis.get("message") or f"Синхронизировано {n} образцов",
        }
    except Exception as e:
        logger.exception("sync_training_data")
        return {"success": False, "error": str(e), "samples": 0}


@router.post("/train/delay-model")
def train_delay_model(req: dict = Body(default=None)):
    """
    Обучение на переданном historical[] (клиент/тесты).
    Для цеха предпочтителен /train/delay-model-from-db.
    """
    req = req or {}
    historical = req.get("historical") or []
    if not historical:
        raise HTTPException(status_code=400, detail="historical пуст — передайте факты или используйте from-db")
    if len(historical) < 40:
        return {
            "success": False,
            "message": f"Мало данных ({len(historical)}). Нужно ≥ 40 подтверждённых фактов.",
        }
    engine = get_engine()
    result = engine.predictor.train_delay_model(historical=historical, save=True)
    return {
        "success": bool(result.get("success", True)),
        **result,
        "trained_at": datetime.now().isoformat(),
    }


@router.post("/train/delay-model-from-db")
def train_delay_model_from_db():
    """
    Совместимый legacy route: перенаправляет обучение в versioned ML manager.
    Не сохраняет demo-артефакты в общий production model_dir и не обходит holdout gate.
    """
    try:
        from ml_training_api import _manager
        result = _manager().run(force=True)
        return {
            **result,
            "success": bool(result.get("success")),
            "samples": int(result.get("samples_total") or 0),
            "trained_at": datetime.now().isoformat(),
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Managed delay-model training failed")
        raise HTTPException(status_code=500, detail="Не удалось выполнить безопасный цикл обучения ML")


@router.post("/training/feedback")
def training_feedback(payload: dict = Body(...)):
    """
    Online feedback: одна завершённая операция → дописать в ai_training_data.
    Вызывается из PUT /operations при status=completed.
    """
    if row_to_sample is None or sync_samples_to_training_table is None:
        return {"success": False, "detail": "pipeline missing"}
    try:
        path = get_db_path()
        sample = row_to_sample(payload)
        if sample is None:
            return {
                "success": False,
                "detail": "строка не подходит (нужны completed + actual_end + план длительности)",
                "accepted": False,
            }
        # дописать к существующим
        existing = load_samples_from_training_table(path) if load_samples_from_training_table else []
        # заменить по op_number если уже есть
        opn = str(sample.get("op_number") or "")
        merged = [s for s in existing if str(s.get("op_number") or "") != opn]
        merged.append(sample)
        n = sync_samples_to_training_table(path, merged)
        monitoring = {"recorded": False}
        try:
            from ai.ml_monitoring import MLMonitoringStore
            monitoring = MLMonitoringStore(path).record_actual(payload)
        except Exception:
            # Training-data ingestion must not fail because optional observability
            # storage is unavailable; the operation remains in the source DB.
            logger.exception("Could not append operation outcome to ML monitoring ledger")
        return {
            "success": True, "accepted": True, "samples_total": n,
            "op_number": opn, "monitoring": monitoring,
        }
    except Exception as e:
        logger.exception("training_feedback")
        return {"success": False, "detail": str(e)}



@router.get("/models/status")
def models_status():
    """Статус загруженных артефактов и доступности runtime — без ложных Active."""
    engine = get_engine()
    predictor = getattr(engine, "predictor", None)
    try:
        from ai.predictor import HAS_SKLEARN, SKLEARN_IMPORT_ERROR
    except Exception as exc:
        HAS_SKLEARN = False
        SKLEARN_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"

    delay_loaded = bool(getattr(predictor, "delay_model", None)) if predictor is not None else False
    anomaly_loaded = bool(getattr(predictor, "anomaly_model", None)) if predictor is not None else False
    modules = engine.get_status().get("modules", {}) if engine is not None else {}
    meta = getattr(predictor, "_delay_train_meta", {}) or {} if predictor is not None else {}
    model_dir = Path(getattr(predictor, "model_dir", "")).expanduser() if predictor is not None else None
    load_errors = getattr(predictor, "_model_load_errors", {}) or {} if predictor is not None else {}

    return {
        "predictor_available": predictor is not None,
        "ml_runtime_available": bool(HAS_SKLEARN),
        "delay_model_loaded": delay_loaded,
        "anomaly_model_loaded": anomaly_loaded,
        "rule_anomaly_detector_available": getattr(engine, "anomaly_detector", None) is not None,
        "delay_training_samples": int(meta.get("samples") or 0),
        "delay_model_trained_at": meta.get("trained_at"),
        "feature_count": len(getattr(predictor, "FEATURE_NAMES", [])) if predictor is not None else 0,
        "model_dir": str(model_dir) if model_dir is not None else None,
        "model_dir_exists": bool(model_dir and model_dir.is_dir()),
        "delay_artifact_exists": bool(model_dir and (model_dir / "delay_model.joblib").is_file()),
        "anomaly_artifact_exists": bool(model_dir and (model_dir / "anomaly_model.joblib").is_file()),
        "delay_model_load_error": load_errors.get("delay_model"),
        "anomaly_model_load_error": load_errors.get("anomaly_model"),
        "delay_meta_load_error": getattr(predictor, "_delay_meta_load_error", None) if predictor is not None else None,
        "ml_runtime_error": SKLEARN_IMPORT_ERROR,
        "modules": modules,
        "has_sklearn": bool(HAS_SKLEARN),
    }


@router.post("/predict/task-delay")
def predict_task_delay(
    task: TaskIn,
    is_critical: bool = False
):
    """Прогноз задержки одной задачи (ML или эвристика)"""
    engine = get_engine()
    if engine.predictor is None:
        raise HTTPException(status_code=503, detail="Predictor недоступен")

    try:
        result = engine.predictor.predict_task_delay(
            task=task.dict(),
            is_critical=is_critical
        )
        return {"success": True, **result}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/predict/project-risk")
def predict_project_risk(plan: Dict[str, Any] = Body(...)):
    """Оценка риска срыва срока всего проекта"""
    engine = get_engine()
    if engine.predictor is None:
        raise HTTPException(status_code=503, detail="Predictor недоступен")

    try:
        result = engine.predictor.predict_project_risk(plan)
        return {"success": True, **result}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/anomalies/detect")
def detect_anomalies():
    """
    Поиск операций с аномальным поведением среди активных (in_progress)
    работ через IsolationForest.

    Признаки считаются прямо из operations: насколько работа уже вышла
    за плановый срок (schedule_ratio), насколько трудозатраты отличаются
    от ожидаемых по плану (labor_intensity) и насколько нетипичен размер
    бригады относительно длительности (people_density). Раньше у этого
    метода не было REST-входа вообще — обученная модель была недостижима
    из интерфейса.
    """
    engine = get_engine()
    if engine.predictor is None:
        raise HTTPException(status_code=503, detail="Predictor недоступен")

    db_path = get_db_path()
    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, op_number, name, duration, labor_hours, people_count,
                   start_date, actual_start
            FROM operations
            WHERE status = 'in_progress'
        """)
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
    except Exception as e:
        logger.exception("detect_anomalies: ошибка чтения operations")
        raise HTTPException(status_code=500, detail=str(e))

    if not rows:
        return {"success": True, "anomalies": [], "checked": 0, "message": "Нет активных операций для проверки"}

    today = datetime.now().date()
    tasks_actual = []
    op_lookup = {}
    for r in rows:
        effective_start = r.get("actual_start") or r.get("start_date")
        elapsed_days = 0.0
        if effective_start:
            try:
                start_dt = datetime.strptime(effective_start, "%Y-%m-%d").date()
                elapsed_days = max((today - start_dt).days, 0)
            except ValueError:
                elapsed_days = 0.0

        task_id = str(r["id"])
        tasks_actual.append({
            "id": task_id,
            "duration_days": hours_to_workdays(operation_duration_hours(
                legacy_duration=r.get("duration"),
                labor_hours=r.get("labor_hours"),
                people_count=r.get("people_count") or 1,
                default=8.0,
            )),
            "labor_hours": r.get("labor_hours") or 0,
            "people_count": r.get("people_count") or 1,
            "elapsed_days": elapsed_days
        })
        op_lookup[task_id] = {"op_number": r.get("op_number"), "name": r.get("name")}

    anomalies = engine.predictor.detect_anomalies_ml(tasks_actual)

    for a in anomalies:
        info = op_lookup.get(a["task_id"], {})
        a["op_number"] = info.get("op_number")
        a["name"] = info.get("name")

    return {
        "success": True,
        "anomalies": anomalies,
        "checked": len(tasks_actual),
        "message": (
            f"Проверено операций: {len(tasks_actual)}"
            if len(tasks_actual) >= 10
            else f"Проверено операций: {len(tasks_actual)} (меньше 10 — результат ненадёжен)"
        )
    }



# ====================== Симуляция сценариев сбоев ======================

try:
    from ai.scenario_simulator import ScenarioSimulator, get_predefined_scenarios
    HAS_SIMULATOR = True
except ImportError:
    try:
        from scenario_simulator import ScenarioSimulator, get_predefined_scenarios
        HAS_SIMULATOR = True
    except ImportError:
        HAS_SIMULATOR = False
        ScenarioSimulator = None
        get_predefined_scenarios = None


class ScenarioTaskDelay(BaseModel):
    task_id: str
    extra_days: float = Field(..., gt=0)


class ScenarioRequest(BaseModel):
    name: str = "Сценарий сбоя"
    description: Optional[str] = None
    task_delays: Dict[str, float] = Field(
        default_factory=dict,
        description="task_id → дополнительные дни задержки"
    )
    disabled_brigades: List[str] = Field(
        default_factory=list,
        description="Список id бригад, которые недоступны"
    )
    duration_multipliers: Dict[str, float] = Field(
        default_factory=dict,
        description="task_id → множитель длительности (например 1.4)"
    )


class RunScenarioRequest(BaseModel):
    base_plan: Dict[str, Any]
    scenario: ScenarioRequest
    brigades: List[BrigadeIn] = []
    resources: List[ResourceIn] = []


class RunMultipleScenariosRequest(BaseModel):
    base_plan: Dict[str, Any]
    scenarios: List[ScenarioRequest] = Field(..., min_items=1, max_items=8)
    brigades: List[BrigadeIn] = []
    resources: List[ResourceIn] = []


class RunMultipleScenariosFromDbRequest(BaseModel):
    scenarios: List[ScenarioRequest] = Field(..., min_items=1, max_items=4)
    horizon_days: int = Field(30, ge=1, le=90)


@router.get("/scenarios/templates")
def get_scenario_templates():
    """Готовые шаблоны сценариев сбоев для НЭВЗ"""
    if not HAS_SIMULATOR:
        raise HTTPException(status_code=503, detail="Модуль симуляции недоступен")
    
    return {
        "success": True,
        "templates": get_predefined_scenarios()
    }


@router.post("/scenarios/run")
def run_scenario(req: RunScenarioRequest):
    """
    Запустить один сценарий сбоя («что если»).
    
    Возвращает:
    - насколько сдвинется срок
    - новый критический путь
    - уровень влияния
    - рекомендации
    """
    if not HAS_SIMULATOR:
        raise HTTPException(status_code=503, detail="Модуль симуляции недоступен")

    try:
        simulator = ScenarioSimulator()
        
        scenario_dict = {
            "name": req.scenario.name,
            "description": req.scenario.description,
            "task_delays": req.scenario.task_delays,
            "disabled_brigades": req.scenario.disabled_brigades,
            "duration_multipliers": req.scenario.duration_multipliers,
        }

        result = simulator.run_scenario(
            base_plan=req.base_plan,
            scenario=scenario_dict,
            brigades=[b.dict() for b in req.brigades],
            resources=[r.dict() for r in req.resources]
        )

        return {
            "success": True,
            **result
        }
    except Exception as e:
        logger.exception("Ошибка симуляции сценария")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/scenarios/run-from-db")
def run_scenario_from_db(scenario: ScenarioRequest):
    """
    Запуск сценария на текущем плане из БД.
    Не требует передачи base_plan — подтягивается автоматически.
    """
    if not HAS_SIMULATOR:
        raise HTTPException(status_code=503, detail="Модуль симуляции недоступен")

    try:
        base_plan = build_ai_plan_from_db()
        simulator = ScenarioSimulator()

        scenario_dict = {
            "name": scenario.name,
            "description": scenario.description,
            "task_delays": scenario.task_delays,
            "disabled_brigades": scenario.disabled_brigades,
            "duration_multipliers": scenario.duration_multipliers,
        }

        result = simulator.run_scenario(
            base_plan=base_plan,
            scenario=scenario_dict,
            brigades=base_plan.get("brigades", []),
            resources=[]
        )

        return {
            "success": True,
            "source": "database",
            **result
        }
    except Exception as e:
        logger.exception("Ошибка симуляции из БД")
        raise HTTPException(status_code=400, detail=str(e))

def _build_active_scenario_plan(horizon_days: int, max_tasks: int = 600) -> Dict[str, Any]:
    """Build a bounded what-if baseline from open operations only."""
    if build_ai_plan_from_db is None:
        raise HTTPException(status_code=503, detail="Загрузчик производственного плана недоступен")

    base_plan = build_ai_plan_from_db(horizon_days=horizon_days)
    tasks = [
        task for task in (base_plan.get("tasks") or [])
        if str(task.get("status") or "").lower() not in {"completed", "done", "finished", "cancelled"}
    ]
    total_open_tasks = len(tasks)
    limited = total_open_tasks > max_tasks
    tasks = tasks[:max_tasks]
    active_ids = {str(task.get("id")) for task in tasks}

    for task in tasks:
        dependencies = task.get("dependencies") or []
        task["dependencies"] = [
            str(dependency) for dependency in dependencies
            if str(dependency) in active_ids
        ]

    hours = sum(
        max(0.0, float(task.get("duration_hours") or 0))
        for task in tasks
    )
    # Build the baseline schedule with the same scheduler used for each scenario.
    # Comparing a raw sum of operation durations to a leveled project duration
    # would produce meaningless delay values.
    from ai.scheduler import Scheduler

    brigades = base_plan.get("brigades") or []
    allocation = {
        "task_to_brigade": {
            str(task["id"]): task.get("brigade_id")
            for task in tasks
            if task.get("brigade_id") is not None
        }
    }
    base_plan = Scheduler().build_schedule(
        tasks=tasks,
        allocation=allocation,
        horizon="month" if horizon_days <= 30 else "quarter",
        start_date=None,
        brigades=brigades,
        do_leveling=True,
    )
    base_plan["brigades"] = brigades
    base_plan["resources"] = []
    base_plan["task_count"] = len(tasks)
    base_plan["total_duration_hours"] = round(hours, 3)
    base_plan["scenario_window"] = {
        "horizon_days": horizon_days,
        "max_tasks": max_tasks,
        "open_tasks_before_limit": total_open_tasks,
        "task_count": len(tasks),
        "limited": limited,
        "excluded_completed": True,
        "baseline_recomputed": True,
    }
    return base_plan


@router.post("/scenarios/run-multiple-from-db")
def run_multiple_scenarios_from_db(req: RunMultipleScenariosFromDbRequest):
    """Сравнить до четырёх сценариев на одном ограниченном плане открытых операций."""
    if not HAS_SIMULATOR:
        raise HTTPException(status_code=503, detail="Модуль симуляции недоступен")

    try:
        base_plan = _build_active_scenario_plan(req.horizon_days)
        if not base_plan.get("tasks"):
            raise HTTPException(status_code=422, detail="Нет незавершённых операций в выбранном горизонте.")
        simulator = ScenarioSimulator()
        scenarios = [
            {
                "name": item.name,
                "description": item.description,
                "task_delays": item.task_delays,
                "disabled_brigades": item.disabled_brigades,
                "duration_multipliers": item.duration_multipliers,
            }
            for item in req.scenarios
        ]
        result = simulator.run_multiple_scenarios(
            base_plan=base_plan,
            scenarios=scenarios,
            brigades=base_plan.get("brigades", []),
            resources=[],
        )

        # Не отправляем в renderer несколько полных копий плана (до 600 задач
        # на каждый вариант). Для UI достаточно сравнимых метрик и рекомендаций.
        compact_results = []
        for item in result.get("results", []):
            full = item.pop("full_result", None) or {}
            item["comparison"] = full.get("comparison") or {}
            item["affected_tasks"] = full.get("affected_tasks") or []
            item["reassigned_tasks"] = full.get("reassigned_tasks") or []
            item["recommendations"] = full.get("recommendations") or []
            item["new_plan_task_count"] = len((full.get("new_plan") or {}).get("tasks") or [])
            compact_results.append(item)

        return {
            **result,
            "source": "database",
            "base_plan_task_count": len(base_plan.get("tasks") or []),
            "scenario_window": base_plan.get("scenario_window"),
            "results": compact_results,
            "safety": "preview_only_no_database_writes",
        }
    except Exception as exc:
        logger.exception("Ошибка пакетной симуляции сценариев из БД")
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/scenarios/run-multiple")
def run_multiple_scenarios(req: RunMultipleScenariosRequest):
    """
    Прогнать несколько сценариев сразу и сравнить последствия.
    Сценарии сортируются от самого тяжёлого к самому лёгкому.
    """
    if not HAS_SIMULATOR:
        raise HTTPException(status_code=503, detail="Модуль симуляции недоступен")

    try:
        simulator = ScenarioSimulator()

        scenarios = []
        for sc in req.scenarios:
            scenarios.append({
                "name": sc.name,
                "description": sc.description,
                "task_delays": sc.task_delays,
                "disabled_brigades": sc.disabled_brigades,
                "duration_multipliers": sc.duration_multipliers,
            })

        result = simulator.run_multiple_scenarios(
            base_plan=req.base_plan,
            scenarios=scenarios,
            brigades=[b.dict() for b in req.brigades],
            resources=[r.dict() for r in req.resources]
        )

        return {
            "success": True,
            **result
        }
    except Exception as e:
        logger.exception("Ошибка пакетной симуляции")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/gaps/detect")
async def detect_gaps(payload: dict = None):
    payload = payload or {}
    from ai.gap_detector import GapDetector
    from ai.gap_bridger import GapBridger

    ops = payload.get("operations") or payload.get("tasks") or []
    if not ops:
        # подставь свой доступ к БД, если есть
        try:
            from api import get_db, row_to_dict  # или как у тебя
            conn = get_db()
            cur = conn.cursor()
            cur.execute("SELECT * FROM operations")
            ops = [row_to_dict(r) for r in cur.fetchall()]
            conn.close()
        except Exception:
            ops = []

    det = GapDetector().detect(ops)
    br = GapBridger().propose(ops, det.get("gaps", []))
    return {"status": "ok", "gaps": det, "bridge": br}

@router.post("/gaps/apply")
async def apply_gap_links(payload: dict):
    links = payload.get("links") or []
    persist = bool(payload.get("persist", False))
    if not links:
        return {"status": "error", "detail": "no links"}
    if not persist:
        return {"status": "ok", "applied": 0, "dry_run": True, "links": links}

    path = get_db_path()  # ТОЛЬКО модульная функция, без local def
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    applied = 0
    already = 0
    missed = []

    def _load_list(val):
        if val is None:
            return []
        if isinstance(val, list):
            out = val
        else:
            try:
                out = json.loads(val or "[]")
            except Exception:
                out = []
        res = []
        for x in out:
            try:
                res.append(int(float(str(x).strip())))
            except Exception:
                continue
        return res

    def _find_op(num: int):
        cur.execute(
            "SELECT id, prev_ops, next_ops, op_number FROM operations WHERE op_number = ?",
            (num,),
        )
        r = cur.fetchone()
        if r:
            return r
        cur.execute(
            "SELECT id, prev_ops, next_ops, op_number FROM operations "
            "WHERE CAST(op_number AS TEXT) = ?",
            (str(num),),
        )
        return cur.fetchone()

    def _reaches(graph: Dict[int, set], start: int, target: int) -> bool:
        """BFS: можно ли дойти от start до target по next_ops."""
        if start == target:
            return True
        seen = {start}
        queue = [start]
        while queue:
            cur_node = queue.pop()
            for nxt_node in graph.get(cur_node, ()):
                if nxt_node == target:
                    return True
                if nxt_node not in seen:
                    seen.add(nxt_node)
                    queue.append(nxt_node)
        return False

    try:
        cur.execute("SELECT COUNT(*) AS c FROM operations")
        ops_count = cur.fetchone()["c"]

        # Полный граф next_ops по всей таблице — нужен, чтобы проверять
        # КАЖДУЮ предлагаемую связь на цикл ДО записи в БД. Раньше эта
        # проверка отсутствовала: связь писалась вслепую, и если
        # эвристика gap_bridger ошибалась направлением, в operations
        # навсегда оседал цикл — после чего GraphBuilder корректно
        # ловит его и кидает ValueError, но уже на КАЖДОМ следующем
        # построении плана, включая после перезапуска приложения
        # (цикл живёт в БД, а не в памяти процесса).
        cur.execute("SELECT op_number, next_ops FROM operations")
        graph: Dict[int, set] = {}
        for row in cur.fetchall():
            try:
                node = int(float(str(row["op_number"])))
            except Exception:
                continue
            graph[node] = set(_load_list(row["next_ops"]))

        for link in links:
            try:
                frm = int(float(str(link.get("from")).strip()))
                to = int(float(str(link.get("to")).strip()))
            except Exception:
                missed.append({"link": link, "reason": "bad from/to"})
                continue

            r = _find_op(frm)
            r2 = _find_op(to)
            if not r:
                missed.append({"op": frm, "reason": "from not found"})
            if not r2:
                missed.append({"op": to, "reason": "to not found"})
            if not r or not r2:
                continue

            # Если из to уже можно дойти до frm — добавление frm→to
            # замкнёт цикл. Такую связь не пишем в БД вообще.
            if _reaches(graph, to, frm):
                missed.append({
                    "link": {"from": frm, "to": to},
                    "reason": "would create cycle — связь не применена, "
                              "иначе граф работ станет циклическим и "
                              "AI-оптимизация перестанет строить план"
                })
                continue

            # from → next_ops += to
            nxt = _load_list(r["next_ops"])
            if to in nxt:
                already += 1
            else:
                nxt.append(to)
                cur.execute(
                    "UPDATE operations SET next_ops = ? WHERE id = ?",
                    (json.dumps(nxt), r["id"]),
                )
                applied += 1
                graph.setdefault(frm, set()).add(to)

            # to → prev_ops += from
            prev = _load_list(r2["prev_ops"])
            if frm in prev:
                already += 1
            else:
                prev.append(frm)
                cur.execute(
                    "UPDATE operations SET prev_ops = ? WHERE id = ?",
                    (json.dumps(prev), r2["id"]),
                )
                applied += 1

        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.exception("gaps/apply")
        return {"status": "error", "detail": str(e), "applied": 0, "db": path}
    finally:
        conn.close()

    # успех, если что-то записали ИЛИ связь уже была
    ok_count = applied + already
    return {
        "status": "ok",
        "applied": applied,
        "already": already,
        "ok": (applied + already) > 0,
        "links": links,
        "missed": missed,
        "db": path,
        "ops_count": ops_count,
    }


# ====================== Горизонты, снимки, сравнение планов, импорт ЖЦ ======================

@router.get("/horizons")
def list_horizons():
    """Доступные горизонты планирования (year — приоритетный)."""
    items = []
    for k, v in (HORIZON_DAYS or {}).items():
        if k == "three_months":
            continue
        items.append({"id": k, "days": v, "priority": k == "year"})
    return {"status": "ok", "horizons": items, "default": "year"}


@router.get("/plan/metrics/explain-float")
def explain_float():
    """Справка: как считаются резервы (Total Float / Free Float) в CPM."""
    return {
        "status": "ok",
        "formulas": {
            "EF": "EF = ES + duration",
            "ES": "ES = max(EF predecessors) or 0",
            "LF": "LF = min(LS successors) or T (project duration)",
            "LS": "LS = LF - duration",
            "total_float": "TF = LS - ES = LF - EF",
            "free_float": "FF = min(ES_succ) - EF (if no successors: FF = TF)",
            "critical": "is_critical ⇔ abs(TF) < 1e-6",
        },
        "fields": {
            "time_reserve": "Поле operations (норматив / ручной ввод)",
            "total_float": "Результат CPM после build_plan / calculate_cpm",
        },
        "code": "python-backend/cpm/critical_path.py",
    }


class SnapshotRequest(BaseModel):
    name: str = "before"
    plan: Dict[str, Any]
    meta: Optional[Dict[str, Any]] = None


@router.post("/plan/snapshot")
def plan_snapshot(req: SnapshotRequest):
    """Сохранить снимок плана (до или после оптимизации) для сравнения в %."""
    if save_snapshot is None:
        raise HTTPException(status_code=503, detail="plan_compare не установлен")
    return save_snapshot(req.name, req.plan, req.meta)


@router.get("/plan/snapshots")
def plan_snapshots_list():
    if list_snapshots is None:
        return {"status": "ok", "snapshots": []}
    return {"status": "ok", "snapshots": list_snapshots()}


class CompareBody(BaseModel):
    before: Optional[Dict[str, Any]] = None
    after: Optional[Dict[str, Any]] = None
    before_name: Optional[str] = "before"
    after_name: Optional[str] = "after"


@router.post("/plan/compare")
def plan_compare_endpoint(req: CompareBody):
    """
    Сравнение двух планов: абсолюты + pct_change.
    Можно передать JSON before/after или имена снимков.
    """
    if compare_plans is None:
        raise HTTPException(status_code=503, detail="plan_compare не установлен")
    before = req.before
    after = req.after
    if before is None:
        snap = get_snapshot(req.before_name or "before") if get_snapshot else None
        if not snap:
            raise HTTPException(status_code=404, detail="Нет снимка before")
        before = snap.get("plan") or snap.get("metrics")
    if after is None:
        snap = get_snapshot(req.after_name or "after") if get_snapshot else None
        if not snap:
            raise HTTPException(status_code=404, detail="Нет снимка after")
        after = snap.get("plan") or snap.get("metrics")
    return compare_plans(before, after)


@router.post("/plan/import-lifecycle")
async def import_lifecycle_plan(file: UploadFile = File(...)):
    """
    Импорт плана ЖЦ из файла.
    Excel/CSV — полноценно; PDF/Word — сообщение о разработке.
    """
    if tasks_from_document_stub is None:
        raise HTTPException(status_code=503, detail="plan_compare не установлен")
    content = await file.read()
    result = tasks_from_document_stub(file.filename or "upload.xlsx", content)
    if not result.get("success"):
        return result
    try:
        from cpm.critical_path import CriticalPathCalculator
        calc = CriticalPathCalculator()
        cpm_tasks = []
        for t in result.get("tasks") or []:
            cpm_tasks.append({
                "id": str(t["id"]),
                "name": t.get("name"),
                "duration": float(t.get("duration_days") or t.get("duration") or 1),
                "dependencies": t.get("dependencies")
                    or [str(x) for x in (t.get("prev_ops") or [])],
                "brigade_id": t.get("brigade_id"),
            })
        cpm = calc.calculate(cpm_tasks)
        if extract_plan_metrics:
            result["metrics"] = extract_plan_metrics({
                **cpm,
                "tasks": cpm.get("tasks") or [],
                "gaps": {"count": 0},
            })
        else:
            result["cpm"] = {
                "project_duration_days": cpm.get("project_duration_days"),
                "critical_path_ids": cpm.get("critical_path_ids"),
            }
    except Exception as e:
        result["cpm_error"] = str(e)
    return result



# ====================== Live production simulator + Qwen ======================
_live_production_simulator = LiveProductionSimulator()
_live_production_clock_task = None


@router.get("/live-simulation/status")
def live_production_simulation_status():
    return _live_production_simulator.snapshot()


@router.post("/live-simulation/start")
async def live_production_simulation_start(payload: dict = Body(default={})):
    global _live_production_clock_task
    try:
        plan = build_ai_plan_from_db(horizon_days=int(payload.get("horizon_days", 30)))
        state = _live_production_simulator.start(
            plan,
            speed=int(payload.get("speed", 60)),
            auto_events=bool(payload.get("auto_events", True)),
        )
        if _live_production_clock_task and not _live_production_clock_task.done():
            _live_production_clock_task.cancel()
        _live_production_clock_task = asyncio.create_task(_live_production_simulator.run_clock())
        return state
    except Exception as exc:
        logger.exception("live production simulation start failed")
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/live-simulation/pause")
def live_production_simulation_pause():
    return _live_production_simulator.pause()


@router.post("/live-simulation/resume")
async def live_production_simulation_resume():
    global _live_production_clock_task
    state = _live_production_simulator.resume()
    if state.get("state") == "running" and (
        _live_production_clock_task is None or _live_production_clock_task.done()
    ):
        _live_production_clock_task = asyncio.create_task(_live_production_simulator.run_clock())
    return state


@router.post("/live-simulation/stop")
def live_production_simulation_stop():
    return _live_production_simulator.stop()


@router.post("/live-simulation/step")
def live_production_simulation_step(payload: dict = Body(default={})):
    try:
        return _live_production_simulator.step(float(payload.get("minutes", 60)))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/live-simulation/speed")
def live_production_simulation_speed(payload: dict = Body(default={})):
    try:
        return _live_production_simulator.set_speed(int(payload.get("speed", 60)))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/live-simulation/event")
def live_production_simulation_event(payload: dict = Body(...)):
    try:
        return _live_production_simulator.inject_event(
            event_type=str(payload.get("event_type") or ""),
            target_id=str(payload.get("target_id") or ""),
            duration_minutes=float(payload.get("duration_minutes", 120)),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/qwen/status")
async def qwen_status():
    config = get_qwen_config()
    connection = await check_connection()
    return {
        "configured": config["configured"],
        "reachable": connection.get("reachable", False),
        "model_available": connection.get("model_available"),
        "connection_error": connection.get("error"),
        "provider": config["provider"],
        "model": config["model"],
        "base_url": config["base_url"] if config["provider"] == "ollama" else None,
        "setup_hint": (
            f"Локально: установите Ollama, запустите службу и выполните: ollama pull {config['model']}. "
            f"Проверка API: {config['base_url']}/chat/completions."
            if config["provider"] == "ollama"
            else "Задайте NEVZ_QWEN_BASE_URL и NEVZ_QWEN_API_KEY для выбранного региона Alibaba Model Studio."
        ),
    }


@router.post("/qwen/chat")
async def qwen_chat(payload: dict = Body(...)):
    message = str(payload.get("message") or "").strip()
    if not message or len(message) > 4000:
        raise HTTPException(status_code=400, detail="Сообщение должно содержать от 1 до 4000 символов")
    try:
        plan = build_ai_plan_from_db()
        tasks = plan.get("tasks") or []
        counts = {
            "total": len(tasks),
            "completed": sum(str(task.get("status")) == "completed" for task in tasks),
            "in_progress": sum(str(task.get("status")) == "in_progress" for task in tasks),
            "pending": sum(str(task.get("status")) == "pending" for task in tasks),
        }
        live_state = _live_production_simulator.snapshot()
        context = {
            "database_scope": "current NEVZ_DB_PATH database",
            "synthetic_demo_warning": "If this is the demo database, all values are synthetic and not factory facts.",
            "operation_counts": counts,
            "operations": [
                {
                    "id": task.get("id"),
                    "op_number": str(task.get("id") or "").lstrip("T"),
                    "name": task.get("name"),
                    "status": task.get("status"),
                    "post": task.get("post"),
                    "brigade_id": task.get("brigade_id"),
                    "duration_hours": task.get("duration_hours"),
                    "duration_workday_equivalent": task.get("duration_days"),
                    "dependencies": task.get("dependencies") or [],
                }
                for task in tasks[:100]
            ],
            "post_distribution": {
                str(post_id): sum(task.get("post") == post_id for task in tasks)
                for post_id in range(1, 7)
            },
            "brigades": [
                {"id": item.get("id"), "name": item.get("name"), "capacity": item.get("capacity")}
                for item in (plan.get("brigades") or [])
            ],
            "live_simulation": {
                "state": live_state.get("state"),
                "virtual_time": live_state.get("virtual_time"),
                "counts": live_state.get("counts"),
                "progress_percent": live_state.get("progress_percent"),
                "posts": live_state.get("posts") or [],
                "brigades": live_state.get("brigades") or [],
                "recent_events": (live_state.get("events") or [])[:10],
            },
        }
        history = payload.get("history") or []
        messages = [{
            "role": "system",
            "content": (
                "Ты — аналитический помощник NEVZ для производственного планирования НЭВЗ. "
                "Отвечай по-русски. Используй только переданный контекст и явно отмечай, "
                "когда данных недостаточно. Не выдумывай производственные факты, сроки, "
                "загрузку или результаты ML. Различай синтетическую демобазу и реальные "
                "производственные данные. Ты не выполняешь команды и не меняешь БД, планы, "
                "назначения или настройки; только анализируешь и предлагаешь действия. "
                "Контекст текущего состояния: " + json.dumps(context, ensure_ascii=False)
            ),
        }]
        for item in history[-10:]:
            role = item.get("role") if isinstance(item, dict) else None
            content = item.get("content") if isinstance(item, dict) else None
            if role in ("user", "assistant") and isinstance(content, str):
                messages.append({"role": role, "content": content[:4000]})
        if not messages or messages[-1].get("content") != message:
            messages.append({"role": "user", "content": message})
        result = await complete_chat(messages)
        return {
            "success": True,
            "answer": result["content"],
            "model": result["model"],
            "provider": result["provider"],
            "usage": result.get("usage", {}),
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Qwen request failed")
        raise HTTPException(status_code=503, detail="Qwen недоступен или не настроен: " + str(exc))
