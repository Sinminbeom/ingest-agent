from __future__ import annotations

import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from python_library.logger.app_logger import AppLogger
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware

from http_contract.common_error_code import CommonErrorCode
from http_contract.error_response import ErrorResponse
from http_contract.error_response_translator import ErrorResponseTranslator
from http_contract.error_translation_middleware import ErrorTranslationMiddleware
from http_contract.request_logging import (
    TRACE_ID_UNSET,
    RequestLoggingMiddleware,
    trace_id_var,
)


class ErrorHandlingInstaller:
    """모든 응답이 오류 본문과 X-Trace-Id를 갖도록 앱에 처리기와 미들웨어를 건다.

    미들웨어는 바깥부터 ServerErrorMiddleware(`_respond_last_resort`) → CORSMiddleware →
    RequestLoggingMiddleware → ErrorTranslationMiddleware → 라우트 순이다.
    (이 설치보다 먼저 더한 미들웨어는 오류 변환 안쪽에 놓인다.)
    """

    _CORS_ALLOW_ORIGIN = "*"

    @classmethod
    def install(cls, app: FastAPI, translator: ErrorResponseTranslator) -> None:
        app.router.redirect_slashes = False
        app.add_exception_handler(HTTPException, translator.handle)
        app.add_exception_handler(RequestValidationError, translator.handle)
        app.add_middleware(ErrorTranslationMiddleware, translator=translator)
        app.add_middleware(RequestLoggingMiddleware)
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[cls._CORS_ALLOW_ORIGIN],
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        app.add_exception_handler(Exception, cls._respond_last_resort)

    @staticmethod
    async def _respond_last_resort(request: Request, exc: Exception) -> JSONResponse:
        trace_id = trace_id_var.get()
        if trace_id == TRACE_ID_UNSET:
            trace_id = uuid.uuid4().hex
        AppLogger.instance().error(
            f"[{CommonErrorCode.INTERNAL_ERROR.code}] middleware error at "
            f"{request.method} {request.url.path}: {exc!r}",
            exc_info=True,
        )
        # CORS·trace 미들웨어 바깥이라 두 헤더를 직접 붙인다.
        headers = {"X-Trace-Id": trace_id}
        if "origin" in request.headers:
            headers["Access-Control-Allow-Origin"] = (
                ErrorHandlingInstaller._CORS_ALLOW_ORIGIN
            )
        return JSONResponse(
            status_code=CommonErrorCode.INTERNAL_ERROR.status,
            content=ErrorResponse.of(
                CommonErrorCode.INTERNAL_ERROR, None, trace_id
            ).to_body(),
            headers=headers,
        )
