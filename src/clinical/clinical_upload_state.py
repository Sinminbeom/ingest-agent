from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from upload.json_state_store import IPersistedState
from upload.upload_state import FileUploadState, FileUploadStatus
from utils.time_util import TimeUtil


@dataclass
class ClinicalUploadState(IPersistedState):
    # 재시작 후 S3 업로드와 결과 보고를 이어 가는 근거다. 보고가 끝나면 지운다.
    # 서명 URL·토큰이 들어 있어 내용은 로그에 쓰지 않는다.

    tenant_public_id: str
    batch_public_id: str
    expires_at: str
    status_token: str
    # UPLOADED 보고에 다시 실어 보낼 계약 값
    contract_key: str
    contract_version: int
    file: FileUploadState
    # 결과 보고를 한 번이라도 보냈는가. 서버가 이미 받았을 수 있으므로 재시작 뒤에는 다시 올리지 않고 같은 결과를 보낸다.
    report_started: bool = False

    def mark_report_started(self) -> None:
        self.report_started = True

    def reset_failed_for_retry(self) -> None:
        if self.file.status == FileUploadStatus.FAILED and self.file.fail_retryable:
            self.file.reset_for_retry()

    def to_dict(self) -> dict[str, Any]:
        return {
            "tenantPublicId": self.tenant_public_id,
            "batchPublicId": self.batch_public_id,
            "expiresAt": self.expires_at,
            "statusToken": self.status_token,
            "contractKey": self.contract_key,
            "contractVersion": self.contract_version,
            "file": self.file.to_dict(),
            "reportStarted": self.report_started,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClinicalUploadState:
        return cls(
            tenant_public_id=str(data["tenantPublicId"]),
            batch_public_id=str(data["batchPublicId"]),
            expires_at=TimeUtil.checked(str(data["expiresAt"])),
            status_token=str(data["statusToken"]),
            contract_key=str(data["contractKey"]),
            contract_version=int(data["contractVersion"]),
            file=FileUploadState.from_dict(data["file"]),
            report_started=bool(data.get("reportStarted", False)),
        )
