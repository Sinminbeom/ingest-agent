from uuid import UUID

from http_contract.camel_model import CamelModel


class BatchUploadStartResponse(CamelModel):
    """업로드를 시작한 실험 배치."""

    batch_public_id: UUID
