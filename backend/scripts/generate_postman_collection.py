"""从 backend/app/api 路由定义生成 Postman Collection v2.1 JSON。"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

BASE = "{{baseUrl}}/api/v1"


def _url(path: str, query: list[dict[str, str]] | None = None) -> dict[str, Any]:
    clean = path.lstrip("/")
    parts = clean.split("/") if clean else []
    raw = f"{BASE}/{clean}" if clean else BASE
    if query:
        qs = "&".join(f"{q['key']}={q['value']}" for q in query)
        raw = f"{raw}?{qs}"
    return {
        "raw": raw,
        "host": ["{{baseUrl}}"],
        "path": ["api", "v1", *parts],
        **({"query": query} if query else {}),
    }


def _body(raw: str) -> dict[str, Any]:
    return {
        "mode": "raw",
        "raw": raw,
        "options": {"raw": {"language": "json"}},
    }


def _req(
    name: str,
    method: str,
    path: str,
    *,
    query: list[dict[str, str]] | None = None,
    body: str | None = None,
    desc: str = "",
) -> dict[str, Any]:
    request: dict[str, Any] = {
        "method": method.upper(),
        "header": [{"key": "Content-Type", "value": "application/json"}],
        "url": _url(path, query),
    }
    if body is not None:
        request["body"] = _body(body)
    if desc:
        request["description"] = desc
    return {"name": name, "request": request, "response": []}


def _folder(name: str, items: list[dict[str, Any]], desc: str = "") -> dict[str, Any]:
    folder: dict[str, Any] = {"name": name, "item": items}
    if desc:
        folder["description"] = desc
    return folder


def build_collection() -> dict[str, Any]:
    items: list[dict[str, Any]] = [
        _folder(
            "health",
            [
                _req("Health Check", "GET", "health", desc="服务健康检查"),
            ],
        ),
        _folder(
            "dashboard",
            [
                _req(
                    "Dashboard Stats",
                    "GET",
                    "dashboard/stats",
                    query=[
                        {"key": "page", "value": "1"},
                        {"key": "page_size", "value": "10"},
                    ],
                    desc="仪表盘设备统计",
                ),
            ],
        ),
        _folder(
            "documents",
            [
                _req(
                    "List Documents",
                    "GET",
                    "documents",
                    query=[{"key": "app_id", "value": "{{app_id}}", "description": "应用内部 ID"}],
                ),
                _req(
                    "Upload Document (JSON)",
                    "POST",
                    "documents/upload",
                    body=json.dumps(
                        {
                            "app_id": "{{app_id}}",
                            "filename": "rules.txt",
                            "content": "文档内容",
                            "description": "可选描述",
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Upload Document File",
                    "POST",
                    "documents/upload-file",
                    desc="multipart/form-data: app_id, file, description",
                ),
                _req("Delete Document", "DELETE", "documents/{{doc_id}}"),
                _req("Get Document Content", "GET", "documents/{{doc_id}}/content"),
                _req("Get Document Chunks", "GET", "documents/{{doc_id}}/chunks"),
            ],
        ),
        _folder(
            "app-ids",
            [
                _req("List App IDs", "GET", "app-ids"),
                _req(
                    "Create App ID",
                    "POST",
                    "app-ids",
                    body=json.dumps(
                        {
                            "app_id": "com.example.game",
                            "name": "示例游戏",
                            "description": "",
                            "role_count": 3,
                            "test_rules": ["斗地主规则"],
                            "generate_match_setup": False,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Update App ID",
                    "PUT",
                    "app-ids/{{app_id}}",
                    body=json.dumps(
                        {"name": "新名称", "role_count": 3, "regenerate_match_setup": False},
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Generate Match Setup",
                    "POST",
                    "app-ids/{{app_id}}/generate-match-setup",
                    query=[{"key": "hint", "value": ""}],
                ),
                _req("Delete App ID", "DELETE", "app-ids/{{app_id}}"),
            ],
        ),
        _folder(
            "game-rules",
            [
                _req(
                    "List Rules",
                    "GET",
                    "game-rules",
                    query=[{"key": "keyword", "value": ""}],
                ),
                _req(
                    "Create Rule",
                    "POST",
                    "game-rules",
                    body=json.dumps(
                        {
                            "app_id": "",
                            "rule_name": "斗地主规则",
                            "rule_type": "card",
                            "description": "",
                            "content": "# 规则内容",
                            "version": "1.0",
                            "is_active": True,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Update Rule",
                    "PUT",
                    "game-rules/{{rule_id}}",
                    body=json.dumps({"content": "更新内容"}, ensure_ascii=False, indent=2),
                ),
                _req("Delete Rule", "DELETE", "game-rules/{{rule_id}}"),
                _req("List Rules By App", "GET", "game-rules/by-app/{{app_id}}"),
            ],
        ),
        _folder(
            "chat",
            [
                _req(
                    "Send Message",
                    "POST",
                    "chat/send",
                    body=json.dumps(
                        {"app_id": "{{app_id}}", "session_id": "", "content": "你好", "hint": ""},
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Stream Chat (SSE)",
                    "POST",
                    "chat/stream",
                    body=json.dumps(
                        {"app_id": "{{app_id}}", "session_id": "", "content": "你好"},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    desc="返回 text/event-stream",
                ),
                _req(
                    "Upload Chat",
                    "POST",
                    "chat/upload",
                    body=json.dumps(
                        {
                            "app_id": "{{app_id}}",
                            "session_id": "",
                            "content": "分析附件",
                            "file_name": "note.txt",
                            "file_content": "附件内容",
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Generate Test Cases (SSE)",
                    "POST",
                    "chat/generate-cases",
                    body=json.dumps(
                        {"app_id": "{{app_id}}", "content": "", "hint": "生成测试用例"},
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "List Sessions",
                    "GET",
                    "chat/sessions",
                    query=[{"key": "app_id", "value": "{{app_id}}"}],
                ),
                _req("List Session Records", "GET", "chat/sessions/{{session_id}}/records"),
                _req(
                    "Generate Scenario (SSE)",
                    "POST",
                    "chat/generate-scenario",
                    body=json.dumps(
                        {
                            "app_id": "{{app_id}}",
                            "test_case_ids": ["{{case_id}}"],
                            "hint": "",
                            "match_setup_config": None,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Generate Match Setup",
                    "POST",
                    "chat/generate-match-setup",
                    body=json.dumps(
                        {
                            "app_id": "{{app_id}}",
                            "hint": "",
                            "match_setup_config": {},
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Import Test Cases",
                    "POST",
                    "chat/import-test-cases",
                    body=json.dumps(
                        {
                            "app_id": "{{app_id}}",
                            "items": [
                                {
                                    "title": "用例标题",
                                    "prompt": "测试步骤",
                                    "expected": "预期结果",
                                    "priority": 0,
                                    "tags": [],
                                }
                            ],
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
            ],
        ),
        _folder(
            "rule-pool",
            [_req("List Available Rules", "GET", "rule-pool", desc="规则库标题列表")],
        ),
        _folder(
            "model-configs",
            [
                _req(
                    "List Model Configs",
                    "GET",
                    "model-configs",
                    query=[{"key": "keyword", "value": ""}],
                ),
                _req("Get Default Model Config", "GET", "model-configs/default"),
                _req(
                    "Create Model Config",
                    "POST",
                    "model-configs",
                    body=json.dumps(
                        {
                            "name": "GPT-4",
                            "provider": "openai",
                            "model": "gpt-4",
                            "api_key": "sk-xxx",
                            "base_url": "",
                            "is_default": True,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Update Model Config",
                    "PUT",
                    "model-configs/{{config_id}}",
                    body=json.dumps({"name": "新名称"}, ensure_ascii=False, indent=2),
                ),
                _req("Delete Model Config", "DELETE", "model-configs/{{config_id}}"),
            ],
        ),
        _folder(
            "devices",
            [
                _req(
                    "Register Device",
                    "POST",
                    "devices/register",
                    body=json.dumps(
                        {
                            "device_id": "RFCX60B0LBN",
                            "device_name": "Robot-1",
                            "ip": "192.168.1.100",
                            "port": 8080,
                            "ws_url": "ws://192.168.1.100:8080/ws",
                            "target_id": "RFCX60B0LBN",
                            "game_device_id": "",
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Unregister Device",
                    "POST",
                    "devices/unregister",
                    body=json.dumps({"device_id": "{{device_id}}"}, ensure_ascii=False, indent=2),
                ),
                _req("List Devices", "GET", "devices"),
                _req(
                    "Simulate Devices",
                    "POST",
                    "devices/simulate",
                    body=json.dumps({"count": 3, "name_prefix": "mock-robot"}, ensure_ascii=False, indent=2),
                ),
                _req("Clear Simulated Devices", "POST", "devices/simulate/clear"),
                _req("Get Device", "GET", "devices/{{device_id}}"),
                _req("Disconnect Device", "POST", "devices/{{device_id}}/disconnect"),
                _req("Delete Device", "DELETE", "devices/{{device_id}}"),
            ],
        ),
        _folder(
            "card-types",
            [
                _req("Card Type Summary", "GET", "card-types/summary"),
                _req(
                    "List Card Type Items",
                    "GET",
                    "card-types/single",
                    query=[
                        {"key": "page", "value": "1"},
                        {"key": "page_size", "value": "50"},
                        {"key": "minor_size", "value": "", "disabled": True},
                    ],
                    desc="card_type 示例: single, couple, triple, bomb, rocket 等",
                ),
            ],
        ),
        _folder(
            "test-cases",
            [
                _req(
                    "List Test Cases",
                    "GET",
                    "test-cases",
                    query=[{"key": "app_id", "value": "{{app_id}}"}],
                ),
                _req(
                    "Export Test Report",
                    "GET",
                    "test-cases/report",
                    query=[{"key": "app_id", "value": "{{app_id}}"}],
                ),
                _req(
                    "Download Report CSV",
                    "GET",
                    "test-cases/report/download",
                    query=[{"key": "app_id", "value": "{{app_id}}"}],
                ),
                _req(
                    "Download Report JSON",
                    "GET",
                    "test-cases/report/download-json",
                    query=[{"key": "app_id", "value": "{{app_id}}"}],
                ),
                _req(
                    "Batch Reset Scenarios",
                    "POST",
                    "test-cases/batch-reset",
                    query=[
                        {"key": "app_id", "value": "{{app_id}}"},
                        {"key": "clear_scenarios", "value": "true"},
                        {"key": "reset_case_status", "value": "true"},
                    ],
                ),
                _req("Get Test Case Detail", "GET", "test-cases/{{case_id}}"),
                _req(
                    "Create Test Scenario",
                    "POST",
                    "test-cases/{{case_id}}/scenarios",
                    body=json.dumps(
                        {
                            "test_case_id": "{{case_id}}",
                            "app_id": "{{app_id}}",
                            "title": "场景标题",
                            "summary": "摘要",
                            "scenario_json": {},
                            "scenario_raw": "",
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req("Delete Test Scenario", "DELETE", "test-cases/{{case_id}}/scenarios/{{scenario_id}}"),
                _req("Delete Test Case", "DELETE", "test-cases/{{case_id}}"),
            ],
        ),
        _folder(
            "test-groups",
            [
                _req(
                    "List Test Groups",
                    "GET",
                    "test-groups",
                    query=[
                        {"key": "app_id", "value": "{{app_id}}"},
                        {"key": "include_completed", "value": "false"},
                    ],
                ),
                _req(
                    "Scenario Library",
                    "GET",
                    "test-groups/scenario-library",
                    query=[{"key": "app_id", "value": "{{app_id}}"}],
                ),
                _req("Get Test Group", "GET", "test-groups/{{group_id}}"),
                _req(
                    "Manual Create Test Group",
                    "POST",
                    "test-groups/manual-create",
                    body=json.dumps(
                        {
                            "app_id": "{{app_id}}",
                            "members": [
                                {"role_id": 0, "device_id": "DEVICE_A"},
                                {"role_id": 1, "device_id": "DEVICE_B"},
                                {"role_id": 2, "device_id": "DEVICE_C"},
                            ],
                            "name": "测试组-1",
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    desc="也可传 device_ids 按顺序分配 role_id（兼容旧版）",
                ),
                _req(
                    "Bind Scenarios",
                    "POST",
                    "test-groups/{{group_id}}/bind-scenario",
                    body=json.dumps(
                        {
                            "scenarios": [
                                {"test_scenario_id": "{{scenario_id}}", "test_case_id": "{{case_id}}"}
                            ]
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Update Settings",
                    "PATCH",
                    "test-groups/{{group_id}}/settings",
                    body=json.dumps(
                        {
                            "name": "测试组名称",
                            "room": {"room_id": 12345, "banker": 0, "razz_value": 1},
                            "members": [
                                {"role_id": 0, "device_id": "DEVICE_A"},
                                {"role_id": 1, "device_id": "DEVICE_B"},
                                {"role_id": 2, "device_id": "DEVICE_C"},
                            ],
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req("Start Test Group", "POST", "test-groups/{{group_id}}/start"),
                _req("Get Test Plan", "GET", "test-groups/{{group_id}}/plan"),
                _req("Get Runtime", "GET", "test-groups/{{group_id}}/runtime"),
                _req(
                    "Stop Test Group",
                    "POST",
                    "test-groups/{{group_id}}/stop",
                    body=json.dumps({"reason": "手动中断"}, ensure_ascii=False, indent=2),
                ),
                _req("Cancel Test Group", "POST", "test-groups/{{group_id}}/cancel"),
                _req("Delete Test Group", "DELETE", "test-groups/{{group_id}}"),
            ],
        ),
        _folder(
            "makedeal",
            [
                _req("Get Make Deal Config", "GET", "makedeal/config"),
                _req(
                    "Preview Make Deal",
                    "POST",
                    "makedeal/preview",
                    body=json.dumps({"test_scenario_id": "{{scenario_id}}"}, ensure_ascii=False, indent=2),
                ),
                _req(
                    "Preview Play Script",
                    "POST",
                    "makedeal/play-script-preview",
                    body=json.dumps({"test_scenario_id": "{{scenario_id}}"}, ensure_ascii=False, indent=2),
                ),
                _req(
                    "Start Make Deal",
                    "POST",
                    "makedeal/start",
                    body=json.dumps(
                        {"test_scenario_id": "{{scenario_id}}", "razz_value": None, "banker": None},
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
            ],
        ),
        _folder(
            "robot-sessions",
            [
                _req(
                    "Start Session",
                    "POST",
                    "robot-sessions/start",
                    body=json.dumps(
                        {
                            "device_id": "{{device_id}}",
                            "scenario_id": "{{scenario_id}}",
                            "robot_role_id": "0",
                            "game_device_id": "",
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req("List Sessions", "GET", "robot-sessions"),
                _req(
                    "List Pending Sessions",
                    "GET",
                    "robot-sessions/pending",
                    query=[{"key": "device_id", "value": "{{device_id}}"}],
                ),
                _req(
                    "Get Enter Game",
                    "GET",
                    "robot-sessions/enter-game",
                    query=[{"key": "device_id", "value": "{{device_id}}"}],
                ),
                _req(
                    "Get Ready Game",
                    "GET",
                    "robot-sessions/ready-game",
                    query=[
                        {"key": "device_id", "value": "{{device_id}}"},
                        {"key": "include_room_id", "value": "false"},
                    ],
                ),
                _req(
                    "Query Into Room Turn",
                    "GET",
                    "robot-sessions/into-room-turn",
                    query=[
                        {"key": "device_id", "value": "{{device_id}}"},
                        {"key": "robot_role_id", "value": "0"},
                    ],
                ),
                _req(
                    "Mark Into Room Turn Done",
                    "POST",
                    "robot-sessions/into-room-turn/done",
                    body=json.dumps(
                        {
                            "device_id": "{{device_id}}",
                            "robot_role_id": "0",
                            "session_id": "{{robot_session_id}}",
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req("Get Session Status", "GET", "robot-sessions/{{robot_session_id}}"),
                _req(
                    "Report Session Event",
                    "POST",
                    "robot-sessions/{{robot_session_id}}/events",
                    body=json.dumps(
                        {"phase": "enter_game", "code": 0, "message": "ok"},
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Report Setup Event",
                    "POST",
                    "robot-sessions/{{robot_session_id}}/setup-events",
                    body=json.dumps(
                        {
                            "method": "into_room",
                            "code": 0,
                            "message": "ok",
                            "robot_role_id": "0",
                            "device_id": "{{device_id}}",
                            "screenshot_url": "",
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Get Init Command",
                    "GET",
                    "robot-sessions/{{robot_session_id}}/init-command",
                    query=[{"key": "robot_role_id", "value": "0"}],
                ),
                _req(
                    "Report Perception",
                    "POST",
                    "robot-sessions/{{robot_session_id}}/perception",
                    body=json.dumps(
                        {
                            "robot_role_id": "0",
                            "reversal": {
                                "action_type": "EVENT_GAME_TURN_START",
                                "action_text": "",
                                "action_view": "reversal_control",
                            },
                            "extra": {
                                "is_current_turn_role": True,
                                "current_turn": "0",
                                "cards": [],
                                "classified_cards": {"my_hand": []},
                            },
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Get Next Action",
                    "GET",
                    "robot-sessions/{{robot_session_id}}/next-action",
                    query=[{"key": "robot_role_id", "value": "0"}],
                ),
                _req(
                    "Report Action Result",
                    "POST",
                    "robot-sessions/{{robot_session_id}}/actions/{{action_id}}/result",
                    body=json.dumps(
                        {
                            "robot_role_id": "0",
                            "success": True,
                            "executed_action": "play",
                            "cards_played": ["3", "4", "5"],
                            "before_snapshot": {},
                            "after_snapshot": {},
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Prepare Next Round",
                    "POST",
                    "robot-sessions/{{robot_session_id}}/next-round",
                    body=json.dumps(
                        {
                            "device_id": "{{device_id}}",
                            "trigger_make_deal": True,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req("Delete Session", "DELETE", "robot-sessions/{{robot_session_id}}"),
            ],
            desc="Robot 远程 RPC 会话编排（Worker / Frontend）",
        ),
        _folder(
            "robot-sessions / mock",
            [
                _req(
                    "Mock Start Session",
                    "POST",
                    "robot-sessions/mock/start",
                    body=json.dumps(
                        {
                            "scenario_id": "{{scenario_id}}",
                            "robot_role_id": "0",
                            "device_id": "mock-robot-1",
                            "game_device_id": "",
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req(
                    "Mock Enter Test Match",
                    "POST",
                    "robot-sessions/mock/enter-test-match",
                    body=json.dumps(
                        {
                            "device_id": "{{device_id}}",
                            "scenario_id": "{{scenario_id}}",
                            "robot_role_id": "0",
                            "game_device_id": "",
                            "trigger_make_deal": True,
                            "reconnect_worker": False,
                            "app_id": "{{app_id}}",
                            "session_id": "",
                            "auto_group": True,
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                ),
                _req("Mock Enter Game", "POST", "robot-sessions/mock/{{robot_session_id}}/enter-game"),
                _req("Mock Apply Init", "POST", "robot-sessions/mock/{{robot_session_id}}/apply-init"),
                _req("Mock Inject Perception", "POST", "robot-sessions/mock/{{robot_session_id}}/perception"),
                _req("Mock Tick", "POST", "robot-sessions/mock/{{robot_session_id}}/tick"),
                _req(
                    "Mock Run Until Done",
                    "POST",
                    "robot-sessions/mock/{{robot_session_id}}/run",
                    query=[{"key": "max_ticks", "value": "200"}],
                ),
            ],
            desc="无需真实 Robot 连接的 Mock 测试接口",
        ),
    ]

    return {
        "info": {
            "_postman_id": str(uuid.uuid4()),
            "name": "AgentWebApp API",
            "description": (
                "AgentWebApp 后端 REST API 集合（/api/v1）。\n\n"
                "由 backend/scripts/generate_postman_collection.py 自动生成。\n"
                "导入 Postman 后请配置 Collection Variables：baseUrl、app_id、device_id 等。"
            ),
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "variable": [
            {"key": "baseUrl", "value": "http://127.0.0.1:8000", "type": "string"},
            {"key": "app_id", "value": "", "type": "string", "description": "应用内部 ID（app_ids.id）"},
            {"key": "device_id", "value": "", "type": "string"},
            {"key": "group_id", "value": "", "type": "string"},
            {"key": "case_id", "value": "", "type": "string"},
            {"key": "scenario_id", "value": "", "type": "string"},
            {"key": "robot_session_id", "value": "", "type": "string", "description": "rs_ 开头的会话 ID"},
            {"key": "action_id", "value": "", "type": "string"},
            {"key": "doc_id", "value": "", "type": "string"},
            {"key": "rule_id", "value": "", "type": "string"},
            {"key": "config_id", "value": "", "type": "string"},
            {"key": "session_id", "value": "", "type": "string", "description": "聊天会话 ID"},
        ],
        "item": items,
    }


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    out = root / "docs" / "AgentWebApp.postman_collection.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    collection = build_collection()
    out.write_text(json.dumps(collection, ensure_ascii=False, indent=2), encoding="utf-8")
    count = sum(
        len(f.get("item", []))
        for f in collection["item"]
        if "item" in f
    )
    print(f"Written {out} ({count} requests in {len(collection['item'])} folders)")


if __name__ == "__main__":
    main()
