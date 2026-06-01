from datetime import datetime

from pydantic import BaseModel, Field


class Document(BaseModel):
    id: str
    name: str
    description: str = ""
    rules: list[str] = []
    size: int = 0
    uploaded_at: str = ""


class DocumentsResponse(BaseModel):
    documents: list[Document] = []
    total: int = 0