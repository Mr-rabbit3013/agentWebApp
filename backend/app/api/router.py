from fastapi import APIRouter

from app.api.v1 import (
    health,
    dashboard,
    documents,
    app_ids,
    game_rules,
    document_upload,
    chat,
    rule_pool,
    model_configs,
    devices,
    card_types,
    test_cases,
    test_groups,
    makedeal,
    robot_sessions,
    system_settings,
)

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(health.router, tags=["health"])
api_router.include_router(dashboard.router, tags=["dashboard"])
api_router.include_router(documents.router, tags=["documents"])
api_router.include_router(document_upload.router, tags=["document-upload"])
api_router.include_router(app_ids.router, tags=["app-ids"])
api_router.include_router(game_rules.router, tags=["game-rules"])
api_router.include_router(chat.router, tags=["chat"])
api_router.include_router(rule_pool.router, tags=["rule-pool"])
api_router.include_router(model_configs.router, tags=["model-configs"])
api_router.include_router(devices.router, tags=["devices"])
api_router.include_router(card_types.router, tags=["card-types"])
api_router.include_router(test_cases.router, tags=["test-cases"])
api_router.include_router(test_groups.router, tags=["test-groups"])
api_router.include_router(makedeal.router, tags=["makedeal"])
api_router.include_router(robot_sessions.router, tags=["robot-sessions"])
api_router.include_router(system_settings.router, tags=["system-settings"])