from __future__ import annotations

from upload.json_state_store import JsonStateStore
from upload.upload_state import BatchUploadState


class UploadStateStore(JsonStateStore[BatchUploadState]):
    DEFAULT_DIR = "./state/upload"

    def __init__(self, dir_path: str = DEFAULT_DIR) -> None:
        super().__init__(dir_path, BatchUploadState.from_dict)
