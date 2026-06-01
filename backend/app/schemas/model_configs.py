from pydantic import BaseModel, Field


class ModelConfigSchema(BaseModel):
    id: str
    name: str
    provider: str = "openai"
    model: str
    api_key_masked: str = ""
    base_url: str = ""
    organization: str = ""
    temperature: float = 0.7
    max_tokens: int = 4096
    top_p: float = 1.0
    frequency_penalty: float = 0.0
    presence_penalty: float = 0.0
    timeout_seconds: int = 60
    description: str = ""
    is_default: bool = False
    is_active: bool = True
    created_at: str = ""
    updated_at: str = ""


class ModelConfigCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    provider: str = "openai"
    model: str = Field(..., min_length=1, max_length=128)
    api_key: str = ""
    base_url: str = ""
    organization: str = ""
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_tokens: int = Field(default=4096, ge=1, le=128000)
    top_p: float = Field(default=1.0, ge=0, le=1)
    frequency_penalty: float = Field(default=0.0, ge=-2, le=2)
    presence_penalty: float = Field(default=0.0, ge=-2, le=2)
    timeout_seconds: int = Field(default=60, ge=5, le=600)
    description: str = ""
    is_default: bool = False
    is_active: bool = True


class ModelConfigUpdate(BaseModel):
    name: str | None = None
    provider: str | None = None
    model: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    organization: str | None = None
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1, le=128000)
    top_p: float | None = Field(default=None, ge=0, le=1)
    frequency_penalty: float | None = Field(default=None, ge=-2, le=2)
    presence_penalty: float | None = Field(default=None, ge=-2, le=2)
    timeout_seconds: int | None = Field(default=None, ge=5, le=600)
    description: str | None = None
    is_default: bool | None = None
    is_active: bool | None = None
