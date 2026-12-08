from uuid import UUID

from pydantic import Field

from http_contract.camel_model import CamelModel


class DeletedPublicIds(CamelModel):
    """일괄 삭제 결과. 전부 지웠을 때만 성공이다."""

    deleted_public_ids: list[UUID] = Field(
        examples=[["0199e0c4-7a2b-7d10-8c3e-5f6a7b8c9d01"]]
    )
