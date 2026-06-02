from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatSessionModel, ChatRecordModel


class ChatService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_sessions_by_app(self, app_id: str) -> list[ChatSessionModel]:
        result = await self.db.execute(
            select(ChatSessionModel)
            .where(ChatSessionModel.app_id == app_id)
            .order_by(ChatSessionModel.created_at.desc())
        )
        return list(result.scalars().all())

    async def create_session(self, app_id: str, title: str = "新会话") -> ChatSessionModel:
        obj = ChatSessionModel(app_id=app_id, title=title)
        self.db.add(obj)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def get_session(self, session_id: str) -> Optional[ChatSessionModel]:
        result = await self.db.execute(
            select(ChatSessionModel).where(ChatSessionModel.id == session_id)
        )
        return result.scalar_one_or_none()

    async def list_records(self, session_id: str) -> list[ChatRecordModel]:
        result = await self.db.execute(
            select(ChatRecordModel)
            .where(ChatRecordModel.session_id == session_id)
            .order_by(ChatRecordModel.created_at.asc())
        )
        return list(result.scalars().all())

    async def add_record(
        self, session_id: str, role: str, content: str, tokens: int = 0, latency_ms: int = 0
    ) -> ChatRecordModel:
        obj = ChatRecordModel(
            session_id=session_id, role=role, content=content,
            tokens=tokens, latency_ms=latency_ms,
        )
        self.db.add(obj)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj