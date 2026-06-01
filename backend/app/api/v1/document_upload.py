from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.document_upload import DocumentUploadSchema
from app.services.document_service import DocumentService

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("/upload")
async def upload_document(
    payload: DocumentUploadSchema,
    db: AsyncSession = Depends(get_db),
):
    svc = DocumentService(db)
    doc = await svc.upload_document(
        app_id=payload.app_id,
        filename=payload.filename,
        content=payload.content,
        description=payload.description,
    )
    return {
        "id": doc.id,
        "filename": doc.filename,
        "file_hash": doc.file_hash,
        "chunk_count": doc.chunk_count,
        "chunk_hashes": doc.chunk_hashes,
        "file_size": doc.file_size,
    }


@router.get("/{doc_id}/content")
async def read_document_content(
    doc_id: str,
    db: AsyncSession = Depends(get_db),
):
    svc = DocumentService(db)
    content = await svc.read_content(doc_id)
    if content is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    return {"id": doc_id, "content": content}


@router.get("/{doc_id}/chunks")
async def get_document_chunks(
    doc_id: str,
    db: AsyncSession = Depends(get_db),
):
    svc = DocumentService(db)
    doc = await svc.get_by_id(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="文档不存在")
    content = await svc.read_content(doc_id)
    if content is None:
        raise HTTPException(status_code=404, detail="文档内容不可读")
    chunks = svc.chunk_text(content)
    return {
        "id": doc_id,
        "chunk_count": len(chunks),
        "chunks": [
            {"index": i, "hash": svc.hash_content(c), "length": len(c)}
            for i, c in enumerate(chunks)
        ],
        "embeddings_hint": "向量化请调用 embed_hint(chunks) 预留接口",
        "embedding_dim": 1536,
    }