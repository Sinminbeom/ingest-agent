from http_contract.camel_model import CamelModel


class Deleted(CamelModel):
    """단건 삭제 결과. 지울 대상이 없었거나 볼 수 없으면 ``deleted``가 false다.

    (함께 알릴 값이 있으면 이 모델을 상속해 칸을 더한다.)
    """

    deleted: bool
