"""Regression checks for legacy CSV routes that previously replaced the whole database."""
import ast
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
API_SOURCE = BACKEND / "api.py"


class CsvImportSafetyTests(unittest.TestCase):
    def test_legacy_csv_routes_are_disabled_without_side_effects(self):
        source = API_SOURCE.read_text(encoding="utf-8")
        tree = ast.parse(source)
        handlers = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

        for name in ("import_csv_api", "import_csv_direct"):
            with self.subTest(handler=name):
                self.assertIn(name, handlers)
                segment = ast.get_source_segment(source, handlers[name])
                self.assertIn("status_code=410", segment)
                self.assertNotIn("import_from_csv", segment)
                self.assertNotIn("open(", segment)
                self.assertNotIn("file.read(", segment)

    def test_safe_operations_import_remains_available_and_admin_only(self):
        source = API_SOURCE.read_text(encoding="utf-8")
        tree = ast.parse(source)
        route = next(
            dec
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "import_excel"
            for dec in node.decorator_list
            if isinstance(dec, ast.Call)
            and isinstance(dec.func, ast.Attribute)
            and dec.func.attr == "post"
            and dec.args
            and isinstance(dec.args[0], ast.Constant)
            and dec.args[0].value == "/import-excel"
        )
        self.assertIn("require_admin", ast.unparse(route))


if __name__ == "__main__":
    unittest.main()
