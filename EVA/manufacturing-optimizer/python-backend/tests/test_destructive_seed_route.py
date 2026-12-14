"""Regression tests for the destructive demo-data reset endpoint."""
import ast
import unittest
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[1]
API_SOURCE = BACKEND / "api.py"


class DestructiveSeedRouteTests(unittest.TestCase):
    def test_seed_test_data_is_disabled_before_database_access(self):
        source = API_SOURCE.read_text(encoding="utf-8")
        tree = ast.parse(source)
        handler = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "seed_test_data"
        )
        segment = ast.get_source_segment(source, handler)
        self.assertIn("status_code=410", segment)
        self.assertNotIn("get_db(", segment)
        self.assertNotIn("DELETE FROM", segment)
        self.assertNotIn("INSERT INTO", segment)

    def test_seed_test_data_route_remains_admin_only(self):
        source = API_SOURCE.read_text(encoding="utf-8")
        tree = ast.parse(source)
        route = next(
            node for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "seed_test_data"
        )
        decorator = route.decorator_list[0]
        self.assertIsInstance(decorator, ast.Call)
        self.assertEqual(ast.unparse(decorator.func), "app.post")
        self.assertEqual(ast.literal_eval(decorator.args[0]), "/seed-test-data")
        self.assertIn("Depends(require_admin)", ast.unparse(decorator))


if __name__ == "__main__":
    unittest.main()
