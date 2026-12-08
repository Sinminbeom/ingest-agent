from http_contract.api_error_code import ApiErrorCode


class ErrorCode(ApiErrorCode):
    BATCH_UPLOAD_IN_PROGRESS = (409, "이 PC에서 그 배치의 업로드가 이미 진행 중입니다.")
    CLINICAL_UPLOAD_IN_PROGRESS = (
        409,
        "같은 파일의 업로드나 결과 보고가 아직 끝나지 않았습니다.",
    )
    LOCAL_FILE_NOT_FOUND = (404, "올릴 파일을 이 PC에서 찾을 수 없습니다.")
    LOCAL_FILE_UNREADABLE = (
        409,
        "파일을 읽을 수 없습니다. 다른 프로그램이 파일을 쓰고 있지 않은지 확인한 뒤 다시 시도하세요.",
    )
    API_SERVER_BAD_RESPONSE = (502, "서버 응답을 알아볼 수 없습니다.")
