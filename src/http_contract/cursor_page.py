from __future__ import annotations

from pydantic import Field

from http_contract.camel_model import CamelModel


class CursorPage[T](CamelModel):
    """계속 늘어나는 큰 목록. 전체 개수를 세지 않는다.

    (``nextCursor``를 다음 요청의 ``cursor``로 보내면 이어서 조회한다.)
    """

    items: list[T]
    next_cursor: str | None = Field(default=None, examples=["eyJpZCI6IDEyMzR9"])
    has_more: bool = False
