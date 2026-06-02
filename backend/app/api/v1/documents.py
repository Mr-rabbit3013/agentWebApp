from __future__ import annotations
from typing import Optional

from sqlalchemy import select
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models import DocumentModel, GameRuleModel
from app.schemas.documents import Document, DocumentsResponse

router = APIRouter(prefix="/documents", tags=["documents"])


def _to_schema(obj, linked_rules: Optional[list[str]] = None) -> Document:
    return Document(
        id=obj.id,
        name=obj.filename,
        description=obj.description or "",
        rules=linked_rules or [],
        size=obj.file_size,
        uploaded_at=obj.uploaded_at.strftime("%Y-%m-%d %H:%M") if obj.uploaded_at else "",
    )


@router.get("", response_model=DocumentsResponse)
async def list_documents(
    app_id: str = Query(default="", description="应用内部 ID，筛选该 App 下的文档"),
    db: AsyncSession = Depends(get_db),
) -> DocumentsResponse:
    stmt = select(DocumentModel).order_by(DocumentModel.uploaded_at.desc())
    if app_id:
        stmt = stmt.where(DocumentModel.app_id == app_id)

    result = await db.execute(stmt)
    docs = list(result.scalars().all())

    app_rule_names: list[str] = []
    if app_id:
        rules_result = await db.execute(
            select(GameRuleModel.rule_name).where(GameRuleModel.app_id == app_id)
        )
        app_rule_names = [row[0] for row in rules_result.all()]

    return DocumentsResponse(
        documents=[_to_schema(d, app_rule_names) for d in docs],
        total=len(docs),
    )