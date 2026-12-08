import contextvars
import logging
import time
import uuid
from datetime import UTC, datetime

from fastapi import Request
from python_library.logger.access_logger import AccessLogger
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# 요청 밖(시작 전·미들웨어 바깥)에서 읽으면 이 값이다.
TRACE_ID_UNSET = "-"

trace_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "trace_id", default=TRACE_ID_UNSET
)


class _TraceIdCtxFilter(logging.Filter):
    """LogRecord의 ctx dict에 trace_id를 머지한다.

    JsonFormatter는 record.ctx를 payload에 머지하므로,
    AppLogger.info("foo") 같은 단순 호출에도 trace_id가 박힌다.
    Filter는 makeRecord 이후 동작하므로 extra={"ctx": ...} 호출과 충돌하지 않는다.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        trace_id = trace_id_var.get()
        existing = getattr(record, "ctx", None)
        if existing is None:
            record.ctx = {"trace_id": trace_id}
        else:
            existing.setdefault("trace_id", trace_id)
        return True


def install_trace_id_filter(*logger_names: str) -> None:
    """주어진 로거에 trace_id 주입 필터를 추가한다."""
    f = _TraceIdCtxFilter()
    for name in logger_names:
        logging.getLogger(name).addFilter(f)


def client_ip(request: Request) -> str:
    """접속지 IP. X-Forwarded-For의 첫 항목을 쓴다.

    (클라이언트가 보낸 값이라 위조할 수 있다. ALB는 실제 peer를 뒤에 덧붙이므로 믿으려면 뒤에서 센 항목을 써야 한다.)
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


class RequestLoggingMiddleware:
    """모든 HTTP 요청에 trace_id를 발급하고 access log를 남긴다.

    BaseHTTPMiddleware 대신 raw ASGI 미들웨어로 구현 — 5xx 응답 헤더 주입과
    핸들러가 만든 응답 캡처를 안정적으로 하기 위함.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        trace_id = uuid.uuid4().hex
        # contextvar는 ASGI task별 격리되므로 reset 불필요.
        # reset하면 외곽 ServerErrorMiddleware에서 호출되는 5xx 핸들러가
        # trace_id를 못 읽음 (이미 default 값으로 돌아감).
        trace_id_var.set(trace_id)
        start = time.perf_counter()
        status_holder = {"value": 500}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["value"] = message["status"]
                headers = list(message.get("headers", []))
                headers.append((b"x-trace-id", trace_id.encode()))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            latency_ms = int((time.perf_counter() - start) * 1000)
            _write_access_log(
                Request(scope), status_holder["value"], latency_ms, trace_id
            )


def _write_access_log(
    request: Request,
    status_code: int,
    latency_ms: int,
    trace_id: str,
) -> None:
    AccessLogger.instance().event(
        ts=datetime.now(UTC).isoformat(),
        client_ip=client_ip(request),
        method=request.method,
        path=request.url.path,
        status=status_code,
        latency_ms=latency_ms,
        user_agent=request.headers.get("user-agent"),
        trace_id=trace_id,
        # 쿼리 값에는 입력 원문이 담길 수 있어 키만 남긴다.
        query="&".join(dict.fromkeys(request.query_params.keys())) or None,
        host=request.headers.get("host"),
        referer=request.headers.get("referer"),
    )
