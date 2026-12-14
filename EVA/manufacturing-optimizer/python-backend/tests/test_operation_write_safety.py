"""Tests for validation of ordinary operation API writes."""
import unittest

from operation_write_safety import (
    OperationWriteValidationError,
    validate_operation_write,
)


def operation(number, **overrides):
    data = {
        "id": None,
        "op_number": number,
        "post": 1,
        "prev_ops": [],
        "next_ops": [],
        "name": f"Operation {number}",
        "labor_hours": 2.0,
        "people_count": 1,
        "duration": 2.0,
        "brigade_id": 10,
        "time_reserve": 0.0,
        "status": "pending",
        "priority": "medium",
        "start_date": "2026-01-01",
        "end_date": "2026-01-02",
        "actual_start": None,
        "actual_end": None,
    }
    data.update(overrides)
    return data


class OperationWriteValidationTests(unittest.TestCase):
    def test_accepts_valid_operation(self):
        validate_operation_write(operation(2), [], {10})

    def test_rejects_post_outside_six_post_model(self):
        with self.assertRaisesRegex(OperationWriteValidationError, "Пост"):
            validate_operation_write(operation(2, post=7), [], {10})

    def test_rejects_unknown_brigade(self):
        with self.assertRaisesRegex(OperationWriteValidationError, "бригада"):
            validate_operation_write(operation(2, brigade_id=999), [], {10})

    def test_rejects_non_finite_or_negative_duration(self):
        for value in (float("inf"), float("nan"), -0.1):
            with self.subTest(value=value):
                with self.assertRaises(OperationWriteValidationError):
                    validate_operation_write(operation(2, duration=value), [], {10})

    def test_rejects_invalid_status_and_priority(self):
        for field, value in (("status", "root"), ("priority", "urgent")):
            with self.subTest(field=field):
                with self.assertRaises(OperationWriteValidationError):
                    validate_operation_write(operation(2, **{field: value}), [], {10})

    def test_rejects_invalid_date_order(self):
        with self.assertRaisesRegex(OperationWriteValidationError, "раньше"):
            validate_operation_write(
                operation(2, start_date="2026-03-10", end_date="2026-03-01"), [], {10}
            )

    def test_rejects_missing_dependency(self):
        with self.assertRaisesRegex(OperationWriteValidationError, "отсутствующую"):
            validate_operation_write(operation(2, prev_ops=[99]), [], {10})

    def test_rejects_self_dependency_and_cycles(self):
        with self.assertRaises(OperationWriteValidationError):
            validate_operation_write(operation(2, next_ops=[2]), [], {10})

        existing = [
            {"id": 1, "op_number": 1, "prev_ops": [], "next_ops": [2]},
        ]
        with self.assertRaisesRegex(OperationWriteValidationError, "цикл"):
            validate_operation_write(
                operation(2, next_ops=[1]), existing, {10}
            )

    def test_rejects_duplicate_number_but_allows_current_record_on_update(self):
        existing = [
            {"id": 1, "op_number": 1, "prev_ops": [], "next_ops": []},
        ]
        with self.assertRaisesRegex(OperationWriteValidationError, "уже существует"):
            validate_operation_write(operation(1), existing, {10})
        validate_operation_write(
            operation(1, id=1, name="Updated"), existing, {10}, exclude_operation_id=1
        )

    def test_legacy_post_values_on_unmodified_operations_do_not_block_writes(self):
        existing = [
            {"id": 1, "op_number": 1, "post": 10, "prev_ops": [], "next_ops": [2]},
        ]
        validate_operation_write(
            operation(2, prev_ops=[1]), existing, {10}
        )


if __name__ == "__main__":
    unittest.main()
