import os

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.document_upload import DocumentUploadSchema
from app.services.document_service import DocumentService
from app.services.llm_service import clear_all_sessions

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
    clear_all_sessions()
    return {
        "id": doc.id,
        "filename": doc.filename,
        "file_hash": doc.file_hash,
        "chunk_count": doc.chunk_count,
        "chunk_hashes": doc.chunk_hashes,
        "file_size": doc.file_size,
    }


@router.post("/upload-file")
async def upload_document_file(
    app_id: str = Form(...),
    file: UploadFile = File(...),
    description: str = Form(default=""),
    db: AsyncSession = Depends(get_db),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名不能为空")

    allowed_exts = (".txt", ".csv", ".json", ".md", ".log", ".yaml", ".yml", ".xml")
    _, ext = os.path.splitext(file.filename)
    ext_lower = ext.lower()
    if ext_lower not in allowed_exts:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型: {ext_lower}，仅支持 {', '.join(allowed_exts)}",
        )

    raw = await file.read()
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            content = raw.decode("gbk")
        except UnicodeDecodeError:
            content = raw.decode("latin-1")

    svc = DocumentService(db)
    doc = await svc.upload_document(
        app_id=app_id,
        filename=file.filename,
        content=content,
        description=description,
    )

    clear_all_sessions()

    return {
        "id": doc.id,
        "filename": doc.filename,
        "file_hash": doc.file_hash,
        "chunk_count": doc.chunk_count,
        "file_size": doc.file_size,
        "description": doc.description,
        "uploaded_at": doc.uploaded_at.strftime("%Y-%m-%d %H:%M") if doc.uploaded_at else "",
    }


@router.delete("/{doc_id}")
async def delete_document(
    doc_id: str,
    db: AsyncSession = Depends(get_db),
):
    svc = DocumentService(db)
    doc = await svc.get_by_id(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="文档不存在")

    if os.path.exists(doc.file_path):
        await (__import__("asyncio").get_running_loop().run_in_executor(None, os.remove, doc.file_path))

    await db.delete(doc)
    await db.commit()
    clear_all_sessions()
    return {"deleted": doc_id}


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