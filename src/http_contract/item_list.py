from __future__ import annotations

from http_contract.camel_model import CamelModel


class ItemList[T](CamelModel):
    """페이지 없이 전부 주는 목록."""

    items: list[T]
