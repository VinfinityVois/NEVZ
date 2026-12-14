"""Tests for validation of ordinary operation API writes."""
import unittest

from operation_write_safety import (
    OperationWriteValidationError,
    validate_operation_write,
    remove_operation_dependencies,
    get_operation_delete_blockers,
)


def operation(number, **overrides):
    data = {
        "id": None,
        "op_number": number,
        "post": 1,
        "prev_ops": [],
        "next_ops": [],
        "name": f"Operation {number}",
        "labor_hours": 2.0,
        "people_count": 1,
        "duration": 2.0,
        "brigade_id": 10,
        "time_reserve": 0.0,
        "status": "pending",
        "priority": "medium",
        "start_date": "2026-01-01",
        "end_date": "2026-01-02",
        "actual_start": None,
        "actual_end": None,
    }
    data.update(overrides)
    return data


class OperationWriteValidationTests(unittest.TestCase):
    def test_accepts_valid_operation(self):
        validate_operation_write(operation(2), [], {10})

    def test_rejects_post_outside_six_post_model(self):
        with self.assertRaisesRegex(OperationWriteValidationError, "Пост"):
            validate_operation_write(operation(2, post=7), [], {10})

    def test_rejects_unknown_brigade(self):
        with self.assertRaisesRegex(OperationWriteValidationError, "бригада"):
            validate_operation_write(operation(2, brigade_id=999), [], {10})

    def test_rejects_non_finite_or_negative_duration(self):
        for value in (float("inf"), float("nan"), -0.1):
            with self.subTest(value=value):
                with self.assertRaises(OperationWriteValidationError):
                    validate_operation_write(operation(2, duration=value), [], {10})

    def test_rejects_invalid_status_and_priority(self):
        for field, value in (("status", "root"), ("priority", "urgent")):
            with self.subTest(field=field):
                with self.assertRaises(OperationWriteValidationError):
                    validate_operation_write(operation(2, **{field: value}), [], {10})

    def test_rejects_invalid_date_order(self):
        with self.assertRaisesRegex(OperationWriteValidationError, "раньше"):
            validate_operation_write(
                operation(2, start_date="2026-03-10", end_date="2026-03-01"), [], {10}
            )

    def test_rejects_non_string_status_and_priority_values(self):
        for field in ("status", "priority"):
            with self.subTest(field=field):
                with self.assertRaises(OperationWriteValidationError):
                    validate_operation_write(operation(2, **{field: ["invalid"]}), [], {10})

    def test_rejects_non_canonical_iso_dates(self):
        for value in ("20260301", "2026-W09-7"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(OperationWriteValidationError, "ГГГГ-ММ-ДД"):
                    validate_operation_write(operation(2, start_date=value), [], {10})

    def test_rejects_missing_dependency(self):
        with self.assertRaisesRegex(OperationWriteValidationError, "отсутствующую"):
            validate_operation_write(operation(2, prev_ops=[99]), [], {10})

    def test_rejects_self_dependency_and_cycles(self):
        with self.assertRaises(OperationWriteValidationError):
            validate_operation_write(operation(2, next_ops=[2]), [], {10})

        existing = [
            {"id": 1, "op_number": 1, "prev_ops": [], "next_ops": [2]},
        ]
        with self.assertRaisesRegex(OperationWriteValidationError, "цикл"):
            validate_operation_write(
                operation(2, next_ops=[1]), existing, {10}
            )

    def test_rejects_duplicate_number_but_allows_current_record_on_update(self):
        existing = [
            {"id": 1, "op_number": 1, "prev_ops": [], "next_ops": []},
        ]
        with self.assertRaisesRegex(OperationWriteValidationError, "уже существует"):
            validate_operation_write(operation(1), existing, {10})
        validate_operation_write(
            operation(1, id=1, name="Updated"), existing, {10}, exclude_operation_id=1
        )

    def test_legacy_post_values_on_unmodified_operations_do_not_block_writes(self):
        existing = [
            {"id": 1, "op_number": 1, "post": 10, "prev_ops": [], "next_ops": [2]},
        ]
        validate_operation_write(
            operation(2, prev_ops=[1]), existing, {10}
        )

    def test_delete_removes_incoming_and_outgoing_dependency_references(self):
        operations = [
            {"id": 2, "op_number": 2, "prev_ops": "[1, 9]", "next_ops": "[3]"},
            {"id": 3, "op_number": 3, "prev_ops": "[2]", "next_ops": "[4, 1]"},
            {"id": 4, "op_number": 4, "prev_ops": "[]", "next_ops": "[]"},
        ]
        updates = remove_operation_dependencies(1, operations)
        self.assertEqual(
            updates,
            [
                (2, "[9]", "[3]"),
                (3, "[2]", "[4]"),
            ],
        )

    def test_delete_fails_closed_on_corrupt_dependency_data(self):
        operations = [
            {"id": 2, "op_number": 2, "prev_ops": "{broken", "next_ops": "[]"},
        ]
        with self.assertRaises(OperationWriteValidationError):
            remove_operation_dependencies(1, operations)

    def test_legacy_post_can_be_left_unchanged_during_an_unrelated_edit(self):
        existing = [
            {"id": 1, "op_number": 1, "post": 10, "prev_ops": [], "next_ops": []},
        ]
        validate_operation_write(
            operation(1, id=1, post=10, name="Renamed"),
            existing,
            {10},
            exclude_operation_id=1,
            validate_post=False,
        )
        with self.assertRaises(OperationWriteValidationError):
            validate_operation_write(
                operation(1, id=1, post=10, name="Renamed"),
                existing,
                {10},
                exclude_operation_id=1,
                validate_post=True,
            )




class OperationWriteApiIntegrationTests(unittest.TestCase):
    def test_create_and_update_use_validation_inside_immediate_transactions(self):
        import ast
        from pathlib import Path

        backend = Path(__file__).resolve().parents[1]
        source = (backend / "api.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        handlers = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for name in ("create_operation", "update_operation"):
            with self.subTest(handler=name):
                self.assertIn(name, handlers)
                segment = ast.get_source_segment(source, handlers[name])
                self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
                self.assertIn("validate_operation_write", segment)
                self.assertIn("conn.rollback()", segment)
                self.assertIn("conn.close()", segment)
                self.assertIn("finally", segment)

    def test_update_keeps_worker_and_brigadier_field_restrictions(self):
        import ast
        from pathlib import Path

        backend = Path(__file__).resolve().parents[1]
        source = (backend / "api.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        handler = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "update_operation"
        )
        segment = ast.get_source_segment(source, handler)
        self.assertIn('if role == "worker":', segment)
        self.assertIn('if role == "brigadier":', segment)
        self.assertIn('{"status"}', segment)
        self.assertIn('{"post", "name", "duration", "status", "brigade_id"}', segment)

    def test_create_persists_dates_sent_by_the_existing_admin_form(self):
        import ast
        from pathlib import Path

        backend = Path(__file__).resolve().parents[1]
        source = (backend / "api.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        handler = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "create_operation"
        )
        segment = ast.get_source_segment(source, handler)
        self.assertIn("start_date, end_date", segment)
        self.assertIn("op.start_date, op.end_date", segment)



    def test_delete_cleans_dependency_links_in_an_immediate_transaction(self):
        import ast
        from pathlib import Path

        backend = Path(__file__).resolve().parents[1]
        source = (backend / "api.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        handler = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "delete_operation"
        )
        segment = ast.get_source_segment(source, handler)
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
        self.assertIn("remove_operation_dependencies", segment)
        self.assertIn("conn.rollback()", segment)
        self.assertIn("conn.close()", segment)



class OperationDeleteRetentionTests(unittest.TestCase):
    def test_delete_blockers_count_history_and_ai_training_rows(self):
        import sqlite3

        conn = sqlite3.connect(":memory:")
        conn.executescript("""
            CREATE TABLE operation_history (id INTEGER PRIMARY KEY, operation_id INTEGER);
            CREATE TABLE ai_training_data (id INTEGER PRIMARY KEY, operation_id INTEGER);
            INSERT INTO operation_history (operation_id) VALUES (7), (7);
            INSERT INTO ai_training_data (operation_id) VALUES (7), (8);
        """)
        self.assertEqual(
            get_operation_delete_blockers(conn, 7),
            {"operation_history": 2, "ai_training_data": 1},
        )
        self.assertEqual(get_operation_delete_blockers(conn, 8), {"ai_training_data": 1})
        self.assertEqual(get_operation_delete_blockers(conn, 9), {})
        conn.close()

    def test_delete_blocker_check_tolerates_missing_optional_tables(self):
        import sqlite3

        conn = sqlite3.connect(":memory:")
        self.assertEqual(get_operation_delete_blockers(conn, 1), {})
        conn.close()

    def test_delete_blocker_check_rejects_invalid_operation_id(self):
        for value in (True, 0, -1, "7"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    get_operation_delete_blockers(None, value)

    def test_delete_route_checks_cascade_tables_before_deleting(self):
        import ast
        from pathlib import Path

        backend = Path(__file__).resolve().parents[1]
        source = (backend / "api.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        handler = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "delete_operation"
        )
        segment = ast.get_source_segment(source, handler)
        self.assertIn("get_operation_delete_blockers(conn, op_id)", segment)
        self.assertIn("status_code=409", segment)
        self.assertLess(
            segment.index("get_operation_delete_blockers"),
            segment.index('cursor.execute("DELETE FROM operations'),
        )

if __name__ == "__main__":
    unittest.main()
