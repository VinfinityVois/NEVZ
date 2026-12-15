# Изолированный демонстрационный контур NEVZ

## Что создается

Скрипт create_demo_database.py создает отдельный файл:

python-backend/data/demo/manufacturing_demo.db

Внутри находятся 6 бригад, 24 работника и 72 операции в шести технологических цепочках. Для 42 завершенных операций заполнены actual_start и actual_end, поэтому проверка качества данных ML может увидеть завершенные факты этого сценария.

Скрипт также создает отдельный production_calendar.json рядом с демобазой: трехсменный график с ночными сменами, субботний режим, праздничные исключения, окна обслуживания поста и бригады, а также две операции с поэтапным прерыванием. Все демонстрационные операции помечены в notes, а тип набора записан в demo_metadata как synthetic_demo. Это не производственная статистика и не должно использоваться для отчетности НЭВЗ.

## Создание или сброс демобазы

Из каталога python-backend:

```powershell
.\.venv\Scripts\python.exe scripts\create_demo_database.py
```

Повторный запуск без флага безопасно остановится, если файл уже существует. Для пересоздания удаляется только файл data\demo\manufacturing_demo.db:

```powershell
.\.venv\Scripts\python.exe scripts\create_demo_database.py --reset
```

Скрипт не вызывает init_db(), clear_database(), seed_database() и не открывает data\manufacturing.db.

## Запуск приложения на демоданных

В том же окне PowerShell, из которого запускается backend:

```powershell
$env:NEVZ_DB_PATH = (Resolve-Path ".\data\demo\manufacturing_demo.db").Path
.\.venv\Scripts\python.exe api.py
```

Затем запустите Electron обычным способом. Для возврата к рабочей базе остановите backend и выполните в его PowerShell:

```powershell
Remove-Item Env:NEVZ_DB_PATH
.\.venv\Scripts\python.exe api.py
```

**Важно:** переменная задается в том же окне PowerShell, где запускается backend. Не копируйте демобазу поверх рабочей и не меняйте manufacturing.db.

## Проверка AI/ML

1. Откройте панель AI и обновите качество обучающих данных.
2. Убедитесь, что в источнике указан путь data\demo\manufacturing_demo.db, а число завершенных операций с actual_end не меньше 20.
3. Запустите синхронизацию/обучение из интерфейса.
4. Статус обученной модели проверяйте отдельно от доступности AI Engine. Само наличие 42 синтетических фактов не означает, что модель уже обучена. Календарная конфигурация также изолирована в data\demo\production_calendar.json и не меняет календарь рабочей базы.

При ошибке ML сначала проверьте, что backend запущен с NEVZ_DB_PATH и что зависимости ML установлены в используемом .venv.
