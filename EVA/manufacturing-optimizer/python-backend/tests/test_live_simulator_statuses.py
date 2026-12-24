from production.live_simulator import LiveProductionSimulator


def _plan():
    return {
        "brigades": [
            {"id": str(index), "name": f"Бригада {index}", "current_load": 50}
            for index in range(1, 6)
        ],
        "tasks": [
            {
                "id": "T1", "op_number": 1, "name": "Уже завершена",
                "duration_hours": 1, "status": "completed", "post": 1,
                "brigade_id": "1", "shift_id": "S1",
            },
            {
                "id": "T2", "op_number": 2, "name": "Продолжается",
                "duration_hours": 1, "status": "in_progress", "post": 2,
                "brigade_id": "2", "shift_id": "S1",
            },
            {
                "id": "T3", "op_number": 3, "name": "Заблокирована",
                "duration_hours": 2, "status": "blocked", "post": 3,
                "brigade_id": "3", "shift_id": "S2",
            },
            {
                "id": "T4", "op_number": 4, "name": "Ждёт предыдущую операцию",
                "duration_hours": 2, "status": "pending", "post": 4,
                "brigade_id": "4", "shift_id": "S2", "dependencies": ["T3"],
            },
            {
                "id": "T5", "op_number": 5, "name": "Готова к запуску",
                "duration_hours": 2, "status": "pending", "post": 5,
                "brigade_id": "5", "shift_id": "S1", "dependencies": ["T1"],
            },
        ],
    }


def test_start_preserves_completed_in_progress_and_blocked_statuses():
    simulator = LiveProductionSimulator()
    state = simulator.start(_plan(), speed=60, auto_events=False)

    assert state["counts"] == {
        "total": 5,
        "completed": 1,
        "in_progress": 2,
        "pending": 0,
        "blocked": 2,
    }
    by_id = {task["id"]: task for task in state["tasks"]}
    assert by_id["T1"]["status"] == "completed"
    assert by_id["T2"]["status"] == "in_progress"
    assert by_id["T3"]["status"] == "blocked"
    assert by_id["T4"]["status"] == "pending"
    assert by_id["T4"]["waiting_reason"].startswith("Ожидает операции")
    assert by_id["T5"]["status"] == "in_progress"

    posts = {item["id"]: item for item in state["posts"]}
    assert posts[3]["status"] == "blocked"
    assert posts[3]["blocked_operations"] == 1

    brigades = {item["id"]: item for item in state["brigades"]}
    assert brigades["3"]["status"] == "blocked"
    assert brigades["3"]["blocked_operations"] == 1


def test_step_updates_completion_and_live_resource_metrics():
    simulator = LiveProductionSimulator()
    simulator.start(_plan(), speed=60, auto_events=False)
    simulator.pause()

    state = simulator.step(60)

    assert state["counts"]["completed"] == 2
    assert state["counts"]["in_progress"] == 1
    assert state["counts"]["blocked"] == 2
    assert state["progress_percent"] > 20
    posts = {item["id"]: item for item in state["posts"]}
    assert posts[2]["completed_operations"] == 1
    assert posts[2]["active_operations"] == 0
