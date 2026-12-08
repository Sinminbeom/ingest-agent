"""실제 앱의 응답을 OAS 선언과 대조하는 테스트 도구.

``OasContractApp``으로 감싼 앱이 응답할 때마다 그 작업의 OAS 선언과 비교한다. 다르면 그 응답을 받은
테스트 클라이언트 호출이 AssertionError로 실패한다.

- 선언하지 않은 상태, 선언하지 않은 오류 code, 본문 스키마 불일치는 실패다.
- 성공 본문의 ``status``가 HTTP 상태와 다르면 실패다.
- 500은 늘 실패다. 500을 일부러 확인하는 테스트만 ``allow_server_error=True``로 감싼다.
- 모든 응답에 ``X-Trace-Id``가 있고 오류 본문의 ``traceId``와 같아야 한다.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient, Response
from jsonschema import Draft202012Validator
from starlette.routing import Match
from starlette.types import Message, Receive, Scope, Send

from http_contract.common_error_code import CommonErrorCode
from http_contract.openapi_error_responses import OpenApiErrorResponses

# 라우트에 닿지 않은 응답이 낼 수 있는 code
_OUTSIDE_ROUTE_CODES = {
    code.status: OpenApiErrorResponses.to_schema_name(code)
    for code in (
        CommonErrorCode.NOT_FOUND,
        CommonErrorCode.METHOD_NOT_ALLOWED,
        CommonErrorCode.INTERNAL_ERROR,
    )
}


class OasContractApp:
    def __init__(self, app: FastAPI, *, allow_server_error: bool = False) -> None:
        self.app = app
        self._allow_server_error = allow_server_error
        self._openapi = app.openapi()
        self.violations: list[str] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start: Message = {}
        body = bytearray()

        async def capture(message: Message) -> None:
            if message["type"] == "http.response.start":
                start.update(message)
            elif message["type"] == "http.response.body":
                body.extend(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            # Starlette는 500을 보낸 뒤에도 예외를 다시 올리므로 보낸 응답은 여기서 본다.
            if start:
                try:
                    self._check(scope, start, bytes(body))
                except AssertionError as e:
                    self.violations.append(str(e))

    def _check(self, scope: Scope, start: Message, body: bytes) -> None:
        status: int = start["status"]
        headers = {k.decode().lower(): v.decode() for k, v in start.get("headers", [])}
        where = f"{scope['method']} {scope['path']} -> {status}"
        assert "x-trace-id" in headers, f"{where}: X-Trace-Id 없음"
        if status == 500:
            assert self._allow_server_error, (
                f"{where}: 예상하지 않은 500 {body[:300]!r}"
            )
        payload = json.loads(body) if body else None
        if status >= 400:
            assert isinstance(payload, dict), (
                f"{where}: 오류 본문이 아님 {body[:300]!r}"
            )
            assert payload.get("traceId") == headers["x-trace-id"], (
                f"{where}: traceId 불일치"
            )
        if isinstance(payload, dict) and "data" in payload:
            assert payload.get("status") == status, (
                f"{where}: 본문 status {payload.get('status')}가 HTTP 상태와 다름"
            )
        schema = self._response_schema(scope, status, where)
        if schema is not None and payload is not None:
            errors = sorted(
                Draft202012Validator(
                    {**schema, "components": self._openapi["components"]}
                ).iter_errors(payload),
                key=str,
            )
            assert not errors, (
                f"{where}: 선언과 다른 본문 {errors[0].message} / {payload}"
            )

    def _response_schema(
        self, scope: Scope, status: int, where: str
    ) -> dict[str, Any] | None:
        operation = None
        for route in self.app.routes:
            # 미들웨어가 scope를 바꿔 넘길 수 있어 라우트를 직접 맞춰 본다.
            if isinstance(route, APIRoute) and route.matches(scope)[0] is Match.FULL:
                operation = (
                    self._openapi["paths"]
                    .get(route.path_format, {})
                    .get(scope["method"].lower())
                )
                break
        if operation is None:
            # 라우트에 닿지 않은 응답(없는 경로·메서드, 미들웨어 오류)은 공통 오류 스키마로만 본다.
            name = _OUTSIDE_ROUTE_CODES.get(status)
            assert name is not None, f"{where}: 작업 밖 응답"
            return {"$ref": f"#/components/schemas/{name}"}
        response = operation["responses"].get(str(status))
        assert response is not None, f"{where}: 선언하지 않은 상태"
        return response.get("content", {}).get("application/json", {}).get("schema")


def contract_client(
    app: FastAPI, *, base_url: str = "http://test", allow_server_error: bool = False
) -> AsyncClient:
    """앱의 모든 응답을 OAS 선언과 대조하는 테스트 클라이언트."""
    contract_app = OasContractApp(app, allow_server_error=allow_server_error)

    async def raise_violations(_: Response) -> None:
        if contract_app.violations:
            raise AssertionError(contract_app.violations.pop(0))

    return AsyncClient(
        transport=ASGITransport(app=contract_app, raise_app_exceptions=False),
        base_url=base_url,
        event_hooks={"response": [raise_violations]},
    )
