from functools import cache
from uuid import UUID

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from domain.auth_context import AuthContext
from http_contract.authentication_required_exception import (
    AuthenticationRequiredException,
)
from http_contract.common_error_code import CommonErrorCode
from http_contract.error_code_declaration import raises
from security.jwt.cognito_jwt_service import CognitoJwtService
from security.jwt.jwt_service import IJwtService

# HTTPBearer 기본 동작은 401 HTTPException이라 공통 변환기가 INTERNAL_ERROR로 바꾼다. 그래서 직접 판정해 AUTHENTICATION_REQUIRED를 낸다.
_bearer_scheme = HTTPBearer(auto_error=False)


@cache
def get_jwt_service() -> IJwtService:
    # 서명 키 목록(JWKS)을 인스턴스에 캐시하므로 앱 전체가 하나를 쓴다. 요청마다 만들면 요청마다 Cognito에서 키를 받는다.
    return CognitoJwtService()


@raises(CommonErrorCode.AUTHENTICATION_REQUIRED)
def get_bearer_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> str:
    if credentials is None:
        raise AuthenticationRequiredException()
    return credentials.credentials


@raises(CommonErrorCode.INVALID_TOKEN, CommonErrorCode.EXPIRED_TOKEN)
def get_auth_context(
    token: str = Depends(get_bearer_token),
    x_tenant_id: UUID = Header(..., alias="X-Tenant-Id"),
    jwt_service: IJwtService = Depends(get_jwt_service),
) -> AuthContext:
    # 조직 활성 구성원인지와 권한은 api-server가 판정한다. 여기서는 Cognito 토큰의 서명·만료만 본다.
    jwt_service.verify_access(token)
    return AuthContext(token=token, tenant_public_id=x_tenant_id)
