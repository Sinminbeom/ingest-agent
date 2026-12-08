# meta.json은 api-server가 조립해 저장하므로 agent는 서버가 DB에서 알 수 없는 값만 보낸다.
# 키 이름은 api-server 실험 상태 보고 요청과 같아야 한다.

from __future__ import annotations

from typing import Any

from config.project_config import ProjectConfig
from upload.upload_state import BatchUploadState, FileUploadState, FileUploadStatus
from utils.time_util import TimeUtil


class StatusMeta:
    STATUS_RUNNING = "RUNNING"
    STATUS_SUCCESS = "SUCCESS"
    STATUS_FAILED = "FAILED"

    FILE_UPLOADED = "UPLOADED"
    FILE_FAILED = "FAILED"

    @classmethod
    def batch_status_of(cls, state: BatchUploadState) -> str:
        # api-server 계약에는 부분 성공 상태가 없어 파일 하나라도 실패하면 FAILED로 보고한다.
        if state.all_uploaded:
            return cls.STATUS_SUCCESS
        return cls.STATUS_FAILED

    @classmethod
    def build(cls, state: BatchUploadState) -> dict[str, Any]:
        config = ProjectConfig.instance()
        return {
            "agent": {"name": config.project_name, "version": config.project_version},
            "acquisition": {
                "software": {
                    "name": config.software_name,
                    "version": config.software_version,
                },
                "mode": {"code": config.mode_code, "uri": config.mode_url},
            },
            "requestedAt": state.requested_at,
            "ingestedAt": TimeUtil.now_iso(),
            "files": [cls._file_meta(f) for f in state.files],
        }

    @classmethod
    def _file_meta(cls, file: FileUploadState) -> dict[str, Any]:
        uploaded = file.status == FileUploadStatus.UPLOADED
        meta: dict[str, Any] = {
            "batchDetailFilePublicId": file.detail_file_public_id,
            "fileName": file.file_name,
            "fileExt": file.file_ext,
            "sizeBytes": file.size_bytes,
            "sha256": file.sha256,
            "sourceLastModifiedAt": file.source_last_modified_at,
            "detectedAt": file.detected_at,
            "uploadedAt": file.uploaded_at if uploaded else None,
            "status": cls.FILE_UPLOADED if uploaded else cls.FILE_FAILED,
        }
        if not uploaded:
            meta["error"] = {
                "code": file.fail_code,
                "message": file.fail_msg,
                "at": file.fail_at,
            }
        return meta
