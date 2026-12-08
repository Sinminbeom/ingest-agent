from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from upload.file_checksum import FileChecksums


class UploadPlanRequestUtil:
    # api-server와 같은 값이어야 한다. 서버가 크기로 방식을 정하고 범위 밖 요청을 거절한다.
    MULTIPART_THRESHOLD = 100 * 1024 * 1024  # 미만은 단일 PUT, 이상은 멀티파트
    DEFAULT_PART_SIZE = 100 * 1024 * 1024
    MAX_PART_SIZE = 5 * 1024**3
    MAX_OBJECT_SIZE = 5 * 1024**4
    # 계획 응답은 URL마다 약 1KB라 API Gateway 본문 한도(10MB)와 응답 대기(30초) 안에 들도록
    # 요청 하나의 URL·파일 수를 묶는다.
    MAX_URLS_PER_REQUEST = 2_000
    MAX_FILES_PER_REQUEST = 100

    CHECKSUM_ALGORITHM = "CRC64NVME"

    @classmethod
    def part_size_for(cls, size: int) -> int | None:
        # 파일 하나의 조각 수가 요청 하나의 URL 상한을 넘지 않도록 조각을 키운다.
        if size > cls.MAX_OBJECT_SIZE:
            raise ValueError(
                f"File exceeds S3 max object size ({cls.MAX_OBJECT_SIZE}): {size}"
            )
        if size < cls.MULTIPART_THRESHOLD:
            return None
        part_size = max(cls.DEFAULT_PART_SIZE, -(-size // cls.MAX_URLS_PER_REQUEST))
        return min(part_size, cls.MAX_PART_SIZE)

    @classmethod
    def checksum_fields(cls, size: int, checksums: FileChecksums) -> dict[str, Any]:
        # 방식에 없는 키는 null로 보내도 서버가 거절한다.
        body: dict[str, Any] = {"size": size, "sha256": checksums.sha256}
        if checksums.part_size is None:
            return body
        body.update(
            {
                "checksumAlgorithm": cls.CHECKSUM_ALGORITHM,
                "partSize": checksums.part_size,
                "partChecksums": [
                    {"partNumber": n, "value": value}
                    for n, value in enumerate(checksums.part_crc64, start=1)
                ],
                "checksum": checksums.crc64,
            }
        )
        return body

    @classmethod
    def split_requests(
        cls, files: list[UploadPlanFileRequest]
    ) -> list[list[UploadPlanFileRequest]]:
        groups: list[list[UploadPlanFileRequest]] = []
        current: list[UploadPlanFileRequest] = []
        urls = 0
        for file in files:
            if current and (
                len(current) == cls.MAX_FILES_PER_REQUEST
                or urls + file.url_count > cls.MAX_URLS_PER_REQUEST
            ):
                groups.append(current)
                current, urls = [], 0
            current.append(file)
            urls += file.url_count
        if current:
            groups.append(current)
        return groups


@dataclass(frozen=True)
class UploadPlanFileRequest:
    detail_file_public_id: str
    size: int
    checksums: FileChecksums

    @property
    def url_count(self) -> int:
        return len(self.checksums.part_crc64) or 1

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "batchDetailFilePublicId": self.detail_file_public_id,
            **UploadPlanRequestUtil.checksum_fields(self.size, self.checksums),
        }
