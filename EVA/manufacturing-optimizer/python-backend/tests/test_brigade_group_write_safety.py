"""Regression tests for brigade-group validation and relational integrity."""
import ast
import unittest
from pathlib import Path

from brigade_group_write_safety import (
    BrigadeGroupWriteValidationError,
    validate_brigade_group_payload,
)


BACKEND = Path(__file__).resolve().parents[1]
API = BACKEND / "api.py"


class BrigadeGroupPayloadTests(unittest.TestCase):
    def test_create_requires_and_normalizes_name(self):
        self.assertEqual(
            validate_brigade_group_payload({"name": "  Северный участок  "}, creating=True),
            {"description": "", "name": "Северный участок"},
        )

    def test_create_preserves_description(self):
        self.assertEqual(
            validate_brigade_group_payload(
                {"name": "Группа 1", "description": "Описание"},
                creating=True,
            ),
            {"description": "Описание", "name": "Группа 1"},
        )

    def test_blank_missing_and_overlong_names_are_rejected(self):
        for payload in ({}, {"name": ""}, {"name": "  "}, {"name": None}, {"name": "x" * 121}):
            with self.subTest(payload=payload):
                with self.assertRaises(BrigadeGroupWriteValidationError):
                    validate_brigade_group_payload(payload, creating=True)

    def test_description_type_and_length_are_validated(self):
        for description in (1, [], "x" * 2001):
            with self.subTest(description_type=type(description).__name__):
                with self.assertRaises(BrigadeGroupWriteValidationError):
                    validate_brigade_group_payload(
                        {"name": "Группа", "description": description},
                        creating=True,
                    )

    def test_update_is_partial_and_empty_update_is_rejected(self):
        self.assertEqual(
            validate_brigade_group_payload({"description": "Новое описание"}),
            {"description": "Новое описание"},
        )
        with self.assertRaises(BrigadeGroupWriteValidationError):
            validate_brigade_group_payload({}, creating=False)

    def test_unknown_fields_are_rejected(self):
        with self.assertRaises(BrigadeGroupWriteValidationError):
            validate_brigade_group_payload({"name": "Группа", "brigades": [1]})

    def test_null_description_normalizes_to_empty_string(self):
        self.assertEqual(
            validate_brigade_group_payload({"description": None}),
            {"description": ""},
        )


class BrigadeGroupApiSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = API.read_text(encoding="utf-8")
        tree = ast.parse(cls.source)
        cls.functions = {
            node.name: node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

    def segment(self, name):
        return ast.get_source_segment(self.source, self.functions[name])

    def test_create_validates_and_uses_transaction(self):
        code = self.segment("create_brigade_group")
        self.assertIn("validate_brigade_group_payload(data, creating=True)", code)
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', code)
        self.assertIn("COLLATE NOCASE", code)
        self.assertIn("status_code=409", code)
        self.assertIn("conn.rollback()", code)
        self.assertIn("conn.close()", code)

    def test_update_checks_group_and_duplicate_name(self):
        code = self.segment("update_brigade_group")
        self.assertIn("validate_brigade_group_payload(data, creating=False)", code)
        self.assertIn('SELECT id FROM brigade_groups WHERE id = ?', code)
        self.assertIn("status_code=404", code)
        self.assertIn("COLLATE NOCASE", code)
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', code)
        self.assertIn("conn.rollback()", code)
        self.assertIn("conn.close()", code)

    def test_delete_removes_membership_only_and_preserves_brigades(self):
        code = self.segment("delete_brigade_group")
        self.assertIn("DELETE FROM brigade_group_members WHERE group_id = ?", code)
        self.assertIn("DELETE FROM brigade_groups WHERE id = ?", code)
        self.assertNotIn("DELETE FROM brigades", code)
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', code)
        self.assertIn("status_code=404", code)

    def test_add_membership_validates_both_records_and_duplicate(self):
        code = self.segment("add_brigade_to_group")
        self.assertIn("SELECT id FROM brigade_groups WHERE id = ?", code)
        self.assertIn("SELECT id FROM brigades WHERE id = ?", code)
        self.assertIn("SELECT 1 FROM brigade_group_members", code)
        self.assertIn("status_code=409", code)
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', code)
        self.assertIn("conn.rollback()", code)

    def test_remove_membership_checks_relation_and_does_not_delete_brigade(self):
        code = self.segment("remove_brigade_from_group")
        self.assertIn("cursor.rowcount == 0", code)
        self.assertIn("status_code=404", code)
        self.assertNotIn("DELETE FROM brigades", code)
        self.assertIn('conn.execute("BEGIN IMMEDIATE")', code)
        self.assertIn("conn.rollback()", code)

    def test_group_brigades_read_checks_group_exists(self):
        code = self.segment("get_group_brigades")
        self.assertIn("SELECT id FROM brigade_groups WHERE id = ?", code)
        self.assertIn("status_code=404", code)
        self.assertIn("finally:", code)
        self.assertIn("conn.close()", code)


if __name__ == "__main__":
    unittest.main()
