from abc import ABC, abstractmethod


class abApiServerCallException(RuntimeError, ABC):  # noqa: N801 — 추상 클래스 접두사 ab
    # detail은 로그에 쓰는 한 줄이다. is_final이 거짓이면 다시 보내면 통과할 수 있다.

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail

    @property
    @abstractmethod
    def is_final(self) -> bool: ...
