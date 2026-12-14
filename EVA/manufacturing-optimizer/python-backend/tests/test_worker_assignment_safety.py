"""Regression checks for safe worker transfers and brigadier assignment."""
import ast
import unittest
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[1]
API = BACKEND / "api.py"


def handlers():
    source = API.read_text(encoding="utf-8")
    tree = ast.parse(source)
    result = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    return source, result


class WorkerAssignmentSafetyTests(unittest.TestCase):
    def test_transfer_validates_worker_and_target_brigade_in_transaction(self):
        source, functions = handlers()
        segment = ast.get_source_segment(source, functions["transfer_worker"])
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
        self.assertIn('SELECT id, brigade_id, is_brigadier FROM workers WHERE id = ?', segment)
        self.assertIn('SELECT id FROM brigades WHERE id = ?', segment)
        self.assertIn('ensure_brigade_has_capacity(', segment)
        self.assertIn('raise HTTPException(status_code=404', segment)
        self.assertIn('conn.rollback()', segment)
        self.assertIn('finally:', segment)
        self.assertIn('conn.close()', segment)

    def test_brigadier_assignment_checks_entities_before_clearing_existing_assignment(self):
        source, functions = handlers()
        segment = ast.get_source_segment(source, functions["assign_brigadier"])
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
        self.assertIn('SELECT id FROM brigades WHERE id = ?', segment)
        self.assertIn('SELECT id, role FROM workers WHERE id = ?', segment)
        clear_position = segment.index('UPDATE workers SET is_brigadier = 0')
        assign_position = segment.index('UPDATE workers SET is_brigadier = 1')
        self.assertLess(segment.index('SELECT id, role FROM workers'), clear_position)
        self.assertLess(clear_position, assign_position)
        self.assertIn('worker["role"] == "admin"', segment)
        self.assertIn('conn.rollback()', segment)
        self.assertIn('conn.close()', segment)

    def test_brigade_delete_blocks_all_records_that_would_be_orphaned_or_cascaded(self):
        source, functions = handlers()
        segment = ast.get_source_segment(source, functions["delete_brigade"])
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
        for table in ("workers", "operations", "brigade_tasks", "brigade_schedule", "brigade_group_members"):
            with self.subTest(table=table):
                self.assertIn(table, segment)
        self.assertIn('status_code=409', segment)
        self.assertIn('conn.rollback()', segment)
        self.assertIn('conn.close()', segment)

    def test_worker_creation_validates_brigade_and_brigadier_uniqueness_atomically(self):
        source, functions = handlers()
        segment = ast.get_source_segment(source, functions["create_worker"])
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
        self.assertIn('SELECT id FROM brigades WHERE id = ?', segment)
        self.assertIn('if worker.is_brigadier and worker.brigade_id is None', segment)
        self.assertIn('UPDATE workers SET is_brigadier = 0', segment)
        self.assertIn('hash_password(worker.password)', segment)
        self.assertIn('conn.rollback()', segment)
        self.assertIn('conn.close()', segment)

    def test_worker_update_validates_brigade_skills_and_brigadier_uniqueness(self):
        source, functions = handlers()
        segment = ast.get_source_segment(source, functions["update_worker"])
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
        self.assertIn('SELECT id FROM brigades WHERE id = ?', segment)
        self.assertIn('isinstance(value, list)', segment)
        self.assertIn('isinstance(target_is_brigadier, bool)', segment)
        self.assertIn('UPDATE workers SET is_brigadier = 0', segment)
        self.assertIn('conn.rollback()', segment)
        self.assertIn('conn.close()', segment)

    def test_worker_delete_checks_existence_and_uses_transaction(self):
        source, functions = handlers()
        segment = ast.get_source_segment(source, functions["delete_worker"])
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
        self.assertIn('SELECT id FROM workers WHERE id = ?', segment)
        self.assertIn('conn.rollback()', segment)
        self.assertIn('conn.close()', segment)
        self.assertIn('status_code=404', segment)
        self.assertIn('revoke_user_sessions(worker_id)', segment)

    def test_worker_update_does_not_log_request_values(self):
        source, functions = handlers()
        segment = ast.get_source_segment(source, functions["update_worker"])
        self.assertNotIn("print(", segment)
        self.assertNotIn("logger.", segment)
        self.assertNotIn("logging.", segment)
        self.assertNotIn("data!r", segment)
        self.assertNotIn("data}", segment)
        self.assertNotIn("password", segment.split("print(", 1)[-1] if "print(" in segment else "")

    def test_worker_create_does_not_return_database_exception_details(self):
        source, functions = handlers()
        segment = ast.get_source_segment(source, functions["create_worker"])
        self.assertIn('detail="Не удалось создать сотрудника"', segment)
        self.assertNotIn('detail=str(e)', segment)


if __name__ == "__main__":
    unittest.main()
