from __future__ import annotations

from datetime import UTC, datetime
from typing import Self

from pydantic import Field

from http_contract.camel_model import CamelModel
from http_contract.utc_datetime import UtcDateTime


class ApiResponse[T](CamelModel):
    """성공 응답 본문.

    (``status``는 라우트가 선언한 HTTP 상태와 같아야 한다. 생성은 ``status_code=201``과 ``created``를,
    비동기 작업 시작은 ``status_code=202``와 ``accepted``를 함께 쓴다.)
    """

    timestamp: UtcDateTime = Field(default_factory=lambda: datetime.now(UTC))
    status: int = Field(description="HTTP 상태와 같은 값")
    data: T

    @classmethod
    def ok(cls, data: T) -> Self:
        return cls(status=200, data=data)

    @classmethod
    def created(cls, data: T) -> Self:
        return cls(status=201, data=data)

    @classmethod
    def accepted(cls, data: T) -> Self:
        return cls(status=202, data=data)
