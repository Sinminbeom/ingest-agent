from http_contract.field_error import FieldError
from http_contract.invalid_request_exception import InvalidRequestException


class ClinicalUploadFileExtNotAllowedException(InvalidRequestException):
    def __init__(self) -> None:
        super().__init__([FieldError(field="filePath", reason="file_ext_not_allowed")])
