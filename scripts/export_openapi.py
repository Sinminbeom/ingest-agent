"""운영 설정(APP_ENV=prd)으로 만든 OAS를 쓴다. 저장소의 docs/openapi.json이 이 출력이다.

uv run python scripts/export_openapi.py docs/openapi.json
(경로를 빼면 표준 출력에 쓴다.)
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ["APP_ENV"] = "prd"
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))

from main import create_app  # noqa: E402

text = (
    json.dumps(create_app().openapi(), ensure_ascii=False, indent=2, sort_keys=True)
    + "\n"
)
# 한국어 Windows의 콘솔 인코딩(cp949)이나 PowerShell 리다이렉트(UTF-16)를 거치지 않도록 UTF-8 바이트로 쓴다.
if len(sys.argv) > 1:
    Path(sys.argv[1]).write_bytes(text.encode("utf-8"))
else:
    sys.stdout.buffer.write(text.encode("utf-8"))
