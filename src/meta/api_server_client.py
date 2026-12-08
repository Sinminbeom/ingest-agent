from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

import httpx
from python_library.logger.app_logger import AppLogger

from exceptions.api_server_bad_response_exception import ApiServerBadResponseException
from exceptions.api_server_call_exception import abApiServerCallException
from exceptions.api_server_error_exception import ApiServerErrorException
from exceptions.api_server_unreachable_exception import ApiServerUnreachableException
from meta.clinical_upload_plan import ClinicalUploadPlan, ClinicalUploadPlanRequest
from meta.status_meta import StatusMeta
from upload.upload_plan import UploadPlan
from upload.upload_plan_request import UploadPlanFileRequest

_T = TypeVar("_T")


@dataclass(frozen=True)
class DetailFileInfo:
    detail_file_public_id: str
    data_file_path: str | None
    is_masked: bool


class ApiServerClient:
    # 실험 upload-plan은 파일·파트 수에 비례해 프리사인드 URL을 일괄 서명하므로
    # 응답까지 오래 걸릴 수 있다 — 읽기 타임아웃을 넉넉히 잡는다.
    TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=60.0, pool=10.0)
    # 임상 업로드 계획은 화면이 기다리는 시작 요청 안에서 최대 3번 보낸다. 셋을 합쳐도 화면 타임아웃 안에 들게 짧게 잡는다.
    CLINICAL_PLAN_TIMEOUT = httpx.Timeout(
        connect=10.0, read=30.0, write=30.0, pool=10.0
    )
    # 상태 보고는 가볍다. 서버가 멈췄을 때 보고 하나가 결과 보고 스레드를 오래 잡지 않게 짧게 잡는다.
    REPORT_TIMEOUT = httpx.Timeout(connect=10.0, read=30.0, write=30.0, pool=10.0)
    # 다시 보내도 서버가 한 번만 처리하는 요청만 재시도한다: 상태 보고, 배치 id를 경로에 실은 임상 업로드 계획 요청.
    MAX_ATTEMPTS = 3
    BACKOFF_SECONDS = 1.0

    _shared_client: httpx.Client | None = None
    _shared_lock = threading.Lock()

    def __init__(self, base_url: str, token: str, tenant_public_id: str) -> None:
        self._base_url = base_url
        self._token = token
        self._tenant_public_id = tenant_public_id
        self._client = self._shared()

    @classmethod
    def _shared(cls) -> httpx.Client:
        # httpx.Client는 스레드 세이프 — 토큰은 요청마다 헤더로 넣으므로 하나를 공유한다.
        with cls._shared_lock:
            if cls._shared_client is None:
                cls._shared_client = httpx.Client(timeout=cls.TIMEOUT)
            return cls._shared_client

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._token}",
            "X-Tenant-Id": self._tenant_public_id,
        }

    def get_detail_files(self, batch_public_id: str) -> list[DetailFileInfo]:
        path = f"/batches/{batch_public_id}"
        data = self._request("GET", path, params={"expand": "detailFiles"})
        return self._parse(
            "GET",
            path,
            lambda: [
                DetailFileInfo(
                    detail_file_public_id=str(item["publicId"]),
                    data_file_path=self._optional_str(item.get("dataFilePath")),
                    is_masked=bool(item.get("isMasked", False)),
                )
                for item in data["detailFiles"]
            ],
        )

    def create_upload_plan(
        self, batch_public_id: str, files: list[UploadPlanFileRequest]
    ) -> UploadPlan:
        # 요청 하나의 파일·URL 수 상한은 부르는 쪽이 지킨다(UploadPlanRequestUtil.split_requests).
        path = f"/batches/{batch_public_id}/upload-plan"
        data = self._request("POST", path, {"files": [f.to_api_dict() for f in files]})
        return self._parse("POST", path, lambda: UploadPlan.from_api_dict(data))

    def mark_batch_running(self, batch_public_id: str) -> None:
        # 실험 시작은 실패를 바로 화면에 알린다. 사용자가 다시 누르면 RUNNING부터 다시 보내므로 재시도하지 않는다.
        self._request(
            "PUT",
            f"/batches/{batch_public_id}/status",
            {"status": StatusMeta.STATUS_RUNNING},
            timeout=self.REPORT_TIMEOUT,
        )

    def update_batch_status(
        self, batch_public_id: str, status: str, meta: dict[str, Any] | None = None
    ) -> None:
        body: dict[str, Any] = {"status": status}
        if meta is not None:
            body["meta"] = meta
        self._send_with_retry(
            "PUT",
            f"/batches/{batch_public_id}/status",
            body,
            timeout=self.REPORT_TIMEOUT,
        )

    def create_clinical_upload_plan(
        self, request: ClinicalUploadPlanRequest
    ) -> ClinicalUploadPlan:
        path = f"/clinical-ingest-batches/{request.clinical_ingest_batch_public_id}"
        data = self._send_with_retry(
            "PUT", path, request.to_api_dict(), timeout=self.CLINICAL_PLAN_TIMEOUT
        )
        return self._parse("PUT", path, lambda: ClinicalUploadPlan.from_api_dict(data))

    def update_clinical_upload_status(
        self, batch_public_id: str, status: str, fields: dict[str, Any] | None = None
    ) -> None:
        body: dict[str, Any] = {"status": status, **(fields or {})}
        self._send_with_retry(
            "PUT",
            f"/clinical-ingest-batches/{batch_public_id}/upload-status",
            body,
            timeout=self.REPORT_TIMEOUT,
        )

    def _send_with_retry(
        self,
        method: str,
        path: str,
        body: dict[str, Any],
        timeout: httpx.Timeout = TIMEOUT,
    ) -> Any:
        for attempt in range(1, self.MAX_ATTEMPTS + 1):
            try:
                return self._request(method, path, body, timeout)
            except abApiServerCallException as e:
                if e.is_final or attempt == self.MAX_ATTEMPTS:
                    raise
                AppLogger.instance().warning(
                    f"api-server request failed (attempt {attempt}/{self.MAX_ATTEMPTS}) : {e.detail}"
                )
                time.sleep(self.BACKOFF_SECONDS * attempt)

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        timeout: httpx.Timeout = TIMEOUT,
        params: dict[str, str] | None = None,
    ) -> Any:
        url = f"{self._base_url}{path}"
        try:
            response = self._client.request(
                method,
                url,
                headers=self._headers(),
                json=body,
                params=params,
                timeout=timeout,
            )
        except httpx.TransportError as e:
            raise ApiServerUnreachableException(f"{method} {path}: {e!r}") from e
        except httpx.RequestError as e:
            # 응답 압축이 깨졌거나 리다이렉트가 끝나지 않는 등 닿기는 했지만 알아볼 수 없는 응답이다.
            raise ApiServerBadResponseException(f"{method} {path}: {e!r}") from e
        if response.status_code >= 400:
            error = self._api_server_error(method, path, response)
            # 프론트에 넘기는 오류 본문에는 agent traceId가 실리므로 api-server traceId는 여기서 남긴다.
            AppLogger.instance().warning(f"api-server error : {error.detail}")
            raise error
        # api-server 성공 응답은 {timestamp, status, data}로 감싸 오므로 data만 꺼낸다.
        return self._parse(method, path, lambda: response.json()["data"])

    def _api_server_error(
        self, method: str, path: str, response: httpx.Response
    ) -> ApiServerErrorException:
        try:
            parsed = response.json()
        except ValueError:
            parsed = None
        # API Gateway는 {"message": ...}로 거절한다. code가 있어야 api-server의 오류 본문이다.
        gateway_message: str | None = None
        if isinstance(parsed, dict) and isinstance(parsed.get("code"), str):
            code: str | None = parsed["code"]
            cause = f"{code} traceId={parsed.get('traceId')}"
        else:
            code = None
            cause = response.text[:200]
            if isinstance(parsed, dict) and isinstance(parsed.get("message"), str):
                gateway_message = parsed["message"]
        return ApiServerErrorException(
            response.status_code,
            code,
            f"{method} {path} -> {response.status_code} {cause}".rstrip(),
            gateway_message=gateway_message,
        )

    def _optional_str(self, value: object) -> str | None:
        return None if value is None else str(value)

    def _parse(self, method: str, path: str, read: Callable[[], _T]) -> _T:
        # 게이트웨이·프록시가 2xx로 HTML을 주거나 칸이 빠진 본문은 agent 잘못이 아니므로 502로 알린다.
        try:
            return read()
        except (ValueError, KeyError, TypeError) as e:
            error = ApiServerBadResponseException(f"{method} {path}: {e!r}")
            AppLogger.instance().warning(f"api-server bad response : {error.detail}")
            raise error from e
