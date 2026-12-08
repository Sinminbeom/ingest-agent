from abc import ABC, abstractmethod


class IJwtService(ABC):
    @abstractmethod
    def verify_access(self, token: str) -> None:
        raise NotImplementedError
