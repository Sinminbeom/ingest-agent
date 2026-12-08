from datetime import UTC, datetime
from typing import Annotated

from pydantic import PlainSerializer, WithJsonSchema


def format_utc(value: datetime) -> str:
    """시각을 ``YYYY-MM-DDTHH:MM:SS.mmmZ`` 모양의 UTC 문자열로 바꾼다.

    (시간대 없는 값은 UTC인지 알 수 없어 ValueError다.)
    """
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("시간대 없는 시각은 JSON에 쓸 수 없다")
    return (
        value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )


UtcDateTime = Annotated[
    datetime,
    PlainSerializer(format_utc, return_type=str, when_used="json"),
    WithJsonSchema(
        {
            "type": "string",
            "format": "date-time",
            "examples": ["2026-10-29T08:36:24.766Z"],
        },
        mode="serialization",
    ),
]
"""JSON에 싣는 시각. 늘 UTC ``Z`` 문자열이다."""
