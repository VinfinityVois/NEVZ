"""Tests for brigade headcount capacity rules."""
import sqlite3
import unittest

from brigade_capacity_safety import (
    BrigadeCapacityError,
    ensure_brigade_has_capacity,
    ensure_capacity_not_below_occupancy,
)


class BrigadeCapacityHelperTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript("""
            CREATE TABLE brigades (id INTEGER PRIMARY KEY, max_capacity INTEGER);
            CREATE TABLE workers (id INTEGER PRIMARY KEY, brigade_id INTEGER);
            INSERT INTO brigades VALUES (1, 2), (2, 2);
            INSERT INTO workers VALUES (10, 1), (11, 1), (12, 2);
        """)
        self.cursor = self.conn.cursor()

    def tearDown(self):
        self.conn.close()

    def test_rejects_addition_to_full_brigade(self):
        with self.assertRaises(BrigadeCapacityError) as ctx:
            ensure_brigade_has_capacity(self.cursor, 1)
        self.assertEqual((ctx.exception.current, ctx.exception.capacity), (2, 2))

    def test_allows_addition_when_brigade_has_free_slot(self):
        ensure_brigade_has_capacity(self.cursor, 2, excluding_worker_id=10)

    def test_excluding_current_worker_allows_same_brigade_assignment(self):
        ensure_brigade_has_capacity(self.cursor, 1, excluding_worker_id=10)

    def test_missing_brigade_is_not_treated_as_available(self):
        with self.assertRaises(LookupError):
            ensure_brigade_has_capacity(self.cursor, 99)

    def test_cannot_reduce_capacity_below_current_membership(self):
        with self.assertRaises(BrigadeCapacityError):
            ensure_capacity_not_below_occupancy(self.cursor, 1, 1)

    def test_capacity_can_equal_current_membership(self):
        ensure_capacity_not_below_occupancy(self.cursor, 1, 2)

    def test_capacity_can_be_raised(self):
        ensure_capacity_not_below_occupancy(self.cursor, 1, 5)


class BrigadeCapacityApiWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from pathlib import Path
        cls.source = (Path(__file__).resolve().parents[1] / "api.py").read_text(encoding="utf-8")

    def handler(self, name):
        import ast
        tree = ast.parse(self.source)
        node = next(
            item for item in ast.walk(tree)
            if isinstance(item, ast.AsyncFunctionDef) and item.name == name
        )
        return ast.get_source_segment(self.source, node)

    def test_worker_creation_checks_capacity_inside_transaction(self):
        segment = self.handler("create_worker")
        self.assertIn("ensure_brigade_has_capacity(cursor, worker.brigade_id)", segment)
        self.assertLess(segment.index('conn.execute("BEGIN IMMEDIATE")'),
                        segment.index("ensure_brigade_has_capacity"))

    def test_worker_update_checks_capacity_when_moving(self):
        segment = self.handler("update_worker")
        self.assertIn("target_brigade_id != current[\"brigade_id\"]", segment)
        self.assertIn("excluding_worker_id=worker_id", segment)

    def test_transfer_checks_capacity_and_handles_brigadier_flag(self):
        segment = self.handler("transfer_worker")
        self.assertIn("ensure_brigade_has_capacity", segment)
        self.assertIn('worker["is_brigadier"]', segment)
        self.assertIn("is_brigadier = CASE WHEN ? IS NULL THEN 0 ELSE is_brigadier END", segment)

    def test_brigadier_assignment_checks_capacity_before_clearing_existing_flag(self):
        segment = self.handler("assign_brigadier")
        self.assertLess(segment.index("ensure_brigade_has_capacity"),
                        segment.index("UPDATE workers SET is_brigadier = 0"))

    def test_brigade_capacity_cannot_be_lowered_below_occupancy(self):
        segment = self.handler("update_brigade")
        self.assertIn("ensure_capacity_not_below_occupancy", segment)
        self.assertIn("status_code=409", segment)

    def test_worker_create_rejects_coerced_boolean_brigade_ids(self):
        import ast
        tree = ast.parse(self.source)
        node = next(
            item for item in tree.body
            if isinstance(item, ast.ClassDef) and item.name == "WorkerCreate"
        )
        segment = ast.get_source_segment(self.source, node)
        self.assertIn('@validator("brigade_id", pre=True)', segment)
        self.assertIn("isinstance(value, bool)", segment)


if __name__ == "__main__":
    unittest.main()
