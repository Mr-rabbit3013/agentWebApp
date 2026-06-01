from pydantic import BaseModel


class DocumentUploadSchema(BaseModel):
    app_id: str
    filename: str
    content: str
    description: str = ""