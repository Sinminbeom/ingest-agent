from __future__ import annotations

from uuid import UUID

from pydantic import Field

from http_contract.camel_model import CamelModel


class MemberReference(CamelModel):
    """응답이 가리키는 사람."""

    member_public_id: UUID | None = Field(
        description="구성원 publicId. 구성원 행이 없어졌으면 null",
        examples=["0199e0c4-6f1a-7c3e-9a51-2b8d4e7f1a90"],
    )
    name: str = Field(examples=["홍길동"])

    @classmethod
    def of(
        cls, member_public_id: UUID | None, name: str | None
    ) -> MemberReference | None:
        """사람 칸 값을 만든다.

        (이름이 없으면 사람이 없는 것으로 보고 None이다.)
        """
        if name is None:
            return None
        return cls(member_public_id=member_public_id, name=name)
