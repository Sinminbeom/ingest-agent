import json

import pytest

import job.request_job as request_job_module
from config.project_config import ProjectConfig
from exceptions.api_server_error_exception import ApiServerErrorException
from exceptions.api_server_unreachable_exception import ApiServerUnreachableException
from job.request_job import RequestJob
from upload.upload_state_store import UploadStateStore


class StubApiServer:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.reports: list[tuple[str, str, dict | None]] = []

    def update_batch_status(self, batch_public_id, status, meta=None):
        self.reports.append((batch_public_id, status, meta))
        if self.error is not None:
            raise self.error


class CapturingLogger:
    def __init__(self):
        self.errors: list[str] = []

    def error(self, msg):
        self.errors.append(msg)

    def info(self, msg):
        pass

    def warning(self, msg):
        pass


@pytest.fixture
def logger(monkeypatch):
    captured = CapturingLogger()
    monkeypatch.setattr(
        request_job_module.AppLogger, "instance", classmethod(lambda cls: captured)
    )
    return captured


@pytest.fixture
def finished_batch(
    tmp_path, make_file_state, make_single_plan, make_multipart_plan, make_batch_state
):
    ok = make_file_state(plan=make_single_plan(), src_path="/data/S-001.raw")
    ok.mark_detected()
    ok.mark_uploaded()
    failed = make_file_state(
        plan=make_multipart_plan(),
        src_path="/data/manifest.csv",
    )
    failed.mark_detected()
    failed.mark_failed(
        "CHECKSUM_MISMATCH", "UploadPart part=2: HTTP 400 BadDigest", False
    )
    state = make_batch_state([ok, failed])
    state.mark_requested()
    store = UploadStateStore(str(tmp_path))
    store.save(state)
    return state, store


def _job(state, store, api_server, release=None) -> RequestJob:
    return RequestJob(api_server, store, state, release=release or (lambda: None))


def _recovery_records(logger) -> list[dict]:
    prefix = RequestJob.META_RECOVERY_LOG + " "
    return [
        json.loads(m.removeprefix(prefix))
        for m in logger.errors
        if m.startswith(prefix)
    ]


def test_report_carries_meta_with_agent_and_file_results(finished_batch, logger):
    # meta.json은 서버가 쓴다. agent는 서버가 모르는 재료(agent 버전·수집 설정·파일 결과)만 보낸다.
    state, store = finished_batch
    api_server = StubApiServer()

    _job(state, store, api_server).execute()

    [(batch_public_id, status, meta)] = api_server.reports
    assert batch_public_id == state.batch_public_id
    assert status == "FAILED"
    assert meta is not None
    config = ProjectConfig.instance()
    assert meta["agent"] == {
        "name": config.project_name,
        "version": config.project_version,
    }
    assert meta["acquisition"]["mode"] == {
        "code": config.mode_code,
        "uri": config.mode_url,
    }
    assert meta["requestedAt"] == state.requested_at
    assert meta["ingestedAt"].endswith("Z")
    ok, failed = meta["files"]
    assert ok["status"] == "UPLOADED" and ok["uploadedAt"] is not None
    assert "error" not in ok
    assert failed["status"] == "FAILED" and failed["uploadedAt"] is None
    assert failed["error"]["code"] == "CHECKSUM_MISMATCH"
    assert "BadDigest" in failed["error"]["message"]
    assert failed["fileName"] == "manifest.csv"
    assert store.load(state.batch_public_id) is None


def test_all_uploaded_reports_success(make_file_state, make_batch_state, tmp_path):
    file = make_file_state()
    file.mark_detected()
    file.mark_uploaded()
    state = make_batch_state([file])
    store = UploadStateStore(str(tmp_path))
    api_server = StubApiServer()

    _job(state, store, api_server).execute()

    [(_, status, _)] = api_server.reports
    assert status == "SUCCESS"


def test_confirmed_meta_is_reused_on_retry(finished_batch, logger):
    # 첫 시도에서 서버에 못 닿아 상태 파일이 남은 뒤, 재개하면 같은 meta(같은 ingestedAt)를 다시 보낸다.
    state, store = finished_batch
    first = StubApiServer(error=ApiServerUnreachableException("ConnectError"))
    _job(state, store, first).execute()
    reloaded = store.load(state.batch_public_id)
    assert reloaded is not None and reloaded.meta is not None

    second = StubApiServer()
    _job(reloaded, store, second).execute()

    assert second.reports[0][2] == first.reports[0][2]
    assert store.load(state.batch_public_id) is None


@pytest.mark.parametrize(
    "error",
    [
        ApiServerUnreachableException("ConnectError"),
        ApiServerErrorException(503, None, "slow"),
    ],
    ids=["unreachable", "server-error"],
)
def test_retryable_report_failure_keeps_state_without_recovery_dump(
    finished_batch, logger, error
):
    # 상태 파일의 meta로 주기적 재시도가 다시 보낸다. 재시도마다 전체 meta를 로그에 쌓지 않는다.
    state, store = finished_batch
    api_server = StubApiServer(error=error)

    _job(state, store, api_server).execute()

    assert _recovery_records(logger) == []
    kept = store.load(state.batch_public_id)
    assert kept is not None
    assert kept.meta == api_server.reports[0][2]


def test_rejected_report_logs_meta_and_drops_state(finished_batch, logger):
    # 4xx(이미 종료된 배치 등)는 다시 보내도 같다. 재시작 때 또 보내지 않도록 상태 파일을 지운다.
    state, store = finished_batch
    api_server = StubApiServer(
        error=ApiServerErrorException(
            409,
            "BATCH_STATUS_TRANSITION_NOT_ALLOWED",
            "PUT /batches/b/status -> 409 BATCH_STATUS_TRANSITION_NOT_ALLOWED traceId=t",
        )
    )

    _job(state, store, api_server).execute()

    [record] = _recovery_records(logger)
    assert "BATCH_STATUS_TRANSITION_NOT_ALLOWED" in record["error"]
    assert store.load(state.batch_public_id) is None


def test_batch_is_released_even_when_report_fails(finished_batch, logger):
    # 상태 보고가 실패해도 배치를 놓아 줘야 사용자가 다시 시도할 수 있다(409가 계속 나지 않게).
    state, store = finished_batch
    released = []

    _job(
        state,
        store,
        StubApiServer(error=RuntimeError("boom")),
        lambda: released.append(1),
    ).execute()

    assert released == [1]
    assert store.load(state.batch_public_id) is not None
