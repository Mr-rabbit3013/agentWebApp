from typing import Optional

from pydantic import BaseModel


class ChatRecordSchema(BaseModel):
    id: str
    session_id: str
    role: str
    content: str
    tokens: int = 0
    latency_ms: int = 0
    created_at: str = ""


class ChatSessionSchema(BaseModel):
    id: str
    app_id: str
    title: str
    created_at: str = ""


class ChatSendSchema(BaseModel):
    session_id: Optional[str] = None
    app_id: str
    content: str


class ChatFileSendSchema(BaseModel):
    """携带附件文本内容的聊天请求（文件内容由前端读取后以 base64 或文本传入）"""
    session_id: Optional[str] = None
    app_id: str
    content: str = ""          # 用户输入的文本
    file_content: str = ""     # 附件文本内容（CSV/JSON/TXT 等）
    file_name: str = ""        # 附件文件名