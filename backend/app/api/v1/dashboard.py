import math

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.dashboard import DashboardStats, Device
from app.services.app_id_service import AppIdService

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

# 保留 mock 设备数据用于仪表盘展示
MOCK_DEVICES: list[dict] = [
    {"id": "d001", "name": "主控服务器-01", "hostname": "master-node-01", "ip": "192.168.1.11", "status": "online", "os": "Ubuntu 22.04", "cpu_usage": 23, "memory_usage": 45},
    {"id": "d002", "name": "主控服务器-02", "hostname": "master-node-02", "ip": "192.168.1.12", "status": "online", "os": "Ubuntu 22.04", "cpu_usage": 18, "memory_usage": 52},
    {"id": "d003", "name": "主控服务器-03", "hostname": "master-node-03", "ip": "192.168.1.13", "status": "online", "os": "Ubuntu 22.04", "cpu_usage": 31, "memory_usage": 38},
    {"id": "d004", "name": "计算节点-01", "hostname": "worker-node-01", "ip": "192.168.1.21", "status": "online", "os": "CentOS 8", "cpu_usage": 67, "memory_usage": 72},
    {"id": "d005", "name": "计算节点-02", "hostname": "worker-node-02", "ip": "192.168.1.22", "status": "online", "os": "CentOS 8", "cpu_usage": 45, "memory_usage": 61},
    {"id": "d006", "name": "计算节点-03", "hostname": "worker-node-03", "ip": "192.168.1.23", "status": "online", "os": "CentOS 8", "cpu_usage": 52, "memory_usage": 58},
    {"id": "d007", "name": "计算节点-04", "hostname": "worker-node-04", "ip": "192.168.1.24", "status": "online", "os": "CentOS 8", "cpu_usage": 39, "memory_usage": 44},
    {"id": "d008", "name": "GPU 节点-01", "hostname": "gpu-node-01", "ip": "192.168.1.31", "status": "online", "os": "Ubuntu 20.04", "cpu_usage": 12, "memory_usage": 33},
    {"id": "d009", "name": "GPU 节点-02", "hostname": "gpu-node-02", "ip": "192.168.1.32", "status": "online", "os": "Ubuntu 20.04", "cpu_usage": 88, "memory_usage": 91},
    {"id": "d010", "name": "GPU 节点-03", "hostname": "gpu-node-03", "ip": "192.168.1.33", "status": "online", "os": "Ubuntu 20.04", "cpu_usage": 74, "memory_usage": 85},
    {"id": "d011", "name": "存储服务器-01", "hostname": "storage-01", "ip": "192.168.1.41", "status": "online", "os": "Debian 11", "cpu_usage": 15, "memory_usage": 28},
    {"id": "d012", "name": "存储服务器-02", "hostname": "storage-02", "ip": "192.168.1.42", "status": "offline", "os": "Debian 11", "cpu_usage": 0, "memory_usage": 0},
    {"id": "d013", "name": "网络设备-01", "hostname": "switch-core-01", "ip": "192.168.1.1", "status": "online", "os": "SwitchOS", "cpu_usage": 8, "memory_usage": 22},
    {"id": "d014", "name": "网络设备-02", "hostname": "switch-core-02", "ip": "192.168.1.2", "status": "online", "os": "SwitchOS", "cpu_usage": 5, "memory_usage": 18},
    {"id": "d015", "name": "备份服务器-01", "hostname": "backup-01", "ip": "192.168.1.51", "status": "offline", "os": "Ubuntu 22.04", "cpu_usage": 0, "memory_usage": 0},
    {"id": "d016", "name": "GPU 节点-04", "hostname": "gpu-node-04", "ip": "192.168.1.34", "status": "online", "os": "Ubuntu 20.04", "cpu_usage": 95, "memory_usage": 88},
    {"id": "d017", "name": "负载均衡-01", "hostname": "lb-node-01", "ip": "192.168.1.5", "status": "online", "os": "Alpine Linux", "cpu_usage": 3, "memory_usage": 12},
    {"id": "d018", "name": "负载均衡-02", "hostname": "lb-node-02", "ip": "192.168.1.6", "status": "offline", "os": "Alpine Linux", "cpu_usage": 0, "memory_usage": 0},
    {"id": "d019", "name": "日志服务器-01", "hostname": "log-server-01", "ip": "192.168.1.61", "status": "online", "os": "Ubuntu 22.04", "cpu_usage": 11, "memory_usage": 35},
    {"id": "d020", "name": "监控服务器-01", "hostname": "monitor-01", "ip": "192.168.1.71", "status": "online", "os": "Ubuntu 22.04", "cpu_usage": 21, "memory_usage": 40},
]


@router.get("/stats", response_model=DashboardStats)
async def get_dashboard_stats(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> DashboardStats:
    # 从数据库统计 AppID 数量
    svc = AppIdService(db)
    apps = await svc.list_all()
    total_apps = len(apps)

    total = len(MOCK_DEVICES)
    online = sum(1 for d in MOCK_DEVICES if d["status"] == "online")
    offline = total - online
    total_pages = max(1, math.ceil(total / page_size))

    start = (page - 1) * page_size
    end = start + page_size
    paged = MOCK_DEVICES[start:end]

    return DashboardStats(
        total_devices=total,
        online_devices=online,
        offline_devices=offline,
        devices=[Device(**d) for d in paged],
        total_pages=total_pages,
    )