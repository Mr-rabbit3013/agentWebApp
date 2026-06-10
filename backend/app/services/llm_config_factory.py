"""从 ModelConfig 构建 LLMConfig。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.core.config import settings
from app.services.llm_service import LLMConfig

if TYPE_CHECKING:
    from app.models import ModelConfigModel


def llm_config_from_model(default_config: ModelConfigModel | None) -> LLMConfig:
    if not default_config or not (default_config.api_key or "").strip():
        return LLMConfig()
    return LLMConfig(
        api_key=default_config.api_key.strip(),
        model=(default_config.model or "").strip(),
        base_url=(default_config.base_url or "").strip(),
        temperature=default_config.temperature if default_config.temperature is not None else 0.5,
        max_tokens=default_config.max_tokens or 128000,
        request_timeout=default_config.timeout_seconds or settings.llm_request_timeout,
    )
