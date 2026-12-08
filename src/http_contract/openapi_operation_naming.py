from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from enum import Enum

from fastapi import FastAPI
from fastapi.routing import APIRoute


class OpenApiOperationNaming:
    """OAS 작업마다 operationId와 태그를 정한다.

    - operationId: 라우트 함수 이름. 서버 안에서 겹치면 앱을 만들 때 실패한다
    - 태그: 기준 경로 다음 첫 조각(``<기준 경로>/customers/{id}`` → ``customers``)
    """

    @classmethod
    def install(cls, app: FastAPI, base_paths: Sequence[str]) -> None:
        """라우트마다 operationId와 태그를 정한다.

        (라우트를 모두 더한 뒤에 부른다. ``base_paths``는 태그를 뽑기 전에 떼어 낼 경로다.)
        """
        routes = [
            route
            for route in app.routes
            if isinstance(route, APIRoute) and route.include_in_schema
        ]
        counts = Counter(route.name for route in routes)
        duplicated = sorted(name for name, count in counts.items() if count > 1)
        if duplicated:
            raise ValueError(f"라우트 함수 이름이 겹친다: {duplicated}")
        ordered_base_paths = sorted(base_paths, key=len, reverse=True)
        for route in routes:
            route.operation_id = route.name
            tags: list[str | Enum] = [cls._extract_tag(route.path, ordered_base_paths)]
            route.tags = tags

    @staticmethod
    def _extract_tag(path: str, base_paths: Sequence[str]) -> str:
        for base_path in base_paths:
            if path.startswith(f"{base_path}/"):
                return path[len(base_path) + 1 :].split("/", 1)[0]
        raise ValueError(f"기준 경로 밖의 라우트다: {path}")
