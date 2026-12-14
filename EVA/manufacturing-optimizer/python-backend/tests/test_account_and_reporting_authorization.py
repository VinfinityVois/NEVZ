"""Regression checks for account endpoints and brigade/report data scoping."""
import ast
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
API_SOURCE = BACKEND / "api.py"
AUTH_SOURCE = BACKEND / "auth_api.py"


def parse_functions(path):
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    handlers = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    return source, handlers


def has_dependency(node, dependency_name):
    defaults = node.args.defaults
    args = node.args.args[-len(defaults):] if defaults else []
    for arg, default in zip(args, defaults):
        if arg.arg == "user" and isinstance(default, ast.Call):
            return (
                isinstance(default.func, ast.Name)
                and default.func.id == "Depends"
                and bool(default.args)
                and isinstance(default.args[0], ast.Name)
                and default.args[0].id == dependency_name
            )
    return False


def has_admin_route_guard(source, method, path):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            if not isinstance(decorator.func.value, ast.Name) or decorator.func.value.id != "app":
                continue
            if decorator.func.attr.lower() != method or not decorator.args:
                continue
            if not isinstance(decorator.args[0], ast.Constant) or decorator.args[0].value != path:
                continue
            return any(
                kw.arg == "dependencies" and "require_admin" in ast.unparse(kw.value)
                for kw in decorator.keywords
            )
    return False


class AccountAndReportingAuthorizationTests(unittest.TestCase):
    def test_account_endpoints_require_session_and_bind_target_to_actor(self):
        source, handlers = parse_functions(AUTH_SOURCE)
        for name in ("worker_dashboard", "update_profile", "change_password"):
            with self.subTest(handler=name):
                self.assertIn(name, handlers)
                self.assertTrue(has_dependency(handlers[name], "get_current_user"))
                segment = ast.get_source_segment(source, handlers[name])
                self.assertIn("_require_self_or_admin", segment)

    def test_personal_qr_and_legacy_dashboard_require_session(self):
        source, handlers = parse_functions(API_SOURCE)
        for name in ("auth_qr_my", "auth_worker_dashboard"):
            with self.subTest(handler=name):
                self.assertIn(name, handlers)
                self.assertTrue(has_dependency(handlers[name], "get_current_user"))
        self.assertIn("Можно получить только собственный QR-код", source)
        self.assertIn("Нет доступа к панели другого сотрудника", source)

    def test_qr_confirmation_and_polling_are_one_time(self):
        source, handlers = parse_functions(AUTH_SOURCE)
        confirm = ast.get_source_segment(source, handlers["qr_confirm"])
        poll = ast.get_source_segment(source, handlers["qr_poll"])
        self.assertIn('sess.get("confirmed")', confirm)
        self.assertIn('sess["confirmed"] = True', confirm)
        self.assertIn('sess.get("used")', poll)
        self.assertIn('_QR_SESSIONS.pop(token, None)', poll)

    def test_worker_and_brigade_reads_are_scoped(self):
        source, handlers = parse_functions(API_SOURCE)
        for name in ("get_brigades", "get_brigade", "get_brigade_workers", "get_workers", "get_worker", "get_brigade_statistics"):
            with self.subTest(handler=name):
                self.assertIn(name, handlers)
        self.assertTrue(has_dependency(handlers["get_brigades"], "get_current_user"))
        for name in ("get_brigade", "get_brigade_workers", "get_brigade_statistics"):
            segment = ast.get_source_segment(source, handlers[name])
            self.assertIn("_require_brigade_role", segment)
        workers = ast.get_source_segment(source, handlers["get_workers"])
        worker_detail = ast.get_source_segment(source, handlers["get_worker"])
        self.assertIn("own_brigade", workers)
        self.assertIn("user.get(\"id\")", workers)
        self.assertIn("except HTTPException:", workers)
        self.assertIn("Нет доступа к сотруднику другой бригады", worker_detail)

    def test_worker_serializers_never_return_password_fields(self):
        source, handlers = parse_functions(API_SOURCE)
        row_serializer = ast.get_source_segment(source, handlers["row_to_dict"])
        worker_list = ast.get_source_segment(source, handlers["get_workers"])
        self.assertIn('d.pop("password", None)', row_serializer)
        self.assertIn('worker.pop("password", None)', worker_list)

    def test_global_reports_and_ai_mutations_are_admin_only(self):
        source, _ = parse_functions(API_SOURCE)
        protected = {
            ("get", "/statistics"),
            ("get", "/operations/statistics"),
            ("get", "/operations/by-post"),
            ("get", "/operations/status-summary"),
            ("get", "/operations/network"),
            ("get", "/operations/network-d3"),
            ("get", "/operations/critical-path"),
            ("get", "/operations/critical-path-detailed"),
            ("get", "/operations/posts"),
            ("get", "/operations/debug-relations"),
            ("post", "/calculate-cpm"),
            ("post", "/operations/{op_number}/optimize"),
            ("get", "/brigades/with-operations"),
            ("get", "/brigades/load-analysis"),
            ("get", "/brigades/operations-distribution"),
            ("get", "/brigade-groups"),
            ("get", "/brigade-groups/{group_id}/brigades"),
            ("post", "/optimize"),
            ("post", "/optimize/legacy"),
            ("post", "/ai/chat"),
            ("post", "/train"),
            ("post", "/ai/sync-training-data"),
            ("post", "/ai/scenarios/run-from-db"),
        }
        for method, path in sorted(protected):
            with self.subTest(method=method, path=path):
                self.assertTrue(has_admin_route_guard(source, method, path))

    def test_password_reset_debug_code_is_opt_in_and_guess_limited(self):
        source, handlers = parse_functions(API_SOURCE)
        forgot = ast.get_source_segment(source, handlers["auth_forgot"])
        reset = ast.get_source_segment(source, handlers["auth_reset"])
        self.assertIn("NEVZ_ALLOW_DEBUG_PASSWORD_RESET", forgot)
        self.assertIn("status_code=503", forgot)
        self.assertIn('rec["attempts"]', reset)
        self.assertIn(">= 5", reset)

    def test_password_changes_revoke_other_sessions_and_resets_revoke_all(self):
        auth_source, auth_handlers = parse_functions(AUTH_SOURCE)
        change = ast.get_source_segment(auth_source, auth_handlers["change_password"])
        self.assertIn("revoke_user_sessions", change)
        self.assertIn('except_token=getattr(credentials, "credentials", None)', change)

        api_source, api_handlers = parse_functions(API_SOURCE)
        reset = ast.get_source_segment(api_source, api_handlers["auth_reset"])
        self.assertIn('revoke_user_sessions(rec["id"])', reset)


if __name__ == "__main__":
    unittest.main()
