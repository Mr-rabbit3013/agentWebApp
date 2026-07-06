"""TestDataPurgeService 全量清理测试。"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models import (
    Base,
    CardTypePlayedModel,
    TestCaseModel,
    TestGroupModel,
    TestScenarioModel,
)
from app.services.test_data_purge_service import TestDataPurgeService


async def _run_purge_integration() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as db:
        db.add(
            TestCaseModel(
                id="case_001",
                app_id="app_001",
                title="用例1",
            )
        )
        db.add(
            TestScenarioModel(
                id="sc_001",
                test_case_id="case_001",
                app_id="app_001",
                title="场景1",
            )
        )
        db.add(
            TestGroupModel(
                id="tg_001",
                app_id="app_001",
                name="组1",
                status="completed",
                role_count=3,
            )
        )
        db.add(
            CardTypePlayedModel(
                app_id="app_001",
                card_type="single",
                item_id=1,
            )
        )
        await db.commit()

        stats = await TestDataPurgeService(db).get_stats()
        assert stats["test_cases"] == 1
        assert stats["test_scenarios"] == 1
        assert stats["test_groups"] == 1
        assert stats["card_type_played"] == 1

        result = await TestDataPurgeService(db).purge_all()
        assert result["deleted_test_cases"] == 1
        assert result["deleted_test_scenarios"] == 1
        assert result["deleted_test_groups"] == 1
        assert result["deleted_card_type_played"] == 1

        stats_after = await TestDataPurgeService(db).get_stats()
        assert stats_after["test_cases"] == 0
        assert stats_after["test_scenarios"] == 0
        assert stats_after["test_groups"] == 0
        assert stats_after["card_type_played"] == 0

    async with session_factory() as db:
        db.add(
            TestGroupModel(
                id="tg_running",
                app_id="app_001",
                name="运行中",
                status="running",
                role_count=3,
            )
        )
        await db.commit()
        with pytest.raises(ValueError, match="正在运行"):
            await TestDataPurgeService(db).purge_all()

    await engine.dispose()


def test_purge_all_test_data():
    asyncio.run(_run_purge_integration())
