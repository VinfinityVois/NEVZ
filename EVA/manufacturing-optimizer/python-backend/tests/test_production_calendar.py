import unittest
from datetime import datetime, timedelta

from production.calendar import ProductionCalendar, ProductionCalendarError, WorkingInterval


class ProductionCalendarTests(unittest.TestCase):
    def setUp(self):
        self.calendar = ProductionCalendar([
            WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 12)),
            WorkingInterval(datetime(2026, 12, 14, 13), datetime(2026, 12, 14, 17)),
            WorkingInterval(datetime(2026, 12, 15, 9), datetime(2026, 12, 15, 11)),
        ])

    def test_calendar_requires_explicit_intervals(self):
        with self.assertRaises(ProductionCalendarError):
            ProductionCalendar([])

    def test_invalid_or_overlapping_intervals_are_rejected(self):
        with self.assertRaises(ProductionCalendarError):
            WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 8))
        with self.assertRaises(ProductionCalendarError):
            ProductionCalendar([
                WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 12)),
                WorkingInterval(datetime(2026, 12, 14, 11), datetime(2026, 12, 14, 14)),
            ])

    def test_mixed_timezone_modes_are_rejected_cleanly(self):
        from datetime import timezone
        with self.assertRaises(ProductionCalendarError):
            ProductionCalendar([
                WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 12)),
                WorkingInterval(
                    datetime(2026, 12, 15, 8, tzinfo=timezone.utc),
                    datetime(2026, 12, 15, 12, tzinfo=timezone.utc),
                ),
            ])

    def test_intervals_are_sorted_without_mutating_input(self):
        intervals = [
            WorkingInterval(datetime(2026, 12, 14, 13), datetime(2026, 12, 14, 17)),
            WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 12)),
        ]
        original = list(intervals)
        calendar = ProductionCalendar(intervals)
        self.assertEqual(intervals, original)
        self.assertEqual(datetime(2026, 12, 14, 8), calendar.intervals[0].start)

    def test_next_working_start_keeps_time_inside_interval(self):
        self.assertEqual(datetime(2026, 12, 14, 10), self.calendar.next_working_start(datetime(2026, 12, 14, 10)))

    def test_next_working_start_moves_across_break(self):
        self.assertEqual(datetime(2026, 12, 14, 13), self.calendar.next_working_start(datetime(2026, 12, 14, 12, 30)))

    def test_duration_crosses_break_without_counting_break_time(self):
        finish = self.calendar.add_working_time(datetime(2026, 12, 14, 11), timedelta(hours=2))
        self.assertEqual(datetime(2026, 12, 14, 14), finish)

    def test_duration_can_continue_on_next_date(self):
        finish = self.calendar.add_working_time(datetime(2026, 12, 14, 16), timedelta(hours=3))
        self.assertEqual(datetime(2026, 12, 15, 11), finish)

    def test_start_before_first_interval_moves_to_first_start(self):
        finish = self.calendar.add_working_time(
            datetime(2026, 12, 13, 18), timedelta(hours=1)
        )
        self.assertEqual(datetime(2026, 12, 14, 9), finish)

    def test_working_time_between_outside_calendar_is_zero(self):
        self.assertEqual(
            timedelta(0),
            self.calendar.working_time_between(
                datetime(2026, 12, 13, 8), datetime(2026, 12, 13, 12)
            ),
        )

    def test_insufficient_calendar_horizon_is_reported(self):
        with self.assertRaises(ProductionCalendarError):
            self.calendar.add_working_time(datetime(2026, 12, 15, 10), timedelta(hours=3))

    def test_working_time_between_excludes_gaps(self):
        self.assertEqual(
            timedelta(hours=3),
            self.calendar.working_time_between(datetime(2026, 12, 14, 10), datetime(2026, 12, 14, 14)),
        )


if __name__ == "__main__":
    unittest.main()
