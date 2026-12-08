from http_contract.api_error_code import ApiErrorCode


class ApiServerErrorCode(ApiErrorCode):
    BATCH_NOT_FOUND = (404, "배치를 찾을 수 없습니다.")
    BATCH_STATUS_TRANSITION_NOT_ALLOWED = (
        409,
        "지금 배치 상태에서는 보고한 상태로 바꿀 수 없습니다.",
    )
    PROJECT_NOT_FOUND = (404, "프로젝트를 찾을 수 없습니다.")
    HOSPITAL_NOT_FOUND = (404, "병원을 찾을 수 없습니다.")
    CLINICAL_CONTRACT_CONFIG_NOT_FOUND = (
        404,
        "고른 계약 버전의 처리 설정을 찾을 수 없습니다.",
    )
    CLINICAL_INGEST_BATCH_DUPLICATE = (
        409,
        "같은 배치 ID가 다른 내용으로 이미 있습니다.",
    )
    CLINICAL_INGEST_BATCH_UPLOAD_FINISHED = (409, "업로드가 이미 끝난 배치입니다.")
