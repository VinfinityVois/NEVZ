import json
import tempfile
import unittest
from pathlib import Path

from production.plan_store import (
    CalendarPlanStoreError,
    get_calendar_plan_snapshot,
    list_calendar_plan_snapshots,
    load_latest_calendar_plan,
    save_calendar_plan,
)


class CalendarPlanStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "production_schedule_plans.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_save_load_latest_and_list_snapshots(self):
        first = save_calendar_plan(
            self.path,
            {"calendar_aware": True, "start": "2026-12-14T08:00:00", "end": "2026-12-14T16:00:00", "tasks": [{"id": "A"}]},
            {"timezone": "Europe/Moscow"},
        )
        second = save_calendar_plan(
            self.path,
            {"calendar_aware": True, "start": "2026-12-15T08:00:00", "end": "2026-12-15T16:00:00", "tasks": [{"id": "B"}, {"id": "C"}]},
            {"timezone": "Europe/Moscow"},
        )
        latest = load_latest_calendar_plan(self.path)
        self.assertEqual(second["id"], latest["id"])
        self.assertEqual("B", latest["plan"]["tasks"][0]["id"])
        self.assertEqual(first["id"], get_calendar_plan_snapshot(self.path, first["id"])["id"])
        history = list_calendar_plan_snapshots(self.path)
        self.assertEqual([second["id"], first["id"]], [item["id"] for item in history])
        self.assertEqual(2, history[0]["task_count"])

    def test_history_is_bounded_to_twenty_snapshots(self):
        saved = []
        for index in range(22):
            saved.append(save_calendar_plan(
                self.path,
                {"calendar_aware": True, "tasks": [{"id": str(index)}]},
                {"sequence": index},
            ))
        history = list_calendar_plan_snapshots(self.path)
        self.assertEqual(20, len(history))
        self.assertEqual(saved[-1]["id"], history[0]["id"])
        self.assertIsNone(get_calendar_plan_snapshot(self.path, saved[0]["id"]))

    def test_invalid_plan_and_non_finite_values_are_rejected(self):
        with self.assertRaises(CalendarPlanStoreError):
            save_calendar_plan(self.path, {"tasks": "not-a-list"})
        with self.assertRaises(CalendarPlanStoreError):
            save_calendar_plan(self.path, {"tasks": []}, metadata=[])
        with self.assertRaises(CalendarPlanStoreError):
            save_calendar_plan(self.path, {"tasks": [{"duration": float("nan")}]})

    def test_corrupt_archive_is_not_silently_overwritten(self):
        self.path.write_text("{not-json", encoding="utf-8")
        with self.assertRaises(CalendarPlanStoreError):
            save_calendar_plan(self.path, {"tasks": []})
        self.assertEqual("{not-json", self.path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
