from __future__ import annotations

from typing import ClassVar

from exceptions.api_server_bad_response_exception import ApiServerBadResponseException
from exceptions.api_server_call_exception import abApiServerCallException
from exceptions.api_server_error_exception import ApiServerErrorException
from exceptions.api_server_unreachable_exception import ApiServerUnreachableException
from http_contract.api_error_code import ApiErrorCode
from http_contract.common_error_code import CommonErrorCode
from response.api_server_error_code import ApiServerErrorCode
from response.error_code import ErrorCode


class ApiServerErrorTranslator:
    # agent가 만든 요청(값·경로·메서드·헤더)이 틀렸다는 뜻이라 프론트에 넘기지 않는다.
    _AGENT_FAULT_CODES = frozenset(
        code.code
        for code in (
            CommonErrorCode.INVALID_REQUEST,
            CommonErrorCode.NOT_FOUND,
            CommonErrorCode.METHOD_NOT_ALLOWED,
            CommonErrorCode.AUTHENTICATION_REQUIRED,
        )
    )
    _FORWARDED_CODES: ClassVar[dict[str, ApiErrorCode]] = {
        code.code: code
        for code_enum in (CommonErrorCode, ApiServerErrorCode)
        for code in code_enum
    }
    # 상태 보고 라우트의 Lambda authorizer는 토큰을 거절하면 403으로 답한다.
    _GATEWAY_CODES: ClassVar[dict[int, ApiErrorCode]] = {
        401: CommonErrorCode.INVALID_TOKEN,
        403: CommonErrorCode.INVALID_TOKEN,
        429: CommonErrorCode.SERVICE_UNAVAILABLE,
        503: CommonErrorCode.SERVICE_UNAVAILABLE,
        504: CommonErrorCode.SERVICE_UNAVAILABLE,
    }

    @classmethod
    def translate(cls, exc: Exception) -> ApiErrorCode | None:
        if isinstance(exc, ApiServerUnreachableException):
            return CommonErrorCode.SERVICE_UNAVAILABLE
        if isinstance(exc, ApiServerBadResponseException):
            return ErrorCode.API_SERVER_BAD_RESPONSE
        if not isinstance(exc, ApiServerErrorException):
            return None
        if exc.code is None:
            if exc.route_missing:
                return ErrorCode.API_SERVER_BAD_RESPONSE
            return cls._GATEWAY_CODES.get(
                exc.status_code, ErrorCode.API_SERVER_BAD_RESPONSE
            )
        if exc.code in cls._AGENT_FAULT_CODES:
            return CommonErrorCode.INTERNAL_ERROR
        return cls._FORWARDED_CODES.get(exc.code, ErrorCode.API_SERVER_BAD_RESPONSE)

    @staticmethod
    def describe(exc: Exception) -> str | None:
        if isinstance(exc, abApiServerCallException):
            return f"api-server {exc.detail}"
        return None
