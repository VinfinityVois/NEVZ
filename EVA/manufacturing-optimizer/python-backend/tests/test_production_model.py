import unittest

from production.model import (
    POST_IDS,
    ProductionModelError,
    ProductionPost,
    SixPostProductionModel,
    analyze_post_conflicts,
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


if __name__ == "__main__":
    unittest.main()
