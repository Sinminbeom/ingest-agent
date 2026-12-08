from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from upload.file_checksum import FileChecksums
from upload.upload_plan import UploadFilePlan
from upload.upload_plan_request import UploadPlanRequestUtil
from utils.time_util import TimeUtil


@dataclass(frozen=True)
class ClinicalUploadPlanRequest:
    # agent가 만든 배치 id(경로). 같은 내용으로 다시 보내면 서버가 새 행을 만들지 않고 처음 행으로 계획을 다시 준다.
    clinical_ingest_batch_public_id: str
    hospital_public_id: str
    project_public_id: str
    contract_key: str
    contract_version: int
    file_name: str
    file_ext: str
    source_last_modified_at: str
    size: int
    checksums: FileChecksums

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "hospitalPublicId": self.hospital_public_id,
            "projectPublicId": self.project_public_id,
            "contractKey": self.contract_key,
            "contractVersion": self.contract_version,
            "fileName": self.file_name,
            "fileExt": self.file_ext,
            "sourceLastModifiedAt": self.source_last_modified_at,
            "file": UploadPlanRequestUtil.checksum_fields(self.size, self.checksums),
        }


@dataclass(frozen=True)
class ClinicalUploadPlan:
    # 배치 행은 이 응답 시점에 생긴다(UPLOADING).

    clinical_ingest_batch_public_id: str
    expires_at: str
    status_token: str
    upload: UploadFilePlan

    @classmethod
    def from_api_dict(cls, data: dict[str, Any]) -> ClinicalUploadPlan:
        return cls(
            clinical_ingest_batch_public_id=str(data["clinicalIngestBatchPublicId"]),
            expires_at=TimeUtil.checked(str(data["expiresAt"])),
            status_token=str(data["statusToken"]),
            upload=UploadFilePlan.from_api_dict(data["upload"]),
        )
