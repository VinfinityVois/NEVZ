"""Regression checks for brigade task and schedule authorization."""
import ast
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
API_SOURCE = BACKEND / "api.py"

HANDLERS = {
    "get_brigade_tasks",
    "create_brigade_task",
    "update_brigade_task",
    "delete_brigade_task",
    "assign_task_to_worker",
    "get_brigade_schedule",
    "create_schedule_task",
    "update_schedule_task",
    "delete_schedule_task",
    "complete_schedule_task",
}


def parse_api():
    source = API_SOURCE.read_text(encoding="utf-8")
    tree = ast.parse(source)
    handlers = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    return source, handlers


def has_session_dependency(node):
    defaults = node.args.defaults
    args = node.args.args[-len(defaults):] if defaults else []
    for arg, default in zip(args, defaults):
        if arg.arg == "user" and isinstance(default, ast.Call):
            return (
                isinstance(default.func, ast.Name)
                and default.func.id == "Depends"
                and bool(default.args)
                and isinstance(default.args[0], ast.Name)
                and default.args[0].id == "get_current_user"
            )
    return False


class BrigadeTaskAuthorizationTests(unittest.TestCase):
    def test_all_task_and_schedule_handlers_require_a_session(self):
        _, handlers = parse_api()
        for name in sorted(HANDLERS):
            with self.subTest(handler=name):
                self.assertIn(name, handlers)
                self.assertTrue(has_session_dependency(handlers[name]))

    def test_worker_task_reads_are_limited_to_own_assignment(self):
        source, handlers = parse_api()
        task_list = ast.get_source_segment(source, handlers["get_brigade_tasks"])
        schedule_list = ast.get_source_segment(source, handlers["get_brigade_schedule"])
        # The handlers reject every non-worker role after handling admin
        # and brigadier separately; workers are filtered by their session ID.
        self.assertIn('if role != "worker":', task_list)
        self.assertIn("t.assigned_worker_id = ?", task_list)
        self.assertIn('int(user["id"])', task_list)
        self.assertIn('if role == "worker":', schedule_list)
        self.assertIn("s.assigned_worker_id = ?", schedule_list)
        self.assertIn('int(user["id"])', schedule_list)

    def test_worker_updates_are_limited_to_progress_fields(self):
        source, handlers = parse_api()
        for name in ("update_brigade_task", "update_schedule_task"):
            segment = ast.get_source_segment(source, handlers[name])
            with self.subTest(handler=name):
                self.assertIn('allowed = {"status", "actual_hours"}', segment)
                self.assertIn('{"in_progress", "completed"}', segment)
                self.assertIn("_require_task_access", segment)

    def test_brigadier_scope_and_assignment_are_checked_server_side(self):
        source, handlers = parse_api()
        create_task = ast.get_source_segment(source, handlers["create_brigade_task"])
        create_schedule = ast.get_source_segment(source, handlers["create_schedule_task"])
        assign = ast.get_source_segment(source, handlers["assign_task_to_worker"])
        validator = ast.get_source_segment(source, handlers["_validate_worker_in_brigade"])
        for segment in (create_task, create_schedule):
            self.assertIn('role == "brigadier"', segment)
            self.assertIn('int(task.brigade_id) != brigade_id', segment)
            self.assertIn("_validate_worker_in_brigade", segment)
        self.assertIn("_require_brigade_role(user, brigade_id)", assign)
        self.assertIn("_validate_worker_in_brigade(cursor, worker_id, brigade_id)", assign)
        self.assertIn("int(worker[\"brigade_id\"]) != int(brigade_id)", validator)

    def test_delete_permissions_are_admin_or_own_brigadier(self):
        source, handlers = parse_api()
        for name in ("delete_brigade_task", "delete_schedule_task"):
            segment = ast.get_source_segment(source, handlers[name])
            with self.subTest(handler=name):
                self.assertIn('user.get("role") != "admin"', segment)
                self.assertIn("_require_brigade_role(user, brigade_id)", segment)


if __name__ == "__main__":
    unittest.main()
