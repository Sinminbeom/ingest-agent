from exceptions.api_server_call_exception import abApiServerCallException


class ApiServerErrorException(abApiServerCallException):
    # code는 api-server 오류 본문의 code다. API Gateway가 직접 거절해 본문에 code가 없으면 None이고,
    # 그때 게이트웨이가 준 message를 gateway_message에 둔다.

    # 다시 보내면 통과할 수 있는 응답. 나머지 4xx는 서버의 최종 판정이다.
    RETRYABLE_STATUSES = frozenset({408, 429})
    # REST API 게이트웨이는 없는 경로·메서드에 인증 오류처럼 보이는 이 문구로 403을 준다.
    ROUTE_MISSING_MESSAGE = "Missing Authentication Token"

    def __init__(
        self,
        status_code: int,
        code: str | None,
        detail: str,
        gateway_message: str | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.gateway_message = gateway_message

    @property
    def route_missing(self) -> bool:
        # agent와 api-server의 배포 순서가 어긋나 경로가 아직 없다. 토큰 문제가 아니다.
        if self.code is not None:
            return False
        return self.status_code == 404 or (
            self.status_code == 403
            and self.gateway_message == self.ROUTE_MISSING_MESSAGE
        )

    @property
    def is_final(self) -> bool:
        if self.route_missing:
            # 서버가 새 경로를 배포하면 통과한다. 보고를 버리지 않고 남겨 다시 보낸다.
            return False
        return (
            self.status_code < 500 and self.status_code not in self.RETRYABLE_STATUSES
        )
