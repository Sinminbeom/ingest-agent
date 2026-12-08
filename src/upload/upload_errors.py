from __future__ import annotations


class UploadError(RuntimeError):
    CODE = "FAIL_UPLOAD"

    def __init__(self, msg: str, retryable: bool) -> None:
        super().__init__(msg)
        self.retryable = retryable


class RetryableUploadError(UploadError):
    # 일시 장애(네트워크 단절, 5xx, 429 등). 재개 시 이어 올릴 수 있다.

    CODE = "FAIL_UPLOAD_RETRYABLE"

    def __init__(self, msg: str) -> None:
        super().__init__(msg, retryable=True)


class PermanentUploadError(UploadError):
    # 같은 계획으로 다시 시도해도 성공할 수 없는 실패(서명 불일치, 계획 만료 등).

    def __init__(self, msg: str) -> None:
        super().__init__(msg, retryable=False)


class ChecksumMismatchError(PermanentUploadError):
    # BadDigest. 전송 중 손상이면 다시 보내 회복되지만, 원본이 바뀌었으면 계속 틀린다.

    CODE = "CHECKSUM_MISMATCH"


def fail_code_of(error: Exception) -> tuple[str, bool]:
    # 돌려주는 값: (보고용 코드, 재시도 가능 여부)
    if isinstance(error, ChecksumMismatchError):
        return ChecksumMismatchError.CODE, False
    if isinstance(error, UploadError) and error.retryable:
        return RetryableUploadError.CODE, True
    return UploadError.CODE, False
