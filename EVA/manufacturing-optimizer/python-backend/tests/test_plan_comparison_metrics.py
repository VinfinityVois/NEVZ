import unittest

from ai.plan_compare import compare_plans, extract_plan_metrics


class PlanComparisonMetricsTests(unittest.TestCase):
    def test_extracts_metrics_for_all_six_posts(self):
        plan = {
            "total_duration_days": 4,
            "tasks": [
                {"id": "1", "post": 1, "start_day": 0, "end_day": 1, "duration": 1},
                {"id": "2", "post": 1, "start_day": 2, "end_day": 3, "duration": 1},
                {"id": "3", "post": 6, "start_day": 0, "end_day": 2, "duration": 2},
            ],
        }

        metrics = extract_plan_metrics(plan)

        self.assertEqual(len(metrics["posts"]), 6)
        post_1 = metrics["posts"][0]
        self.assertEqual(post_1["operations_count"], 2)
        self.assertEqual(post_1["scheduled_work_days"], 2)
        self.assertEqual(post_1["span_days"], 3)
        self.assertEqual(post_1["idle_days"], 1)
        self.assertAlmostEqual(post_1["utilization_pct"], 66.67, places=2)
        self.assertEqual(metrics["posts"][5]["operations_count"], 1)
        self.assertEqual(metrics["posts"][1]["operations_count"], 0)
        self.assertEqual(metrics["posts"][1]["idle_days"], 3)
        self.assertEqual(metrics["posts"][1]["utilization_pct"], 0)

    def test_iso_dates_are_compared_as_absolute_intervals(self):
        plan = {
            "tasks": [
                {"id": "a", "post": 1, "start": "2026-01-01T08:00:00", "end": "2026-01-01T16:00:00", "duration": 1 / 3},
                {"id": "b", "post": 1, "start": "2026-01-02T08:00:00", "end": "2026-01-02T16:00:00", "duration": 1 / 3},
            ],
        }

        post = extract_plan_metrics(plan)["posts"][0]

        self.assertAlmostEqual(post["span_days"], 1 + 1 / 3, places=4)
        self.assertAlmostEqual(post["idle_days"], 2 / 3, places=4)
        self.assertAlmostEqual(post["utilization_pct"], 50, places=2)

    def test_date_only_schedule_uses_full_calendar_days(self):
        plan = {
            "tasks": [
                {"id": "a", "post": 4, "start_date": "2026-01-01", "end_date": "2026-01-01", "duration": 1},
                {"id": "b", "post": 4, "start_date": "2026-01-03", "end_date": "2026-01-03", "duration": 1},
            ],
        }

        post = extract_plan_metrics(plan)["posts"][3]

        self.assertAlmostEqual(post["span_days"], 3, places=4)
        self.assertAlmostEqual(post["idle_days"], 1, places=4)
        self.assertAlmostEqual(post["utilization_pct"], 66.67, places=2)

    def test_missing_baseline_diagnostics_remain_unknown(self):
        metrics = extract_plan_metrics({
            "tasks": [{"id": "a", "post": 1, "duration": 1}],
        })

        self.assertIsNone(metrics["resource_conflicts_count"])
        self.assertIsNone(metrics["gaps_count"])
        self.assertIsNone(metrics["critical_tasks_count"])
        self.assertIsNone(metrics["zero_float_count"])

    def test_unknown_schedule_intervals_are_not_reported_as_zero_idle(self):
        metrics = extract_plan_metrics({
            "tasks": [{"id": "a", "post": 3, "duration": 2}],
        })

        post = metrics["posts"][2]
        self.assertIsNone(post["span_days"])
        self.assertIsNone(post["idle_days"])
        self.assertIsNone(post["utilization_pct"])
        self.assertFalse(post["intervals_known"])

    def test_partial_schedule_does_not_publish_incomplete_post_utilization(self):
        metrics = extract_plan_metrics({
            "tasks": [
                {"id": "scheduled", "post": 1, "start_day": 0, "end_day": 2, "duration": 2},
                {"id": "unscheduled", "post": 2, "duration": 1},
            ],
        })

        self.assertIsNone(metrics["posts"][0]["utilization_pct"])
        self.assertIsNone(metrics["posts"][0]["idle_days"])
        self.assertFalse(metrics["posts"][0]["intervals_known"])
        self.assertIsNone(metrics["posts"][1]["utilization_pct"])

    def test_zero_duration_is_not_replaced_by_another_metric(self):
        metrics = extract_plan_metrics({
            "total_duration_days": 0,
            "tasks": [],
        })
        self.assertEqual(metrics["project_duration_days"], 0)

    def test_comparison_includes_post_metrics_and_changed_assignments(self):
        before = {
            "total_duration_days": 5,
            "resource_conflicts_count": 0,
            "tasks": [
                {"id": "10", "post": 1, "brigade_id": "A", "start_day": 0, "end_day": 2, "duration": 2},
                {"id": "11", "post": 1, "brigade_id": "A", "start_day": 3, "end_day": 5, "duration": 2},
            ],
        }
        after = {
            "total_duration_days": 4,
            "resource_conflicts_count": 0,
            "tasks": [
                {"id": "10", "post": 2, "brigade_id": "B", "start_day": 0, "end_day": 2, "duration": 2},
                {"id": "11", "post": 1, "brigade_id": "A", "start_day": 2, "end_day": 4, "duration": 2},
            ],
        }

        result = compare_plans(before, after)

        self.assertTrue(result["success"])
        self.assertEqual(len(result["posts_comparison"]), 6)
        self.assertEqual(len(result["changed_operations"]), 2)
        self.assertEqual(result["changed_operations"][0]["task_id"], "10")
        self.assertIn("resource_conflicts_count", [row["metric"] for row in result["comparison"]])
        duration = next(row for row in result["comparison"] if row["metric"] == "project_duration_days")
        self.assertEqual(duration["improvement"], "better")
        self.assertEqual(duration["delta"], -1)

    def test_overdue_count_is_only_present_when_due_dates_exist(self):
        plan = {
            "tasks": [
                {"id": "late", "end": "2026-01-04T10:00:00", "due_date": "2026-01-03T10:00:00"},
                {"id": "on_time", "end": "2026-01-03T10:00:00", "due_date": "2026-01-03T10:00:00"},
            ],
        }
        metrics = extract_plan_metrics(plan)
        self.assertEqual(metrics["overdue_tasks_count"], 1)

        date_only = extract_plan_metrics({
            "tasks": [
                {"id": "same-day", "end": "2026-01-03", "due_date": "2026-01-03"},
                {"id": "next-day", "end": "2026-01-04", "due_date": "2026-01-03"},
            ],
        })
        self.assertEqual(date_only["overdue_tasks_count"], 1)

        unknown = extract_plan_metrics({"tasks": [{"id": "no-deadline", "end_day": 1}]})
        self.assertIsNone(unknown["overdue_tasks_count"])


if __name__ == "__main__":
    unittest.main()
