from app.core.bootstrap_libs import ensure_libs_installed

ensure_libs_installed()

from contextlib import asynccontextmanager

import uvicorn

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.models import Base
from app.services.device_service import DeviceService
from app.services.device_ws_manager import device_ws_manager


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


@asynccontextmanager
async def lifespan(app: FastAPI):
    await _ensure_schema_columns()

    # 启动时重连已注册设备，拉齐 RPA work 服务
    if settings.device_reconnect_on_startup:
        import asyncio

        async def _on_status(device_id: str, status: str, error: str = "") -> None:
            async with AsyncSessionLocal() as session:
                await DeviceService(session).update_status(device_id, status, error)

        def _status_cb(device_id: str, status: str, error: str) -> None:
            asyncio.create_task(_on_status(device_id, status, error))

        async with AsyncSessionLocal() as db:
            svc = DeviceService(db)
            for dev in await svc.list_all():
                await device_ws_manager.connect(
                    device_id=dev.device_id,
                    ws_url=dev.ws_url,
                    target_id=dev.target_id or "",
                    on_status_change=_status_cb,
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

app.include_router(api_router)


@app.get("/")
async def root() -> dict:
    return {"message": "AgentWebApp API", "docs": "/docs", "db_driver": settings.db_driver}


# ---- 启动入口 ----
if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        log_level="info",
    )