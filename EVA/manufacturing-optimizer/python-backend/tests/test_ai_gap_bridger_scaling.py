from ai.gap_bridger import GapBridger


def test_isolated_operation_uses_nearby_numeric_candidates():
    operations = [
        {
            "op_number": str(number),
            "name": f"Операция маршрута {number}",
            "post": 2,
            "drawing": "",
            "prev_ops": [],
            "next_ops": [],
        }
        for number in range(1, 1201)
    ]

    result = GapBridger().propose(
        operations,
        [{"type": "isolated_operation", "op_number": "600"}],
    )

    proposals = result["proposals"]
    assert proposals
    assert len(proposals) <= 8
    assert all(item["from"] != item["to"] for item in proposals)
    assert any("600" in (item["from"], item["to"]) for item in proposals)
    assert {item["from"] for item in proposals} | {item["to"] for item in proposals} <= {
        str(number) for number in range(1, 1201)
    }


def test_dangling_predecessor_uses_indexed_drawing_candidates():
    operations = [
        {
            "op_number": "100",
            "name": "Маршрут А: подготовка",
            "post": 1,
            "drawing": "DRAW-42",
            "prev_ops": [],
            "next_ops": [],
        },
        {
            "op_number": "150",
            "name": "Маршрут А: сборка",
            "post": 2,
            "drawing": "DRAW-42",
            "prev_ops": [],
            "next_ops": [],
        },
        {
            "op_number": "200",
            "name": "Маршрут Б: контроль",
            "post": 6,
            "drawing": "DRAW-99",
            "prev_ops": [],
            "next_ops": [],
        },
    ]

    result = GapBridger().propose(
        operations,
        [{
            "type": "dangling_prev",
            "op_number": "150",
            "ref": "9999",
        }],
    )

    assert any(
        item["from"] == "100" and item["to"] == "150"
        for item in result["proposals"]
    )
