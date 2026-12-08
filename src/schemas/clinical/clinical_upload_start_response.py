from uuid import UUID

from http_contract.camel_model import CamelModel


class ClinicalUploadStartResponse(CamelModel):
    """만들고 업로드를 시작한 임상 수집 배치."""

    clinical_ingest_batch_public_id: UUID
