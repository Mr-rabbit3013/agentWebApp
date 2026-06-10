from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class ClientDeviceRegister(BaseModel):
    """客户端设备注册 / 心跳上报"""

    device_id: str = Field(..., min_length=1, description="设备唯一 ID")
    ip: str = Field(..., min_length=1, description="客户端 IP")
    port: int = Field(..., ge=1, le=65535, description="客户端端口")
    ws_url: str = Field("", description="WebSocket 地址，为空则按 ws://ip:port 拼接")
    target_id: str = Field("", description="engine_core targetId，为空则用服务端配置")
    device_name: str = Field("", description="设备显示名称")
    extra: Dict[str, Any] = Field(default_factory=dict, description="扩展字段")


class ClientDeviceOut(BaseModel):
    id: str
    device_id: str
    device_name: str = ""
    ip: str
    port: int
    ws_url: str
    target_id: str = ""
    status: str = "offline"
    last_error: str = ""
    extra: Dict[str, Any] = Field(default_factory=dict)
    registered_at: str = ""
    last_seen_at: str = ""
    connection_status: str = ""
    engine_core_available: bool = False


class ClientDeviceRegisterResponse(BaseModel):
    message: str
    device: ClientDeviceOut
    ws_connected: bool = False


class ClientDeviceUnregister(BaseModel):
    """解除注册请求体（仅需 device_id）"""

    device_id: str = Field(..., min_length=1, description="要解除注册的设备唯一 ID，与注册时一致")


class ClientDeviceUnregisterResponse(BaseModel):
    """解除注册响应"""

    message: str = Field(..., description="操作结果说明")
    device: ClientDeviceOut = Field(..., description="解除注册后的设备快照")
    subprocess_stopped: bool = Field(
        False,
        description="解除注册前是否存在运行中的 robot 连接子进程（True 表示曾拉起过子进程）",
    )


class SimulateDeviceRequest(BaseModel):
    """模拟机器人加入（不建立 WebSocket 连接）"""

    count: int = Field(1, ge=1, le=20, description="模拟加入数量")
    name_prefix: str = Field("mock-robot", description="device_id 前缀")
    app_id: str = Field("", description="可选：模拟后立即为指定 App 自动凑组")


class SimulateDeviceResponse(BaseModel):
    message: str
    devices: list[ClientDeviceOut] = Field(default_factory=list)
    assigned_count: int = 0


class ClearSimulatedDevicesResponse(BaseModel):
    message: str
    removed_count: int = 0

