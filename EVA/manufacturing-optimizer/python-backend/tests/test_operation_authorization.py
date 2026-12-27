"""Static regression checks for operation role and brigade authorization."""
import ast
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
API_SOURCE = BACKEND / "api.py"
WORKER_JS = BACKEND.parent / "electron-app" / "renderer" / "js" / "worker" / "worker-main.js"
BRIGADIER_JS = BACKEND.parent / "electron-app" / "renderer" / "js" / "brigadier" / "brigadier-main.js"

AUTHENTICATED_ANALYTICS = {
    ("get", "/operations/by-post"),
    ("get", "/operations/status-summary"),
    ("get", "/operations/network"),
    ("get", "/operations/network-d3"),
    ("get", "/operations/statistics"),
    ("get", "/operations/critical-path"),
    ("get", "/operations/critical-path-detailed"),
    ("get", "/operations/posts"),
    ("get", "/operations/debug-relations"),
    ("post", "/calculate-cpm"),
    ("post", "/operations/{op_number}/optimize"),
}


def parse_api():
    source = API_SOURCE.read_text(encoding="utf-8")
    return source, ast.parse(source)


def functions(tree):
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def route_decorators(tree):
    result = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                continue
            if not isinstance(dec.func.value, ast.Name) or dec.func.value.id != "app":
                continue
            if not dec.args or not isinstance(dec.args[0], ast.Constant):
                continue
            result[(dec.func.attr.lower(), dec.args[0].value)] = dec
    return result


def has_session_dependency(node):
    for arg, default in zip(node.args.args[-len(node.args.defaults):], node.args.defaults):
        if arg.arg == "user" and isinstance(default, ast.Call):
            return (
                isinstance(default.func, ast.Name)
                and default.func.id == "Depends"
                and bool(default.args)
                and isinstance(default.args[0], ast.Name)
                and default.args[0].id == "get_current_user"
            )
    return False

def has_admin_dependency(decorator):
    return any(
        kw.arg == "dependencies"
        and isinstance(kw.value, ast.List)
        and any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "Depends"
            and call.args
            and isinstance(call.args[0], ast.Name)
            and call.args[0].id == "require_admin"
            for call in kw.value.elts
        )
        for kw in decorator.keywords
    )


class OperationAuthorizationTests(unittest.TestCase):
    def test_operation_read_and_write_handlers_require_session(self):
        _, tree = parse_api()
        funcs = functions(tree)
        for name in ("get_operations", "get_all_operations", "get_operation",
                     "create_operation", "update_operation", "get_operations_by_brigade"):
            with self.subTest(handler=name):
                self.assertIn(name, funcs)
                self.assertTrue(has_session_dependency(funcs[name]))

    def test_global_analytics_and_cpm_routes_are_admin_only(self):
        _, tree = parse_api()
        routes = route_decorators(tree)
        for route in sorted(AUTHENTICATED_ANALYTICS):
            with self.subTest(route=route):
                self.assertIn(route, routes)
                self.assertTrue(has_admin_dependency(routes[route]))

    def test_operation_delete_is_admin_only(self):
        _, tree = parse_api()
        dec = route_decorators(tree)[("delete", "/operations/{op_id}")]
        self.assertIn("require_admin", ast.unparse(dec))

    def test_brigade_scope_and_worker_status_restrictions_exist(self):
        source, tree = parse_api()
        funcs = functions(tree)
        helper = ast.get_source_segment(source, funcs["_require_brigade_role"])
        update = ast.get_source_segment(source, funcs["update_operation"])
        self.assertIn('role == "admin"', helper)
        # Brigadier is the baseline allowed role; workers are added only when
        # the caller explicitly enables allow_worker.
        self.assertIn('allowed_roles = {"brigadier"}', helper)
        self.assertIn('if allow_worker:', helper)
        self.assertIn('allowed_roles.add("worker")', helper)
        self.assertIn('if role not in allowed_roles:', helper)
        self.assertIn('own_brigade = user.get("brigade_id")', helper)
        self.assertIn('int(own_brigade) != int(brigade_id)', helper)
        self.assertIn('role == "worker"', update)
        self.assertIn('set(data) - {"status"}', update)
        self.assertIn('allowed_brigadier_fields = {"post", "name", "duration", "status", "brigade_id"}', update)
        self.assertIn('{"in_progress", "completed"}', update)
        self.assertIn("_require_brigade_role(user, current_brigade_id", update)

    def test_worker_and_brigadier_clients_attach_session_token(self):
        worker = WORKER_JS.read_text(encoding="utf-8")
        brigadier = BRIGADIER_JS.read_text(encoding="utf-8")
        self.assertIn("function workerSessionHeaders", worker)
        self.assertIn("Authorization: 'Bearer ' + auth.token", worker)
        self.assertIn("_workerNativeFetch", worker)
        self.assertIn("_brigadierNativeFetch", brigadier)
        self.assertIn("storage?.get?.('auth')?.token", brigadier)
        self.assertIn("headers.set('Authorization', 'Bearer ' + token)", brigadier)


    def test_bulk_operation_status_route_is_admin_only_and_transactional(self):
        source, tree = parse_api()
        routes = route_decorators(tree)
        route = ("post", "/operations/batch-status")
        self.assertIn(route, routes)
        self.assertTrue(has_admin_dependency(routes[route]))

        handler = functions(tree).get("update_operations_batch_status")
        self.assertIsNotNone(handler)
        segment = ast.get_source_segment(source, handler)
        for required in (
            'conn.execute("BEGIN IMMEDIATE")',
            "missing_ids",
            "conn.rollback()",
            "finally",
            "conn.close()",
            '"pending", "in_progress", "completed", "blocked"',
        ):
            with self.subTest(required=required):
                self.assertIn(required, segment)


if __name__ == "__main__":
    unittest.main()
