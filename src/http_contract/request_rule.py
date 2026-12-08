from collections.abc import Hashable, Sequence
from typing import LiteralString

from pydantic import ValidationError
from pydantic_core import InitErrorDetails, PydanticCustomError


def build_request_rule_error(
    reason: LiteralString, *locations: tuple[str | int, ...]
) -> ValidationError:
    """요청 모델 검증기가 올릴 오류를 만든다. 오류 응답의 reason이 ``reason``이 된다.

    (``locations``는 검증기가 붙은 필드 아래의 경로(loc)다. 없으면 검증기가 붙은 필드를 가리킨다.)
    """
    return ValidationError.from_exception_data(
        "request",
        [
            InitErrorDetails(
                type=PydanticCustomError(reason, reason), loc=location, input=None
            )
            for location in locations or ((),)
        ],
    )


def find_repeated_index(values: Sequence[Hashable]) -> int | None:
    """앞에 이미 나온 값이 처음 다시 나오는 위치를 돌려준다. 없으면 None이다."""
    seen: set[Hashable] = set()
    for index, value in enumerate(values):
        if value in seen:
            return index
        seen.add(value)
    return None
