from __future__ import annotations

from clinical.clinical_upload_state import ClinicalUploadState
from upload.json_state_store import JsonStateStore


class ClinicalUploadStateStore(JsonStateStore[ClinicalUploadState]):
    DEFAULT_DIR = "./state/clinical-upload"

    def __init__(self, dir_path: str = DEFAULT_DIR) -> None:
        super().__init__(dir_path, ClinicalUploadState.from_dict)
