from app.core.bootstrap_libs import ensure_libs_installed

ensure_libs_installed()

from contextlib import asynccontextmanager

import os
import uvicorn

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from app.api.router import api_router
from app.core.api_request_logging import ApiRequestLoggingMiddleware
from app.core.config import settings
from app.core.log_paths import ensure_log_run_dir, resolve_logs_root
from app.core.database import AsyncSessionLocal, engine
from app.models import Base
from app.services.device_service import DeviceService
from app.services.device_ws_manager import device_ws_manager

_STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")


async def _ensure_schema_columns():
    """为已有库补列（create_all 不会 ALTER 旧表）。"""
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        try:
            await conn.execute(
                text("ALTER TABLE app_ids ADD COLUMN match_setup JSON")
            )
        except Exception:
            pass
        try:
            await conn.execute(
                text("ALTER TABLE app_ids ADD COLUMN deck_config JSON")
            )
        except Exception:
            pass
        try:
            await conn.execute(
                text("ALTER TABLE app_ids ADD COLUMN role_count INTEGER NOT NULL DEFAULT 3")
            )
        except Exception:
            pass
        try:
            await conn.execute(
                text("ALTER TABLE test_groups ADD COLUMN settings JSON")
            )
        except Exception:
            pass


def _should_reconnect_on_startup(dev) -> bool:
    """仅对曾在线的真实设备可选重连；默认由 POST /register 按需拉起 worker。"""
    extra = dev.extra if isinstance(dev.extra, dict) else {}
    if extra.get("simulated"):
        return False
    status = (dev.status or "").strip().lower()
    if status in ("unregistered", "offline", ""):
        return False
    return True


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_log_run_dir(resolve_logs_root(settings.worker_logs_path))
    from app.core.logging_config import setup_api_makedeal_logging, setup_api_request_logging, setup_llm_logging

    setup_api_makedeal_logging()
    setup_api_request_logging()
    setup_llm_logging()
    await _ensure_schema_columns()

    # 可选：启动时重连（默认关闭；worker 由 POST /devices/register 按需拉起）
    if settings.device_reconnect_on_startup:
        from app.services.worker_status_handler import schedule_worker_status_callback

        async with AsyncSessionLocal() as db:
            svc = DeviceService(db)
            for dev in await svc.list_all():
                if not _should_reconnect_on_startup(dev):
                    continue
                extra = dev.extra if isinstance(dev.extra, dict) else {}
                await device_ws_manager.connect(
                    device_id=dev.device_id,
                    ws_url=dev.ws_url,
                    target_id=dev.target_id or "",
                    game_device_id=str(extra.get("game_device_id") or ""),
                    on_status_change=schedule_worker_status_callback,
                )

    yield

    await device_ws_manager.shutdown_all()
    await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(ApiRequestLoggingMiddleware)

app.include_router(api_router)


_ROOT_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <link rel="icon" href="/favicon.svg" type="image/svg+xml" />
  <title>AgentWebApp API</title>
  <style>
    body {{ font-family: system-ui, sans-serif; max-width: 640px; margin: 48px auto; padding: 0 16px; color: #303133; }}
    h1 {{ font-size: 1.5rem; }}
    a {{ color: #409eff; }}
    .hint {{ color: #909399; font-size: 0.9rem; margin-top: 24px; }}
    code {{ background: #f5f7fa; padding: 2px 6px; border-radius: 4px; }}
  </style>
</head>
<body>
  <h1>AgentWebApp 后端 API</h1>
  <p>当前地址是<strong> API 服务</strong>（端口 8000），不是前端页面。</p>
  <ul>
    <li><a href="http://127.0.0.1:5173">打开前端界面 → http://127.0.0.1:5173</a></li>
    <li><a href="/docs">Swagger API 文档 → /docs</a></li>
    <li><a href="/api/v1/health">健康检查 → /api/v1/health</a></li>
  </ul>
  <p class="hint">Windows 请运行项目根目录 <code>start.bat</code>，浏览器访问 <code>http://127.0.0.1:5173</code>。</p>
</body>
</html>"""


@app.get("/", include_in_schema=False)
async def root(request: Request):
    accept = request.headers.get("accept", "")
    if "text/html" in accept:
        return HTMLResponse(_ROOT_HTML)
    return JSONResponse(
        {
            "message": "AgentWebApp API",
            "docs": "/docs",
            "frontend": "http://127.0.0.1:5173",
            "health": "/api/v1/health",
            "db_driver": settings.db_driver,
        }
    )


@app.get("/favicon.ico", include_in_schema=False)
async def favicon_ico():
    path = os.path.join(_STATIC_DIR, "favicon.svg")
    return FileResponse(path, media_type="image/svg+xml")


@app.get("/favicon.svg", include_in_schema=False)
async def favicon_svg():
    path = os.path.join(_STATIC_DIR, "favicon.svg")
    return FileResponse(path, media_type="image/svg+xml")


# ---- 启动入口 ----
if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level="info",
    )