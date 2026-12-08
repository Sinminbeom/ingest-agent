from __future__ import annotations

from typing import Any

from upload.upload_state import FileUploadState


class ClinicalUploadStatus:
    UPLOADED = "UPLOADED"
    UPLOAD_FAILED = "UPLOAD_FAILED"

    @staticmethod
    def uploaded_report_fields(
        contract_key: str, contract_version: int, file: FileUploadState
    ) -> dict[str, Any]:
        # 서버가 배치 행에 계약을 저장하지 않아 계획 때 보낸 값을 다시 싣는다.
        # 파일 값은 서버가 S3와 대조하지 않고 meta.json에 적는다. 형식(fileExt)은 서버가 계획 때 저장한 값을 쓴다.
        return {
            "contractKey": contract_key,
            "contractVersion": contract_version,
            "file": {
                "size": file.size_bytes,
                "sha256": file.sha256,
                "sourceLastModifiedAt": file.source_last_modified_at,
            },
        }
