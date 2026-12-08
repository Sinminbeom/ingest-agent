from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from python_library.logger.access_logger import AccessLogger
from python_library.logger.app_logger import AppLogger

from api.routers import API_ROOT_PREFIX, API_V1_PREFIX
from api.routers import router as api_router
from app.ingest_agent import IngestAgent
from config.project_config import ProjectConfig
from config.version import resolve_version
from http_contract.error_handling_installer import ErrorHandlingInstaller
from http_contract.error_response_translator import ErrorResponseTranslator
from http_contract.openapi_error_responses import OpenApiErrorResponses
from http_contract.openapi_operation_naming import OpenApiOperationNaming
from http_contract.request_logging import install_trace_id_filter
from meta.api_server_error_translator import ApiServerErrorTranslator
from response.api_server_error_code import ApiServerErrorCode
from response.error_code import ErrorCode


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # ======================
    # startup
    # ======================
    ProjectConfig.set_config("./conf/application.conf")
    project_name = ProjectConfig.instance().project_name
    AppLogger.set_config("./conf/logging.conf", project_name)
    AccessLogger.set_config("./conf/logging.conf", "access")
    install_trace_id_filter(project_name)
    # 로거마다 첫 instance()에서 fileConfig가 돌아 모든 핸들러를 다시 만든다. 업로드 스레드가 돌기 전에 끝낸다.
    AppLogger.instance()
    AccessLogger.instance()

    ingest_agent = IngestAgent()
    ingest_agent.start()
    # 절전·재시작으로 끊긴 업로드를 영속화된 플랜으로 이어올린다.
    ingest_agent.resume_incomplete_uploads()
    AppLogger.instance().info("[IngestAgent] started")

    app.state.ingest_agent = ingest_agent

    yield

    # ======================
    # shutdown
    # ======================
    ingest_agent = app.state.ingest_agent
    ingest_agent.stop()
    ingest_agent.join()
    AppLogger.instance().info("[IngestAgent] stopped")


TAGS_METADATA = [
    {"name": "health", "description": "agent 상태 확인"},
    {"name": "batches", "description": "실험 배치 파일 업로드"},
    {"name": "clinical-ingest-batches", "description": "임상 파일 업로드"},
]


def create_app() -> FastAPI:
    app = FastAPI(
        title="Ingest Agent",
        description="Ingest Agent",
        version=resolve_version(),
        lifespan=lifespan,
        docs_url=f"{API_ROOT_PREFIX}/docs",
        redoc_url=f"{API_ROOT_PREFIX}/redoc",
        openapi_url=f"{API_ROOT_PREFIX}/openapi.json",
        openapi_tags=TAGS_METADATA,
    )

    ErrorHandlingInstaller.install(
        app,
        ErrorResponseTranslator(
            [ApiServerErrorTranslator.translate], [ApiServerErrorTranslator.describe]
        ),
    )

    app.include_router(api_router)

    @app.get(f"{API_ROOT_PREFIX}/health")
    def check_health() -> dict[str, str]:
        return {"status": "ok"}

    OpenApiOperationNaming.install(app, [API_V1_PREFIX, API_ROOT_PREFIX])
    OpenApiErrorResponses.install(app, [ErrorCode, ApiServerErrorCode])
    return app


app = create_app()
