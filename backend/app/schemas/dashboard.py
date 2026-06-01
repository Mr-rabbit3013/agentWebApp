from pydantic import BaseModel, Field


class Device(BaseModel):
    id: str
    name: str
    hostname: str
    ip: str
    status: str  # "online" | "offline"
    os: str
    cpu_usage: float = 0
    memory_usage: float = 0


class DashboardStats(BaseModel):
    total_devices: int
    online_devices: int
    offline_devices: int
    devices: list[Device] = []
    total_pages: int = 1