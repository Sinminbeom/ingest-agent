from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.dependencies.utils import get_flat_dependant
from fastapi.routing import APIRoute
from pydantic.alias_generators import to_pascal

from http_contract.api_error_code import ApiErrorCode
from http_contract.common_error_code import CommonErrorCode
from http_contract.error_code_declaration import find_declared_codes
from http_contract.error_response import ErrorResponse

_SCHEMA_REF = "#/components/schemas/{model}"
_COMMON_CODES = (CommonErrorCode.INTERNAL_ERROR, CommonErrorCode.SERVICE_UNAVAILABLE)


class OpenApiErrorResponses:
    """OAS 작업마다 낼 수 있는 오류 응답을 선언한다.

    - 업무 code: 라우트 함수와 그 의존성 함수에 ``raises``로 적은 것
    - 공통 code: 입력이 있으면 ``INVALID_REQUEST``, 모든 작업에 ``INTERNAL_ERROR``·``SERVICE_UNAVAILABLE``
    - 상태마다 code별 본문을 ``oneOf``로 묶고 ``code``를 discriminator로 둔다
    (FastAPI가 자동으로 붙이는 422 응답은 지운다.)
    """

    @classmethod
    def install(cls, app: FastAPI, code_enums: Iterable[type[ApiErrorCode]]) -> None:
        """``code_enums``는 이 서버의 업무 code Enum이다. 공통 code Enum은 늘 포함한다."""
        all_enums = [CommonErrorCode, *code_enums]
        names = [code.code for code_enum in all_enums for code in code_enum]
        duplicated = sorted({name for name in names if names.count(name) > 1})
        if duplicated:
            raise ValueError(f"code 이름이 여러 Enum에 있다: {duplicated}")

        def openapi() -> dict[str, Any]:
            if app.openapi_schema is None:
                app.openapi_schema = cls._build(app, all_enums)
            return app.openapi_schema

        app.openapi = openapi

    @classmethod
    def _build(
        cls, app: FastAPI, code_enums: list[type[ApiErrorCode]]
    ) -> dict[str, Any]:
        schema = FastAPI.openapi(app)
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        for code_enum in code_enums:
            for error_code in code_enum:
                components[cls.to_schema_name(error_code)] = cls._build_error_schema(
                    error_code, components
                )
        for route in app.routes:
            if not isinstance(route, APIRoute) or not route.include_in_schema:
                continue
            path_item = schema["paths"][route.path_format]
            for method in route.methods:
                operation = path_item.get(method.lower())
                if operation is None:
                    continue
                responses = operation.setdefault("responses", {})
                responses.pop("422", None)
                responses.update(cls._build_responses(cls._collect_codes(route)))
        components.pop("HTTPValidationError", None)
        components.pop("ValidationError", None)
        return schema

    @classmethod
    def _collect_codes(cls, route: APIRoute) -> list[ApiErrorCode]:
        codes: list[ApiErrorCode] = list(find_declared_codes(route.endpoint))
        for dependant in cls._iter_dependants(route.dependant):
            codes.extend(find_declared_codes(dependant.call))
        flat = get_flat_dependant(route.dependant)
        if (
            flat.path_params
            or flat.query_params
            or flat.header_params
            or flat.cookie_params
            or flat.body_params
        ):
            codes.append(CommonErrorCode.INVALID_REQUEST)
        codes.extend(_COMMON_CODES)
        return list(dict.fromkeys(codes))

    @classmethod
    def _iter_dependants(cls, dependant: Dependant) -> Iterable[Dependant]:
        for sub in dependant.dependencies:
            yield sub
            yield from cls._iter_dependants(sub)

    @classmethod
    def _build_responses(cls, codes: list[ApiErrorCode]) -> dict[str, Any]:
        by_status: dict[int, list[ApiErrorCode]] = {}
        for error_code in codes:
            by_status.setdefault(error_code.status, []).append(error_code)
        responses: dict[str, Any] = {}
        for status in sorted(by_status):
            mapping = {
                c.code: _SCHEMA_REF.format(model=cls.to_schema_name(c))
                for c in by_status[status]
            }
            responses[str(status)] = {
                "description": ", ".join(mapping),
                "content": {
                    "application/json": {
                        "schema": {
                            "oneOf": [{"$ref": ref} for ref in mapping.values()],
                            "discriminator": {
                                "propertyName": "code",
                                "mapping": mapping,
                            },
                        }
                    }
                },
            }
        return responses

    @staticmethod
    def to_schema_name(error_code: ApiErrorCode) -> str:
        """code의 오류 본문 스키마 이름(``INVALID_REQUEST`` → ``InvalidRequestError``)."""
        return f"{to_pascal(error_code.code.lower())}Error"

    @staticmethod
    def _build_error_schema(
        error_code: ApiErrorCode, components: dict[str, Any]
    ) -> dict[str, Any]:
        details: dict[str, Any] = {"type": "null"}
        if error_code.details_type is not None:
            details_schema = error_code.details_type.model_json_schema(
                by_alias=True, ref_template=_SCHEMA_REF, mode="serialization"
            )
            components.update(details_schema.pop("$defs", {}))
            components[error_code.details_type.__name__] = details_schema
            details = {
                "$ref": _SCHEMA_REF.format(model=error_code.details_type.__name__)
            }
        schema = ErrorResponse.model_json_schema(by_alias=True, mode="serialization")
        properties = schema["properties"]
        properties["status"] = {**properties["status"], "const": error_code.status}
        properties["code"] = {**properties["code"], "const": error_code.code}
        properties["message"] = {
            **properties["message"],
            "examples": [error_code.message],
        }
        properties["details"] = details
        return {
            **schema,
            "title": f"{error_code.code} 오류",
            "description": error_code.message,
            "required": list(properties),
        }
