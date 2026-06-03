from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import TestCaseModel, TestScenarioModel


class TestScenarioService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_by_test_case(self, test_case_id: str) -> List[TestScenarioModel]:
        result = await self.db.execute(
            select(TestScenarioModel)
            .where(TestScenarioModel.test_case_id == test_case_id)
            .order_by(TestScenarioModel.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_by_id(self, scenario_id: str) -> Optional[TestScenarioModel]:
        result = await self.db.execute(
            select(TestScenarioModel).where(TestScenarioModel.id == scenario_id)
        )
        return result.scalar_one_or_none()

    async def create(self, data: dict) -> TestScenarioModel:
        obj = TestScenarioModel(**data)
        self.db.add(obj)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def delete(self, scenario_id: str) -> bool:
        obj = await self.get_by_id(scenario_id)
        if not obj:
            return False
        await self.db.delete(obj)
        await self.db.commit()
        return True

    async def list_by_app(self, app_id: str) -> List[TestScenarioModel]:
        result = await self.db.execute(
            select(TestScenarioModel)
            .where(TestScenarioModel.app_id == app_id)
            .order_by(TestScenarioModel.created_at.desc())
        )
        return list(result.scalars().all())

    async def count_by_test_cases_for_app(self, app_id: str) -> dict[str, int]:
        """按 test_case_id 统计已保存场景数量。"""
        result = await self.db.execute(
            select(TestScenarioModel.test_case_id, func.count())
            .where(TestScenarioModel.app_id == app_id)
            .group_by(TestScenarioModel.test_case_id)
        )
        return {str(row[0]): int(row[1]) for row in result.all()}

    async def count_by_app(self, app_id: str) -> int:
        result = await self.db.execute(
            select(func.count()).select_from(TestScenarioModel).where(
                TestScenarioModel.app_id == app_id
            )
        )
        return int(result.scalar() or 0)

    async def delete_all_by_app(self, app_id: str) -> int:
        result = await self.db.execute(
            delete(TestScenarioModel).where(TestScenarioModel.app_id == app_id)
        )
        await self.db.commit()
        return int(result.rowcount or 0)

    async def get_test_case_with_scenarios(self, case_id: str) -> Optional[TestCaseModel]:
        result = await self.db.execute(
            select(TestCaseModel)
            .where(TestCaseModel.id == case_id)
            .options(selectinload(TestCaseModel.scenarios))
        )
        return result.scalar_one_or_none()


def extract_scenario_meta(scenario_json: Dict[str, Any]) -> tuple[str, str]:
    title = str(scenario_json.get("scenario_title") or "").strip()
    summary = str(scenario_json.get("scenario_summary") or "").strip()
    if not title:
        linked = scenario_json.get("linked_test_case") or {}
        if isinstance(linked, dict):
            title = str(linked.get("title") or "").strip()
    if not title:
        title = "测试场景"
    return title[:256], summary
