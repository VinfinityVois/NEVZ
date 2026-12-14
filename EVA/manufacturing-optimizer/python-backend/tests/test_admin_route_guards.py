"""Static regression checks for admin-only legacy API routes."""
import ast
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
API_SOURCE = BACKEND / "api.py"
ADMIN_JS = BACKEND.parent / "electron-app" / "renderer" / "js" / "admin" / "admin-main.js"

ADMIN_ONLY_ROUTES = {
    ("post", "/brigades"), ("put", "/brigades/{brigade_id}"), ("delete", "/brigades/{brigade_id}"),
    ("post", "/brigade-groups"), ("put", "/brigade-groups/{group_id}"), ("delete", "/brigade-groups/{group_id}"),
    ("post", "/brigade-groups/{group_id}/add-brigade"), ("post", "/brigade-groups/{group_id}/remove-brigade"),
    ("post", "/workers"), ("put", "/workers/{worker_id}"), ("delete", "/workers/{worker_id}"),
    ("post", "/workers/transfer"), ("post", "/workers/assign-brigadier"),
    ("post", "/import-excel"), ("get", "/export-operations"),
    ("post", "/import-csv"), ("post", "/import-csv-direct"), ("post", "/seed-test-data"),
    ("post", "/notifications/send"), ("get", "/admin-requests"),
}

def route_guards():
    tree = ast.parse(API_SOURCE.read_text(encoding="utf-8"))
    found = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call):
                continue
            func = decorator.func
            if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Name) or func.value.id != "app":
                continue
            if not decorator.args or not isinstance(decorator.args[0], ast.Constant):
                continue
            method = func.attr.lower()
            if method in {"get", "post", "put", "patch", "delete"}:
                found[(method, decorator.args[0].value)] = {kw.arg for kw in decorator.keywords if kw.arg}
    return found

class AdminRouteGuardTests(unittest.TestCase):
    def test_all_admin_mutation_and_import_routes_require_admin(self):
        found = route_guards()
        for route in sorted(ADMIN_ONLY_ROUTES):
            with self.subTest(route=route):
                self.assertIn(route, found)
                self.assertIn("dependencies", found[route])
                self.assertIn("Depends(require_admin)", API_SOURCE.read_text(encoding="utf-8"))

    def test_api_imports_server_side_admin_dependency(self):
        source = API_SOURCE.read_text(encoding="utf-8")
        self.assertIn("require_admin", source)
        self.assertIn("LoginRequest", source)

    def test_shared_admin_client_attaches_session_headers(self):
        source = ADMIN_JS.read_text(encoding="utf-8")
        self.assertIn("options.headers = adminSessionHeaders(options.headers || {})", source)
        self.assertIn("Authorization: `Bearer ${auth.token}`", source)

if __name__ == "__main__":
    unittest.main()
