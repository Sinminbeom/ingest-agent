from http_contract.api_exception import ApiException
from response.error_code import ErrorCode


class BatchUploadInProgressException(ApiException):
    def __init__(self) -> None:
        super().__init__(ErrorCode.BATCH_UPLOAD_IN_PROGRESS)
