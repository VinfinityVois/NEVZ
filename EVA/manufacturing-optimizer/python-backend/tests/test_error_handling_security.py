"""Regression checks preventing internal exception details from leaking via API responses."""
import ast
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
API_SOURCE = BACKEND / "api.py"


class ErrorHandlingSecurityTests(unittest.TestCase):
    def test_unhandled_exceptions_are_logged_but_not_returned_to_clients(self):
        source = API_SOURCE.read_text(encoding="utf-8")
        tree = ast.parse(source)
        handler = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "global_exception_handler"
        )
        segment = ast.get_source_segment(source, handler)

        self.assertIn('logging.getLogger("nevz.api").error', segment)
        self.assertIn("exc_info=", segment)
        self.assertIn('"Внутренняя ошибка сервера"', segment)
        self.assertNotIn("str(exc)", segment)
        self.assertNotIn("detail=f", segment)
        self.assertIn("status_code=500", segment)


if __name__ == "__main__":
    unittest.main()
