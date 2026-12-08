# CLAUDE.md

## 테스트

PR 전에 로컬에서 돌릴 검사 명령은 "배포 브랜치 전략" 흐름 3단계에 있다.

meta.json은 api-server가 조립·저장한다. agent는 상태 보고에 그 재료(`meta`)만 실어
보내므로 meta.json 스키마 검사는 api-server 쪽 테스트가 맡는다.

## 런타임

Python 3.12 이상을 지원한다(`requires-python >=3.12`). 공통 틀이 PEP 695 제네릭을 써서 3.11은 안 된다.
3.14로 고정하지 않으므로 3.14에서만 되는 문법(따옴표 없는 전방 참조 등)은 쓰지 않는다.

## 코드 규칙

- FastAPI 의존성 함수(`Depends`에 넘기는 함수, `src/api/v1/deps/`)는 모듈 함수로 둔다. `Depends`와
  테스트의 `dependency_overrides`가 함수 객체 자체를 키로 쓰기 때문에, 클래스로 묶는 규칙의 예외로 한다.
- `src/http_contract/`는 서버 공통 틀의 사본이라 이 저장소의 주석·클래스 규칙을 따로 적용하지 않는다.
- 상태 파일을 다루는 클래스는 기존 이름(`UploadStateStore`·`JsonStateStore` 등 `~Store`)을 따른다. DB가 아니라
  로컬 JSON 파일이라 `~Repository` 대신 이 이름으로 맞춘다.

## 응답 규격

공통 틀은 `src/http_contract/`다. 서버 공통 응답 규격을 옮긴 사본이고(DB 변환 `db/`만 뺌),
`tests/test_http_contract_files.py`가 해시로 지킨다. 고치면 해시도 함께 갱신한다.

### 성공 응답

- 본문은 `ApiResponse` `{timestamp, status, data}`다. `status`는 HTTP 상태와 같다.
  비동기 작업 시작은 `status_code=202` + `ApiResponse.accepted`다. 204는 쓰지 않는다.
- 칸 이름은 camelCase다. 요청 모델은 `CamelRequestModel`(camel만 받음), 응답 모델은 `CamelModel`이다.
- 다른 자원을 가리키는 칸은 `<자원>PublicId`다(예: `clinicalIngestBatchPublicId`).
- 라우트 함수 이름은 `동사_자원`이고 그대로 operationId가 된다. 태그는 `/ingest-agent/v1` 다음 경로 첫 조각이며,
  설명은 `main.py`의 `TAGS_METADATA`에 둔다.
- 예외: `GET /ingest-agent/health`는 agent가 떠 있는지만 보는 확인용 경로라 `{"status": "ok"}`를 감싸지 않고 돌려준다.

### 오류 응답

- 본문은 `{timestamp, status, code, message, details, traceId}` 하나다. `traceId`는 `X-Trace-Id` 헤더와 같다.
- code 하나에 HTTP 상태 하나, `details` 모양 하나다. 공통 code는 `CommonErrorCode`(`src/http_contract/`),
  agent 업무 code는 `ErrorCode`(`src/response/error_code.py`)다.
- 요청만 보고 틀렸다고 알 수 있으면 400 `INVALID_REQUEST`이고 `details.fieldErrors[].reason`에 규칙 식별자를 싣는다.
- 오류 응답과 접근 로그에 입력 원문과 로컬 파일 경로를 싣지 않는다. 경로가 필요하면 앱 로그에만 남긴다.
- 새 예외(code)를 던지면 그 라우트의 `@raises(...)`에 code를 더하고 OAS 스냅숏을 다시 만든다
  (`uv run python scripts/export_openapi.py docs/openapi.json`). 대조 테스트(`tests/oas_contract.py`)가
  선언과 실제 응답을 비교한다.

### api-server 오류를 다시 만드는 규칙

api-server 응답 본문을 프론트에 그대로 넘기지 않는다. `ApiServerClient`가 실패를 `ApiServerErrorException`·
`ApiServerUnreachableException`으로 올리고, `ApiServerErrorTranslator`가 agent 오류 code로 바꾼다.

| api-server에서 받은 것 | agent가 내는 것 |
|---|---|
| 오류 본문 | 같은 code(상태·문구도 같음). `traceId`는 agent 것이고 api-server traceId는 `ApiServerClient`가 로그에 남긴다 |
| 오류 본문 중 `INVALID_REQUEST`·`NOT_FOUND`·`METHOD_NOT_ALLOWED`·`AUTHENTICATION_REQUIRED` | 500 `INTERNAL_ERROR`. agent가 요청을 잘못 만든 것이다 |
| 게이트웨이 거절(본문에 code 없음) 401·403 | 401 `INVALID_TOKEN` |
| 게이트웨이의 경로 없음(code 없는 404, `Missing Authentication Token` 403) | 502 `API_SERVER_BAD_RESPONSE`. 배포 순서가 어긋난 것이라 상태 보고는 버리지 않고 다시 보낸다 |
| 게이트웨이 거절 429·503·504 | 503 `SERVICE_UNAVAILABLE` |
| 연결 실패·시간 초과 | 503 `SERVICE_UNAVAILABLE` |
| 그 밖(알 수 없는 code, 그 밖의 상태) | 502 `API_SERVER_BAD_RESPONSE` |

- 그대로 넘기는 api-server 업무 code는 `ApiServerErrorCode`(`src/response/api_server_error_code.py`)에 api-server와
  같은 상태·문구로 둔다. 엔드포인트마다 넘길 수 있는 code는 그 라우트의 `@raises`에 선언한다.
- 부르는 api-server 엔드포인트의 업무 code가 바뀌면 `ApiServerErrorCode`와 `@raises`를 같이 고친다.
  agent 테스트는 api-server를 돌리지 않아 대조 테스트가 이 차이를 못 잡는다.
- 202 응답 뒤 백그라운드 작업(업로드 계획·상태 보고)의 실패는 프론트로 가지 않는다.
  `is_final`로 다시 보낼지 정하고, 실패 내용은 로그에 남긴다.

## 배포 브랜치 전략

배포 트리거는 두 가지다.

- `develop` push(PR 머지 포함) → dev 빌드 배포(`deploy-dev.yml`). dev S3에 인스톨러·`latest.json`·
  `latest.exe`를 올린다. `latest.json`의 version은 `pyproject.toml`에서 읽는다.
  updater는 설치된 버전과 `latest.json` version이 다를 때만 설치한다. develop에서는 version을
  올리지 않으므로 보통의 develop 머지 빌드는 자동 설치되지 않는다. dev CloudFront의 `latest.exe`를
  받아 수동 설치한다. 단, release 백머지로 version이 바뀐 빌드는 dev 머신 updater가 설치한다.
- 태그(`v*`) push → prd 배포(`deploy-prd.yml`). 고객사 updater가 받아 설치한다.

그 밖의 브랜치 push로는 배포되지 않는다. 기능을 모아서 고객사에 한 번에 내보내기 위해
고정 통합 브랜치 `develop`을 둔다.

흐름:

1. 이슈 생성 → feature 브랜치 생성 (`develop` 기준)
2. 구현 + 커밋 + push (배포 트리거 아님 — PR·백업 용도)
3. PR: `feat/#N/...` → **`develop`** (`main` 아님) — `gh pr create --base develop` 필수.
   PR마다 `test.yml`이 `lint`(ruff check·ruff format --check·pyright)와 `test`(pytest)를 따로 돌린다.
   PR 전에는 변경 범위와 상관없이 아래 명령을 로컬에서 돌리고, 걸린 것을 고친 뒤 올린다.
   필수 검사를 걸지 않아 빨간불이어도 머지가 막히지 않는다.

   ```bash
   uv run ruff check . --fix
   uv run ruff format .
   uv run pyright
   uv run pytest
   ```

4. 리뷰·머지 → develop 갱신 → dev 빌드 배포
5. 릴리스 시 `release/vX.Y.Z` 브랜치 생성 (아래 "버전 관리" 참조)

- GitHub default 브랜치: `main` (`gh pr create` 기본 base가 main이므로 feature PR은
  반드시 `--base develop`를 명시).
- develop에서 직접 prd 배포(release)하지 않는다. 반드시 release 브랜치를 거친다.

## 버전 관리

버전의 단일 authoring source는 `pyproject.toml`의 `[project].version`이다
(`src/config/version.py`가 런타임에 여기서 읽는다 — 별도 코드 상수 없음).
SemVer 단조 증가를 지키고 **되돌리지 않는다**(과거 태그와 충돌).

**버전 범프는 release 브랜치에서만** 수행한다. feature·develop 브랜치에서는
`pyproject.toml` version을 건드리지 않는다(여러 PR 간 충돌 방지).

release 브랜치 생성 및 버전 범프 순서:

1. `develop`에서 `release/vX.Y.Z` 브랜치 생성
2. `pyproject.toml`의 version 필드 업 (SemVer 기준)
3. `uv lock` 실행
4. OAS 스냅숏 다시 만들기(`uv run python scripts/export_openapi.py docs/openapi.json`).
   OAS `info.version`이 앱 버전이라 버전을 올리면 스냅숏 테스트가 실패한다.
5. `pyproject.toml`, `uv.lock`, `docs/openapi.json` 함께 커밋
6. PR: `release/vX.Y.Z` → **`main`** (머지 후 태그 push로 prd 배포)
7. PR: `release/vX.Y.Z` → **`develop`** (백머지 — 버전 자동 반영)

## 릴리스 (태그 배포)

`release/vX.Y.Z` → `main` 머지 후 고객사 배포가 필요하면 아래 순서로 진행한다.

1. `main`을 최신화한다 (`git checkout main && git pull`).
2. `pyproject.toml`의 version과 **일치하는** 태그를 생성·push한다
   (`git tag v<version> && git push origin v<version>`).
3. 태그 push가 release 파이프라인을 트리거한다 — 인스톨러 빌드 → S3 업로드(prd)
   + `latest.json` 갱신 → 고객사 updater가 CloudFront polling하여 자동 설치.
   (전체 파이프라인·인프라는 [deploy/README.md](deploy/README.md) 참조.)

주의:

- 태그(`vX.Y.Z`)는 `pyproject.toml`의 version과 반드시 일치해야 한다.
- 태그 push는 고객사 자동 업데이트를 유발하는 **되돌리기 어려운 작업**이다. 배포
  의도가 확실할 때만 수행하고, 사람의 확인을 받는다.
