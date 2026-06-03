from typing import Optional

from pydantic import BaseModel, Field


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
    hint: str = ""  # 测试用例生成的辅助提示词


class ChatCaseImportSchema(BaseModel):
    """导入测试用例"""
    app_id: str
    items: list[dict]  # [{"title":"...", "prompt":"...", "expected":"..."}, ...]


class ChatScenarioGenerateSchema(BaseModel):
    """根据测试用例批量并行生成可执行测试场景（最多 3 条用例）"""
    app_id: str
    test_case_ids: list[str] = Field(..., min_length=1, max_length=3)
    hint: str = ""


class ChatFileSendSchema(BaseModel):
    """携带附件文本内容的聊天请求（文件内容由前端读取后以 base64 或文本传入）"""
    session_id: Optional[str] = None
    app_id: str
    content: str = ""          # 用户输入的文本
    file_content: str = ""     # 附件文本内容（CSV/JSON/TXT 等）
    file_name: str = ""        # 附件文件名