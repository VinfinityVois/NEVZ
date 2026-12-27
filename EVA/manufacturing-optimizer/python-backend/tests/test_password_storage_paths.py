"""Static checks that all known password-write paths hash credentials."""
import ast
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
API = BACKEND / "api.py"
AUTH = BACKEND / "auth_api.py"
DB_UNIFIED = BACKEND / "db_unified.py"
CORE_DB = BACKEND / "core" / "database.py"
WORKER_JS = ROOT / "electron-app" / "renderer" / "js" / "worker" / "worker-main.js"
BRIGADIER_JS = ROOT / "electron-app" / "renderer" / "js" / "brigadier" / "brigadier-main.js"
ADMIN_JS = ROOT / "electron-app" / "renderer" / "js" / "admin" / "admin-main.js"
LOGIN_HTML = ROOT / "electron-app" / "renderer" / "index.html"


def source_and_functions(path):
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    classes = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
    }
    return source, functions, classes


class PasswordStoragePathTests(unittest.TestCase):
    def test_api_password_writes_hash_before_storage(self):
        source, functions, _ = source_and_functions(API)
        for name in ("create_worker", "update_worker", "auth_reset"):
            with self.subTest(handler=name):
                self.assertIn(name, functions)
                segment = ast.get_source_segment(source, functions[name])
                self.assertIn("hash_password", segment)
        update = ast.get_source_segment(source, functions["update_worker"])
        self.assertIn('field == "password"', update)
        self.assertIn("hash_password(value)", update)
        self.assertIn("len(value) < 8", update)
        self.assertLess(update.index("hash_password(value)"), update.index("params.append(value)"))

    def test_authentication_migrates_legacy_passwords_and_hashes_changes(self):
        source, functions, classes = source_and_functions(AUTH)
        login = ast.get_source_segment(source, functions["login"])
        change = ast.get_source_segment(source, functions["change_password"])
        self.assertIn("needs_rehash(stored_password)", login)
        self.assertIn("hash_password(password)", login)
        self.assertIn("verify_password(body.old_password", change)
        self.assertIn("hash_password(body.new_password)", change)
        password_model = ast.get_source_segment(source, classes["PasswordChange"])
        self.assertIn("min_length=8", password_model)

    def test_database_seed_and_repository_creation_hash_passwords(self):
        seed_source = DB_UNIFIED.read_text(encoding="utf-8")
        core_source, functions, _ = source_and_functions(CORE_DB)
        self.assertIn("hash_password", seed_source)
        self.assertIn("secrets.token_urlsafe(24)", seed_source)
        self.assertNotIn('hash_password("admin123")', seed_source)
        api_source, api_functions, _ = source_and_functions(API)
        self.assertIn("from db_unified import init_db, migrate_db, get_db, seed_database", api_source)
        lifespan = ast.get_source_segment(api_source, api_functions["lifespan"])
        self.assertIn("seed_database()", lifespan)
        core_create = ast.get_source_segment(core_source, functions["create_worker"])
        self.assertIn("hash_password(password)", core_create)
        self.assertIn("8 <= len(password) <= 1024", core_create)

    def test_admin_worker_form_hashes_are_not_logged_and_validate_length(self):
        admin = ADMIN_JS.read_text(encoding="utf-8")
        self.assertIn("password: data.password ? '[REDACTED]' : undefined", admin)
        self.assertIn("pass.length < 8", admin)
        self.assertIn("hash_password", API.read_text(encoding="utf-8"))

    def test_worker_and_brigadier_password_change_flows_match_backend(self):
        worker = WORKER_JS.read_text(encoding="utf-8")
        brigadier = BRIGADIER_JS.read_text(encoding="utf-8")
        self.assertIn("API + '/auth/password'", worker)
        self.assertIn("old_password: oldPassword", worker)
        self.assertIn("new_password: newPassword", worker)
        self.assertIn("newPassword.length < 8", worker)
        self.assertIn("newPassword !== repeatedPassword", worker)
        self.assertIn("Authorization: 'Bearer ' + auth.token", worker)
        self.assertIn("API + '/auth/password'", brigadier)
        self.assertIn("old_password: oldP", brigadier)
        self.assertIn("newP.length < 8", brigadier)

    def test_password_reset_form_matches_eight_character_minimum(self):
        html = LOGIN_HTML.read_text(encoding="utf-8")
        self.assertIn("минимум 8 символов", html)
        self.assertIn("np.length < 8", html)


if __name__ == "__main__":
    unittest.main()
