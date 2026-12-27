from pathlib import Path
import unittest


BACKEND = Path(__file__).resolve().parents[1]
RENDERER = BACKEND.parent / "electron-app" / "renderer"


class AdminPlanComparisonUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ai_panel = (RENDERER / "js" / "admin" / "ai-panel.js").read_text(encoding="utf-8")
        cls.admin_main = (RENDERER / "js" / "admin" / "admin-main.js").read_text(encoding="utf-8")

    def test_ai_panel_calls_admin_plan_comparison_endpoint(self):
        self.assertIn("async comparePlans(before, after)", self.ai_panel)
        self.assertIn("/ai/plan/compare", self.ai_panel)
        self.assertIn("Authorization", self.ai_panel)

    def test_optimization_compares_original_operations_with_optimized_plan(self):
        self.assertIn("const beforePlan = {", self.admin_main)
        self.assertIn("const optimizedPlan = result && (result.plan || result)", self.admin_main)
        self.assertIn("aiPanel.comparePlans(beforePlan, optimizedPlan)", self.admin_main)
        self.assertIn("planComparison", self.admin_main)

    def test_report_displays_metrics_posts_and_changed_operations(self):
        self.assertIn("cmp.comparison", self.admin_main)
        self.assertIn("cmp.posts_comparison", self.admin_main)
        self.assertIn("cmp.changed_operations", self.admin_main)
        self.assertIn("Загрузка и простой постов", self.admin_main)
        self.assertIn("Изменённые операции", self.admin_main)
        self.assertIn("const utilizationBar = value =>", self.admin_main)

    def test_unknown_values_are_rendered_as_unavailable(self):
        self.assertIn("value == null || !Number.isFinite(Number(value))", self.admin_main)
        self.assertIn("Number(value).toLocaleString('ru-RU', { maximumFractionDigits: 2 })", self.admin_main)
        self.assertIn("Неизвестные значения отображаются как «—»", self.admin_main)


if __name__ == "__main__":
    unittest.main()
