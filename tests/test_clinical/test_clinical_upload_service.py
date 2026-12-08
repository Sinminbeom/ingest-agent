import json
import os
from dataclasses import replace
from typing import ClassVar
from uuid import UUID

import pytest

import clinical.clinical_upload_job as job_module
import clinical.clinical_upload_service as service_module
from clinical.clinical_batch_id_store import ClinicalBatchIdStore
from clinical.clinical_upload_command import ClinicalUploadCommand
from clinical.clinical_upload_service import ClinicalUploadService
from clinical.clinical_upload_state_store import ClinicalUploadStateStore
from exceptions.api_server_bad_response_exception import ApiServerBadResponseException
from exceptions.api_server_error_exception import ApiServerErrorException
from exceptions.api_server_unreachable_exception import ApiServerUnreachableException
from exceptions.clinical_upload_file_content_invalid_exception import (
    ClinicalUploadFileContentInvalidException,
)
from exceptions.clinical_upload_in_progress_exception import (
    ClinicalUploadInProgressException,
)
from exceptions.local_file_not_found_exception import LocalFileNotFoundException
from http_contract.service_unavailable_exception import ServiceUnavailableException
from meta.clinical_upload_plan import ClinicalUploadPlan
from upload.presigned_uploader import PresignedUploader
from upload.upload_errors import ChecksumMismatchError, RetryableUploadError
from upload.upload_state import FileUploadStatus

TENANT = "11111111-1111-4111-8111-111111111111"
BATCH = "22222222-2222-4222-8222-222222222222"
HOSPITAL = "d4c3b2a1-f6e5-4d7c-8b9a-0f1e2d3c4b5a"
PROJECT = "b7c5cf73-5d12-48f2-a927-b9c46dc7a2f4"
OTHER_BATCH = "33333333-3333-4333-8333-333333333333"


class StubApiServer:
    plan_requests: ClassVar[list[dict]] = []
    plan_batch_ids: ClassVar[list[str]] = []
    plan_error: Exception | None = None
    respond_with_id: str | None = None
    finished_ids: ClassVar[set[str]] = set()
    # (batch_public_id, status, status 외 본문, 보고에 쓴 토큰)
    reports: ClassVar[list[tuple[str, str, dict | None, str]]] = []
    report_error: Exception | None = None
    next_batch_id = BATCH

    def __init__(self, base_url, token, tenant_public_id):
        self.token = token

    def create_clinical_upload_plan(self, request):
        StubApiServer.plan_batch_ids.append(request.clinical_ingest_batch_public_id)
        if StubApiServer.plan_error is not None:
            raise StubApiServer.plan_error
        if request.clinical_ingest_batch_public_id in StubApiServer.finished_ids:
            raise ApiServerErrorException(
                409, "CLINICAL_INGEST_BATCH_UPLOAD_FINISHED", "PUT -> 409"
            )
        body = request.to_api_dict()
        StubApiServer.plan_requests.append(body)
        return ClinicalUploadPlan.from_api_dict(
            {
                "clinicalIngestBatchPublicId": StubApiServer.respond_with_id
                or request.clinical_ingest_batch_public_id,
                "expiresAt": "2099-01-01T00:00:00Z",
                "statusToken": "status-token",
                "upload": {
                    "key": f"k/{body['fileName']}",
                    "mode": "SINGLE",
                    "url": "https://s3.test/x?sig",
                    "headers": {"x-amz-checksum-sha256": body["file"]["sha256"]},
                },
            }
        )

    def update_clinical_upload_status(self, batch_public_id, status, fields=None):
        StubApiServer.reports.append((batch_public_id, status, fields, self.token))
        if StubApiServer.report_error is not None:
            raise StubApiServer.report_error


class StubUploader(PresignedUploader):
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.uploaded: list[tuple[str, bool]] = []

    def upload_file(self, file_state, save_progress, resume=False):
        self.uploaded.append((file_state.src_path, resume))
        if self.error is not None:
            raise self.error


@pytest.fixture(autouse=True)
def stubs(monkeypatch):
    monkeypatch.setattr(service_module, "ApiServerClient", StubApiServer)
    monkeypatch.setattr(
        service_module, "uuid4", lambda: UUID(StubApiServer.next_batch_id)
    )
    StubApiServer.plan_requests = []
    StubApiServer.plan_batch_ids = []
    StubApiServer.finished_ids = set()
    StubApiServer.respond_with_id = None
    StubApiServer.plan_error = None
    StubApiServer.reports = []
    StubApiServer.report_error = None
    StubApiServer.next_batch_id = BATCH


@pytest.fixture
def store(tmp_path, monkeypatch):
    store = ClinicalUploadStateStore(str(tmp_path / "state"))
    monkeypatch.setattr(service_module, "ClinicalUploadStateStore", lambda: store)
    batch_ids = ClinicalBatchIdStore(str(tmp_path / "batch-ids.json"))
    monkeypatch.setattr(service_module, "ClinicalBatchIdStore", lambda: batch_ids)
    return store


@pytest.fixture
def queue():
    return []


def _service(store, queue, uploader=None) -> ClinicalUploadService:
    return ClinicalUploadService(uploader or StubUploader(), queue.append)


def _run_all(queue):
    while queue:
        queue.pop(0).execute()


@pytest.fixture
def csv_file(tmp_path):
    path = tmp_path / "data" / "visit_2026Q3.csv"
    path.parent.mkdir()
    path.write_text("id,name\n1,홍길동\n", encoding="utf-8")
    return str(path)


def _request(path: str) -> ClinicalUploadCommand:
    return ClinicalUploadCommand(
        hospital_public_id=HOSPITAL,
        project_public_id=PROJECT,
        contract_key="omop-visit-v1",
        contract_version=3,
        file_path=path,
        source_last_modified_at="2026-09-21T04:36:00.000Z",
    )


class TestStart:
    def test_inspects_plans_saves_state_and_queues_upload(self, store, queue, csv_file):
        service = _service(store, queue)

        batch_public_id = service.start(TENANT, "user-token", _request(csv_file))

        # 배치 id는 agent가 정해 보낸다. 계획 요청을 다시 보내도 같은 배치가 되게 하는 키다.
        # (stub은 요청에 실린 배치 id를 응답에 그대로 돌려준다.)
        assert batch_public_id == BATCH
        [body] = StubApiServer.plan_requests
        assert body["fileName"] == "visit_2026Q3.csv"
        assert body["fileExt"] == "csv"
        assert body["sourceLastModifiedAt"] == "2026-09-21T04:36:00.000Z"
        assert body["file"]["size"] > 0
        state = store.load(BATCH)
        assert state is not None
        assert state.status_token == "status-token"
        assert state.file.src_path == csv_file
        assert state.file.sha256 == body["file"]["sha256"]
        # S3 업로드와 보고는 응답 뒤 작업 큐에서 한다.
        assert len(queue) == 1
        assert StubApiServer.reports == []

    def test_missing_file_is_404_before_anything(self, store, queue, tmp_path):
        service = _service(store, queue)

        with pytest.raises(LocalFileNotFoundException):
            service.start(TENANT, "t", _request(str(tmp_path / "nope.csv")))

        assert StubApiServer.plan_requests == []
        assert queue == []

    def test_invalid_file_is_rejected_without_plan_and_lock_is_released(
        self, store, queue, tmp_path
    ):
        bad = tmp_path / "bad.csv"
        bad.write_bytes(b"a\x00b")
        service = _service(store, queue)

        with pytest.raises(ClinicalUploadFileContentInvalidException):
            service.start(TENANT, "t", _request(str(bad)))

        assert StubApiServer.plan_requests == []
        assert store.load_all() == []
        # 거절된 파일은 바로 다시 시도할 수 있어야 한다.
        with pytest.raises(ClinicalUploadFileContentInvalidException):
            service.start(TENANT, "t", _request(str(bad)))

    def test_api_server_error_passes_through_and_releases_lock(
        self, store, queue, csv_file
    ):
        StubApiServer.plan_error = ApiServerErrorException(403, "FORBIDDEN", "")
        service = _service(store, queue)

        with pytest.raises(ApiServerErrorException) as exc_info:
            service.start(TENANT, "t", _request(csv_file))

        assert exc_info.value.code == "FORBIDDEN"
        assert store.load_all() == []
        StubApiServer.plan_error = None
        assert service.start(TENANT, "t", _request(csv_file)) == BATCH

    def test_retry_after_lost_plan_response_reuses_batch_id(
        self, store, queue, csv_file
    ):
        # 서버가 배치 행을 만든 뒤 응답만 잃었다. 같은 내용으로 다시 시작하면 같은 id로 보내 행이 하나로 남는다.
        StubApiServer.plan_error = ApiServerUnreachableException("read timeout")
        service = _service(store, queue)
        with pytest.raises(ApiServerUnreachableException):
            service.start(TENANT, "t", _request(csv_file))

        StubApiServer.plan_error = None
        StubApiServer.next_batch_id = OTHER_BATCH
        assert service.start(TENANT, "t", _request(csv_file)) == BATCH
        assert StubApiServer.plan_batch_ids == [BATCH, BATCH]

    def test_changed_request_after_failure_gets_new_batch_id(
        self, store, queue, csv_file
    ):
        StubApiServer.plan_error = ApiServerUnreachableException("read timeout")
        service = _service(store, queue)
        with pytest.raises(ApiServerUnreachableException):
            service.start(TENANT, "t", _request(csv_file))

        StubApiServer.plan_error = None
        StubApiServer.next_batch_id = OTHER_BATCH
        changed = replace(_request(csv_file), contract_version=4)
        assert service.start(TENANT, "t", changed) == OTHER_BATCH

    def test_leftover_id_of_finished_batch_is_replaced(
        self, store, queue, csv_file, monkeypatch
    ):
        # id 정리에 실패한 채 업로드가 끝났다. 같은 파일을 다시 올리면 서버가 끝난 배치라고 거절하므로 새 id로 다시 보낸다.
        service = _service(store, queue)

        def locked(key):
            raise PermissionError(13, "locked")

        monkeypatch.setattr(service._batch_ids, "forget", locked)
        assert service.start(TENANT, "t", _request(csv_file)) == BATCH
        _run_all(queue)

        StubApiServer.finished_ids = {BATCH}
        StubApiServer.next_batch_id = OTHER_BATCH
        assert service.start(TENANT, "t", _request(csv_file)) == OTHER_BATCH
        assert StubApiServer.plan_batch_ids == [BATCH, BATCH, OTHER_BATCH]

    def test_plan_for_another_batch_is_not_used(self, store, queue, csv_file):
        # 보고는 보낸 id로 하므로, 서버가 다른 배치의 계획을 주면 그 계획으로 올리지 않는다.
        StubApiServer.respond_with_id = OTHER_BATCH
        service = _service(store, queue)

        with pytest.raises(ApiServerBadResponseException):
            service.start(TENANT, "t", _request(csv_file))

        assert store.load_all() == []
        assert queue == []
        StubApiServer.respond_with_id = None
        assert service.start(TENANT, "t", _request(csv_file)) == BATCH

    def test_new_id_is_not_retried_when_server_says_finished(
        self, store, queue, csv_file
    ):
        StubApiServer.finished_ids = {BATCH}
        service = _service(store, queue)

        with pytest.raises(ApiServerErrorException):
            service.start(TENANT, "t", _request(csv_file))

        assert StubApiServer.plan_batch_ids == [BATCH]

    def test_batch_id_is_not_reused_once_plan_is_stored(self, store, queue, csv_file):
        service = _service(store, queue)
        assert service.start(TENANT, "t", _request(csv_file)) == BATCH
        _run_all(queue)

        StubApiServer.next_batch_id = OTHER_BATCH
        assert service.start(TENANT, "t", _request(csv_file)) == OTHER_BATCH

    def test_unreadable_state_file_blocks_start_instead_of_duplicating(
        self, store, queue, csv_file, monkeypatch
    ):
        # 남은 배치의 상태 파일을 잠시 읽지 못할 때 없는 것으로 보고 올리면 같은 원본이 두 배치가 된다.
        StubApiServer.report_error = ApiServerUnreachableException("down")
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))
        _run_all(queue)
        monkeypatch.setattr(ClinicalUploadStateStore, "READ_RETRY_SECONDS", 0.0)
        real_open = open

        def locked(path, *args, **kwargs):
            if str(path).endswith(f"{BATCH}.json"):
                raise PermissionError(13, "held by antivirus")
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr("builtins.open", locked)
        with pytest.raises(ServiceUnavailableException):
            service.start(TENANT, "t", _request(csv_file))
        monkeypatch.setattr("builtins.open", real_open)

        assert len(StubApiServer.plan_requests) == 1

    def test_same_file_in_progress_is_409(self, store, queue, csv_file):
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))

        with pytest.raises(ClinicalUploadInProgressException):
            service.start(TENANT, "t", _request(csv_file))

        assert len(StubApiServer.plan_requests) == 1

    def test_lock_key_normalizes_path_spelling(self, store, queue, csv_file, tmp_path):
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))
        dotted = str(tmp_path / "data" / ".." / "data" / "visit_2026Q3.csv")
        link = tmp_path / "link.csv"
        link.symlink_to(csv_file)

        for other in (dotted, str(link)):
            with pytest.raises(ClinicalUploadInProgressException):
                service.start(TENANT, "t", _request(other))

    def test_same_file_can_start_again_after_job_finishes(self, store, queue, csv_file):
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))
        _run_all(queue)

        StubApiServer.next_batch_id = "22222222-2222-4222-8222-222222222223"
        assert (
            service.start(TENANT, "t", _request(csv_file))
            == StubApiServer.next_batch_id
        )


class TestJob:
    def test_success_reports_uploaded_with_file_and_deletes_state(
        self, store, queue, csv_file
    ):
        uploader = StubUploader()
        service = _service(store, queue, uploader)
        service.start(TENANT, "user-token", _request(csv_file))

        _run_all(queue)

        assert uploader.uploaded == [(csv_file, False)]
        [(batch_public_id, status, fields, token)] = StubApiServer.reports
        assert (batch_public_id, status) == (BATCH, "UPLOADED")
        # 끝 보고는 사용자 토큰이 만료돼도 되도록 status token으로 한다.
        assert token == "status-token"
        # 서버는 배치 행에 계약을 두지 않아 UPLOADED 보고에서 다시 받는다.
        assert fields is not None
        assert (fields["contractKey"], fields["contractVersion"]) == (
            "omop-visit-v1",
            3,
        )
        file = fields["file"]
        # 형식(fileExt)은 서버가 계획 때 저장한 값을 쓰므로 보내지 않는다.
        assert set(file) == {"size", "sha256", "sourceLastModifiedAt"}
        assert file["sourceLastModifiedAt"] == "2026-09-21T04:36:00.000Z"
        assert store.load(BATCH) is None

    def test_upload_failure_reports_upload_failed_and_deletes_state(
        self, store, queue, csv_file
    ):
        service = _service(
            store, queue, StubUploader(ChecksumMismatchError("BadDigest"))
        )
        service.start(TENANT, "t", _request(csv_file))

        _run_all(queue)

        [(_, status, file, _)] = StubApiServer.reports
        assert (status, file) == ("UPLOAD_FAILED", None)
        assert store.load(BATCH) is None

    @pytest.mark.parametrize(
        "error",
        [
            ApiServerUnreachableException("down"),
            ApiServerErrorException(503, None, "busy"),
        ],
        ids=["unreachable", "server-error"],
    )
    def test_retryable_report_failure_keeps_state_for_restart(
        self, store, queue, csv_file, error
    ):
        StubApiServer.report_error = error
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))

        _run_all(queue)

        state = store.load(BATCH)
        assert state is not None
        assert state.file.status == FileUploadStatus.UPLOADED

    def test_same_file_is_blocked_while_its_report_is_pending(
        self, store, queue, csv_file
    ):
        # 보고를 못 마친 배치가 남았는데 같은 파일을 새 배치로 받으면 같은 원본이 ETL에 두 번 들어간다.
        StubApiServer.report_error = ApiServerUnreachableException("down")
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))
        _run_all(queue)
        assert store.load(BATCH) is not None
        StubApiServer.report_error = None
        StubApiServer.reports = []
        StubApiServer.next_batch_id = "22222222-2222-4222-8222-222222222223"

        with pytest.raises(ClinicalUploadInProgressException):
            service.start(TENANT, "t", _request(csv_file))

        assert len(StubApiServer.plan_requests) == 1
        # 막으면서 남은 보고를 다시 보낸다. 끝나면 같은 파일을 다시 올릴 수 있다.
        _run_all(queue)
        assert [(r[0], r[1]) for r in StubApiServer.reports] == [(BATCH, "UPLOADED")]
        assert store.load(BATCH) is None
        assert (
            service.start(TENANT, "t", _request(csv_file))
            == StubApiServer.next_batch_id
        )

    def test_pending_report_is_resent_even_if_source_was_moved(
        self, store, queue, csv_file
    ):
        StubApiServer.report_error = ApiServerUnreachableException("down")
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))
        _run_all(queue)
        StubApiServer.report_error = None
        StubApiServer.reports = []
        os.remove(csv_file)

        with pytest.raises(ClinicalUploadInProgressException):
            service.start(TENANT, "t", _request(csv_file))

        _run_all(queue)
        assert [(r[0], r[1]) for r in StubApiServer.reports] == [(BATCH, "UPLOADED")]

    def test_kept_report_is_resent_without_restart(self, store, queue, csv_file):
        StubApiServer.report_error = ApiServerUnreachableException("down")
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))
        _run_all(queue)
        StubApiServer.report_error = None
        StubApiServer.reports = []

        service.retry_kept_states()
        _run_all(queue)

        assert [(r[0], r[1]) for r in StubApiServer.reports] == [(BATCH, "UPLOADED")]
        assert store.load(BATCH) is None

    def test_finished_batch_read_before_lock_is_not_revived(
        self, store, queue, csv_file, monkeypatch
    ):
        # 목록을 읽은 직후 작업이 보고를 마치고 상태를 지웠다. 그 사본으로 다시 올리거나 보고하지 않는다.
        StubApiServer.report_error = ApiServerUnreachableException("down")
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))
        _run_all(queue)
        stale = store.load(BATCH)
        store.delete(BATCH)
        monkeypatch.setattr(store, "load_all", lambda: [stale])

        service.retry_kept_states()

        assert queue == []
        assert store.load(BATCH) is None

    def test_expired_leftover_report_is_tried_before_uploading_again(
        self, store, queue, csv_file
    ):
        # 계획이 만료된 배치도 남은 보고를 먼저 보낸다. 보고가 끝나면 같은 파일을 다시 올릴 수 있다.
        StubApiServer.report_error = ApiServerUnreachableException("down")
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))
        _run_all(queue)
        leftover = store.load(BATCH)
        assert leftover is not None
        leftover.expires_at = "2000-01-01T00:00:00Z"
        store.save(leftover)
        StubApiServer.report_error = None
        StubApiServer.reports = []
        StubApiServer.next_batch_id = OTHER_BATCH

        with pytest.raises(ClinicalUploadInProgressException):
            service.start(TENANT, "t", _request(csv_file))
        _run_all(queue)

        assert [(r[0], r[1]) for r in StubApiServer.reports] == [(BATCH, "UPLOADED")]
        assert service.start(TENANT, "t", _request(csv_file)) == OTHER_BATCH

    def test_rejected_report_drops_state(self, store, queue, csv_file):
        StubApiServer.report_error = ApiServerErrorException(
            409, "CLINICAL_INGEST_BATCH_UPLOAD_FINISHED", ""
        )
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))

        _run_all(queue)

        assert store.load(BATCH) is None


def _saved_state(store, queue, csv_file, uploader=None):
    # 이전 실행이 업로드 계획을 받은 뒤 꺼진 상황을 만든다. 상태 파일만 남는다.
    service = _service(store, queue, uploader)
    service.start(TENANT, "t", _request(csv_file))
    queue.clear()
    StubApiServer.plan_requests = []
    state = store.load(BATCH)
    assert state is not None
    return state


class TestResume:
    def test_resume_failure_releases_lock_and_does_not_stop_startup(
        self, store, queue, csv_file, monkeypatch
    ):
        _saved_state(store, queue, csv_file)
        service = _service(store, queue)
        real_save = store.save

        def locked_save(state):
            raise PermissionError(13, "state file locked by antivirus")

        monkeypatch.setattr(store, "save", locked_save)
        service.resume_incomplete()
        assert queue == []

        monkeypatch.setattr(store, "save", real_save)
        service.resume_incomplete()
        assert len(queue) == 1

    def test_pending_upload_resumes_with_path_lock(self, store, queue, csv_file):
        _saved_state(store, queue, csv_file)
        uploader = StubUploader()
        service = _service(store, queue, uploader)

        service.resume_incomplete()

        # 재개 중 같은 파일을 다시 올리면 409
        with pytest.raises(ClinicalUploadInProgressException):
            service.start(TENANT, "t", _request(csv_file))
        _run_all(queue)
        assert uploader.uploaded == [(csv_file, True)]
        assert [r[1] for r in StubApiServer.reports] == ["UPLOADED"]
        assert store.load(BATCH) is None

    def test_uploaded_but_unreported_only_reports(self, store, queue, csv_file):
        state = _saved_state(store, queue, csv_file)
        state.file.mark_detected()
        state.file.mark_uploaded()
        store.save(state)
        uploader = StubUploader()
        service = _service(store, queue, uploader)

        service.resume_incomplete()
        _run_all(queue)

        assert uploader.uploaded == []
        # 재시작 뒤에도 상태 파일에서 계약 값과 status token을 읽어 보고한다(시작 요청 토큰은 "t").
        [(_, status, fields, token)] = StubApiServer.reports
        assert status == "UPLOADED"
        assert fields is not None
        assert (fields["contractKey"], fields["contractVersion"]) == (
            "omop-visit-v1",
            3,
        )
        assert token == "status-token"

    def test_failed_report_lost_before_restart_resends_same_failure(
        self, store, queue, csv_file
    ):
        # 실패 보고가 서버에 닿았는데 응답만 유실됐을 수 있다. 재시작 뒤 다시 올려 "성공"을 보내면
        # 이미 실패로 끝난 서버가 거절하고 원본만 S3에 남는다. 같은 실패를 다시 보낸다.
        StubApiServer.report_error = ApiServerUnreachableException("response lost")
        first = _service(store, queue, StubUploader(RetryableUploadError("net")))
        first.start(TENANT, "t", _request(csv_file))
        _run_all(queue)
        StubApiServer.report_error = None
        StubApiServer.reports = []
        uploader = StubUploader()
        service = _service(store, queue, uploader)

        service.resume_incomplete()
        _run_all(queue)

        assert uploader.uploaded == []
        assert [r[1] for r in StubApiServer.reports] == ["UPLOAD_FAILED"]
        assert store.load(BATCH) is None

    def test_retryable_failure_is_uploaded_again(self, store, queue, csv_file):
        # 보고를 보내기 전에 꺼졌다면 서버는 결과를 모른다. 일시적 실패는 다시 올려 본다.
        state = _saved_state(store, queue, csv_file)
        state.file.mark_failed(RetryableUploadError.CODE, "net", retryable=True)
        store.save(state)
        uploader = StubUploader()
        service = _service(store, queue, uploader)

        service.resume_incomplete()
        _run_all(queue)

        assert uploader.uploaded == [(csv_file, True)]
        assert [r[1] for r in StubApiServer.reports] == ["UPLOADED"]

    def test_permanent_failure_only_reports_failed(self, store, queue, csv_file):
        state = _saved_state(store, queue, csv_file)
        state.file.mark_failed(ChecksumMismatchError.CODE, "BadDigest", retryable=False)
        store.save(state)
        uploader = StubUploader()
        service = _service(store, queue, uploader)

        service.resume_incomplete()
        _run_all(queue)

        assert uploader.uploaded == []
        assert [r[1] for r in StubApiServer.reports] == ["UPLOAD_FAILED"]

    def test_expired_state_reports_upload_failure_then_is_dropped(
        self, store, queue, csv_file
    ):
        # 만료된 URL로는 올리지 못한다. 실패를 보고해 서버 행이 UPLOADING으로 남지 않게 한다.
        state = _saved_state(store, queue, csv_file)
        state.expires_at = "2000-01-01T00:00:00Z"
        store.save(state)
        service = _service(store, queue)

        service.resume_incomplete()
        _run_all(queue)

        assert [(r[0], r[1]) for r in StubApiServer.reports] == [
            (BATCH, "UPLOAD_FAILED")
        ]
        assert store.load(BATCH) is None

    def test_rejected_report_leaves_recovery_record(
        self, store, queue, csv_file, monkeypatch
    ):
        # 서버가 따로 저장하지 않는 보고 본문(계약·파일 값)을 지우기 전에 남긴다. 토큰·URL은 넣지 않는다.
        errors: list[str] = []

        class Logger:
            def error(self, msg):
                errors.append(msg)

            def warning(self, msg):
                pass

            def info(self, msg):
                pass

        monkeypatch.setattr(
            job_module.AppLogger, "instance", classmethod(lambda cls: Logger())
        )
        StubApiServer.report_error = ApiServerErrorException(
            409, "CLINICAL_INGEST_BATCH_UPLOAD_FINISHED", "PUT -> 409"
        )
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))
        _run_all(queue)

        [record] = [e for e in errors if e.startswith("CLINICAL_REPORT_RECOVERY ")]
        body = json.loads(record.split(" ", 1)[1])
        assert body["clinical_ingest_batch_public_id"] == BATCH
        assert body["report"]["contractKey"] == "omop-visit-v1"
        assert "status-token" not in record
        assert store.load(BATCH) is None

    def test_other_tenant_request_does_not_resend_kept_report(
        self, store, queue, csv_file
    ):
        StubApiServer.report_error = ApiServerUnreachableException("down")
        service = _service(store, queue)
        service.start(TENANT, "t", _request(csv_file))
        _run_all(queue)
        StubApiServer.report_error = None
        StubApiServer.reports = []

        with pytest.raises(ClinicalUploadInProgressException):
            service.start(
                "99999999-9999-4999-8999-999999999999", "t", _request(csv_file)
            )

        assert queue == []
        assert StubApiServer.reports == []

    def test_expired_report_rejected_by_server_is_dropped(self, store, queue, csv_file):
        # status token까지 만료됐으면 서버가 최종 거절한다. 그때 상태를 지운다.
        state = _saved_state(store, queue, csv_file)
        state.expires_at = "2000-01-01T00:00:00Z"
        store.save(state)
        StubApiServer.report_error = ApiServerErrorException(401, None, "PUT -> 401")
        service = _service(store, queue)

        service.resume_incomplete()
        _run_all(queue)

        assert store.load(BATCH) is None
