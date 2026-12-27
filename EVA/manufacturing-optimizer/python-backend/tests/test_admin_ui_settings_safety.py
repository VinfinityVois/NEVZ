""""Static regression checks for administrator UI preference persistence.

These checks protect the renderer's local preference boundary. They do not
claim that preferences are server-side production configuration.
"""
import unittest
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[1]
RENDERER = (
    BACKEND.parent
    / "electron-app"
    / "renderer"
    / "js"
    / "admin"
    / "admin-main.js"
)


class AdminUiSettingsSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = RENDERER.read_text(encoding="utf-8")

    def function(self, name, next_marker):
        start = self.source.index(f"function {name}(")
        end = self.source.index(next_marker, start)
        return self.source[start:end]

    def test_avatar_upload_has_type_and_size_limits_and_handles_storage_errors(self):
        start = self.source.index("document.getElementById('avatarFileInput')")
        end = self.source.index("// Admin password is configured through NEVZ_ADMIN_PASSWORD_HASH", start)
        init = self.source[start:end]
        self.assertIn("image/png", init)
        self.assertIn("image/jpeg", init)
        self.assertIn("image/webp", init)
        self.assertIn("2 * 1024 * 1024", init)
        self.assertIn("localStorage.setItem('adminAvatarDataUrl', dataUrl)", init)
        self.assertIn("reader.onerror", init)
        self.assertIn("catch (error)", init)
        self.assertIn("localStorage.removeItem('adminAvatarDataUrl')", init)

    def test_admin_password_is_documented_as_backend_environment_configuration(self):
        html = (RENDERER.parents[2] / "admin.html").read_text(encoding="utf-8")
        self.assertIn("NEVZ_ADMIN_PASSWORD_HASH", html)
        self.assertNotIn('id="admChangePassBtn"', html)
        self.assertNotIn("document.getElementById('admChangePassBtn')", self.source)

    def test_select_settings_have_explicit_allowlists(self):
        for expected in (
            "admin_lang: ['ru', 'en']",
            "sidebarMode: ['click', 'hover', 'both']",
            "admin_dash_density: ['comfortable', 'compact']",
            "admin_theme: ['dark', 'light']",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.source)

    def test_invalid_or_unavailable_storage_values_fall_back(self):
        reader = self.function("readAdminUiSetting", "function readAdminUiFlag")
        self.assertIn("localStorage.getItem(key)", reader)
        self.assertIn("allowed.includes(value)", reader)
        self.assertIn("return fallback", reader)
        self.assertIn("catch (error)", reader)

    def test_settings_form_restores_saved_checkbox_values(self):
        fill = self.function("fillAdminSettings", "function saveAdminUiSettings")
        self.assertIn("readAdminUiFlag('sidebarCollapsed', false)", fill)
        self.assertIn("readAdminUiFlag('admin_' + id, true)", fill)
        self.assertIn("readAdminUiFlag('admin_auto_save', true)", fill)

    def test_save_validates_enums_before_writing(self):
        save = self.function("saveAdminUiSettings", "function applyAvatarFromStorageAdmin")
        self.assertIn("ADMIN_UI_SETTING_OPTIONS[key]", save)
        self.assertIn("allowed.includes(value)", save)
        self.assertIn("Недопустимое значение настройки", save)
        self.assertLess(save.index("readSelect('settingsLang'"), save.index("localStorage.setItem"))

    def test_save_attempts_rollback_when_storage_write_fails(self):
        save = self.function("saveAdminUiSettings", "function applyAvatarFromStorageAdmin")
        self.assertIn("const previous = {}", save)
        self.assertIn("localStorage.removeItem(key)", save)
        self.assertIn("localStorage.setItem(key, previous[key])", save)
        self.assertIn("return false", save)

    def test_theme_is_applied_on_startup_and_after_saving(self):
        apply_theme = self.function("applyAdminTheme", "const ADMIN_UI_SETTING_OPTIONS")
        self.assertIn("document.documentElement", apply_theme)
        self.assertIn("setAttribute('data-theme', normalizedTheme)", apply_theme)
        self.assertIn("theme === 'light' ? 'light' : 'dark'", apply_theme)
        self.assertIn("'css/themes/' + normalizedTheme + '.css'", apply_theme)
        self.assertIn("root.style.colorScheme = normalizedTheme", apply_theme)

        init = self.function("initAdmin", "async function loadChatPeerOptionsAdmin")
        self.assertIn("applyAdminTheme()", init)

        save = self.function("saveAdminUiSettings", "function applyAvatarFromStorageAdmin")
        self.assertIn("applyAdminTheme()", save)

    def test_administrator_theme_selector_defaults_to_light_and_keeps_dark_available(self):
        html = (RENDERER.parents[2] / "admin.html").read_text(encoding="utf-8")
        self.assertRegex(html, r'<option value="light"\s+selected>Светлая</option>')
        self.assertIn('<option value="dark">Тёмная</option>', html)
        self.assertIn('data-theme="light"', html)
        self.assertIn('id="theme-stylesheet"', html)
        self.assertIn("nevz_light_reference_default_v1", self.source)

    def test_dashboard_density_is_applied_on_startup_and_after_saving(self):
        apply_density = self.function("applyAdminDashboardDensity", "function applyAdminTheme")
        self.assertIn("getElementById('dashboard-tab')", apply_density)
        self.assertIn("setAttribute('data-density', normalizedDensity)", apply_density)
        self.assertIn("density === 'compact'", apply_density)

        init = self.function("initAdmin", "async function loadChatPeerOptionsAdmin")
        self.assertIn("applyAdminDashboardDensity(readAdminUiSetting('admin_dash_density', 'comfortable'))", init)

        save = self.function("saveAdminUiSettings", "function applyAvatarFromStorageAdmin")
        self.assertIn("applyAdminDashboardDensity(entries.admin_dash_density)", save)

    def test_compact_density_styles_are_scoped_to_admin_dashboard(self):
        css = (RENDERER.parents[2] / "css" / "admin.css").read_text(encoding="utf-8")
        self.assertIn('#dashboard-tab[data-density="compact"] .stat-card', css)
        self.assertIn('#dashboard-tab[data-density="compact"] .chart-card', css)
        self.assertIn('#dashboard-tab[data-density="compact"] .info-card', css)
        self.assertNotIn('body[data-density="compact"]', css)

    def test_sidebar_runtime_uses_validated_persisted_values(self):
        sidebar = self.function("initSidebarBehavior", "async function")
        self.assertIn("readAdminUiSetting('sidebarMode', 'click')", sidebar)
        self.assertIn("readAdminUiFlag('sidebarCollapsed', false)", sidebar)


if __name__ == "__main__":
    unittest.main()
