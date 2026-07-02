import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, String, Text, Integer, Float, Boolean, DateTime, ForeignKey, JSON, UniqueConstraint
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
    role_count = Column(Integer, nullable=False, default=3, comment="房间机器人角色数量（编号 0..N-1）")
    deck_config = Column(JSON, nullable=True, default=None, comment="发牌配置：deck_count/hand_size/bottom_size")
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


# ========== 测试组（机器人自动凑桌） ==========
class TestGroupModel(Base):
    __tablename__ = "test_groups"

    id = Column(String(32), primary_key=True, default=_uuid)
    app_id = Column(String(32), ForeignKey("app_ids.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(128), nullable=False, default="测试组", comment="测试组名称")
    status = Column(
        String(16),
        default="forming",
        comment="forming=凑组中 ready=已满桌待绑定 running=测试中 completed=已完成 cancelled=已取消",
    )
    role_count = Column(Integer, nullable=False, default=3, comment="所需机器人数量（0..N-1）")
    test_case_id = Column(String(32), ForeignKey("test_cases.id", ondelete="SET NULL"), nullable=True)
    test_scenario_id = Column(String(32), ForeignKey("test_scenarios.id", ondelete="SET NULL"), nullable=True)
    bound_scenarios = Column(JSON, default=list, comment="绑定的测试场景列表 [{test_scenario_id,test_case_id,title,...}]")
    settings = Column(JSON, default=dict, comment="测试房间与机器人配置 {room_id,game_device_id,razz_value,banker,room_name}")
    ready_at = Column(DateTime, nullable=True, comment="满桌时间")
    started_at = Column(DateTime, nullable=True, comment="开始测试时间")
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=_utcnow)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    app = relationship("AppIdModel", backref="test_groups")
    members = relationship(
        "TestGroupMemberModel",
        back_populates="group",
        cascade="all, delete-orphan",
        order_by="TestGroupMemberModel.role_id",
    )


class TestGroupMemberModel(Base):
    __tablename__ = "test_group_members"

    id = Column(String(32), primary_key=True, default=_uuid)
    group_id = Column(String(32), ForeignKey("test_groups.id", ondelete="CASCADE"), nullable=False, index=True)
    device_id = Column(String(128), nullable=False, index=True, comment="client_devices.device_id")
    role_id = Column(Integer, nullable=False, comment="绑定编号 0..role_count-1")
    join_order = Column(Integer, nullable=False, default=0, comment="入队顺序（全局注册先后）")
    status = Column(String(16), default="assigned", comment="assigned/connected/disconnected")
    joined_at = Column(DateTime, default=_utcnow)

    group = relationship("TestGroupModel", back_populates="members")


# ========== 牌库组合已出记录（Mock 发牌去重） ==========
class CardTypePlayedModel(Base):
    __tablename__ = "card_type_played"

    id = Column(String(32), primary_key=True, default=_uuid)
    app_id = Column(String(32), ForeignKey("app_ids.id", ondelete="CASCADE"), nullable=False, index=True)
    card_type = Column(String(32), nullable=False, index=True)
    item_id = Column(Integer, nullable=False, comment="all_card_types.txt 中的 id")
    scenario_id = Column(String(32), nullable=True, comment="触发发牌的场景 ID")
    created_at = Column(DateTime, default=_utcnow)


# ========== 测试组牌局运行时（热路径，按步 upsert） ==========
class TestGroupRoundRuntimeModel(Base):
    __tablename__ = "test_group_round_runtime"

    test_group_id = Column(
        String(32),
        ForeignKey("test_groups.id", ondelete="CASCADE"),
        primary_key=True,
        comment="当前进行中的测试组轮次",
    )
    scenario_index = Column(Integer, nullable=False, default=0)
    deal_round_index = Column(Integer, nullable=False, default=0)
    scenario_id = Column(String(32), default="", comment="当前场景 ID")
    current_step = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)


class TestGroupTimelineStepRuntimeModel(Base):
    __tablename__ = "test_group_timeline_step_runtime"

    id = Column(String(32), primary_key=True, default=_uuid)
    test_group_id = Column(
        String(32),
        ForeignKey("test_groups.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_no = Column(Integer, nullable=False)
    actor = Column(String(16), default="")
    action = Column(String(64), default="")
    command = Column(String(64), default="")
    cards = Column(JSON, default=list)
    card_type = Column(String(32), default="")
    minor_size = Column(Integer, nullable=True)
    source = Column(String(64), default="")
    purpose = Column(Text, default="")
    status = Column(String(16), default="pending")
    compare_result = Column(String(32), default="")
    auto_skipped = Column(Boolean, default=False)
    auto_reason = Column(String(128), default="")
    device_id = Column(String(128), default="")
    before_snapshot = Column(JSON, default=dict)
    after_snapshot = Column(JSON, default=dict)
    before_screenshot_url = Column(String(512), default="")
    after_screenshot_url = Column(String(512), default="")
    result = Column(JSON, default=dict)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("test_group_id", "step_no", name="uq_tg_timeline_runtime_group_step"),
    )


class TestGroupSetupEventRuntimeModel(Base):
    __tablename__ = "test_group_setup_event_runtime"

    id = Column(String(32), primary_key=True, default=_uuid)
    test_group_id = Column(
        String(32),
        ForeignKey("test_groups.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_no = Column(Integer, nullable=False, default=99)
    method = Column(String(64), nullable=False, default="")
    actor = Column(String(16), default="")
    device_id = Column(String(128), default="")
    session_id = Column(String(64), default="")
    status = Column(String(16), default="done")
    message = Column(Text, default="")
    screenshot_url = Column(String(512), default="")
    source = Column(String(32), default="setup")
    recorded_at = Column(DateTime, default=_utcnow)

    __table_args__ = (
        UniqueConstraint(
            "test_group_id",
            "method",
            "actor",
            "session_id",
            name="uq_tg_setup_runtime_group_method_actor_session",
        ),
    )


class RobotSessionExecutionStepRuntimeModel(Base):
    __tablename__ = "robot_session_execution_step_runtime"

    id = Column(String(32), primary_key=True, default=_uuid)
    session_id = Column(String(64), nullable=False, index=True)
    test_group_id = Column(String(32), nullable=False, index=True)
    step_no = Column(Integer, nullable=False)
    action_id = Column(String(128), default="")
    robot_role_id = Column(String(8), default="")
    payload = Column(JSON, default=dict)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("session_id", "step_no", name="uq_robot_session_step_runtime_session_step"),
    )


# ========== 测试组牌局归档（冷数据，对局结束 copy） ==========
class TestGroupRoundArchiveModel(Base):
    __tablename__ = "test_group_round_archive"

    id = Column(String(32), primary_key=True, default=_uuid)
    test_group_id = Column(
        String(32),
        ForeignKey("test_groups.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    page_no = Column(Integer, nullable=False, default=1)
    scenario_index = Column(Integer, nullable=False, default=0)
    scenario_id = Column(String(32), default="")
    deal_round_index = Column(Integer, nullable=False, default=0)
    deal_round_no = Column(Integer, nullable=False, default=1)
    rounds_per_scenario = Column(Integer, nullable=False, default=1)
    status = Column(String(16), default="completed")
    archived_at = Column(DateTime, default=_utcnow)
    banker = Column(Integer, nullable=True)
    init_hands = Column(JSON, default=dict)
    bottom_cards = Column(JSON, default=list)
    full_play_sequence = Column(JSON, default=list)
    current_step = Column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint(
            "test_group_id",
            "scenario_index",
            "deal_round_index",
            name="uq_tg_round_archive_group_scenario_deal",
        ),
    )


class TestGroupTimelineStepArchiveModel(Base):
    __tablename__ = "test_group_timeline_step_archive"

    id = Column(String(32), primary_key=True, default=_uuid)
    round_archive_id = Column(
        String(32),
        ForeignKey("test_group_round_archive.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_no = Column(Integer, nullable=False)
    actor = Column(String(16), default="")
    action = Column(String(64), default="")
    command = Column(String(64), default="")
    cards = Column(JSON, default=list)
    card_type = Column(String(32), default="")
    minor_size = Column(Integer, nullable=True)
    source = Column(String(64), default="")
    purpose = Column(Text, default="")
    status = Column(String(16), default="pending")
    compare_result = Column(String(32), default="")
    auto_skipped = Column(Boolean, default=False)
    auto_reason = Column(String(128), default="")
    device_id = Column(String(128), default="")
    before_snapshot = Column(JSON, default=dict)
    after_snapshot = Column(JSON, default=dict)
    before_screenshot_url = Column(String(512), default="")
    after_screenshot_url = Column(String(512), default="")
    result = Column(JSON, default=dict)


class TestGroupSetupEventArchiveModel(Base):
    __tablename__ = "test_group_setup_event_archive"

    id = Column(String(32), primary_key=True, default=_uuid)
    round_archive_id = Column(
        String(32),
        ForeignKey("test_group_round_archive.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    order_no = Column(Integer, nullable=False, default=99)
    method = Column(String(64), nullable=False, default="")
    actor = Column(String(16), default="")
    device_id = Column(String(128), default="")
    session_id = Column(String(64), default="")
    status = Column(String(16), default="done")
    message = Column(Text, default="")
    screenshot_url = Column(String(512), default="")
    source = Column(String(32), default="setup")
    recorded_at = Column(DateTime, default=_utcnow)