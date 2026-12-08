from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from http_contract.api_error_code import ApiErrorCode
from http_contract.camel_model import CamelModel
from http_contract.utc_datetime import UtcDateTime


class ErrorResponse(CamelModel):
    timestamp: UtcDateTime = Field(default_factory=lambda: datetime.now(UTC))
    status: int = Field(description="HTTP 상태와 같은 값")
    code: str = Field(description="오류 code. 화면 문구는 이 값으로 정한다")
    message: str = Field(
        description="프론트가 모르는 code를 받았을 때 띄울 수 있는 문장",
        examples=["요청 형식이 올바르지 않습니다."],
    )
    details: dict[str, Any] | None = Field(
        description="code마다 정한 모양. 없으면 null"
    )
    trace_id: str = Field(
        description="이 응답을 만든 서버의 요청 ID. X-Trace-Id 헤더와 같다",
        examples=["5c5382bc87df4e1bae0068408fe2575f"],
    )

    @classmethod
    def of(
        cls, error_code: ApiErrorCode, details: BaseModel | None, trace_id: str
    ) -> ErrorResponse:
        return cls(
            status=error_code.status,
            code=error_code.code,
            message=error_code.message,
            details=details.model_dump(mode="json", by_alias=True) if details else None,
            trace_id=trace_id,
        )

    def to_body(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)
