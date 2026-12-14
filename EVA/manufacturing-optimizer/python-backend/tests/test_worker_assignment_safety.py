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
        self.assertIn('SELECT id FROM workers WHERE id = ?', segment)
        self.assertIn('SELECT id FROM brigades WHERE id = ?', segment)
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

    def test_worker_update_does_not_log_request_values(self):
        source, functions = handlers()
        segment = ast.get_source_segment(source, functions["update_worker"])
        self.assertIn('fields={sorted(data.keys())}', segment)
        self.assertNotIn('worker_id}: {data}', segment)
        self.assertNotIn('print(data)', segment)

    def test_worker_create_does_not_return_database_exception_details(self):
        source, functions = handlers()
        segment = ast.get_source_segment(source, functions["create_worker"])
        self.assertIn('detail="Не удалось создать сотрудника"', segment)
        self.assertNotIn('detail=str(e)', segment)


if __name__ == "__main__":
    unittest.main()
