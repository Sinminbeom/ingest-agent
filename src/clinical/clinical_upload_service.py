import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import replace
from threading import Lock
from uuid import uuid4

from python_library.job.job import IJob
from python_library.logger.app_logger import AppLogger

from clinical.clinical_batch_id_store import ClinicalBatchIdStore
from clinical.clinical_file_inspector import ClinicalFileInspector
from clinical.clinical_upload_command import ClinicalUploadCommand
from clinical.clinical_upload_job import ClinicalUploadJob
from clinical.clinical_upload_state import ClinicalUploadState
from clinical.clinical_upload_state_store import ClinicalUploadStateStore
from config.project_config import ProjectConfig
from exceptions.api_server_bad_response_exception import ApiServerBadResponseException
from exceptions.api_server_error_exception import ApiServerErrorException
from exceptions.clinical_upload_in_progress_exception import (
    ClinicalUploadInProgressException,
)
from exceptions.local_file_not_found_exception import LocalFileNotFoundException
from http_contract.service_unavailable_exception import ServiceUnavailableException
from meta.api_server_client import ApiServerClient
from meta.clinical_upload_plan import ClinicalUploadPlanRequest
from response.api_server_error_code import ApiServerErrorCode
from upload.json_state_store import StateFileUnreadableError
from upload.presigned_uploader import PresignedUploader
from upload.upload_state import FileUploadState


def lock_key(path: str) -> str:
    # 같은 파일을 다른 표기(상대 경로·대소문자·심볼릭 링크)로 올려도 하나로 잠근다.
    return os.path.normcase(os.path.realpath(path))


class ClinicalUploadService:
    # 실험과 달리 파일이 하나고, 배치 행은 api-server 업로드 계획 요청에서 생기며, meta.json은 서버가 쓴다.
    # 시작 요청은 파일 검사·체크섬·업로드 계획 요청까지 끝내고 배치 id를 돌려준다. S3 업로드와 결과 보고는 작업 큐에서 한다.
    # 같은 파일을 동시에 두 번 올리지 못하게 막는 기준은 파일의 절대 경로다.

    _FINISHED_BATCH_CODE = ApiServerErrorCode.CLINICAL_INGEST_BATCH_UPLOAD_FINISHED.code

    def __init__(
        self, uploader: PresignedUploader, enqueue: Callable[[IJob], None]
    ) -> None:
        self._store = ClinicalUploadStateStore()
        self._batch_ids = ClinicalBatchIdStore()
        self._uploader = uploader
        self._enqueue = enqueue
        self._inspector = ClinicalFileInspector()
        self._running: set[str] = set()
        self._running_lock = Lock()

    def start(
        self, tenant_public_id: str, token: str, command: ClinicalUploadCommand
    ) -> str:
        path = command.file_path
        key = lock_key(path)
        # 잠금을 먼저 잡고 상태 파일을 읽는다. 읽은 뒤에 잡으면 그 사이 끝나 지워진 배치를 되살릴 수 있다.
        self._acquire(key)
        job_holds_lock = False
        try:
            unfinished = self._unfinished_state_of(key)
            if unfinished is not None:
                # 같은 파일의 앞 배치가 결과 보고를 못 마치고 남아 있다. 새로 올리면 같은 원본이 두 배치로 ETL에 들어가므로 막는다.
                # 같은 조직의 요청이면 재시작을 기다리지 않도록 남은 보고를 지금 다시 보내 본다(보고만 남았다면 원본이 옮겨졌어도 보낼 수 있다).
                # 다른 조직의 요청으로는 그 조직의 status token을 쓰지 않는다. 주기적 재시도가 보낸다.
                if unfinished.tenant_public_id == tenant_public_id:
                    self._resume_holding_lock(unfinished, key)
                    job_holds_lock = True
                raise ClinicalUploadInProgressException()
            if not os.path.isfile(path):
                AppLogger.instance().warning(f"Clinical upload file not found : {path}")
                raise LocalFileNotFoundException()
            batch_public_id = self._begin(tenant_public_id, token, command, key)
            job_holds_lock = True
            return batch_public_id
        finally:
            if not job_holds_lock:
                self._release(key)

    def _begin(
        self,
        tenant_public_id: str,
        token: str,
        command: ClinicalUploadCommand,
        key: str,
    ) -> str:
        inspected = self._inspector.inspect(command.file_path)
        config = ProjectConfig.instance()
        api_server = ApiServerClient(
            base_url=config.api_server_base_url,
            token=token,
            tenant_public_id=tenant_public_id,
        )
        request = ClinicalUploadPlanRequest(
            clinical_ingest_batch_public_id="",
            hospital_public_id=command.hospital_public_id,
            project_public_id=command.project_public_id,
            contract_key=command.contract_key,
            contract_version=command.contract_version,
            file_name=inspected.file_name,
            file_ext=inspected.file_ext,
            source_last_modified_at=command.source_last_modified_at,
            size=inspected.size_bytes,
            checksums=inspected.checksums,
        )
        # 배치 id는 agent가 정한다. 계획 응답을 잃고 같은 내용으로 다시 시작하면 같은 id를 보내 서버가 같은 배치로 처리하게 한다.
        fingerprint = self._fingerprint_of(request)
        remembered = self._batch_ids.find(key, fingerprint)
        batch_public_id = remembered or str(uuid4())
        self._remember_batch_id(key, fingerprint, batch_public_id)
        try:
            plan = api_server.create_clinical_upload_plan(
                replace(request, clinical_ingest_batch_public_id=batch_public_id)
            )
        except ApiServerErrorException as e:
            if remembered is None or e.code != self._FINISHED_BATCH_CODE:
                raise
            # 남아 있던 id가 이미 끝난 배치다(정리 전에 꺼졌거나 정리에 실패). 같은 파일을 새로 올리는 것이므로 새 id로 보낸다.
            batch_public_id = str(uuid4())
            self._remember_batch_id(key, fingerprint, batch_public_id)
            plan = api_server.create_clinical_upload_plan(
                replace(request, clinical_ingest_batch_public_id=batch_public_id)
            )
        if plan.clinical_ingest_batch_public_id != batch_public_id:
            # 보고는 우리가 보낸 id로 하므로, 서버가 다른 행을 가리키면 그 계획으로 올리지 않는다.
            raise ApiServerBadResponseException(
                f"PUT /clinical-ingest-batches/{batch_public_id}: plan for {plan.clinical_ingest_batch_public_id}"
            )
        state = ClinicalUploadState(
            tenant_public_id=tenant_public_id,
            batch_public_id=batch_public_id,
            expires_at=plan.expires_at,
            status_token=plan.status_token,
            contract_key=command.contract_key,
            contract_version=command.contract_version,
            file=FileUploadState(
                plan=plan.upload,
                src_path=command.file_path,
                size_bytes=inspected.size_bytes,
                sha256=inspected.checksums.sha256,
                file_name=inspected.file_name,
                file_ext=inspected.file_ext,
                source_last_modified_at=command.source_last_modified_at,
                dst_url=f"s3://{config.s3_bucket}/{plan.upload.key}",
            ),
        )
        self._store.save(state)
        # 작업이 끝나 잠금이 풀린 뒤 같은 파일을 다시 올릴 때 이 id를 쓰지 않도록 큐에 넣기 전에 지운다.
        self._forget_batch_id(key)
        AppLogger.instance().info(
            f"Clinical upload accepted : batch_public_id = {batch_public_id}, src_path = {command.file_path}"
        )
        self._enqueue_job(state, key, resume=False)
        return batch_public_id

    def _fingerprint_of(self, request: ClinicalUploadPlanRequest) -> str:
        body = json.dumps(request.to_api_dict(), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    def _remember_batch_id(
        self, key: str, fingerprint: str, batch_public_id: str
    ) -> None:
        # 남기지 못해도 업로드는 할 수 있다. 응답을 잃고 다시 시작할 때만 배치 행이 하나 더 생긴다.
        try:
            self._batch_ids.remember(key, fingerprint, batch_public_id)
        except OSError as e:
            AppLogger.instance().warning(f"Clinical batch id not saved : {e!r}")

    def _forget_batch_id(self, key: str) -> None:
        # 계획을 상태 파일에 남긴 뒤라 이 id는 더 쓰지 않는다. 지우지 못해 남아도 다음 계획 요청이 끝난 배치로 거절되면 새 id로 다시 보낸다.
        try:
            self._batch_ids.forget(key)
        except OSError as e:
            AppLogger.instance().warning(f"Clinical batch id cleanup failed : {e!r}")

    def resume_incomplete(self) -> None:
        # "업로드 중" 표시는 메모리에만 있어 재시작하면 사라진다. 이어 가는 파일을 다시 업로드 중으로 표시한다.
        self._resume_all()

    def retry_kept_states(self) -> None:
        # 일시 장애로 보고가 실패했거나 작업이 중간에 멈춰 남은 배치를 재시작을 기다리지 않고 이어 간다.
        self._resume_all()

    def _resume_all(self) -> None:
        for state in self._store.load_all():
            key = lock_key(state.file.src_path)
            try:
                resumed = self._resume(state, key)
            except ClinicalUploadInProgressException:
                continue
            except Exception as e:  # noqa: BLE001 — 배치 하나의 실패가 나머지 배치와 agent 기동을 막지 않게 한다
                AppLogger.instance().error(
                    f"Clinical upload resume failed : batch_public_id = {state.batch_public_id} \n {e!r}"
                )
                continue
            if resumed:
                AppLogger.instance().info(
                    f"Resume clinical upload : batch_public_id = {state.batch_public_id}"
                )

    def _unfinished_state_of(self, key: str) -> ClinicalUploadState | None:
        # 계획이 만료된 배치도 남은 보고를 먼저 보낸다. 서버가 최종 거절하면 작업이 상태를 지워 같은 파일을 다시 올릴 수 있다.
        try:
            states = self._store.load_all(strict=True)
        except StateFileUnreadableError as e:
            # 읽지 못한 파일이 이 파일의 남은 배치일 수 있다. 없는 것으로 보고 올리면 같은 원본이 두 배치가 된다.
            raise ServiceUnavailableException() from e
        for state in states:
            if lock_key(state.file.src_path) == key:
                return state
        return None

    def _resume(self, state: ClinicalUploadState, key: str) -> bool:
        self._acquire(key)
        try:
            # 목록을 읽은 뒤 잠금을 잡기 전에 작업이 끝나 상태를 지웠을 수 있다. 잠금 안에서 다시 읽는다.
            fresh = self._store.load(state.batch_public_id)
            if fresh is None:
                self._release(key)
                return False
            self._resume_holding_lock(fresh, key)
            return True
        except Exception:
            self._release(key)
            raise

    def _resume_holding_lock(self, state: ClinicalUploadState, key: str) -> None:
        # 보고 전에 꺼졌다면 서버는 결과를 모르므로 일시적 실패를 다시 올려 본다.
        if not state.report_started:
            state.reset_failed_for_retry()
            self._store.save(state)
        self._enqueue_job(state, key, resume=True)

    def _enqueue_job(self, state: ClinicalUploadState, key: str, resume: bool) -> None:
        # 보고는 status token으로 한다 — 사용자 토큰 수명(1시간)을 넘겨도, 재시작 뒤에도 가능하다.
        api_server = ApiServerClient(
            base_url=ProjectConfig.instance().api_server_base_url,
            token=state.status_token,
            tenant_public_id=state.tenant_public_id,
        )
        self._enqueue(
            ClinicalUploadJob(
                self._uploader,
                self._store,
                api_server,
                state,
                release=lambda: self._release(key),
                resume=resume,
            )
        )

    def _acquire(self, key: str) -> None:
        with self._running_lock:
            if key in self._running:
                raise ClinicalUploadInProgressException()
            self._running.add(key)

    def _release(self, key: str) -> None:
        with self._running_lock:
            self._running.discard(key)
