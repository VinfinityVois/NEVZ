"""Tests for brigade task and schedule write validation."""
import unittest

from brigade_task_write_safety import (
    BrigadeTaskValidationError,
    validate_task_payload,
)


class BrigadeTaskPayloadValidationTests(unittest.TestCase):
    def test_accepts_valid_brigade_task(self):
        validate_task_payload({
            "brigade_id": 3,
            "title": "Подготовить материалы",
            "description": "",
            "priority": "high",
            "task_type": "main",
            "assigned_worker_id": 12,
            "due_date": "2026-12-20",
            "estimated_hours": 3.5,
        }, creating=True)

    def test_accepts_valid_schedule_entry(self):
        validate_task_payload({
            "brigade_id": 3,
            "title": "Смена",
            "scheduled_date": "2026-12-15",
            "due_date": "2026-12-16",
            "priority": "medium",
            "assigned_worker_id": None,
            "estimated_hours": 8,
        }, creating=True, schedule=True)

    def test_create_requires_title_and_positive_brigade(self):
        for payload in (
            {"brigade_id": 1, "title": " "},
            {"brigade_id": 0, "title": "Task"},
            {"brigade_id": True, "title": "Task"},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(BrigadeTaskValidationError):
                    validate_task_payload(payload, creating=True)

    def test_rejects_invalid_worker_ids(self):
        for worker_id in (True, 0, -4, 1.5, "12"):
            with self.subTest(worker_id=worker_id):
                with self.assertRaises(BrigadeTaskValidationError):
                    validate_task_payload({"assigned_worker_id": worker_id}, creating=False)

    def test_rejects_invalid_priority_status_and_task_type(self):
        invalid = (
            {"priority": "urgent"},
            {"status": "cancelled"},
            {"task_type": ""},
        )
        for payload in invalid:
            with self.subTest(payload=payload):
                with self.assertRaises(BrigadeTaskValidationError):
                    validate_task_payload(payload, creating=False)

    def test_rejects_negative_and_non_finite_hours(self):
        for value in (-1, float("inf"), float("nan"), True, "bad"):
            with self.subTest(value=value):
                with self.assertRaises(BrigadeTaskValidationError):
                    validate_task_payload({"estimated_hours": value}, creating=False)

    def test_rejects_bad_dates_and_due_before_schedule(self):
        for payload in (
            {"due_date": "20261220"},
            {"scheduled_date": "2026-12-20", "due_date": "2026-12-19"},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(BrigadeTaskValidationError):
                    validate_task_payload(payload, creating=False, schedule=True)

    def test_schedule_create_requires_scheduled_date(self):
        with self.assertRaisesRegex(BrigadeTaskValidationError, "обязательна"):
            validate_task_payload({"title": "Shift"}, creating=True, schedule=True)

    def test_rejects_oversized_text_and_unknown_fields(self):
        with self.assertRaises(BrigadeTaskValidationError):
            validate_task_payload({"title": "x" * 201}, creating=True)
        with self.assertRaises(BrigadeTaskValidationError):
            validate_task_payload({"worker_role": "admin"}, creating=False)


class BrigadeTaskApiIntegrationTests(unittest.TestCase):
    def _handler(self, name):
        import ast
        from pathlib import Path

        backend = Path(__file__).resolve().parents[1]
        source = (backend / "api.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        node = next(
            item for item in ast.walk(tree)
            if isinstance(item, ast.AsyncFunctionDef) and item.name == name
        )
        return ast.get_source_segment(source, node)

    def test_all_task_and_schedule_mutations_use_immediate_transactions(self):
        for name in (
            "create_brigade_task", "update_brigade_task", "delete_brigade_task",
            "assign_task_to_worker", "create_schedule_task", "update_schedule_task",
            "delete_schedule_task",
        ):
            with self.subTest(handler=name):
                segment = self._handler(name)
                self.assertIn('conn.execute("BEGIN IMMEDIATE")', segment)
                self.assertIn("conn.rollback()", segment)
                self.assertIn("conn.close()", segment)

    def test_create_and_update_routes_call_payload_validation(self):
        for name in (
            "create_brigade_task", "update_brigade_task",
            "create_schedule_task", "update_schedule_task",
        ):
            with self.subTest(handler=name):
                self.assertIn("validate_task_payload", self._handler(name))

    def test_worker_assignment_is_checked_inside_write_transaction(self):
        for name in ("create_brigade_task", "update_brigade_task",
                     "assign_task_to_worker", "create_schedule_task",
                     "update_schedule_task"):
            with self.subTest(handler=name):
                segment = self._handler(name)
                self.assertIn("_validate_worker_in_brigade", segment)
                self.assertLess(
                    segment.index('conn.execute("BEGIN IMMEDIATE")'),
                    segment.index("_validate_worker_in_brigade"),
                )

    def test_worker_and_brigadier_permissions_remain_restricted(self):
        task_update = self._handler("update_brigade_task")
        schedule_update = self._handler("update_schedule_task")
        for segment in (task_update, schedule_update):
            self.assertIn('if role == "worker":', segment)
            self.assertIn('elif role == "brigadier":', segment)
            self.assertIn('{"status", "actual_hours"}', segment)

    def test_schedule_update_checks_due_date_against_persisted_schedule_date(self):
        segment = self._handler("update_schedule_task")
        self.assertIn("scheduled_date FROM brigade_schedule", segment)
        self.assertIn('validation_data["scheduled_date"] = row[2]', segment)


if __name__ == "__main__":
    unittest.main()
