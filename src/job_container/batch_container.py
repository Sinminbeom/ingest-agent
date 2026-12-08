from threading import Lock

from job_container.job_container import JobContainer


class BatchContainer:
    # 마지막 파일이 끝나는 순간을 정확히 한 번 알린다.

    def __init__(self, batch_public_id: str) -> None:
        self.name: str = batch_public_id
        self.job: JobContainer = JobContainer()
        self._job_lock = Lock()

    @property
    def batch_public_id(self) -> str:
        return self.name

    def add_marker(self, detail_file_public_id: str) -> None:
        self.job.add_marker(detail_file_public_id)

    def mark_complete(self, detail_file_public_id: str) -> None:
        self.job.mark_complete(detail_file_public_id)

    def complete_file(self, detail_file_public_id: str) -> bool:
        # 업로드 스레드 여러 개가 동시에 끝나도 마지막 파일을 정확히 한 번만 알린다.
        with self._job_lock:
            self.job.mark_complete(detail_file_public_id)
            return self.job.is_all_completed()
