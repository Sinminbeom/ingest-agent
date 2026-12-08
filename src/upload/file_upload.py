from __future__ import annotations

from collections.abc import Callable

from python_library.logger.app_logger import AppLogger

from upload.presigned_uploader import PresignedUploader
from upload.upload_errors import PermanentUploadError, fail_code_of
from upload.upload_state import FileUploadState
from utils.time_util import TimeUtil


class FileUploadRunner:
    def __init__(self, uploader: PresignedUploader) -> None:
        self._uploader = uploader

    def upload(
        self,
        file_state: FileUploadState,
        expires_at: str,
        save: Callable[[], None],
        resume: bool,
        log_context: str,
    ) -> None:
        # 실패는 던지지 않고 file_state에 남긴다. 결과 보고가 파일별 실패를 그대로 싣는다.
        try:
            AppLogger.instance().info(f"Upload start : {log_context}")
            file_state.mark_detected()
            save()
            if TimeUtil.is_past(expires_at):
                raise PermanentUploadError(f"Upload plan expired at {expires_at}")
            self._uploader.upload_file(file_state, save_progress=save, resume=resume)
            file_state.mark_uploaded()
            save()
            AppLogger.instance().info(f"Upload end : {log_context}")
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 파일 상태에 기록한다
            code, retryable = fail_code_of(e)
            # 보고에 싣는 오류 메시지는 비어 있으면 안 된다.
            file_state.mark_failed(code, str(e) or type(e).__name__, retryable)
            save()
            AppLogger.instance().error(
                f"Upload failed : {log_context}, retryable = {retryable} \n {e}"
            )
