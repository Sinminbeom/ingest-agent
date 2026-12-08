from meta.clinical_upload_plan import ClinicalUploadPlan, ClinicalUploadPlanRequest
from upload.file_checksum import FileChecksums
from upload.upload_plan import UploadMode


def _request(checksums: FileChecksums) -> ClinicalUploadPlanRequest:
    return ClinicalUploadPlanRequest(
        clinical_ingest_batch_public_id="b-1",
        hospital_public_id="h",
        project_public_id="p",
        contract_key="omop-visit-v1",
        contract_version=3,
        file_name="visit.xls",
        file_ext="tsv",
        source_last_modified_at="2026-09-21T04:36:00.000Z",
        size=25,
        checksums=checksums,
    )


def test_single_request_body():
    body = _request(FileChecksums(sha256="s" * 44)).to_api_dict()

    # 배치 id는 본문이 아니라 경로로 보낸다.
    assert body == {
        "hospitalPublicId": "h",
        "projectPublicId": "p",
        "contractKey": "omop-visit-v1",
        "contractVersion": 3,
        "fileName": "visit.xls",
        "fileExt": "tsv",
        "sourceLastModifiedAt": "2026-09-21T04:36:00.000Z",
        "file": {"size": 25, "sha256": "s" * 44},
    }


def test_plan_response_reads_upload_without_detail_file_id():
    plan = ClinicalUploadPlan.from_api_dict(
        {
            "clinicalIngestBatchPublicId": "b",
            "expiresAt": "2026-10-07T04:36:00.000Z",
            "statusToken": "eyJ",
            "upload": {
                "key": "tenant_public_id=t/source=clinical_ingest/x.xlsx",
                "mode": "SINGLE",
                "url": "https://s3.test/x?sig",
                "headers": {"x-amz-checksum-sha256": "s"},
            },
        }
    )

    assert plan.clinical_ingest_batch_public_id == "b"
    assert plan.upload.mode == UploadMode.SINGLE
    assert plan.upload.detail_file_public_id is None
    assert plan.upload.headers == {"x-amz-checksum-sha256": "s"}
