from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import TestCaseModel


class TestCaseService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_by_app(self, app_id: str) -> list[TestCaseModel]:
        result = await self.db.execute(
            select(TestCaseModel)
            .where(TestCaseModel.app_id == app_id)
            .order_by(TestCaseModel.priority.desc(), TestCaseModel.created_at.desc())
        )
        return list(result.scalars().all())

    async def get_by_id(self, id: str) -> Optional[TestCaseModel]:
        result = await self.db.execute(select(TestCaseModel).where(TestCaseModel.id == id))
        return result.scalar_one_or_none()

    async def create(self, data: dict) -> TestCaseModel:
        obj = TestCaseModel(**data)
        self.db.add(obj)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def batch_create(self, items: list[dict]) -> list[TestCaseModel]:
        if not items:
            return []
        objs = [TestCaseModel(**d) for d in items]
        self.db.add_all(objs)
        await self.db.commit()
        for obj in objs:
            await self.db.refresh(obj)
        return objs

    async def update(self, id: str, data: dict) -> Optional[TestCaseModel]:
        obj = await self.get_by_id(id)
        if not obj:
            return None
        for k, v in data.items():
            if hasattr(obj, k):
                setattr(obj, k, v)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def reset_status_by_app(self, app_id: str, status: str = "pending") -> int:
        cases = await self.list_by_app(app_id)
        for case in cases:
            case.status = status
        if cases:
            await self.db.commit()
        return len(cases)

    async def delete(self, id: str) -> bool:
        obj = await self.get_by_id(id)
        if not obj:
            return False
        await self.db.delete(obj)
        await self.db.commit()
        return True