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

`POST /import-excel` remains the current operations-import endpoint and is protected by `require_admin`. It inserts or updates operation records; it is not the legacy whole-database CSV replacement flow. The handler parses and validates the complete file before the first database write. A rejected file does not partially import its valid rows.

Server-side upload size, file-format, archive-expansion, and row/column limits are enforced by the handler and `upload_security.py`; client-side checks are not a security boundary.

## 4. Regression tests

Run from `python-backend`:

```powershell
python -m unittest discover -s tests -v
```

New static regression checks:
- `test_error_handling_security.py` — unexpected exception details are not returned to clients;
- `test_csv_import_safety.py` — legacy destructive CSV routes remain disabled and the operations import remains admin-only.

These tests inspect source-level safeguards; they do not replace runtime integration tests against a disposable test database.

## 5. Server-side validation of operations uploads

`POST /import-excel` now applies backend-side controls before parsing:

- Maximum uploaded payload: 10 MiB. The handler reads at most 10 MiB + 1 byte to detect overflow without buffering an unbounded request body.
- Allowed extensions: CSV, XLS, XLSX, XLSM, XLSB.
- The extension is checked against the file signature/structure; the client-provided MIME type is not trusted.
- CSV must be UTF-8 (UTF-8 BOM is accepted for validation) and cannot contain NUL bytes.
- XLS must begin with the OLE Compound File signature.
- XLSX/XLSM/XLSB ZIP containers are checked for a valid workbook entry, entry count, encryption, aggregate uncompressed size, and excessive compression ratio.
- Parsed tables are limited to 50,000 data rows and 100 columns.
- Expected validation errors retain their HTTP status. Unexpected parser/database errors are logged server-side and return a generic message.

Configured limits in `upload_security.py`:
- 10 MiB uploaded file;
- 50,000 rows;
- 100 columns;
- 1,000 ZIP entries;
- 100 MiB aggregate uncompressed ZIP content;
- maximum ZIP compression ratio 100:1.

The client-side 10 MiB check remains useful for user experience but is not treated as a security control.

Regression coverage is in `tests/test_upload_security.py`. These tests validate the helper and statically verify handler limits; runtime integration testing should still be performed against a disposable test database and representative XLS/XLSX/XLSM/XLSB/CSV files.

## 6. Operation import integrity and transactionality

The current operations import uses `operation_import_safety.py`:

- Duplicate operation numbers inside one uploaded file are rejected before writes.
- Operation numbers and dependency references must be positive integers.
- Predecessor/successor references must resolve to an operation already in the database or included in the same file.
- The combined dependency graph is checked for cycles before persistence.
- A specified production post must be an integer from 1 through 6.
- A specified brigade must resolve to an existing brigade.
- Labor hours, duration, and time reserve must be finite and non-negative; worker count must be a positive integer.
- An unknown brigade name, malformed numeric value, invalid reference, or other row parsing error rejects the entire file rather than silently skipping that row.

After parsing, the endpoint acquires a SQLite `BEGIN IMMEDIATE` reservation, refreshes the operation and brigade snapshots, validates against that locked state, then inserts/updates the batch in one transaction. Any persistence error rolls back every write in the batch. The connection is closed on success and failure.

The import does not delete existing operations. Existing operation numbers are updated; new operation numbers are inserted. Other operation fields not included in the import retain the endpoint's established behavior and are not part of this integrity guarantee.

Regression coverage:
- `tests/test_operation_import_safety.py` — duplicate numbers, missing references, dependency cycles, invalid posts/brigades, non-finite durations, valid references across existing/imported operations, update/insert behavior, and rollback after a simulated SQL failure.
- The API integration test statically verifies that validation precedes atomic persistence and that failures roll back and close the connection.

These tests use an in-memory SQLite database for persistence behavior. A final runtime check with representative user workbooks and a disposable copy of the real schema is still required; do not test imports against the production database.

## 7. Integrity of ordinary operation create/update

The regular `POST /operations`, `PUT /operations/{op_id}`, and `DELETE /operations/{op_id}` endpoints now use `operation_write_safety.py` and perform their integrity checks and writes inside a SQLite `BEGIN IMMEDIATE` transaction.

The server checks:

- A positive, unique operation number.
- A non-empty operation name.
- A production post in the supported range 1–6 when an operation is created or its post is explicitly changed. Unmodified legacy post values are not rewritten or used to block unrelated edits.
- An existing brigade when a brigade is assigned.
- Worker count from 1 through 20.
- Finite, non-negative labor hours, duration, and time reserve.
- Supported operation statuses (`pending`, `in_progress`, `completed`, `blocked`) and priorities (`low`, `medium`, `high`, `critical`).
- Valid ISO dates and chronological start/end ordering.
- Dependency references that resolve to existing operations, with no duplicate references or cycles.

The graph is checked against the database snapshot acquired under the write reservation. A failed validation or SQL write rolls back the transaction. Updating an operation number that is still referenced by another operation is rejected rather than leaving dangling references. Existing records are not rewritten as part of this validation; legacy post values on unrelated operations, or on the target operation when its post is not being changed, do not block an otherwise valid write.

Role restrictions are preserved:
- Administrators may create and edit operations.
- Brigadiers remain limited to their own brigade and the existing plan/status fields.
- Workers remain limited to changing the status of an operation in their own brigade to `in_progress` or `completed`.
- Operation deletion remains administrator-only. Before deletion, references to the deleted operation number are removed from the remaining operations in the same transaction. If stored dependency data is malformed, deletion is rejected rather than silently dropping relationships.

The existing administrator form already sends `start_date` and `end_date`; these fields are now accepted and persisted by the create route as well as the update route.

Regression coverage:
- `tests/test_operation_write_safety.py` — target-field validation, dependency existence/cycles, update-number conflicts, legacy post compatibility, safe dependency cleanup on deletion, API transaction wiring, role restrictions, and date persistence.
- `tests/test_operation_import_safety.py` remains the separate regression suite for bulk imports.

The static API tests do not replace runtime tests. Validate create/update success and rejection paths against a disposable database copy before using the endpoints with operational data.

## 8. Destructive demo-data reset endpoint

`POST /seed-test-data` is retained as a compatibility route but always returns HTTP 410. The previous implementation deleted operations, brigade tasks, schedules, brigade groups, workers, and brigades before inserting synthetic demonstration records. It could therefore destroy operational data even when called by an authenticated administrator.

The route has no caller in the current administrator renderer. It now exits before opening a database connection. Creating demonstration data must use a separate isolated demo database and must not be exposed as a reset operation against the active application database.

Regression coverage:
- `tests/test_destructive_seed_route.py` — verifies HTTP 410, no database access or SQL mutations, and retention of the administrator-only route guard.

## 9. Worker transfer and brigadier assignment integrity

The worker transfer and brigadier assignment routes now validate referenced records while holding a SQLite `BEGIN IMMEDIATE` transaction:

- A transfer requires an existing worker. A non-null target brigade must exist; a null target remains supported for unassignment.
- Brigadier assignment requires an existing brigade and worker. Administrator accounts cannot be assigned as brigadiers.
- The previous brigadier flag is cleared only after all referenced records pass validation.
- Clearing the old assignment and assigning the new brigadier happen in one transaction. Any failure rolls the transaction back, so the brigade is not left without its previous assignment due to a failed request.
- Both routes close the connection on every path and return generic server errors for unexpected failures.
- Worker update logging records only the worker ID and field names, never request values; this prevents plaintext passwords from entering logs.
- Unexpected worker-creation errors no longer expose raw database exception text to API clients.
- Brigade deletion now checks workers, operations, brigade tasks, schedules, and group membership inside the same write transaction. If any linked records exist, it returns HTTP 409 with dependency counts instead of triggering foreign-key actions that could detach workers/operations or cascade-delete tasks and schedules.
- Worker creation and updates now validate non-empty identity fields, target brigade existence, skill-list shape, and brigadier assignment rules under a write transaction. A brigade has at most one worker flagged as brigadier through these API paths; moving/assigning a brigadier clears the previous flag atomically.
- Worker deletion checks that the worker exists and is transactional. Existing task/schedule/history rows are retained by the schema foreign keys with `ON DELETE SET NULL` for worker references; they are not cascade-deleted with the worker.

Regression coverage:
- `tests/test_worker_assignment_safety.py` — transaction boundaries, existence checks, assignment ordering, password-safe logging, and generic error responses.

Run the full Python suite from `python-backend` before using these routes.


## 10. Brigade create/update integrity

Administrator brigade creation and updates now validate payloads through `brigade_write_safety.py` before persistence:

- Brigade names are required, trimmed, and limited to 120 characters.
- Descriptions must be strings and are limited to 2,000 characters.
- Maximum capacity must be an integer from 1 through 50; booleans and fractional values are rejected.
- Efficiency must be a finite number from 0 through 2; NaN, infinity, booleans, and out-of-range values are rejected.
- Importance accepts only `critical`, `high`, `medium`, or `low`.
- Unknown fields are rejected instead of silently ignored.
- `current_load` is not writable through brigade CRUD because it is a calculated operational value. Existing admin UI continues to send name, description, capacity, efficiency, and importance.
- Creation explicitly persists importance, including the value already selected in the administrator form; previously the Pydantic create model silently ignored this field and the database default was used.
- Both create and update use `BEGIN IMMEDIATE`, rollback on failure, and close the connection on every path. Update returns 404 for a missing brigade. Duplicate names return 409.

The validation helper is independent from SQLite and has focused unit coverage in `tests/test_brigade_write_safety.py`. API integration checks verify transaction boundaries and route wiring. These tests do not alter the database schema or migrate existing data.


## 11. Brigade-group and membership integrity

Brigade-group administration now validates and persists changes transactionally:

- Group names are required, trimmed, and limited to 120 characters.
- Descriptions must be strings of at most 2,000 characters; a null description is normalized to an empty string.
- Unknown fields and empty updates are rejected. Partial updates preserve fields not supplied by the administrator UI.
- Group names are checked case-insensitively for duplicates while holding `BEGIN IMMEDIATE`; duplicate create/update attempts return HTTP 409.
- Updates and deletes verify that the target group exists and return HTTP 404 when it does not.
- Deleting a group explicitly removes only its `brigade_group_members` relations and then the group row. Brigade records and their operational data are not deleted.
- Adding a brigade to a group verifies that both records exist and rejects an existing membership with HTTP 409 rather than silently reporting success.
- Removing a brigade verifies both records and the membership; a missing membership returns HTTP 404. The brigade itself is never deleted.
- Membership writes use transactions, rollback on failure, and close their database connection on every path.
- The group-brigades read endpoint now returns HTTP 404 for a missing group and always closes its connection.

The admin renderer's existing request URLs and payload shape (`{name, description}`) remain unchanged. No schema migration or database initialization was performed.

Regression coverage:
- `tests/test_brigade_group_write_safety.py` — payload validation, transaction boundaries, duplicate handling, missing references, and protection of brigade records.

## 12. Retention of operation history on deletion

Deleting an operation is now blocked with HTTP 409 when durable records reference it in either:
- `operation_history` — execution history and recorded actual results;
- `ai_training_data` — accumulated model-training examples.

The current SQLite schema declares `ON DELETE CASCADE` for these references. Without this guard, deleting the parent operation would silently erase those records. The API checks both tables inside the same `BEGIN IMMEDIATE` transaction used for deletion. If either count is non-zero, it returns a conflict with the table names and record counts; no dependency links or operation rows are changed.

If no history/training records exist, the existing deletion flow remains: references in other operations are cleaned transactionally, then the operation is deleted. Missing optional tables are tolerated for compatibility with incomplete test schemas; the canonical application schema creates both tables during migration.

Regression coverage:
- `tests/test_operation_write_safety.py` — blocker counts, zero-count behavior, missing-table compatibility, invalid IDs, and route ordering before the SQL delete.

## 13. Brigade task and schedule write integrity

The brigade task and schedule mutation endpoints now acquire a SQLite `BEGIN IMMEDIATE` transaction before reading the task/brigade/worker records used for authorization and assignment validation. This keeps the ownership check and the write in one serialized transaction, preventing a concurrent worker transfer from invalidating the assignment check between read and save.

Covered mutation routes:
- `POST /brigade-tasks`
- `PUT /brigade-tasks/{task_id}`
- `DELETE /brigade-tasks/{task_id}`
- `POST /brigade-tasks/{task_id}/assign`
- `POST /brigade-schedule`
- `PUT /brigade-schedule/{task_id}`
- `DELETE /brigade-schedule/{task_id}`

Validation in `brigade_task_write_safety.py` rejects:
- Empty or overlong task titles and overlong/non-string descriptions.
- Unknown task priorities or statuses.
- Invalid task types.
- Non-positive, boolean, or non-integer brigade/worker identifiers.
- Negative, non-finite, boolean, or non-numeric estimated/actual hours.
- Invalid/non-canonical ISO dates.
- A schedule due date earlier than its scheduled date.

Schedule updates validate the new due date against the persisted scheduled date, even though the current update API does not allow changing that scheduled date. Assignment to a worker remains restricted to a worker who belongs to the task's brigade; this check runs inside the same immediate transaction as the write.

Existing role boundaries are preserved:
- Administrators retain cross-brigade management.
- Brigadiers can manage tasks and schedules only in their own brigade and retain the existing field allowlists.
- Workers can update only their own assigned task/schedule progress fields.
- Workers cannot create, reassign, or delete tasks or schedule entries.

All write handlers explicitly roll back on HTTP and unexpected errors and close their connection. The existing renderer endpoints and payload shapes are unchanged. No schema migration or database initialization was performed.

Regression coverage:
- `tests/test_brigade_task_write_safety.py` — payload validation, date ordering, numeric boundaries, transaction boundaries, assignment checks, role restrictions, and schedule update date validation.

## 14. Brigade headcount capacity and membership integrity

The configured `brigades.max_capacity` field is used by the existing application as the maximum number of workers in a brigade (the administrator UI displays `workers / max_capacity`). The API now enforces this existing meaning during membership changes:

- Worker creation checks the target brigade's current occupancy before inserting.
- Worker updates check capacity only when the worker is moved to another brigade.
- The explicit worker-transfer route checks target capacity before changing membership.
- Brigadier assignment checks target capacity when it also moves the worker into that brigade.
- Transferring a brigadier preserves the single-brigadier invariant in the destination brigade by clearing its previous brigadier flag; transferring a brigadier out of all brigades clears that flag.
- Brigade updates cannot lower `max_capacity` below the number of workers already assigned.
- All checks run after `BEGIN IMMEDIATE`, in the same transaction as the membership write. Capacity conflicts return HTTP 409 and do not partially change assignments.
- Worker creation now rejects boolean/coerced brigade IDs and non-boolean `is_brigadier` values.

No arbitrary daily-hour limit or schedule-overlap prohibition was introduced. The current schema stores date-only schedule entries and has no configured shift duration, working calendar, or per-worker daily availability. Treating every same-day assignment as a conflict would incorrectly reject legitimate work. Such time-conflict rules require a confirmed production calendar/shift model first.

Regression coverage:
- `tests/test_brigade_capacity_safety.py` — capacity checks, moving-worker exclusions, full brigade rejection, capacity reduction protection, transaction placement, brigadier uniqueness, and strict input validation.

## 15. Administrator UI preference validation and persistence

The administrator settings audit confirmed that the visible interface preferences are stored in renderer-local localStorage; they are not server-side production configuration and do not alter the SQLite database.

The active administrator renderer now applies these controls when loading/saving preferences:

- Enumerated values are allowlisted: language (ru, en), sidebar mode (click, hover, both), dashboard density (comfortable, compact), and theme (light, dark).
- Invalid, stale, or unavailable stored values fall back to known defaults instead of being copied into controls.
- Sidebar behavior reads its persisted mode and collapsed state through the validated readers.
- Notification checkboxes and the auto-save checkbox are restored from storage and included in the settings save operation.
- Saving first validates the complete set of select values. If a storage write fails, the renderer attempts to restore the previous values and reports failure instead of reporting a successful save.
- Profile display remains read-only. Password changes continue to use the authenticated backend password-change endpoint and are not stored as UI preferences.

Scope and limitations identified during the audit:

- These preferences are local to the current Electron renderer profile; they are not synchronized between machines or users and are not a system-wide administrator configuration.
- The current renderer does not apply all displayed preferences to runtime behavior: theme, language, dashboard density, notification category toggles, and the auto-save checkbox require separate integration with the corresponding UI/notification subsystems. Persisting a preference is not proof that its feature is active.
- The standalone SettingsManager module is not loaded by the current administrator HTML. Its app_settings object is therefore not the source of truth for the visible administrator settings form.
- No new backend settings endpoint, SQLite table, or schema migration was introduced. Production scheduling, optimization, and AI parameters remain outside this local UI-preference store.

Regression coverage:
- tests/test_admin_ui_settings_safety.py — allowlisted values, fallback behavior, checkbox restoration, validation-before-write, rollback attempt, and validated sidebar reads.

These tests inspect renderer source wiring. A runtime Electron check is still required to verify persistence across application restarts and behavior when browser storage is unavailable or full.

Additional profile-image safeguards:
- Administrator avatar uploads accept only PNG, JPEG, and WebP files; SVG and other active/document formats are rejected.
- The selected image must be non-empty and no larger than 2 MiB. The renderer verifies the resulting data URL prefix before storing it.
- FileReader failures and localStorage quota/write failures are handled without reporting a successful update.
- Avatar deletion handles storage failures and does not clear the visible image until storage removal succeeds.
- The HTML file picker advertises the same raster formats, but server-independent JavaScript validation remains authoritative within the renderer.

Regression coverage also checks avatar type/size limits and storage error handling in tests/test_admin_ui_settings_safety.py.