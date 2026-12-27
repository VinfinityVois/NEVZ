import unittest
from datetime import datetime

from ai.scheduler import build_optimization_comparison


class SourceSinkComparisonTests(unittest.TestCase):
    def test_comparison_reports_working_hours_and_saved_percent(self):
        start = datetime.fromisoformat("2026-12-01T00:00:00")
        result = build_optimization_comparison(
            start=start,
            project_end="2026-12-09T00:00:00",
            cpm_result={"project_duration_days": 10, "tasks": []},
            final_tasks=[{"id": 1, "ef": 8}],
            scheduled_tasks=[{"id": 1, "start": "2026-12-01", "end": "2026-12-09"}],
        )

        self.assertTrue(result["available"])
        self.assertEqual(result["baseline_duration_hours"], 80)
        self.assertEqual(result["optimized_duration_hours"], 64)
        self.assertEqual(result["saved_duration_hours"], 16)
        self.assertEqual(result["duration_unit"], "working_hours")
        self.assertEqual(result["hours_per_workday"], 8.0)
        self.assertEqual(result["saved_percent"], 20)
        self.assertEqual(result["source_at"], "2026-12-01T00:00:00")
        self.assertEqual(result["sink_before_at"], "2026-12-11T00:00:00")
        self.assertEqual(result["sink_after_at"], "2026-12-09T00:00:00")
        self.assertFalse(result["is_historical_baseline"])

    def test_comparison_falls_back_to_max_cpm_ef_when_duration_missing(self):
        result = build_optimization_comparison(
            start=datetime.fromisoformat("2026-12-01T00:00:00"),
            project_end="2026-12-04T00:00:00",
            cpm_result={"tasks": [{"ef": 4}, {"ef": 3}]},
            final_tasks=[{"ef": 3}],
            scheduled_tasks=[{"id": 1}],
        )

        self.assertTrue(result["available"])
        self.assertEqual(result["baseline_duration_days"], 4)
        self.assertEqual(result["optimized_duration_days"], 3)
        self.assertEqual(result["saved_duration_hours"], 8)

    def test_comparison_does_not_invent_baseline_without_scheduled_tasks(self):
        result = build_optimization_comparison(
            start=datetime.fromisoformat("2026-12-01T00:00:00"),
            project_end="2026-12-01T00:00:00",
            cpm_result={"project_duration_days": 5, "tasks": []},
            final_tasks=[],
            scheduled_tasks=[],
        )

        self.assertFalse(result["available"])
        self.assertIsNone(result["baseline_duration_hours"])
        self.assertIsNone(result["optimized_duration_hours"])
        self.assertIsNone(result["saved_duration_hours"])
        self.assertIsNone(result["sink_before_at"])
        self.assertIsNone(result["sink_after_at"])


if __name__ == "__main__":
    unittest.main()
