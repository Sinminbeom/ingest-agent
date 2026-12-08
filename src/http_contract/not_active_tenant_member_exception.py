from http_contract.api_exception import ApiException
from http_contract.common_error_code import CommonErrorCode


class NotActiveTenantMemberException(ApiException):
    def __init__(self) -> None:
        super().__init__(CommonErrorCode.NOT_ACTIVE_TENANT_MEMBER)
