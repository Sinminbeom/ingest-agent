from http_contract.field_error import FieldError
from http_contract.invalid_request_exception import InvalidRequestException


class ClinicalUploadFileTooLargeException(InvalidRequestException):
    # S3 객체 상한(5TiB)을 넘거나, xlsx를 풀었을 때 검사 상한을 넘는다.
    def __init__(self) -> None:
        super().__init__([FieldError(field="filePath", reason="file_too_large")])
