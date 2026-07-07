"""场景牌量校验：按牌副数限制各点数张数。"""

from __future__ import annotations

from app.utils.scenario_validate import (
    collect_scenario_rank_counts,
    validate_scenario_card_counts,
)


def _scenario(
  init_hands: dict[str, list[str]],
  play_sequence: list[dict] | None = None,
  bottom: list[str] | None = None,
) -> dict:
    backend: dict = {"init_hands": init_hands}
    if bottom is not None:
        backend["bottom_cards"] = bottom
    return {
        "backend_payload": backend,
        "table_state": {"hands": init_hands},
        "play_sequence": play_sequence or [],
    }


def test_collect_rank_counts_uses_max_of_hand_and_throws():
    data = _scenario(
        {"0": ["Card_R3"], "1": [], "2": []},
        play_sequence=[
            {"step": 1, "actor": "0", "action": "Btn_Throw", "cards": ["Card_R3", "Card_B3"]},
        ],
    )
    counts, issues = collect_scenario_rank_counts(data, role_count=3)
    assert issues == []
    assert counts["3"] == 2


def test_validate_one_deck_accepts_four_of_rank():
    data = _scenario(
        {
            "0": ["Card_R3", "Card_B3", "Card_R4", "Card_B4"],
            "1": [],
            "2": [],
        }
    )
    assert validate_scenario_card_counts(data, deck_count=1) == []


def test_validate_one_deck_rejects_fifth_rank():
    data = _scenario(
        {
            "0": ["Card_R3", "Card_B3", "Card_R3", "Card_B3", "Card_R3"],
            "1": ["Card_B3", "Card_R3"],
            "2": [],
        }
    )
    issues = validate_scenario_card_counts(data, deck_count=1)
    assert any("3" in x and "超过" in x for x in issues)


def test_validate_one_deck_rejects_extra_joker():
    data = _scenario(
        {
            "0": ["Card_BL", "Card_BL"],
            "1": [],
            "2": [],
        }
    )
    issues = validate_scenario_card_counts(data, deck_count=1)
    assert any("小王" in x for x in issues)


def test_validate_two_decks_allows_eight_of_rank():
    data = _scenario(
        {
            "0": ["Card_R3", "Card_B3", "Card_R3", "Card_B3"],
            "1": ["Card_R3", "Card_B3", "Card_R3", "Card_B3"],
            "2": [],
        }
    )
    assert validate_scenario_card_counts(data, deck_count=2) == []


def test_validate_two_decks_allows_two_jokers_each():
    data = _scenario(
        {
            "0": ["Card_BL", "Card_RB"],
            "1": ["Card_BL", "Card_RB"],
            "2": [],
        }
    )
    assert validate_scenario_card_counts(data, deck_count=2) == []
