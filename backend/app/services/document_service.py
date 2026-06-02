import asyncio
import hashlib
import os
from typing import Optional, Union

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import DocumentModel

CHUNK_SIZE = 2000


class DocumentService:
    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def hash_content(content: Union[str, bytes]) -> str:
        if isinstance(content, str):
            content = content.encode("utf-8")
        return hashlib.sha256(content).hexdigest()

    @staticmethod
    def chunk_text(text: str, chunk_size: int = CHUNK_SIZE) -> list[str]:
        if len(text) <= chunk_size:
            return [text]
        chunks: list[str] = []
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            if end < len(text):
                for sep in ("\n\n", "\n", "。", ".", "；", ";"):
                    last = text.rfind(sep, start, end)
                    if last > start + chunk_size // 2:
                        end = last + len(sep)
                        break
            chunks.append(text[start:end])
            start = end
        return chunks

    @staticmethod
    def _ensure_dir(path: str) -> str:
        os.makedirs(path, exist_ok=True)
        return path

    def _build_path(self, app_id: str, filename: str) -> str:
        dir_path = os.path.join(settings.datasheet_path, app_id)
        self._ensure_dir(dir_path)
        return os.path.join(dir_path, filename)

    async def upload_document(
        self, app_id: str, filename: str, content: str, description: str = ""
    ) -> DocumentModel:
        file_path = self._build_path(app_id, filename)

        loop = asyncio.get_running_loop()

        def _write():
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(content)

        await loop.run_in_executor(None, _write)

        file_hash = self.hash_content(content)
        chunks = self.chunk_text(content)
        chunk_hashes = [self.hash_content(c) for c in chunks]

        obj = DocumentModel(
            app_id=app_id,
            filename=filename,
            file_hash=file_hash,
            file_path=file_path,
            file_size=len(content.encode("utf-8")),
            chunk_count=len(chunks),
            chunk_hashes=chunk_hashes,
            description=description,
        )
        self.db.add(obj)
        await self.db.commit()
        await self.db.refresh(obj)
        return obj

    async def list_by_app(self, app_id: str) -> list[DocumentModel]:
        result = await self.db.execute(
            select(DocumentModel)
            .where(DocumentModel.app_id == app_id)
            .order_by(DocumentModel.uploaded_at.desc())
        )
        return list(result.scalars().all())

    async def get_by_id(self, id: str) -> Optional[DocumentModel]:
        result = await self.db.execute(select(DocumentModel).where(DocumentModel.id == id))
        return result.scalar_one_or_none()

    async def read_content(self, id: str) -> Optional[str]:
        doc = await self.get_by_id(id)
        if not doc or not os.path.exists(doc.file_path):
            return None
        loop = asyncio.get_running_loop()

        def _read():
            with open(doc.file_path, "r", encoding="utf-8") as f:
                return f.read()

        return await loop.run_in_executor(None, _read)

    @staticmethod
    def embed_hint(chunks: list[str]) -> list[list[float]]:
        """
        向量化占位方法，后续接入 embedding 模型替换此实现即可。
        """
        import random
        return [[random.random() for _ in range(1536)] for _ in chunks]