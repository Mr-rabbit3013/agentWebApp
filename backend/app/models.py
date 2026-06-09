import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, String, Text, Integer, Float, Boolean, DateTime, ForeignKey, JSON
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


def _uuid() -> str:
    return uuid.uuid4().hex[:12]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ========== 应用 ID ==========
class AppIdModel(Base):
    __tablename__ = "app_ids"

    id = Column(String(32), primary_key=True, default=_uuid)
    app_id = Column(String(64), unique=True, nullable=False, index=True, comment="业务 AppID 标识")
    name = Column(String(128), nullable=False, comment="应用名称")
    description = Column(Text, default="", comment="描述")
    match_setup = Column(JSON, nullable=True, default=None, comment="进局初始化：主角/配角动作序列")
    created_at = Column(DateTime, default=_utcnow, comment="创建时间")
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, comment="更新时间")

    # 关联
    game_rules = relationship("GameRuleModel", back_populates="app", cascade="all, delete-orphan")
    test_cases = relationship("TestCaseModel", back_populates="app", cascade="all, delete-orphan")
    chat_sessions = relationship("ChatSessionModel", back_populates="app", cascade="all, delete-orphan")
    documents = relationship("DocumentModel", back_populates="app", cascade="all, delete-orphan")


# ========== 牌类游戏规则 ==========
class GameRuleModel(Base):
    __tablename__ = "game_rules"

    id = Column(String(32), primary_key=True, default=_uuid)
    app_id = Column(String(32), ForeignKey("app_ids.id", ondelete="SET NULL"), nullable=True, default=None, index=True, comment="可选关联 AppID")
    rule_name = Column(String(128), nullable=False, comment="规则名称 / 标题")
    rule_type = Column(String(32), default="card", comment="规则类型: card/dice/board")
    description = Column(Text, default="", comment="规则描述")
    content = Column(Text, nullable=False, comment="规则详细内容（Markdown）")
    version = Column(String(16), default="1.0", comment="版本号")
    is_active = Column(Boolean, default=True, comment="是否启用")
    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    app = relationship("AppIdModel", back_populates="game_rules")


# ========== 测试用例 ==========
class TestCaseModel(Base):
    __tablename__ = "test_cases"

    id = Column(String(32), primary_key=True, default=_uuid)
    app_id = Column(String(32), ForeignKey("app_ids.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(256), nullable=False, comment="用例标题")
    prompt = Column(Text, default="", comment="测试 Prompt")
    expected = Column(Text, default="", comment="期望输出")
    status = Column(String(16), default="pending", comment="pending/running/pass/fail")
    priority = Column(Integer, default=0, comment="优先级")
    tags = Column(JSON, default=list, comment="标签列表")
    created_at = Column(DateTime, default=_utcnow)

    app = relationship("AppIdModel", back_populates="test_cases")
    scenarios = relationship(
        "TestScenarioModel",
        back_populates="test_case",
        cascade="all, delete-orphan",
    )


# ========== 测试场景（关联测试用例） ==========
class TestScenarioModel(Base):
    __tablename__ = "test_scenarios"

    id = Column(String(32), primary_key=True, default=_uuid)
    test_case_id = Column(
        String(32),
        ForeignKey("test_cases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    app_id = Column(String(32), ForeignKey("app_ids.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(256), nullable=False, default="测试场景")
    summary = Column(Text, default="", comment="场景摘要")
    scenario_json = Column(JSON, default=dict, comment="完整场景 JSON")
    status = Column(String(16), default="ready", comment="ready/running/done/fail")
    created_at = Column(DateTime, default=_utcnow)

    test_case = relationship("TestCaseModel", back_populates="scenarios")


# ========== 聊天记录 ==========
class ChatRecordModel(Base):
    __tablename__ = "chat_records"

    id = Column(String(32), primary_key=True, default=_uuid)
    session_id = Column(String(32), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(16), nullable=False, comment="user / assistant / system")
    content = Column(Text, nullable=False, comment="消息内容")
    tokens = Column(Integer, default=0, comment="Token 消耗")
    latency_ms = Column(Integer, default=0, comment="响应延迟 ms")
    created_at = Column(DateTime, default=_utcnow)

    session = relationship("ChatSessionModel", back_populates="records")


# ========== 聊天会话 ==========
class ChatSessionModel(Base):
    __tablename__ = "chat_sessions"

    id = Column(String(32), primary_key=True, default=_uuid)
    app_id = Column(String(32), ForeignKey("app_ids.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(256), default="新会话", comment="会话标题")
    created_at = Column(DateTime, default=_utcnow)

    app = relationship("AppIdModel", back_populates="chat_sessions")
    records = relationship("ChatRecordModel", back_populates="session", cascade="all, delete-orphan", order_by="ChatRecordModel.created_at")


# ========== 文档 ==========
class DocumentModel(Base):
    __tablename__ = "documents"

    id = Column(String(32), primary_key=True, default=_uuid)
    app_id = Column(String(32), ForeignKey("app_ids.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = Column(String(256), nullable=False, comment="原始文件名")
    file_hash = Column(String(64), nullable=False, comment="SHA-256 哈希")
    file_path = Column(String(512), nullable=False, comment="存储路径（datasheet/{app_id}/...）")
    file_size = Column(Integer, default=0, comment="字节数")
    chunk_count = Column(Integer, default=1, comment="切分块数")
    chunk_hashes = Column(JSON, default=list, comment="各 chunk 的 hash")
    description = Column(Text, default="")
    uploaded_at = Column(DateTime, default=_utcnow)

    app = relationship("AppIdModel", back_populates="documents")


# ========== 模型配置 ==========
class ModelConfigModel(Base):
    __tablename__ = "model_configs"

    id = Column(String(32), primary_key=True, default=_uuid)
    name = Column(String(128), nullable=False, comment="配置名称")
    provider = Column(String(32), default="openai", comment="openai / azure / custom")
    model = Column(String(128), nullable=False, comment="模型 ID，如 gpt-4o")
    api_key = Column(String(512), default="", comment="API Key")
    base_url = Column(String(512), default="", comment="API Base URL，兼容 OpenAI 协议")
    organization = Column(String(128), default="", comment="OpenAI Organization ID")
    temperature = Column(Float, default=0.7)
    max_tokens = Column(Integer, default=128000)
    top_p = Column(Float, default=1.0)
    frequency_penalty = Column(Float, default=0.0)
    presence_penalty = Column(Float, default=0.0)
    timeout_seconds = Column(Integer, default=60)
    description = Column(Text, default="")
    is_default = Column(Boolean, default=False, comment="是否为默认配置")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)


# ========== RPA 客户端设备 ==========
class ClientDeviceModel(Base):
    __tablename__ = "client_devices"

    id = Column(String(32), primary_key=True, default=_uuid)
    device_id = Column(String(128), unique=True, nullable=False, index=True, comment="客户端设备 ID")
    device_name = Column(String(128), default="", comment="设备名称")
    ip = Column(String(64), nullable=False, comment="客户端 IP")
    port = Column(Integer, nullable=False, comment="客户端端口")
    ws_url = Column(String(512), nullable=False, comment="WebSocket 连接地址")
    target_id = Column(String(128), default="", comment="engine_core targetId")
    status = Column(String(32), default="offline", comment="offline/connecting/connected/error")
    last_error = Column(Text, default="", comment="最近一次连接错误")
    extra = Column(JSON, default=dict, comment="扩展信息")
    registered_at = Column(DateTime, default=_utcnow)
    last_seen_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)