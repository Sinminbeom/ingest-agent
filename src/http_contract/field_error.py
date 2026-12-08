from pydantic import Field

from http_contract.camel_model import CamelModel


class FieldError(CamelModel):
    field: str = Field(
        description="틀린 칸. 본문·쿼리·경로는 칸 이름을 `.`으로 이은 경로(`items.0.sampleName`), 헤더는 헤더 이름. 본문 전체를 읽을 수 없으면 빈 문자열",
        examples=["items.0.sampleName"],
    )
    reason: str = Field(
        description="틀린 이유 식별자. pydantic 오류 종류(`missing`, `uuid_parsing` 등) 또는 서버 규칙 식별자(`duplicate_item` 등)",
        examples=["missing"],
    )
