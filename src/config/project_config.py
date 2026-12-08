import os
from enum import StrEnum

from python_library.configure.app_config import AppConfig

from config.version import resolve_version


class ProjectConfig(AppConfig):
    class Section(StrEnum):
        COMMON = "COMMON"
        ACQUISITION = "ACQUISITION"
        DEV = "DEV"
        PRD = "PRD"

    class CommonKey(StrEnum):
        PROJECT_NAME = "PROJECT_NAME"
        THREAD_COUNT = "THREAD_COUNT"
        REGION_NAME = "REGION_NAME"
        S3_SOURCE = "S3_SOURCE"

    class AcquisitionKey(StrEnum):
        SOFTWARE_NAME = "SOFTWARE_NAME"
        SOFTWARE_VERSION = "SOFTWARE_VERSION"
        MODE_CODE = "MODE_CODE"
        MODE_URL = "MODE_URL"

    class EnvKey(StrEnum):
        COGNITO_USER_POOL_ID = "COGNITO_USER_POOL_ID"
        S3_BUCKET = "S3_BUCKET"
        API_SERVER_BASE_URL = "API_SERVER_BASE_URL"

    def __init__(self) -> None:
        super().__init__()

        self.project_name: str = self.get_config(
            ProjectConfig.Section.COMMON,
            ProjectConfig.CommonKey.PROJECT_NAME,
        )
        # 버전은 conf가 아니라 pyproject.toml(개발) / VERSION 파일(배포)에서 읽는다.
        # conf는 업데이트 시 보존되어 self-update 후 옛 버전이 박히는 문제가 있었다.
        self.project_version: str = resolve_version()
        self.thread_count: int = int(
            self.get_config(
                ProjectConfig.Section.COMMON,
                ProjectConfig.CommonKey.THREAD_COUNT,
            )
        )
        self.region_name: str = self.get_config(
            ProjectConfig.Section.COMMON,
            ProjectConfig.CommonKey.REGION_NAME,
        )
        # bronze 공통 파티션 규칙의 source= 값 (예: ingest_agent)
        self.source: str = self.get_config(
            ProjectConfig.Section.COMMON,
            ProjectConfig.CommonKey.S3_SOURCE,
        )

        self.software_name: str = self.get_config(
            ProjectConfig.Section.ACQUISITION,
            ProjectConfig.AcquisitionKey.SOFTWARE_NAME,
        )
        self.software_version: str = self.get_config(
            ProjectConfig.Section.ACQUISITION,
            ProjectConfig.AcquisitionKey.SOFTWARE_VERSION,
        )
        self.mode_code: str = self.get_config(
            ProjectConfig.Section.ACQUISITION,
            ProjectConfig.AcquisitionKey.MODE_CODE,
        )
        self.mode_url: str = self.get_config(
            ProjectConfig.Section.ACQUISITION,
            ProjectConfig.AcquisitionKey.MODE_URL,
        )

        self.app_env: str = os.environ.get("APP_ENV", "dev")
        self._load_env_config()

    def _load_env_config(self) -> None:
        section = (
            ProjectConfig.Section.PRD
            if self.app_env == "prd"
            else ProjectConfig.Section.DEV
        )
        self.cognito_user_pool_id: str = self.get_config(
            section,
            ProjectConfig.EnvKey.COGNITO_USER_POOL_ID,
        )
        s3_bucket: str = self.get_config(
            section,
            ProjectConfig.EnvKey.S3_BUCKET,
        )
        self.s3_bucket: str = s3_bucket
        # source= 파티션은 tenant_public_id 하위에 오므로 root_path는 버킷까지만.
        self.root_path: str = f"/{s3_bucket}/"
        self.api_server_base_url: str = self.get_config(
            section,
            ProjectConfig.EnvKey.API_SERVER_BASE_URL,
        )
