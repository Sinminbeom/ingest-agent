from __future__ import annotations

from collections.abc import Iterable

from http_contract.api_exception import ApiException
from http_contract.common_error_code import CommonErrorCode
from http_contract.field_error import FieldError
from http_contract.invalid_request_details import InvalidRequestDetails


class InvalidRequestException(ApiException):
    def __init__(self, field_errors: Iterable[FieldError]) -> None:
        super().__init__(
            CommonErrorCode.INVALID_REQUEST,
            InvalidRequestDetails(field_errors=list(field_errors)),
        )

    @classmethod
    def of(cls, field: str, reason: str) -> InvalidRequestException:
        return cls([FieldError(field=field, reason=reason)])
