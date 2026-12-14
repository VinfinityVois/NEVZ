import unittest

from production.model import (
    POST_IDS,
    ProductionModelError,
    ProductionPost,
    SixPostProductionModel,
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


if __name__ == "__main__":
    unittest.main()
