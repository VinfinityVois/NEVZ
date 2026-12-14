"""Regression checks for authenticated chat and notification access."""
import ast
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
API_SOURCE = BACKEND / "api.py"
WORKER_JS = BACKEND.parent / "electron-app" / "renderer" / "js" / "worker" / "worker-main.js"
ADMIN_JS = BACKEND.parent / "electron-app" / "renderer" / "js" / "admin" / "admin-main.js"

PROTECTED_HANDLERS = {
    "notifications_inbox",
    "notifications_read",
    "chat_threads",
    "chat_messages",
    "chat_start",
    "chat_reply",
    "chat_mark_read",
    "chat_delete_thread",
    "admin_requests_create",
}


def functions_by_name(source):
    tree = ast.parse(source)
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def has_current_user_dependency(node):
    for arg, default in zip(node.args.args[-len(node.args.defaults):], node.args.defaults):
        if arg.arg == "user" and isinstance(default, ast.Call):
            func = default.func
            return (
                isinstance(func, ast.Name)
                and func.id == "Depends"
                and bool(default.args)
                and isinstance(default.args[0], ast.Name)
                and default.args[0].id == "get_current_user"
            )
    return False


class ChatAuthorizationTests(unittest.TestCase):
    def test_all_chat_and_worker_notification_handlers_require_session(self):
        source = API_SOURCE.read_text(encoding="utf-8")
        handlers = functions_by_name(source)
        for name in sorted(PROTECTED_HANDLERS):
            with self.subTest(handler=name):
                self.assertIn(name, handlers)
                self.assertTrue(has_current_user_dependency(handlers[name]))

    def test_sender_identity_is_derived_from_session(self):
        source = API_SOURCE.read_text(encoding="utf-8")
        handlers = functions_by_name(source)
        for name in ("chat_start", "chat_reply"):
            segment = ast.get_source_segment(source, handlers[name])
            self.assertIn("_chat_sender(user)", segment)
            self.assertIn('sender["sender_id"]', segment)
            self.assertNotIn("body.sender_id", segment)
            self.assertNotIn("body.sender_role", segment)

    def test_thread_access_is_checked_before_read_or_write(self):
        source = API_SOURCE.read_text(encoding="utf-8")
        handlers = functions_by_name(source)
        for name in ("chat_messages", "chat_reply", "chat_mark_read", "chat_delete_thread"):
            with self.subTest(handler=name):
                segment = ast.get_source_segment(source, handlers[name])
                self.assertIn("_chat_thread_for_user", segment)

    def test_worker_and_admin_chat_clients_attach_bearer_tokens(self):
        worker = WORKER_JS.read_text(encoding="utf-8")
        admin = ADMIN_JS.read_text(encoding="utf-8")
        self.assertIn("function workerSessionHeaders", worker)
        self.assertIn("workerSessionHeaders()", worker)
        self.assertIn("Authorization: 'Bearer ' + auth.token", worker)
        self.assertIn("adminSessionHeaders()", admin)
        self.assertIn("Authorization: `Bearer ${auth.token}`", admin)


if __name__ == "__main__":
    unittest.main()
