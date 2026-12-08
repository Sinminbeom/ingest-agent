"""임상 업로드 시작(POST /clinical-ingest-batches)을 실제 앱으로 불러 OAS 선언과 대조한다.

api-server 실패를 agent 오류 본문으로 다시 만드는 규칙도 이 경로로 확인한다.
"""

import os

import pytest

from exceptions.api_server_bad_response_exception import ApiServerBadResponseException
from exceptions.api_server_error_exception import ApiServerErrorException
from exceptions.api_server_unreachable_exception import ApiServerUnreachableException
from exceptions.clinical_upload_file_protected_exception import (
    ClinicalUploadFileProtectedException,
)
from exceptions.clinical_upload_in_progress_exception import (
    ClinicalUploadInProgressException,
)
from exceptions.local_file_not_found_exception import LocalFileNotFoundException
from exceptions.local_file_unreadable_exception import LocalFileUnreadableException
from tests.oas_contract import contract_client
from tests.test_api.conftest import BATCH, HEADERS, TENANT

pytestmark = pytest.mark.anyio

URL = "/ingest-agent/v1/clinical-ingest-batches"
LOCAL_PATH = os.path.join("C:\\", "Users", "kim", "visit_2026Q3.xlsx")


def _body(**overrides) -> dict:
    body = {
        "hospitalPublicId": "d4c3b2a1-f6e5-4d7c-8b9a-0f1e2d3c4b5a",
        "projectPublicId": "b7c5cf73-5d12-48f2-a927-b9c46dc7a2f4",
        "contractKey": "omop-visit-v1",
        "contractVersion": 3,
        "filePath": LOCAL_PATH,
        "sourceLastModifiedAt": "2026-09-21T04:36:00.000Z",
    }
    body.update(overrides)
    return body


async def test_accepted_returns_202_with_created_batch_id(app, agent):
    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == 202
    assert response.json()["data"] == {"clinicalIngestBatchPublicId": BATCH}
    [(tenant, token, command)] = agent.calls
    assert (tenant, token) == (TENANT, "user-token")
    assert command.contract_version == 3
    assert command.file_path == LOCAL_PATH


async def test_local_modified_time_is_passed_on_as_utc(app, agent):
    # 화면이 현지 시각으로 보내도 api-server에는 UTC(…Z)로 보낸다.
    async with contract_client(app) as client:
        await client.post(
            URL,
            json=_body(sourceLastModifiedAt="2026-09-21T13:36:00+09:00"),
            headers=HEADERS,
        )

    [(_, _, command)] = agent.calls
    assert command.source_last_modified_at == "2026-09-21T04:36:00.000Z"


async def test_timezone_less_modified_time_is_400_with_camel_case_field(app, agent):
    async with contract_client(app) as client:
        response = await client.post(
            URL, json=_body(sourceLastModifiedAt="2026-09-21T04:36:00"), headers=HEADERS
        )

    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "INVALID_REQUEST"
    assert [e["field"] for e in body["details"]["fieldErrors"]] == [
        "sourceLastModifiedAt"
    ]
    assert agent.calls == []


@pytest.mark.parametrize(
    "file_path",
    ["visit_2026Q3.xlsx", "data\\visit.xlsx", "\\data\\visit.xlsx", "C:\\a\x00b.csv"],
    ids=["file-name-only", "relative", "drive-less", "nul"],
)
async def test_non_absolute_file_path_is_400_before_touching_disk(
    app, agent, file_path
):
    async with contract_client(app) as client:
        response = await client.post(
            URL, json=_body(filePath=file_path), headers=HEADERS
        )

    assert response.status_code == 400
    assert response.json()["details"] == {
        "fieldErrors": [{"field": "filePath", "reason": "absolute_path_required"}]
    }
    assert agent.calls == []


async def test_snake_case_body_is_rejected(app, agent):
    snake = {
        "hospital_public_id": "d4c3b2a1-f6e5-4d7c-8b9a-0f1e2d3c4b5a",
        "project_public_id": "b7c5cf73-5d12-48f2-a927-b9c46dc7a2f4",
        "contract_key": "omop-visit-v1",
        "contract_version": 3,
        "file_path": LOCAL_PATH,
        "source_last_modified_at": "2026-09-21T04:36:00.000Z",
    }
    async with contract_client(app) as client:
        response = await client.post(URL, json=snake, headers=HEADERS)

    assert response.status_code == 400
    assert agent.calls == []


async def test_missing_bearer_token_is_401(app):
    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers={"X-Tenant-Id": TENANT})

    assert response.status_code == 401
    assert response.json()["code"] == "AUTHENTICATION_REQUIRED"


async def test_file_inspection_failure_is_invalid_request_on_file_path(app, agent):
    agent.error = ClinicalUploadFileProtectedException()

    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == 400
    assert response.json()["details"] == {
        "fieldErrors": [{"field": "filePath", "reason": "file_protected"}]
    }


async def test_missing_local_file_does_not_expose_the_path(app, agent):
    agent.error = LocalFileNotFoundException()

    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == 404
    assert response.json()["code"] == "LOCAL_FILE_NOT_FOUND"
    assert "visit_2026Q3" not in response.text


async def test_unreadable_local_file_is_409_without_the_path(app, agent):
    agent.error = LocalFileUnreadableException()

    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == 409
    assert response.json()["code"] == "LOCAL_FILE_UNREADABLE"
    assert "visit_2026Q3" not in response.text


async def test_in_progress_file_is_409(app, agent):
    agent.error = ClinicalUploadInProgressException()

    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "CLINICAL_UPLOAD_IN_PROGRESS"
    assert body["details"] is None


async def test_api_server_error_is_forwarded_with_agent_trace_id(app, agent):
    agent.error = ApiServerErrorException(
        404,
        "CLINICAL_CONTRACT_CONFIG_NOT_FOUND",
        "PUT /clinical-ingest-batches/x -> 404 CLINICAL_CONTRACT_CONFIG_NOT_FOUND traceId=upstream",
    )

    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "CLINICAL_CONTRACT_CONFIG_NOT_FOUND"
    assert body["message"] == "고른 계약 버전의 처리 설정을 찾을 수 없습니다."
    assert body["details"] is None
    assert body["traceId"] == response.headers["X-Trace-Id"] != "upstream"


@pytest.mark.parametrize(
    "code",
    ["INVALID_REQUEST", "NOT_FOUND", "METHOD_NOT_ALLOWED", "AUTHENTICATION_REQUIRED"],
)
async def test_api_server_error_caused_by_agent_request_is_500(app, agent, code):
    agent.error = ApiServerErrorException(400, code, f"PUT /x -> 400 {code}")

    async with contract_client(app, allow_server_error=True) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == 500
    assert response.json()["code"] == "INTERNAL_ERROR"


@pytest.mark.parametrize(
    ("status", "expected_status", "expected_code"),
    [
        (401, 401, "INVALID_TOKEN"),
        (403, 401, "INVALID_TOKEN"),
        (429, 503, "SERVICE_UNAVAILABLE"),
        (503, 503, "SERVICE_UNAVAILABLE"),
        (504, 503, "SERVICE_UNAVAILABLE"),
        (502, 502, "API_SERVER_BAD_RESPONSE"),
        (404, 502, "API_SERVER_BAD_RESPONSE"),
    ],
)
async def test_gateway_rejection_without_code_is_rebuilt_by_status(
    app, agent, status, expected_status, expected_code
):
    agent.error = ApiServerErrorException(status, None, f"PUT /x -> {status}")

    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == expected_status
    assert response.json()["code"] == expected_code


async def test_missing_gateway_route_is_bad_response_not_logout(app, agent):
    agent.error = ApiServerErrorException(
        403,
        None,
        "PUT /x -> 403",
        gateway_message="Missing Authentication Token",
    )

    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == 502
    assert response.json()["code"] == "API_SERVER_BAD_RESPONSE"


async def test_unknown_api_server_code_is_bad_response(app, agent):
    agent.error = ApiServerErrorException(409, "SOMETHING_NEW", "PUT /x -> 409")

    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == 502
    assert response.json()["code"] == "API_SERVER_BAD_RESPONSE"


async def test_unreadable_api_server_success_body_is_bad_response(app, agent):
    agent.error = ApiServerBadResponseException("PUT /x: KeyError('upload')")

    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == 502
    assert response.json()["code"] == "API_SERVER_BAD_RESPONSE"


async def test_unreachable_api_server_is_503(app, agent):
    agent.error = ApiServerUnreachableException("PUT /x: ConnectError")

    async with contract_client(app) as client:
        response = await client.post(URL, json=_body(), headers=HEADERS)

    assert response.status_code == 503
    assert response.json()["code"] == "SERVICE_UNAVAILABLE"
