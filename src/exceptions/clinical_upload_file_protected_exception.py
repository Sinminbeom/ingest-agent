from http_contract.field_error import FieldError
from http_contract.invalid_request_exception import InvalidRequestException


class ClinicalUploadFileProtectedException(InvalidRequestException):
    # 암호가 걸리면 내용을 열 수 없어 형식 오류와 따로 알린다.
    # 예) 열기 암호가 걸린 .xlsx, 통합문서 암호가 걸린 .xls

    def __init__(self) -> None:
        super().__init__([FieldError(field="filePath", reason="file_protected")])
