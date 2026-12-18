import unittest

from production.live_simulator import LiveProductionSimulator


class LiveProductionSimulatorTests(unittest.TestCase):
    def setUp(self):
        self.sim = LiveProductionSimulator()
        self.plan = {
            "tasks": [
                {"id": "T1", "op_number": 1, "name": "Подготовка", "duration_days": 0.05, "post": 1, "brigade_id": "B1", "dependencies": []},
                {"id": "T2", "op_number": 2, "name": "Сборка", "duration_days": 0.05, "post": 1, "brigade_id": "B1", "dependencies": ["T1"]},
                {"id": "T3", "op_number": 3, "name": "Сварка", "duration_days": 0.05, "post": 2, "brigade_id": "B2", "dependencies": []},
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


if __name__ == "__main__":
    unittest.main()
