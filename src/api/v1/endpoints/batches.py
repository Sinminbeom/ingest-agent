from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request

from api.v1.deps.auth_deps import get_auth_context
from app.ingest_agent import IngestAgent
from domain.auth_context import AuthContext
from http_contract.api_response import ApiResponse
from http_contract.common_error_code import CommonErrorCode
from http_contract.error_code_declaration import raises
from response.api_server_error_code import ApiServerErrorCode
from response.error_code import ErrorCode
from schemas.batch_upload import BatchUploadStartResponse

router = APIRouter(prefix="/batches")


@router.post(
    "/{batchPublicId}/uploads",
    summary="실험 배치 파일 업로드 시작",
    status_code=202,
)
@raises(
    ErrorCode.BATCH_UPLOAD_IN_PROGRESS,
    ErrorCode.LOCAL_FILE_NOT_FOUND,
    ErrorCode.API_SERVER_BAD_RESPONSE,
    ApiServerErrorCode.BATCH_NOT_FOUND,
    ApiServerErrorCode.BATCH_STATUS_TRANSITION_NOT_ALLOWED,
    CommonErrorCode.FORBIDDEN,
    CommonErrorCode.NOT_ACTIVE_TENANT_MEMBER,
)
def create_batch_upload(
    request: Request,
    batch_public_id: UUID = Path(alias="batchPublicId"),
    ctx: AuthContext = Depends(get_auth_context),
) -> ApiResponse[BatchUploadStartResponse]:
    """배치에 등록한 로컬 파일을 올리는 작업을 시작한다.

    (응답 전에 배치를 RUNNING으로 바꾼다. 결과 보고만 남은 배치는 RUNNING으로 되돌리지 않고 남은 보고를 다시 보낸다.
    업로드 결과는 api-server의 배치 상태로 확인한다.)
    """
    ingest_agent: IngestAgent = request.app.state.ingest_agent
    ingest_agent.upload_experiment(
        str(ctx.tenant_public_id), str(batch_public_id), ctx.token
    )
    return ApiResponse.accepted(
        BatchUploadStartResponse(batch_public_id=batch_public_id)
    )
