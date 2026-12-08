from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ClinicalUploadCommand:
    hospital_public_id: str
    project_public_id: str
    contract_key: str
    contract_version: int
    file_path: str
    # UTC ISO 8601(…Z)
    source_last_modified_at: str
