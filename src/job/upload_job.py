from collections.abc import Callable

from python_library.job.job import IJob

from job_container.batch_container import BatchContainer
from upload.file_upload import FileUploadRunner
from upload.presigned_uploader import PresignedUploader
from upload.upload_state import BatchUploadState, FileUploadState
from upload.upload_state_store import UploadStateStore


class UploadJob(IJob):
    def __init__(
        self,
        uploader: PresignedUploader,
        store: UploadStateStore,
        batch: BatchContainer,
        batch_state: BatchUploadState,
        file_state: FileUploadState,
        on_batch_uploaded: Callable[[], None],
        resume: bool = False,
    ) -> None:
        super().__init__()

        self.uploader = uploader
        self.store = store
        self.batch = batch
        self.batch_state = batch_state
        self.file_state = file_state
        self.on_batch_uploaded = on_batch_uploaded
        self.resume = resume

    @property
    def seq_id(self) -> str:
        return self.batch_state.seq_id

    @property
    def batch_public_id(self) -> str:
        return self.batch_state.batch_public_id

    @property
    def detail_file_public_id(self) -> str:
        return self.file_state.detail_file_public_id

    def _log_context(self) -> str:
        return (
            f"seq_id = {self.seq_id}, batch_public_id = {self.batch_public_id}, "
            f"detail_file_public_id = {self.detail_file_public_id}, "
            f"src_path = {self.file_state.src_path}, dst_url = {self.file_state.dst_url}"
        )

    def execute(self) -> None:
        try:
            self._upload()
        finally:
            if self.batch.complete_file(self.detail_file_public_id):
                self.on_batch_uploaded()

    def _upload(self) -> None:
        FileUploadRunner(self.uploader).upload(
            self.file_state,
            self.batch_state.expires_at,
            save=lambda: self.store.save(self.batch_state),
            resume=self.resume,
            log_context=self._log_context(),
        )
