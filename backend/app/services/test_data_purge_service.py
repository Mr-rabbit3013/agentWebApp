from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    CardTypePlayedModel,
    RobotSessionExecutionStepRuntimeModel,
    TestCaseModel,
    TestGroupModel,
    TestScenarioModel,
)
from app.services.robot_session_service import RobotSessionService


class TestDataPurgeService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_stats(self) -> dict[str, int]:
        async def _count(model) -> int:
            result = await self.db.execute(select(func.count()).select_from(model))
            return int(result.scalar() or 0)

        running = await self.db.execute(
            select(func.count())
            .select_from(TestGroupModel)
            .where(TestGroupModel.status == "running")
        )
        return {
            "test_cases": await _count(TestCaseModel),
            "test_scenarios": await _count(TestScenarioModel),
            "test_groups": await _count(TestGroupModel),
            "card_type_played": await _count(CardTypePlayedModel),
            "running_test_groups": int(running.scalar() or 0),
        }

    async def purge_all(self) -> dict[str, int]:
        stats = await self.get_stats()
        if stats["running_test_groups"] > 0:
            raise ValueError(
                f"仍有 {stats['running_test_groups']} 个测试组正在运行，请先停止测试后再清理"
            )

        cleared_sessions = RobotSessionService.clear_all_sessions()

        deleted_test_groups = int(
            (
                await self.db.execute(delete(TestGroupModel))
            ).rowcount
            or 0
        )
        await self.db.execute(delete(RobotSessionExecutionStepRuntimeModel))
        deleted_card_type_played = int(
            (
                await self.db.execute(delete(CardTypePlayedModel))
            ).rowcount
            or 0
        )
        deleted_test_scenarios = int(
            (
                await self.db.execute(delete(TestScenarioModel))
            ).rowcount
            or 0
        )
        deleted_test_cases = int(
            (
                await self.db.execute(delete(TestCaseModel))
            ).rowcount
            or 0
        )
        await self.db.commit()

        return {
            "deleted_test_cases": deleted_test_cases,
            "deleted_test_scenarios": deleted_test_scenarios,
            "deleted_test_groups": deleted_test_groups,
            "deleted_card_type_played": deleted_card_type_played,
            "cleared_robot_sessions": cleared_sessions,
        }
