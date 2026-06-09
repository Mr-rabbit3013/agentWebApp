from typing import Optional

from pydantic import BaseModel, Field


class Device(BaseModel):
    id: str
    device_id: str
    device_name: str = ""
    ip: str
    port: int = 0
    ws_url: str = ""
    target_id: str = ""
    status: str = "offline"
    connection_status: str = ""
    last_error: str = ""
    registered_at: str = ""
    last_seen_at: str = ""
    subprocess_pid: Optional[int] = None
    engine_core_available: bool = False


class DashboardStats(BaseModel):
    total_devices: int
    online_devices: int
    offline_devices: int
    devices: list[Device] = []
    total_pages: int = 1