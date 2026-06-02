from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AppIdModel


class AppIdService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_all(self) -> list[AppIdModel]:
        result = await self.db.execute(select(AppIdModel).order_by(AppIdModel.created_at.desc()))
        return list(result.scalars().all())

    async def get_by_id(self, id: str) -> Optional[AppIdModel]:
        result = await self.db.execute(select(AppIdModel).where(AppIdModel.id == id))
        return result.scalar_one_or_none()

    async def get_by_app_id(self, app_id: str) -> Optional[AppIdModel]:
        result = await self.db.execute(select(AppIdModel).where(AppIdModel.app_id == app_id))
        return result.scalar_one_or_none()

    async def create(self, data: dict) -> AppIdModel:
        obj = AppIdModel(**data)
        self.db.add(obj)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def update(self, id: str, data: dict) -> Optional[AppIdModel]:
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