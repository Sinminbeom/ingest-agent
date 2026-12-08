from http_contract.api_exception import ApiException
from response.error_code import ErrorCode


class ClinicalUploadInProgressException(ApiException):
    def __init__(self) -> None:
        super().__init__(ErrorCode.CLINICAL_UPLOAD_IN_PROGRESS)
