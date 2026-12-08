import json

import httpx
import pytest

from exceptions.api_server_bad_response_exception import ApiServerBadResponseException
from exceptions.api_server_error_exception import ApiServerErrorException
from exceptions.api_server_unreachable_exception import ApiServerUnreachableException
from meta.api_server_client import ApiServerClient
from meta.clinical_upload_plan import ClinicalUploadPlanRequest
from upload.file_checksum import FileChecksums

BASE = "https://api.test/api-server/v1"
BATCH = "22222222-2222-4222-8222-222222222222"


def _clinical_request() -> ClinicalUploadPlanRequest:
    return ClinicalUploadPlanRequest(
        clinical_ingest_batch_public_id="b-1",
        hospital_public_id="h",
        project_public_id="p",
        contract_key="k",
        contract_version=1,
        file_name="a.csv",
        file_ext="csv",
        source_last_modified_at="2026-09-21T04:36:00.000Z",
        size=1,
        checksums=FileChecksums(sha256="s" * 44),
    )


@pytest.fixture
def make_client(monkeypatch):
    def make(handler) -> ApiServerClient:
        monkeypatch.setattr(
            ApiServerClient,
            "_shared_client",
            httpx.Client(transport=httpx.MockTransport(handler)),
        )
        return ApiServerClient(BASE, "token", "tenant")

    return make


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch):
    monkeypatch.setattr(ApiServerClient, "BACKOFF_SECONDS", 0.0)


def _error_response(status: int, code: str) -> httpx.Response:
    return httpx.Response(
        status,
        json={
            "timestamp": "2026-10-01T00:00:00Z",
            "status": status,
            "code": code,
            "message": "msg",
            "details": None,
            "traceId": "upstream-trace",
        },
    )


class TestErrorClassification:
    def test_error_body_keeps_code_and_puts_upstream_trace_id_in_detail(
        self, make_client
    ):
        def handler(request):
            return _error_response(404, "BATCH_NOT_FOUND")

        with pytest.raises(ApiServerErrorException) as exc_info:
            make_client(handler).get_detail_files(BATCH)

        assert exc_info.value.status_code == 404
        assert exc_info.value.code == "BATCH_NOT_FOUND"
        # detail은 로그에 쓰는 한 줄이다. 프론트 응답의 traceId는 agent 것이라 api-server traceId는 여기에만 남는다.
        assert "upstream-trace" in exc_info.value.detail

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(401, text="Unauthorized"),
            httpx.Response(403, json={"message": "Forbidden"}),
        ],
        ids=["text", "gateway-json"],
    )
    def test_gateway_rejection_is_not_taken_as_api_server_error(
        self, make_client, response
    ):
        # 게이트웨이는 code 없는 JSON으로도 거절한다. api-server 오류 응답으로 넘기면 화면이 code를 못 읽는다.
        def handler(request):
            return response

        with pytest.raises(ApiServerErrorException) as exc_info:
            make_client(handler).mark_batch_running(BATCH)

        assert exc_info.value.code is None
        assert exc_info.value.status_code == response.status_code

    def test_transport_error_becomes_unreachable(self, make_client):
        def handler(request):
            raise httpx.ConnectError("refused")

        with pytest.raises(ApiServerUnreachableException) as exc_info:
            make_client(handler).get_detail_files(BATCH)

        assert "refused" in exc_info.value.detail

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(200, text="<html>gateway</html>"),
            httpx.Response(200, json={"timestamp": "t", "status": 200}),
            httpx.Response(200, json={"data": {"publicId": "b"}}),
        ],
    )
    def test_unreadable_success_body_is_bad_response(self, make_client, response):
        with pytest.raises(ApiServerBadResponseException) as exc_info:
            make_client(lambda request: response).get_detail_files(BATCH)

        assert exc_info.value.is_final

    @pytest.mark.parametrize(
        "response",
        [
            httpx.Response(403, json={"message": "Missing Authentication Token"}),
            httpx.Response(404, json={"message": "Not Found"}),
        ],
        ids=["rest-api-403", "http-api-404"],
    )
    def test_missing_gateway_route_is_not_final(self, make_client, response):
        # 배포 순서가 어긋나 경로가 아직 없다. 토큰 문제로 보지 않고, 보고는 버리지 않는다.
        with pytest.raises(ApiServerErrorException) as exc_info:
            make_client(lambda request: response).get_detail_files(BATCH)

        assert exc_info.value.route_missing
        assert not exc_info.value.is_final

    def test_authorizer_denial_stays_final(self, make_client):
        response = httpx.Response(
            403, json={"message": "User is not authorized to access this resource"}
        )
        with pytest.raises(ApiServerErrorException) as exc_info:
            make_client(lambda request: response).get_detail_files(BATCH)

        assert not exc_info.value.route_missing
        assert exc_info.value.is_final

    def test_undecodable_response_is_bad_response(self, make_client):
        def handler(request):
            raise httpx.DecodingError("broken gzip", request=request)

        with pytest.raises(ApiServerBadResponseException):
            make_client(handler).get_detail_files(BATCH)

    def test_unreadable_clinical_plan_is_not_resent(self, make_client):
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(200, json={"data": {"expiresAt": "x"}})

        with pytest.raises(ApiServerBadResponseException):
            make_client(handler).create_clinical_upload_plan(_clinical_request())

        assert len(calls) == 1


class TestReportRetry:
    def test_status_report_retries_transport_and_5xx_then_succeeds(self, make_client):
        attempts = []

        def handler(request):
            attempts.append(request.method)
            if len(attempts) == 1:
                raise httpx.ReadTimeout("slow")
            if len(attempts) == 2:
                return httpx.Response(503, text="busy")
            return httpx.Response(200, json={"data": {}})

        make_client(handler).update_batch_status(BATCH, "SUCCESS", {"files": []})

        assert attempts == ["PUT"] * 3

    def test_status_report_stops_after_max_attempts(self, make_client):
        attempts = []

        def handler(request):
            attempts.append(1)
            raise httpx.ConnectError("down")

        with pytest.raises(ApiServerUnreachableException):
            make_client(handler).update_clinical_upload_status(BATCH, "UPLOAD_FAILED")

        assert len(attempts) == ApiServerClient.MAX_ATTEMPTS

    def test_status_report_retries_throttling(self, make_client):
        attempts = []

        def handler(request):
            attempts.append(1)
            if len(attempts) == 1:
                return httpx.Response(429, json={"message": "Too Many Requests"})
            return httpx.Response(200, json={"data": {}})

        make_client(handler).update_clinical_upload_status(BATCH, "UPLOAD_FAILED")

        assert len(attempts) == 2

    def test_running_report_is_sent_once(self, make_client):
        # 시작 요청 안에서 보내므로 재시도로 응답을 붙잡지 않는다.
        attempts = []

        def handler(request):
            attempts.append(1)
            raise httpx.ConnectError("down")

        with pytest.raises(ApiServerUnreachableException):
            make_client(handler).mark_batch_running(BATCH)

        assert attempts == [1]

    def test_status_report_does_not_retry_4xx(self, make_client):
        attempts = []

        def handler(request):
            attempts.append(1)
            return _error_response(409, "CLINICAL_INGEST_BATCH_UPLOAD_FINISHED")

        with pytest.raises(ApiServerErrorException):
            make_client(handler).update_clinical_upload_status(BATCH, "UPLOADED", {})

        assert attempts == [1]

    def test_clinical_plan_is_resent_with_the_same_batch_id(self, make_client):
        # 임상 배치 생성은 행을 만든다. 같은 배치 id로 다시 보내야 서버가 새 행을 만들지 않는다.
        sent = []

        def handler(request):
            sent.append((request.method, str(request.url)))
            if len(sent) == 1:
                raise httpx.ReadTimeout("response lost")
            return httpx.Response(
                201,
                json={
                    "data": {
                        "clinicalIngestBatchPublicId": "b-1",
                        "expiresAt": "2099-01-01T00:00:00Z",
                        "statusToken": "t",
                        "upload": {"key": "k", "mode": "SINGLE", "url": "u"},
                    }
                },
            )

        plan = make_client(handler).create_clinical_upload_plan(_clinical_request())

        assert sent == [("PUT", f"{BASE}/clinical-ingest-batches/b-1")] * 2
        assert plan.clinical_ingest_batch_public_id == "b-1"


class TestRequestBodies:
    def test_batch_with_files_is_read_with_expand(self, make_client):
        seen = []

        def handler(request):
            seen.append((request.method, str(request.url)))
            return httpx.Response(
                200,
                json={
                    "data": {
                        "detailFiles": [
                            {
                                "publicId": "f-1",
                                "dataFilePath": "C:/raw/S-001.raw",
                                "isMasked": False,
                            }
                        ]
                    }
                },
            )

        [detail_file] = make_client(handler).get_detail_files(BATCH)

        assert seen == [("GET", f"{BASE}/batches/{BATCH}?expand=detailFiles")]
        assert detail_file.detail_file_public_id == "f-1"

    def test_experiment_status_carries_meta_only_when_given(self, make_client):
        bodies = []

        def handler(request):
            bodies.append(
                (request.method, str(request.url), json.loads(request.read()))
            )
            return httpx.Response(200, json={"data": {}})

        client = make_client(handler)
        client.mark_batch_running(BATCH)
        client.update_batch_status(BATCH, "SUCCESS", {"agent": {"name": "a"}})

        url = f"{BASE}/batches/{BATCH}/status"
        assert bodies == [
            ("PUT", url, {"status": "RUNNING"}),
            ("PUT", url, {"status": "SUCCESS", "meta": {"agent": {"name": "a"}}}),
        ]

    def test_clinical_upload_status_path_headers_and_body(self, make_client):
        seen = {}

        def handler(request):
            seen["method"] = request.method
            seen["url"] = str(request.url)
            seen["auth"] = request.headers["Authorization"]
            seen["tenant"] = request.headers["X-Tenant-Id"]
            seen["body"] = json.loads(request.read())
            return httpx.Response(200, json={"data": {}})

        make_client(handler).update_clinical_upload_status(
            BATCH, "UPLOADED", {"contractKey": "k", "file": {"size": 1}}
        )

        assert seen["method"] == "PUT"
        assert seen["url"] == f"{BASE}/clinical-ingest-batches/{BATCH}/upload-status"
        assert seen["auth"] == "Bearer token"
        assert seen["tenant"] == "tenant"
        assert seen["body"] == {
            "status": "UPLOADED",
            "contractKey": "k",
            "file": {"size": 1},
        }
