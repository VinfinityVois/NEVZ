import unittest

from production.model import (
    POST_IDS,
    ProductionModelError,
    ProductionPost,
    SixPostProductionModel,
    analyze_post_conflicts,
    apply_post_constraints,
    apply_resource_constraints,
    analyze_brigade_conflicts,
    calculate_resource_critical_path,
)


class SixPostProductionModelTests(unittest.TestCase):
    def test_default_model_contains_exactly_six_posts(self):
        model = SixPostProductionModel()
        self.assertEqual(tuple(post.id for post in model.posts), POST_IDS)

    def test_unassigned_operation_is_allowed(self):
        model = SixPostProductionModel()
        self.assertIsNone(model.validate_assignment(None))

    def test_out_of_range_post_is_rejected(self):
        model = SixPostProductionModel()
        for post_id in (0, 7, -1):
            with self.subTest(post_id=post_id):
                with self.assertRaises(ProductionModelError):
                    model.validate_assignment(post_id)

    def test_duplicate_post_is_rejected(self):
        posts = [ProductionPost(i, f"Пост {i}") for i in POST_IDS]
        posts.append(ProductionPost(1, "Дубликат"))
        with self.assertRaises(ProductionModelError):
            SixPostProductionModel(posts)

    def test_missing_post_is_rejected(self):
        posts = [ProductionPost(i, f"Пост {i}") for i in POST_IDS[:-1]]
        with self.assertRaises(ProductionModelError):
            SixPostProductionModel(posts)

    def test_disabled_post_cannot_be_assigned(self):
        posts = [ProductionPost(i, f"Пост {i}", is_active=(i != 3)) for i in POST_IDS]
        model = SixPostProductionModel(posts)
        with self.assertRaises(ProductionModelError):
            model.validate_assignment(3)

    def test_operation_type_restriction_is_enforced(self):
        posts = [
            ProductionPost(
                i,
                f"Пост {i}",
                allowed_operation_types=("assembly",) if i == 2 else (),
            )
            for i in POST_IDS
        ]
        model = SixPostProductionModel(posts)
        self.assertEqual(model.validate_assignment(2, "assembly").id, 2)
        with self.assertRaises(ProductionModelError):
            model.validate_assignment(2, "painting")

    def test_non_integer_post_is_rejected(self):
        model = SixPostProductionModel()
        with self.assertRaises(ProductionModelError):
            model.validate_assignment("2")

    def test_boolean_post_id_is_rejected(self):
        with self.assertRaises(ProductionModelError):
            ProductionPost(True, "Некорректный пост")

    def test_non_finite_post_capacity_is_rejected(self):
        for capacity in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(capacity=capacity):
                with self.assertRaises(ProductionModelError):
                    ProductionPost(1, "Пост 1", capacity_hours_per_shift=capacity)

    def test_operation_types_are_trimmed_and_unique(self):
        post = ProductionPost(
            1, "Пост 1", allowed_operation_types=(" assembly ", "painting")
        )
        self.assertEqual(("assembly", "painting"), post.allowed_operation_types)

    def test_duplicate_operation_types_are_rejected(self):
        with self.assertRaises(ProductionModelError):
            ProductionPost(1, "Пост 1", allowed_operation_types=("assembly", "assembly"))


    def test_overlapping_operations_on_same_post_are_reported(self):
        tasks = [
            {"id": "A", "post": 1, "start": "2026-12-14T08:00:00", "end": "2026-12-14T12:00:00"},
            {"id": "B", "post": 1, "start": "2026-12-14T10:00:00", "end": "2026-12-14T14:00:00"},
            {"id": "C", "post": 2, "start": "2026-12-14T10:00:00", "end": "2026-12-14T14:00:00"},
        ]
        conflicts = analyze_post_conflicts(tasks)
        self.assertEqual(1, len(conflicts))
        self.assertEqual("post_overlap", conflicts[0]["type"])
        self.assertEqual(["A", "B"], conflicts[0]["task_ids"])

    def test_non_overlapping_operations_on_same_post_are_allowed(self):
        tasks = [
            {"id": "A", "post": 1, "start": "2026-12-14T08:00:00", "end": "2026-12-14T10:00:00"},
            {"id": "B", "post": 1, "start": "2026-12-14T10:00:00", "end": "2026-12-14T12:00:00"},
        ]
        self.assertEqual([], analyze_post_conflicts(tasks))


    def test_post_capacity_shifts_overlapping_tasks(self):
        scheduled = [
            {"id": "A", "duration": 3, "es": 0, "ef": 3},
            {"id": "B", "duration": 2, "es": 0, "ef": 2},
            {"id": "C", "duration": 1, "es": 0, "ef": 1},
        ]
        source = [
            {"id": "A", "post": 1, "dependencies": []},
            {"id": "B", "post": 1, "dependencies": []},
            {"id": "C", "post": 2, "dependencies": []},
        ]

        adjusted, report = apply_post_constraints(scheduled, source)
        by_id = {task["id"]: task for task in adjusted}

        self.assertEqual(0, by_id["A"]["es"])
        self.assertEqual(3, by_id["B"]["es"])
        self.assertEqual(0, by_id["C"]["es"])
        self.assertEqual(1, report["shifted_tasks_count"])

    def test_post_constraints_preserve_dependency_order(self):
        scheduled = [
            {"id": "A", "duration": 2, "es": 0, "ef": 2},
            {"id": "B", "duration": 2, "es": 0, "ef": 2},
            {"id": "C", "duration": 1, "es": 0, "ef": 1},
        ]
        source = [
            {"id": "A", "post": 1, "dependencies": []},
            {"id": "B", "post": 2, "dependencies": ["A"]},
            {"id": "C", "post": 3, "dependencies": []},
        ]

        adjusted, report = apply_post_constraints(scheduled, source)
        by_id = {task["id"]: task for task in adjusted}

        self.assertEqual(2, by_id["B"]["es"])
        self.assertEqual(4, by_id["B"]["ef"])
        self.assertEqual(0, by_id["C"]["es"])
        self.assertEqual(4, report["new_duration_days"])

    def test_post_constraints_do_not_mutate_input(self):
        scheduled = [{"id": "A", "duration": 2, "es": 0, "ef": 2}]
        source = [{"id": "A", "post": 1, "dependencies": []}]
        original = [dict(task) for task in scheduled]

        apply_post_constraints(scheduled, source)

        self.assertEqual(original, scheduled)

    def test_post_constraints_reject_disabled_post(self):
        model = SixPostProductionModel([
            ProductionPost(i, f"Пост {i}", is_active=(i != 1))
            for i in POST_IDS
        ])
        scheduled = [{"id": "A", "duration": 1, "es": 0, "ef": 1}]
        source = [{"id": "A", "post": 1, "dependencies": []}]

        with self.assertRaises(ProductionModelError):
            apply_post_constraints(scheduled, source, model=model)


    def test_same_brigade_on_different_posts_is_serialized(self):
        scheduled = [
            {"id": "A", "duration": 2, "es": 0, "ef": 2, "brigade_id": "B1"},
            {"id": "B", "duration": 3, "es": 0, "ef": 3, "brigade_id": "B1"},
        ]
        source = [
            {"id": "A", "post": 1, "brigade_id": "B1", "dependencies": []},
            {"id": "B", "post": 2, "brigade_id": "B1", "dependencies": []},
        ]
        adjusted, _ = apply_resource_constraints(scheduled, source)
        by_id = {task["id"]: task for task in adjusted}
        self.assertEqual(0, by_id["A"]["es"])
        self.assertEqual(2, by_id["B"]["es"])

    def test_same_post_different_brigades_is_serialized(self):
        scheduled = [
            {"id": "A", "duration": 2, "es": 0, "ef": 2},
            {"id": "B", "duration": 1, "es": 0, "ef": 1},
        ]
        source = [
            {"id": "A", "post": 1, "brigade_id": "B1", "dependencies": []},
            {"id": "B", "post": 1, "brigade_id": "B2", "dependencies": []},
        ]
        adjusted, _ = apply_resource_constraints(scheduled, source)
        self.assertEqual(2, {task["id"]: task for task in adjusted}["B"]["es"])

    def test_different_posts_and_brigades_can_run_in_parallel(self):
        scheduled = [
            {"id": "A", "duration": 2, "es": 0, "ef": 2},
            {"id": "B", "duration": 3, "es": 0, "ef": 3},
        ]
        source = [
            {"id": "A", "post": 1, "brigade_id": "B1", "dependencies": []},
            {"id": "B", "post": 2, "brigade_id": "B2", "dependencies": []},
        ]
        adjusted, _ = apply_resource_constraints(scheduled, source)
        self.assertEqual([0, 0], [task["es"] for task in adjusted])

    def test_dependency_delay_is_propagated_after_resource_shift(self):
        scheduled = [
            {"id": "A", "duration": 2, "es": 0, "ef": 2},
            {"id": "B", "duration": 1, "es": 0, "ef": 1},
            {"id": "C", "duration": 1, "es": 0, "ef": 1},
        ]
        source = [
            {"id": "A", "post": 1, "brigade_id": "B1", "dependencies": []},
            {"id": "B", "post": 2, "brigade_id": "B1", "dependencies": []},
            {"id": "C", "post": 3, "brigade_id": "B2", "dependencies": ["B"]},
        ]
        adjusted, _ = apply_resource_constraints(scheduled, source)
        by_id = {task["id"]: task for task in adjusted}
        self.assertEqual(2, by_id["B"]["es"])
        self.assertEqual(3, by_id["C"]["es"])

    def test_unassigned_resources_do_not_reserve_capacity(self):
        scheduled = [
            {"id": "A", "duration": 2, "es": 0, "ef": 2},
            {"id": "B", "duration": 1, "es": 0, "ef": 1},
        ]
        source = [
            {"id": "A", "dependencies": []},
            {"id": "B", "dependencies": []},
        ]
        adjusted, _ = apply_resource_constraints(scheduled, source)
        self.assertEqual([0, 0], [task["es"] for task in adjusted])

    def test_resource_constraints_do_not_mutate_inputs(self):
        scheduled = [{"id": "A", "duration": 2, "es": 0, "ef": 2, "brigade_id": "B1"}]
        source = [{"id": "A", "post": 1, "brigade_id": "B1", "dependencies": []}]
        original = [dict(task) for task in scheduled]
        apply_resource_constraints(scheduled, source)
        self.assertEqual(original, scheduled)

    def test_brigade_conflicts_are_reported(self):
        tasks = [
            {"id": "A", "brigade_id": "B1", "start": "2026-12-14T08:00:00", "end": "2026-12-14T12:00:00"},
            {"id": "B", "brigade_id": "B1", "start": "2026-12-14T10:00:00", "end": "2026-12-14T14:00:00"},
        ]
        conflicts = analyze_brigade_conflicts(tasks)
        self.assertEqual(1, len(conflicts))
        self.assertEqual("brigade_overlap", conflicts[0]["type"])


    def test_post_and_brigade_constraints_are_applied_together(self):
        scheduled = [
            {"id": "A", "duration": 2, "es": 0, "ef": 2},
            {"id": "B", "duration": 3, "es": 0, "ef": 3},
            {"id": "C", "duration": 1, "es": 0, "ef": 1},
            {"id": "D", "duration": 1, "es": 0, "ef": 1},
        ]
        source = [
            {"id": "A", "post": 1, "brigade_id": "B1", "dependencies": []},
            {"id": "B", "post": 2, "brigade_id": "B1", "dependencies": []},
            {"id": "C", "post": 1, "brigade_id": "B2", "dependencies": []},
            {"id": "D", "post": 3, "brigade_id": "B3", "dependencies": ["B", "C"]},
        ]
        adjusted, report = apply_resource_constraints(scheduled, source)
        by_id = {task["id"]: task for task in adjusted}
        self.assertEqual(2, by_id["B"]["es"])
        self.assertEqual(2, by_id["C"]["es"])
        self.assertEqual(5, by_id["D"]["es"])
        self.assertEqual(6, report["new_duration_days"])


    def test_resource_critical_path_includes_resource_ordering(self):
        scheduled = [
            {"id": "A", "duration": 3, "es": 0, "ef": 3, "post": 1, "brigade_id": "B1"},
            {"id": "B", "duration": 2, "es": 3, "ef": 5, "post": 1, "brigade_id": "B2"},
            {"id": "C", "duration": 4, "es": 0, "ef": 4, "post": 2, "brigade_id": "B3"},
        ]
        source = [
            {"id": "A", "dependencies": []},
            {"id": "B", "dependencies": []},
            {"id": "C", "dependencies": []},
        ]
        annotated, report = calculate_resource_critical_path(scheduled, source)
        by_id = {task["id"]: task for task in annotated}
        self.assertTrue(by_id["A"]["is_critical"])
        self.assertTrue(by_id["B"]["is_critical"])
        self.assertFalse(by_id["C"]["is_critical"])
        self.assertEqual(["A", "B"], report["critical_task_ids"])
        self.assertEqual(5, report["project_duration_days"])

    def test_resource_critical_path_calculates_float_for_noncritical_branch(self):
        scheduled = [
            {"id": "A", "duration": 2, "es": 0, "ef": 2, "post": 1, "brigade_id": "B1"},
            {"id": "B", "duration": 4, "es": 0, "ef": 4, "post": 2, "brigade_id": "B2"},
        ]
        source = [{"id": "A", "dependencies": []}, {"id": "B", "dependencies": []}]
        annotated, report = calculate_resource_critical_path(scheduled, source)
        by_id = {task["id"]: task for task in annotated}
        self.assertFalse(by_id["A"]["is_critical"])
        self.assertEqual(2, by_id["A"]["total_float"])
        self.assertTrue(by_id["B"]["is_critical"])
        self.assertEqual(["B"], report["critical_task_ids"])

    def test_resource_critical_path_does_not_mutate_input(self):
        scheduled = [{"id": "A", "duration": 2, "es": 0, "ef": 2}]
        source = [{"id": "A", "dependencies": []}]
        original = [dict(task) for task in scheduled]
        calculate_resource_critical_path(scheduled, source)
        self.assertEqual(original, scheduled)


if __name__ == "__main__":
    unittest.main()
