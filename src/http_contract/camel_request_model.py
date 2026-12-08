from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class CamelRequestModel(BaseModel):
    """요청 본문·Form 모델. camelCase 칸 이름만 받는다.

    (파이썬 이름(snake) 키는 모르는 칸이다. 기본은 무시하고, 그 칸이 필수면 빠진 칸으로 400이다.
    단, ``extra="forbid"`` 모델은 모르는 칸 자체로 400이다.)
    """

    model_config = ConfigDict(alias_generator=to_camel)
