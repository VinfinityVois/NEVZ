"""Pure domain model for the six production posts.

This module deliberately has no SQLite or UI dependencies. It is safe to import
in tests and can be integrated with persistence after the production rules are
confirmed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional


POST_IDS = (1, 2, 3, 4, 5, 6)


class ProductionModelError(ValueError):
    """Raised when a post configuration or assignment is invalid."""


@dataclass(frozen=True)
class ProductionPost:
    id: int
    name: str
    is_active: bool = True
    description: str = ""
    capacity_hours_per_shift: Optional[float] = None
    allowed_operation_types: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if self.id not in POST_IDS:
            raise ProductionModelError(
                f"Номер поста должен быть в диапазоне 1–6, получено: {self.id!r}"
            )
        if not self.name or not self.name.strip():
            raise ProductionModelError("Название поста не может быть пустым")
        if self.capacity_hours_per_shift is not None:
            if self.capacity_hours_per_shift <= 0:
                raise ProductionModelError(
                    "Мощность поста за смену должна быть положительным числом"
                )


class SixPostProductionModel:
    """Validated registry for exactly six numbered production posts."""

    def __init__(self, posts: Optional[Iterable[ProductionPost]] = None) -> None:
        supplied = list(posts) if posts is not None else [
            ProductionPost(id=post_id, name=f"Пост {post_id}")
            for post_id in POST_IDS
        ]
        by_id: dict[int, ProductionPost] = {}
        for post in supplied:
            if post.id in by_id:
                raise ProductionModelError(f"Пост {post.id} указан повторно")
            by_id[post.id] = post

        missing = sorted(set(POST_IDS) - set(by_id))
        extra = sorted(set(by_id) - set(POST_IDS))
        if missing or extra:
            details = []
            if missing:
                details.append(f"отсутствуют посты: {missing}")
            if extra:
                details.append(f"лишние посты: {extra}")
            raise ProductionModelError("; ".join(details))

        self._posts = by_id

    @property
    def posts(self) -> tuple[ProductionPost, ...]:
        return tuple(self._posts[post_id] for post_id in POST_IDS)

    def get_post(self, post_id: int) -> ProductionPost:
        if isinstance(post_id, bool) or not isinstance(post_id, int):
            raise ProductionModelError("Номер поста должен быть целым числом")
        if post_id not in self._posts:
            raise ProductionModelError(
                f"Недопустимый номер поста {post_id}; разрешены 1–6"
            )
        return self._posts[post_id]

    def validate_assignment(
        self,
        post_id: Optional[int],
        operation_type: Optional[str] = None,
    ) -> Optional[ProductionPost]:
        """Validate an operation's post assignment.

        None is accepted for draft/unassigned operations. A disabled post or
        incompatible operation type is rejected. An empty allow-list means
        that no operation-type restriction has been configured.
        """
        if post_id is None:
            return None

        post = self.get_post(post_id)
        if not post.is_active:
            raise ProductionModelError(f"Пост {post_id} отключён")

        allowed = set(post.allowed_operation_types)
        if allowed and operation_type not in allowed:
            raise ProductionModelError(
                f"Операция типа {operation_type!r} не разрешена на посту {post_id}"
            )
        return post



def analyze_post_conflicts(
    scheduled_tasks: Iterable[dict],
    model: Optional[SixPostProductionModel] = None,
) -> list[dict]:
    """Report simultaneous assignments to the same single-capacity post.

    This is diagnostic only: it never changes dates or drops operations.
    """
    from datetime import datetime

    registry = model or SixPostProductionModel()
    grouped: dict[int, list[dict]] = {}

    def parse(value):
        if not value:
            return None
        try:
            result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            # Compare instants consistently when one source omits a timezone.
            return result.replace(tzinfo=None)
        except (TypeError, ValueError):
            return None

    conflicts: list[dict] = []
    for task in scheduled_tasks:
        post_id = task.get("post")
        if post_id is None:
            continue
        try:
            post = registry.get_post(post_id)
        except ProductionModelError:
            conflicts.append({
                "type": "invalid_post",
                "task_id": task.get("id"),
                "post_id": post_id,
                "message": f"Операция {task.get('id')} назначена на неизвестный пост {post_id}",
            })
            continue

        start = parse(task.get("start"))
        end = parse(task.get("end"))
        if not post.is_active:
            conflicts.append({
                "type": "disabled_post",
                "post_id": post.id,
                "task_id": task.get("id"),
                "message": f"Пост {post.id} отключён, но на него назначена операция {task.get('id')}",
            })
        if start is None or end is None or end <= start:
            continue
        grouped.setdefault(post.id, []).append({
            "id": task.get("id"),
            "start": start,
            "end": end,
        })

    for post_id, tasks in grouped.items():
        ordered = sorted(tasks, key=lambda item: (item["start"], item["end"]))
        for index, current in enumerate(ordered):
            for other in ordered[index + 1:]:
                if other["start"] >= current["end"]:
                    break
                if current["start"] < other["end"] and other["start"] < current["end"]:
                    conflicts.append({
                        "type": "post_overlap",
                        "post_id": post_id,
                        "task_ids": [current["id"], other["id"]],
                        "overlap_start": max(current["start"], other["start"]).isoformat(),
                        "overlap_end": min(current["end"], other["end"]).isoformat(),
                        "message": (
                            f"Пересечение операций {current['id']} и {other['id']} "
                            f"на посту {post_id}"
                        ),
                    })
    return conflicts



def apply_post_constraints(
    scheduled_tasks: Iterable[dict],
    source_tasks: Iterable[dict],
    model: Optional[SixPostProductionModel] = None,
) -> tuple[list[dict], dict]:
    """Shift tasks to respect single-capacity post occupancy and dependencies.

    Input times are relative CPM day values (es/ef). Tasks without a post still
    inherit dependency delays but do not reserve a post. The function is pure:
    input dictionaries are never mutated.
    """
    from copy import deepcopy
    import networkx as nx

    scheduled = [deepcopy(task) for task in scheduled_tasks]
    source_by_id = {str(task.get("id")): task for task in source_tasks}
    scheduled_by_id = {str(task.get("id")): task for task in scheduled}

    graph = nx.DiGraph()
    for task_id in scheduled_by_id:
        graph.add_node(task_id)

    for task_id, source in source_by_id.items():
        if task_id not in scheduled_by_id:
            continue
        dependencies = source.get("dependencies") or source.get("predecessors") or []
        for dependency in dependencies:
            predecessor_id = str(dependency)
            if predecessor_id in scheduled_by_id:
                graph.add_edge(predecessor_id, task_id)

    if not nx.is_directed_acyclic_graph(graph):
        raise ProductionModelError("Невозможно учесть посты: обнаружен цикл зависимостей")

    registry = model or SixPostProductionModel()
    post_available: dict[int, float] = {}
    finish_by_id: dict[str, float] = {}
    shifts: list[dict] = []

    ordered_ids = nx.lexicographical_topological_sort(
        graph,
        key=lambda task_id: (
            float(scheduled_by_id[task_id].get("es", 0) or 0),
            task_id,
        ),
    )
    for task_id in ordered_ids:
        task = scheduled_by_id[task_id]
        source = source_by_id.get(task_id, {})
        original_start = float(task.get("es", 0) or 0)
        duration = float(task.get("duration", source.get("duration_days", 1)) or 0)
        if duration <= 0:
            raise ProductionModelError(f"У операции {task_id} некорректная длительность")

        predecessor_finish = max(
            (finish_by_id[pred] for pred in graph.predecessors(task_id)),
            default=0.0,
        )
        start = max(original_start, predecessor_finish)
        raw_post = source.get("post", task.get("post"))
        if raw_post is not None:
            post = registry.validate_assignment(raw_post)
            start = max(start, post_available.get(post.id, 0.0))
            post_available[post.id] = start + duration
            task["post"] = post.id

        end = start + duration
        task["es"] = round(start, 6)
        task["ef"] = round(end, 6)
        task["post_shift_days"] = round(start - original_start, 6)
        finish_by_id[task_id] = end

        if start > original_start + 1e-9:
            shifts.append({
                "task_id": task_id,
                "post_id": raw_post,
                "shift_days": round(start - original_start, 6),
                "reason": "post_capacity_or_predecessor",
            })

    ordered = [scheduled_by_id[str(task.get("id"))] for task in scheduled]
    original_end = max((float(task.get("ef", 0) or 0) for task in scheduled), default=0.0)
    new_end = max(finish_by_id.values(), default=0.0)
    return ordered, {
        "applied": bool(shifts),
        "shifted_tasks": shifts,
        "shifted_tasks_count": len(shifts),
        "original_duration_days": round(original_end, 6),
        "new_duration_days": round(new_end, 6),
        "extension_days": round(max(0.0, new_end - original_end), 6),
    }


def analyze_brigade_conflicts(scheduled_tasks: Iterable[dict]) -> list[dict]:
    """Report overlapping tasks assigned to the same brigade."""
    from datetime import datetime

    def parse(value):
        if not value:
            return None
        try:
            result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return result.replace(tzinfo=None)
        except (TypeError, ValueError):
            return None

    grouped: dict[str, list[dict]] = {}
    for task in scheduled_tasks:
        brigade_id = task.get("brigade_id")
        if brigade_id is None:
            continue
        start, end = parse(task.get("start")), parse(task.get("end"))
        if start is None or end is None or end <= start:
            continue
        grouped.setdefault(str(brigade_id), []).append({"id": task.get("id"), "start": start, "end": end})

    conflicts = []
    for brigade_id, tasks in grouped.items():
        ordered = sorted(tasks, key=lambda item: (item["start"], item["end"]))
        for index, current in enumerate(ordered):
            for other in ordered[index + 1:]:
                if other["start"] >= current["end"]:
                    break
                if current["start"] < other["end"] and other["start"] < current["end"]:
                    conflicts.append({
                        "type": "brigade_overlap",
                        "brigade_id": brigade_id,
                        "task_ids": [current["id"], other["id"]],
                        "overlap_start": max(current["start"], other["start"]).isoformat(),
                        "overlap_end": min(current["end"], other["end"]).isoformat(),
                        "message": f"Пересечение операций {current['id']} и {other['id']} у бригады {brigade_id}",
                    })
    return conflicts


def apply_resource_constraints(
    scheduled_tasks: Iterable[dict],
    source_tasks: Iterable[dict],
    model: Optional[SixPostProductionModel] = None,
) -> tuple[list[dict], dict]:
    """Apply single-occupancy constraints for both posts and brigades."""
    from copy import deepcopy
    import networkx as nx

    scheduled = [deepcopy(task) for task in scheduled_tasks]
    source_by_id = {str(task.get("id")): task for task in source_tasks}
    scheduled_by_id = {str(task.get("id")): task for task in scheduled}

    graph = nx.DiGraph()
    graph.add_nodes_from(scheduled_by_id)
    for task_id, source in source_by_id.items():
        if task_id not in scheduled_by_id:
            continue
        dependencies = source.get("dependencies") or source.get("predecessors") or []
        for dependency in dependencies:
            predecessor_id = str(dependency)
            if predecessor_id in scheduled_by_id:
                graph.add_edge(predecessor_id, task_id)

    if not nx.is_directed_acyclic_graph(graph):
        raise ProductionModelError("Невозможно выровнять ресурсы: обнаружен цикл зависимостей")

    registry = model or SixPostProductionModel()
    post_available: dict[int, float] = {}
    brigade_available: dict[str, float] = {}
    finish_by_id: dict[str, float] = {}
    shifts: list[dict] = []

    ordered_ids = nx.lexicographical_topological_sort(
        graph,
        key=lambda task_id: (float(scheduled_by_id[task_id].get("es", 0) or 0), task_id),
    )
    for task_id in ordered_ids:
        task = scheduled_by_id[task_id]
        source = source_by_id.get(task_id, {})
        original_start = float(task.get("es", 0) or 0)
        duration = float(task.get("duration", source.get("duration_days", 1)) or 0)
        if duration <= 0:
            raise ProductionModelError(f"У операции {task_id} некорректная длительность")

        predecessor_finish = max(
            (finish_by_id[pred] for pred in graph.predecessors(task_id)),
            default=0.0,
        )
        start = max(original_start, predecessor_finish)
        raw_post = source.get("post", task.get("post"))
        raw_brigade = source.get("brigade_id", task.get("brigade_id"))

        post = registry.validate_assignment(raw_post) if raw_post is not None else None
        brigade_key = str(raw_brigade) if raw_brigade is not None else None
        if post is not None:
            start = max(start, post_available.get(post.id, 0.0))
        if brigade_key is not None:
            start = max(start, brigade_available.get(brigade_key, 0.0))

        end = start + duration
        if post is not None:
            post_available[post.id] = end
            task["post"] = post.id
        if brigade_key is not None:
            brigade_available[brigade_key] = end
            task["brigade_id"] = brigade_key

        task["es"] = round(start, 6)
        task["ef"] = round(end, 6)
        task["post_shift_days"] = round(start - original_start, 6) if post else 0.0
        task["brigade_shift_days"] = round(start - original_start, 6) if brigade_key else 0.0
        finish_by_id[task_id] = end

        if start > original_start + 1e-9:
            shifts.append({
                "task_id": task_id,
                "post_id": raw_post,
                "brigade_id": raw_brigade,
                "shift_days": round(start - original_start, 6),
                "reason": "dependency_post_or_brigade_availability",
            })

    ordered = [scheduled_by_id[str(task.get("id"))] for task in scheduled]
    original_end = max((float(task.get("ef", 0) or 0) for task in scheduled), default=0.0)
    new_end = max(finish_by_id.values(), default=0.0)
    return ordered, {
        "applied": bool(shifts),
        "shifted_tasks": shifts,
        "shifted_tasks_count": len(shifts),
        "original_duration_days": round(original_end, 6),
        "new_duration_days": round(new_end, 6),
        "extension_days": round(max(0.0, new_end - original_end), 6),
    }
