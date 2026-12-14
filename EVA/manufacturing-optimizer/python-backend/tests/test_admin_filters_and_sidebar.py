"""Regression checks for administrator filters and sidebar production summary."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RENDERER = ROOT / "electron-app" / "renderer"
ADMIN_JS = RENDERER / "js" / "admin" / "admin-main.js"
ADMIN_HTML = RENDERER / "admin.html"
ADMIN_CSS = RENDERER / "css" / "admin.css"


class AdminFiltersAndSidebarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = ADMIN_JS.read_text(encoding="utf-8")
        cls.html = ADMIN_HTML.read_text(encoding="utf-8")
        cls.css = ADMIN_CSS.read_text(encoding="utf-8")

    def function_body(self, name):
        match = re.search(rf"function\\s+{re.escape(name)}\\s*\\(\\)\\s*\\{{", self.js)
        self.assertIsNotNone(match, f"Missing function: {name}")
        start = match.end()
        depth = 1
        index = start
        while index < len(self.js) and depth:
            if self.js[index] == "{":
                depth += 1
            elif self.js[index] == "}":
                depth -= 1
            index += 1
        self.assertEqual(depth, 0, f"Unclosed function: {name}")
        return self.js[start:index - 1]

    def test_operations_filter_uses_full_source_cache_and_combines_conditions(self):
        body = self.function_body("applyFilters")
        self.assertIn("allOperationsCache", body)
        self.assertIn("searchable.includes(search)", body)
        self.assertIn("op.status", body)
        self.assertIn("op.brigade_id", body)
        self.assertIn("loadOperationsPageFromCache(1)", body)
        self.assertIn("window.filteredOperationsCache", body)

    def test_filter_text_handles_nullable_and_non_string_values(self):
        body = self.function_body("applyFilters")
        self.assertIn("String(value ?? '')", body)
        self.assertIn("toLocaleLowerCase('ru')", body)

    def test_filter_controls_are_wired_to_filter_handlers(self):
        self.assertIn("searchOperations')?.addEventListener('input', filterOperations)", self.js)
        self.assertIn("filterStatus')?.addEventListener('change', filterOperations)", self.js)
        self.assertIn("filterBrigade')?.addEventListener('change', filterOperations)", self.js)
        self.assertIn("workerSearch.addEventListener('input', filterAndRenderWorkers)", self.js)
        self.assertIn("brigadeSearch.addEventListener('input', filterAndRenderBrigades)", self.js)

    def test_sidebar_summary_has_live_data_targets(self):
        for key in ("operations", "inProgress", "pending", "completed", "brigades", "workers", "updated"):
            self.assertIn(f'data-summary="{key}"', self.html)
        body = self.function_body("updateAdminSidebarSummary")
        self.assertIn("allOperationsCache", body)
        self.assertIn("AdminState.brigades", body)
        self.assertIn("AdminState.workers", body)
        self.assertIn("data-summary", body)
        self.assertIn("updateAdminSidebarSummary();", self.function_body("renderAll"))

    def test_sidebar_summary_styles_are_scoped_to_its_component(self):
        self.assertIn(".admin-sidebar-summary", self.css)
        self.assertIn(".admin-sidebar-summary__metric", self.css)


if __name__ == "__main__":
    unittest.main()
