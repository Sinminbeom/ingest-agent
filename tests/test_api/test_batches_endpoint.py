"""실험 업로드 시작(POST /batches/{batchPublicId}/uploads)을 실제 앱으로 불러 OAS 선언과 대조한다."""

import pytest

from exceptions.api_server_error_exception import ApiServerErrorException
from exceptions.batch_upload_in_progress_exception import (
    BatchUploadInProgressException,
)
from http_contract.permission_denied_exception import PermissionDeniedException
from tests.oas_contract import contract_client
from tests.test_api.conftest import BATCH, HEADERS, TENANT

pytestmark = pytest.mark.anyio

URL = f"/ingest-agent/v1/batches/{BATCH}/uploads"


async def test_accepted_returns_202_with_batch_id(app, agent):
    async with contract_client(app) as client:
        response = await client.post(URL, headers=HEADERS)

    assert response.status_code == 202
    assert response.json()["data"] == {"batchPublicId": BATCH}
    assert agent.calls == [(TENANT, BATCH, "user-token")]


async def test_malformed_batch_id_is_400_on_path_field(app, agent):
    async with contract_client(app) as client:
        response = await client.post(
            "/ingest-agent/v1/batches/not-a-uuid/uploads", headers=HEADERS
        )

    assert response.status_code == 400
    assert response.json()["details"]["fieldErrors"] == [
        {"field": "batchPublicId", "reason": "uuid_parsing"}
    ]
    assert agent.calls == []


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (PermissionDeniedException(), 403, "FORBIDDEN"),
        (BatchUploadInProgressException(), 409, "BATCH_UPLOAD_IN_PROGRESS"),
        (
            ApiServerErrorException(
                409,
                "BATCH_STATUS_TRANSITION_NOT_ALLOWED",
                "PUT /batches/x/status -> 409",
            ),
            409,
            "BATCH_STATUS_TRANSITION_NOT_ALLOWED",
        ),
    ],
    ids=["masked-file", "in-progress", "api-server-409"],
)
async def test_rejection_is_declared_error(app, agent, error, status, code):
    agent.error = error

    async with contract_client(app) as client:
        response = await client.post(URL, headers=HEADERS)

    assert response.status_code == status
    assert response.json()["code"] == code
