#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Manufacturing Optimizer API - COMPLETE WORKING VERSION
=======================================================
Полностью рабочий API с импортом Excel, управлением бригадами,
рабочими, операциями, CPM и AI оптимизацией.
"""

import os
import sys
import json
import logging
import sqlite3
import urllib.request
from datetime import datetime
from typing import List, Dict, Optional, Any
from pathlib import Path
from contextlib import asynccontextmanager

# Load backend .env before importing authentication and application modules.
from dotenv import load_dotenv
_API_BASE_DIR = Path(__file__).resolve().parent
load_dotenv(dotenv_path=_API_BASE_DIR / '.env', override=False)


_api_dir = str(Path(__file__).parent / "api")
if _api_dir not in sys.path:
    sys.path.insert(0, _api_dir)

# Настройка кодировки для Windows
if sys.platform == 'win32':
    import codecs
    try:
        if hasattr(sys.stdout, 'buffer'):
            sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, 'strict')
        if hasattr(sys.stderr, 'buffer'):
            sys.stderr = codecs.getwriter('utf-8')(sys.stderr.buffer, 'strict')
    except (AttributeError, TypeError):
        pass

from fastapi import FastAPI, HTTPException, UploadFile, File, Query, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, validator
from password_security import hash_password
import pandas as pd
import numpy as np
import io
from upload_security import (
    validate_upload_payload, UploadValidationError,
    MAX_UPLOAD_BYTES, MAX_IMPORT_ROWS, MAX_IMPORT_COLUMNS,
)
from operation_import_safety import (
    OperationImportValidationError,
    validate_import_batch,
    persist_operations_atomically,
)
from brigade_group_write_safety import (
    BrigadeGroupWriteValidationError,
    validate_brigade_group_payload,
)
from brigade_write_safety import (
    BrigadeWriteValidationError,
    validate_brigade_payload,
)
from brigade_task_write_safety import (
    BrigadeTaskValidationError,
    validate_task_payload,
)
from brigade_capacity_safety import (
    BrigadeCapacityError,
    ensure_brigade_has_capacity,
    ensure_capacity_not_below_occupancy,
)
from operation_write_safety import (
    OperationWriteValidationError,
    validate_operation_write,
    remove_operation_dependencies,
    get_operation_delete_blockers,
)

# from api.ai_endpoints import router as ai_router

# ================================================================
# КОНФИГУРАЦИЯ ПУТЕЙ
# ================================================================

import httpx

from db_adapter import (
    build_ai_plan_from_db,
    sync_operation_history_to_training,
    get_historical_for_ml
)

# ================================================================
# КОНФИГУРАЦИЯ ПУТЕЙ
# ================================================================

# import os  # если ещё нет вверху файла

BASE_DIR = Path(__file__).resolve().parent

_env_db = os.environ.get("NEVZ_DB_PATH", "").strip()
if _env_db:
    DB_PATH = Path(_env_db)
    DATA_DIR = DB_PATH.parent
else:
    DATA_DIR = BASE_DIR.parent / "data"
    DB_PATH = DATA_DIR / "manufacturing.db"

EXPORTS_DIR = DATA_DIR / "exports"
DATA_DIR.mkdir(parents=True, exist_ok=True)
EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

# ================================================================
# БАЗА ДАННЫХ
# ================================================================

# ================================================================
# БАЗА ДАННЫХ
# ================================================================

from db_unified import init_db, migrate_db, get_db, seed_database
# ================================================================
# LIFESPAN
# ================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    print("=" * 60)
    print("[INFO] Manufacturing Optimizer API starting...")
    migrate_db()
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM brigades")
    if cursor.fetchone()[0] == 0:
        print("[INFO] Database empty, seeding...")
        seed_database()
    conn.close()
    ml_training_task = None

    demo_mode = os.getenv("NEVZ_DATA_MODE", "").strip().lower() == "demo"
    disable_daily_training = os.getenv(
        "NEVZ_DISABLE_DAILY_ML_TRAINING", ""
    ).strip().lower() in {"1", "true", "yes", "on"}

    if demo_mode or disable_daily_training:
        print(
            "[INFO] Daily ML training scheduler disabled "
            "(demo mode or NEVZ_DISABLE_DAILY_ML_TRAINING)."
        )
    else:
        try:
            from ml_training_api import daily_ml_training_loop
            import asyncio
            ml_training_task = asyncio.create_task(daily_ml_training_loop())
            print("[OK] Daily ML training scheduler started (02:00 UTC)")
        except Exception:
            logging.getLogger("nevz.api").exception(
                "Daily ML scheduler could not start"
            )
    print("[INFO] API running at: http://127.0.0.1:8000")
    print("[INFO] API docs at: http://127.0.0.1:8000/docs")
    print("=" * 60)
    try:
        yield
    finally:
        if ml_training_task is not None:
            ml_training_task.cancel()
            try:
                await ml_training_task
            except asyncio.CancelledError:
                pass
        print("[INFO] API shutting down...")

# ================================================================
# FASTAPI APP
# ================================================================

app = FastAPI(
    title="Manufacturing Optimizer API",
    description="API для оптимизации производства с AI",
    version="2.0.0",
    lifespan=lifespan
)
# ===== PATH =====
import sys
from pathlib import Path
_here = Path(__file__).resolve().parent
_api = _here / "api"
if str(_api) not in sys.path:
    sys.path.insert(0, str(_api))
if str(_here) not in sys.path:
    sys.path.insert(0, str(_here))

# ===== AUTH — всегда, даже если AI упал =====
try:
    from auth_api import router as auth_router, login as authenticate_login, LoginRequest, require_admin, get_current_user, revoke_user_sessions
    app.include_router(auth_router)
    print("[OK] Auth endpoints loaded")
    for r in auth_router.routes:
        print("    AUTH", getattr(r, "methods", None), getattr(r, "path", r))
except Exception:
    import traceback
    print("[WARN] Auth NOT loaded:")
    traceback.print_exc()

# ===== AI =====
try:
    from ai_endpoints import router as ai_router
    app.include_router(ai_router)
    print("[OK] AI endpoints loaded, routes:", len(list(ai_router.routes)))
    from ml_training_api import router as ml_training_router
    app.include_router(ml_training_router)
    print("[OK] ML Training Manager loaded, routes:", len(list(ml_training_router.routes)))
except Exception:
    import traceback
    print("[WARN] AI endpoints FULL module failed:")
    traceback.print_exc()
    from fastapi import APIRouter, Depends
    from auth_api import require_admin as _fallback_require_admin
    _ai_fb = APIRouter(prefix="/ai", tags=["AI-fallback"], dependencies=[Depends(_fallback_require_admin)])

    @_ai_fb.get("/status")
    def _ai_status_fb():
        return {"status": "ok", "engine": {"has_plan": False}, "fallback": True}

    @_ai_fb.get("/models/status")
    def _ai_models_fb():
        return {"predictor_available": False, "delay_model_loaded": False,
                "anomaly_model_loaded": False, "fallback": True}

    @_ai_fb.post("/build-plan")
    def _ai_build_fb(payload: dict = None):
        return {"success": False, "plan": None, "recommendations": [],
                "detail": "AI not loaded", "fallback": True}

    app.include_router(_ai_fb)
    print("[OK] AI FALLBACK mounted")
# ===== /AUTH + AI =====
# ================================================================
# ГЛОБАЛЬНЫЙ ОБРАБОТЧИК ОШИБОК
# ================================================================

@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    # Keep diagnostic details in the server log; never expose exception text
    # (SQL, filesystem paths, configuration, etc.) to API clients.
    logging.getLogger("nevz.api").error(
        "Unhandled API exception: %s %s",
        request.method,
        request.url.path,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(
        status_code=500,
        content={"status": "error", "detail": "Внутренняя ошибка сервера"}
    )

# ================================================================
# КОНФИГУРАЦИЯ OLLAMA
# ================================================================

OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "llama3"

class OllamaAssistant:
    @staticmethod
    async def get_recommendation(prompt: str) -> str:
        """Запрос к локальной нейросети за советом"""
        payload = {
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
            "system": "Ты — эксперт по оптимизации производства (Lean Manufacturing). Твоя задача — давать четкие, технические советы на основе предоставленных данных. Отвечай на русском языке."
        }
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(OLLAMA_URL, json=payload)
                if response.status_code == 200:
                    result = response.json()
                    return result.get("response", "Не удалось получить ответ от нейросети")
                return f"Ошибка Ollama: {response.status_code} - {response.text}"
        except httpx.TimeoutException:
            return "Ollama не отвечает. Проверьте, запущена ли Ollama (ollama serve)"
        except httpx.ConnectError:
            return "Ollama не доступна. Убедитесь, что Ollama запущена локально: 'ollama serve'"
        except Exception as e:
            return f"Ошибка при обращении к Ollama: {str(e)}"

# ================================================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ================================================================

def row_to_dict(row):
    if not row:
        return None
    d = dict(row)
    # Never expose credentials through generic row serialization.
    d.pop("password", None)
    for field in ['prev_ops', 'next_ops', 'skills', 'assigned_workers']:
        if field in d and d[field]:
            try:
                d[field] = json.loads(d[field])
            except:
                d[field] = []
    if 'is_brigadier' in d:
        d['is_brigadier'] = bool(d['is_brigadier'])
    return d

def parse_list(value):
    if value is None or value == "":
        return []
    if isinstance(value, (int, float)):
        return [int(value)]
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            return [int(x.strip()) for x in value.split(',') if x.strip()]
        except:
            return []
    return []

def calculate_cpm(operations):
    """Расчёт CPM в часах; operations.duration — legacy-поле продолжительности в часах."""
    if not operations:
        return {"project_duration": 0, "project_duration_hours": 0, "duration_unit": "hours", "critical_path": [], "critical_path_length": 0}
    
    graph = {}
    duration = {}
    all_nodes = set()
    
    for op in operations:
        op_num = op['op_number']
        all_nodes.add(op_num)
        duration[op_num] = op.get('duration', 0)
        next_ops = op.get('next_ops', [])
        if isinstance(next_ops, str):
            next_ops = json.loads(next_ops) if next_ops else []
        graph[op_num] = next_ops
        for n in next_ops:
            all_nodes.add(n)
    
    in_degree = {node: 0 for node in all_nodes}
    for node in graph:
        for neighbor in graph[node]:
            if neighbor in in_degree:
                in_degree[neighbor] += 1
    
    queue = [node for node in in_degree if in_degree[node] == 0]
    sorted_nodes = []
    
    while queue:
        node = queue.pop(0)
        sorted_nodes.append(node)
        for neighbor in graph.get(node, []):
            if neighbor in in_degree:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)
    
    es = {node: 0 for node in sorted_nodes}
    ef = {}
    for node in sorted_nodes:
        ef[node] = es[node] + duration.get(node, 0)
        for neighbor in graph.get(node, []):
            if neighbor in es:
                es[neighbor] = max(es.get(neighbor, 0), ef[node])
    
    project_duration = max(ef.values()) if ef else 0
    
    lf = {node: project_duration for node in sorted_nodes}
    ls = {}
    for node in reversed(sorted_nodes):
        # Сначала обновляем LF текущей операции по LS её последователей
        # (последователи уже обработаны, т.к. идём в обратном топологическом порядке),
        # и только потом считаем LS самой операции. Раньше порядок был перепутан,
        # из-за чего резерв времени считался неверно и часть операций критического
        # пути не распознавалась как критическая — это позволяло /optimize
        # переставлять операции, которые двигать нельзя (нарушая зависимости).
        for neighbor in graph.get(node, []):
            if neighbor in ls:
                lf[node] = min(lf[node], ls[neighbor])
        ls[node] = lf[node] - duration.get(node, 0)
    
    critical_path = []
    for node in sorted_nodes:
        if abs(ls[node] - es[node]) < 0.001:
            critical_path.append(node)
    
    return {
        "project_duration": round(project_duration, 2),
        "project_duration_hours": round(project_duration, 2),
        "duration_unit": "hours",
        "critical_path": critical_path,
        "critical_path_length": len(critical_path),
        "total_operations": len(operations)
    }

def recalculate_brigade_load(brigade_id: int):
    """Recalculate brigade load based on active tasks"""
    conn = get_db()
    cursor = conn.cursor()
    
    # Count active tasks
    cursor.execute("""
        SELECT COUNT(*) FROM brigade_tasks 
        WHERE brigade_id = ? AND status IN ('pending', 'in_progress')
    """, (brigade_id,))
    active_tasks = cursor.fetchone()[0]
    
    # Count workers
    cursor.execute("SELECT COUNT(*) FROM workers WHERE brigade_id = ?", (brigade_id,))
    workers_count = cursor.fetchone()[0]
    
    # Load = (active_tasks / (workers * 3)) * 100
    if workers_count == 0:
        load = 0
    else:
        max_tasks = workers_count * 3
        load = min(100, round((active_tasks / max_tasks) * 100)) if max_tasks > 0 else 0
    
    cursor.execute("UPDATE brigades SET current_load = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (load, brigade_id))
    conn.commit()
    conn.close()
    
    return {"load": load, "active_tasks": active_tasks, "workers": workers_count}

def get_brigade_tasks_sync(brigade_id: Optional[int] = None):
    """Получить задачи бригад (синхронная версия)"""
    conn = get_db()
    cursor = conn.cursor()
    
    if brigade_id:
        cursor.execute("""
            SELECT t.*, w.name as worker_name 
            FROM brigade_tasks t
            LEFT JOIN workers w ON t.assigned_worker_id = w.id
            WHERE t.brigade_id = ?
            ORDER BY 
                CASE t.priority 
                    WHEN 'critical' THEN 1 
                    WHEN 'high' THEN 2 
                    WHEN 'medium' THEN 3 
                    WHEN 'low' THEN 4 
                END,
                t.due_date ASC,
                t.created_at DESC
        """, (brigade_id,))
    else:
        cursor.execute("""
            SELECT t.*, w.name as worker_name, b.name as brigade_name
            FROM brigade_tasks t
            LEFT JOIN workers w ON t.assigned_worker_id = w.id
            LEFT JOIN brigades b ON t.brigade_id = b.id
            ORDER BY t.created_at DESC
        """)
    
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

# ================================================================
# PYDANTIC МОДЕЛИ
# ================================================================

def _reject_boolean_numeric(value, *, integer=False):
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid numeric operation fields")
    if integer and isinstance(value, float) and not value.is_integer():
        raise ValueError("Fractional values are not valid integer operation fields")
    return value


class OperationCreate(BaseModel):
    post: Optional[int] = None
    op_number: int
    prev_ops: List[int] = Field(default_factory=list)
    next_ops: List[int] = Field(default_factory=list)
    name: str
    drawing: str = ""
    labor_hours: float = 0.0
    people_count: int = Field(1, ge=1, le=20)
    duration: float = 0.0
    brigade_id: Optional[int] = None
    location: str = ""
    time_reserve: float = 0.0
    status: str = "pending"
    priority: str = "medium"
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    shift_id: Optional[str] = Field(None, max_length=80)
    operation_type: Optional[str] = Field(None, max_length=120)

    @validator("op_number", "people_count", "post", "brigade_id", pre=True)
    def reject_boolean_integer_fields(cls, value):
        return _reject_boolean_numeric(value, integer=True)

    @validator("labor_hours", "duration", "time_reserve", pre=True)
    def reject_boolean_float_fields(cls, value):
        return _reject_boolean_numeric(value)

    @validator("prev_ops", "next_ops", pre=True)
    def reject_boolean_dependency_numbers(cls, value):
        if isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, bool):
                    raise ValueError("Boolean dependency references are not allowed")
                if isinstance(item, float) and not item.is_integer():
                    raise ValueError("Fractional dependency references are not allowed")
        return value


class OperationUpdate(BaseModel):
    post: Optional[int] = None
    op_number: Optional[int] = None
    prev_ops: Optional[List[int]] = None
    next_ops: Optional[List[int]] = None
    name: Optional[str] = None
    drawing: Optional[str] = None
    labor_hours: Optional[float] = None
    people_count: Optional[int] = None
    duration: Optional[float] = None
    brigade_id: Optional[int] = None
    location: Optional[str] = None
    time_reserve: Optional[float] = None
    status: Optional[str] = None
    priority: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    actual_start: Optional[str] = None
    actual_end: Optional[str] = None
    shift_id: Optional[str] = Field(None, max_length=80)
    operation_type: Optional[str] = Field(None, max_length=120)

    @validator("op_number", "people_count", "post", "brigade_id", pre=True)
    def reject_boolean_integer_fields(cls, value):
        return _reject_boolean_numeric(value, integer=True)

    @validator("labor_hours", "duration", "time_reserve", pre=True)
    def reject_boolean_float_fields(cls, value):
        return _reject_boolean_numeric(value)

    @validator("prev_ops", "next_ops", pre=True)
    def reject_boolean_dependency_numbers(cls, value):
        if isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, bool):
                    raise ValueError("Boolean dependency references are not allowed")
                if isinstance(item, float) and not item.is_integer():
                    raise ValueError("Fractional dependency references are not allowed")
        return value


class BrigadeCreate(BaseModel):
    name: str
    description: str = ""
    max_capacity: int = Field(10, ge=1, le=50)
    efficiency_rating: float = Field(1.0, ge=0.0, le=2.0)

class BrigadeUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    current_load: Optional[float] = None
    max_capacity: Optional[int] = None
    efficiency_rating: Optional[float] = None
    importance: Optional[str] = None

class WorkerCreate(BaseModel):
    name: str
    position: Optional[str] = "Рабочий"
    brigade_id: Optional[int] = None
    skills: Optional[List[str]] = []
    login: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=8, max_length=1024)
    is_brigadier: Optional[bool] = False
    phone: Optional[str] = None
    email: Optional[str] = None

    @validator("brigade_id", pre=True)
    def validate_brigade_id(cls, value):
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
        ):
            raise ValueError("ID бригады должен быть положительным целым числом")
        return value

    @validator("is_brigadier", pre=True)
    def validate_brigadier_flag(cls, value):
        if not isinstance(value, bool):
            raise ValueError("is_brigadier должен быть логическим значением")
        return value

class WorkerUpdate(BaseModel):
    name: Optional[str] = None
    position: Optional[str] = None
    brigade_id: Optional[int] = None
    skills: Optional[List[str]] = None
    status: Optional[str] = None
    is_brigadier: Optional[bool] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    login: Optional[str] = None
    password: Optional[str] = None

class TransferWorkerRequest(BaseModel):
    worker_id: int
    new_brigade_id: Optional[int] = None

    @validator("worker_id", "new_brigade_id", pre=True)
    def validate_ids(cls, value):
        if value is None:
            return value
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError("ID должен быть положительным целым числом")
        return value


class AssignBrigadierRequest(BaseModel):
    worker_id: int
    brigade_id: int

    @validator("worker_id", "brigade_id", pre=True)
    def validate_ids(cls, value):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError("ID должен быть положительным целым числом")
        return value

def _reject_task_boolean_numbers(value):
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid task numeric fields")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("Fractional values are not valid integer task fields")
    return value


class BrigadeTaskCreate(BaseModel):
    brigade_id: int
    title: str
    description: Optional[str] = ""
    priority: Optional[str] = "medium"
    task_type: Optional[str] = "main"
    assigned_worker_id: Optional[int] = None
    due_date: Optional[str] = None
    estimated_hours: Optional[float] = 0

    @validator("brigade_id", "assigned_worker_id", pre=True)
    def reject_boolean_ids(cls, value):
        return _reject_task_boolean_numbers(value)

    @validator("estimated_hours", pre=True)
    def reject_boolean_hours(cls, value):
        if isinstance(value, bool):
            raise ValueError("Boolean values are not valid hour values")
        return value

class BrigadeTaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[str] = None
    task_type: Optional[str] = None
    status: Optional[str] = None
    assigned_worker_id: Optional[int] = None
    due_date: Optional[str] = None
    estimated_hours: Optional[float] = None
    actual_hours: Optional[float] = None

    @validator("assigned_worker_id", pre=True)
    def reject_boolean_ids(cls, value):
        return _reject_task_boolean_numbers(value)

    @validator("estimated_hours", "actual_hours", pre=True)
    def reject_boolean_hours(cls, value):
        if isinstance(value, bool):
            raise ValueError("Boolean values are not valid hour values")
        return value

class ScheduleTaskCreate(BaseModel):
    brigade_id: int
    title: str
    description: Optional[str] = ""
    scheduled_date: str
    due_date: Optional[str] = None
    priority: Optional[str] = "medium"
    assigned_worker_id: Optional[int] = None
    estimated_hours: Optional[float] = 0

    @validator("brigade_id", "assigned_worker_id", pre=True)
    def reject_boolean_ids(cls, value):
        return _reject_task_boolean_numbers(value)

    @validator("estimated_hours", pre=True)
    def reject_boolean_hours(cls, value):
        if isinstance(value, bool):
            raise ValueError("Boolean values are not valid hour values")
        return value

class ScheduleTaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    due_date: Optional[str] = None
    priority: Optional[str] = None
    assigned_worker_id: Optional[int] = None
    estimated_hours: Optional[float] = None
    actual_hours: Optional[float] = None
    status: Optional[str] = None

    @validator("assigned_worker_id", pre=True)
    def reject_boolean_ids(cls, value):
        return _reject_task_boolean_numbers(value)

    @validator("estimated_hours", "actual_hours", pre=True)
    def reject_boolean_hours(cls, value):
        if isinstance(value, bool):
            raise ValueError("Boolean values are not valid hour values")
        return value

class ChatRequest(BaseModel):
    message: str

# ================================================================
# КОРНЕВЫЕ ЭНДПОИНТЫ
# ================================================================

@app.get("/")
async def root():
    return {"status": "running", "service": "Manufacturing Optimizer API", "version": "2.0.0"}

@app.get("/health")
async def health():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM operations")
    ops = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM brigades")
    brigs = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM workers")
    works = cursor.fetchone()[0]
    conn.close()
    return {"status": "healthy", "operations": ops, "brigades": brigs, "workers": works}



# =============================================================================
# ВСТАВИТЬ В api.py СРАЗУ ПОСЛЕ эндпоинта @app.get("/health") ... return {...}
# (после функции health, до блока ОПЕРАЦИИ)
# Эти маршруты НЕ зависят от auth_api.py — 404 уйдёт даже если import auth_api падает.
# =============================================================================

import secrets
import time as _time

_QR_SESSIONS = {}
_RESET_CODES = {}


class AuthLoginBody(BaseModel):
    login: str
    password: str


class AuthForgotBody(BaseModel):
    login: str
    email: Optional[str] = None


class AuthResetBody(BaseModel):
    login: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=1, max_length=32)
    new_password: str = Field(min_length=8, max_length=1024)


def _auth_user_from_row(row):
    if not row:
        return None
    d = dict(row)
    d.pop("password", None)
    if d.get("role") == "admin" or (d.get("login") or "").lower() == "admin":
        d["role"] = "admin"
    elif int(d.get("is_brigadier") or 0) == 1:
        d["role"] = "brigadier"
    else:
        d["role"] = "worker"
    return d


@app.post("/auth/login")
async def auth_login(body: AuthLoginBody, request: Request):
    # Совместимый маршрут: использует тот же серверный реестр сессий,
    # что и auth_api.router, без отдельной проверки пароля и токена.
    return authenticate_login(LoginRequest(login=body.login, password=body.password), request=request)


@app.post("/auth/qr/create")
async def auth_qr_create():
    token = secrets.token_urlsafe(24)
    _QR_SESSIONS[token] = {
        "expires": _time.time() + 180,
        "user": None,
        "token_auth": None,
    }
    return {
        "success": True,
        "token": token,
        "payload": json.dumps({"t": token, "v": 1}, ensure_ascii=False),
        "expires_in": 180,
    }


@app.get("/auth/qr/poll/{token}")
async def auth_qr_poll(token: str):
    sess = _QR_SESSIONS.get(token)
    if not sess or _time.time() > sess["expires"]:
        return {"status": "expired"}
    if sess.get("user"):
        return {"status": "ok", "user": sess["user"], "token": sess.get("token_auth")}
    return {"status": "pending"}

@app.get("/auth/qr/my")
async def auth_qr_my(
    worker_id: int,
    refresh: int = 0,
    user: dict = Depends(get_current_user),
):
    """
    Личный QR сотрудника/бригадира для входа без пароля.
    Клиент: GET /auth/qr/my?worker_id=114&refresh=1
    """
    if worker_id is None or int(worker_id) <= 0:
        raise HTTPException(status_code=400, detail="worker_id required")

    wid = int(worker_id)
    if user.get("role") != "admin" and int(user.get("id") or -1) != wid:
        raise HTTPException(status_code=403, detail="Можно получить только собственный QR-код")

    # Проверяем, что сотрудник есть в БД
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, login, name, role, brigade_id, is_brigadier, is_active "
            "FROM workers WHERE id = ? LIMIT 1",
            (wid,),
        )
        row = cur.fetchone()
    finally:
        conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="worker not found")

    worker = dict(row)

    # Ищем ещё не истёкшую сессию этого worker (если не refresh)
    now = _time.time()
    token = None
    if not refresh:
        for t, sess in list(_QR_SESSIONS.items()):
            if (
                sess.get("worker_id") == wid
                and sess.get("kind") == "personal"
                and now <= float(sess.get("expires") or 0)
            ):
                token = t
                break

    if not token:
        token = secrets.token_urlsafe(24)
        # 24 часа — «обновляется раз в сутки»; refresh=1 — новый сразу
        _QR_SESSIONS[token] = {
            "expires": now + 86400,
            "user": None,
            "token_auth": None,
            "worker_id": wid,
            "kind": "personal",
            "worker_preview": {
                "id": worker.get("id"),
                "login": worker.get("login"),
                "name": worker.get("name"),
                "role": worker.get("role")
                or ("brigadier" if worker.get("is_brigadier") else "worker"),
                "brigade_id": worker.get("brigade_id"),
            },
        }

    sess = _QR_SESSIONS[token]
    payload = json.dumps(
        {"t": token, "v": 1, "uid": wid, "kind": "personal"},
        ensure_ascii=False,
    )

    return {
        "success": True,
        "token": token,
        "payload": payload,
        "qr_token": token,
        "expires_in": max(0, int(float(sess["expires"]) - now)),
        "worker_id": wid,
        "worker": sess.get("worker_preview"),
    }

@app.post("/auth/forgot-password")
async def auth_forgot(body: AuthForgotBody):
    """Password reset is disabled until a real delivery channel is configured.

    The debug-code mode is intentionally opt-in and must never be enabled in production.
    Set NEVZ_ALLOW_DEBUG_PASSWORD_RESET=1 only for isolated local development.
    """
    debug_mode = os.environ.get("NEVZ_ALLOW_DEBUG_PASSWORD_RESET", "").strip().lower() in {"1", "true", "yes"}
    if not debug_mode:
        raise HTTPException(
            status_code=503,
            detail="Восстановление пароля временно недоступно: канал отправки кода не настроен",
        )
    login_s = (body.login or "").strip()
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, login, email FROM workers WHERE lower(login) = lower(?) LIMIT 1",
            (login_s,),
        )
        row = cur.fetchone()
    finally:
        conn.close()

    debug_code = None
    if row:
        code = f"{secrets.randbelow(10**6):06d}"
        key = (row["login"] or login_s).lower()
        _RESET_CODES[key] = {
            "code": code,
            "expires": _time.time() + 900,
            "id": row["id"],
            "attempts": 0,
        }
        debug_code = code
        print(f"[RESET][LOCAL-DEBUG] login={row['login']} code={code}")

    return {
        "success": True,
        "message": "Если аккаунт есть — код отправлен (beta: смотрите лог API / debug_code)",
        "debug_code": debug_code,
    }


@app.post("/auth/reset-password")
async def auth_reset(body: AuthResetBody):
    key = (body.login or "").strip().lower()
    rec = _RESET_CODES.get(key)
    if not rec or _time.time() > rec["expires"]:
        _RESET_CODES.pop(key, None)
        raise HTTPException(status_code=400, detail="Неверный или просроченный код")
    if not secrets.compare_digest(rec["code"], (body.code or "").strip()):
        rec["attempts"] = int(rec.get("attempts", 0)) + 1
        if rec["attempts"] >= 5:
            _RESET_CODES.pop(key, None)
        raise HTTPException(status_code=400, detail="Неверный или просроченный код")
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            "UPDATE workers SET password = ? WHERE id = ?",
            (hash_password(body.new_password), rec["id"]),
        )
        conn.commit()
    finally:
        conn.close()
    revoke_user_sessions(rec["id"])
    del _RESET_CODES[key]
    return {"success": True, "message": "Пароль обновлён. Выполнен выход из активных сессий"}


@app.get("/auth/worker/{worker_id}/dashboard")
async def auth_worker_dashboard(
    worker_id: int,
    horizon: str = "week",
    user: dict = Depends(get_current_user),
):
    if user.get("role") != "admin" and int(user.get("id") or -1) != worker_id:
        raise HTTPException(status_code=403, detail="Нет доступа к панели другого сотрудника")
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM workers WHERE id = ?", (worker_id,))
        w = cur.fetchone()
        if not w:
            raise HTTPException(status_code=404, detail="Сотрудник не найден")
        brigade_id = w["brigade_id"]
        brigade = None
        if brigade_id:
            cur.execute("SELECT * FROM brigades WHERE id = ?", (brigade_id,))
            br = cur.fetchone()
            brigade = dict(br) if br else None
        if brigade_id:
            cur.execute(
                "SELECT * FROM operations WHERE brigade_id = ? ORDER BY id",
                (brigade_id,),
            )
        else:
            cur.execute("SELECT * FROM operations WHERE 0")
        ops = [dict(r) for r in cur.fetchall()]
        mates = []
        if brigade_id:
            cur.execute(
                "SELECT id, name, position, is_brigadier, status FROM workers WHERE brigade_id = ?",
                (brigade_id,),
            )
            mates = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    total = len(ops)
    done = sum(
        1
        for o in ops
        if str(o.get("status") or "").lower() in ("completed", "done", "finished")
    )
    in_prog = sum(
        1 for o in ops if str(o.get("status") or "").lower() in ("in_progress", "active")
    )
    return {
        "worker": _auth_user_from_row(w),
        "brigade": brigade,
        "mates": mates,
        "horizon": horizon,
        "operations": ops,
        "progress": {
            "total": total,
            "completed": done,
            "in_progress": in_prog,
            "pending": max(0, total - done - in_prog),
            "percent": round(100.0 * done / total, 1) if total else 0.0,
        },
    }

# ================================================================
# ОПЕРАЦИИ - СПЕЦИФИЧНЫЕ ЭНДПОИНТЫ (ДО /operations/{op_id})
# ================================================================

@app.get("/operations/by-post" , dependencies=[Depends(require_admin)])
async def get_operations_by_post():
    """Получить операции, сгруппированные по постам"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT 
            post,
            COUNT(*) as total_ops,
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) as completed,
            SUM(CASE WHEN status = 'in_progress' THEN 1 ELSE 0 END) as in_progress,
            SUM(labor_hours) as total_labor_hours,
            SUM(duration) as total_duration,
            COUNT(DISTINCT brigade_id) as brigades_count
        FROM operations
        GROUP BY post
        ORDER BY post
    """)
    
    posts = []
    for row in cursor.fetchall():
        posts.append({
            "post": row[0],
            "total_ops": row[1],
            "completed": row[2],
            "in_progress": row[3],
            "total_labor_hours": round(row[4], 2) if row[4] else 0,
            "total_duration": round(row[5], 2) if row[5] else 0,
            "brigades_count": row[6]
        })
    
    conn.close()
    return posts

@app.get("/operations/status-summary" , dependencies=[Depends(require_admin)])
async def get_operations_status_summary():
    """Получить сводку по статусам операций"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT 
            status,
            COUNT(*) as count,
            SUM(labor_hours) as total_labor_hours,
            SUM(duration) as total_duration
        FROM operations
        GROUP BY status
    """)
    
    result = []
    for row in cursor.fetchall():
        result.append({
            "status": row[0],
            "count": row[1],
            "total_labor_hours": round(row[2], 2) if row[2] else 0,
            "total_duration": round(row[3], 2) if row[3] else 0
        })
    
    conn.close()
    return result

@app.get("/operations/network" , dependencies=[Depends(require_admin)])
async def get_operations_network():
    """Получить сетевой граф операций для визуализации"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM operations ORDER BY op_number")
    rows = cursor.fetchall()
    conn.close()
    
    nodes = []
    edges = []
    
    for row in rows:
        op = row_to_dict(row)
        nodes.append({
            "id": op['op_number'],
            "label": f"{op['op_number']}: {op['name'][:20]}",
            "duration": op.get('duration', 0),
            "status": op.get('status', 'pending'),
            "post": op.get('post'),
            "people": op.get('people_count', 1),
            "labor_hours": op.get('labor_hours', 0)
        })
        
        for next_op in op.get('next_ops', []):
            edges.append({
                "from": op['op_number'],
                "to": next_op
            })
    
    return {"nodes": nodes, "edges": edges}

@app.get("/operations/network-d3" , dependencies=[Depends(require_admin)])
async def get_network_d3():
    """Получить сетевой граф в формате D3.js для визуализации"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM operations ORDER BY op_number")
    rows = cursor.fetchall()
    conn.close()
    
    nodes = []
    links = []
    
    ops = [row_to_dict(row) for row in rows]
    cpm_data = calculate_cpm(ops)
    critical_path = cpm_data.get('critical_path', [])
    
    for row in rows:
        op = row_to_dict(row)
        is_critical = op['op_number'] in critical_path
        
        nodes.append({
            "id": op['op_number'],
            "name": op['name'][:30] + ('...' if len(op['name']) > 30 else ''),
            "duration": op.get('duration', 0),
            "status": op.get('status', 'pending'),
            "post": op.get('post'),
            "people": op.get('people_count', 1),
            "critical": is_critical,
            "brigade_id": op.get('brigade_id')
        })
        
        for next_op in op.get('next_ops', []):
            links.append({
                "source": op['op_number'],
                "target": next_op
            })
    
    return {"nodes": nodes, "links": links}

@app.get("/operations/statistics", dependencies=[Depends(require_admin)])
async def get_operations_statistics():
    """Получить общую статистику по операциям"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT COUNT(*) FROM operations")
    total = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(*) FROM operations WHERE status = 'completed'")
    completed = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(*) FROM operations WHERE status = 'in_progress'")
    in_progress = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(*) FROM operations WHERE status = 'blocked'")
    blocked = cursor.fetchone()[0]
    
    cursor.execute("SELECT SUM(labor_hours) FROM operations")
    total_labor = cursor.fetchone()[0] or 0
    
    cursor.execute("SELECT SUM(duration) FROM operations")
    total_duration = cursor.fetchone()[0] or 0
    
    cursor.execute("SELECT SUM(labor_hours) FROM operations WHERE status != 'completed'")
    remaining_labor = cursor.fetchone()[0] or 0
    
    cursor.execute("SELECT COUNT(DISTINCT post) FROM operations")
    total_posts = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(DISTINCT brigade_id) FROM operations WHERE brigade_id IS NOT NULL")
    total_brigades = cursor.fetchone()[0]
    
    conn.close()
    
    return {
        "total_operations": total,
        "completed_operations": completed,
        "in_progress_operations": in_progress,
        "blocked_operations": blocked,
        "pending_operations": total - completed - in_progress - blocked,
        "total_labor_hours": round(total_labor, 2),
        "total_duration_hours": round(total_duration, 2),
        "remaining_labor_hours": round(remaining_labor, 2),
        "total_posts": total_posts,
        "total_brigades": total_brigades,
        "completion_rate": round((completed / total * 100), 1) if total > 0 else 0
    }

@app.get("/operations/critical-path" , dependencies=[Depends(require_admin)])
async def get_critical_path_analysis():
    """Получить анализ критического пути"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM operations")
    rows = cursor.fetchall()
    conn.close()
    
    ops = [row_to_dict(row) for row in rows]
    cpm_data = calculate_cpm(ops)
    
    critical_ops = []
    for op in ops:
        if op['op_number'] in cpm_data.get('critical_path', []):
            critical_ops.append({
                "op_number": op['op_number'],
                "name": op['name'],
                "duration": op.get('duration', 0),
                "duration_hours": op.get('duration', 0),
                "duration_unit": "hours",
                "post": op.get('post'),
                "brigade_id": op.get('brigade_id'),
                "status": op.get('status', 'pending')
            })
    
    return {
        "project_duration": cpm_data.get('project_duration', 0),
        "project_duration_hours": cpm_data.get('project_duration_hours', cpm_data.get('project_duration', 0)),
        "duration_unit": "hours",
        "critical_path_length": len(cpm_data.get('critical_path', [])),
        "total_operations": cpm_data.get('total_operations', 0),
        "critical_path_operations": critical_ops,
        "optimization_potential": round(cpm_data.get('project_duration', 0) * 0.15, 2)
    }

@app.get("/operations/critical-path-detailed" , dependencies=[Depends(require_admin)])
async def get_critical_path_detailed():
    """Получить детальный анализ критического пути со всеми операциями"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM operations")
    rows = cursor.fetchall()
    conn.close()
    
    ops = [row_to_dict(row) for row in rows]
    cpm_data = calculate_cpm(ops)
    
    critical_path_ops = []
    for op_num in cpm_data.get('critical_path', []):
        for op in ops:
            if op['op_number'] == op_num:
                critical_path_ops.append({
                    "op_number": op['op_number'],
                    "name": op['name'],
                    "duration": op.get('duration', 0),
                    "duration_hours": op.get('duration', 0),
                    "duration_unit": "hours",
                    "post": op.get('post'),
                    "brigade_id": op.get('brigade_id'),
                    "status": op.get('status', 'pending'),
                    "prev_ops": op.get('prev_ops', []),
                    "next_ops": op.get('next_ops', [])
                })
                break
    
    return {
        "project_duration": cpm_data.get('project_duration', 0),
        "project_duration_hours": cpm_data.get('project_duration_hours', cpm_data.get('project_duration', 0)),
        "duration_unit": "hours",
        "critical_path_length": len(critical_path_ops),
        "critical_path_operations": critical_path_ops,
        "total_operations": cpm_data.get('total_operations', 0)
    }

@app.get("/operations/posts" , dependencies=[Depends(require_admin)])
async def get_posts_list():
    """Получить список всех постов"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT DISTINCT post 
        FROM operations 
        WHERE post IS NOT NULL 
        ORDER BY post
    """)
    
    posts = [row[0] for row in cursor.fetchall()]
    conn.close()
    return posts

@app.get("/operations/by-brigade/{brigade_id}")
async def get_operations_by_brigade(brigade_id: int, user: dict = Depends(get_current_user)):
    if user.get("role") != "admin":
        _require_brigade_role(user, brigade_id, allow_worker=True)
    """Получить операции для конкретной бригады"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT * FROM operations 
        WHERE brigade_id = ? 
        ORDER BY op_number
    """, (brigade_id,))
    
    rows = cursor.fetchall()
    conn.close()
    return [row_to_dict(row) for row in rows]

@app.get("/operations/debug-relations" , dependencies=[Depends(require_admin)])
async def debug_relations():
    """Диагностика связей между операциями"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT op_number, prev_ops, next_ops FROM operations LIMIT 20")
    rows = cursor.fetchall()
    
    result = []
    for row in rows:
        result.append({
            "op_number": row[0],
            "prev_ops": json.loads(row[1]) if row[1] else [],
            "next_ops": json.loads(row[2]) if row[2] else []
        })
    
    cursor.execute("SELECT COUNT(*) FROM operations")
    total = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(*) FROM operations WHERE prev_ops != '[]' OR next_ops != '[]'")
    with_relations = cursor.fetchone()[0]
    
    conn.close()
    
    return {
        "total_operations": total,
        "operations_with_relations": with_relations,
        "sample": result
    }

# ================================================================
# ОПЕРАЦИИ - ОСНОВНЫЕ CRUD ЭНДПОИНТЫ (ПОСЛЕ СПЕЦИФИЧНЫХ)
# ================================================================

def _require_brigade_role(user: dict, brigade_id: Optional[int], *, allow_worker: bool = False):
    role = user.get("role")
    if role == "admin":
        return
    allowed_roles = {"brigadier"}
    if allow_worker:
        allowed_roles.add("worker")
    if role not in allowed_roles:
        raise HTTPException(status_code=403, detail="Недостаточно прав")
    own_brigade = user.get("brigade_id")
    if own_brigade is None or brigade_id is None or int(own_brigade) != int(brigade_id):
        raise HTTPException(status_code=403, detail="Нет доступа к этой бригаде")


@app.get("/operations")
async def get_operations(user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    if user.get("role") == "admin":
        cursor.execute("SELECT * FROM operations ORDER BY op_number")
    else:
        brigade_id = user.get("brigade_id")
        if brigade_id is None:
            conn.close()
            return []
        cursor.execute(
            "SELECT * FROM operations WHERE brigade_id = ? ORDER BY op_number",
            (int(brigade_id),),
        )
    rows = cursor.fetchall()
    conn.close()
    return [row_to_dict(row) for row in rows]


@app.get("/operations/all")
async def get_all_operations(user: dict = Depends(get_current_user)):
    return await get_operations(user)


@app.post("/operations/batch-status", dependencies=[Depends(require_admin)])
async def update_operations_batch_status(payload: dict):
    """Atomically update the status of an explicitly selected set of operations.

    The admin UI uses pending as the available/ready-to-schedule state.
    Requests are chunked to stay below SQLite's variable limit on older builds.
    """
    raw_ids = payload.get("ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        raise HTTPException(status_code=422, detail="Передайте непустой список IDs операций")
    if len(raw_ids) > 5000:
        raise HTTPException(status_code=422, detail="За один запрос можно изменить не более 5000 операций")

    operation_ids = []
    seen_ids = set()
    for value in raw_ids:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise HTTPException(status_code=422, detail="Каждый ID должен быть положительным целым числом")
        if value not in seen_ids:
            seen_ids.add(value)
            operation_ids.append(value)

    target_status = str(payload.get("status") or "").strip().lower()
    allowed_statuses = {"pending", "in_progress", "completed", "blocked"}
    if target_status not in allowed_statuses:
        raise HTTPException(status_code=422, detail="Недопустимый статус операции")

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        chunk_size = 500
        found_ids = set()

        for offset in range(0, len(operation_ids), chunk_size):
            chunk = operation_ids[offset:offset + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            rows = cursor.execute(
                f"SELECT id FROM operations WHERE id IN ({placeholders})",
                chunk,
            ).fetchall()
            found_ids.update(int(row["id"]) for row in rows)

        missing_ids = [item for item in operation_ids if item not in found_ids]
        if missing_ids:
            raise HTTPException(
                status_code=404,
                detail={
                    "message": "Некоторые операции не найдены; изменения не применены",
                    "missing_ids": missing_ids[:100],
                },
            )

        today = datetime.now().strftime("%Y-%m-%d")
        for offset in range(0, len(operation_ids), chunk_size):
            chunk = operation_ids[offset:offset + chunk_size]
            placeholders = ",".join("?" for _ in chunk)

            if target_status == "in_progress":
                cursor.execute(
                    f"""UPDATE operations
                        SET status = ?,
                            actual_start = COALESCE(actual_start, ?),
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id IN ({placeholders})""",
                    [target_status, today, *chunk],
                )
            elif target_status == "completed":
                cursor.execute(
                    f"""UPDATE operations
                        SET status = ?,
                            actual_start = COALESCE(actual_start, ?),
                            actual_end = COALESCE(actual_end, ?),
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id IN ({placeholders})""",
                    [target_status, today, today, *chunk],
                )
            else:
                cursor.execute(
                    f"""UPDATE operations
                        SET status = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE id IN ({placeholders})""",
                    [target_status, *chunk],
                )

        updated_by_id = {}
        for offset in range(0, len(operation_ids), chunk_size):
            chunk = operation_ids[offset:offset + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            rows = cursor.execute(
                f"SELECT * FROM operations WHERE id IN ({placeholders})",
                chunk,
            ).fetchall()
            updated_by_id.update({
                int(row["id"]): row_to_dict(row)
                for row in rows
            })

        conn.commit()
        updated_operations = [updated_by_id[item] for item in operation_ids]
        return {
            "success": True,
            "updated": len(updated_operations),
            "status": target_status,
            "operations": updated_operations,
        }
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


@app.get("/operations/{op_id}")
async def get_operation(op_id: int, user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM operations WHERE id = ?", (op_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Операция не найдена")
    if user.get("role") != "admin":
        _require_brigade_role(user, row["brigade_id"], allow_worker=True)
    return row_to_dict(row)


@app.post("/operations")
async def create_operation(op: OperationCreate, user: dict = Depends(get_current_user)):
    if user.get("role") != "admin":
        _require_brigade_role(user, op.brigade_id)

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        existing_operations = [
            dict(row) for row in cursor.execute(
                "SELECT id, op_number, prev_ops, next_ops FROM operations"
            ).fetchall()
        ]
        brigade_ids = {
            row[0] for row in cursor.execute("SELECT id FROM brigades").fetchall()
        }
        operation_data = op.dict()
        validate_operation_write(operation_data, existing_operations, brigade_ids)

        cursor.execute(
            """INSERT INTO operations
               (post, op_number, prev_ops, next_ops, name, drawing, labor_hours,
                people_count, duration, brigade_id, location, time_reserve,
                status, priority, start_date, end_date, shift_id, operation_type)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                op.post, op.op_number, json.dumps(op.prev_ops), json.dumps(op.next_ops),
                op.name, op.drawing, op.labor_hours, op.people_count, op.duration,
                op.brigade_id, op.location, op.time_reserve, op.status, op.priority,
                op.start_date, op.end_date, op.shift_id, op.operation_type,
            ),
        )
        op_id = cursor.lastrowid
        cursor.execute("SELECT * FROM operations WHERE id = ?", (op_id,))
        row = cursor.fetchone()
        conn.commit()
        return row_to_dict(row)
    except OperationWriteValidationError as exc:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=422, detail=exc.errors)
    except sqlite3.IntegrityError:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=409, detail="Операция конфликтует с существующими данными")
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()


@app.put("/operations/{op_id}")
async def update_operation(op_id: int, op: OperationUpdate, user: dict = Depends(get_current_user)):
    conn = get_db()
    result = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        existing_row = cursor.execute(
            "SELECT * FROM operations WHERE id = ?", (op_id,)
        ).fetchone()
        if not existing_row:
            raise HTTPException(status_code=404, detail="Операция не найдена")

        existing = dict(existing_row)
        prev_status = existing.get("status")
        had_actual_start = existing.get("actual_start") is not None
        had_actual_end = existing.get("actual_end") is not None
        current_brigade_id = existing.get("brigade_id")
        data = op.dict(exclude_unset=True)
        for dependency_field in ("prev_ops", "next_ops"):
            if dependency_field in data and data[dependency_field] is None:
                data[dependency_field] = []

        role = user.get("role")
        if role != "admin":
            _require_brigade_role(user, current_brigade_id, allow_worker=True)
            if role == "worker":
                if set(data) - {"status"}:
                    raise HTTPException(
                        status_code=403,
                        detail="Работник может изменять только статус своей операции",
                    )
                if data.get("status") not in {"in_progress", "completed"}:
                    raise HTTPException(status_code=403, detail="Недопустимый статус операции")
            elif role == "brigadier":
                allowed_brigadier_fields = {"post", "name", "duration", "status", "brigade_id"}
                if set(data) - allowed_brigadier_fields:
                    raise HTTPException(
                        status_code=403,
                        detail="Бригадир может менять только плановые поля операции",
                    )
                if "status" in data and data["status"] not in {"pending", "in_progress", "completed"}:
                    raise HTTPException(status_code=403, detail="Недопустимый статус операции")
                if "brigade_id" in data and (
                    data["brigade_id"] is None
                    or int(data["brigade_id"]) != int(user.get("brigade_id"))
                ):
                    raise HTTPException(
                        status_code=403,
                        detail="Нельзя переназначить операцию в другую бригаду",
                    )

        merged_operation = dict(existing)
        merged_operation.update(data)
        new_status = data.get("status", prev_status)
        validation_date = datetime.now().strftime("%Y-%m-%d")
        if data and new_status == "in_progress" and not had_actual_start and "actual_start" not in data:
            merged_operation["actual_start"] = validation_date
        if data and new_status == "completed" and not had_actual_end and "actual_end" not in data:
            merged_operation["actual_end"] = validation_date
            if not had_actual_start and "actual_start" not in data:
                merged_operation["actual_start"] = validation_date
        all_operations = [
            dict(row) for row in cursor.execute(
                "SELECT id, op_number, prev_ops, next_ops FROM operations"
            ).fetchall()
        ]
        brigade_ids = {
            row[0] for row in cursor.execute("SELECT id FROM brigades").fetchall()
        }
        validate_operation_write(
            merged_operation,
            all_operations,
            brigade_ids,
            exclude_operation_id=op_id,
            validate_post=("post" in data and data["post"] != existing.get("post")),
        )

        if data:
            updates = []
            params = []
            allowed_fields = {
                "post", "op_number", "prev_ops", "next_ops", "name", "drawing",
                "labor_hours", "people_count", "duration", "brigade_id", "location",
                "time_reserve", "status", "priority", "start_date", "end_date",
                "actual_start", "actual_end", "shift_id", "operation_type",
            }
            for field, value in data.items():
                if field not in allowed_fields:
                    continue
                updates.append(f"{field} = ?")
                params.append(
                    json.dumps(value) if field in {"prev_ops", "next_ops"} else value
                )

            new_status = data.get("status", prev_status)
            today = datetime.now().strftime("%Y-%m-%d")
            if new_status == "in_progress" and not had_actual_start and "actual_start" not in data:
                updates.append("actual_start = ?")
                params.append(today)
                merged_operation["actual_start"] = today
            if new_status == "completed" and not had_actual_end and "actual_end" not in data:
                updates.append("actual_end = ?")
                params.append(today)
                merged_operation["actual_end"] = today
                if not had_actual_start and "actual_start" not in data:
                    updates.append("actual_start = COALESCE(actual_start, ?)")
                    params.append(today)
                    merged_operation["actual_start"] = today

            updates.append("updated_at = CURRENT_TIMESTAMP")
            params.append(op_id)
            cursor.execute(
                f"UPDATE operations SET {', '.join(updates)} WHERE id = ?",
                params,
            )

        cursor.execute("SELECT * FROM operations WHERE id = ?", (op_id,))
        result = row_to_dict(cursor.fetchone())
        conn.commit()
    except OperationWriteValidationError as exc:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=422, detail=exc.errors)
    except sqlite3.IntegrityError:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=409, detail="Операция конфликтует с существующими данными")
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()

    # Online feedback в ML (не ломает PUT, если /ai недоступен)
    try:
        if str(result.get("status") or "").lower() in ("completed", "done", "finished"):
            payload = json.dumps(result, ensure_ascii=False, default=str).encode("utf-8")
            req = urllib.request.Request(
                "http://127.0.0.1:8000/ai/training/feedback",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                _ = resp.read()
    except Exception as e:
        print("[WARN] training feedback:", e)

    return result

@app.delete("/operations/{op_id}", dependencies=[Depends(require_admin)])
async def delete_operation(op_id: int):
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        target = cursor.execute(
            "SELECT id, op_number FROM operations WHERE id = ?", (op_id,)
        ).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="Операция не найдена")

        # operation_history and ai_training_data are linked with ON DELETE CASCADE.
        # Preserve these durable records by refusing to delete their parent operation.
        delete_blockers = get_operation_delete_blockers(conn, op_id)
        if delete_blockers:
            details = ", ".join(
                f"{table}: {count}" for table, count in sorted(delete_blockers.items())
            )
            raise HTTPException(
                status_code=409,
                detail=f"Операцию нельзя удалить: существуют связанные записи ({details})",
            )

        remaining = [
            dict(row) for row in cursor.execute(
                """SELECT id, op_number, prev_ops, next_ops
                   FROM operations WHERE id != ?""",
                (op_id,),
            ).fetchall()
        ]
        dependency_updates = remove_operation_dependencies(target["op_number"], remaining)
        for operation_id, prev_ops_json, next_ops_json in dependency_updates:
            cursor.execute(
                """UPDATE operations
                   SET prev_ops = ?, next_ops = ?, updated_at = CURRENT_TIMESTAMP
                   WHERE id = ?""",
                (prev_ops_json, next_ops_json, operation_id),
            )

        cursor.execute("DELETE FROM operations WHERE id = ?", (op_id,))
        conn.commit()
        return {
            "status": "deleted",
            "id": op_id,
            "op_number": target["op_number"],
            "dependencies_updated": len(dependency_updates),
        }
    except OperationWriteValidationError as exc:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=409, detail=exc.errors)
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()

# ================================================================
# БРИГАДЫ
# ================================================================

@app.get("/brigades")
async def get_brigades(user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    if user.get("role") == "admin":
        cursor.execute("SELECT * FROM brigades ORDER BY id")
    else:
        brigade_id = user.get("brigade_id")
        if brigade_id is None:
            conn.close()
            return []
        cursor.execute("SELECT * FROM brigades WHERE id = ? ORDER BY id", (brigade_id,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

@app.get("/brigades/with-operations", dependencies=[Depends(require_admin)])
async def get_brigades_with_operations():
    """Получить бригады с количеством операций"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT 
            b.id,
            b.name,
            b.current_load,
            b.max_capacity,
            b.efficiency_rating,
            b.importance,
            COUNT(o.id) as operations_count,
            SUM(CASE WHEN o.status = 'completed' THEN 1 ELSE 0 END) as completed_ops,
            SUM(CASE WHEN o.status = 'in_progress' THEN 1 ELSE 0 END) as active_ops,
            SUM(o.labor_hours) as total_labor_hours,
            SUM(o.duration) as total_duration
        FROM brigades b
        LEFT JOIN operations o ON b.id = o.brigade_id
        GROUP BY b.id
        ORDER BY b.name
    """)
    
    result = []
    for row in cursor.fetchall():
        result.append({
            "id": row[0],
            "name": row[1],
            "current_load": row[2] or 0,
            "max_capacity": row[3] or 10,
            "efficiency_rating": row[4] or 1.0,
            "importance": row[5] or 'medium',
            "operations_count": row[6] or 0,
            "completed_ops": row[7] or 0,
            "active_ops": row[8] or 0,
            "total_labor_hours": round(row[9], 2) if row[9] else 0,
            "total_duration": round(row[10], 2) if row[10] else 0
        })
    
    conn.close()
    return result

@app.get("/brigades/{brigade_id}")
async def get_brigade(brigade_id: int, user: dict = Depends(get_current_user)):
    _require_brigade_role(user, brigade_id, allow_worker=True)
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM brigades WHERE id = ?", (brigade_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Бригада не найдена")
    brigade = dict(row)
    cursor.execute("SELECT * FROM workers WHERE brigade_id = ?", (brigade_id,))
    brigade['workers'] = [row_to_dict(w) for w in cursor.fetchall()]
    conn.close()
    return brigade

@app.post("/brigades", dependencies=[Depends(require_admin)])
async def create_brigade(brigade: Dict):
    try:
        payload = validate_brigade_payload(brigade, creating=True)
    except BrigadeWriteValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO brigades
                (name, description, max_capacity, efficiency_rating, importance)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                payload["name"],
                payload["description"],
                payload["max_capacity"],
                payload["efficiency_rating"],
                payload["importance"],
            ),
        )
        brigade_id = cursor.lastrowid
        row = cursor.execute(
            "SELECT * FROM brigades WHERE id = ?", (brigade_id,)
        ).fetchone()
        conn.commit()
        return dict(row)
    except sqlite3.IntegrityError:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=409, detail="Бригада с таким названием уже существует")
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось создать бригаду")
    finally:
        conn.close()


@app.put("/brigades/{brigade_id}", dependencies=[Depends(require_admin)])
async def update_brigade(brigade_id: int, data: Dict):
    try:
        payload = validate_brigade_payload(data, creating=False)
    except BrigadeWriteValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        current = cursor.execute(
            "SELECT id FROM brigades WHERE id = ?", (brigade_id,)
        ).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Бригада не найдена")
        if "max_capacity" in payload:
            try:
                ensure_capacity_not_below_occupancy(cursor, brigade_id, payload["max_capacity"])
            except BrigadeCapacityError as exc:
                raise HTTPException(status_code=409, detail=str(exc))

        updates = [f"{field} = ?" for field in payload]
        params = list(payload.values())
        updates.append("updated_at = CURRENT_TIMESTAMP")
        params.append(brigade_id)
        cursor.execute(
            f"UPDATE brigades SET {', '.join(updates)} WHERE id = ?",
            params,
        )
        row = cursor.execute(
            "SELECT * FROM brigades WHERE id = ?", (brigade_id,)
        ).fetchone()
        conn.commit()
        return dict(row)
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except sqlite3.IntegrityError:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=409, detail="Бригада с таким названием уже существует")
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось обновить бригаду")
    finally:
        conn.close()

@app.delete("/brigades/{brigade_id}", dependencies=[Depends(require_admin)])
async def delete_brigade(brigade_id: int):
    """Delete only an unused brigade; never cascade-delete its operational records."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        brigade = cursor.execute(
            "SELECT id FROM brigades WHERE id = ?", (brigade_id,)
        ).fetchone()
        if not brigade:
            raise HTTPException(status_code=404, detail="Бригада не найдена")

        dependencies = {}
        for table in (
            "workers",
            "operations",
            "brigade_tasks",
            "brigade_schedule",
            "brigade_group_members",
        ):
            dependencies[table] = cursor.execute(
                f"SELECT COUNT(*) FROM {table} WHERE brigade_id = ?",
                (brigade_id,),
            ).fetchone()[0]

        active_dependencies = {name: count for name, count in dependencies.items() if count}
        if active_dependencies:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Нельзя удалить бригаду: сначала перенесите или удалите связанные записи",
                    "dependencies": active_dependencies,
                },
            )

        cursor.execute("DELETE FROM brigades WHERE id = ?", (brigade_id,))
        if cursor.rowcount != 1:
            raise HTTPException(status_code=404, detail="Бригада не найдена")
        conn.commit()
        return {"status": "deleted", "id": brigade_id}
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось удалить бригаду")
    finally:
        conn.close()

@app.get("/brigades/{brigade_id}/workers")
async def get_brigade_workers(brigade_id: int, user: dict = Depends(get_current_user)):
    _require_brigade_role(user, brigade_id, allow_worker=True)
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM workers WHERE brigade_id = ? ORDER BY is_brigadier DESC, name", (brigade_id,))
    rows = cursor.fetchall()
    conn.close()
    return [row_to_dict(row) for row in rows]

@app.post("/brigades/{brigade_id}/recalculate-load")
async def recalc_brigade_load_route(brigade_id: int, user: dict = Depends(get_current_user)):
    _require_brigade_role(user, brigade_id)
    """Пересчитать загрузку бригады"""
    return recalculate_brigade_load(brigade_id)

@app.get("/brigades/{brigade_id}/statistics")
async def get_brigade_statistics(brigade_id: int, user: dict = Depends(get_current_user)):
    _require_brigade_role(user, brigade_id, allow_worker=True)
    """Get brigade statistics"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT COUNT(*) FROM brigade_tasks WHERE brigade_id = ?", (brigade_id,))
    total_tasks = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(*) FROM brigade_tasks WHERE brigade_id = ? AND status = 'completed'", (brigade_id,))
    completed_tasks = cursor.fetchone()[0]
    
    cursor.execute("SELECT COUNT(*) FROM brigade_tasks WHERE brigade_id = ? AND status IN ('pending', 'in_progress')", (brigade_id,))
    active_tasks = cursor.fetchone()[0]
    
    cursor.execute("""
        SELECT COUNT(*) FROM brigade_tasks 
        WHERE brigade_id = ? AND status != 'completed' AND due_date < date('now')
    """, (brigade_id,))
    overdue_tasks = cursor.fetchone()[0]
    
    cursor.execute("""
        SELECT task_type, COUNT(*) FROM brigade_tasks 
        WHERE brigade_id = ? GROUP BY task_type
    """, (brigade_id,))
    tasks_by_type = {row[0]: row[1] for row in cursor.fetchall()}
    
    efficiency = round((completed_tasks / total_tasks) * 100) if total_tasks > 0 else 0
    
    conn.close()
    
    return {
        "total_tasks": total_tasks,
        "completed_tasks": completed_tasks,
        "active_tasks": active_tasks,
        "overdue_tasks": overdue_tasks,
        "tasks_by_type": tasks_by_type,
        "efficiency": efficiency
    }

# ================================================================
# ГРУППЫ БРИГАД
# ================================================================

@app.get("/brigade-groups", dependencies=[Depends(require_admin)])
async def get_brigade_groups():
    """Получить все группы бригад"""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT g.*, COUNT(m.brigade_id) as brigade_count
        FROM brigade_groups g
        LEFT JOIN brigade_group_members m ON g.id = m.group_id
        GROUP BY g.id
        ORDER BY g.name
    """)
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

@app.post("/brigade-groups", dependencies=[Depends(require_admin)])
async def create_brigade_group(data: Dict):
    """Create a brigade group after validating its public fields."""
    try:
        payload = validate_brigade_group_payload(data, creating=True)
    except BrigadeGroupWriteValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        duplicate = cursor.execute(
            "SELECT id FROM brigade_groups WHERE name = ? COLLATE NOCASE",
            (payload["name"],),
        ).fetchone()
        if duplicate:
            raise HTTPException(status_code=409, detail="Группа с таким названием уже существует")
        cursor.execute(
            "INSERT INTO brigade_groups (name, description) VALUES (?, ?)",
            (payload["name"], payload["description"]),
        )
        group_id = cursor.lastrowid
        row = cursor.execute("SELECT * FROM brigade_groups WHERE id = ?", (group_id,)).fetchone()
        conn.commit()
        return dict(row)
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except sqlite3.IntegrityError:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=409, detail="Нарушено ограничение целостности группы")
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось создать группу бригад")
    finally:
        conn.close()


@app.put("/brigade-groups/{group_id}", dependencies=[Depends(require_admin)])
async def update_brigade_group(group_id: int, data: Dict):
    """Update only supplied group fields."""
    try:
        payload = validate_brigade_group_payload(data, creating=False)
    except BrigadeGroupWriteValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        current = cursor.execute("SELECT id FROM brigade_groups WHERE id = ?", (group_id,)).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Группа бригад не найдена")
        if "name" in payload:
            duplicate = cursor.execute(
                "SELECT id FROM brigade_groups WHERE name = ? COLLATE NOCASE AND id != ?",
                (payload["name"], group_id),
            ).fetchone()
            if duplicate:
                raise HTTPException(status_code=409, detail="Группа с таким названием уже существует")

        assignments = [f"{field} = ?" for field in payload]
        cursor.execute(
            f"UPDATE brigade_groups SET {', '.join(assignments)} WHERE id = ?",
            list(payload.values()) + [group_id],
        )
        row = cursor.execute("SELECT * FROM brigade_groups WHERE id = ?", (group_id,)).fetchone()
        conn.commit()
        return dict(row)
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except sqlite3.IntegrityError:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=409, detail="Нарушено ограничение целостности группы")
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось обновить группу бригад")
    finally:
        conn.close()


@app.delete("/brigade-groups/{group_id}", dependencies=[Depends(require_admin)])
async def delete_brigade_group(group_id: int):
    """Delete a group and its memberships, never the brigades themselves."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        group = cursor.execute("SELECT id FROM brigade_groups WHERE id = ?", (group_id,)).fetchone()
        if not group:
            raise HTTPException(status_code=404, detail="Группа бригад не найдена")
        cursor.execute("DELETE FROM brigade_group_members WHERE group_id = ?", (group_id,))
        cursor.execute("DELETE FROM brigade_groups WHERE id = ?", (group_id,))
        conn.commit()
        return {"status": "deleted", "group_id": group_id}
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось удалить группу бригад")
    finally:
        conn.close()


@app.post("/brigade-groups/{group_id}/add-brigade", dependencies=[Depends(require_admin)])
async def add_brigade_to_group(group_id: int, brigade_id: int):
    """Add an existing brigade to an existing group exactly once."""
    if group_id <= 0 or brigade_id <= 0:
        raise HTTPException(status_code=422, detail="Идентификаторы должны быть положительными")
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        if not cursor.execute("SELECT id FROM brigade_groups WHERE id = ?", (group_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Группа бригад не найдена")
        if not cursor.execute("SELECT id FROM brigades WHERE id = ?", (brigade_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Бригада не найдена")
        if cursor.execute(
            "SELECT 1 FROM brigade_group_members WHERE group_id = ? AND brigade_id = ?",
            (group_id, brigade_id),
        ).fetchone():
            raise HTTPException(status_code=409, detail="Бригада уже входит в эту группу")
        cursor.execute(
            "INSERT INTO brigade_group_members (group_id, brigade_id) VALUES (?, ?)",
            (group_id, brigade_id),
        )
        conn.commit()
        return {"status": "added", "group_id": group_id, "brigade_id": brigade_id}
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except sqlite3.IntegrityError:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=409, detail="Не удалось создать связь группы и бригады")
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось добавить бригаду в группу")
    finally:
        conn.close()


@app.post("/brigade-groups/{group_id}/remove-brigade", dependencies=[Depends(require_admin)])
async def remove_brigade_from_group(group_id: int, brigade_id: int):
    """Remove only the membership relation; keep the brigade intact."""
    if group_id <= 0 or brigade_id <= 0:
        raise HTTPException(status_code=422, detail="Идентификаторы должны быть положительными")
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        if not cursor.execute("SELECT id FROM brigade_groups WHERE id = ?", (group_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Группа бригад не найдена")
        if not cursor.execute("SELECT id FROM brigades WHERE id = ?", (brigade_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Бригада не найдена")
        cursor.execute(
            "DELETE FROM brigade_group_members WHERE group_id = ? AND brigade_id = ?",
            (group_id, brigade_id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Бригада не состоит в этой группе")
        conn.commit()
        return {"status": "removed", "group_id": group_id, "brigade_id": brigade_id}
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось убрать бригаду из группы")
    finally:
        conn.close()


@app.get("/brigade-groups/{group_id}/brigades", dependencies=[Depends(require_admin)])
async def get_group_brigades(group_id: int):
    """Return brigades belonging to an existing group."""
    conn = get_db()
    try:
        cursor = conn.cursor()
        if not cursor.execute("SELECT id FROM brigade_groups WHERE id = ?", (group_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Группа бригад не найдена")
        rows = cursor.execute("""
            SELECT b.* FROM brigades b
            JOIN brigade_group_members m ON b.id = m.brigade_id
            WHERE m.group_id = ?
            ORDER BY b.name
        """, (group_id,)).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()

# РАБОЧИЕ
# ================================================================

@app.get("/workers")
async def get_workers(
    brigade_id: Optional[int] = None,
    user: dict = Depends(get_current_user),
):
    """Получить сотрудников в пределах доступной бригады."""
    try:
        conn = get_db()
        cursor = conn.cursor()

        role = user.get("role")
        own_brigade = user.get("brigade_id")
        if role == "admin":
            if brigade_id is not None:
                cursor.execute("SELECT * FROM workers WHERE brigade_id = ? ORDER BY name", (brigade_id,))
            else:
                cursor.execute("SELECT * FROM workers ORDER BY name")
        elif own_brigade is not None:
            if brigade_id is not None and int(brigade_id) != int(own_brigade):
                conn.close()
                raise HTTPException(status_code=403, detail="Нет доступа к сотрудникам другой бригады")
            cursor.execute("SELECT * FROM workers WHERE brigade_id = ? ORDER BY name", (own_brigade,))
        elif role == "worker":
            cursor.execute("SELECT * FROM workers WHERE id = ? ORDER BY name", (user.get("id"),))
        else:
            conn.close()
            return []
        
        rows = cursor.fetchall()
        conn.close()
        
        workers = []
        for row in rows:
            worker = dict(row)
            # /workers is also used by brigade/worker clients; credentials are never part of its payload.
            worker.pop("password", None)
            if worker.get('skills'):
                try:
                    worker['skills'] = json.loads(worker['skills'])
                except:
                    worker['skills'] = []
            worker['is_brigadier'] = bool(worker.get('is_brigadier', 0))
            workers.append(worker)
        
        return workers
    except HTTPException:
        raise
    except Exception as e:
        print(f"ERROR in /workers: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/workers/{worker_id}")
async def get_worker(worker_id: int, user: dict = Depends(get_current_user)):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, brigade_id FROM workers WHERE id = ?", (worker_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Рабочий не найден")
    if user.get("role") != "admin":
        if user.get("role") == "brigadier":
            if user.get("brigade_id") is None or int(row["brigade_id"] or -1) != int(user["brigade_id"]):
                conn.close()
                raise HTTPException(status_code=403, detail="Нет доступа к сотруднику другой бригады")
        elif int(user.get("id") or -1) != worker_id:
            conn.close()
            raise HTTPException(status_code=403, detail="Нет доступа к профилю другого сотрудника")
    cursor.execute("SELECT * FROM workers WHERE id = ?", (worker_id,))
    full_row = cursor.fetchone()
    conn.close()
    return row_to_dict(full_row)

@app.post("/workers", dependencies=[Depends(require_admin)])
async def create_worker(worker: WorkerCreate):
    """Create a worker after validating brigade membership and brigadier uniqueness."""
    if not worker.name.strip() or not worker.login.strip():
        raise HTTPException(status_code=422, detail="Имя и логин обязательны")
    if worker.is_brigadier and worker.brigade_id is None:
        raise HTTPException(status_code=422, detail="Бригадиру необходимо назначить бригаду")
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        if worker.brigade_id is not None:
            brigade = cursor.execute(
                "SELECT id FROM brigades WHERE id = ?", (worker.brigade_id,)
            ).fetchone()
            if not brigade:
                raise HTTPException(status_code=404, detail="Бригада не найдена")
            try:
                ensure_brigade_has_capacity(cursor, worker.brigade_id)
            except BrigadeCapacityError as exc:
                raise HTTPException(status_code=409, detail=str(exc))
        if worker.is_brigadier and worker.brigade_id is None:
            raise HTTPException(status_code=422, detail="Бригадиру необходимо назначить бригаду")

        if worker.is_brigadier:
            cursor.execute(
                "UPDATE workers SET is_brigadier = 0, updated_at = CURRENT_TIMESTAMP WHERE brigade_id = ?",
                (worker.brigade_id,),
            )
        cursor.execute("""
            INSERT INTO workers
            (name, position, role, brigade_id, skills, login, password, is_brigadier, phone, email, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'offline')
        """, (
            worker.name.strip(),
            worker.position or "Рабочий",
            "worker",
            worker.brigade_id,
            json.dumps(worker.skills or []),
            worker.login.strip(),
            hash_password(worker.password),
            1 if worker.is_brigadier else 0,
            worker.phone,
            worker.email,
        ))
        worker_id = cursor.lastrowid
        row = cursor.execute("SELECT * FROM workers WHERE id = ?", (worker_id,)).fetchone()
        conn.commit()
        return row_to_dict(row)
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except sqlite3.IntegrityError as exc:
        if conn.in_transaction:
            conn.rollback()
        if "UNIQUE constraint failed: workers.login" in str(exc):
            raise HTTPException(status_code=400, detail="Логин уже существует")
        raise HTTPException(status_code=400, detail="Нарушено ограничение целостности данных")
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось создать сотрудника")
    finally:
        conn.close()

@app.put("/workers/{worker_id}", dependencies=[Depends(require_admin)])
async def update_worker(worker_id: int, data: Dict):
    """Update worker fields with strict relationship and brigadier checks."""
    allowed_fields = {
        "name", "position", "brigade_id", "skills", "login",
        "password", "is_brigadier", "phone", "email", "status",
    }
    unknown_fields = set(data) - allowed_fields
    if unknown_fields:
        raise HTTPException(status_code=422, detail={"message": "Неизвестные поля", "fields": sorted(unknown_fields)})

    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        current = cursor.execute(
            "SELECT id, brigade_id, is_brigadier, role FROM workers WHERE id = ?",
            (worker_id,),
        ).fetchone()
        if not current:
            raise HTTPException(status_code=404, detail="Рабочий не найден")

        target_brigade_id = data.get("brigade_id", current["brigade_id"])
        target_is_brigadier = data.get("is_brigadier", bool(current["is_brigadier"]))
        if target_brigade_id is not None:
            if isinstance(target_brigade_id, bool) or not isinstance(target_brigade_id, int):
                raise HTTPException(status_code=422, detail="Некорректный идентификатор бригады")
            brigade = cursor.execute(
                "SELECT id FROM brigades WHERE id = ?", (target_brigade_id,)
            ).fetchone()
            if not brigade:
                raise HTTPException(status_code=404, detail="Бригада не найдена")
        if target_brigade_id != current["brigade_id"] and target_brigade_id is not None:
            try:
                ensure_brigade_has_capacity(
                    cursor, target_brigade_id, excluding_worker_id=worker_id
                )
            except BrigadeCapacityError as exc:
                raise HTTPException(status_code=409, detail=str(exc))
        if not isinstance(target_is_brigadier, bool):
            raise HTTPException(status_code=422, detail="Поле is_brigadier должно быть логическим")
        if target_is_brigadier and target_brigade_id is None:
            raise HTTPException(status_code=422, detail="Бригадиру необходимо назначить бригаду")
        if target_is_brigadier and current["role"] == "admin":
            raise HTTPException(status_code=422, detail="Нельзя назначить администратора бригадиром")

        updates = []
        params = []
        for field, value in data.items():
            if field == "name":
                if not isinstance(value, str) or not value.strip():
                    raise HTTPException(status_code=422, detail="Имя не может быть пустым")
                value = value.strip()
            elif field == "login":
                if not isinstance(value, str) or not value.strip() or len(value.strip()) > 128:
                    raise HTTPException(status_code=422, detail="Некорректный логин")
                value = value.strip()
            elif field == "password":
                if not isinstance(value, str) or len(value) < 8 or len(value) > 1024:
                    raise HTTPException(status_code=422, detail="Пароль должен содержать от 8 до 1024 символов")
                value = hash_password(value)
            elif field == "skills":
                if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
                    raise HTTPException(status_code=422, detail="Навыки должны быть списком непустых строк")
                value = json.dumps([item.strip() for item in value], ensure_ascii=False)
            elif field == "brigade_id":
                value = target_brigade_id
            elif field == "is_brigadier":
                value = 1 if target_is_brigadier else 0
            updates.append(f"{field} = ?")
            params.append(value)

        if target_is_brigadier:
            cursor.execute(
                "UPDATE workers SET is_brigadier = 0, updated_at = CURRENT_TIMESTAMP WHERE brigade_id = ? AND id != ?",
                (target_brigade_id, worker_id),
            )
        if updates:
            updates.append("updated_at = CURRENT_TIMESTAMP")
            params.append(worker_id)
            cursor.execute(f"UPDATE workers SET {', '.join(updates)} WHERE id = ?", params)

        row = cursor.execute("SELECT * FROM workers WHERE id = ?", (worker_id,)).fetchone()
        conn.commit()
        return row_to_dict(row)
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except sqlite3.IntegrityError as exc:
        if conn.in_transaction:
            conn.rollback()
        if "UNIQUE constraint failed: workers.login" in str(exc):
            raise HTTPException(status_code=400, detail="Логин уже существует")
        raise HTTPException(status_code=400, detail="Нарушено ограничение целостности данных")
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось обновить сотрудника")
    finally:
        conn.close()

@app.delete("/workers/{worker_id}", dependencies=[Depends(require_admin)])
async def delete_worker(worker_id: int):
    """Delete an existing worker; FK SET NULL preserves task and history records."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        exists = cursor.execute(
            "SELECT id FROM workers WHERE id = ?", (worker_id,)
        ).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Сотрудник не найден")
        cursor.execute("DELETE FROM workers WHERE id = ?", (worker_id,))
        if cursor.rowcount != 1:
            raise HTTPException(status_code=404, detail="Сотрудник не найден")
        conn.commit()
        revoke_user_sessions(worker_id)
        return {"status": "deleted", "id": worker_id}
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось удалить сотрудника")
    finally:
        conn.close()

@app.post("/workers/transfer", dependencies=[Depends(require_admin)])
async def transfer_worker(request: TransferWorkerRequest):
    """Перевод рабочего в другую бригаду с проверкой обеих записей."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        worker = cursor.execute(
            "SELECT id, brigade_id, is_brigadier FROM workers WHERE id = ?", (request.worker_id,)
        ).fetchone()
        if not worker:
            raise HTTPException(status_code=404, detail="Работник не найден")
        old_brigade_id = worker["brigade_id"]
        moving = request.new_brigade_id != old_brigade_id
        if request.new_brigade_id is not None and moving:
            brigade = cursor.execute(
                "SELECT id FROM brigades WHERE id = ?", (request.new_brigade_id,)
            ).fetchone()
            if not brigade:
                raise HTTPException(status_code=404, detail="Целевая бригада не найдена")
            try:
                ensure_brigade_has_capacity(
                    cursor, request.new_brigade_id, excluding_worker_id=request.worker_id
                )
            except BrigadeCapacityError as exc:
                raise HTTPException(status_code=409, detail=str(exc))
        if moving and worker["is_brigadier"] and request.new_brigade_id is not None:
            cursor.execute(
                "UPDATE workers SET is_brigadier = 0, updated_at = CURRENT_TIMESTAMP "
                "WHERE brigade_id = ? AND id != ?",
                (request.new_brigade_id, request.worker_id),
            )
        cursor.execute(
            "UPDATE workers SET brigade_id = ?, "
            "is_brigadier = CASE WHEN ? IS NULL THEN 0 ELSE is_brigadier END, "
            "updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (request.new_brigade_id, request.new_brigade_id, request.worker_id)
        )
        conn.commit()
        return {"status": "transferred", "worker_id": request.worker_id, "new_brigade_id": request.new_brigade_id}
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось перевести сотрудника")
    finally:
        conn.close()


@app.post("/workers/assign-brigadier", dependencies=[Depends(require_admin)])
async def assign_brigadier(request: AssignBrigadierRequest):
    """Назначить существующего сотрудника бригадиром выбранной бригады."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        brigade = cursor.execute(
            "SELECT id FROM brigades WHERE id = ?", (request.brigade_id,)
        ).fetchone()
        if not brigade:
            raise HTTPException(status_code=404, detail="Бригада не найдена")
        worker = cursor.execute(
            "SELECT id, role FROM workers WHERE id = ?", (request.worker_id,)
        ).fetchone()
        if not worker:
            raise HTTPException(status_code=404, detail="Работник не найден")
        if worker["role"] == "admin":
            raise HTTPException(status_code=422, detail="Нельзя назначить администратора бригадиром")
        current_worker = cursor.execute(
            "SELECT brigade_id FROM workers WHERE id = ?", (request.worker_id,)
        ).fetchone()
        if current_worker["brigade_id"] != request.brigade_id:
            try:
                ensure_brigade_has_capacity(
                    cursor, request.brigade_id, excluding_worker_id=request.worker_id
                )
            except BrigadeCapacityError as exc:
                raise HTTPException(status_code=409, detail=str(exc))

        # Both changes are atomic: a failed assignment cannot clear the current brigadier.
        cursor.execute(
            "UPDATE workers SET is_brigadier = 0, updated_at = CURRENT_TIMESTAMP WHERE brigade_id = ?",
            (request.brigade_id,)
        )
        cursor.execute(
            "UPDATE workers SET is_brigadier = 1, brigade_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (request.brigade_id, request.worker_id)
        )
        conn.commit()
        return {"status": "assigned", "worker_id": request.worker_id, "brigade_id": request.brigade_id}
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise HTTPException(status_code=500, detail="Не удалось назначить бригадира")
    finally:
        conn.close()

# ================================================================
# ЗАДАЧИ БРИГАД
# ================================================================

def _validate_worker_in_brigade(cursor, worker_id: Optional[int], brigade_id: int) -> None:
    """Reject assignments to workers outside the task's brigade."""
    if worker_id is None:
        return
    cursor.execute("SELECT brigade_id FROM workers WHERE id = ?", (worker_id,))
    worker = cursor.fetchone()
    if not worker:
        raise HTTPException(status_code=404, detail="Работник не найден")
    if worker["brigade_id"] is None or int(worker["brigade_id"]) != int(brigade_id):
        raise HTTPException(status_code=400, detail="Нельзя назначить задачу работнику другой бригады")


def _require_task_access(user: dict, brigade_id: int, assigned_worker_id: Optional[int] = None,
                         *, worker_may_update: bool = False) -> None:
    """Enforce brigade membership and, for workers, personal task assignment."""
    role = user.get("role")
    _require_brigade_role(user, brigade_id, allow_worker=worker_may_update)
    if role == "worker":
        if assigned_worker_id is None or int(assigned_worker_id) != int(user.get("id", -1)):
            raise HTTPException(status_code=403, detail="Задача не назначена этому работнику")


@app.get("/brigade-tasks")
async def get_brigade_tasks(brigade_id: Optional[int] = None, user: dict = Depends(get_current_user)):
    """Return all tasks for admins, own brigade tasks for brigadiers, assigned tasks for workers."""
    role = user.get("role")
    if role == "admin":
        return get_brigade_tasks_sync(brigade_id)
    own_brigade = user.get("brigade_id")
    if own_brigade is None:
        return []
    if brigade_id is not None and int(brigade_id) != int(own_brigade):
        raise HTTPException(status_code=403, detail="Нет доступа к этой бригаде")
    if role == "brigadier":
        return get_brigade_tasks_sync(int(own_brigade))
    if role != "worker":
        raise HTTPException(status_code=403, detail="Недостаточно прав")
    conn = get_db()
    try:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT t.*, w.name as worker_name
            FROM brigade_tasks t
            LEFT JOIN workers w ON t.assigned_worker_id = w.id
            WHERE t.brigade_id = ? AND t.assigned_worker_id = ?
            ORDER BY CASE t.priority
                WHEN 'critical' THEN 1 WHEN 'high' THEN 2
                WHEN 'medium' THEN 3 WHEN 'low' THEN 4 END,
                t.due_date ASC, t.created_at DESC
        """, (int(own_brigade), int(user["id"])))
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


@app.post("/brigade-tasks")
async def create_brigade_task(task: BrigadeTaskCreate, user: dict = Depends(get_current_user)):
    """Create a task for an admin or for the authenticated brigadier's own brigade."""
    role = user.get("role")
    if role == "admin":
        brigade_id = int(task.brigade_id)
    elif role == "brigadier":
        brigade_id = int(user.get("brigade_id") or 0)
        if not brigade_id or int(task.brigade_id) != brigade_id:
            raise HTTPException(status_code=403, detail="Можно создавать задачи только своей бригады")
    else:
        raise HTTPException(status_code=403, detail="Недостаточно прав")
    try:
        validate_task_payload(task.dict(), creating=True)
    except BrigadeTaskValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors)
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM brigades WHERE id = ?", (brigade_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Бригада не найдена")
        _validate_worker_in_brigade(cursor, task.assigned_worker_id, brigade_id)
        cursor.execute("""
            INSERT INTO brigade_tasks
            (brigade_id, title, description, priority, task_type, assigned_worker_id, due_date, estimated_hours, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            brigade_id, task.title, task.description or "", task.priority or "medium",
            task.task_type or "main", task.assigned_worker_id, task.due_date,
            task.estimated_hours or 0, user.get("id") if role != "admin" else None
        ))
        task_id = cursor.lastrowid
        conn.commit()
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
    recalculate_brigade_load(brigade_id)
    return {"id": task_id, **task.dict(), "brigade_id": brigade_id}


@app.put("/brigade-tasks/{task_id}")
async def update_brigade_task(task_id: int, task: BrigadeTaskUpdate,
                              user: dict = Depends(get_current_user)):
    """Update an own-brigade task; workers may update only their assigned task progress."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        cursor.execute(
            "SELECT brigade_id, assigned_worker_id FROM brigade_tasks WHERE id = ?", (task_id,)
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Task not found")
        brigade_id, assigned_worker_id = int(row[0]), row[1]
        role = user.get("role")
        _require_task_access(user, brigade_id, assigned_worker_id, worker_may_update=True)
        data = task.dict(exclude_unset=True)
        try:
            validate_task_payload(data, creating=False)
        except BrigadeTaskValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors)
        if role == "worker":
            allowed = {"status", "actual_hours"}
            if set(data) - allowed:
                raise HTTPException(status_code=403, detail="Работник может менять только статус и фактическое время")
            if "status" in data and data["status"] not in {"in_progress", "completed"}:
                raise HTTPException(status_code=400, detail="Недопустимый статус задачи")
        elif role == "brigadier":
            allowed = {"title", "description", "priority", "task_type", "status",
                       "assigned_worker_id", "due_date", "estimated_hours", "actual_hours"}
            if set(data) - allowed:
                raise HTTPException(status_code=403, detail="Недопустимые поля задачи")
        if "assigned_worker_id" in data:
            _validate_worker_in_brigade(cursor, data["assigned_worker_id"], brigade_id)
        if "status" in data and data["status"] not in {"pending", "in_progress", "completed"}:
            raise HTTPException(status_code=400, detail="Недопустимый статус задачи")
        if data:
            updates = [f"{field} = ?" for field in data]
            params = list(data.values())
            updates.append("updated_at = CURRENT_TIMESTAMP")
            params.append(task_id)
            cursor.execute(f"UPDATE brigade_tasks SET {', '.join(updates)} WHERE id = ?", params)
            if data.get("status") == "completed":
                cursor.execute(
                    "UPDATE brigade_tasks SET completed_at = CURRENT_TIMESTAMP WHERE id = ?", (task_id,)
                )
            conn.commit()
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
    recalculate_brigade_load(brigade_id)
    return {"status": "updated"}


@app.delete("/brigade-tasks/{task_id}")
async def delete_brigade_task(task_id: int, user: dict = Depends(get_current_user)):
    """Delete tasks only as admin or as the brigadier of the owning brigade."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        cursor.execute("SELECT brigade_id FROM brigade_tasks WHERE id = ?", (task_id,))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Task not found")
        brigade_id = int(row[0])
        if user.get("role") != "admin":
            _require_brigade_role(user, brigade_id)
        cursor.execute("DELETE FROM brigade_tasks WHERE id = ?", (task_id,))
        conn.commit()
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
    recalculate_brigade_load(brigade_id)
    return {"status": "deleted"}


@app.post("/brigade-tasks/{task_id}/assign")
async def assign_task_to_worker(task_id: int, worker_id: int,
                                user: dict = Depends(get_current_user)):
    """Assign a task only within the authenticated brigadier's brigade or as admin."""
    if isinstance(worker_id, bool) or worker_id <= 0:
        raise HTTPException(status_code=422, detail="ID работника должен быть положительным целым числом")
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        cursor.execute("SELECT brigade_id FROM brigade_tasks WHERE id = ?", (task_id,))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Task not found")
        brigade_id = int(row[0])
        if user.get("role") != "admin":
            _require_brigade_role(user, brigade_id)
        _validate_worker_in_brigade(cursor, worker_id, brigade_id)
        cursor.execute(
            "UPDATE brigade_tasks SET assigned_worker_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (worker_id, task_id)
        )
        conn.commit()
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
    recalculate_brigade_load(brigade_id)
    return {"status": "assigned", "worker_id": worker_id, "task_id": task_id}


# ================================================================
# РАСПИСАНИЕ БРИГАД
# ================================================================

@app.get("/brigade-schedule/{brigade_id}")
async def get_brigade_schedule(brigade_id: int, date: Optional[str] = None,
                               user: dict = Depends(get_current_user)):
    """Read schedule for admins, own brigade for brigadiers, assigned entries for workers."""
    role = user.get("role")
    if role == "admin":
        allowed_brigade = brigade_id
    else:
        _require_brigade_role(user, brigade_id, allow_worker=True)
        allowed_brigade = brigade_id
    conn = get_db()
    try:
        cursor = conn.cursor()
        sql = """
            SELECT s.*, w.name as worker_name
            FROM brigade_schedule s
            LEFT JOIN workers w ON s.assigned_worker_id = w.id
            WHERE s.brigade_id = ?
        """
        params: list = [allowed_brigade]
        if role == "worker":
            sql += " AND s.assigned_worker_id = ?"
            params.append(int(user["id"]))
        if date:
            sql += " AND s.scheduled_date = ?"
            params.append(date)
        sql += " ORDER BY s.scheduled_date DESC, s.priority_order ASC, s.created_at ASC"
        cursor.execute(sql, params)
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


@app.post("/brigade-schedule")
async def create_schedule_task(task: ScheduleTaskCreate, user: dict = Depends(get_current_user)):
    """Create schedule entries for admins or the brigadier's own brigade."""
    role = user.get("role")
    if role == "admin":
        brigade_id = int(task.brigade_id)
    elif role == "brigadier":
        brigade_id = int(user.get("brigade_id") or 0)
        if not brigade_id or int(task.brigade_id) != brigade_id:
            raise HTTPException(status_code=403, detail="Можно планировать только свою бригаду")
    else:
        raise HTTPException(status_code=403, detail="Недостаточно прав")
    priority_order = {"critical": 1, "high": 2, "medium": 3, "low": 4}
    try:
        validate_task_payload(task.dict(), creating=True, schedule=True)
    except BrigadeTaskValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors)
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM brigades WHERE id = ?", (brigade_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Бригада не найдена")
        _validate_worker_in_brigade(cursor, task.assigned_worker_id, brigade_id)
        priority = task.priority or "medium"
        if priority not in priority_order:
            raise HTTPException(status_code=400, detail="Недопустимый приоритет")
        cursor.execute("""
            INSERT INTO brigade_schedule
            (brigade_id, title, description, scheduled_date, due_date, priority, priority_order,
             assigned_worker_id, estimated_hours, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
        """, (
            brigade_id, task.title, task.description or "", task.scheduled_date, task.due_date,
            priority, priority_order[priority], task.assigned_worker_id, task.estimated_hours or 0
        ))
        task_id = cursor.lastrowid
        conn.commit()
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
    return {"id": task_id, **task.dict(), "brigade_id": brigade_id}


@app.put("/brigade-schedule/{task_id}")
async def update_schedule_task(task_id: int, task: ScheduleTaskUpdate,
                               user: dict = Depends(get_current_user)):
    """Update own-brigade schedule; workers may update assigned progress only."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        cursor.execute(
            "SELECT brigade_id, assigned_worker_id, scheduled_date FROM brigade_schedule WHERE id = ?", (task_id,)
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Schedule task not found")
        brigade_id, assigned_worker_id = int(row[0]), row[1]
        role = user.get("role")
        _require_task_access(user, brigade_id, assigned_worker_id, worker_may_update=True)
        data = task.dict(exclude_unset=True)
        validation_data = dict(data)
        validation_data["scheduled_date"] = row[2]
        try:
            validate_task_payload(validation_data, creating=False, schedule=True)
        except BrigadeTaskValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors)
        if role == "worker":
            allowed = {"status", "actual_hours"}
            if set(data) - allowed:
                raise HTTPException(status_code=403, detail="Работник может менять только статус и фактическое время")
            if "status" in data and data["status"] not in {"in_progress", "completed"}:
                raise HTTPException(status_code=400, detail="Недопустимый статус задачи")
        elif role == "brigadier":
            allowed = {"title", "description", "due_date", "priority", "assigned_worker_id",
                       "estimated_hours", "actual_hours", "status"}
            if set(data) - allowed:
                raise HTTPException(status_code=403, detail="Недопустимые поля расписания")
        if "assigned_worker_id" in data:
            _validate_worker_in_brigade(cursor, data["assigned_worker_id"], brigade_id)
        if "status" in data and data["status"] not in {"pending", "in_progress", "completed"}:
            raise HTTPException(status_code=400, detail="Недопустимый статус задачи")
        priority_order = {"critical": 1, "high": 2, "medium": 3, "low": 4}
        if "priority" in data:
            if data["priority"] not in priority_order:
                raise HTTPException(status_code=400, detail="Недопустимый приоритет")
            data["priority_order"] = priority_order[data["priority"]]
        if data:
            updates = [f"{field} = ?" for field in data]
            params = list(data.values())
            updates.append("updated_at = CURRENT_TIMESTAMP")
            params.append(task_id)
            cursor.execute(f"UPDATE brigade_schedule SET {', '.join(updates)} WHERE id = ?", params)
            if data.get("status") == "completed":
                cursor.execute(
                    "UPDATE brigade_schedule SET completed_at = CURRENT_TIMESTAMP WHERE id = ?", (task_id,)
                )
            conn.commit()
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
    return {"status": "updated"}


@app.delete("/brigade-schedule/{task_id}")
async def delete_schedule_task(task_id: int, user: dict = Depends(get_current_user)):
    """Delete schedule entries only as admin or owning brigadier."""
    conn = get_db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.cursor()
        cursor.execute("SELECT brigade_id FROM brigade_schedule WHERE id = ?", (task_id,))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Schedule task not found")
        brigade_id = int(row[0])
        if user.get("role") != "admin":
            _require_brigade_role(user, brigade_id)
        cursor.execute("DELETE FROM brigade_schedule WHERE id = ?", (task_id,))
        conn.commit()
    except HTTPException:
        if conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
    return {"status": "deleted"}


@app.put("/brigade-schedule/{task_id}/complete")
async def complete_schedule_task(task_id: int, user: dict = Depends(get_current_user)):
    """Complete an assigned schedule entry or an entry in the brigadier's own brigade."""
    conn = get_db()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT brigade_id, assigned_worker_id FROM brigade_schedule WHERE id = ?", (task_id,)
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Schedule task not found")
        brigade_id, assigned_worker_id = int(row[0]), row[1]
        _require_task_access(user, brigade_id, assigned_worker_id, worker_may_update=True)
        cursor.execute("""
            UPDATE brigade_schedule
            SET status = 'completed', completed_at = CURRENT_TIMESTAMP,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (task_id,))
        conn.commit()
    finally:
        conn.close()
    return {"status": "completed"}


# ================================================================
# CPM
# ================================================================

@app.post("/calculate-cpm" , dependencies=[Depends(require_admin)])
async def calculate_cpm_endpoint():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM operations")
    rows = cursor.fetchall()
    conn.close()
    operations = [row_to_dict(row) for row in rows]
    return calculate_cpm(operations)

# ================================================================
# СТАТИСТИКА
# ================================================================

@app.get("/statistics", dependencies=[Depends(require_admin)])
async def get_statistics():
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT COUNT(*) FROM operations")
    total = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM operations WHERE status = 'completed'")
    completed = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM operations WHERE status = 'in_progress'")
    in_progress = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM brigades")
    brigades = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM workers")
    workers = cursor.fetchone()[0]
    conn.close()
    
    return {
        "total_operations": total,
        "completed_operations": completed,
        "in_progress_operations": in_progress,
        "active_brigades": brigades,
        "total_workers": workers,
        "avg_efficiency": 87.5
    }

@app.get("/brigades/load-analysis", dependencies=[Depends(require_admin)])
async def get_brigade_load_analysis():
    """Анализ загрузки всех бригад"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM brigades")
    brigades = [dict(row) for row in cursor.fetchall()]
    
    cursor.execute("SELECT brigade_id, COUNT(*) as count FROM workers GROUP BY brigade_id")
    workers_count = {row[0]: row[1] for row in cursor.fetchall()}
    
    cursor.execute("""
        SELECT brigade_id, COUNT(*) as count 
        FROM brigade_tasks 
        WHERE status != 'completed' 
        GROUP BY brigade_id
    """)
    tasks_count = {row[0]: row[1] for row in cursor.fetchall()}
    
    conn.close()
    
    result = []
    for brigade in brigades:
        b_id = brigade['id']
        workers = workers_count.get(b_id, 0)
        tasks = tasks_count.get(b_id, 0)
        max_cap = brigade.get('max_capacity', 10)
        
        worker_load = (workers / max_cap * 100) if max_cap > 0 else 0
        task_load = (tasks / (workers * 3) * 100) if workers > 0 else 0
        
        result.append({
            "id": b_id,
            "name": brigade['name'],
            "workers": workers,
            "max_capacity": max_cap,
            "active_tasks": tasks,
            "worker_load_percent": round(worker_load, 1),
            "task_load_percent": round(min(task_load, 100), 1),
            "status": "overloaded" if worker_load > 80 or task_load > 80 else "normal" if worker_load > 20 else "underloaded",
            "efficiency": brigade.get('efficiency_rating', 1.0)
        })
    
    return result

# ================================================================
# AI ЭНДПОИНТЫ (ОБНОВЛЕННЫЕ)
# ================================================================

@app.post("/optimize", dependencies=[Depends(require_admin)])
@app.post("/optimize/legacy", dependencies=[Depends(require_admin)])
async def optimize():
    """
    Оптимизация производства путем перераспределения бригад между операциями
    """
    conn = get_db()
    cursor = conn.cursor()
    
    try:
        # Получаем все операции
        cursor.execute("SELECT * FROM operations")
        all_ops_rows = cursor.fetchall()
        all_ops = [row_to_dict(row) for row in all_ops_rows]
        
        # Получаем активные операции (не завершенные)
        cursor.execute("SELECT * FROM operations WHERE status != 'completed'")
        ops_rows = cursor.fetchall()
        ops = [row_to_dict(row) for row in ops_rows]
        
        # Получаем все бригады
        cursor.execute("SELECT * FROM brigades")
        brigades = [dict(row) for row in cursor.fetchall()]
        
        # Получаем рабочих
        cursor.execute("SELECT id, brigade_id, status FROM workers WHERE status != 'offline'")
        workers = [dict(row) for row in cursor.fetchall()]
        
        conn.close()
        
        if not ops:
            return {
                "status": "success",
                "message": "Нет активных операций для анализа",
                "recommendations": [],
                "ai_analysis": "Все операции завершены. Производство работает штатно.",
                "summary": {
                    "total_ops": 0,
                    "critical_path_length": 0,
                    "overloaded_brigades_count": 0,
                    "potential_time_saving": 0
                }
            }
        
        # Расчет CPM на основе ВСЕХ операций
        cpm_data = calculate_cpm(all_ops)
        critical_path = set(cpm_data.get("critical_path", []))
        project_duration = cpm_data.get("project_duration", 0)
        
        brigade_dict = {b['id']: b for b in brigades}
        
        # Текущая загрузка бригад (количество рабочих)
        brigade_worker_count = {}
        for w in workers:
            b_id = w.get('brigade_id')
            if b_id:
                brigade_worker_count[b_id] = brigade_worker_count.get(b_id, 0) + 1
        
        # Загрузка бригад по операциям
        brigade_operations = {}
        for op in ops:
            b_id = op.get('brigade_id')
            if b_id:
                if b_id not in brigade_operations:
                    brigade_operations[b_id] = []
                brigade_operations[b_id].append(op)
        
        # Расчет загрузки каждой бригады (в процентах)
        brigade_load = {}
        for b in brigades:
            b_id = b['id']
            workers_count = brigade_worker_count.get(b_id, 0)
            max_cap = b.get('max_capacity', 10)
            
            # Если нет рабочих, но есть операции - считаем загрузку по операциям
            if workers_count == 0 and b_id in brigade_operations:
                # Загрузка на основе количества операций
                ops_count = len(brigade_operations.get(b_id, []))
                load_percent = min(100, ops_count * 15)  # Каждая операция дает 15% загрузки
            else:
                load_percent = (workers_count / max_cap * 100) if max_cap > 0 else 0
            
            brigade_load[b_id] = {
                'workers': workers_count,
                'max_capacity': max_cap,
                'load_percent': round(min(load_percent, 100), 1),
                'operations_count': len(brigade_operations.get(b_id, [])),
                'critical_ops': sum(1 for op in brigade_operations.get(b_id, []) if op.get('op_number') in critical_path)
            }
        
        # Поиск перегруженных и недогруженных бригад (расширяем пороги)
        overloaded = []
        underloaded = []
        
        for b_id, data in brigade_load.items():
            # Перегружена: > 80% ИЛИ много операций на критическом пути
            is_overloaded = (
                data['load_percent'] > 80 or 
                data['critical_ops'] >= 2 or
                (data['operations_count'] > 5 and data['load_percent'] > 60)
            )
            
            # Недогружена: < 50% И есть свободные места
            is_underloaded = (
                data['load_percent'] < 50 and 
                data['workers'] < data['max_capacity'] and
                data['workers'] > 0
            )
            
            # Бригада без доступных работников не может принимать новые операции.
            if is_overloaded:
                overloaded.append({
                    'id': b_id,
                    'name': brigade_dict[b_id]['name'],
                    'load': data['load_percent'],
                    'workers': data['workers'],
                    'max_capacity': data['max_capacity'],
                    'operations_count': data['operations_count'],
                    'critical_ops': data['critical_ops']
                })
            elif is_underloaded:
                underloaded.append({
                    'id': b_id,
                    'name': brigade_dict[b_id]['name'],
                    'load': data['load_percent'],
                    'workers': data['workers'],
                    'max_capacity': data['max_capacity'],
                    'operations_count': data['operations_count']
                })
        
        # Сортируем
        overloaded.sort(key=lambda x: -x['load'])
        underloaded.sort(key=lambda x: x['load'])
        
        print(f"[DEBUG] Overloaded: {overloaded}")
        print(f"[DEBUG] Underloaded: {underloaded}")
        
        # Генерация рекомендаций по перераспределению бригад
        recommendations = []
        affected_ops = []
        
        # Если нет недогруженных бригад, но есть перегруженные - ищем бригады с наименьшей загрузкой
        if not underloaded and overloaded:
            # Берем все бригады, кроме перегруженных, сортируем по загрузке
            available = []
            for b_id, data in brigade_load.items():
                if (
                    b_id not in [o['id'] for o in overloaded]
                    and data['workers'] > 0
                    and data['workers'] < data['max_capacity']
                ):
                    available.append({
                        'id': b_id,
                        'name': brigade_dict[b_id]['name'],
                        'load': data['load_percent'],
                        'workers': data['workers'],
                        'max_capacity': data['max_capacity'],
                        'operations_count': data['operations_count']
                    })
            available.sort(key=lambda x: x['load'])
            underloaded = available[:2]  # Берем две самые свободные
        
        # Для каждой перегруженной бригады ищем недогруженную для передачи операций
        for over in overloaded:
            if not underloaded:
                break
                
            # Берем самую недогруженную бригаду
            under = underloaded[0]
            
            # Ищем операции в перегруженной бригаде, которые можно передать
            ops_to_move = []
            for op in brigade_operations.get(over['id'], []):
                op_num = op.get('op_number')
                # Не перемещаем операции на критическом пути
                if op_num not in critical_path:
                    # Не перемещаем операции со статусом 'completed' или 'blocked'
                    if op.get('status') not in ['completed', 'blocked']:
                        ops_to_move.append(op)
            
            # Берем до 3 операций для передачи
            ops_to_move = ops_to_move[:3]
            
            for op in ops_to_move:
                # Проверяем, что у бригады-приемника есть свободные места
                under_workers = brigade_worker_count.get(under['id'], 0)
                under_max = brigade_dict[under['id']].get('max_capacity', 10)
                
                # Передача разрешена только при наличии доступных работников и свободной штатной емкости.
                if under_workers > 0 and under_workers < under_max:
                    # Рассчитываем новую длительность с учетом эффективности бригады-приемника
                    current_duration = op.get('duration', 0)
                    labor_hours = op.get('labor_hours', 0)
                    people_count = op.get('people_count', 1)
                    
                    # Эффективность бригад
                    over_eff = brigade_dict.get(over['id'], {}).get('efficiency_rating', 1.0)
                    under_eff = brigade_dict.get(under['id'], {}).get('efficiency_rating', 1.0)
                    
                    # Новая длительность с учетом эффективности
                    if under_eff > 0 and over_eff > 0:
                        efficiency_ratio = over_eff / under_eff
                        new_duration = round(current_duration * efficiency_ratio, 2)
                    else:
                        new_duration = current_duration
                    
                    # Время сохранения
                    time_saved = round(current_duration - new_duration, 2)
                    
                    recommendations.append({
                        "type": "transfer_operation",
                        "operation_id": op.get('id'),
                        "op_number": op.get('op_number'),
                        "operation_name": op.get('name'),
                        "from_brigade_id": over['id'],
                        "from_brigade_name": over['name'],
                        "to_brigade_id": under['id'],
                        "to_brigade_name": under['name'],
                        "current_duration": current_duration,
                        "predicted_duration": new_duration,
                        "time_saved": time_saved,
                        "people_count": people_count,
                        "efficiency_gain": round((time_saved / current_duration * 100), 1) if current_duration > 0 else 0,
                        "priority": "HIGH" if op.get('op_number') in critical_path else "MEDIUM",
                        "reason": f"Бригада '{over['name']}' перегружена ({over['load']}%), бригада '{under['name']}' имеет свободные ресурсы ({under['load']}%)"
                    })
                    
                    affected_ops.append({
                        "op_number": op.get('op_number'),
                        "from_brigade": over['name'],
                        "to_brigade": under['name'],
                        "time_saved": time_saved
                    })
            
            # Если перегруженная бригада отдала операции, обновляем её нагрузку
            if len(ops_to_move) > 0:
                over['load'] = max(0, over['load'] - len(ops_to_move) * 10)
                if over['load'] < 80:
                    overloaded = [o for o in overloaded if o['id'] != over['id']]
        
        # Если нет рекомендаций по передаче операций, предлагаем другие варианты
        if not recommendations:
            # Проверяем, есть ли операции без бригад
            unassigned_ops = [op for op in ops if op.get('brigade_id') is None]
            
            if unassigned_ops:
                # Ищем бригады с свободными местами
                available_brigades = []
                for b_id, data in brigade_load.items():
                    if 0 < data['workers'] < data['max_capacity']:
                        available_brigades.append({
                            'id': b_id,
                            'name': brigade_dict[b_id]['name'],
                            'free_slots': data['max_capacity'] - data['workers'],
                            'load': data['load_percent']
                        })
                available_brigades.sort(key=lambda x: x['load'])
                
                for under in available_brigades[:3]:
                    if unassigned_ops:
                        op = unassigned_ops[0]
                        recommendations.append({
                            "type": "assign_operation",
                            "operation_id": op.get('id'),
                            "op_number": op.get('op_number'),
                            "operation_name": op.get('name'),
                            "to_brigade_id": under['id'],
                            "to_brigade_name": under['name'],
                            "current_duration": op.get('duration', 0),
                            "people_count": op.get('people_count', 1),
                            "priority": "HIGH" if op.get('op_number') in critical_path else "MEDIUM",
                            "reason": f"Операция не назначена на бригаду. Бригада '{under['name']}' имеет свободные ресурсы ({under['free_slots']} мест)"
                        })
                        unassigned_ops.pop(0)
            
            # Примечание: раньше здесь был запасной вариант "optimize_people",
            # предлагавший менять количество рабочих на операции. Это не входит
            # в допустимый вид оптимизации (перестановка бригад/операций с учётом
            # зависимостей), поэтому этот вариант убран. Если рекомендаций по
            # передаче операций между бригадами нет — значит текущее распределение
            # уже оптимально в рамках допустимых действий.
        
        # Формируем AI анализ
        ai_analysis = ""
        if recommendations:
            total_time_saved = sum(r.get('time_saved', 0) for r in recommendations if r.get('time_saved', 0) > 0)
            ai_analysis = f"Найдено {len(recommendations)} рекомендаций по оптимизации. "
            if total_time_saved > 0:
                ai_analysis += f"Потенциальная экономия времени: {total_time_saved:.2f} часов. "
            ai_analysis += "Рекомендуется перераспределить бригады для выравнивания нагрузки."
        else:
            ai_analysis = "Оптимизация не требуется. Текущее распределение бригад оптимально."
        
        return {
            "status": "success",
            "message": f"Проанализировано {len(ops)} активных операций",
            "critical_path_length": project_duration,
            "critical_path_operations": len(critical_path),
            "recommendations": recommendations[:10],
            "affected_operations": affected_ops,
            "brigade_load_analysis": brigade_load,
            "overloaded_brigades": overloaded,
            "underloaded_brigades": underloaded,
            "ai_analysis": ai_analysis,
            "summary": {
                "total_ops": len(ops),
                "critical_path_length": project_duration,
                "overloaded_brigades_count": len(overloaded),
                "underloaded_brigades_count": len(underloaded),
                "potential_time_saving": round(sum(r.get('time_saved', 0) for r in recommendations if r.get('time_saved', 0) > 0), 2),
                "recommendations_count": len(recommendations)
            }
        }
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Ошибка оптимизации: {str(e)}")
@app.post("/ai/chat", dependencies=[Depends(require_admin)])
async def ai_chat(request: ChatRequest):
    """Спросить ИИ о чем угодно"""
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT name, current_load FROM brigades")
        brigade_info = [f"{r['name']} (загрузка {r['current_load']}%)" for r in cursor.fetchall()]
        conn.close()
        
        full_prompt = f"""
        Контекст производства: {', '.join(brigade_info)}.
        Вопрос пользователя: {request.message}
        """
        
        response = await OllamaAssistant.get_recommendation(full_prompt)
        return {"reply": response}
    except Exception as e:
        return {"reply": f"Извините, AI временно недоступен. Ошибка: {str(e)}", "fallback": True}

@app.post("/predict", dependencies=[Depends(get_current_user)])
async def predict(data: Dict):
    labor = data.get("labor_hours", 0)
    people = data.get("people_count", 1)
    return {"predicted_duration": round(labor / people, 2) if people > 0 else 0}

@app.post("/train", dependencies=[Depends(require_admin)])
async def train():
    return {"status": "success", "samples_available": 10}


@app.post("/ai/sync-training-data", dependencies=[Depends(require_admin)])
async def sync_training_data():
    """Переносит operation_history в ai_training_data для ML-модели"""
    count = sync_operation_history_to_training()
    return {
        "status": "success",
        "synced_records": count,
        "message": f"Синхронизировано {count} записей для обучения"
    }

@app.post("/ai/scenarios/run-from-db", dependencies=[Depends(require_admin)])
async def run_scenario_from_db_endpoint(scenario: dict):
    """
    Запуск сценария на текущем плане из БД.
    Тело запроса: {"scenario": {"name": "...", "task_delays": {"T3": 6}, ...}}
    """
    from ai.scenario_simulator import ScenarioSimulator
    from ai_endpoints import BrigadeIn, ResourceIn, ScenarioRequest

    base_plan = build_ai_plan_from_db()
    sim = ScenarioSimulator()

    sc = scenario.get("scenario", {})
    scenario_dict = {
        "name": sc.get("name", "Сценарий из БД"),
        "description": sc.get("description"),
        "task_delays": sc.get("task_delays", {}),
        "disabled_brigades": sc.get("disabled_brigades", []),
        "duration_multipliers": sc.get("duration_multipliers", {}),
    }

    brigades = base_plan.get("brigades", [])

    result = sim.run_scenario(
        base_plan=base_plan,
        scenario=scenario_dict,
        brigades=brigades,
        resources=[]
    )

    # Опционально: красивый текст через Ollama
    try:
        delay = result.get("comparison", {}).get("delay_days", 0)
        prompt = (f"Производственный сценарий: {scenario_dict['name']}. "
                  f"Сдвиг срока: {delay} дней. Дай краткий вывод для руководителя.")
        ai_text = await OllamaAssistant.get_recommendation(prompt)
        result["ai_summary"] = ai_text
    except Exception:
        result["ai_summary"] = None

    return result
# ================================================================
# ИМПОРТ EXCEL
# ================================================================

@app.post("/import-excel", dependencies=[Depends(require_admin)])
async def import_excel(file: UploadFile = File(...)):
    """Import operations from a size- and format-validated CSV/Excel upload."""
    filename = file.filename or ""
    conn = None
    try:
        # Read at most one byte over the configured limit; never buffer an
        # unbounded upload into application memory.
        contents = await file.read(MAX_UPLOAD_BYTES + 1)
        try:
            extension = validate_upload_payload(filename, contents)
        except UploadValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

        if extension == '.csv':
            df = pd.read_csv(io.BytesIO(contents), encoding='utf-8')
        elif extension == '.xlsb':
            try:
                df = pd.read_excel(io.BytesIO(contents), engine='pyxlsb')
            except ImportError:
                raise HTTPException(
                    status_code=500,
                    detail="Не установлен компонент для чтения XLSB."
                )
        elif extension == '.xls':
            df = pd.read_excel(io.BytesIO(contents), engine='xlrd')
        else:
            df = pd.read_excel(io.BytesIO(contents), engine='openpyxl')

        if len(df) > MAX_IMPORT_ROWS:
            raise HTTPException(status_code=413, detail=f"В файле слишком много строк. Максимум: {MAX_IMPORT_ROWS}.")
        if len(df.columns) > MAX_IMPORT_COLUMNS:
            raise HTTPException(status_code=413, detail=f"В файле слишком много столбцов. Максимум: {MAX_IMPORT_COLUMNS}.")
        if df.empty or len(df.columns) == 0:
            raise HTTPException(status_code=422, detail="Файл не содержит данных для импорта.")

        print(f"[API] Read {len(df)} rows")
        print(f"[API] Columns: {list(df.columns)}")
        
        conn = get_db()
        cursor = conn.cursor()
        errors = []

        def parse_import_number(value, excel_row, field, default=0, integer=False, minimum=0):
            try:
                number = float(str(value).strip().replace(",", "."))
                if not np.isfinite(number) or number < minimum:
                    raise ValueError
                if integer and not number.is_integer():
                    raise ValueError
                return int(number) if integer else number
            except (TypeError, ValueError, OverflowError):
                errors.append(f"Row {excel_row}: некорректное значение поля '{field}'")
                return default

        def parse_import_references(value, excel_row, field):
            references = []
            for token in str(value).split(","):
                token = token.strip()
                if not token:
                    continue
                parsed = parse_import_number(
                    token, excel_row, field, default=None, integer=True, minimum=1
                )
                if parsed is not None:
                    references.append(parsed)
            return references

        temp_operations = []

        cursor.execute("SELECT id, name FROM brigades")
        brigade_map = {row['name'].lower(): row['id'] for row in cursor.fetchall()}
        
        for idx, row in df.iterrows():
            try:
                if all(pd.isna(row.iloc[i]) for i in range(min(len(row), 12))):
                    continue
                
                op_number = None
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'номер' in col_lower or 'операц' in col_lower or '№' in col_lower or 'op' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            op_number = parse_import_number(
                                val, idx + 2, "номер операции", default=None,
                                integer=True, minimum=1
                            )
                            break
                
                if op_number is None:
                    errors.append(f"Row {idx + 2}: Не найден корректный номер операции")
                    continue
                
                name = f"Операция {op_number}"
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'наименование' in col_lower or 'название' in col_lower or 'name' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            name = str(val).strip()
                            break
                
                labor_hours = 0
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'трудо' in col_lower or 'labor' in col_lower or 'часы' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            labor_hours = parse_import_number(
                                val, idx + 2, "трудоёмкость", default=0, minimum=0
                            )
                            break
                
                people_count = 1
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'человек' in col_lower or 'люди' in col_lower or 'people' in col_lower or 'кол-во' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            people_count = parse_import_number(
                                val, idx + 2, "количество работников", default=1,
                                integer=True, minimum=1
                            )
                            break
                
                duration = 0
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'длительн' in col_lower or 'duration' in col_lower or 'время' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            duration = parse_import_number(
                                val, idx + 2, "длительность", default=0, minimum=0
                            )
                            break
                
                if duration == 0 and labor_hours > 0 and people_count > 0:
                    duration = round(labor_hours / people_count, 2)
                
                prev_ops = []
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'предшеств' in col_lower or 'prev' in col_lower or 'перед' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            prev_str = str(val).strip()
                            if prev_str and prev_str != '0':
                                prev_ops = parse_import_references(
                                    prev_str, idx + 2, "предшественники"
                                )
                            break
                
                next_ops = []
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'послед' in col_lower or 'next' in col_lower or 'после' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            next_str = str(val).strip()
                            if next_str and next_str != '0':
                                next_ops = parse_import_references(
                                    next_str, idx + 2, "последователи"
                                )
                            break
                
                drawing = ""
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'черт' in col_lower or 'draw' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            drawing = str(val).strip()
                            break
                
                location = ""
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'место' in col_lower or 'location' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            location = str(val).strip()
                            break
                
                brigade_id = None
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'бригад' in col_lower or 'brigade' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            brigade_name = str(val).strip()
                            normalized_brigade = brigade_name.casefold()
                            brigade_id = brigade_map.get(normalized_brigade)

                            # Numeric values are treated as brigade IDs before fuzzy
                            # name matching, preventing "1" from matching "Бригада 10".
                            if brigade_id is None:
                                try:
                                    numeric_brigade = float(brigade_name.replace(",", "."))
                                    if numeric_brigade.is_integer():
                                        candidate_id = int(numeric_brigade)
                                        if candidate_id in brigade_map.values():
                                            brigade_id = candidate_id
                                except (TypeError, ValueError, OverflowError):
                                    pass

                            if brigade_id is None:
                                matches = [
                                    b_id for b_name, b_id in brigade_map.items()
                                    if normalized_brigade in b_name or b_name in normalized_brigade
                                ]
                                if len(matches) == 1:
                                    brigade_id = matches[0]
                                elif len(matches) > 1:
                                    errors.append(
                                        f"Row {idx + 2}: название бригады '{brigade_name}' неоднозначно"
                                    )

                            if brigade_id is None and not any(
                                f"Row {idx + 2}:" in error and "неоднозначно" in error
                                for error in errors
                            ):
                                errors.append(
                                    f"Row {idx + 2}: Бригада '{brigade_name}' не найдена"
                                )
                            break
                
                time_reserve = 0
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'резерв' in col_lower or 'reserve' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            time_reserve = parse_import_number(
                                val, idx + 2, "резерв времени", default=0, minimum=0
                            )
                            break
                
                post = None
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'пост' in col_lower:
                        val = row[col]
                        if pd.notna(val):
                            post = parse_import_number(
                                val, idx + 2, "производственный пост", default=None,
                                integer=True, minimum=1
                            )
                            break
                
                status = 'pending'
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'статус' in col_lower or 'status' in col_lower:
                        val = str(row[col]).lower() if pd.notna(row[col]) else ''
                        if 'заверш' in val or 'completed' in val or 'готов' in val:
                            status = 'completed'
                        elif 'работ' in val or 'progress' in val or 'выполн' in val:
                            status = 'in_progress'
                        elif 'блок' in val or 'blocked' in val:
                            status = 'blocked'
                        break
                
                priority = 'medium'
                for col in df.columns:
                    col_lower = str(col).lower()
                    if 'приоритет' in col_lower or 'priority' in col_lower:
                        val = str(row[col]).lower() if pd.notna(row[col]) else ''
                        if 'критич' in val or 'critical' in val:
                            priority = 'critical'
                        elif 'высок' in val or 'high' in val:
                            priority = 'high'
                        elif 'низк' in val or 'low' in val:
                            priority = 'low'
                        break
                
                temp_operations.append({
                    'post': post,
                    'op_number': op_number,
                    'prev_ops': prev_ops,
                    'next_ops': next_ops,
                    'name': name,
                    'drawing': drawing,
                    'labor_hours': labor_hours,
                    'people_count': people_count,
                    'duration': duration,
                    'brigade_id': brigade_id,
                    'location': location,
                    'time_reserve': time_reserve,
                    'status': status,
                    'priority': priority
                })
                
            except Exception as e:
                errors.append(f"Row {idx + 2}: не удалось обработать строку")
                logging.getLogger("nevz.api").warning(
                    "Operation import row %s failed: %s", idx + 2, e, exc_info=True
                )
        
        # Parsing finishes before the database write lock is acquired.
        if errors:
            raise HTTPException(
                status_code=422,
                detail="Импорт отменён: " + "; ".join(errors[:30]),
            )
        if not temp_operations:
            raise HTTPException(
                status_code=422,
                detail="Файл не содержит ни одной операции для импорта.",
            )

        # Refresh the dependency and brigade snapshots while holding the
        # SQLite write reservation, so validation and persistence see one state.
        conn.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT op_number, prev_ops, next_ops FROM operations")
        existing_operations = {
            int(row["op_number"]): {
                "prev_ops": row["prev_ops"] or "[]",
                "next_ops": row["next_ops"] or "[]",
            }
            for row in cursor.fetchall()
        }
        cursor.execute("SELECT id FROM brigades")
        valid_brigade_ids = {row["id"] for row in cursor.fetchall()}

        # Validate against the locked, current database snapshot before writing.
        try:
            validate_import_batch(
                temp_operations,
                existing_operations,
                valid_brigade_ids,
            )
        except OperationImportValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail="Импорт отменён: " + "; ".join(exc.errors),
            ) from None

        imported, updated = persist_operations_atomically(conn, temp_operations)

        print(f"[API] Import complete: +{imported} new, ~{updated} updated")
        
        return {
            "status": "success",
            "imported": imported,
            "updated": updated,
            "total": imported + updated,
            "errors": errors[:10] if errors else []
        }
        
    except HTTPException:
        if conn is not None and conn.in_transaction:
            conn.rollback()
        raise
    except Exception:
        if conn is not None and conn.in_transaction:
            conn.rollback()
        logging.getLogger("nevz.api").exception("Operation file import failed")
        raise HTTPException(
            status_code=500,
            detail="Не удалось обработать файл импорта. Проверьте формат и содержимое."
        ) from None
    finally:
        if conn is not None:
            conn.close()

# ================================================================
# ЭКСПОРТ
# ================================================================

@app.get("/export-operations", dependencies=[Depends(require_admin)])
async def export_operations(format: str = "xlsx"):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM operations ORDER BY op_number")
    rows = cursor.fetchall()
    conn.close()
    
    data = []
    for row in rows:
        op = row_to_dict(row)
        data.append({
            "ID": op.get("id"),
            "Пост": op.get("post", ""),
            "Номер операции": op.get("op_number"),
            "Предшествующие": ", ".join(map(str, op.get("prev_ops", []))),
            "Последующие": ", ".join(map(str, op.get("next_ops", []))),
            "Название": op.get("name"),
            "Чертёж": op.get("drawing", ""),
            "Трудоёмкость": op.get("labor_hours"),
            "Кол-во человек": op.get("people_count"),
            "Длительность": op.get("duration"),
            "Бригада": op.get("brigade_id", ""),
            "Место": op.get("location", ""),
            "Резерв": op.get("time_reserve"),
            "Статус": op.get("status"),
            "Приоритет": op.get("priority")
        })
    
    df = pd.DataFrame(data)
    filename = f"operations_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{format}"
    filepath = EXPORTS_DIR / filename
    
    if format == "xlsx":
        df.to_excel(filepath, index=False)
        return FileResponse(filepath, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=filename)
    elif format == "csv":
        df.to_csv(filepath, index=False, encoding='utf-8-sig')
        return FileResponse(filepath, media_type="text/csv", filename=filename)
    else:
        raise HTTPException(status_code=400, detail="Неподдерживаемый формат")

# ================================================================
# ИМПОРТ CSV ЧЕРЕЗ API
# ================================================================

@app.post("/import-csv", dependencies=[Depends(require_admin)])
async def import_csv_api():
    """Legacy full-database replacement import is disabled for data safety."""
    raise HTTPException(
        status_code=410,
        detail="Полная замена базы через устаревший CSV-импорт отключена. Используйте безопасный импорт операций."
    )


@app.post("/import-csv-direct", dependencies=[Depends(require_admin)])
async def import_csv_direct(file: UploadFile = File(...)):
    """Legacy full-database replacement upload is disabled for data safety."""
    raise HTTPException(
        status_code=410,
        detail="Полная замена базы через устаревший CSV-импорт отключена. Используйте безопасный импорт операций."
    )
# ================================================================
# ОПТИМИЗАЦИЯ ОПЕРАЦИИ
# ================================================================

@app.post("/operations/{op_number}/optimize" , dependencies=[Depends(require_admin)])
async def optimize_operation(op_number: int):
    """Получить рекомендации по оптимизации конкретной операции"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM operations WHERE op_number = ?", (op_number,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Операция не найдена")
    
    op = row_to_dict(row)
    
    cursor.execute("SELECT * FROM operations")
    all_rows = cursor.fetchall()
    conn.close()
    
    all_ops = [row_to_dict(r) for r in all_rows]
    cpm_data = calculate_cpm(all_ops)
    critical_path = cpm_data.get('critical_path', [])
    
    is_critical = op_number in critical_path
    
    recommendations = []
    
    current_people = op.get('people_count', 1)
    labor_hours = op.get('labor_hours', 0)
    current_duration = op.get('duration', 0)
    
    if current_people < 8 and labor_hours > 0:
        for new_people in range(current_people + 1, min(current_people + 4, 10)):
            new_duration = round(labor_hours / new_people, 2)
            time_saved = round(current_duration - new_duration, 2)
            if time_saved > 0:
                recommendations.append({
                    "type": "increase_people",
                    "current_people": current_people,
                    "recommended_people": new_people,
                    "current_duration": current_duration,
                    "predicted_duration": new_duration,
                    "time_saved": time_saved,
                    "efficiency_gain": round((time_saved / current_duration) * 100, 1) if current_duration > 0 else 0
                })
    
    next_ops = op.get('next_ops', [])
    if len(next_ops) > 1:
        recommendations.append({
            "type": "parallelize",
            "message": f"Операция имеет {len(next_ops)} последующих операций. Рассмотрите возможность параллельного выполнения.",
            "next_operations": next_ops
        })
    
    prev_ops = op.get('prev_ops', [])
    if len(prev_ops) > 1 and len(next_ops) > 1:
        recommendations.append({
            "type": "bottleneck",
            "message": "Операция является узким местом (много входов и выходов). Требуется особое внимание.",
            "incoming": len(prev_ops),
            "outgoing": len(next_ops)
        })
    
    return {
        "operation": {
            "op_number": op_number,
            "name": op['name'],
            "duration": current_duration,
            "people_count": current_people,
            "labor_hours": labor_hours,
            "is_critical": is_critical,
            "status": op.get('status', 'pending'),
            "brigade_id": op.get('brigade_id'),
            "time_reserve": op.get('time_reserve', 0)
        },
        "recommendations": recommendations,
        "cpm_context": {
            "project_duration": cpm_data.get('project_duration', 0),
            "critical_path_length": len(critical_path),
            "is_on_critical_path": is_critical
        }
    }

# ================================================================
# РАСПРЕДЕЛЕНИЕ ОПЕРАЦИЙ ПО БРИГАДАМ
# ================================================================

@app.get("/brigades/operations-distribution", dependencies=[Depends(require_admin)])
async def get_brigades_operations_distribution():
    """Получить распределение операций по бригадам"""
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("""
        SELECT 
            b.id as brigade_id,
            b.name as brigade_name,
            COUNT(o.id) as total_ops,
            SUM(CASE WHEN o.status = 'completed' THEN 1 ELSE 0 END) as completed_ops,
            SUM(CASE WHEN o.status = 'in_progress' THEN 1 ELSE 0 END) as in_progress_ops,
            SUM(o.labor_hours) as total_labor_hours,
            SUM(o.duration) as total_duration,
            AVG(o.people_count) as avg_people
        FROM brigades b
        LEFT JOIN operations o ON b.id = o.brigade_id
        GROUP BY b.id
        ORDER BY total_ops DESC
    """)
    
    rows = cursor.fetchall()
    conn.close()
    
    result = []
    for row in rows:
        result.append({
            "brigade_id": row[0],
            "brigade_name": row[1],
            "total_ops": row[2] or 0,
            "completed_ops": row[3] or 0,
            "in_progress_ops": row[4] or 0,
            "total_labor_hours": round(row[5], 2) if row[5] else 0,
            "total_duration": round(row[6], 2) if row[6] else 0,
            "avg_people": round(row[7], 1) if row[7] else 0,
            "completion_rate": round((row[3] / row[2] * 100), 1) if row[2] > 0 else 0
        })
    
    return result
# ================================================================
# ТЕСТОВЫЕ ДАННЫЕ
# ================================================================

@app.post("/seed-test-data", dependencies=[Depends(require_admin)])
async def seed_test_data():
    """Disabled: the legacy demo seeder destructively replaced operational data."""
    raise HTTPException(
        status_code=410,
        detail=(
            "Создание тестовых данных через API отключено: старый маршрут "
            "полностью удалял производственные данные. Используйте отдельную "
            "изолированную демонстрационную базу."
        ),
    )

# ========== NOTIFICATIONS / ADMIN REQUESTS ==========
from fastapi import Query
from pydantic import BaseModel
from typing import Optional
import sqlite3

# def ensure_messaging_tables():
#     conn = get_db()
#     try:
#         cur = conn.cursor()
#         cur.execute("""
#         CREATE TABLE IF NOT EXISTS notifications (
#             id INTEGER PRIMARY KEY AUTOINCREMENT,
#             created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
#             sender_role TEXT NOT NULL DEFAULT 'admin',
#             sender_id INTEGER,
#             sender_name TEXT,
#             target_type TEXT NOT NULL,
#             target_id INTEGER,
#             target_role TEXT,
#             title TEXT NOT NULL,
#             body TEXT NOT NULL,
#             kind TEXT DEFAULT 'info',
#             related_op_id INTEGER,
#             related_brigade_id INTEGER,
#             read_at TEXT,
#             payload TEXT
#         )
#         """)
#         cur.execute("""
#         CREATE TABLE IF NOT EXISTS admin_requests (
#             id INTEGER PRIMARY KEY AUTOINCREMENT,
#             created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
#             worker_id INTEGER NOT NULL,
#             worker_name TEXT,
#             brigade_id INTEGER,
#             template_key TEXT,
#             subject TEXT NOT NULL,
#             body TEXT NOT NULL,
#             status TEXT DEFAULT 'open',
#             admin_reply TEXT,
#             replied_at TEXT
#         )
#         """)
#         conn.commit()
#     finally:
#         conn.close()
# ===== CHAT + MESSAGING (дополнить ensure_messaging_tables) =====
from fastapi import Query
from pydantic import BaseModel
from typing import Optional

def ensure_messaging_tables():
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            sender_role TEXT NOT NULL DEFAULT 'admin',
            sender_id INTEGER,
            sender_name TEXT,
            target_type TEXT NOT NULL,
            target_id INTEGER,
            target_role TEXT,
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            kind TEXT DEFAULT 'info',
            related_op_id INTEGER,
            related_brigade_id INTEGER,
            read_at TEXT,
            payload TEXT
        )
        """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS admin_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            worker_id INTEGER NOT NULL,
            worker_name TEXT,
            brigade_id INTEGER,
            template_key TEXT,
            subject TEXT NOT NULL,
            body TEXT NOT NULL,
            status TEXT DEFAULT 'open',
            admin_reply TEXT,
            replied_at TEXT
        )
        """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS chat_threads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            subject TEXT NOT NULL DEFAULT '',
            peer_type TEXT NOT NULL,
            peer_id INTEGER NOT NULL,
            peer_name TEXT,
            brigade_id INTEGER,
            status TEXT DEFAULT 'open',
            last_preview TEXT,
            last_sender_role TEXT
        )
        """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
            sender_role TEXT NOT NULL,
            sender_id INTEGER,
            sender_name TEXT,
            body TEXT NOT NULL,
            template_key TEXT,
            is_read INTEGER DEFAULT 0
        )
        """)
        conn.commit()
    finally:
        conn.close()


class ChatStartBody(BaseModel):
    peer_type: str
    peer_id: int
    peer_name: Optional[str] = None
    brigade_id: Optional[int] = None
    subject: str = ""
    body: Optional[str] = ""
    sender_role: str = "admin"
    sender_id: Optional[int] = 0
    sender_name: str = "Администратор"
    template_key: Optional[str] = None










class NotifySendBody(BaseModel):
    target_type: str
    target_id: int
    target_role: Optional[str] = None
    title: str
    body: str
    kind: str = "info"
    related_op_id: Optional[int] = None
    related_brigade_id: Optional[int] = None
    sender_name: str = "Администратор"
    sender_id: Optional[int] = 0


class AdminRequestBody(BaseModel):
    worker_id: int
    worker_name: Optional[str] = None
    brigade_id: Optional[int] = None
    template_key: Optional[str] = None
    subject: str
    body: str


@app.on_event("startup")
async def _startup_messaging():
    try:
        ensure_messaging_tables()
    except Exception as e:
        print("[WARN] messaging tables:", e)


@app.post("/notifications/send", dependencies=[Depends(require_admin)])
async def notifications_send(body: NotifySendBody):
    ensure_messaging_tables()
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO notifications
               (sender_role, sender_id, sender_name, target_type, target_id, target_role,
                title, body, kind, related_op_id, related_brigade_id)
               VALUES ('admin',?,?,?,?,?,?,?,?,?,?)""",
            (
                0, "Администратор", body.target_type, body.target_id,
                body.target_role, body.title, body.body, body.kind,
                body.related_op_id,
                body.related_brigade_id or (body.target_id if body.target_type == "brigade" else None),
            ),
        )
        conn.commit()
        return {"success": True, "id": cur.lastrowid}
    finally:
        conn.close()


def _chat_thread_for_user(cur, thread_id: int, user: dict):
    cur.execute(
        "SELECT id, peer_type, peer_id, brigade_id FROM chat_threads WHERE id = ?",
        (thread_id,),
    )
    thread = cur.fetchone()
    if not thread:
        raise HTTPException(status_code=404, detail="thread not found")
    if user.get("role") == "admin":
        return thread

    user_id = int(user.get("id") or 0)
    brigade_id = user.get("brigade_id")
    allowed = (
        (thread["peer_type"] == "worker" and int(thread["peer_id"] or 0) == user_id)
        or (
            brigade_id is not None
            and thread["brigade_id"] is not None
            and int(thread["brigade_id"]) == int(brigade_id)
        )
    )
    if not allowed:
        cur.execute(
            "SELECT 1 FROM chat_messages WHERE thread_id = ? AND sender_id = ? LIMIT 1",
            (thread_id, user_id),
        )
        allowed = cur.fetchone() is not None
    if not allowed:
        raise HTTPException(status_code=403, detail="Нет доступа к диалогу")
    return thread


def _chat_sender(user: dict):
    return {
        "sender_role": user.get("role") or "worker",
        "sender_id": int(user.get("id") or 0),
        "sender_name": user.get("name") or user.get("full_name") or user.get("login") or "Пользователь",
    }


@app.get("/notifications/inbox")
async def notifications_inbox(
    worker_id: Optional[int] = None,
    brigade_id: Optional[int] = None,
    unread_only: bool = False,
    limit: int = Query(50, ge=1, le=100),
    user: dict = Depends(get_current_user),
):
    if user.get("role") == "admin":
        raise HTTPException(status_code=403, detail="Личный ящик доступен сотрудникам")
    wid = int(user.get("id") or 0)
    bid = user.get("brigade_id")
    ensure_messaging_tables()
    conn = get_db()
    try:
        cur = conn.cursor()
        sql = """
        SELECT * FROM notifications
        WHERE (target_type = 'worker' AND target_id = ?)
           OR (target_type = 'brigade' AND target_id = ?)
        """
        params = [wid, int(bid) if bid is not None else -1]
        if unread_only:
            sql += " AND read_at IS NULL"
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        cur.execute(sql, params)
        rows = [dict(r) for r in cur.fetchall()]
        return {"items": rows, "unread": sum(1 for r in rows if not r.get("read_at"))}
    finally:
        conn.close()


@app.post("/notifications/{nid}/read")
async def notifications_read(nid: int, user: dict = Depends(get_current_user)):
    if user.get("role") == "admin":
        raise HTTPException(status_code=403, detail="Личный ящик доступен сотрудникам")
    wid = int(user.get("id") or 0)
    bid = user.get("brigade_id")
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE notifications
            SET read_at = datetime('now','localtime')
            WHERE id = ? AND (
                (target_type = 'worker' AND target_id = ?)
                OR (target_type = 'brigade' AND target_id = ?)
            )
            """,
            (nid, wid, int(bid) if bid is not None else -1),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Уведомление не найдено")
        conn.commit()
        return {"success": True}
    finally:
        conn.close()


class ChatReplyBody(BaseModel):
    thread_id: int
    body: str = Field(..., min_length=1, max_length=10000)
    sender_role: Optional[str] = None
    sender_id: Optional[int] = None
    sender_name: Optional[str] = None
    template_key: Optional[str] = None


@app.get("/chat/threads")
async def chat_threads(
    role: Optional[str] = None,
    worker_id: Optional[int] = None,
    brigade_id: Optional[int] = None,
    limit: int = Query(100, ge=1, le=100),
    user: dict = Depends(get_current_user),
):
    ensure_messaging_tables()
    conn = get_db()
    try:
        cur = conn.cursor()
        if user.get("role") == "admin":
            cur.execute(
                "SELECT * FROM chat_threads ORDER BY updated_at DESC, id DESC LIMIT ?",
                (limit,),
            )
        else:
            wid = int(user.get("id") or 0)
            bid = user.get("brigade_id")
            cur.execute(
                """
                SELECT DISTINCT t.*
                FROM chat_threads t
                LEFT JOIN chat_messages m ON m.thread_id = t.id
                WHERE (t.peer_type = 'worker' AND t.peer_id = ?)
                   OR m.sender_id = ?
                   OR (? IS NOT NULL AND t.brigade_id = ?)
                ORDER BY t.updated_at DESC, t.id DESC
                LIMIT ?
                """,
                (wid, wid, bid, bid, limit),
            )
        rows = [dict(r) for r in cur.fetchall()]
        for row in rows:
            if user.get("role") == "admin":
                cur.execute(
                    "SELECT COUNT(*) AS c FROM chat_messages WHERE thread_id=? AND sender_role!='admin' AND is_read=0",
                    (row["id"],),
                )
            else:
                cur.execute(
                    "SELECT COUNT(*) AS c FROM chat_messages WHERE thread_id=? AND sender_role='admin' AND is_read=0",
                    (row["id"],),
                )
            row["unread"] = cur.fetchone()["c"]
        return {"items": rows}
    finally:
        conn.close()


@app.get("/chat/threads/{thread_id}/messages")
async def chat_messages(
    thread_id: int,
    limit: int = Query(200, ge=1, le=500),
    user: dict = Depends(get_current_user),
):
    ensure_messaging_tables()
    conn = get_db()
    try:
        cur = conn.cursor()
        _chat_thread_for_user(cur, thread_id, user)
        cur.execute(
            "SELECT * FROM chat_messages WHERE thread_id = ? ORDER BY id ASC LIMIT ?",
            (thread_id, limit),
        )
        return {"items": [dict(r) for r in cur.fetchall()]}
    finally:
        conn.close()


@app.post("/chat/start")
async def chat_start(body: ChatStartBody, user: dict = Depends(get_current_user)):
    ensure_messaging_tables()
    sender = _chat_sender(user)
    peer_type = body.peer_type
    peer_id = int(body.peer_id)
    brigade_id = body.brigade_id

    if user.get("role") != "admin":
        own_id = int(user.get("id") or 0)
        own_brigade = user.get("brigade_id")
        if peer_type == "worker":
            if peer_id != own_id:
                raise HTTPException(status_code=403, detail="Сотрудник может открыть только свой диалог с администратором")
            brigade_id = own_brigade
        elif peer_type == "brigade":
            if own_brigade is None or peer_id != int(own_brigade):
                raise HTTPException(status_code=403, detail="Нет доступа к выбранной бригаде")
            brigade_id = own_brigade
        else:
            raise HTTPException(status_code=422, detail="Недопустимый тип диалога")
    elif peer_type not in ("worker", "brigade"):
        raise HTTPException(status_code=422, detail="Недопустимый тип получателя")

    text = (body.body or "").strip()
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """SELECT id FROM chat_threads
               WHERE peer_type=? AND peer_id=? AND status='open'
               ORDER BY id DESC LIMIT 1""",
            (peer_type, peer_id),
        )
        row = cur.fetchone()
        if row:
            tid = row["id"]
        else:
            subject = (body.subject or text or body.peer_name or "Диалог")[:80]
            peer_name = body.peer_name if user.get("role") == "admin" else sender["sender_name"] + " → Администратор"
            cur.execute(
                """INSERT INTO chat_threads
                   (subject, peer_type, peer_id, peer_name, brigade_id, last_preview, last_sender_role)
                   VALUES (?,?,?,?,?,?,?)""",
                (
                    subject, peer_type, peer_id, peer_name, brigade_id,
                    text[:120] if text else "", sender["sender_role"] if text else None,
                ),
            )
            tid = cur.lastrowid

        if text:
            cur.execute(
                """INSERT INTO chat_messages
                   (thread_id, sender_role, sender_id, sender_name, body, template_key)
                   VALUES (?,?,?,?,?,?)""",
                (tid, sender["sender_role"], sender["sender_id"], sender["sender_name"], text, body.template_key),
            )
            cur.execute(
                """UPDATE chat_threads
                   SET last_preview=?, last_sender_role=?, updated_at=CURRENT_TIMESTAMP
                   WHERE id=?""",
                (text[:120], sender["sender_role"], tid),
            )
        conn.commit()
        return {"success": True, "thread_id": tid, "created_message": bool(text)}
    finally:
        conn.close()


@app.post("/chat/reply")
async def chat_reply(body: ChatReplyBody, user: dict = Depends(get_current_user)):
    ensure_messaging_tables()
    sender = _chat_sender(user)
    conn = get_db()
    try:
        cur = conn.cursor()
        _chat_thread_for_user(cur, body.thread_id, user)
        text = body.body.strip()
        if not text:
            raise HTTPException(status_code=422, detail="Сообщение не может быть пустым")
        cur.execute(
            """INSERT INTO chat_messages
               (thread_id, sender_role, sender_id, sender_name, body, template_key)
               VALUES (?,?,?,?,?,?)""",
            (body.thread_id, sender["sender_role"], sender["sender_id"], sender["sender_name"], text, body.template_key),
        )
        cur.execute(
            """UPDATE chat_threads SET updated_at=datetime('now','localtime'),
               last_preview=?, last_sender_role=? WHERE id=?""",
            (text[:120], sender["sender_role"], body.thread_id),
        )
        conn.commit()
        return {"success": True, "id": cur.lastrowid}
    finally:
        conn.close()


@app.post("/chat/threads/{thread_id}/read")
async def chat_mark_read(
    thread_id: int,
    role: Optional[str] = None,
    user: dict = Depends(get_current_user),
):
    conn = get_db()
    try:
        cur = conn.cursor()
        _chat_thread_for_user(cur, thread_id, user)
        if user.get("role") == "admin":
            cur.execute(
                "UPDATE chat_messages SET is_read=1 WHERE thread_id=? AND sender_role!='admin'",
                (thread_id,),
            )
        else:
            cur.execute(
                "UPDATE chat_messages SET is_read=1 WHERE thread_id=? AND sender_role='admin'",
                (thread_id,),
            )
        conn.commit()
        return {"success": True}
    finally:
        conn.close()


@app.delete("/chat/threads/{thread_id}")
async def chat_delete_thread(
    thread_id: int,
    role: Optional[str] = None,
    user_id: Optional[int] = None,
    user: dict = Depends(get_current_user),
):
    ensure_messaging_tables()
    conn = get_db()
    try:
        cur = conn.cursor()
        thread = _chat_thread_for_user(cur, thread_id, user)
        if user.get("role") != "admin" and not (
            thread["peer_type"] == "worker"
            and int(thread["peer_id"] or 0) == int(user.get("id") or 0)
        ):
            raise HTTPException(status_code=403, detail="Удалять этот диалог может только администратор")
        cur.execute("DELETE FROM chat_messages WHERE thread_id = ?", (thread_id,))
        cur.execute("DELETE FROM chat_threads WHERE id = ?", (thread_id,))
        conn.commit()
        return {"success": True, "deleted": thread_id}
    finally:
        conn.close()


@app.post("/admin-requests")
async def admin_requests_create(body: AdminRequestBody, user: dict = Depends(get_current_user)):
    if user.get("role") == "admin":
        raise HTTPException(status_code=403, detail="Заявка доступна сотрудникам")
    ensure_messaging_tables()
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO admin_requests
               (worker_id, worker_name, brigade_id, template_key, subject, body)
               VALUES (?,?,?,?,?,?)""",
            (
                int(user.get("id") or 0),
                user.get("name") or user.get("login") or "Сотрудник",
                user.get("brigade_id"),
                body.template_key,
                body.subject,
                body.body,
            ),
        )
        conn.commit()
        return {"success": True, "id": cur.lastrowid}
    finally:
        conn.close()


@app.get("/admin-requests", dependencies=[Depends(require_admin)])
async def admin_requests_list(status: str = "open", limit: int = 100):
    ensure_messaging_tables()
    conn = get_db()
    try:
        cur = conn.cursor()
        if status == "all":
            cur.execute("SELECT * FROM admin_requests ORDER BY id DESC LIMIT ?", (limit,))
        else:
            cur.execute(
                "SELECT * FROM admin_requests WHERE status = ? ORDER BY id DESC LIMIT ?",
                (status, limit),
            )
        return {"items": [dict(r) for r in cur.fetchall()]}
    finally:
        conn.close()
# ================================================================
# ЗАПУСК
# ================================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)