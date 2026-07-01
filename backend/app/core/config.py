import os
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# 后端根目录（config.py 位于 app/core/ 下，向上两级）
_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AgentWebApp API"
    debug: bool = True
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # 数据库配置（本地 sqlite / 线上 mysql）
    db_driver: str = "sqlite"  # "sqlite" | "mysql"
    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_user: str = "root"
    db_password: str = ""
    db_name: str = "agent_web_app"

    # 文档存储路径
    datasheet_dir: str = "datasheet"

    # 大模型配置
    dashscope_api_key: str = ""
    llm_model: str = "deepseek-v4-pro"
    embedding_model: str = "text-embedding-v3"
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_temperature: float = 0.5
    llm_max_tokens: int = 128000
    llm_request_timeout: int = 900  # DashScope HTTP 读超时（秒），默认 300 易在长输出时超时
    vector_store_dir: str = "faiss_index"

    # RPA 设备连接（engine_core.async_main_with_websocket，子进程隔离）
    rpa_target_id: str = ""
    rpa_ws_role: str = "robot"
    rpa_logger_switch: bool = True
    rpa_ws_connect_timeout: float = 30.0
    device_reconnect_on_startup: bool = False

    # Worker 轮询 Robot 会话 API
    robot_session_api_base: str = "http://127.0.0.1:8000/api/v1"
    robot_session_pending_poll_sec: float = 2.0
    robot_session_perception_timeout_sec: float = 120.0
    robot_session_next_round_timeout_sec: float = 120.0
    robot_mock_default_scenario_id: str = ""

    # Worker 子进程日志目录（相对项目根目录 AgentWebApp/）
    worker_logs_dir: str = "logs"

    # 造牌服务（POST /api/makedeal/start）
    make_deal_api_url: str = "http://192.168.102.53:5000/api/makedeal/start"
    make_deal_http_timeout_sec: float = 90.0
    make_deal_room_id: int = 14492
    make_deal_razz_value: int = 12
    make_deal_banker: int = 1

    # 牌型数据目录（all_card_types.txt）
    card_types_data_dir: str = "data"

    @property
    def card_types_data_path(self) -> str:
        path = os.path.join(_BACKEND_DIR, self.card_types_data_dir)
        os.makedirs(path, exist_ok=True)
        return path

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def database_url(self) -> str:
        if self.db_driver == "mysql":
            return (
                f"mysql+pymysql://{self.db_user}:{self.db_password}"
                f"@{self.db_host}:{self.db_port}/{self.db_name}?charset=utf8mb4"
            )
        # sqlite：使用绝对路径，data 目录确保存在
        data_dir = os.path.join(_BACKEND_DIR, "data")
        os.makedirs(data_dir, exist_ok=True)
        return f"sqlite+aiosqlite:///{os.path.join(data_dir, self.db_name)}.db"

    @property
    def datasheet_path(self) -> str:
        path = os.path.join(_BACKEND_DIR, self.datasheet_dir)
        os.makedirs(path, exist_ok=True)
        return path

    @property
    def vector_store_path(self) -> str:
        path = os.path.join(_BACKEND_DIR, self.vector_store_dir)
        os.makedirs(path, exist_ok=True)
        return path

    @property
    def worker_logs_path(self) -> str:
        project_root = os.path.abspath(os.path.join(_BACKEND_DIR, ".."))
        path = os.path.join(project_root, self.worker_logs_dir)
        os.makedirs(path, exist_ok=True)
        return path


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()