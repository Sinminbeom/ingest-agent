import os
import time
from threading import Lock
from typing import cast

from python_library.logger.app_logger import AppLogger
from python_library.thread.multi_thread_manager import MultiThreadManager

from app.job_worker_thread import JobWorkerThread
from clinical.clinical_upload_command import ClinicalUploadCommand
from clinical.clinical_upload_service import ClinicalUploadService
from config.project_config import ProjectConfig
from exceptions.batch_upload_in_progress_exception import (
    BatchUploadInProgressException,
)
from exceptions.local_file_not_found_exception import LocalFileNotFoundException
from http_contract.permission_denied_exception import PermissionDeniedException
from http_contract.service_unavailable_exception import ServiceUnavailableException
from job.plan_job import PlanJob
from job.request_job import RequestJob
from job.upload_job import UploadJob
from job_container.batch_container import BatchContainer
from meta.api_server_client import ApiServerClient, DetailFileInfo
from meta.status_meta import StatusMeta
from upload.file_checksum import LocalFileChangedError, compute_checksums
from upload.json_state_store import StateFileUnreadableError
from upload.presigned_uploader import PresignedUploader
from upload.upload_plan import UploadPlan
from upload.upload_plan_request import (
    UploadPlanFileRequest,
    UploadPlanRequestUtil,
)
from upload.upload_state import BatchUploadState, FileUploadState
from upload.upload_state_store import UploadStateStore
from utils.file_name_util import FileNameUtil
from utils.protocol_utils import ProtocolUtils
from utils.time_util import TimeUtil


class IngestAgent(MultiThreadManager):
    INGEST_AGENT = "IngestAgent"
    POP_TIMEOUT_SEC = 0.5
    # 남은 배치를 다시 이어 가는 간격. 보고 재시도 3번(약 3초)이 끝난 뒤의 장애도 재시작 없이 회복한다.
    RETRY_KEPT_STATES_INTERVAL_SEC = 300.0

    def __init__(self) -> None:
        super().__init__()

        self._store = UploadStateStore()
        self._uploader = PresignedUploader()
        self._running: set[str] = set()
        self._running_lock = Lock()
        self._clinical = ClinicalUploadService(
            self._uploader,
            enqueue=lambda job: self.push_shared_queue(JobWorkerThread.JOB_WORKER, job),
        )

        self._init_threads()

    def _init_threads(self) -> None:
        thread_count = ProjectConfig.instance().thread_count
        for _ in range(thread_count):
            self.append(JobWorkerThread())

    def upload_clinical(
        self, tenant_public_id: str, token: str, command: ClinicalUploadCommand
    ) -> str:
        return self._clinical.start(tenant_public_id, token, command)

    def upload_experiment(
        self, tenant_public_id: str, batch_public_id: str, token: str
    ) -> None:
        self._acquire(batch_public_id)
        try:
            self._begin_upload(tenant_public_id, batch_public_id, token)
        except Exception:
            self._release(batch_public_id)
            raise

    def _begin_upload(
        self, tenant_public_id: str, batch_public_id: str, token: str
    ) -> None:
        # 체크섬 계산처럼 오래 걸리는 일은 응답 뒤로 미룬다. 클라이언트는 RUNNING을 보고 폴링한다.
        api_server = ApiServerClient(
            base_url=ProjectConfig.instance().api_server_base_url,
            token=token,
            tenant_public_id=tenant_public_id,
        )

        try:
            batch_state = self._store.load(batch_public_id, strict=True)
        except StateFileUnreadableError as e:
            # 진행 상태를 모른 채 새로 계획하면 남은 보고를 덮어쓴다. 잠시 뒤 다시 시도하게 한다.
            raise ServiceUnavailableException() from e
        if (
            batch_state is not None
            and batch_state.report_started
            and batch_state.all_uploaded
        ):
            # 결과 보고만 남았다. 보고에는 계획(URL)이 필요 없어 만료 여부와 상관없이 같은 보고를 다시 보낸다.
            # 서버가 이미 받았을 수 있으므로 RUNNING으로 되돌리지 않는다.
            # 보고는 저장된 status token으로 가므로, 먼저 요청한 사용자가 이 배치에 접근할 수 있는지 확인한다.
            self._verify_caller_can_access(api_server, tenant_public_id, batch_state)
            AppLogger.instance().info(
                f"Resend kept report (re-trigger) : batch_public_id = {batch_public_id}"
            )
            self._start_batch(batch_state, resume=True)
            return
        # 체크섬 불일치는 원본이 바뀌었을 수 있어 기존 기대값으로 이어올리면 계속 거절된다.
        if (
            batch_state is not None
            and not batch_state.is_expired()
            and not batch_state.has_checksum_mismatch()
        ):
            # 같은 배치 재트리거 — 기존 플랜으로 이어올린다. 사용자가 명시적으로
            # 다시 시도한 것이므로 영구 실패 파일도 재시도 대상에 포함한다.
            # 저장된 계획에는 요청한 사용자가 볼 수 없는 파일이 있을 수 있어 처음 시작할 때와 같이 확인한다.
            self._verify_caller_can_access(api_server, tenant_public_id, batch_state)
            AppLogger.instance().info(
                f"Resume upload (re-trigger) : batch_public_id = {batch_public_id}"
            )
            api_server.mark_batch_running(batch_public_id)
            batch_state.reset_failed_for_retry(include_permanent=True)
            self._store.save(batch_state)
            self._start_batch(batch_state, resume=True)
            return

        detail_files = api_server.get_detail_files(batch_public_id)
        # 권한 부족은 파일을 읽기 전에 알린다. 가려진 행은 경로도 비어 있다.
        if any(f.is_masked for f in detail_files):
            raise PermissionDeniedException()
        self._verify_local_files_exist(detail_files)

        api_server.mark_batch_running(batch_public_id)
        if batch_state is not None:
            # 플랜 만료 또는 체크섬 불일치 — 기존 계획으로는 이어올릴 수 없어 새 플랜으로 처음부터 올린다.
            # 새 시작이 받아들여진 뒤에 지운다. 앞의 확인에서 실패하면 남은 보고를 주기적 재시도가 보내야 한다.
            # 고아 멀티파트 파트는 버킷 lifecycle 규칙(7일)이 정리한다.
            AppLogger.instance().warning(
                f"Upload plan unusable (expired or checksum mismatch), restarting from scratch : batch_public_id = {batch_public_id}"
            )
            self._store.delete(batch_public_id)
        self.push_shared_queue(
            JobWorkerThread.JOB_WORKER,
            PlanJob(
                plan_and_start=lambda: self._plan_and_start(
                    api_server, tenant_public_id, batch_public_id, detail_files
                ),
                on_failed=lambda e: self._fail_planning(api_server, batch_public_id, e),
            ),
        )

    def _verify_caller_can_access(
        self,
        api_server: ApiServerClient,
        tenant_public_id: str,
        batch_state: BatchUploadState,
    ) -> None:
        if batch_state.tenant_public_id != tenant_public_id:
            raise PermissionDeniedException()
        detail_files = api_server.get_detail_files(batch_state.batch_public_id)
        if any(f.is_masked for f in detail_files):
            raise PermissionDeniedException()

    def _plan_and_start(
        self,
        api_server: ApiServerClient,
        tenant_public_id: str,
        batch_public_id: str,
        detail_files: list[DetailFileInfo],
    ) -> None:
        plan_requests = self._build_plan_requests(detail_files)
        plan = UploadPlan.merge(
            [
                api_server.create_upload_plan(batch_public_id, group)
                for group in UploadPlanRequestUtil.split_requests(plan_requests)
            ]
        )

        seq_id = ProtocolUtils.instance().get_sequence_id_now()
        batch_state = self._build_batch_state(
            tenant_public_id, batch_public_id, seq_id, detail_files, plan_requests, plan
        )
        self._store.save(batch_state)
        self._start_batch(batch_state, resume=False)

    def _fail_planning(
        self, api_server: ApiServerClient, batch_public_id: str, error: Exception
    ) -> None:
        # 응답은 이미 나갔다. 클라이언트가 폴링으로 알 수 있게 상태로 알린다.
        AppLogger.instance().error(
            f"Upload planning failed : batch_public_id = {batch_public_id} \n {getattr(error, 'detail', error)}"
        )
        try:
            api_server.update_batch_status(batch_public_id, StatusMeta.STATUS_FAILED)
        except Exception as e:  # noqa: BLE001 — 응답 뒤라 어떤 실패든 로그로 넘긴다
            AppLogger.instance().error(
                f"Status report failed : batch_public_id = {batch_public_id} \n {e}"
            )
        finally:
            # 계획을 받은 뒤 시작하다 실패했으면 상태 파일이 남아 있다. FAILED로 알린 배치를 주기적 재시도가
            # 되살려 올리지 않도록 지운다. 사용자가 다시 누르면 새 계획으로 시작한다.
            try:
                self._store.delete(batch_public_id)
            except OSError as e:
                AppLogger.instance().error(
                    f"Upload state cleanup failed : batch_public_id = {batch_public_id} \n {e!r}"
                )
            self._release(batch_public_id)

    def resume_incomplete_uploads(self) -> None:
        # 기동 시 미완료 배치를 이어 올린다(절전·재시작·강제 종료 복구).
        # 계획(URL)과 status token이 상태 파일에 있어 api-server를 다시 부르지 않고 업로드와 보고를 마칠 수 있다.
        self._resume_all()
        self._clinical.resume_incomplete()

    def retry_kept_states(self) -> None:
        # 일시 장애로 결과 보고가 실패했거나 작업이 중간에 멈춰 남은 배치를 재시작을 기다리지 않고 이어 간다.
        # 진행 중인 배치는 잠겨 있어 건너뛴다.
        self._resume_all()
        self._clinical.retry_kept_states()

    def _resume_all(self) -> None:
        for batch_state in self._store.load_all():
            try:
                self._resume(batch_state.batch_public_id)
            except BatchUploadInProgressException:
                continue
            except Exception as e:  # noqa: BLE001 — 배치 하나의 실패가 나머지 배치와 agent 기동을 막지 않게 한다
                AppLogger.instance().error(
                    f"Resume upload failed : batch_public_id = {batch_state.batch_public_id} \n {e!r}"
                )

    def _resume(self, batch_public_id: str) -> None:
        self._acquire(batch_public_id)
        try:
            # 목록을 읽은 뒤 잠금을 잡기 전에 작업이 끝나 상태를 지웠을 수 있다. 잠금 안에서 다시 읽는다.
            batch_state = self._store.load(batch_public_id)
            if batch_state is None:
                self._release(batch_public_id)
                return
            # 계획이 만료돼도 지우지 않는다. 남은 파일은 만료된 URL로 올리지 못해 실패로 기록되고 결과 보고는 해 본다.
            # 재플랜에는 사용자 토큰이 필요하므로, 사용자가 다시 누르면 새 계획으로 처음부터 올린다.
            AppLogger.instance().info(
                f"Resume upload : batch_public_id = {batch_public_id}"
            )
            # 보고를 보낸 뒤라면 서버가 받았을 수 있으므로 다시 올리지 않고 같은 보고를 보낸다.
            if not batch_state.report_started:
                batch_state.reset_failed_for_retry(include_permanent=False)
                self._store.save(batch_state)
            self._start_batch(batch_state, resume=True)
        except Exception:
            self._release(batch_public_id)
            raise

    def _acquire(self, batch_public_id: str) -> None:
        with self._running_lock:
            if batch_public_id in self._running:
                raise BatchUploadInProgressException()
            self._running.add(batch_public_id)

    def _release(self, batch_public_id: str) -> None:
        with self._running_lock:
            self._running.discard(batch_public_id)

    def _verify_local_files_exist(self, detail_files: list[DetailFileInfo]) -> None:
        missing_paths = [
            detail_file.data_file_path or ""
            for detail_file in detail_files
            if not detail_file.data_file_path
            or not os.path.isfile(detail_file.data_file_path)
        ]
        if missing_paths:
            AppLogger.instance().warning(f"Batch files not found : {missing_paths}")
            raise LocalFileNotFoundException()

    def _build_plan_requests(
        self, detail_files: list[DetailFileInfo]
    ) -> list[UploadPlanFileRequest]:
        requests: list[UploadPlanFileRequest] = []
        for detail_file in detail_files:
            path = cast(str, detail_file.data_file_path)
            size = os.path.getsize(path)
            try:
                checksums = compute_checksums(
                    path, size, UploadPlanRequestUtil.part_size_for(size)
                )
            except (ValueError, LocalFileChangedError) as e:
                raise ValueError(f"Checksum failed: {path} ({e})") from e
            requests.append(
                UploadPlanFileRequest(
                    detail_file_public_id=detail_file.detail_file_public_id,
                    size=size,
                    checksums=checksums,
                )
            )
        return requests

    def _build_batch_state(
        self,
        tenant_public_id: str,
        batch_public_id: str,
        seq_id: str,
        detail_files: list[DetailFileInfo],
        plan_requests: list[UploadPlanFileRequest],
        plan: UploadPlan,
    ) -> BatchUploadState:
        # 객체 키는 서버가 확정한다(플랜 서명 대상) — agent는 경로를 만들지 않는다.
        bucket = ProjectConfig.instance().s3_bucket
        plans_by_id = {p.detail_file_public_id: p for p in plan.files}
        requests_by_id: dict[str, UploadPlanFileRequest] = {
            r.detail_file_public_id: r for r in plan_requests
        }

        file_states: list[FileUploadState] = []
        for detail_file in detail_files:
            file_plan = plans_by_id.get(detail_file.detail_file_public_id)
            if file_plan is None:
                raise ValueError(
                    f"Upload plan missing for detail file: {detail_file.detail_file_public_id}"
                )
            request = requests_by_id[detail_file.detail_file_public_id]
            path = cast(str, detail_file.data_file_path)
            file_name = FileNameUtil.name_of(path)
            file_states.append(
                FileUploadState(
                    plan=file_plan,
                    src_path=path,
                    size_bytes=request.size,
                    sha256=request.checksums.sha256,
                    file_name=file_name,
                    file_ext=FileNameUtil.ext_of(file_name),
                    source_last_modified_at=TimeUtil.iso_of_timestamp(
                        os.path.getmtime(path)
                    ),
                    dst_url=f"s3://{bucket}/{file_plan.key}",
                )
            )

        return BatchUploadState(
            tenant_public_id=tenant_public_id,
            batch_public_id=batch_public_id,
            seq_id=seq_id,
            expires_at=plan.expires_at,
            status_token=plan.status_token,
            files=file_states,
        )

    def _start_batch(self, batch_state: BatchUploadState, resume: bool) -> None:
        batch = self._build_container(batch_state, resume)
        batch_state.mark_requested()
        self._store.save(batch_state)

        def finalize() -> None:
            self.push_shared_queue(self.name, self._request_job(batch_state))

        pending_files = batch_state.pending_files()
        # 재개할 때 모든 파일이 이미 끝났으면 마지막 파일을 알릴 업로드 잡이 없다.
        if not pending_files:
            finalize()
            return

        for file_state in pending_files:
            upload_job = UploadJob(
                self._uploader,
                self._store,
                batch,
                batch_state,
                file_state,
                on_batch_uploaded=finalize,
                resume=resume,
            )
            self.push_shared_queue(JobWorkerThread.JOB_WORKER, upload_job)

    def _request_job(self, batch_state: BatchUploadState) -> RequestJob:
        # 상태 보고는 status_token으로 한다— 업로드가 사용자
        # 토큰 수명(1시간)을 넘겨도, 재시작 후 재개돼도 완료 보고까지 가능하다.
        api_server = ApiServerClient(
            base_url=ProjectConfig.instance().api_server_base_url,
            token=batch_state.status_token,
            tenant_public_id=batch_state.tenant_public_id,
        )
        return RequestJob(
            api_server,
            self._store,
            batch_state,
            release=lambda: self._release(batch_state.batch_public_id),
        )

    def _build_container(
        self, batch_state: BatchUploadState, resume: bool
    ) -> BatchContainer:
        batch = BatchContainer(batch_state.batch_public_id)
        for file_state in batch_state.files:
            batch.add_marker(file_state.detail_file_public_id)
            # 종결 파일은 업로드 잡이 다시 돌지 않으므로 마커도 완료 처리한다.
            if resume and file_state.is_terminal:
                batch.mark_complete(file_state.detail_file_public_id)
        return batch

    def action(self) -> None:
        next_retry_at = time.monotonic() + self.RETRY_KEPT_STATES_INTERVAL_SEC
        while not self.is_stop():
            request_job = cast(
                RequestJob, self.pop_shared_queue(self.name, self.POP_TIMEOUT_SEC)
            )
            try:
                if request_job is not None:
                    request_job.execute()
                if time.monotonic() >= next_retry_at:
                    next_retry_at = (
                        time.monotonic() + self.RETRY_KEPT_STATES_INTERVAL_SEC
                    )
                    self.retry_kept_states()
            except Exception as e:  # noqa: BLE001 — 이 스레드가 죽으면 모든 배치의 결과 보고가 멈춘다
                AppLogger.instance().error(f"Request loop error \n {e!r}")
