import httpx
import pytest
from jose import JWTError

import security.jwt.cognito_jwt_service as jwt_module
from http_contract.invalid_token_exception import InvalidTokenException
from http_contract.service_unavailable_exception import ServiceUnavailableException
from security.jwt.cognito_jwt_service import CognitoJwtService


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(CognitoJwtService, "_get_jwks", lambda self: {})
    return CognitoJwtService()


def _decoded_as(monkeypatch, payload: dict) -> None:
    monkeypatch.setattr(jwt_module.jwt, "decode", lambda *a, **k: payload)


def test_member_token_passes(service, monkeypatch):
    _decoded_as(
        monkeypatch, {"custom:member_id": "55555555-5555-4555-8555-555555555555"}
    )

    service.verify_access("token")


@pytest.mark.parametrize(
    "payload",
    [{}, {"custom:member_id": "not-a-uuid"}],
    ids=["no-member-id", "malformed-member-id"],
)
def test_token_without_member_id_is_rejected(service, monkeypatch, payload):
    # 서명이 맞아도 회원 토큰이 아니면(시스템용 토큰 등) 파일을 읽기 전에 막는다.
    _decoded_as(monkeypatch, payload)

    with pytest.raises(InvalidTokenException):
        service.verify_access("token")


class TestKeyRotation:
    @pytest.fixture
    def rotating(self, monkeypatch):
        # Cognito가 서명 키를 "new"로 바꾼 뒤의 상황. 처음 받은 키 목록에는 "old"만 있다.
        fetched = [{"keys": [{"kid": "old"}]}, {"keys": [{"kid": "new"}]}]
        calls = []

        def fetch(self):
            calls.append(1)
            return fetched[min(len(calls), len(fetched)) - 1]

        def decode(token, jwks, **kwargs):
            if not any(k["kid"] == "new" for k in jwks["keys"]):
                raise JWTError("Signature verification failed")
            return {"custom:member_id": "55555555-5555-4555-8555-555555555555"}

        monkeypatch.setattr(CognitoJwtService, "_fetch_jwks", fetch)
        monkeypatch.setattr(jwt_module.jwt, "decode", decode)
        monkeypatch.setattr(
            jwt_module.jwt, "get_unverified_header", lambda token: {"kid": "new"}
        )
        return calls

    def test_unknown_key_refetches_keys_once_and_passes(self, rotating, monkeypatch):
        clock = [0.0]
        monkeypatch.setattr(jwt_module.time, "monotonic", lambda: clock[0])
        service = CognitoJwtService()
        service._get_jwks()  # 기동 직후 받은 키 목록("old")

        clock[0] = CognitoJwtService.JWKS_REFRESH_MIN_INTERVAL_SEC + 1
        service.verify_access("token")
        service.verify_access("token")

        assert len(rotating) == 2

    def test_failed_refresh_also_waits_for_interval(self, monkeypatch):
        clock = [0.0]
        monkeypatch.setattr(jwt_module.time, "monotonic", lambda: clock[0])
        calls = []

        def fetch(self):
            calls.append(1)
            if len(calls) == 1:
                return {"keys": [{"kid": "old"}]}
            raise ServiceUnavailableException()

        monkeypatch.setattr(CognitoJwtService, "_fetch_jwks", fetch)
        monkeypatch.setattr(
            jwt_module.jwt,
            "decode",
            lambda *a, **k: (_ for _ in ()).throw(JWTError("bad signature")),
        )
        monkeypatch.setattr(
            jwt_module.jwt, "get_unverified_header", lambda token: {"kid": "new"}
        )
        service = CognitoJwtService()
        service._get_jwks()
        clock[0] = CognitoJwtService.JWKS_REFRESH_MIN_INTERVAL_SEC + 1

        with pytest.raises(ServiceUnavailableException):
            service.verify_access("token")
        with pytest.raises(InvalidTokenException):
            service.verify_access("token")

        assert len(calls) == 2

    def test_keys_are_not_refetched_within_interval(self, rotating, monkeypatch):
        service = CognitoJwtService()
        monkeypatch.setattr(jwt_module.time, "monotonic", lambda: 0.0)

        with pytest.raises(InvalidTokenException):
            service.verify_access("token")

        assert len(rotating) == 1


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="<html>proxy login</html>"),
        httpx.Response(200, json={"message": "no keys"}),
    ],
    ids=["html", "no-keys"],
)
def test_unreadable_jwks_is_service_unavailable(monkeypatch, response):
    response.request = httpx.Request("GET", "https://cognito.test/jwks.json")
    monkeypatch.setattr(jwt_module.httpx, "get", lambda *a, **k: response)

    with pytest.raises(ServiceUnavailableException):
        CognitoJwtService()._get_jwks()
