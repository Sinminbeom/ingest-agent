"""라우트·의존성 함수에 그 함수가 낼 수 있는 오류 code를 적는다. OpenApiErrorResponses가 이 목록으로 작업마다 오류 응답을 선언한다."""

from collections.abc import Callable
from typing import Any, TypeVar

from http_contract.api_error_code import ApiErrorCode

_ATTRIBUTE = "__error_codes__"

_F = TypeVar("_F", bound=Callable[..., Any])


def raises(*codes: ApiErrorCode) -> Callable[[_F], _F]:
    def decorate(func: _F) -> _F:
        setattr(func, _ATTRIBUTE, (*find_declared_codes(func), *codes))
        return func

    return decorate


def find_declared_codes(func: object) -> tuple[ApiErrorCode, ...]:
    return getattr(func, _ATTRIBUTE, ())
