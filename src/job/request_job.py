import json
from collections.abc import Callable
from typing import Any

from python_library.job.job import IJob
from python_library.logger.app_logger import AppLogger

from exceptions.api_server_call_exception import abApiServerCallException
from meta.api_server_client import ApiServerClient
from meta.status_meta import StatusMeta
from upload.upload_state import BatchUploadState
from upload.upload_state_store import UploadStateStore
from utils.time_util import TimeUtil


class RequestJob(IJob):
    # meta.json은 api-server가 쓴다. agent는 결과 보고에 그 재료(meta)만 싣는다.

    META_RECOVERY_LOG = "META_RECOVERY"
    # 이전 보고가 응답만 잃고 서버에 닿았다면 다시 보낼 때 이 code로 거절된다. 복구가 필요 없을 수 있다.
    ALREADY_FINAL_CODES = frozenset({"BATCH_STATUS_TRANSITION_NOT_ALLOWED"})

    def __init__(
        self,
        api_server: ApiServerClient,
        store: UploadStateStore,
        batch_state: BatchUploadState,
        release: Callable[[], None],
    ) -> None:
        super().__init__()
        self.api_server = api_server
        self.store = store
        self.batch_state = batch_state
        self.batch_public_id = batch_state.batch_public_id
        self.release = release

    def execute(self) -> None:
        try:
            self._execute()
        except Exception as e:  # noqa: BLE001 — 응답 뒤 작업이라 어떤 실패든 로그로 넘긴다
            AppLogger.instance().error(
                f"Request finalize failed : batch_public_id = {self.batch_public_id} \n {e}"
            )
        finally:
            self.release()

    def _execute(self) -> None:
        status, meta = self._confirm_report()
        try:
            self.api_server.update_batch_status(self.batch_public_id, status, meta)
        except abApiServerCallException as e:
            if not e.is_final:
                # 상태 파일을 남겨 주기적 재시도·다음 기동 때 같은 본문으로 다시 보고한다. 본문은 그때 다시 보내므로 로그에 남기지 않는다.
                AppLogger.instance().warning(
                    f"Status report kept for retry : batch_public_id = {self.batch_public_id} \n {e.detail}"
                )
                return
            # meta가 서버에 닿지 못한 채 끝났다. 운영자가 이 본문으로 meta.json을 복구할 수 있게 남긴다.
            self._log_meta_recovery(status, meta, e.detail, self._possibly_delivered(e))
        self.store.delete(self.batch_public_id)

    def _confirm_report(self) -> tuple[str, dict[str, Any]]:
        if self.batch_state.meta is None:
            self.batch_state.meta = StatusMeta.build(self.batch_state)
            self.store.save(self.batch_state)
        return StatusMeta.batch_status_of(self.batch_state), self.batch_state.meta

    def _possibly_delivered(self, error: abApiServerCallException) -> bool:
        return getattr(error, "code", None) in self.ALREADY_FINAL_CODES

    def _log_meta_recovery(
        self,
        status: str,
        meta: dict[str, Any],
        error: str,
        possibly_delivered: bool,
    ) -> None:
        # 상태 토큰·URL은 넣지 않는다.
        record = {
            "tenant_public_id": self.batch_state.tenant_public_id,
            "batch_public_id": self.batch_public_id,
            "status": status,
            "failed_at": TimeUtil.now_iso(),
            "error": error,
            "possibly_delivered": possibly_delivered,
            "meta": meta,
        }
        AppLogger.instance().error(
            f"{self.META_RECOVERY_LOG} {json.dumps(record, ensure_ascii=False)}"
        )
