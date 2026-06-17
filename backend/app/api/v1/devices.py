from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.business.test_group_orchestrator import TestGroupOrchestrator
from app.core.config import settings
from app.core.database import AsyncSessionLocal, get_db
from app.models import ClientDeviceModel
from app.schemas.devices import (
    ClearSimulatedDevicesResponse,
    ClientDeviceOut,
    ClientDeviceRegister,
    ClientDeviceRegisterResponse,
    ClientDeviceUnregister,
    ClientDeviceUnregisterResponse,
    SimulateDeviceRequest,
    SimulateDeviceResponse,
)
from app.services.device_service import DeviceService
from app.services.device_ws_manager import device_ws_manager

router = APIRouter(prefix="/devices", tags=["devices"])


def _fmt_dt(dt) -> str:
    if not dt:
        return ""
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _to_out(obj: ClientDeviceModel) -> ClientDeviceOut:
    conn_status = device_ws_manager.get_runtime_status(obj.device_id)
    return ClientDeviceOut(
        id=obj.id,
        device_id=obj.device_id,
        device_name=obj.device_name or "",
        ip=obj.ip,
        port=obj.port,
        ws_url=obj.ws_url,
        target_id=obj.target_id or "",
        status=obj.status or "offline",
        last_error=obj.last_error or "",
        extra=obj.extra or {},
        registered_at=_fmt_dt(obj.registered_at),
        last_seen_at=_fmt_dt(obj.last_seen_at),
        connection_status=conn_status,
        engine_core_available=device_ws_manager.engine_core_available,
    )


async def _persist_status(device_id: str, status: str, error: str = "") -> None:
    async with AsyncSessionLocal() as db:
        svc = DeviceService(db)
        await svc.update_status(device_id, status, error)


def _status_callback(device_id: str, status: str, error: str) -> None:
    import asyncio

    asyncio.create_task(_persist_status(device_id, status, error))


@router.post("/register", response_model=ClientDeviceRegisterResponse)
async def register_client(
    body: ClientDeviceRegister,
    db: AsyncSession = Depends(get_db),
) -> ClientDeviceRegisterResponse:
    """
    客户端设备注册接口。

    上报 IP、端口、设备 ID、WebSocket URL、target_id 后，
    服务端为每台设备启动**独立子进程**，在其中调用
    engine_core.async_main_with_websocket 与 robot 建立长连接。
    """
    target_id = (body.target_id or "").strip() or settings.rpa_target_id
    if not target_id:
        raise HTTPException(
            status_code=400,
            detail="缺少 target_id（机器人目标 ID，如 R28M701VJTJ），请在注册体或环境变量 RPA_TARGET_ID 中配置",
        )

    svc = DeviceService(db)
    payload = body.model_dump()
    if not payload.get("target_id"):
        payload["target_id"] = target_id
    obj = await svc.register(payload)
    await svc.update_status(obj.device_id, "connecting", "")

    extra = obj.extra if isinstance(obj.extra, dict) else {}
    game_device_id = str(extra.get("game_device_id") or "")

    ok = await device_ws_manager.connect(
        device_id=obj.device_id,
        ws_url=obj.ws_url,
        target_id=obj.target_id or target_id,
        game_device_id=game_device_id,
        on_status_change=_status_callback,
    )

    await db.refresh(obj)
    conn = device_ws_manager.get_runtime_status(obj.device_id)
    ws_ok = ok and conn in ("connecting", "connected")

    # 设备上线后由前端轮询触发 auto-assign（按当前选中 App）
    # 不在此处为所有 App 批量分配，避免跨 App 争抢同一批设备

    return ClientDeviceRegisterResponse(
        message="设备注册成功，已启动独立子进程建立 robot WebSocket 长连接",
        device=_to_out(obj),
        ws_connected=ws_ok,
    )


@router.post(
    "/unregister",
    response_model=ClientDeviceUnregisterResponse,
    summary="客户端设备解除注册",
    response_description="已终止子进程并将设备状态标记为 unregistered",
)
async def unregister_client(
    body: ClientDeviceUnregister,
    db: AsyncSession = Depends(get_db),
) -> ClientDeviceUnregisterResponse:
    """
    客户端设备解除注册。

    与 `POST /devices/register` 对称，用于主动下线 robot 连接：

    1. **终止子进程**：调用 `DeviceWsManager.disconnect()`，向 robot 连接子进程发送 SIGTERM 并回收监控任务
    2. **更新数据库**：`client_devices.status` 置为 `unregistered`，清空 `last_error`，**不删除**设备记录

    与 `disconnect`、`DELETE` 的区别：

    | 接口 | 子进程 | 数据库记录 | 持久化状态 |
    |------|--------|------------|------------|
    | `POST /unregister` | 终止 | 保留 | `unregistered` |
    | `POST /{id}/disconnect` | 终止 | 保留 | `offline` |
    | `DELETE /{id}` | 终止 | 删除 | — |

    详细说明见 `backend/docs/device-unregister-README.md`。
    """
    device_id = body.device_id.strip()
    if not device_id:
        raise HTTPException(status_code=400, detail="device_id 不能为空")

    svc = DeviceService(db)
    obj = await svc.get_by_device_id(device_id)
    if not obj:
        raise HTTPException(status_code=404, detail="设备不存在")

    had_subprocess = device_ws_manager.get_subprocess_pid(device_id) is not None
    await device_ws_manager.disconnect(device_id)
    await TestGroupOrchestrator(db).on_device_offline(device_id)
    obj = await svc.unregister(device_id)
    if not obj:
        raise HTTPException(status_code=404, detail="设备不存在")

    await db.refresh(obj)
    return ClientDeviceUnregisterResponse(
        message="设备已解除注册，子进程已结束",
        device=_to_out(obj),
        subprocess_stopped=had_subprocess,
    )


@router.get("", response_model=list[ClientDeviceOut])
async def list_devices(db: AsyncSession = Depends(get_db)) -> list[ClientDeviceOut]:
    svc = DeviceService(db)
    items = await svc.list_all()
    return [_to_out(x) for x in items]


@router.post("/simulate", response_model=SimulateDeviceResponse)
async def simulate_devices(
    body: SimulateDeviceRequest,
    db: AsyncSession = Depends(get_db),
) -> SimulateDeviceResponse:
    """
    模拟机器人加入（开发/联调用）。

    在 client_devices 写入 connected 状态记录，不启动 WebSocket 子进程；
    可选传入 app_id 后立即触发该 App 的自动凑组。
    """
    svc = DeviceService(db)
    created = await svc.simulate_register(count=body.count, name_prefix=body.name_prefix)
    devices_out = [_to_out(obj) for obj in created]

    assigned_count = 0
    if (body.app_id or "").strip():
        orch = TestGroupOrchestrator(db)
        assigned_count, _, _ = await orch.auto_assign(body.app_id.strip())

    return SimulateDeviceResponse(
        message=f"已模拟加入 {len(created)} 台机器人",
        devices=devices_out,
        assigned_count=assigned_count,
    )


@router.post("/simulate/clear", response_model=ClearSimulatedDevicesResponse)
async def clear_simulated_devices(
    db: AsyncSession = Depends(get_db),
) -> ClearSimulatedDevicesResponse:
    """清除全部模拟机器人，并从活跃测试组中移除。"""
    svc = DeviceService(db)
    orch = TestGroupOrchestrator(db)
    removed_ids = await svc.clear_simulated()
    for device_id in removed_ids:
        await orch.on_device_offline(device_id)
    return ClearSimulatedDevicesResponse(
        message=f"已清除 {len(removed_ids)} 台模拟机器人",
        removed_count=len(removed_ids),
    )


@router.get("/{device_id}", response_model=ClientDeviceOut)
async def get_device(device_id: str, db: AsyncSession = Depends(get_db)) -> ClientDeviceOut:
    svc = DeviceService(db)
    obj = await svc.get_by_device_id(device_id)
    if not obj:
        raise HTTPException(status_code=404, detail="设备不存在")
    return _to_out(obj)


@router.post("/{device_id}/disconnect")
async def disconnect_device(device_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    svc = DeviceService(db)
    obj = await svc.get_by_device_id(device_id)
    if not obj:
        raise HTTPException(status_code=404, detail="设备不存在")
    await device_ws_manager.disconnect(device_id)
    await TestGroupOrchestrator(db).on_device_offline(device_id)
    await svc.update_status(device_id, "offline", "")
    return {"message": "已断开连接", "device_id": device_id}


@router.delete("/{device_id}")
async def delete_device(device_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    svc = DeviceService(db)
    obj = await svc.get_by_device_id(device_id)
    if not obj:
        raise HTTPException(status_code=404, detail="设备不存在")
    await device_ws_manager.disconnect(device_id)
    await TestGroupOrchestrator(db).on_device_offline(device_id)
    await svc.delete_by_device_id(device_id)
    return {"message": "设备已注销", "device_id": device_id}
