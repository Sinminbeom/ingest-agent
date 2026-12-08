from __future__ import annotations

from enum import Enum

from pydantic import BaseModel


class ApiErrorCode(Enum):
    """오류 code Enum의 바탕. 멤버 이름이 곧 응답의 code 문자열이다.

    (code 하나에 상태·문구·details 모양이 하나씩 정해진다. 멤버는 하위 Enum에 둔다.)
    """

    def __init__(
        self,
        status: int,
        message: str,
        details_type: type[BaseModel] | None = None,
    ) -> None:
        self.status = status
        self.message = message
        self.details_type = details_type

    @property
    def code(self) -> str:
        return self.name
