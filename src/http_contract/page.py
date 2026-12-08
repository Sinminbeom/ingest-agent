from __future__ import annotations

import math

from http_contract.camel_model import CamelModel


class Page[T](CamelModel):
    """전체 개수가 필요한 목록. ``page``는 1부터 센다."""

    items: list[T]
    total: int
    page: int
    size: int
    total_pages: int

    @classmethod
    def of(cls, items: list[T], total: int, page: int, size: int) -> Page[T]:
        total_pages = math.ceil(total / size) if size > 0 else 0
        return cls(
            items=items, total=total, page=page, size=size, total_pages=total_pages
        )
