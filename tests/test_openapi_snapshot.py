"""저장소의 OAS 스냅숏(docs/openapi.json)이 운영 설정으로 만든 지금 OAS와 같은지 확인한다.

다르면 API 계약이 바뀐 것이다. 의도한 변경이면 스냅숏을 다시 만든다:
``uv run python scripts/export_openapi.py docs/openapi.json``
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_openapi_matches_snapshot() -> None:
    # 운영 설정은 프로세스당 한 번 읽히므로 따로 띄운 프로세스에서 만든다.
    # 스냅숏은 UTF-8이다. 한국어 Windows 기본 인코딩(cp949)으로 읽으면 깨지므로 입출력 인코딩을 고정한다.
    current = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "export_openapi.py")],
        capture_output=True,
        check=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    ).stdout

    assert json.loads(current) == json.loads(
        (ROOT / "docs" / "openapi.json").read_text(encoding="utf-8")
    )
