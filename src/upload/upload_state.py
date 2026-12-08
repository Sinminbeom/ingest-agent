from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from upload.json_state_store import IPersistedState
from upload.upload_errors import ChecksumMismatchError
from upload.upload_plan import UploadFilePlan
from utils.file_name_util import FileNameUtil
from utils.time_util import TimeUtil


class FileUploadStatus(StrEnum):
    PENDING = "PENDING"
    UPLOADED = "UPLOADED"
    FAILED = "FAILED"


@dataclass
class FileUploadState:
    # 파트는 원자적이므로(중간에 끊긴 파트는 S3에 저장되지 않음) completed_etags에
    # 기록된 파트는 "완료", 없는 파트는 "미시작"으로 판정할 수 있다 — 애매한 중간
    # 상태가 없어 재개 판정이 단순하다.
    #
    # 재개할 때 기대 체크섬(sha256·플랜 헤더)과 파일명·mtime은 다시 계산하거나 수집하지 않는다.
    # 이 값들을 남기기 전 버전의 상태 파일만 예외로 경로와 지금 mtime에서 채운다.

    plan: UploadFilePlan
    src_path: str
    size_bytes: int
    sha256: str
    file_name: str
    file_ext: str
    source_last_modified_at: str | None
    dst_url: str
    # partNumber -> ETag(따옴표 포함 원문). CompleteMultipartUpload XML에 그대로 쓴다.
    completed_etags: dict[int, str] = field(default_factory=dict)
    status: FileUploadStatus = FileUploadStatus.PENDING
    fail_code: str | None = None
    fail_msg: str | None = None
    fail_at: str | None = None
    fail_retryable: bool = False
    detected_at: str | None = None
    uploaded_at: str | None = None

    @property
    def detail_file_public_id(self) -> str:
        # 실험 계획은 UploadPlan.from_api_dict가 id를 보장한다. 임상은 이 속성을 부르지 않는다.
        return self.plan.detail_file_public_id or ""

    def pending_part_numbers(self) -> list[int]:
        return [
            part.part_number
            for part in self.plan.parts
            if part.part_number not in self.completed_etags
        ]

    def record_part(self, part_number: int, etag: str) -> None:
        self.completed_etags[part_number] = etag

    def merge_listed_parts(self, listed_etags: dict[int, str]) -> None:
        # 파트 PUT은 성공했으나 응답이 유실돼 ETag를 못 받은 파트를 재전송 없이
        # 회수하는 경로. 로컬 기록이 이미 있는 파트는 로컬을 유지한다.
        for part_number, etag in listed_etags.items():
            self.completed_etags.setdefault(part_number, etag)

    def mark_detected(self) -> None:
        if self.detected_at is None:
            self.detected_at = TimeUtil.now_iso()

    def mark_uploaded(self) -> None:
        self.status = FileUploadStatus.UPLOADED
        self.uploaded_at = TimeUtil.now_iso()

    def mark_failed(self, code: str, msg: str, retryable: bool) -> None:
        self.status = FileUploadStatus.FAILED
        self.fail_code = code
        self.fail_msg = msg
        self.fail_at = TimeUtil.now_iso()
        self.fail_retryable = retryable

    def reset_for_retry(self) -> None:
        # 완료된 파트 기록은 유지한다.
        self.status = FileUploadStatus.PENDING
        self.fail_code = None
        self.fail_msg = None
        self.fail_at = None
        self.fail_retryable = False

    @property
    def is_terminal(self) -> bool:
        return self.status != FileUploadStatus.PENDING

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan": self.plan.to_dict(),
            "srcPath": self.src_path,
            "sizeBytes": self.size_bytes,
            "sha256": self.sha256,
            "fileName": self.file_name,
            "fileExt": self.file_ext,
            "sourceLastModifiedAt": self.source_last_modified_at,
            "dstUrl": self.dst_url,
            "completedParts": [
                {"partNumber": part_number, "etag": etag}
                for part_number, etag in sorted(self.completed_etags.items())
            ],
            "status": str(self.status),
            "failCode": self.fail_code,
            "failMsg": self.fail_msg,
            "failAt": self.fail_at,
            "failRetryable": self.fail_retryable,
            "detectedAt": self.detected_at,
            "uploadedAt": self.uploaded_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FileUploadState:
        src_path = str(data["srcPath"])
        # 파일명·확장자·수정 시각을 기록하기 전 버전이 남긴 상태 파일도 이어 올린다.
        file_name = str(data.get("fileName") or FileNameUtil.name_of(src_path))
        if "sourceLastModifiedAt" in data:
            source_last_modified_at = TimeUtil.normalized(data["sourceLastModifiedAt"])
        else:
            source_last_modified_at = cls._legacy_modified_at(src_path)
        return cls(
            plan=UploadFilePlan.from_dict(data["plan"]),
            src_path=src_path,
            size_bytes=int(data["sizeBytes"]),
            sha256=str(data["sha256"]),
            file_name=file_name,
            file_ext=str(data.get("fileExt") or FileNameUtil.ext_of(file_name)),
            source_last_modified_at=source_last_modified_at,
            dst_url=str(data["dstUrl"]),
            completed_etags={
                int(p["partNumber"]): str(p["etag"])
                for p in data.get("completedParts") or []
            },
            status=FileUploadStatus(data["status"]),
            fail_code=data.get("failCode"),
            fail_msg=data.get("failMsg"),
            fail_at=TimeUtil.normalized(data.get("failAt")),
            fail_retryable=bool(data.get("failRetryable", False)),
            detected_at=TimeUtil.normalized(data.get("detectedAt")),
            uploaded_at=TimeUtil.normalized(data.get("uploadedAt")),
        )

    @staticmethod
    def _legacy_modified_at(src_path: str) -> str | None:
        # 이전 버전은 수정 시각을 남기지 않았다. 이어 올리는 원본은 체크섬으로 같음을 확인하므로 지금 수정 시각을 쓴다.
        try:
            return TimeUtil.iso_of_timestamp(os.path.getmtime(src_path))
        except OSError:
            return None


@dataclass
class BatchUploadState(IPersistedState):
    # 절전·재시작·네트워크 끊김 뒤 재개의 단일 근거다. 계획(프리사인드 URL 전체)과 status_token까지 담아,
    # 재개할 때 api-server를 다시 부르지 않고 업로드와 결과 보고(meta 동봉)를 마칠 수 있다.

    tenant_public_id: str
    batch_public_id: str
    seq_id: str
    expires_at: str
    status_token: str
    files: list[FileUploadState]
    requested_at: str | None = None
    # 보고에 실을 meta. 한 번 확정하면 재시도·재개·복구 로그가 같은 본문을 쓴다.
    meta: dict[str, Any] | None = None
    # 이전 버전이 결과를 이미 보고했을 수 있는 배치(meta.json을 만들어 둔 상태). meta는 다시 만들지만 파일은 다시 올리지 않는다.
    legacy_report_started: bool = False

    def is_expired(self, now: datetime | None = None) -> bool:
        return TimeUtil.is_past(self.expires_at, now)

    def mark_requested(self) -> None:
        if self.requested_at is None:
            self.requested_at = TimeUtil.now_iso()

    @property
    def report_started(self) -> bool:
        # meta는 결과 보고 직전에 확정한다. 확정돼 있으면 보고를 이미 보냈을 수 있다.
        return self.meta is not None or self.legacy_report_started

    @property
    def all_uploaded(self) -> bool:
        return all(f.status == FileUploadStatus.UPLOADED for f in self.files)

    def pending_files(self) -> list[FileUploadState]:
        return [f for f in self.files if f.status == FileUploadStatus.PENDING]

    def has_checksum_mismatch(self) -> bool:
        return any(
            f.status == FileUploadStatus.FAILED
            and f.fail_code == ChecksumMismatchError.CODE
            for f in self.files
        )

    def reset_failed_for_retry(self, include_permanent: bool) -> None:
        for f in self.files:
            if f.status != FileUploadStatus.FAILED:
                continue
            if f.fail_retryable or include_permanent:
                f.reset_for_retry()
                # 파일을 다시 올리면 결과가 바뀌므로 확정했던 meta도 다시 만든다.
                self.meta = None
                self.legacy_report_started = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "tenantPublicId": self.tenant_public_id,
            "batchPublicId": self.batch_public_id,
            "seqId": self.seq_id,
            "expiresAt": self.expires_at,
            "statusToken": self.status_token,
            "requestedAt": self.requested_at,
            "meta": self.meta,
            "legacyReportStarted": self.legacy_report_started,
            "files": [f.to_dict() for f in self.files],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BatchUploadState:
        files = [FileUploadState.from_dict(f) for f in data["files"]]
        # 실험 파일은 상세 파일 id로 완료를 센다. 비어 있으면 모든 파일이 한 표시로 묶여 첫 파일에서 보고가 나간다.
        if any(not f.plan.detail_file_public_id for f in files):
            raise ValueError("Experiment state file without detailFilePublicId")
        return cls(
            tenant_public_id=str(data["tenantPublicId"]),
            batch_public_id=str(data["batchPublicId"]),
            seq_id=str(data["seqId"]),
            expires_at=TimeUtil.checked(str(data["expiresAt"])),
            status_token=str(data["statusToken"]),
            files=files,
            requested_at=TimeUtil.normalized(data.get("requestedAt")),
            meta=data.get("meta"),
            legacy_report_started=bool(
                data.get("legacyReportStarted") or data.get("metaJson") is not None
            ),
        )
