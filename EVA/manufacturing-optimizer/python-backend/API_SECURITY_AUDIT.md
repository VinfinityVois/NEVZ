# API security audit

## 1. Unexpected server errors

The global `Exception` handler returns HTTP 500 with a generic message:
`Внутренняя ошибка сервера`.

Diagnostic information is written to the `nevz.api` server logger with the exception traceback. Internal exception text must not be returned to API clients.

Expected `HTTPException` responses continue to use FastAPI's standard handling and retain their intended status codes and public messages.

## 2. Legacy CSV replacement endpoints

The following administrator-only endpoints are retained for compatibility but return HTTP 410:

- `POST /import-csv`
- `POST /import-csv-direct`

Reason: both previously called `db_unified.import_from_csv()`. That function deleted rows from `operation_history`, `brigade_tasks`, `brigade_schedule`, `brigade_group_members`, `brigade_groups`, `operations`, `workers`, and `brigades` before rebuilding a subset of the data from a CSV file. The direct-upload route also overwrote the backend's `data.csv`.

The old import was a full database replacement, not a merge. It did not provide a preview, a transactional rollback strategy for all failure paths, or a verified backup/restore workflow. It could also replace actual worker and brigade records with generated placeholder records.

These routes are disabled until a separately designed replacement workflow provides:
- explicit import mode (merge or full replacement);
- preview and validation before writing;
- a verified backup and restore path;
- one transaction for the complete replacement;
- clear handling of rejected rows and referential integrity;
- explicit administrator confirmation for destructive replacement.

## 3. Supported operations import

`POST /import-excel` remains the current operations-import endpoint and is protected by `require_admin`. It inserts or updates operation records; it is not the legacy whole-database CSV replacement flow.

Server-side upload size, file-format, archive-expansion, and row/column limits remain a separate hardening task. Client-side checks are not a security boundary.

## 4. Regression tests

Run from `python-backend`:

```powershell
python -m unittest discover -s tests -v
```

New static regression checks:
- `test_error_handling_security.py` — unexpected exception details are not returned to clients;
- `test_csv_import_safety.py` — legacy destructive CSV routes remain disabled and the operations import remains admin-only.

These tests inspect source-level safeguards; they do not replace runtime integration tests against a disposable test database.
