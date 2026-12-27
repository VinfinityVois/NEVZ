"""Static API contract checks for the administrator production calendar."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "api" / "ai_endpoints.py"
ADMIN_HTML = ROOT.parent / "electron-app" / "renderer" / "admin.html"
ADMIN_JS = ROOT.parent / "electron-app" / "renderer" / "js" / "admin" / "calendar-manager.js"
MAIN_JS = ROOT.parent / "electron-app" / "renderer" / "js" / "admin" / "admin-main.js"
AI_PANEL_JS = ROOT.parent / "electron-app" / "renderer" / "js" / "admin" / "ai-panel.js"


class ProductionCalendarApiContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = API.read_text(encoding="utf-8")
        cls.html = ADMIN_HTML.read_text(encoding="utf-8")
        cls.manager = ADMIN_JS.read_text(encoding="utf-8")
        cls.main = MAIN_JS.read_text(encoding="utf-8")
        cls.ai_panel = AI_PANEL_JS.read_text(encoding="utf-8")

    def test_calendar_api_is_admin_only_and_has_config_endpoints(self):
        self.assertIn("router = APIRouter(prefix=\"/ai\", tags=[\"AI\"], dependencies=[Depends(require_admin)])", self.api)
        self.assertIn('@router.get("/calendar/config")', self.api)
        self.assertIn('@router.put("/calendar/config")', self.api)
        self.assertIn('@router.post("/calendar/interval-schedule")', self.api)
        self.assertIn('@router.post("/calendar/load-analytics")', self.api)

    def test_calendar_config_is_sidecar_not_sqlite_migration(self):
        self.assertIn("default_config_path(get_db_path())", self.api)
        self.assertIn("save_calendar_config", self.api)
        self.assertIn("os.replace(temp_path, target)", (ROOT / "production" / "config_store.py").read_text(encoding="utf-8"))
        self.assertNotIn("ALTER TABLE", self.api)

    def test_calendar_plan_versions_are_saved_outside_sqlite(self):
        self.assertIn('@router.post("/calendar/plan/save")', self.api)
        self.assertIn('@router.get("/calendar/plan/latest")', self.api)
        self.assertIn('@router.get("/calendar/plan/history")', self.api)
        self.assertIn("default_plan_path(get_db_path())", self.api)
        self.assertIn("plan.get(\"calendar_aware\") is not True", self.api)
        store = (ROOT / "production" / "plan_store.py").read_text(encoding="utf-8")
        self.assertIn("os.replace(temp_path, path)", store)
        self.assertIn("MAX_SNAPSHOTS = 20", store)

    def test_admin_can_save_and_restore_plan_snapshots(self):
        self.assertIn('id="calendarSavePlanBtn"', self.html)
        self.assertIn('id="calendarPlanHistoryBtn"', self.html)
        self.assertIn('id="calendarPlanHistory"', self.html)
        self.assertIn("savePlan()", self.manager)
        self.assertIn("loadLatestPlan()", self.manager)
        self.assertIn("loadPlanHistory()", self.manager)
        self.assertIn("loadPlanVersion(item.id)", self.manager)

    def test_saved_plan_contains_shift_analytics_and_timezone(self):
        self.assertIn("const scheduleResult = { ...response, plan: updatedPlan }", self.manager)
        self.assertIn("this.renderResult(scheduleResult)", self.manager)
        self.assertIn("load_analytics: snapshot.plan.load_analytics || null", self.manager)

    def test_api_supports_seven_day_mixed_profiles_and_operation_policies(self):
        self.assertIn("shifts_by_weekday: Dict[int, List[ShiftTemplateIn]]", self.api)
        self.assertIn("post_calendars", self.api)
        self.assertIn("brigade_calendars", self.api)
        self.assertIn("equipment_calendars", self.api)
        self.assertIn("operation_policies", self.api)
        self.assertIn("phase_boundary", self.api)
        self.assertIn("inherit_plant_calendar_for_brigades", self.api)
        self.assertIn("plant_shift_windows", self.api)
        self.assertIn("intersect_calendars(", self.api)
        self.assertIn("resource_intervals, [analytics_horizon]", self.api)

    def test_admin_calendar_ui_exposes_shift_exception_and_maintenance_editors(self):
        for element_id in (
            "calendar-tab", "calendarProfileSelect", "calendarWeekEditor",
            "calendarAddExceptionBtn", "calendarAddMaintenanceBtn",
            "calendarPolicies", "calendarLoadTable", "calendarPreviewBtn",
        ):
            self.assertIn(f'id="{element_id}"', self.html)

    def test_calendar_manager_saves_config_and_builds_interval_plan(self):
        self.assertIn("PUT', '/ai/calendar/config'", self.manager)
        self.assertIn("POST', '/ai/calendar/interval-schedule'", self.manager)
        self.assertIn("duration_hours", self.manager)
        self.assertIn("interruption_policy", self.manager)
        self.assertIn("load_analytics", self.manager)
        self.assertIn("bucket_label", self.manager)

    def test_calendar_schedule_enforces_the_configured_horizon(self):
        self.assertIn("requested_horizon_days = (req.end_date - start_at.date()).days", self.api)
        self.assertIn("requested_horizon_days > req.planning_horizon_days", self.api)
        self.assertIn("Максимальный горизонт календарного планирования — 730 дней", self.api)

    def test_calendar_schedule_bounds_task_count(self):
        self.assertIn("tasks: List[Dict[str, Any]] = Field(..., min_items=1, max_items=10000)", self.api)

    def test_calendar_config_validates_exception_shifts_on_neighboring_dates(self):
        self.assertIn("exception_date - timedelta(days=1)", self.api)
        self.assertIn("exception_date + timedelta(days=1)", self.api)
        self.assertIn("night shift that overlaps the next day's", self.api)

    def test_calendar_manager_never_invents_missing_operation_duration(self):
        self.assertIn("missingDurations", self.manager)
        self.assertIn("duration_source", self.manager)
        self.assertIn("Условные значения не подставляются", self.manager)
        self.assertNotIn("op.people_count ? op.labor_hours / op.people_count : 1", self.manager)

    def test_calendar_manager_normalizes_progress_and_checks_remaining_phases(self):
        self.assertIn("const progressRatio = rawProgress > 1 ? rawProgress / 100 : rawProgress", self.manager)
        self.assertIn("оставшиеся фазы", self.manager)
        self.assertIn("Math.abs(phaseHours - rawHours)", self.manager)
        self.assertIn("resource_ids: resourceIds.map(String)", self.manager)

    def test_calendar_manager_maps_business_priorities_to_scheduler_order(self):
        self.assertIn("priorityNames = { critical: 1, high: 2, medium: 3, normal: 3, low: 4 }", self.manager)
        self.assertIn("priority,", self.manager)
        scheduler = (ROOT / "production" / "interval_scheduler.py").read_text(encoding="utf-8")
        self.assertIn("heappush(ready, (priority, order_index[task_id], task_id))", scheduler)
        self.assertIn("1 = critical/highest priority", scheduler)

    def test_calendar_results_include_an_hourly_resource_timeline(self):
        self.assertIn('id="calendarTimeline"', self.html)
        self.assertIn("renderTimeline(plan)", self.manager)
        self.assertIn("calendar-timeline-bar", self.manager)
        self.assertIn(".calendar-timeline-track", (ROOT.parent / "electron-app" / "renderer" / "css" / "admin.css").read_text(encoding="utf-8"))
        self.assertIn("Показаны первые 7 суток", self.manager)

    def test_calendar_editor_supports_multiple_exception_shifts_and_night_breaks(self):
        self.assertIn("const existing = profile.exceptions[date]", self.manager)
        self.assertIn("shifts.push({", self.manager)
        self.assertIn("const pauseOffset = Math.min(240, Math.max(0, shiftDuration - 30))", self.manager)
        self.assertIn("clockFromOffset(startClock, pauseOffset)", self.manager)

    def test_calendar_editor_does_not_seed_unverified_nevz_shift_hours(self):
        self.assertIn("start: '', end: '', breaks: []", self.manager)
        self.assertNotIn("start: '08:00', end: '16:00'", self.manager)
        self.assertIn("Сначала укажите начало и окончание смены", self.manager)

    def test_phase_duration_input_rejects_invalid_tokens_instead_of_silently_dropping_them(self):
        self.assertIn("tokens.some(value => !value)", self.manager)
        self.assertIn("values.some(value => !Number.isFinite(value) || value <= 0)", self.manager)

    def test_ai_optimization_uses_configured_shift_capacity_and_updates_gantt(self):
        self.assertIn("getOptimizationOptions", self.main)
        self.assertIn("schedulePlan", self.main)
        self.assertIn("nevz:calendar-plan-updated", self.main)
        self.assertIn("_segments", self.main)
        self.assertIn("calendarAwarePlan", self.main)
        self.assertIn("Number(options.hoursPerDay)", self.ai_panel)
        self.assertIn("brigadeHours[brigadeId]", self.ai_panel)

    def test_calendar_default_is_interruptible_but_explicit_continuous_is_preserved(self):
        self.assertIn("|| 'interruptible'", self.manager)
        self.assertNotIn("plannedTask.interruption_policy || 'interruptible'", self.manager)
        self.assertIn('rule.get("interruption_policy", "interruptible")', self.api)
        scheduler = (ROOT / "production" / "interval_scheduler.py").read_text(encoding="utf-8")
        self.assertIn('task.get("interruption_policy", "interruptible")', scheduler)

    def test_calendar_migrates_unmarked_legacy_continuous_defaults(self):
        self.assertIn("normalizeLegacyPolicies()", self.manager)
        self.assertIn("rule.interruption_policy = 'interruptible'", self.manager)
        self.assertIn("rule.explicit !== true", self.manager)
        self.assertIn("explicit: select.dataset.explicit === 'true'", self.manager)

    def test_final_admin_layout_locks_dashboard_squares_and_ai_scroll_regions(self):
        styles = (ROOT.parent / "electron-app" / "renderer" / "css" / "nevz-admin-final-layout-fixes.css").read_text(encoding="utf-8")
        self.assertIn("grid-auto-rows: 340px", styles)
        self.assertIn("height: 340px", styles)
        self.assertIn("grid-template-columns: minmax(0, 1.22fr) minmax(360px, 0.78fr)", styles)
        self.assertIn("grid-template-rows: repeat(4, 260px)", styles)
        self.assertIn("#aiRecommendations.nevz-ai-rec-scroll", styles)
        self.assertIn("height: 1088px", styles)
        self.assertIn(".nevz-ai-bottleneck-full", styles)
        self.assertIn("height: 390px", styles)
        self.assertIn("#simulationTasks.simulation-task-list", styles)

    def test_calendar_mode_disables_day_based_leveling_before_interval_scheduling(self):
        self.assertIn("calendarAwareScheduling: true", self.manager)
        self.assertIn("do_leveling: options.calendarAwareScheduling !== true", self.ai_panel)

    def test_explicitly_closed_brigade_calendar_is_not_replaced_by_plant_hours(self):
        self.assertIn("hasOwnProfile", self.manager)
        self.assertIn("this.averageHoursPerDay(profile) ?? 0", self.manager)
        self.assertIn("inheritBrigadeCalendar ? plantHours : 0", self.manager)
        self.assertIn("hasCalendarHours", self.ai_panel)
        self.assertIn("capacity: staffedCount * availableHours", self.ai_panel)

    def test_optional_brigade_balancing_is_wired_from_admin_to_interval_scheduler(self):
        self.assertIn('id="calendarAutoBalanceBrigades"', self.html)
        self.assertIn("allow_brigade_reassignment: false", self.manager)
        self.assertIn("brigade_candidates: brigadeCandidates", self.manager)
        self.assertIn("allow_brigade_reassignment=req.allow_brigade_reassignment", self.api)
        self.assertIn("allow_brigade_reassignment: StrictBool = False", self.api)
        self.assertIn("self.allow_brigade_reassignment = allow_brigade_reassignment", (ROOT / "production" / "interval_scheduler.py").read_text(encoding="utf-8"))
        self.assertIn("AdminState.brigades || []", self.main)


if __name__ == "__main__":
    unittest.main()
