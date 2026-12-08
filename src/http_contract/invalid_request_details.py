from http_contract.camel_model import CamelModel
from http_contract.field_error import FieldError


class InvalidRequestDetails(CamelModel):
    field_errors: list[FieldError]
