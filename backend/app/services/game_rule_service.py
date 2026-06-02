from typing import Optional

from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import GameRuleModel


class GameRuleService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_by_app(self, app_id: str) -> list[GameRuleModel]:
        result = await self.db.execute(
            select(GameRuleModel)
            .where(GameRuleModel.app_id == app_id)
            .order_by(GameRuleModel.created_at.desc())
        )
        return list(result.scalars().all())

    async def list_all(self, keyword: str = "") -> list[GameRuleModel]:
        stmt = select(GameRuleModel).order_by(GameRuleModel.created_at.desc())
        if keyword:
            stmt = stmt.where(
                or_(
                    GameRuleModel.rule_name.icontains(keyword),
                    GameRuleModel.description.icontains(keyword),
                    GameRuleModel.content.icontains(keyword),
                )
            )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id(self, id: str) -> Optional[GameRuleModel]:
        result = await self.db.execute(select(GameRuleModel).where(GameRuleModel.id == id))
        return result.scalar_one_or_none()

    async def create(self, data: dict) -> GameRuleModel:
        obj = GameRuleModel(**data)
        self.db.add(obj)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def update(self, id: str, data: dict) -> Optional[GameRuleModel]:
        obj = await self.get_by_id(id)
        if not obj:
            return None
        for k, v in data.items():
            if hasattr(obj, k):
                setattr(obj, k, v)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def delete(self, id: str) -> bool:
        obj = await self.get_by_id(id)
        if not obj:
            return False
        await self.db.delete(obj)
        await self.db.commit()
        return True