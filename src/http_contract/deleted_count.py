from http_contract.camel_model import CamelModel


class DeletedCount(CamelModel):
    """하위 목록 전체를 지운 결과."""

    deleted_count: int
