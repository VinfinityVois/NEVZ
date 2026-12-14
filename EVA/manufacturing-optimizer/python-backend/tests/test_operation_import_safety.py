"""Tests for operation import integrity and all-or-nothing SQLite writes."""
import sqlite3
import unittest

from operation_import_safety import (
    OperationImportValidationError,
    persist_operations_atomically,
    validate_import_batch,
)


def make_operation(number, **overrides):
    result = {
        "post": 1, "op_number": number, "prev_ops": [], "next_ops": [],
        "name": f"Operation {number}", "drawing": "", "labor_hours": 2.0,
        "people_count": 1, "duration": 2.0, "brigade_id": 10,
        "location": "", "time_reserve": 0.0, "status": "pending", "priority": "medium",
    }
    result.update(overrides)
    return result


def make_connection():
    conn = sqlite3.connect(":memory:")
    conn.execute("""CREATE TABLE operations (
        id INTEGER PRIMARY KEY AUTOINCREMENT, post INTEGER,
        op_number INTEGER UNIQUE NOT NULL, prev_ops TEXT, next_ops TEXT,
        name TEXT, drawing TEXT, labor_hours REAL, people_count INTEGER,
        duration REAL, brigade_id INTEGER, location TEXT, time_reserve REAL,
        status TEXT, priority TEXT, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    return conn


class OperationImportValidationTests(unittest.TestCase):
    def test_rejects_duplicate_operation_numbers_in_one_file(self):
        with self.assertRaisesRegex(OperationImportValidationError, "дубликат"):
            validate_import_batch([make_operation(1), make_operation(1)], {}, {10})

    def test_rejects_missing_dependency_reference(self):
        with self.assertRaisesRegex(OperationImportValidationError, "отсутствующую операцию 99"):
            validate_import_batch([make_operation(1, prev_ops=[99])], {}, {10})

    def test_rejects_dependency_cycle(self):
        operations = [make_operation(1, next_ops=[2]), make_operation(2, next_ops=[1])]
        with self.assertRaisesRegex(OperationImportValidationError, "цикл"):
            validate_import_batch(operations, {}, {10})

    def test_rejects_invalid_post_and_unknown_brigade(self):
        with self.assertRaises(OperationImportValidationError) as caught:
            validate_import_batch([make_operation(1, post=7, brigade_id=999)], {}, {10})
        self.assertTrue(any("пост" in error for error in caught.exception.errors))
        self.assertTrue(any("бригада" in error for error in caught.exception.errors))

    def test_rejects_non_finite_duration(self):
        with self.assertRaisesRegex(OperationImportValidationError, "duration"):
            validate_import_batch([make_operation(1, duration=float("inf"))], {}, {10})

    def test_accepts_valid_dependencies_across_existing_and_imported_operations(self):
        existing = {1: {"prev_ops": "[]", "next_ops": "[2]"}}
        validate_import_batch([make_operation(2, prev_ops=[1])], existing, {10})


class OperationImportTransactionTests(unittest.TestCase):
    def test_persists_insert_and_update_as_one_batch(self):
        conn = make_connection()
        conn.execute("INSERT INTO operations (op_number, name) VALUES (1, 'Old name')")
        conn.commit()
        inserted, updated = persist_operations_atomically(
            conn, [make_operation(1, name="Updated"), make_operation(2)]
        )
        self.assertEqual((inserted, updated), (1, 1))
        rows = conn.execute("SELECT op_number, name FROM operations ORDER BY op_number").fetchall()
        self.assertEqual(rows, [(1, "Updated"), (2, "Operation 2")])
        conn.close()

    def test_rolls_back_every_row_when_any_write_fails(self):
        conn = make_connection()
        conn.execute("""CREATE TRIGGER reject_second_operation
            BEFORE INSERT ON operations WHEN NEW.op_number = 2
            BEGIN SELECT RAISE(ABORT, 'forced failure'); END""")
        conn.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            persist_operations_atomically(conn, [make_operation(1), make_operation(2)])
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0], 0)
        conn.close()


class OperationImportApiIntegrationTests(unittest.TestCase):
    def test_api_validates_before_atomic_persistence_and_rolls_back_failures(self):
        import ast
        from pathlib import Path

        api_path = Path(__file__).resolve().parents[1] / "api.py"
        source = api_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        handler = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "import_excel"
        )
        segment = ast.get_source_segment(source, handler)
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
        self.assertIn("parse_import_number", segment)
        self.assertIn("validate_import_batch", segment)
        self.assertIn("persist_operations_atomically", segment)
        self.assertLess(segment.index("validate_import_batch"), segment.index("persist_operations_atomically"))
        self.assertIn("conn.rollback()", segment)
        self.assertIn("conn.close()", segment)
        self.assertNotIn("for op_data in temp_operations", segment)


if __name__ == "__main__":
    unittest.main()
