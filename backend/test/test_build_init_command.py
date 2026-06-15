"""build_init_command_for_role 单元测试。"""

from app.services.robot_session_service import build_init_command_for_role


def test_protagonist_gets_protagonist_actions():
    app_ms = {
        "config": {"protagonist_robot_id": "0", "supporting_robot_ids": ["1", "2"]},
        "protagonist_actions": [
            {"step": 1, "command": "Btn_Ready", "cards": [], "purpose": "主角准备"},
        ],
        "supporting_actions": [
            {"step": 1, "command": "Btn_Pass", "cards": [], "purpose": "配角不叫"},
        ],
        "verify_points": ["进入出牌阶段"],
    }
    cmd = build_init_command_for_role(
        {"backend_payload": {"init_hands": {"0": ["Card_R3"]}}},
        scene_role_id="0",
        robot_role_id="0",
        app_match_setup=app_ms,
    )
    assert cmd.role_type == "protagonist"
    assert cmd.robot_role_id == "0"
    assert cmd.scene_role_id == "0"
    assert len(cmd.init_actions) == 1
    assert cmd.init_actions[0]["command"] == "Btn_Ready"
    assert cmd.supporting_actions == []


def test_supporting_gets_supporting_actions():
    app_ms = {
        "config": {"protagonist_robot_id": "0", "supporting_robot_ids": ["1", "2"]},
        "protagonist_actions": [
            {"step": 1, "command": "Btn_Ready", "cards": [], "purpose": "主角准备"},
        ],
        "supporting_actions": [
            {"step": 1, "command": "Btn_Pass", "cards": [], "purpose": "配角不叫"},
        ],
    }
    cmd = build_init_command_for_role(
        {},
        scene_role_id="0",
        robot_role_id="1",
        app_match_setup=app_ms,
    )
    assert cmd.role_type == "supporting"
    assert cmd.robot_role_id == "1"
    assert cmd.scene_role_id == "0"
    assert len(cmd.init_actions) == 1
    assert cmd.init_actions[0]["command"] == "Btn_Pass"
    assert cmd.supporting_actions == cmd.init_actions


def test_robot_payload_excludes_hands_and_protagonist():
    from app.schemas.robot_sessions import init_command_to_robot

    app_ms = {
        "config": {"protagonist_robot_id": "0", "supporting_robot_ids": ["1"]},
        "protagonist_actions": [{"step": 1, "command": "Btn_Ready", "cards": [], "purpose": "p"}],
        "supporting_actions": [{"step": 1, "command": "Btn_Pass", "cards": [], "purpose": "s"}],
    }
    cmd = build_init_command_for_role(
        {"backend_payload": {"init_hands": {"0": ["Card_R3"], "1": ["Card_R5"]}}},
        scene_role_id="0",
        robot_role_id="0",
        app_match_setup=app_ms,
    )
    robot = init_command_to_robot(cmd)
    dumped = robot.model_dump()
    assert "init_hands" not in dumped
    assert "protagonist_actions" not in dumped
    assert len(robot.init_actions) == 1
