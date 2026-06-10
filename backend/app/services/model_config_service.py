from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ModelConfigModel


class ModelConfigService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _list_active(self) -> list[ModelConfigModel]:
        result = await self.db.execute(
            select(ModelConfigModel).where(ModelConfigModel.is_active.is_(True))
        )
        return list(result.scalars().all())

    async def ensure_single_default(self) -> None:
        """仅有一条启用配置时，自动设为默认（无需用户手动勾选）。"""
        active = await self._list_active()
        if len(active) != 1:
            return
        only = active[0]
        if only.is_default:
            return
        await self._clear_default_flag(exclude_id=only.id)
        only.is_default = True
        await self.db.commit()

    async def list_all(self, keyword: str = "") -> list[ModelConfigModel]:
        await self.ensure_single_default()
        stmt = select(ModelConfigModel).order_by(
            ModelConfigModel.is_default.desc(),
            ModelConfigModel.created_at.desc(),
        )
        if keyword:
            stmt = stmt.where(
                ModelConfigModel.name.contains(keyword)
                | ModelConfigModel.model.contains(keyword)
                | ModelConfigModel.provider.contains(keyword)
            )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_by_id(self, id: str) -> Optional[ModelConfigModel]:
        result = await self.db.execute(
            select(ModelConfigModel).where(ModelConfigModel.id == id)
        )
        return result.scalar_one_or_none()

    async def get_default(self) -> Optional[ModelConfigModel]:
        await self.ensure_single_default()
        result = await self.db.execute(
            select(ModelConfigModel).where(
                ModelConfigModel.is_default.is_(True),
                ModelConfigModel.is_active.is_(True),
            )
        )
        return result.scalar_one_or_none()

    async def _clear_default_flag(self, exclude_id: Optional[str] = None):
        stmt = update(ModelConfigModel).values(is_default=False)
        if exclude_id:
            stmt = stmt.where(ModelConfigModel.id != exclude_id)
        await self.db.execute(stmt)

    async def create(self, data: dict) -> ModelConfigModel:
        if data.get("is_default"):
            await self._clear_default_flag()
        obj = ModelConfigModel(**data)
        self.db.add(obj)
        await self.db.commit()
        await self.db.refresh(obj)
        await self.ensure_single_default()
        await self.db.refresh(obj)
        return obj

    async def update(self, id: str, data: dict) -> Optional[ModelConfigModel]:
        obj = await self.get_by_id(id)
        if not obj:
            return None
        if data.get("is_default"):
            await self._clear_default_flag(exclude_id=id)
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
        await self.ensure_single_default()
        return True
