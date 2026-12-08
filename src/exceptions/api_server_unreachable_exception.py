from exceptions.api_server_call_exception import abApiServerCallException


class ApiServerUnreachableException(abApiServerCallException):
    @property
    def is_final(self) -> bool:
        return False
