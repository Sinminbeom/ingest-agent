import json
import os
import threading
import time
from typing import ClassVar

import pytest

import app.ingest_agent as agent_module
import clinical.clinical_upload_service as clinical_service_module
from app.ingest_agent import IngestAgent
from app.job_worker_thread import JobWorkerThread
from clinical.clinical_batch_id_store import ClinicalBatchIdStore
from clinical.clinical_upload_state_store import ClinicalUploadStateStore
from exceptions.batch_upload_in_progress_exception import (
    BatchUploadInProgressException,
)
from http_contract.permission_denied_exception import PermissionDeniedException
from meta.api_server_client import DetailFileInfo
from upload.presigned_uploader import PresignedUploader
from upload.upload_plan import UploadPlan
from upload.upload_plan_request import UploadPlanRequestUtil
from upload.upload_state_store import UploadStateStore
from utils.time_util import TimeUtil

TENANT = "11111111-1111-4111-8111-111111111111"
BATCH = "22222222-2222-4222-8222-222222222222"
OTHER_BATCH = "33333333-3333-4333-8333-333333333333"
SAMPLE_FILE_ID = "88888888-8888-4888-8888-000000000001"
OTHER_FILE_ID = "88888888-8888-4888-8888-000000000002"


class StubApiServer:
    batches: ClassVar[dict[str, list[DetailFileInfo]]] = {}
    plan_requests: ClassVar[list[list[dict]]] = []
    # (batch_public_id, status, 보고에 쓴 토큰)
    statuses: ClassVar[list[tuple[str, str, str]]] = []
    metas: ClassVar[list[dict | None]] = []
    plan_error: Exception | None = None

    def __init__(self, base_url, token, tenant_public_id):
        self.token = token

    def get_detail_files(self, batch_public_id):
        return StubApiServer.batches[batch_public_id]

    def mark_batch_running(self, batch_public_id):
        self.update_batch_status(batch_public_id, "RUNNING")

    def update_batch_status(self, batch_public_id, status, meta=None):
        StubApiServer.statuses.append((batch_public_id, status, self.token))
        StubApiServer.metas.append(meta)

    def create_upload_plan(self, batch_public_id, files):
        if StubApiServer.plan_error is not None:
            raise StubApiServer.plan_error
        bodies = [f.to_api_dict() for f in files]
        StubApiServer.plan_requests.append(bodies)
        return UploadPlan.from_api_dict(
            {
                "expiresAt": "2099-01-01T00:00:00Z",
                "statusToken": "status-token",
                "files": [
                    {
                        "batchDetailFilePublicId": b["batchDetailFilePublicId"],
                        "key": f"k/{b['batchDetailFilePublicId']}",
                        "mode": "SINGLE" if "partSize" not in b else "MULTIPART",
                        "headers": {"x-amz-checksum-sha256": b["sha256"]},
                        "parts": [],
                    }
                    for b in bodies
                ],
            }
        )


def _sample_file(path: str) -> DetailFileInfo:
    return DetailFileInfo(
        detail_file_public_id=SAMPLE_FILE_ID,
        data_file_path=path,
        is_masked=False,
    )


def _masked_file() -> DetailFileInfo:
    return DetailFileInfo(
        detail_file_public_id=OTHER_FILE_ID,
        data_file_path=None,
        is_masked=True,
    )


@pytest.fixture
def store(tmp_path):
    return UploadStateStore(str(tmp_path / "state"))


class StubUploader(PresignedUploader):
    def __init__(self):
        pass

    def upload_file(self, file_state, save_progress, resume=False):
        pass


@pytest.fixture
def stubs(monkeypatch, store, tmp_path):
    # 임상 재개가 작업 폴더의 실제 상태 파일을 읽지 않게 한다.
    clinical_store = ClinicalUploadStateStore(str(tmp_path / "clinical-state"))
    batch_ids = ClinicalBatchIdStore(str(tmp_path / "clinical-batch-ids.json"))
    monkeypatch.setattr(
        clinical_service_module, "ClinicalBatchIdStore", lambda: batch_ids
    )
    monkeypatch.setattr(
        clinical_service_module, "ClinicalUploadStateStore", lambda: clinical_store
    )
    monkeypatch.setattr(agent_module, "ApiServerClient", StubApiServer)
    monkeypatch.setattr(agent_module, "PresignedUploader", StubUploader)
    monkeypatch.setattr(agent_module, "UploadStateStore", lambda: store)
    StubApiServer.batches = {}
    StubApiServer.plan_requests = []
    StubApiServer.statuses = []
    StubApiServer.metas = []
    StubApiServer.plan_error = None


@pytest.fixture
def agent(store, stubs):
    # 스레드를 켜지 않는다. 대기열의 작업은 테스트가 직접 꺼내 실행한다.
    return IngestAgent()


def _queued_worker_jobs(agent: IngestAgent) -> int:
    return agent.size_shared_queue(JobWorkerThread.JOB_WORKER)


def _run_next_worker_job(agent: IngestAgent) -> None:
    job = agent.pop_shared_queue(JobWorkerThread.JOB_WORKER)
    assert job is not None
    job.execute()


def _run_all(agent: IngestAgent) -> None:
    while True:
        job = agent.pop_shared_queue(
            JobWorkerThread.JOB_WORKER
        ) or agent.pop_shared_queue(agent.name)
        if job is None:
            return
        job.execute()


def _statuses(batch_public_id: str) -> list[str]:
    return [s for b, s, _ in StubApiServer.statuses if b == batch_public_id]


@pytest.fixture
def raw_file(tmp_path):
    path = tmp_path / "run1" / "S-001.RAW"
    path.parent.mkdir()
    path.write_bytes(b"spectrum" * 100)
    return str(path)


def test_masked_file_stops_before_checksum_and_plan(
    agent, store, raw_file, monkeypatch
):
    StubApiServer.batches[BATCH] = [_sample_file(raw_file), _masked_file()]
    computed = []
    monkeypatch.setattr(
        agent_module, "compute_checksums", lambda *a, **k: computed.append(a)
    )

    with pytest.raises(PermissionDeniedException):
        agent.upload_experiment(TENANT, BATCH, "user-token")

    assert computed == []
    assert StubApiServer.plan_requests == []
    assert store.load(BATCH) is None
    assert _queued_worker_jobs(agent) == 0
    assert StubApiServer.statuses == []


def test_upload_plans_with_checksums_and_stores_meta_sources(agent, store, raw_file):
    StubApiServer.batches[BATCH] = [_sample_file(raw_file)]

    agent.upload_experiment(TENANT, BATCH, "user-token")
    _run_next_worker_job(agent)

    [[body]] = StubApiServer.plan_requests
    assert set(body) == {"batchDetailFilePublicId", "size", "sha256"}
    state = store.load(BATCH)
    assert state is not None
    [file] = state.files
    # meta.json 원천은 최초 수집값으로 진행 상태에 남는다(재개해도 다시 수집하지 않음).
    assert file.sha256 == body["sha256"]
    assert file.file_name == "S-001.RAW"
    assert file.file_ext == "raw"
    assert file.source_last_modified_at is not None
    assert file.source_last_modified_at.endswith("Z")
    assert _queued_worker_jobs(agent) == 1


def test_many_files_are_planned_in_several_requests(
    agent, store, tmp_path, monkeypatch
):
    monkeypatch.setattr(UploadPlanRequestUtil, "MAX_FILES_PER_REQUEST", 2)
    files = []
    for n in range(5):
        path = tmp_path / f"f{n}.csv"
        path.write_text("a,b\n")
        files.append(
            DetailFileInfo(
                detail_file_public_id=f"88888888-8888-4888-8888-00000000010{n}",
                data_file_path=str(path),
                is_masked=False,
            )
        )
    StubApiServer.batches[BATCH] = files

    agent.upload_experiment(TENANT, BATCH, "user-token")
    _run_next_worker_job(agent)

    assert [len(r) for r in StubApiServer.plan_requests] == [2, 2, 1]
    state = store.load(BATCH)
    assert state is not None
    assert [f.detail_file_public_id for f in state.files] == [
        f.detail_file_public_id for f in files
    ]


def _saved_state_with_failure(store, raw_file, fail_code: str, retryable: bool):
    # 이전 실행이 마무리 보고에 실패해 상태 파일만 남은 상황. 실행은 이미 끝나 있다.
    StubApiServer.batches[BATCH] = [_sample_file(raw_file)]
    previous = IngestAgent()
    previous.upload_experiment(TENANT, BATCH, "user-token")
    _run_next_worker_job(previous)
    state = store.load(BATCH)
    assert state is not None
    state.files[0].mark_failed(fail_code, "failed", retryable)
    store.save(state)
    StubApiServer.plan_requests = []
    StubApiServer.statuses = []
    StubApiServer.metas = []
    return state


def test_retrigger_after_checksum_mismatch_recomputes_from_scratch(
    agent, store, raw_file
):
    # 계산 뒤 원본이 바뀌면 옛 기대값으로는 계속 거절된다. 새로 계산해 새 계획을 받는다.
    old = _saved_state_with_failure(store, raw_file, "CHECKSUM_MISMATCH", False)
    with open(raw_file, "ab") as f:
        f.write(b"re-saved")

    agent.upload_experiment(TENANT, BATCH, "user-token")
    _run_next_worker_job(agent)

    [[body]] = StubApiServer.plan_requests
    assert body["sha256"] != old.files[0].sha256
    state = store.load(BATCH)
    assert state is not None
    assert state.files[0].sha256 == body["sha256"]


def test_retrigger_after_other_failure_resumes_existing_plan(agent, store, raw_file):
    old = _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD_RETRYABLE", True)

    agent.upload_experiment(TENANT, BATCH, "user-token")

    assert _statuses(BATCH) == ["RUNNING"]
    assert StubApiServer.plan_requests == []
    state = store.load(BATCH)
    assert state is not None
    assert state.files[0].sha256 == old.files[0].sha256
    assert state.files[0].status == "PENDING"


def test_running_is_reported_before_responding_and_planning_runs_later(
    agent, store, raw_file
):
    # 체크섬 계산이 길어도 응답은 바로 나가고, 클라이언트는 RUNNING을 보고 폴링을 시작한다.
    StubApiServer.batches[BATCH] = [_sample_file(raw_file)]

    agent.upload_experiment(TENANT, BATCH, "user-token")

    assert StubApiServer.statuses == [(BATCH, "RUNNING", "user-token")]
    assert StubApiServer.plan_requests == []
    assert store.load(BATCH) is None
    assert _queued_worker_jobs(agent) == 1

    _run_all(agent)

    # 끝 보고는 사용자 토큰이 만료돼도 되도록 status_token으로 한다.
    assert StubApiServer.statuses[1:] == [(BATCH, "SUCCESS", "status-token")]
    assert store.load(BATCH) is None


def test_same_batch_is_rejected_while_running(agent, raw_file):
    StubApiServer.batches[BATCH] = [_sample_file(raw_file)]
    agent.upload_experiment(TENANT, BATCH, "user-token")

    with pytest.raises(BatchUploadInProgressException):
        agent.upload_experiment(TENANT, BATCH, "user-token")

    assert _statuses(BATCH) == ["RUNNING"]
    _run_all(agent)
    agent.upload_experiment(TENANT, BATCH, "user-token")
    assert _statuses(BATCH) == ["RUNNING", "SUCCESS", "RUNNING"]


def test_start_failure_after_plan_leaves_no_state_to_revive(
    agent, store, raw_file, monkeypatch
):
    # 계획을 받고 시작하다 실패하면 FAILED로 알린다. 주기적 재시도가 그 배치를 되살려 올리지 않게 상태를 지운다.
    StubApiServer.batches[BATCH] = [_sample_file(raw_file)]
    agent.upload_experiment(TENANT, BATCH, "user-token")

    def broken_start(batch_state, resume):
        store.save(batch_state)
        raise PermissionError(13, "state file locked")

    monkeypatch.setattr(agent, "_start_batch", broken_start)
    _run_next_worker_job(agent)

    assert _statuses(BATCH) == ["RUNNING", "FAILED"]
    assert store.load(BATCH) is None


def test_planning_failure_after_response_reports_failed(agent, store, raw_file):
    StubApiServer.batches[BATCH] = [_sample_file(raw_file)]
    StubApiServer.plan_error = RuntimeError("HTTP 401")
    agent.upload_experiment(TENANT, BATCH, "user-token")

    _run_all(agent)

    assert _statuses(BATCH) == ["RUNNING", "FAILED"]
    assert store.load(BATCH) is None
    # 실패한 배치는 다시 시도할 수 있다.
    StubApiServer.plan_error = None
    agent.upload_experiment(TENANT, BATCH, "user-token")


def test_batches_running_together_each_finish_with_own_result(agent, store, tmp_path):
    # 예전에는 먼저 끝난 배치가 공용 기록을 통째로 지워 다른 배치의 결과 보고가 빠졌다.
    other_batch = "22222222-2222-4222-8222-222222222223"
    first = tmp_path / "a.raw"
    second = tmp_path / "b.raw"
    first.write_bytes(b"a" * 10)
    second.write_bytes(b"b" * 10)
    StubApiServer.batches[BATCH] = [_sample_file(str(first))]
    StubApiServer.batches[other_batch] = [
        DetailFileInfo(
            detail_file_public_id=OTHER_FILE_ID,
            data_file_path=str(second),
            is_masked=False,
        )
    ]

    agent.upload_experiment(TENANT, BATCH, "user-token")
    agent.upload_experiment(TENANT, other_batch, "user-token")
    _run_all(agent)

    assert _statuses(BATCH) == ["RUNNING", "SUCCESS"]
    assert _statuses(other_batch) == ["RUNNING", "SUCCESS"]
    reported = [m for m in StubApiServer.metas if m is not None]
    assert sorted(m["files"][0]["batchDetailFilePublicId"] for m in reported) == sorted(
        [SAMPLE_FILE_ID, OTHER_FILE_ID]
    )
    assert store.load(BATCH) is None and store.load(other_batch) is None


def test_startup_resume_with_all_files_done_finalizes_right_away(
    store, stubs, raw_file
):
    # 마무리 도중 꺼졌다면 올릴 파일이 없다. 업로드 잡 없이 바로 마무리만 한다.
    state = _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD", False)
    state.files[0].reset_for_retry()
    state.files[0].mark_detected()
    state.files[0].mark_uploaded()
    store.save(state)

    agent = IngestAgent()
    agent.resume_incomplete_uploads()

    assert _queued_worker_jobs(agent) == 0
    _run_all(agent)
    assert _statuses(BATCH) == ["SUCCESS"]
    assert StubApiServer.metas[-1] is not None
    assert store.load(BATCH) is None


def test_startup_resume_failure_releases_batch_and_keeps_starting(
    store, stubs, raw_file, monkeypatch
):
    _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD_RETRYABLE", True)
    real_save = store.save

    def locked_save(state):
        raise PermissionError(13, "state file locked by antivirus")

    monkeypatch.setattr(store, "save", locked_save)
    agent = IngestAgent()
    agent.resume_incomplete_uploads()

    # 재개에 실패한 배치도 다시 누르면 시작할 수 있어야 한다(잠금이 남지 않음).
    monkeypatch.setattr(store, "save", real_save)
    StubApiServer.batches[BATCH] = [_sample_file(raw_file)]
    agent.upload_experiment(TENANT, BATCH, "user-token")
    assert _statuses(BATCH) == ["RUNNING"]


def test_retrigger_with_only_report_pending_does_not_send_running_again(
    agent, store, raw_file
):
    # 성공 보고가 서버에 닿고 응답만 잃었을 수 있다. 다시 눌러도 끝난 배치를 RUNNING으로 되돌리지 않고 같은 보고만 보낸다.
    state = _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD", False)
    state.files[0].reset_for_retry()
    state.files[0].mark_uploaded()
    state.meta = {"ingestedAt": "2026-10-01T00:00:00.000Z", "files": []}
    store.save(state)

    agent.upload_experiment(TENANT, BATCH, "user-token")
    _run_all(agent)

    assert _statuses(BATCH) == ["SUCCESS"]
    assert StubApiServer.metas == [state.meta]


def test_report_only_retrigger_after_plan_expiry_resends_report(agent, store, raw_file):
    # 보고에는 계획(URL)이 필요 없다. 계획이 만료됐다고 처음부터 다시 올리지 않는다.
    state = _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD", False)
    state.files[0].reset_for_retry()
    state.files[0].mark_uploaded()
    state.meta = {"ingestedAt": "2026-10-01T00:00:00.000Z", "files": []}
    state.expires_at = "2000-01-01T00:00:00Z"
    store.save(state)

    agent.upload_experiment(TENANT, BATCH, "user-token")
    _run_all(agent)

    assert _statuses(BATCH) == ["SUCCESS"]
    assert StubApiServer.metas == [state.meta]
    assert StubApiServer.plan_requests == []


def test_retrigger_of_kept_plan_checks_masked_files_first(agent, store, raw_file):
    # 저장된 계획에는 요청한 사용자가 볼 수 없는 파일이 있을 수 있다. 처음 시작할 때와 같이 막는다.
    _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD_RETRYABLE", True)
    StubApiServer.batches[BATCH] = [_sample_file(raw_file), _masked_file()]

    with pytest.raises(PermissionDeniedException):
        agent.upload_experiment(TENANT, BATCH, "user-token")

    assert _statuses(BATCH) == []


def test_periodic_retry_also_resumes_stalled_uploads(store, stubs, raw_file):
    # 보고 전에 작업이 멈춘 배치(잠금 없음)도 재시작을 기다리지 않고 이어 올린다.
    _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD_RETRYABLE", True)

    agent = IngestAgent()
    agent.retry_kept_states()

    assert _queued_worker_jobs(agent) == 1


def test_report_only_retrigger_from_other_tenant_is_refused(agent, store, raw_file):
    state = _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD", False)
    state.files[0].reset_for_retry()
    state.files[0].mark_uploaded()
    state.meta = {"ingestedAt": "2026-10-01T00:00:00.000Z", "files": []}
    store.save(state)

    with pytest.raises(PermissionDeniedException):
        agent.upload_experiment(
            "99999999-9999-4999-8999-999999999999", BATCH, "user-token"
        )

    assert StubApiServer.metas == []


def test_kept_report_is_resent_by_periodic_retry(store, stubs, raw_file):
    state = _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD", False)
    state.meta = {"ingestedAt": "2026-10-01T00:00:00.000Z", "files": []}
    store.save(state)

    agent = IngestAgent()
    agent.retry_kept_states()
    _run_all(agent)

    assert _statuses(BATCH) == ["FAILED"]
    assert StubApiServer.metas == [state.meta]
    assert store.load(BATCH) is None


def test_failing_job_does_not_kill_worker_thread(agent):
    executed = threading.Event()

    class BrokenJob:
        def execute(self):
            raise PermissionError(13, "state file locked")

    class MarkJob:
        def execute(self):
            executed.set()

    agent.start()
    try:
        deadline = time.monotonic() + 2
        while not all(t.is_alive() for t in agent._threads):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        for _ in agent._threads:
            agent.push_shared_queue(JobWorkerThread.JOB_WORKER, BrokenJob())
        agent.push_shared_queue(JobWorkerThread.JOB_WORKER, MarkJob())
        assert executed.wait(timeout=2)
    finally:
        agent.stop()
        agent.join(timeout=JobWorkerThread.POP_TIMEOUT_SEC * 4)


def test_state_file_with_zoneless_expiry_is_skipped_at_startup(
    store, stubs, raw_file, tmp_path
):
    state = _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD", False)
    broken = state.to_dict()
    broken["batchPublicId"] = OTHER_BATCH
    broken["expiresAt"] = "2099-01-01T00:00:00"
    (tmp_path / "state" / f"{OTHER_BATCH}.json").write_text(json.dumps(broken))

    agent = IngestAgent()
    agent.resume_incomplete_uploads()
    _run_all(agent)

    assert _statuses(BATCH) == ["FAILED"]
    assert _statuses(OTHER_BATCH) == []


def test_failed_report_lost_before_restart_resends_same_meta(store, stubs, raw_file):
    # 실패 보고(meta 포함)가 서버에 닿은 뒤 응답만 유실됐을 수 있다. 재시작 뒤 다시 올려 결과를 바꾸면
    # 이미 끝난 배치라 서버가 거절한다. 같은 보고를 그대로 다시 보낸다.
    state = _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD_RETRYABLE", True)
    state.meta = {"ingestedAt": "2026-10-01T00:00:00Z", "files": []}
    store.save(state)

    agent = IngestAgent()
    agent.resume_incomplete_uploads()

    assert _queued_worker_jobs(agent) == 0
    _run_all(agent)
    assert _statuses(BATCH) == ["FAILED"]
    assert StubApiServer.metas == [state.meta]
    assert store.load(BATCH) is None


def test_state_file_left_by_previous_agent_version_is_resumed(
    store, stubs, raw_file, tmp_path
):
    # 업데이트 전 agent가 남긴 상태 파일에는 지금은 안 쓰는 키(meta.json URL·배치 정보·파일 종류)가 있다.
    # 업데이트 직후 기동해도 진행 중이던 배치를 버리지 않고 마무리 보고까지 해야 한다.
    old_state = {
        "tenantPublicId": TENANT,
        "batchPublicId": BATCH,
        "seqId": "20260101000000_00000000",
        "expiresAt": "2099-01-01T00:00:00Z",
        "metaJsonUrl": "https://s3.test/meta.json?X-Amz-Signature=x",
        "statusToken": "status-token",
        "context": {"batchNo": "B-2026-0001", "uploadedByPublicId": "m"},
        "requestedAt": "2026-10-01T00:00:00Z",
        "metaJson": {"batch": {"status": "SUCCESS"}},
        "files": [
            {
                "plan": {
                    "detailFilePublicId": SAMPLE_FILE_ID,
                    "key": "k/S-001.RAW",
                    "mode": "SINGLE",
                    "url": "https://s3.test/x?sig",
                    "headers": {},
                },
                "srcPath": raw_file,
                "sizeBytes": 800,
                "sha256": "n4bQgYhMfWWaL+qgxVrQFaO/TxsrC4Is0V1sFbDwCgg=",
                "fileKind": "SAMPLE",
                "projectPublicId": "p",
                "samplePublicId": "s",
                "fileName": "S-001.RAW",
                "fileExt": "raw",
                "sourceLastModifiedAt": "2026-09-30T00:00:00Z",
                "dstUrl": "s3://bucket/k/S-001.RAW",
                "completedParts": [],
                "status": "UPLOADED",
                "detectedAt": "2026-10-01T00:00:01Z",
                "uploadedAt": "2026-10-01T00:00:02Z",
            }
        ],
    }
    state_dir = tmp_path / "state"
    state_dir.mkdir(exist_ok=True)
    (state_dir / f"{BATCH}.json").write_text(json.dumps(old_state))

    agent = IngestAgent()
    agent.resume_incomplete_uploads()
    _run_all(agent)

    assert _statuses(BATCH) == ["SUCCESS"]
    [meta] = StubApiServer.metas
    assert meta is not None
    assert meta["files"][0]["batchDetailFilePublicId"] == SAMPLE_FILE_ID
    assert store.load(BATCH) is None


def test_state_file_without_file_name_is_resumed(store, stubs, raw_file, tmp_path):
    # 파일명·확장자·수정 시각을 기록하기 전 agent가 남긴 상태 파일(그 버전의 to_dict 그대로).
    # 그 버전은 시각을 마이크로초로 남겼다.
    old_state = {
        "tenantPublicId": TENANT,
        "batchPublicId": BATCH,
        "seqId": "20260101000000_00000000",
        "expiresAt": "2099-01-01T00:00:00Z",
        "metaJsonUrl": "https://s3.test/meta.json?X-Amz-Signature=x",
        "statusToken": "status-token",
        "requestedAt": "2026-10-01T00:00:00.123456Z",
        "metaJson": None,
        "files": [
            {
                "plan": {
                    "detailFilePublicId": SAMPLE_FILE_ID,
                    "key": "k/S-001.RAW",
                    "mode": "SINGLE",
                    "url": "https://s3.test/x?sig",
                    "headers": {},
                },
                "srcPath": raw_file,
                "sizeBytes": 800,
                "sha256": "n4bQgYhMfWWaL+qgxVrQFaO/TxsrC4Is0V1sFbDwCgg=",
                "fileKind": "SAMPLE",
                "projectPublicId": "p",
                "samplePublicId": "s",
                "dstUrl": "s3://bucket/k/S-001.RAW",
                "completedParts": [],
                "status": "UPLOADED",
                "failCode": None,
                "failMsg": None,
                "failAt": None,
                "failRetryable": False,
                "detectedAt": "2026-10-01T00:00:01.654321Z",
                "uploadedAt": "2026-10-01T00:00:02.000001Z",
            }
        ],
    }
    state_dir = tmp_path / "state"
    state_dir.mkdir(exist_ok=True)
    (state_dir / f"{BATCH}.json").write_text(json.dumps(old_state))

    agent = IngestAgent()
    agent.resume_incomplete_uploads()
    _run_all(agent)

    assert _statuses(BATCH) == ["SUCCESS"]
    [meta] = StubApiServer.metas
    assert meta is not None
    [file_meta] = meta["files"]
    assert file_meta["fileName"] == os.path.basename(raw_file)
    assert file_meta["fileExt"] == os.path.basename(raw_file).rsplit(".", 1)[-1].lower()
    assert file_meta["sourceLastModifiedAt"] == TimeUtil.iso_of_timestamp(
        os.path.getmtime(raw_file)
    )
    assert meta["requestedAt"] == "2026-10-01T00:00:00.123Z"
    assert file_meta["detectedAt"] == "2026-10-01T00:00:01.654Z"
    assert file_meta["uploadedAt"] == "2026-10-01T00:00:02.000Z"
    assert store.load(BATCH) is None


def test_batch_reported_by_previous_version_is_not_uploaded_again(
    store, stubs, raw_file, tmp_path
):
    # 이전 버전이 meta.json까지 만들고 보고하다 응답을 잃었다. 서버가 이미 받았을 수 있어 실패 파일을 다시 올리지 않는다.
    state = _saved_state_with_failure(store, raw_file, "FAIL_UPLOAD_RETRYABLE", True)
    legacy = state.to_dict()
    del legacy["meta"]
    del legacy["legacyReportStarted"]
    legacy["metaJson"] = {"batch": {"status": "FAILED"}}
    (tmp_path / "state" / f"{BATCH}.json").write_text(json.dumps(legacy))

    agent = IngestAgent()
    agent.resume_incomplete_uploads()

    assert _queued_worker_jobs(agent) == 0
    _run_all(agent)
    assert _statuses(BATCH) == ["FAILED"]


def test_started_agent_runs_queued_job_and_stops_on_join(agent):
    # 종료 시 join이 끝나지 않던 회귀(#18). 대기 중인 스레드도 timeout 안에 빠져나와야 한다.
    executed = threading.Event()

    class MarkJob:
        def execute(self):
            executed.set()

    agent.start()
    try:
        # 워커가 다 뜨기 전에 stop하면 늦게 뜬 워커의 start()가 stop 신호를 지운다(python-library).
        deadline = time.monotonic() + 2
        while not all(t.is_alive() for t in agent._threads):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        agent.push_shared_queue(JobWorkerThread.JOB_WORKER, MarkJob())
        assert executed.wait(timeout=2)
    finally:
        agent.stop()
        agent.join(timeout=JobWorkerThread.POP_TIMEOUT_SEC * 4)

    assert not agent.is_alive()
