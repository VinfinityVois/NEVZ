import unittest

from production.live_simulator import LiveProductionSimulator


class LiveProductionSimulatorTests(unittest.TestCase):
    def setUp(self):
        self.sim = LiveProductionSimulator()
        self.plan = {
            "tasks": [
                {"id": "T1", "op_number": 1, "name": "Подготовка", "duration_hours": 0.05, "post": 1, "brigade_id": "B1", "dependencies": []},
                {"id": "T2", "op_number": 2, "name": "Сборка", "duration_hours": 0.05, "post": 1, "brigade_id": "B1", "dependencies": ["T1"]},
                {"id": "T3", "op_number": 3, "name": "Сварка", "duration_hours": 0.05, "post": 2, "brigade_id": "B2", "dependencies": []},
            ],
            "brigades": [{"id": "B1", "name": "Бригада 1"}, {"id": "B2", "name": "Бригада 2"}],
        }

    def test_dependencies_and_resource_occupancy(self):
        state = self.sim.start(self.plan, speed=60)
        self.assertEqual(state["counts"]["in_progress"], 2)
        task2 = next(task for task in state["tasks"] if task["id"] == "T2")
        self.assertEqual(task2["status"], "pending")
        self.sim.pause()
        state = self.sim.step(3)
        task1 = next(task for task in state["tasks"] if task["id"] == "T1")
        task2 = next(task for task in state["tasks"] if task["id"] == "T2")
        self.assertEqual(task1["status"], "completed")
        self.assertEqual(task2["status"], "in_progress")

    def test_post_failure_blocks_new_assignment(self):
        self.sim.start(self.plan, speed=60)
        self.sim.pause()
        state = self.sim.inject_event("post_failure", "1", 60)
        self.assertEqual(state["posts"][0]["status"], "maintenance")
        self.assertTrue(state["database_is_untouched"])

    def test_simulation_does_not_mutate_source_plan(self):
        original = self.plan["tasks"][0]["status"] if "status" in self.plan["tasks"][0] else None
        self.sim.start(self.plan)
        self.sim.step(1) if self.sim.pause() else None
        current = self.plan["tasks"][0]["status"] if "status" in self.plan["tasks"][0] else None
        self.assertEqual(original, current)

    def test_invalid_speed_is_rejected(self):
        with self.assertRaises(ValueError):
            self.sim.start(self.plan, speed=7)

    def test_post_failure_pauses_active_operation_until_recovery(self):
        self.sim.start(self.plan, speed=60)
        self.sim.pause()
        self.sim.inject_event("post_failure", "1", 2)
        before = next(task for task in self.sim.snapshot()["tasks"] if task["id"] == "T1")
        self.sim.step(2)
        after = next(task for task in self.sim.snapshot()["tasks"] if task["id"] == "T1")
        self.assertEqual(before["remaining_minutes"], after["remaining_minutes"])
        self.assertEqual(after["status"], "in_progress")
        self.sim.step(3)
        finished = next(task for task in self.sim.snapshot()["tasks"] if task["id"] == "T1")
        self.assertEqual(finished["status"], "completed")

    def test_material_delay_pauses_an_active_operation(self):
        self.sim.start(self.plan, speed=60)
        self.sim.pause()
        self.sim.inject_event("material_delay", "T1", 2)
        before = next(task for task in self.sim.snapshot()["tasks"] if task["id"] == "T1")
        self.sim.step(2)
        after = next(task for task in self.sim.snapshot()["tasks"] if task["id"] == "T1")
        self.assertEqual(before["remaining_minutes"], after["remaining_minutes"])
        self.assertEqual(after["status"], "in_progress")

    def test_snapshot_is_detached_from_internal_state(self):
        state = self.sim.start(self.plan, speed=60)
        state["tasks"][0]["remaining_minutes"] = -999
        fresh = self.sim.snapshot()
        self.assertGreater(fresh["tasks"][0]["remaining_minutes"], 0)

    def test_snapshot_contains_six_shift_load_buckets(self):
        plan = {
            "tasks": [
                {"id": f"T{i}", "op_number": i, "name": f"Операция {i}",
                 "duration_hours": 2, "post": (i - 1) % 6 + 1,
                 "brigade_id": str((i - 1) % 6 + 1), "shift_id": f"S{(i - 1) % 6 + 1}",
                 "dependencies": []}
                for i in range(1, 7)
            ],
            "brigades": [{"id": str(i), "name": f"Бригада {i}"} for i in range(1, 7)],
        }
        state = self.sim.start(plan)
        self.assertEqual(len(state["shifts"]), 6)
        self.assertTrue(all(item["operations_total"] == 1 for item in state["shifts"]))

    def test_snapshot_exposes_virtual_state_for_all_operations(self):
        plan = {
            "tasks": [
                {"id": f"T{i}", "op_number": i, "name": f"Операция {i}",
                 "duration_hours": 1, "post": (i - 1) % 6 + 1,
                 "brigade_id": str((i - 1) % 6 + 1), "dependencies": []}
                for i in range(1, 151)
            ],
            "brigades": [{"id": str(i), "name": f"Бригада {i}"} for i in range(1, 7)],
        }
        state = self.sim.start(plan)
        self.assertEqual(state["tasks_visible"], 120)
        self.assertEqual(len(state["tasks"]), 120)
        self.assertEqual(len(state["task_states"]), 150)
        first = next(item for item in state["task_states"] if item["op_number"] == 1)
        self.assertEqual(first["status"], "in_progress")
        self.assertIn("progress", first)
        self.assertIn("remaining_minutes", first)
        self.assertTrue(state["database_is_untouched"])

    def test_duration_days_are_converted_to_eight_hour_workdays(self):
        state = self.sim.start({
            "tasks": [{"id": "T1", "op_number": 1, "duration_days": 0.5}],
            "brigades": [],
        })
        task = next(item for item in state["task_states"] if item["id"] == "T1")
        self.assertEqual(task["remaining_minutes"], 240.0)

    def test_auto_events_are_scheduled_and_reported(self):
        state = self.sim.start(self.plan, speed=600, auto_events=True)
        self.assertTrue(state["automatic_events"])
        self.sim.pause()
        state = self.sim.step(241)
        self.assertTrue(any(event["type"] == "auto_post_failure" for event in state["events"]))


if __name__ == "__main__":
    unittest.main()
