# ingest-agent

실험실 PC에서 실행되는 데이터 수집 에이전트. 서버로부터 배치 파일 목록을 조회하고, STS 임시 자격증명으로 S3에 직접 업로드한다.

## 개발 환경 설정

```bash
# 패키지 설치
uv sync
```

python-library는 `libs/` 디렉토리의 로컬 wheel로 관리된다 (`libs/python_library-*.whl`).

## 환경 변수

| 변수 | 기본값 | 설명 |
|------|--------|------|
| `APP_ENV` | `dev` | 실행 환경 (`dev` / `prd`) |

환경별 설정은 `conf/application.conf`의 `[DEV]` / `[PRD]` 섹션에서 관리한다.

## 프로젝트 실행

```bash
# 서버 실행
uv run uvicorn main:app --reload --app-dir src --port 33000

# 윈도우 더블클릭 실행
deploy\run.bat

# 윈도우 프로세스 kill (fastapi 포트 점유 시)
netstat -ano | findstr :33000
taskkill /F /PID <PID>
```

## API

모든 요청은 사용자 토큰(`Authorization: Bearer`)과 `X-Tenant-Id` 헤더가 필요하다.

| 엔드포인트 | 용도 |
|---|---|
| `POST /ingest-agent/v1/batches/{batchPublicId}/uploads` | 실험 배치 업로드 시작. 202 뒤 백그라운드에서 체크섬·업로드·결과 보고 |
| `POST /ingest-agent/v1/clinical-ingest-batches` | 임상 파일 업로드 시작. 파일 검사·체크섬·배치 생성까지 끝내고 202, 업로드·결과 보고는 백그라운드 |

요청·응답 칸과 엔드포인트마다 낼 수 있는 오류 code는 OAS 스냅숏 `docs/openapi.json`이 정본이다.

## 검사 명령

```bash
uv run ruff check . --fix
uv run ruff format .
uv run pyright
uv run pytest
```
