from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.system_settings import PurgeTestDataResponse, TestDataStatsResponse
from app.services.test_data_purge_service import TestDataPurgeService

router = APIRouter(prefix="/system-settings", tags=["system-settings"])


@router.get("/test-data-stats", response_model=TestDataStatsResponse)
async def get_test_data_stats(
    db: AsyncSession = Depends(get_db),
) -> TestDataStatsResponse:
    """统计当前测试用例、场景、测试组等数据量。"""
    stats = await TestDataPurgeService(db).get_stats()
    return TestDataStatsResponse(**stats)


@router.post("/purge-test-data", response_model=PurgeTestDataResponse)
async def purge_test_data(
    db: AsyncSession = Depends(get_db),
) -> PurgeTestDataResponse:
    """
    清理全部测试用例、测试场景、测试组及牌局运行/归档数据。
    不删除 AppID、模型配置、文档、设备注册等系统配置。
    """
    svc = TestDataPurgeService(db)
    try:
        result = await svc.purge_all()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return PurgeTestDataResponse(
        **result,
        message=(
            f"已清理 {result['deleted_test_cases']} 条用例、"
            f"{result['deleted_test_scenarios']} 条场景、"
            f"{result['deleted_test_groups']} 个测试组"
        ),
    )
