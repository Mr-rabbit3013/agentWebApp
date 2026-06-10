"""牌库组合「是否出过」持久化（按 App）。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CardTypePlayedModel


class CardTypePlayedService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_played_set(self, app_id: str) -> set[tuple[str, int]]:
        result = await self.db.execute(
            select(CardTypePlayedModel.card_type, CardTypePlayedModel.item_id).where(
                CardTypePlayedModel.app_id == app_id
            )
        )
        return {(row[0], int(row[1])) for row in result.all()}

    async def mark_played(
        self,
        app_id: str,
        items: list[dict],
        scenario_id: str = "",
    ) -> None:
        for item in items:
            card_type = item.get("card_type")
            item_id = item.get("item_id")
            if not card_type or item_id is None:
                continue
            existing = await self.db.execute(
                select(CardTypePlayedModel).where(
                    CardTypePlayedModel.app_id == app_id,
                    CardTypePlayedModel.card_type == card_type,
                    CardTypePlayedModel.item_id == int(item_id),
                )
            )
            if existing.scalar_one_or_none():
                continue
            self.db.add(
                CardTypePlayedModel(
                    app_id=app_id,
                    card_type=str(card_type),
                    item_id=int(item_id),
                    scenario_id=scenario_id or None,
                )
            )
        await self.db.commit()
