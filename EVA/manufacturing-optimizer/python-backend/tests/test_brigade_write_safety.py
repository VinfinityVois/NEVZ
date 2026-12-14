"""Regression tests for administrator brigade write validation and transactions."""
import ast
import math
import unittest
from pathlib import Path

from brigade_write_safety import (
    BrigadeWriteValidationError,
    validate_brigade_payload,
)


BACKEND = Path(__file__).resolve().parents[1]
API = BACKEND / "api.py"


class BrigadePayloadValidationTests(unittest.TestCase):
    def test_create_normalizes_name_and_applies_compatible_defaults(self):
        payload = validate_brigade_payload({"name": "  Сборка  "}, creating=True)
        self.assertEqual(payload, {
            "name": "Сборка",
            "description": "",
            "max_capacity": 10,
            "efficiency_rating": 1.0,
            "importance": "medium",
        })

    def test_create_accepts_importance_from_existing_admin_form(self):
        payload = validate_brigade_payload({
            "name": "Сборка",
            "importance": "critical",
            "max_capacity": 12,
            "efficiency_rating": 1.25,
        }, creating=True)
        self.assertEqual(payload["importance"], "critical")
        self.assertEqual(payload["max_capacity"], 12)
        self.assertEqual(payload["efficiency_rating"], 1.25)

    def test_blank_or_overlong_name_is_rejected(self):
        for name in ("", "   ", "x" * 121, None):
            with self.subTest(name=name):
                with self.assertRaises(BrigadeWriteValidationError):
                    validate_brigade_payload({"name": name}, creating=True)

    def test_capacity_must_be_integer_in_supported_range(self):
        for capacity in (True, 0, 51, 2.5, "10", None):
            with self.subTest(capacity=capacity):
                with self.assertRaises(BrigadeWriteValidationError):
                    validate_brigade_payload({"max_capacity": capacity}, creating=True)

    def test_efficiency_must_be_finite_number_between_zero_and_two(self):
        for rating in (True, float("nan"), float("inf"), float("-inf"), -0.01, 2.01, "1.0"):
            with self.subTest(rating=rating):
                with self.assertRaises(BrigadeWriteValidationError):
                    validate_brigade_payload({"efficiency_rating": rating}, creating=True)

    def test_importance_must_be_supported_value(self):
        for importance in ("urgent", "", None, 1):
            with self.subTest(importance=importance):
                with self.assertRaises(BrigadeWriteValidationError):
                    validate_brigade_payload({"importance": importance}, creating=True)

    def test_unknown_and_calculated_fields_are_rejected(self):
        for payload in ({"unexpected": 1}, {"current_load": 20}):
            with self.subTest(payload=payload):
                with self.assertRaises(BrigadeWriteValidationError):
                    validate_brigade_payload(payload, creating=False)

    def test_update_requires_at_least_one_field_and_preserves_partial_semantics(self):
        with self.assertRaises(BrigadeWriteValidationError):
            validate_brigade_payload({}, creating=False)
        self.assertEqual(
            validate_brigade_payload({"description": "Новое описание"}),
            {"description": "Новое описание"},
        )

    def test_description_is_string_and_has_length_limit(self):
        for description in (1, "x" * 2001):
            with self.subTest(description_type=type(description).__name__):
                with self.assertRaises(BrigadeWriteValidationError):
                    validate_brigade_payload({"description": description}, creating=True)


class BrigadeApiTransactionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = API.read_text(encoding="utf-8")
        tree = ast.parse(cls.source)
        cls.functions = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

    def test_create_uses_validated_payload_and_atomic_write(self):
        segment = ast.get_source_segment(self.source, self.functions["create_brigade"])
        self.assertIn("validate_brigade_payload(brigade, creating=True)", segment)
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
        self.assertIn("payload[\"importance\"]", segment)
        self.assertIn("conn.rollback()", segment)
        self.assertIn("finally:", segment)
        self.assertIn("conn.close()", segment)
        self.assertIn("status_code=409", segment)

    def test_update_checks_existence_and_uses_atomic_write(self):
        segment = ast.get_source_segment(self.source, self.functions["update_brigade"])
        self.assertIn("validate_brigade_payload(data, creating=False)", segment)
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
        self.assertIn('SELECT id FROM brigades WHERE id = ?', segment)
        self.assertIn("status_code=404", segment)
        self.assertIn("conn.rollback()", segment)
        self.assertIn("finally:", segment)
        self.assertIn("conn.close()", segment)
        self.assertNotIn('"current_load"', segment)


if __name__ == "__main__":
    unittest.main()
