from uuid import UUID

from fastapi import APIRouter, Depends, Request

from api.v1.deps.auth_deps import get_auth_context
from app.ingest_agent import IngestAgent
from domain.auth_context import AuthContext
from http_contract.api_response import ApiResponse
from http_contract.common_error_code import CommonErrorCode
from http_contract.error_code_declaration import raises
from response.api_server_error_code import ApiServerErrorCode
from response.error_code import ErrorCode
from schemas.clinical import ClinicalUploadStartRequest, ClinicalUploadStartResponse

router = APIRouter(prefix="/clinical-ingest-batches")


@router.post("", summary="임상 파일 업로드 시작", status_code=202)
@raises(
    ErrorCode.CLINICAL_UPLOAD_IN_PROGRESS,
    ErrorCode.LOCAL_FILE_NOT_FOUND,
    ErrorCode.LOCAL_FILE_UNREADABLE,
    ErrorCode.API_SERVER_BAD_RESPONSE,
    ApiServerErrorCode.PROJECT_NOT_FOUND,
    ApiServerErrorCode.HOSPITAL_NOT_FOUND,
    ApiServerErrorCode.CLINICAL_CONTRACT_CONFIG_NOT_FOUND,
    ApiServerErrorCode.CLINICAL_INGEST_BATCH_DUPLICATE,
    ApiServerErrorCode.CLINICAL_INGEST_BATCH_UPLOAD_FINISHED,
    CommonErrorCode.FORBIDDEN,
    CommonErrorCode.NOT_ACTIVE_TENANT_MEMBER,
)
def create_clinical_ingest_batch(
    body: ClinicalUploadStartRequest,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> ApiResponse[ClinicalUploadStartResponse]:
    """임상 수집 배치를 만들고 로컬 파일을 올리는 작업을 시작한다.

    (파일 검사·체크섬·배치 생성까지 끝낸 뒤 응답해 큰 파일은 수십 초 걸릴 수 있다.
    업로드 결과는 api-server의 배치 상태로 확인한다.)
    """
    ingest_agent: IngestAgent = request.app.state.ingest_agent
    clinical_ingest_batch_public_id = ingest_agent.upload_clinical(
        str(ctx.tenant_public_id), ctx.token, body.to_command()
    )
    return ApiResponse.accepted(
        ClinicalUploadStartResponse(
            clinical_ingest_batch_public_id=UUID(clinical_ingest_batch_public_id)
        )
    )
