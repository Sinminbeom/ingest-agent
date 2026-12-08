from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    """요청·응답 본문 모델. 칸 이름은 camelCase다.

    (응답 OAS에서는 기본값이 있는 칸도 필수다. 값이 없어도 키를 싣고 null로 보내기 때문이다.)
    """

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        json_schema_serialization_defaults_required=True,
    )
