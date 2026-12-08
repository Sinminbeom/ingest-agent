from http_contract.field_error import FieldError
from http_contract.invalid_request_exception import InvalidRequestException


class ClinicalUploadFileContentInvalidException(InvalidRequestException):
    # 확장자는 허용 목록에 있지만 내용이 그 형식이 아닌 경우다.
    # 예) 빈 파일, 확장자만 .xlsx로 바꾼 csv, 손상된 파일, 내용이 HTML인 .xls, 문서보안(DRM)이 걸린 파일

    def __init__(self) -> None:
        super().__init__([FieldError(field="filePath", reason="file_content_invalid")])
