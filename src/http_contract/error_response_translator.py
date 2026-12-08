from __future__ import annotations

import traceback
from collections.abc import Callable, Sequence
from typing import ClassVar

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from pydantic.alias_generators import to_camel
from python_library.logger.app_logger import AppLogger
from starlette.exceptions import HTTPException

from http_contract.api_error_code import ApiErrorCode
from http_contract.api_exception import ApiException
from http_contract.common_error_code import CommonErrorCode
from http_contract.error_response import ErrorResponse
from http_contract.field_error import FieldError
from http_contract.invalid_request_details import InvalidRequestDetails
from http_contract.request_logging import trace_id_var


class ErrorResponseTranslator:
    """예외를 오류 응답으로 바꾼다.

    (``external_translators``는 바깥 예외(DB 제약 위반 등)를 code로 바꾸는 함수다. 앞에서부터 처음 code를 낸 것을 쓰고,
    모두 None이면 500이다. ``external_describers``는 바깥 예외를 로그 한 줄로 바꾸는 함수다. 한 줄을 돌려주면
    5xx 로그에 예외 문구 대신 그 줄과 호출 위치만 남긴다.)
    """

    _BODY_INVALID = "body_invalid"
    _FRAMEWORK_CODES: ClassVar[dict[int, CommonErrorCode]] = {
        400: CommonErrorCode.INVALID_REQUEST,
        404: CommonErrorCode.NOT_FOUND,
        405: CommonErrorCode.METHOD_NOT_ALLOWED,
    }

    def __init__(
        self,
        external_translators: Sequence[Callable[[Exception], ApiErrorCode | None]] = (),
        external_describers: Sequence[Callable[[Exception], str | None]] = (),
    ) -> None:
        self._external_translators = external_translators
        self._external_describers = external_describers

    async def handle(self, request: Request, exc: Exception) -> JSONResponse:
        return self.translate(request, exc)

    def translate(self, request: Request, exc: Exception) -> JSONResponse:
        error_code, details, headers = self._classify(exc)
        self._log(request, exc, error_code, details)
        body = ErrorResponse.of(error_code, details, trace_id_var.get()).to_body()
        return JSONResponse(
            status_code=error_code.status, content=body, headers=headers
        )

    def _classify(
        self, exc: Exception
    ) -> tuple[ApiErrorCode, BaseModel | None, dict[str, str] | None]:
        if isinstance(exc, ApiException):
            return exc.error_code, exc.details, None
        if isinstance(exc, RequestValidationError):
            return CommonErrorCode.INVALID_REQUEST, self._to_field_errors(exc), None
        if isinstance(exc, HTTPException):
            error_code = self._FRAMEWORK_CODES.get(
                exc.status_code, CommonErrorCode.INTERNAL_ERROR
            )
            if error_code is CommonErrorCode.INVALID_REQUEST:
                # FastAPI가 JSON이 아닌 본문·multipart를 읽지 못하면 400 HTTPException을 올린다.
                return error_code, self._build_body_invalid(), None
            return error_code, None, dict(exc.headers) if exc.headers else None
        for translate_external in self._external_translators:
            error_code = translate_external(exc)
            if error_code is not None:
                return error_code, None, None
        return CommonErrorCode.INTERNAL_ERROR, None, None

    @classmethod
    def _build_body_invalid(cls) -> InvalidRequestDetails:
        return InvalidRequestDetails(
            field_errors=[FieldError(field="", reason=cls._BODY_INVALID)]
        )

    @classmethod
    def _to_field_errors(cls, exc: RequestValidationError) -> InvalidRequestDetails:
        # 같은 입력을 여러 의존성이 선언하면 FastAPI가 같은 오류를 여러 번 낸다.
        pairs = dict.fromkeys(
            (cls._to_field_path(error), error["type"]) for error in exc.errors()
        )
        return InvalidRequestDetails(
            field_errors=[
                FieldError(field=field, reason=reason) for field, reason in pairs
            ]
        )

    @staticmethod
    def _to_field_path(error: dict) -> str:
        if error["type"] == "json_invalid":
            # JSON 문법 오류의 위치는 글자 위치라 칸이 아니다.
            return ""
        location, *parts = error.get("loc") or ("",)
        if location != "header":
            # 빠진 칸·경로 변수는 파이썬 이름으로 온다. 이미 camel인 이름은 그대로다.
            parts = [to_camel(p) if isinstance(p, str) else p for p in parts]
        return ".".join(str(part) for part in parts)

    def _log(
        self,
        request: Request,
        exc: Exception,
        error_code: ApiErrorCode,
        details: BaseModel | None,
    ) -> None:
        summary = f"[{error_code.code}] {request.method} {request.url.path} -> {error_code.status}"
        if error_code.status >= 500:
            description = self._describe_external(exc)
            if description is None:
                AppLogger.instance().error(f"{summary}: {exc!r}", exc_info=True)
            else:
                # 바깥 예외 문구에는 행 값·입력 값이 들어갈 수 있어 호출 위치(stack frame)만 남긴다.
                frames = "".join(traceback.format_tb(exc.__traceback__))
                AppLogger.instance().error(f"{summary}: {description}\n{frames}")
            return
        if details is not None:
            summary += f" {details.model_dump(mode='json', by_alias=True)}"
        AppLogger.instance().warning(summary)

    def _describe_external(self, exc: Exception) -> str | None:
        for describe_external in self._external_describers:
            description = describe_external(exc)
            if description is not None:
                return description
        return None
