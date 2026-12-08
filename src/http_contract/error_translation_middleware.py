from __future__ import annotations

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from http_contract.error_response_translator import ErrorResponseTranslator


class ErrorTranslationMiddleware:
    """안쪽(라우트·의존성·응답 직렬화)에서 올라온 예외를 오류 응답으로 바꾼다."""

    def __init__(self, app: ASGIApp, translator: ErrorResponseTranslator) -> None:
        self.app = app
        self._translator = translator

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:
            if response_started:
                raise
            response = self._translator.translate(Request(scope), exc)
            await response(scope, receive, send)
