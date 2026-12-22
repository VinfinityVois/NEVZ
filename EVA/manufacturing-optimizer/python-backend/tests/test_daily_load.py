"""
pytest tests/test_daily_load.py -v
Требует: uvicorn на 127.0.0.1:8000 + залитый сценарий дня.
"""
import os
import requests
import pytest
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from scenarios.daily_load import build_day_profile, generate_operations_for_day

BASE = os.getenv("API_BASE", "http://127.0.0.1:8000")
BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module", autouse=True)
def ensure_api_server():
    """
    Поднимает локальный FastAPI для HTTP-интеграционных тестов, если он ещё
    не запущен. Уже работающий сервер (в том числе из CI) повторно не запускает
    и не останавливает. Рабочая БД не пересоздаётся и не очищается.
    """
    try:
        response = requests.get(f"{BASE}/health", timeout=2)
        response.raise_for_status()
        yield
        return
    except requests.exceptions.ConnectionError:
        pass
    except requests.exceptions.RequestException as exc:
        pytest.fail(f"FastAPI отвечает некорректно на {BASE}/health: {exc}")

    parsed = urlparse(BASE)
    if parsed.hostname not in {"127.0.0.1", "localhost", "::1"} or parsed.port not in (None, 8000):
        pytest.fail(
            f"API недоступен по {BASE}. Автозапуск поддерживается только для "
            "локального API на порту 8000; запустите внешний API вручную."
        )

    log_file = tempfile.TemporaryFile(mode="w+b")
    process = subprocess.Popen(
        [sys.executable, "api.py"],
        cwd=str(BACKEND_DIR),
        env=os.environ.copy(),
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.monotonic() + 60
        last_error = "сервер ещё запускается"
        while time.monotonic() < deadline:
            if process.poll() is not None:
                break
            try:
                response = requests.get(f"{BASE}/health", timeout=2)
                response.raise_for_status()
                yield
                return
            except requests.exceptions.RequestException as exc:
                last_error = str(exc)
                time.sleep(1)

        log_file.seek(0)
        server_log = log_file.read().decode("utf-8", errors="replace")[-12000:]
        pytest.fail(
            "Не удалось запустить FastAPI для test_daily_load.py. "
            f"Последняя ошибка: {last_error}\nЛог backend:\n{server_log}"
        )
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        log_file.close()


@pytest.fixture(scope="module")
def admin_headers():
    """
    Авторизует интеграционные HTTP-тесты отдельной тестовой учётной записью.
    Пароль передаётся только через окружение и не хранится в репозитории.
    """
    password = os.getenv("NEVZ_TEST_ADMIN_PASSWORD")
    if not password:
        pytest.fail(
            "Для HTTP-интеграционных тестов задайте NEVZ_TEST_ADMIN_PASSWORD "
            "в окружении процесса pytest."
        )

    response = requests.post(
        f"{BASE}/auth/login",
        json={"login": "admin", "password": password},
        timeout=30,
    )
    assert response.status_code == 200, (
        "Не удалось авторизовать тестового администратора: "
        f"{response.status_code}: {response.text[:500]}"
    )
    token = response.json().get("token")
    assert token, "API не вернул Bearer-токен после успешной авторизации."
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def day_ops():
    profile = build_day_profile(date.today())
    return generate_operations_for_day(profile), profile


def test_no_orphan_dependencies(day_ops):
    ops, _ = day_ops
    nums = {o["op_number"] for o in ops}
    orphans = []
    for o in ops:
        for n in o["next_ops"]:
            if n not in nums:
                orphans.append((o["op_number"], n))
        for p in o["prev_ops"]:
            if p not in nums:
                orphans.append((p, o["op_number"]))
    assert orphans == [], f"битые связи: {orphans[:10]}"


def test_api_operations_count(admin_headers):
    r = requests.get(f"{BASE}/operations", headers=admin_headers, timeout=30)
    assert r.status_code == 200
    ops = r.json()
    assert len(ops) >= 20


def test_cpm_returns_path(admin_headers):
    r = requests.post(
        f"{BASE}/calculate-cpm", json={}, headers=admin_headers, timeout=60
    )
    assert r.status_code == 200
    data = r.json()
    path = data.get("critical_path") or data.get("criticalPath") or []
    assert len(path) >= 1


def test_ai_optimize_smoke(admin_headers):
    """
    Контракт /ai/build-plan (см. api/ai_endpoints.py::BuildPlanRequest):
    ожидает {"tasks": [...], "brigades": [...]}, а не "operations" —
    прежняя версия теста слала неправильный ключ и всегда получала 422
    ещё до того, как AI-движок вообще успевал что-то посчитать.

    duration_days обязателен и должен быть > 0 (Field(..., gt=0)).
    Колонка operations.duration в БД хранится в ЧАСАХ (тот же расчёт,
    что и в electron-app/renderer/js/admin/ai-panel.js), поэтому делим
    на 8 при конвертации — если оставить как есть, задачи с duration=8
    превратятся в "8 дней" вместо "1 дня" и план разъедет по срокам.
    """
    operations_response = requests.get(
        f"{BASE}/operations", headers=admin_headers, timeout=30
    )
    assert operations_response.status_code == 200, (
        f"Не удалось получить операции: "
        f"{operations_response.status_code}: {operations_response.text[:500]}"
    )
    ops = operations_response.json()
    assert isinstance(ops, list), (
        f"/operations должен вернуть список, получено: {type(ops).__name__}"
    )
    assert ops, "нет операций — сначала примени сценарий дня (apply_daily_scenario.py)"

    def to_duration_days(op):
        hours = op.get("duration") or (
            (op.get("labor_hours") or 0) / max(op.get("people_count") or 1, 1)
        )
        return max(0.1, round((hours or 8) / 8.0, 2))

    tasks = [
        {
            "id": str(op["op_number"]),
            "name": op.get("name") or f"#{op['op_number']}",
            "duration_days": to_duration_days(op),
            "dependencies": [str(p) for p in (op.get("prev_ops") or [])],
            "priority": 1,
            "required_skills": [],
            "brigade_id": str(op["brigade_id"]) if op.get("brigade_id") else None,
        }
        for op in ops[:80]
        if op.get("op_number") is not None
    ]
    brigade_ids = {t["brigade_id"] for t in tasks if t["brigade_id"]}
    brigades = [
        {"id": bid, "name": f"Бригада {bid}", "skills": [], "capacity": 12.0}
        for bid in brigade_ids
    ] or [{"id": "b1", "name": "Бригада 1", "skills": [], "capacity": 12.0}]

    r = requests.post(
        f"{BASE}/ai/build-plan",
        json={"tasks": tasks, "brigades": brigades, "horizon": "month"},
        headers=admin_headers,
        timeout=120,
    )
    assert r.status_code == 200, f"{r.status_code}: {r.text[:500]}"
    body = r.json()
    assert body.get("success") is True
    assert "plan" in body


def test_status_mix_realistic(day_ops):
    ops, profile = day_ops
    completed = sum(1 for o in ops if o["status"] == "completed")
    ratio = completed / max(len(ops), 1)
    assert 0.15 <= ratio <= 0.70  # не «всё done» и не «ничего»