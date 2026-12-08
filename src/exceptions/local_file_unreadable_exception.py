from http_contract.api_exception import ApiException
from response.error_code import ErrorCode


class LocalFileUnreadableException(ApiException):
    def __init__(self) -> None:
        super().__init__(ErrorCode.LOCAL_FILE_UNREADABLE)
