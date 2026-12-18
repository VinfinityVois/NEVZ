# 🏭 Manufacturing Optimizer

Интеллектуальная система оптимизации производства с использованием CPM/PERT и искусственного интеллекта.

## 🚀 Возможности

- 📊 Визуализация производственных процессов (сетевые графики)
- 🧠 AI-оптимизация распределения ресурсов и бригад
- 📈 Расчет критического пути (CPM) и резервов времени
- 👥 Разделение ролей (администратор / рабочий)
- 📁 Импорт/экспорт Excel файлов
- ⚡ Реалтайм обновления через WebSocket

## 🛠 Технологии

### Frontend
- Electron - десктопное приложение
- Cytoscape.js - визуализация графов
- Handsontable - Excel-подобные таблицы
- Anime.js - анимации

### Backend
- FastAPI - REST API
- scikit-learn - машинное обучение
- XGBoost / LightGBM - градиентный бустинг
- NetworkX - работа с графами
- OR-Tools - оптимизация
- SQLite - база данных

## 📦 Установка и запуск в режиме разработки (Windows)

Требуются Python 3.11/3.12 x64 и Node.js 20 LTS.

### 1. Установить Python-зависимости

```powershell
cd C:\MYDESK\code\NEVZ\EVA\manufacturing-optimizer\python-backend

py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
```

### 2. Установить Electron-зависимости

Откройте второе окно PowerShell:

```powershell
cd C:\MYDESK\code\NEVZ\EVA\manufacturing-optimizer\electron-app
npm ci
```

### 3. Запустить приложение

В том же окне, где активировано Python-окружение:

```powershell
npm start
```

Electron самостоятельно запускает Python API из `python-backend/api.py` и ожидает доступности сервера на `http://127.0.0.1:8000`. Поэтому активируйте `.venv` до запуска Electron: дочерний процесс унаследует PATH и использует Python из этого окружения.

Если API уже запущен на порту 8000, Electron подключится к существующему процессу. Не запускайте два экземпляра backend одновременно с разными базами.

### 4. Отдельный запуск backend для проверки API

Если нужно проверить только сервер:

```powershell
cd C:\MYDESK\code\NEVZ\EVA\manufacturing-optimizer\python-backend
.\.venv\Scripts\Activate.ps1
python api.py
```

Проверка: http://127.0.0.1:8000/health  
Документация API: http://127.0.0.1:8000/docs

### 5. Тесты backend

```powershell
cd C:\MYDESK\code\NEVZ\EVA\manufacturing-optimizer\python-backend
.\.venv\Scripts\Activate.ps1
python -m pytest -q tests
```

### 6. Сборка установщика

См. [BUILD_EXE.md](BUILD_EXE.md). Для сборки требуется подготовленный build kit и соответствующие файлы PyInstaller, описанные в этом документе.