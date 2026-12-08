import json
from collections.abc import Callable
from typing import Any

from python_library.job.job import IJob
from python_library.logger.app_logger import AppLogger

from clinical.clinical_upload_state import ClinicalUploadState
from clinical.clinical_upload_state_store import ClinicalUploadStateStore
from exceptions.api_server_call_exception import abApiServerCallException
from meta.api_server_client import ApiServerClient
from meta.clinical_upload_status import ClinicalUploadStatus
from upload.file_upload import FileUploadRunner
from upload.presigned_uploader import PresignedUploader
from upload.upload_state import FileUploadStatus
from utils.time_util import TimeUtil


class ClinicalUploadJob(IJob):
    # 보고는 사용자 토큰이 아니라 status token으로 한다. 응답이 나간 뒤 작업 큐에서 돌아 사용자 토큰이 만료됐을 수 있다.

    REPORT_RECOVERY_LOG = "CLINICAL_REPORT_RECOVERY"
    # 이전 보고가 응답만 잃고 서버에 닿았다면 다시 보낼 때 이 code로 거절된다. 복구가 필요 없을 수 있다.
    ALREADY_FINAL_CODES = frozenset({"CLINICAL_INGEST_BATCH_UPLOAD_FINISHED"})

    def __init__(
        self,
        uploader: PresignedUploader,
        store: ClinicalUploadStateStore,
        api_server: ApiServerClient,
        state: ClinicalUploadState,
        release: Callable[[], None],
        resume: bool = False,
    ) -> None:
        super().__init__()
        self.uploader = uploader
        self.store = store
        self.api_server = api_server
        self.state = state
        self.release = release
        self.resume = resume

    @property
    def batch_public_id(self) -> str:
        return self.state.batch_public_id

    def _log_context(self) -> str:
        # 서명 URL·토큰은 적지 않는다.
        return (
            f"batch_public_id = {self.batch_public_id}, "
            f"src_path = {self.state.file.src_path}, key = {self.state.file.plan.key}"
        )

    def execute(self) -> None:
        try:
            # 계획이 만료돼도 보고는 해 본다. 만료된 URL로는 올리지 못해 실패로 보고되고, status token까지 만료됐으면
            # 서버가 최종 거절해 상태를 지운다. 미리 지우면 서버 행이 UPLOADING으로 남는다.
            if not self.state.file.is_terminal:
                self._upload()
            self._report()
        except Exception as e:  # noqa: BLE001 — 응답 뒤 작업이라 어떤 실패든 로그로 넘긴다
            AppLogger.instance().error(
                f"Clinical upload job failed : {self._log_context()} \n {e}"
            )
        finally:
            self.release()

    def _upload(self) -> None:
        FileUploadRunner(self.uploader).upload(
            self.state.file,
            self.state.expires_at,
            save=lambda: self.store.save(self.state),
            resume=self.resume,
            log_context=self._log_context(),
        )

    def _report(self) -> None:
        uploaded = self.state.file.status == FileUploadStatus.UPLOADED
        if not self.state.report_started:
            self.state.mark_report_started()
            self.store.save(self.state)
        if uploaded:
            status = ClinicalUploadStatus.UPLOADED
            fields: dict[str, Any] | None = ClinicalUploadStatus.uploaded_report_fields(
                self.state.contract_key, self.state.contract_version, self.state.file
            )
        else:
            status, fields = ClinicalUploadStatus.UPLOAD_FAILED, None
        try:
            self.api_server.update_clinical_upload_status(
                self.batch_public_id, status, fields
            )
        except abApiServerCallException as e:
            if not e.is_final:
                self._keep_for_retry(e.detail)
                return
            # 서버의 판정(이미 종료된 배치, 만료된 토큰 등)이라 다시 보내도 같다. 상태 파일을 지우기 전에
            # 서버가 따로 저장하지 않는 보고 본문(계약·파일 값)을 운영자가 복구할 수 있게 남긴다.
            self._log_report_recovery(
                status,
                fields,
                e.detail,
                getattr(e, "code", None) in self.ALREADY_FINAL_CODES,
            )
        self.store.delete(self.batch_public_id)

    def _log_report_recovery(
        self,
        status: str,
        fields: dict[str, Any] | None,
        error: str,
        possibly_delivered: bool,
    ) -> None:
        # 상태 토큰·서명 URL은 넣지 않는다.
        record = {
            "tenant_public_id": self.state.tenant_public_id,
            "clinical_ingest_batch_public_id": self.batch_public_id,
            "status": status,
            "failed_at": TimeUtil.now_iso(),
            "error": error,
            "possibly_delivered": possibly_delivered,
            "report": fields,
        }
        AppLogger.instance().error(
            f"{self.REPORT_RECOVERY_LOG} {json.dumps(record, ensure_ascii=False)}"
        )

    def _keep_for_retry(self, error: str) -> None:
        # 상태 파일을 남겨 다음 기동 때 다시 보고한다. 그동안 행은 서버에서 UPLOADING으로 보인다.
        AppLogger.instance().error(
            f"Clinical upload status report failed, state kept for retry : {self._log_context()} \n {error}"
        )
