import threading
import time
from typing import Any
from uuid import UUID

import httpx
from jose import ExpiredSignatureError, JWTError, jwt
from python_library.logger.app_logger import AppLogger

from config.project_config import ProjectConfig
from http_contract.expired_token_exception import ExpiredTokenException
from http_contract.invalid_token_exception import InvalidTokenException
from http_contract.service_unavailable_exception import ServiceUnavailableException
from security.jwt.jwt_service import IJwtService


class CognitoJwtService(IJwtService):
    # 서명 키를 모르는 토큰이 오면 키 목록을 다시 받는다. 키 교체는 드물어서, 잘못된 토큰마다 Cognito를 부르지 않게 간격을 둔다.
    JWKS_REFRESH_MIN_INTERVAL_SEC = 300.0

    def __init__(self) -> None:
        config = ProjectConfig.instance()
        self._jwks_url = (
            f"https://cognito-idp.{config.region_name}.amazonaws.com"
            f"/{config.cognito_user_pool_id}/.well-known/jwks.json"
        )
        self._jwks: dict | None = None
        self._jwks_fetched_at = 0.0
        self._jwks_lock = threading.Lock()

    def _get_jwks(self) -> dict:
        with self._jwks_lock:
            if self._jwks is None:
                self._jwks = self._fetch_jwks()
                self._jwks_fetched_at = time.monotonic()
            return self._jwks

    def _refresh_jwks(self) -> dict | None:
        with self._jwks_lock:
            elapsed = time.monotonic() - self._jwks_fetched_at
            if elapsed < self.JWKS_REFRESH_MIN_INTERVAL_SEC:
                return None
            # 실패한 시도도 간격에 넣는다. Cognito 장애 중에 모르는 kid가 올 때마다 다시 받지 않게 한다.
            self._jwks_fetched_at = time.monotonic()
            self._jwks = self._fetch_jwks()
            return self._jwks

    def _fetch_jwks(self) -> dict:
        try:
            resp = httpx.get(self._jwks_url, timeout=5.0)
            resp.raise_for_status()
            jwks = resp.json()
        except httpx.HTTPStatusError as e:
            # 4xx는 주소·설정이 틀린 것이라 500으로 둔다.
            if e.response.status_code < 500:
                raise
            AppLogger.instance().error(f"Cognito JWKS unavailable: {e!r}")
            raise ServiceUnavailableException() from e
        except httpx.TransportError as e:
            AppLogger.instance().error(f"Cognito JWKS unavailable: {e!r}")
            raise ServiceUnavailableException() from e
        except ValueError as e:
            # 프록시가 로그인 화면 같은 HTML을 200으로 돌려주는 경우. 설정 오류가 아니라 일시 장애로 본다.
            AppLogger.instance().error(f"Cognito JWKS unreadable: {e!r}")
            raise ServiceUnavailableException() from e
        if not isinstance(jwks, dict) or not isinstance(jwks.get("keys"), list):
            AppLogger.instance().error("Cognito JWKS without keys")
            raise ServiceUnavailableException()
        return jwks

    def verify_access(self, token: str) -> None:
        payload = self._decode(token)

        # 회원 토큰만 받는다. 회원 번호 값은 쓰지 않고, 있는지와 형식만 본다.
        try:
            UUID(payload["custom:member_id"])
        except Exception as e:
            raise InvalidTokenException() from e

    def _decode(self, token: str) -> dict[str, Any]:
        jwks = self._get_jwks()
        try:
            return self._decode_with(token, jwks)
        except InvalidTokenException:
            if self._knows_key_of(token, jwks):
                raise
            refreshed = self._refresh_jwks()
            if refreshed is None:
                raise
            return self._decode_with(token, refreshed)

    def _decode_with(self, token: str, jwks: dict) -> dict[str, Any]:
        try:
            return jwt.decode(
                token,
                jwks,
                algorithms=["RS256"],
                options={"verify_aud": False},
            )
        except ExpiredSignatureError as e:
            raise ExpiredTokenException() from e
        except JWTError as e:
            raise InvalidTokenException() from e

    def _knows_key_of(self, token: str, jwks: dict) -> bool:
        # 헤더를 읽을 수 없는 토큰은 키 목록을 다시 받아도 통과하지 못하므로 아는 것으로 본다.
        try:
            kid = jwt.get_unverified_header(token).get("kid")
        except JWTError:
            return True
        return any(key.get("kid") == kid for key in jwks.get("keys", []))
