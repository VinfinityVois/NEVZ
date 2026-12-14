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
