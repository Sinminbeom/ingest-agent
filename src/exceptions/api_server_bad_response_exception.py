from exceptions.api_server_call_exception import abApiServerCallException


class ApiServerBadResponseException(abApiServerCallException):
    @property
    def is_final(self) -> bool:
        # 2xx로 답했으니 서버가 이미 처리했을 수 있다. 다시 보내지 않는다.
        return True
