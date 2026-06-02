from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.model_configs import ModelConfigSchema, ModelConfigCreate, ModelConfigUpdate
from app.services.model_config_service import ModelConfigService

router = APIRouter(prefix="/model-configs", tags=["model-configs"])


def _mask_api_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}****{key[-4:]}"


def _to_schema(obj) -> ModelConfigSchema:
    return ModelConfigSchema(
        id=obj.id,
        name=obj.name,
        provider=obj.provider or "openai",
        model=obj.model,
        api_key_masked=_mask_api_key(obj.api_key or ""),
        base_url=obj.base_url or "",
        organization=obj.organization or "",
        temperature=obj.temperature if obj.temperature is not None else 0.7,
        max_tokens=obj.max_tokens or 128000,
        top_p=obj.top_p if obj.top_p is not None else 1.0,
        frequency_penalty=obj.frequency_penalty or 0.0,
        presence_penalty=obj.presence_penalty or 0.0,
        timeout_seconds=obj.timeout_seconds or 60,
        description=obj.description or "",
        is_default=bool(obj.is_default),
        is_active=bool(obj.is_active) if obj.is_active is not None else True,
        created_at=obj.created_at.strftime("%Y-%m-%d %H:%M") if obj.created_at else "",
        updated_at=obj.updated_at.strftime("%Y-%m-%d %H:%M") if obj.updated_at else "",
    )


def _create_to_db(payload: ModelConfigCreate) -> dict:
    data = payload.model_dump()
    api_key = data.pop("api_key", "")
    return {**data, "api_key": api_key}


def _update_to_db(payload: ModelConfigUpdate) -> dict:
    data = payload.model_dump(exclude_unset=True)
    api_key = data.pop("api_key", None)
    if api_key is not None and api_key != "":
        data["api_key"] = api_key
    return data


@router.get("", response_model=list[ModelConfigSchema])
async def list_model_configs(
    keyword: str = Query(default="", description="搜索配置名或模型"),
    db: AsyncSession = Depends(get_db),
):
    svc = ModelConfigService(db)
    items = await svc.list_all(keyword=keyword)
    return [_to_schema(it) for it in items]


@router.get("/default", response_model=ModelConfigSchema)
async def get_default_model_config(db: AsyncSession = Depends(get_db)):
    svc = ModelConfigService(db)
    obj = await svc.get_default()
    if not obj:
        raise HTTPException(status_code=404, detail="未设置默认模型配置")
    return _to_schema(obj)


@router.post("", response_model=ModelConfigSchema, status_code=201)
async def create_model_config(
    payload: ModelConfigCreate,
    db: AsyncSession = Depends(get_db),
):
    svc = ModelConfigService(db)
    obj = await svc.create(_create_to_db(payload))
    return _to_schema(obj)


@router.put("/{config_id}", response_model=ModelConfigSchema)
async def update_model_config(
    config_id: str,
    payload: ModelConfigUpdate,
    db: AsyncSession = Depends(get_db),
):
    svc = ModelConfigService(db)
    data = _update_to_db(payload)
    obj = await svc.update(config_id, data)
    if not obj:
        raise HTTPException(status_code=404, detail="配置不存在")
    return _to_schema(obj)


@router.delete("/{config_id}", status_code=204)
async def delete_model_config(config_id: str, db: AsyncSession = Depends(get_db)):
    svc = ModelConfigService(db)
    ok = await svc.delete(config_id)
    if not ok:
        raise HTTPException(status_code=404, detail="配置不存在")
