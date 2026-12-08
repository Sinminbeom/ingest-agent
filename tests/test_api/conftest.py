from __future__ import annotations

import pytest
from fastapi import FastAPI

from api.v1.deps.auth_deps import get_jwt_service
from main import create_app
from security.jwt.jwt_service import IJwtService

TENANT = "11111111-1111-4111-8111-111111111111"
BATCH = "22222222-2222-4222-8222-222222222222"
HEADERS = {"Authorization": "Bearer user-token", "X-Tenant-Id": TENANT}


class StubAgent:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.error: Exception | None = None

    def upload_clinical(self, tenant_public_id, token, command) -> str:
        self.calls.append((tenant_public_id, token, command))
        if self.error is not None:
            raise self.error
        return BATCH

    def upload_experiment(self, tenant_public_id, batch_public_id, token) -> None:
        self.calls.append((tenant_public_id, batch_public_id, token))
        if self.error is not None:
            raise self.error


class AcceptingJwtService(IJwtService):
    def verify_access(self, token: str) -> None:
        return None


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def agent() -> StubAgent:
    return StubAgent()


@pytest.fixture
def app(agent: StubAgent) -> FastAPI:
    app = create_app()
    app.state.ingest_agent = agent
    app.dependency_overrides[get_jwt_service] = AcceptingJwtService
    return app
