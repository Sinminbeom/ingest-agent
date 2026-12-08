from __future__ import annotations

import json
import os
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

from python_library.logger.app_logger import AppLogger


class IPersistedState(ABC):
    # 구현체(dataclass)의 필드로 채운다. 상태 파일 이름이 된다.
    batch_public_id: str

    @abstractmethod
    def to_dict(self) -> dict[str, Any]: ...


class StateFileUnreadableError(RuntimeError):
    pass


class JsonStateStore[T: IPersistedState]:
    # 파트 완료마다 저장되므로 tmp 파일에 쓴 뒤 os.replace로 원자 교체한다.
    # 저장 도중 전원이 나가도 직전 스냅샷이 남는다.

    READ_ATTEMPTS = 3
    READ_RETRY_SECONDS = 0.1

    def __init__(self, dir_path: str, from_dict: Callable[[dict[str, Any]], T]) -> None:
        self._dir_path = dir_path
        self._from_dict = from_dict
        self._lock = threading.Lock()

    def _path(self, batch_public_id: str) -> str:
        return os.path.join(self._dir_path, f"{batch_public_id}.json")

    def save(self, state: T) -> None:
        with self._lock:
            os.makedirs(self._dir_path, exist_ok=True)
            path = self._path(state.batch_public_id)
            tmp_path = f"{path}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(state.to_dict(), f, ensure_ascii=False)
                # 이름을 바꾸기 전에 디스크에 내려야 전원이 나가도 빈 파일이 남지 않는다.
                f.flush()
                os.fsync(f.fileno())
            self._retry_while_locked(lambda: os.replace(tmp_path, path))

    # strict는 "없음"과 "있는데 지금 읽지 못함"을 나눈다. 새 업로드를 막을지 정하는 곳은 읽지 못한 파일을 없는 것으로 보면
    # 진행 중인 배치를 놓쳐 같은 파일을 두 배치로 올린다. 주기적 재시도는 다음 차례에 다시 읽으면 되므로 건너뛴다.
    def load(self, batch_public_id: str, strict: bool = False) -> T | None:
        path = self._path(batch_public_id)
        if not os.path.isfile(path):
            return None
        return self._read(path, strict)

    def load_all(self, strict: bool = False) -> list[T]:
        if not os.path.isdir(self._dir_path):
            return []
        states: list[T] = []
        for name in sorted(os.listdir(self._dir_path)):
            if not name.endswith(".json"):
                continue
            state = self._read(os.path.join(self._dir_path, name), strict)
            if state is not None:
                states.append(state)
        return states

    def delete(self, batch_public_id: str) -> None:
        with self._lock:
            path = self._path(batch_public_id)
            if os.path.isfile(path):
                self._retry_while_locked(lambda: os.remove(path))

    def _retry_while_locked(self, action: Callable[[], None]) -> None:
        # Windows는 다른 프로그램(백신·백업)이 연 파일을 바꾸거나 지우지 못한다. 잠깐 기다렸다 다시 해 본다.
        for attempt in range(1, self.READ_ATTEMPTS + 1):
            try:
                action()
                return
            except PermissionError:
                if attempt == self.READ_ATTEMPTS:
                    raise
                time.sleep(self.READ_RETRY_SECONDS * attempt)

    def _read(self, path: str, strict: bool) -> T | None:
        for attempt in range(1, self.READ_ATTEMPTS + 1):
            try:
                # 읽는 동안 잠근다. Windows에서 우리가 연 파일은 저장(os.replace)·삭제가 실패한다.
                # 다시 읽기를 기다리는 동안에는 잠금을 풀어 업로드 스레드의 파트별 저장을 막지 않는다.
                with self._lock, open(path, encoding="utf-8") as f:
                    return self._from_dict(json.load(f))
            except FileNotFoundError:
                # 목록을 읽은 뒤 지워졌다(보고가 끝난 배치).
                return None
            except OSError as e:
                # 백신·백업 프로그램이 잠깐 잡고 있을 수 있다. 바로 없는 것으로 보면 같은 파일을 두 배치로 올릴 수 있어 다시 읽어 본다.
                if attempt == self.READ_ATTEMPTS:
                    AppLogger.instance().error(
                        f"Upload state file unreadable: {path} \n {e}"
                    )
                    if strict:
                        raise StateFileUnreadableError(path) from e
                    return None
                time.sleep(self.READ_RETRY_SECONDS * attempt)
            except (
                json.JSONDecodeError,
                KeyError,
                ValueError,
                TypeError,
                AttributeError,
            ) as e:
                # 깨진 스냅샷은 건너뛴다. 파일 하나 때문에 다른 배치의 시작·재개와 agent 기동이 막히지 않게 한다.
                AppLogger.instance().error(f"Broken upload state file: {path} \n {e}")
                return None
        return None
