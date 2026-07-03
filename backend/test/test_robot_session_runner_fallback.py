"""Worker 感知兜底出牌辅助函数测试。"""

from __future__ import annotations

from app.workers.robot_session_runner import (
    ReversalEvent,
    build_antihost_fallback_action,
    build_execute_scene_action_payload,
    build_orphan_hand_play_action,
    build_perception_fallback_action,
    cards_to_scene_encoding,
    first_perception_scene_token,
    perception_my_hand_tokens,
    scene_token_to_card_enum,
)


def test_first_perception_scene_token_prefers_my_hand():
    event = ReversalEvent(
        action_type="EVENT_GAME_TURN_START",
        action_text="",
        action_view="reversal_control",
        robot_id="dev0",
        extra={
            "classified_cards": {"my_hand": ["2", "K", "A"]},
            "cards": ["2", "A", "K", "J"],
        },
        raw={},
    )
    assert first_perception_scene_token(event) == "2"


def test_build_perception_fallback_action():
    event = ReversalEvent(
        action_type="EVENT_GAME_TURN_START",
        action_text="",
        action_view="reversal_control",
        robot_id="dev0",
        extra={"classified_cards": {"my_hand": ["K"]}},
        raw={},
    )
    action = build_perception_fallback_action(
        "rs_test",
        event,
        {"queue_head_step": 19, "unplayable_step": 19},
    )
    assert action is not None
    assert action["action_id"] == "act_rs_test_step_19"
    assert action["cards"] == [scene_token_to_card_enum("K")]
    assert action["scene_token"] == "K"


def test_perception_my_hand_tokens():
    event = ReversalEvent(
        action_type="EVENT_GAME_TURN_START",
        action_text="",
        action_view="reversal_control",
        robot_id="dev0",
        extra={"classified_cards": {"my_hand": ["2", "K", "L"]}},
        raw={},
    )
    assert perception_my_hand_tokens(event) == ["2", "K", "L"]


def test_build_antihost_fallback_action():
    import random

    random.seed(42)
    event = ReversalEvent(
        action_type="EVENT_GAME_TURN_START",
        action_text="",
        action_view="reversal_control",
        robot_id="dev0",
        extra={"classified_cards": {"my_hand": ["A", "K", "Q"]}},
        raw={},
    )
    action = build_antihost_fallback_action(
        "rs_test",
        event,
        {"queue_head_step": 12, "waiting_global_step": 11},
    )
    assert action is not None
    assert action["action_id"] == "act_rs_test_step_12"
    assert action.get("antihost_from_perception") is True
    assert action["scene_token"] in {"A", "K", "Q"}


def test_build_orphan_hand_play_action():
    event = ReversalEvent(
        action_type="EVENT_GAME_TURN_START",
        action_text="",
        action_view="reversal_control",
        robot_id="dev0",
        extra={"classified_cards": {"my_hand": ["L", "K"]}},
        raw={},
    )
    action = build_orphan_hand_play_action("rs_test", event)
    assert action is not None
    assert action.get("orphan_hand_play") is True
    assert action["scene_token"] in {"L", "K"}
    assert action["cards"] == [scene_token_to_card_enum(action["scene_token"])]


def test_cards_to_scene_encoding_and_execute_payload():
    encoded = cards_to_scene_encoding(["Card_R3", "Card_R3", "Card_BL"])
    assert encoded == "3,3,L"
    payload = build_execute_scene_action_payload(
        {"command": "Btn_Throw", "cards": ["Card_R3", "Card_R3", "Card_BL"]},
        session_id="rs_test",
        device_id="dev0",
    )
    assert payload["action"] == "play"
    assert payload["cards"] == "3,3,L"
    assert payload["match_id"] == "rs_test"
