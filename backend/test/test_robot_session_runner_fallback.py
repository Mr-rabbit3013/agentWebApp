"""Worker 感知兜底出牌辅助函数测试。"""

from __future__ import annotations

from app.workers.robot_session_runner import (
    ReversalEvent,
    build_perception_fallback_action,
    first_perception_scene_token,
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
