"""HTTP API 请求/响应日志中间件：写入 logs/{date}/service/api/api.log。"""

from __future__ import annotations

import json
import time
from typing import Callable

from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging_config import get_api_request_logger

_LOG_BODY_LIMIT = 16384
_SKIP_CONTENT_PREFIXES = (
    "multipart/form-data",
    "application/octet-stream",
    "image/",
    "video/",
    "audio/",
)

# SSE 端点：不可包裹 send 等待完整响应，否则与 StreamingResponse 死锁
_SSE_PATHS = frozenset({
    "/api/v1/chat/stream",
    "/api/v1/chat/generate-cases",
    "/api/v1/chat/generate-scenario",
})


def _safe_body_preview(raw: bytes | str | None, *, content_type: str = "") -> str:
    if raw is None:
        return ""
    ctype = (content_type or "").lower()
    for prefix in _SKIP_CONTENT_PREFIXES:
        if prefix in ctype:
            size = len(raw) if isinstance(raw, (bytes, bytearray)) else len(str(raw))
            return f"<{prefix.split(';')[0].strip()} omitted, {size} bytes>"

    if isinstance(raw, bytes):
        if not raw:
            return ""
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return f"<binary {len(raw)} bytes>"
    else:
        text = raw

    text = text.strip()
    if not text:
        return ""
    try:
        parsed = json.loads(text)
        serialized = json.dumps(parsed, ensure_ascii=False, default=str)
    except json.JSONDecodeError:
        serialized = text

    if len(serialized) > _LOG_BODY_LIMIT:
        return serialized[:_LOG_BODY_LIMIT] + f"...(+{len(serialized) - _LOG_BODY_LIMIT} chars)"
    return serialized


def _query_preview(request: Request) -> str:
    if not request.query_params:
        return "{}"
    return json.dumps(dict(request.query_params.multi_items()), ensure_ascii=False, default=str)


def log_api_exchange(
    *,
    method: str,
    path: str,
    query: str,
    request_body: str,
    status_code: int,
    response_body: str,
    duration_ms: float,
) -> None:
    logger = get_api_request_logger()
    logger.info(
        "%s %s | query=%s | request=%s | status=%s | response=%s | duration_ms=%.1f",
        method,
        path,
        query,
        request_body or "-",
        status_code,
        response_body or "-",
        duration_ms,
    )


class ApiRequestLoggingMiddleware:
    """记录 /api 路径下接口的入参与返回。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path") or "")
        if not path.startswith("/api/"):
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET")
        logger = get_api_request_logger()

        # SSE：不读 body、不包裹 send，直接透传，否则与 StreamingResponse 死锁
        if path in _SSE_PATHS:
            logger.info("-> %s %s", method, path)
            started = time.perf_counter()
            try:
                await self.app(scope, receive, send)
            finally:
                log_api_exchange(
                    method=method,
                    path=path,
                    query="{}",
                    request_body="-",
                    status_code=200,
                    response_body="<sse stream>",
                    duration_ms=(time.perf_counter() - started) * 1000,
                )
            return

        request = Request(scope, receive)
        content_type = request.headers.get("content-type", "")
        body_bytes = await request.body()

        async def replay_receive() -> Message:
            return {"type": "http.request", "body": body_bytes, "more_body": False}

        replay_request = Request(scope, replay_receive)
        request_body = _safe_body_preview(body_bytes, content_type=content_type)
        query = _query_preview(replay_request)

        response_body_chunks: list[bytes] = []
        status_code = 500
        resp_headers: dict[str, str] = {}
        resp_media_type: str | None = None

        async def capture_send(message: Message) -> None:
            nonlocal status_code, resp_media_type
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 500))
                raw_headers = message.get("headers") or []
                resp_headers.clear()
                for key, value in raw_headers:
                    resp_headers[key.decode("latin-1")] = value.decode("latin-1")
            elif message["type"] == "http.response.body":
                chunk = message.get("body") or b""
                if chunk:
                    response_body_chunks.append(chunk)
                if not message.get("more_body", False):
                    resp_ctype = resp_headers.get("content-type", "")
                    response_body = _safe_body_preview(
                        b"".join(response_body_chunks),
                        content_type=resp_ctype,
                    )
                    log_api_exchange(
                        method=method,
                        path=path,
                        query=query,
                        request_body=request_body,
                        status_code=status_code,
                        response_body=response_body,
                        duration_ms=(time.perf_counter() - started) * 1000,
                    )
            await send(message)

        started = time.perf_counter()
        logger.info("-> %s %s | query=%s", method, path, query)

        await self.app(scope, replay_receive, capture_send)


async def api_request_logging_middleware(request: Request, call_next: Callable) -> Response:
    """Starlette HTTP 中间件包装（供测试或非 ASGI 挂载使用）。"""
    path = request.url.path
    if not path.startswith("/api/"):
        return await call_next(request)

    content_type = request.headers.get("content-type", "")
    body_bytes = await request.body()

    async def replay_receive() -> Message:
        return {"type": "http.request", "body": body_bytes, "more_body": False}

    replay_request = Request(request.scope, replay_receive)
    request_body = _safe_body_preview(body_bytes, content_type=content_type)
    query = _query_preview(replay_request)

    started = time.perf_counter()
    response = await call_next(replay_request)
    duration_ms = (time.perf_counter() - started) * 1000

    resp_ctype = response.headers.get("content-type", "")
    chunks: list[bytes] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk)
    resp_bytes = b"".join(chunks)
    response_body = _safe_body_preview(resp_bytes, content_type=resp_ctype)

    log_api_exchange(
        method=request.method,
        path=path,
        query=query,
        request_body=request_body,
        status_code=response.status_code,
        response_body=response_body,
        duration_ms=duration_ms,
    )

    return Response(
        content=resp_bytes,
        status_code=response.status_code,
        headers=dict(response.headers),
        media_type=response.media_type,
    )
