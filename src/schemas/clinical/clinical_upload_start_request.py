import ntpath
import os
import posixpath
from uuid import UUID

from pydantic import AwareDatetime, Field, field_validator

from clinical.clinical_upload_command import ClinicalUploadCommand
from http_contract.camel_request_model import CamelRequestModel
from http_contract.request_rule import build_request_rule_error
from utils.time_util import TimeUtil


class ClinicalUploadStartRequest(CamelRequestModel):
    """임상 업로드 시작 요청."""

    hospital_public_id: UUID
    project_public_id: UUID
    contract_key: str = Field(min_length=1, examples=["omop-visit-v1"])
    contract_version: int = Field(ge=1, examples=[3])
    file_path: str = Field(
        min_length=1,
        description="이 PC에 있는 올릴 파일의 절대 경로",
        examples=["C:\\Users\\kim\\visit_2026Q3.xlsx"],
    )
    source_last_modified_at: AwareDatetime = Field(
        description="원본 파일의 마지막 수정 시각. 시간대 필수",
        examples=["2026-09-21T04:36:00.000Z"],
    )

    @field_validator("file_path")
    @classmethod
    def _require_absolute_path(cls, value: str) -> str:
        # 상대 경로나 드라이브 없는 경로(\\data·/data)는 agent 작업 폴더·드라이브 기준으로 풀려 엉뚱한 파일을 가리킨다.
        # agent는 Windows에서 돌아 드라이브나 UNC가 있어야 한다. 개발·CI는 Linux라 그때만 POSIX 절대 경로도 받는다.
        windows_absolute = bool(ntpath.splitdrive(value)[0]) and ntpath.isabs(value)
        posix_allowed = os.name != "nt" and posixpath.isabs(value)
        if "\x00" in value or not (windows_absolute or posix_allowed):
            raise build_request_rule_error("absolute_path_required")
        return value

    def to_command(self) -> ClinicalUploadCommand:
        return ClinicalUploadCommand(
            hospital_public_id=str(self.hospital_public_id),
            project_public_id=str(self.project_public_id),
            contract_key=self.contract_key,
            contract_version=self.contract_version,
            file_path=self.file_path,
            source_last_modified_at=TimeUtil.iso_of(self.source_last_modified_at),
        )
