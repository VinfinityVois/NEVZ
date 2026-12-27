from copy import deepcopy

from ai.scenario_simulator import ScenarioSimulator


class _FakeScheduler:
    def __init__(self):
        self.last_tasks = None

    def build_schedule(self, **kwargs):
        self.last_tasks = deepcopy(kwargs["tasks"])
        total = sum(float(task.get("duration_days") or task.get("duration") or 0) for task in self.last_tasks)
        return {
            "tasks": self.last_tasks,
            "total_duration_days": total,
            "critical_path_ids": [],
            "end_date": "2026-01-10",
        }


class _FakeBottlenecks:
    def analyze(self, **kwargs):
        return []


def _simulator():
    simulator = ScenarioSimulator()
    simulator.scheduler = _FakeScheduler()
    simulator.bottleneck_analyzer = _FakeBottlenecks()
    return simulator


def _base_plan():
    return {
        "tasks": [
            {"id": "200001", "name": "Монтаж", "duration": 4.0, "duration_days": 4.0, "brigade_id": "1"}
        ],
        "brigades": [{"id": "1", "name": "Бригада 1", "current_load": 20}],
        "total_duration_days": 4.0,
        "critical_path_ids": [],
        "end_date": "2026-01-10",
    }


def test_duration_multiplier_applies_without_task_delay():
    simulator = _simulator()
    result = simulator.run_scenario(
        base_plan=_base_plan(),
        scenario={
            "name": "Рост трудоёмкости",
            "duration_multipliers": {"200001": 1.5},
        },
        brigades=_base_plan()["brigades"],
    )

    assert result["affected_tasks"][0]["old_duration"] == 4.0
    assert result["affected_tasks"][0]["new_duration"] == 6.0
    assert result["affected_tasks"][0]["extra_days"] == 0.0
    assert result["affected_tasks"][0]["duration_multiplier"] == 1.5
    assert simulator.scheduler.last_tasks[0]["duration_days"] == 6.0


def test_delay_and_duration_multiplier_are_combined():
    simulator = _simulator()
    result = simulator.run_scenario(
        base_plan=_base_plan(),
        scenario={
            "name": "Задержка и увеличение длительности",
            "task_delays": {"200001": 2.0},
            "duration_multipliers": {"200001": 1.5},
        },
        brigades=_base_plan()["brigades"],
    )

    assert result["affected_tasks"][0]["new_duration"] == 9.0
    assert simulator.scheduler.last_tasks[0]["duration_days"] == 9.0


def test_disabled_brigade_reassignment_prefers_lowest_current_load():
    simulator = _simulator()
    plan = _base_plan()
    plan["tasks"][0]["brigade_id"] = "1"
    brigades = [
        {"id": "1", "name": "Недоступная", "current_load": 10},
        {"id": "2", "name": "Перегруженная", "current_load": 85},
        {"id": "3", "name": "Свободнее", "current_load": 15},
    ]

    result = simulator.run_scenario(
        base_plan=plan,
        scenario={"name": "Недоступность бригады", "disabled_brigades": ["1"]},
        brigades=brigades,
    )

    assert result["reassigned_tasks"] == [
        {"task_id": "200001", "from_brigade": "1", "to_brigade": "3"}
    ]
    assert simulator.scheduler.last_tasks[0]["brigade_id"] == "3"


def test_invalid_duration_multiplier_is_rejected():
    simulator = _simulator()
    try:
        simulator.run_scenario(
            base_plan=_base_plan(),
            scenario={"name": "Invalid", "duration_multipliers": {"200001": 0}},
            brigades=_base_plan()["brigades"],
        )
    except ValueError as exc:
        assert "больше нуля" in str(exc)
    else:
        raise AssertionError("A zero duration multiplier must be rejected")
