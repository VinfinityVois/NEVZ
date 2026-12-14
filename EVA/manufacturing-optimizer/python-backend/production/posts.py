"""Базовая модель шести производственных постов.

Посты являются отдельными производственными ресурсами. На первом этапе
модуль не меняет SQLite: конфигурация задаётся приложением, а занятость
проверяется по интервалам готового расписания.
"""
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

POST_COUNT = 6


def get_posts(config: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Возвращает конфигурацию постов 1..6 с безопасными значениями по умолчанию."""
    config = config or {}
    configured = config.get("production_posts") or []
    by_id = {}
    for item in configured:
        try:
            post_id = int(item.get("id"))
        except (TypeError, ValueError, AttributeError):
            continue
        if 1 <= post_id <= POST_COUNT:
            by_id[post_id] = item

    posts = []
    for post_id in range(1, POST_COUNT + 1):
        item = by_id.get(post_id, {})
        posts.append({
            "id": post_id,
            "name": str(item.get("name") or f"Пост {post_id}"),
            "enabled": bool(item.get("enabled", True)),
            "capacity": max(1, int(item.get("capacity", 1) or 1)),
            "allowed_skills": list(item.get("allowed_skills") or []),
            "description": str(item.get("description") or ""),
        })
    return posts


def validate_task_posts(tasks: Iterable[Dict[str, Any]]) -> None:
    """Проверяет, что назначение операции ссылается только на посты 1..6."""
    for task in tasks:
        value = task.get("post")
        if value in (None, ""):
            continue
        if isinstance(value, bool):
            raise ValueError(f"Операция {task.get('id')} содержит некорректный номер поста")
        try:
            post_id = int(value)
        except (TypeError, ValueError):
            raise ValueError(f"Операция {task.get('id')} содержит некорректный номер поста: {value!r}")
        if str(post_id) != str(value).strip() and not isinstance(value, int):
            raise ValueError(f"Операция {task.get('id')} содержит некорректный номер поста: {value!r}")
        if not 1 <= post_id <= POST_COUNT:
            raise ValueError(
                f"Операция {task.get('id')}: пост должен быть в диапазоне 1..{POST_COUNT}, получено {post_id}"
            )


def _parse_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def analyze_post_conflicts(
    scheduled_tasks: Iterable[Dict[str, Any]],
    posts: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Находит пересекающиеся интервалы операций на одном посту.

    Пока capacity=1 означает одну операцию одновременно. Конфликты только
    диагностируются: план автоматически не переставляется и не теряет задачи.
    """
    post_map = {p["id"]: p for p in (posts or get_posts())}
    grouped: Dict[int, List[Dict[str, Any]]] = {}
    for task in scheduled_tasks:
        raw_post = task.get("post")
        if raw_post in (None, ""):
            continue
        try:
            post_id = int(raw_post)
        except (TypeError, ValueError):
            continue
        if post_id not in post_map:
            continue
        start = _parse_datetime(task.get("start"))
        end = _parse_datetime(task.get("end"))
        if start is None or end is None or end <= start:
            continue
        grouped.setdefault(post_id, []).append({
            "id": task.get("id"),
            "name": task.get("name"),
            "start": start,
            "end": end,
        })

    conflicts = []
    for post_id, tasks in grouped.items():
        post = post_map[post_id]
        if not post.get("enabled", True):
            for task in tasks:
                conflicts.append({
                    "type": "disabled_post",
                    "post_id": post_id,
                    "post_name": post["name"],
                    "task_id": task["id"],
                    "message": f"{post['name']} отключён, но на него назначена операция {task['id']}",
                })
        ordered = sorted(tasks, key=lambda x: (x["start"], x["end"]))
        for index, current in enumerate(ordered):
            for other in ordered[index + 1:]:
                if other["start"] >= current["end"]:
                    break
                if current["start"] < other["end"] and other["start"] < current["end"]:
                    conflicts.append({
                        "type": "post_overlap",
                        "post_id": post_id,
                        "post_name": post["name"],
                        "task_ids": [current["id"], other["id"]],
                        "overlap_start": max(current["start"], other["start"]).isoformat(),
                        "overlap_end": min(current["end"], other["end"]).isoformat(),
                        "message": (
                            f"Пересечение операций {current['id']} и {other['id']} "
                            f"на {post['name']}"
                        ),
                    })
    return conflicts
