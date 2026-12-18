import unittest
from datetime import date, datetime

from production.calendar import WorkingInterval
from production.shift_manager import (
    CalendarException, ShiftBreak, ShiftCalendarError, ShiftTemplate, WeeklyShiftCalendar
)
from production.interval_scheduler import IntervalScheduler, IntervalSchedulingError
from production.load_analytics import calculate_load_analytics
from production.resource_calendar import intersect_calendars, subtract_intervals


class ShiftManagerTests(unittest.TestCase):
    def test_night_shift_crosses_midnight_and_excludes_break(self):
        shift = ShiftTemplate(
            "night", "Ночная", "22:00", "06:00",
            (ShiftBreak(180, 210),)
        )
        intervals = shift.intervals_for(date(2026, 12, 14))
        self.assertEqual(datetime(2026, 12, 14, 22), intervals[0][0])
        self.assertEqual(datetime(2026, 12, 15, 1), intervals[0][1])
        self.assertEqual(datetime(2026, 12, 15, 1, 30), intervals[1][0])
        self.assertEqual(datetime(2026, 12, 15, 6), intervals[1][1])

    def test_seven_day_schedule_and_date_override(self):
        day = ShiftTemplate("day", "Дневная", "07:00", "15:00")
        calendar = WeeklyShiftCalendar(
            {weekday: [day] for weekday in range(7)},
            {date(2026, 12, 15): CalendarException(None)}
        )
        intervals = calendar.intervals(date(2026, 12, 14), date(2026, 12, 16))
        self.assertEqual(2, len(intervals))
        self.assertEqual(datetime(2026, 12, 16, 7), intervals[1][0])

    def test_moscow_timezone_is_applied_to_shift_intervals(self):
        shift = ShiftTemplate("day", "Дневная", "08:00", "16:00")
        calendar = WeeklyShiftCalendar({0: [shift]}, timezone_name="Europe/Moscow")
        interval = calendar.intervals(date(2026, 12, 14), date(2026, 12, 14))[0]
        self.assertEqual(3 * 60 * 60, interval[0].utcoffset().total_seconds())

    def test_custom_shift_and_break_validation(self):
        with self.assertRaises(ShiftCalendarError):
            ShiftTemplate("bad", "Плохая", "08:00", "08:00")
        with self.assertRaises(ShiftCalendarError):
            ShiftTemplate("bad", "Плохая", "08:00", "16:00", (ShiftBreak(300, 500),))

    def test_weekly_shifts_cannot_overlap_across_midnight(self):
        night = ShiftTemplate("n", "Ночь", "22:00", "06:00")
        morning = ShiftTemplate("m", "Утро", "05:00", "13:00")
        calendar = WeeklyShiftCalendar({0: [night], 1: [morning]})
        with self.assertRaises(ShiftCalendarError):
            calendar.intervals(date(2026, 12, 14), date(2026, 12, 15))

    def test_exception_shift_cannot_overlap_previous_night_shift(self):
        night = ShiftTemplate("n", "Ночь", "22:00", "06:00")
        morning = ShiftTemplate("m", "Особая утренняя", "05:00", "13:00")
        calendar = WeeklyShiftCalendar(
            {6: [night]},
            {date(2026, 12, 14): CalendarException((morning,))}
        )
        with self.assertRaises(ShiftCalendarError):
            calendar.intervals(date(2026, 12, 13), date(2026, 12, 14))


class ResourceCalendarTests(unittest.TestCase):
    def test_intersection_and_maintenance_subtraction(self):
        a = [WorkingInterval(datetime(2026, 12, 14, 7), datetime(2026, 12, 14, 17))]
        b = [WorkingInterval(datetime(2026, 12, 14, 9), datetime(2026, 12, 14, 15))]
        common = intersect_calendars(a, b)
        free = subtract_intervals(common, [
            WorkingInterval(datetime(2026, 12, 14, 11), datetime(2026, 12, 14, 12))
        ])
        self.assertEqual([
            (datetime(2026, 12, 14, 9), datetime(2026, 12, 14, 11)),
            (datetime(2026, 12, 14, 12), datetime(2026, 12, 14, 15)),
        ], [(item.start, item.end) for item in free])


class IntervalSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.plant = [WorkingInterval(datetime(2026, 12, 14, 7), datetime(2026, 12, 16, 7))]
        self.post = {"1": [
            WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 12)),
            WorkingInterval(datetime(2026, 12, 14, 13), datetime(2026, 12, 14, 17)),
        ]}
        self.brigade = {"b1": [
            WorkingInterval(datetime(2026, 12, 14, 7), datetime(2026, 12, 14, 16))
        ]}

    def test_continuous_operation_respects_post_brigade_and_break(self):
        scheduler = IntervalScheduler(self.plant, self.post, self.brigade, hours_per_day=8)
        result = scheduler.build([
            {"id": "A", "post": 1, "brigade_id": "b1", "duration_hours": 3}
        ], datetime(2026, 12, 14, 11))
        task = result["tasks"][0]
        self.assertEqual("2026-12-14T13:00:00", task["start"])
        self.assertEqual("2026-12-14T16:00:00", task["end"])

    def test_interruptible_operation_splits_around_break(self):
        scheduler = IntervalScheduler(self.plant, self.post, self.brigade, hours_per_day=8)
        result = scheduler.build([
            {"id": "A", "post": 1, "brigade_id": "b1", "duration_hours": 6,
             "interruption_policy": "interruptible"}
        ], datetime(2026, 12, 14, 8))
        self.assertEqual(2, len(result["tasks"][0]["segments"]))
        self.assertEqual("2026-12-14T15:00:00", result["tasks"][0]["end"])

    def test_phase_boundary_keeps_each_phase_contiguous(self):
        scheduler = IntervalScheduler(self.plant, self.post, self.brigade, hours_per_day=8)
        result = scheduler.build([
            {"id": "A", "post": 1, "brigade_id": "b1",
             "interruption_policy": "phase_boundary", "phases_hours": [3, 3]}
        ], datetime(2026, 12, 14, 8))
        self.assertEqual(2, len(result["tasks"][0]["segments"]))
        self.assertEqual("2026-12-14T16:00:00", result["tasks"][0]["end"])

    def test_phase_durations_must_match_operation_duration(self):
        scheduler = IntervalScheduler(self.plant, self.post, self.brigade, hours_per_day=8)
        with self.assertRaises(IntervalSchedulingError):
            scheduler.build([
                {"id": "A", "post": 1, "brigade_id": "b1", "duration_hours": 5,
                 "interruption_policy": "phase_boundary", "phases_hours": [2, 2]}
            ], datetime(2026, 12, 14, 8))

    def test_shared_post_is_reserved_and_dependency_is_respected(self):
        scheduler = IntervalScheduler(self.plant, self.post, self.brigade, hours_per_day=8)
        result = scheduler.build([
            {"id": "A", "post": 1, "brigade_id": "b1", "duration_hours": 2},
            {"id": "B", "post": 1, "brigade_id": "b1", "duration_hours": 2, "dependencies": ["A"]},
        ], datetime(2026, 12, 14, 8))
        by_id = {item["id"]: item for item in result["tasks"]}
        self.assertEqual("2026-12-14T08:00:00", by_id["A"]["start"])
        self.assertEqual("2026-12-14T10:00:00", by_id["B"]["start"])

    def test_critical_priority_is_scheduled_before_normal_priority(self):
        scheduler = IntervalScheduler(self.plant, self.post, self.brigade, hours_per_day=8)
        result = scheduler.build([
            {"id": "NORMAL", "post": 1, "brigade_id": "b1", "duration_hours": 2, "priority": 3},
            {"id": "CRITICAL", "post": 1, "brigade_id": "b1", "duration_hours": 2, "priority": 1},
        ], datetime(2026, 12, 14, 8))
        by_id = {item["id"]: item for item in result["tasks"]}
        self.assertEqual("2026-12-14T08:00:00", by_id["CRITICAL"]["start"])
        self.assertEqual("2026-12-14T10:00:00", by_id["NORMAL"]["start"])

    def test_auto_balancer_reassigns_to_a_brigade_with_a_feasible_shift(self):
        plant = [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 17))]
        brigades = {
            "b1": [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 10))],
            "b2": [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 17))],
        }
        scheduler = IntervalScheduler(
            plant, brigade_calendars=brigades, allow_brigade_reassignment=True
        )
        result = scheduler.build([{
            "id": "A", "brigade_id": "b1", "brigade_candidates": ["b1", "b2"],
            "people_count": 2, "duration_hours": 3,
        }], datetime(2026, 12, 14, 8))
        task = result["tasks"][0]
        self.assertEqual("b2", task["brigade_id"])
        self.assertEqual(["brigade:b2"], task["resource_keys"])

    def test_auto_balancer_spreads_sequential_tasks_across_less_loaded_brigades(self):
        plant = [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 17))]
        brigade = [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 17))]
        scheduler = IntervalScheduler(
            plant,
            brigade_calendars={"b1": brigade, "b2": brigade},
            allow_brigade_reassignment=True,
        )
        result = scheduler.build([
            {"id": "A", "brigade_id": "b1", "brigade_candidates": ["b1", "b2"], "duration_hours": 2, "priority": 1},
            {"id": "B", "brigade_id": "b1", "brigade_candidates": ["b1", "b2"], "duration_hours": 2, "priority": 2},
        ], datetime(2026, 12, 14, 8))
        by_id = {item["id"]: item for item in result["tasks"]}
        self.assertEqual("b1", by_id["A"]["brigade_id"])
        self.assertEqual("b2", by_id["B"]["brigade_id"])
        self.assertEqual("2026-12-14T08:00:00", by_id["B"]["start"])

    def test_brigade_reassignment_is_disabled_by_default(self):
        plant = [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 17))]
        brigades = {
            "b1": [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 10))],
            "b2": [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 17))],
        }
        scheduler = IntervalScheduler(plant, brigade_calendars=brigades)
        with self.assertRaises(IntervalSchedulingError):
            scheduler.build([{
                "id": "A", "brigade_id": "b1", "brigade_candidates": ["b1", "b2"],
                "duration_hours": 3,
            }], datetime(2026, 12, 14, 8))

    def test_non_positive_priority_is_rejected(self):
        scheduler = IntervalScheduler(self.plant)
        with self.assertRaises(IntervalSchedulingError):
            scheduler.build([
                {"id": "A", "duration_hours": 1, "priority": 0}
            ], datetime(2026, 12, 14, 8))

    def test_maintenance_window_blocks_only_the_selected_resource(self):
        working = [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 17))]
        scheduler = IntervalScheduler(
            working, {"1": working}, {"b1": working},
            maintenance={"post:1": [
                WorkingInterval(datetime(2026, 12, 14, 10), datetime(2026, 12, 14, 12))
            ]}
        )
        result = scheduler.build([
            {"id": "A", "post": 1, "brigade_id": "b1", "duration_hours": 2}
        ], datetime(2026, 12, 14, 10))
        self.assertEqual("2026-12-14T12:00:00", result["tasks"][0]["start"])
        self.assertEqual("2026-12-14T14:00:00", result["tasks"][0]["end"])

    def test_duration_days_requires_explicit_calendar_conversion(self):
        scheduler = IntervalScheduler(self.plant)
        with self.assertRaises(IntervalSchedulingError):
            scheduler.build([{"id": "A", "duration_days": 1}], datetime(2026, 12, 14, 8))

    def test_cycle_and_missing_resource_calendar_are_rejected(self):
        scheduler = IntervalScheduler(self.plant, self.post, self.brigade)
        with self.assertRaises(IntervalSchedulingError):
            scheduler.build([
                {"id": "A", "dependencies": ["B"], "duration_hours": 1},
                {"id": "B", "dependencies": ["A"], "duration_hours": 1},
            ], datetime(2026, 12, 14, 8))
        with self.assertRaises(IntervalSchedulingError):
            scheduler.build([{"id": "A", "post": 6, "duration_hours": 1}], datetime(2026, 12, 14, 8))


class LoadAnalyticsTests(unittest.TestCase):
    def test_resource_load_uses_segments_and_calendar_hours(self):
        calendar = {"post:1": [
            WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 12))
        ]}
        tasks = [{
            "id": "A", "resource_keys": ["post:1"],
            "segments": [{"start": "2026-12-14T08:00:00", "end": "2026-12-14T10:00:00"}],
            "actual_hours": 2.5
        }]
        result = calculate_load_analytics(tasks, calendar, bucket_hours=4)
        self.assertEqual(2.0, result["resources"][0]["booked_hours"])
        self.assertEqual(4.0, result["resources"][0]["available_hours"])
        self.assertEqual(50.0, result["resources"][0]["utilization_percent"])
        self.assertEqual(2.5, result["resources"][0]["actual_hours"])
        self.assertEqual(0.5, result["resources"][0]["variance_hours"])

    def test_load_analytics_can_bucket_by_real_shift_window(self):
        shift = ShiftTemplate(
            "day", "Дневная", "08:00", "16:00",
            (ShiftBreak(240, 300),)
        )
        profile = WeeklyShiftCalendar({0: [shift]})
        day = date(2026, 12, 14)
        shift_window = profile.shift_windows(day, day)[0]
        working = [
            WorkingInterval(start, end)
            for start, end in profile.intervals(day, day)
        ]
        tasks = [{
            "id": "A",
            "resource_keys": ["post:1"],
            "segments": [
                {"start": "2026-12-14T08:00:00", "end": "2026-12-14T10:00:00"},
                {"start": "2026-12-14T13:00:00", "end": "2026-12-14T14:00:00"},
            ],
        }]
        result = calculate_load_analytics(
            tasks,
            {"post:1": working},
            bucket_windows=[(
                f"{shift_window[2]} · {day.isoformat()}",
                WorkingInterval(shift_window[3], shift_window[4]),
            )],
        )
        bucket = result["buckets"][0]
        self.assertEqual("Дневная · 2026-12-14", bucket["bucket_label"])
        self.assertEqual(7.0, bucket["available_hours"])
        self.assertEqual(3.0, bucket["booked_hours"])
        self.assertEqual(42.86, bucket["utilization_percent"])


if __name__ == "__main__":
    unittest.main()
