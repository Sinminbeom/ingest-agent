from __future__ import annotations

import json
import os
import threading


class ClinicalBatchIdStore:
    # 계획 요청이 서버에 닿은 뒤 응답만 잃었을 때, 같은 내용으로 다시 시작하면 같은 id로 보내야
    # 서버가 배치 행을 새로 만들지 않고 처음 행의 계획을 다시 준다. 그래서 계획을 받을 때까지 id를 남긴다.

    DEFAULT_PATH = "./state/clinical-batch-ids.json"

    def __init__(self, path: str = DEFAULT_PATH) -> None:
        self._path = path
        self._lock = threading.Lock()

    def find(self, key: str, fingerprint: str) -> str | None:
        with self._lock:
            try:
                entry = self._read().get(key)
            except (OSError, ValueError):
                # 읽지 못하면 남긴 id가 없는 것과 같다. 새 id로 보내면 최악에도 배치 행이 하나 더 생길 뿐이다.
                return None
        # 요청 내용(파일·병원·프로젝트·계약)이 바뀌었으면 서버의 처음 행과 맞지 않으므로 새 id를 쓴다.
        if not isinstance(entry, dict) or entry.get("fingerprint") != fingerprint:
            return None
        batch_public_id = entry.get("batchPublicId")
        return batch_public_id if isinstance(batch_public_id, str) else None

    def remember(self, key: str, fingerprint: str, batch_public_id: str) -> None:
        with self._lock:
            entries = self._read_for_update()
            entries[key] = {
                "fingerprint": fingerprint,
                "batchPublicId": batch_public_id,
            }
            self._write(entries)

    def forget(self, key: str) -> None:
        with self._lock:
            entries = self._read_for_update()
            if entries.pop(key, None) is not None:
                self._write(entries)

    def _read(self) -> dict[str, dict[str, str]]:
        # 읽기 실패를 빈 목록으로 보지 않는다. 그대로 덮어쓰면 다른 파일의 id까지 지워진다.
        if not os.path.isfile(self._path):
            return {}
        with open(self._path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}

    def _read_for_update(self) -> dict[str, dict[str, str]]:
        try:
            return self._read()
        except ValueError:
            # 깨진 파일(JSON·UTF-8 오류)은 고칠 수 없다. 옆에 남겨 두고 새로 시작한다.
            os.replace(self._path, f"{self._path}.broken")
            return {}

    def _write(self, entries: dict[str, dict[str, str]]) -> None:
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        tmp_path = f"{self._path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, self._path)
