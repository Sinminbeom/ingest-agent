from typing import cast

from python_library.job.job import IJob
from python_library.logger.app_logger import AppLogger
from python_library.thread.queue_thread import QueueThread


class JobWorkerThread(QueueThread):
    JOB_WORKER = "JobWorker"
    POP_TIMEOUT_SEC = 0.5

    def __init__(self) -> None:
        super().__init__(JobWorkerThread.JOB_WORKER)

    def action(self) -> None:
        while not self.is_stop():
            job = cast(IJob, self.pop_shared_queue(self.name, self.POP_TIMEOUT_SEC))
            if job is None:
                continue
            try:
                job.execute()
            except Exception as e:  # noqa: BLE001 — 작업 하나의 예외로 작업 스레드가 죽으면 이후 업로드가 큐에 쌓이기만 한다
                AppLogger.instance().error(
                    f"Job failed : {type(job).__name__} \n {e!r}"
                )
