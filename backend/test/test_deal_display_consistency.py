"""发牌展示与 makedeal payload 一致性。"""

from app.business.card_library_deal import (
    banker_robot_role_from_deal_payload,
    init_hands_map_from_deal_payload,
)
from app.services.test_group_service import TestGroupService as TGS


SAMPLE_PAYLOAD = {
    "Chair0": "27|14|40|28|15|41|31|18|32|19|35|22|48|9|38|45|6",
    "Chair1": "29|16|42|30|17|43|33|20|34|21|46|7|0|1|2|3|4",
    "Chair2": "10|23|36|11|24|37|5|44|8|47|12|13|25|26|39|49|50",
    "Bottom": "51|52|53",
    "Banker": 0,
}


def test_init_hands_map_matches_chair_payload():
    hands = init_hands_map_from_deal_payload(SAMPLE_PAYLOAD, role_count=3)
    assert len(hands["0"]) == 17
    assert len(hands["1"]) == 17
    assert len(hands["2"]) == 17
    assert len(hands["2"]) == 17


def test_banker_robot_role_from_payload_chair_seat():
    assert banker_robot_role_from_deal_payload(SAMPLE_PAYLOAD, role_count=3) == 0


def test_deal_display_from_payload_roundtrip():
    init_hands, banker, bottom = TGS._deal_display_from_payload(SAMPLE_PAYLOAD, 3)
    assert banker == 0
    assert len(bottom) == 3
    assert init_hands == init_hands_map_from_deal_payload(SAMPLE_PAYLOAD, role_count=3)


def test_active_deal_matches_round():
    active = {"scenario_index": 0, "deal_round_index": 0}
    assert TGS._active_deal_matches_round(active, 0, 0) is True
    assert TGS._active_deal_matches_round(active, 1, 0) is False
    assert TGS._active_deal_matches_round(None, 0, 0) is False
