from __future__ import annotations

from pydantic import BaseModel

from http_contract.api_error_code import ApiErrorCode


class ApiException(RuntimeError):
    """오류 응답으로 바뀌는 업무 예외의 기본 형.

    (details는 그 code가 정한 모델 값만 받는다. 모양이 없는 code는 None만 받는다.)
    """

    def __init__(
        self, error_code: ApiErrorCode, details: BaseModel | None = None
    ) -> None:
        if (
            type(details) if details is not None else None
        ) is not error_code.details_type:
            raise TypeError(
                f"{error_code.code}의 details는 {error_code.details_type}이어야 한다: "
                f"{type(details)}"
            )
        super().__init__(error_code.message)
        self.error_code = error_code
        self.details = details
