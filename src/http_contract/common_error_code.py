from http_contract.api_error_code import ApiErrorCode
from http_contract.invalid_request_details import InvalidRequestDetails


class CommonErrorCode(ApiErrorCode):
    """모든 서버가 같은 뜻·상태로 쓰는 오류 code."""

    INVALID_REQUEST = (400, "요청 형식이 올바르지 않습니다.", InvalidRequestDetails)
    AUTHENTICATION_REQUIRED = (401, "로그인이 필요합니다.")
    INVALID_TOKEN = (401, "유효하지 않은 인증 토큰입니다.")
    EXPIRED_TOKEN = (401, "인증 토큰이 만료되었습니다.")
    FORBIDDEN = (403, "이 작업을 할 권한이 없습니다.")
    NOT_ACTIVE_TENANT_MEMBER = (403, "이 조직의 활성 구성원만 요청할 수 있습니다.")
    NOT_FOUND = (404, "요청한 주소를 찾을 수 없습니다.")
    METHOD_NOT_ALLOWED = (405, "이 주소에서 허용하지 않는 요청 방식입니다.")
    INTERNAL_ERROR = (500, "서버 내부 오류가 발생했습니다.")
    SERVICE_UNAVAILABLE = (
        503,
        "일시적으로 처리할 수 없습니다. 잠시 후 다시 시도해 주세요.",
    )
