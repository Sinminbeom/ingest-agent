from http_contract.api_exception import ApiException
from http_contract.common_error_code import CommonErrorCode


class AuthenticationRequiredException(ApiException):
    def __init__(self) -> None:
        super().__init__(CommonErrorCode.AUTHENTICATION_REQUIRED)
