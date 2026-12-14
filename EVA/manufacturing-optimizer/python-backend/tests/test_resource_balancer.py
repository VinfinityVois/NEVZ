import unittest
from datetime import datetime

from production.calendar import WorkingInterval
from production.resource_balancer import choose_brigade


class BrigadeBalancerTests(unittest.TestCase):
    def test_chooses_earliest_feasible_completion_before_preference(self):
        availability = {
            "b1": [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 12))],
            "b2": [WorkingInterval(datetime(2026, 12, 14, 10), datetime(2026, 12, 14, 18))],
        }
        selected = choose_brigade(
            ["b1", "b2"], availability, {}, datetime(2026, 12, 14, 8),
            policy="continuous", duration_hours=2, preferred_brigade="b2",
        )
        self.assertEqual("b1", selected)

    def test_chooses_lower_booked_load_when_completion_is_equal(self):
        availability = {
            "b1": [WorkingInterval(datetime(2026, 12, 14, 10), datetime(2026, 12, 14, 14))],
            "b2": [WorkingInterval(datetime(2026, 12, 14, 10), datetime(2026, 12, 14, 14))],
        }
        reservations = {
            "b1": [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 10))],
            "b2": [],
        }
        selected = choose_brigade(
            ["b1", "b2"], availability, reservations, datetime(2026, 12, 14, 8),
            policy="continuous", duration_hours=2,
        )
        self.assertEqual("b2", selected)

    def test_preferred_brigade_breaks_a_complete_tie(self):
        interval = [WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 16))]
        selected = choose_brigade(
            ["b1", "b2"], {"b1": interval, "b2": interval}, {},
            datetime(2026, 12, 14, 8), policy="continuous",
            duration_hours=2, preferred_brigade="b2",
        )
        self.assertEqual("b2", selected)

    def test_interruptible_operation_can_use_multiple_shifts(self):
        availability = {
            "b1": [
                WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 10)),
                WorkingInterval(datetime(2026, 12, 14, 13), datetime(2026, 12, 14, 16)),
            ]
        }
        selected = choose_brigade(
            ["b1"], availability, {}, datetime(2026, 12, 14, 8),
            policy="interruptible", duration_hours=4,
        )
        self.assertEqual("b1", selected)

    def test_phase_boundary_requires_each_phase_to_fit_contiguously(self):
        availability = {
            "b1": [
                WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 10)),
                WorkingInterval(datetime(2026, 12, 14, 11), datetime(2026, 12, 14, 16)),
            ],
            "b2": [
                WorkingInterval(datetime(2026, 12, 14, 8), datetime(2026, 12, 14, 12)),
                WorkingInterval(datetime(2026, 12, 14, 13), datetime(2026, 12, 14, 16)),
            ],
        }
        selected = choose_brigade(
            ["b1", "b2"], availability, {}, datetime(2026, 12, 14, 8),
            policy="phase_boundary", duration_hours=5, phases_hours=[3, 2],
        )
        self.assertEqual("b2", selected)

    def test_returns_none_when_no_brigade_can_complete_the_operation(self):
        selected = choose_brigade(
            ["b1"], {"b1": []}, {}, datetime(2026, 12, 14, 8),
            policy="continuous", duration_hours=2,
        )
        self.assertIsNone(selected)


if __name__ == "__main__":
    unittest.main()
