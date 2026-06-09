# -*- coding: utf-8 -*-
"""LLM 输出验证用样例数据与 case 定义（含提示词索引映射）。"""

# prompts.py 中提示词索引说明（与测试入口一一对应）
PROMPT_INDEX_CATALOG = """
提示词索引（app/core/prompts.py）
────────────────────────────────────────────────────────────
P1  提示词 1：主打出牌测试
    System  → ACTIVE_PROMPT + build_active_prompt()
    User    → ACTIVE_USER_TEMPLATE
    测试入口 → gen_active

P2  提示词 2：跟牌对抗测试
    System  → FOLLOW_PROMPT + build_follow_prompt()
    User    → FOLLOW_USER_TEMPLATE
    测试入口 → gen_follow

P3  提示词 3：特殊牌型测试
    System  → SPECIAL_PROMPT + build_special_prompt()
    User    → SPECIAL_USER_TEMPLATE
    测试入口 → gen_special

P4  提示词 4：测试场景生成（单用例→单场景）
    System  → SCENARIO_PROMPT + build_scenario_prompt() + _scenario_variant_extra()
    User    → SCENARIO_VARIANT_USER_TEMPLATES[variant]
    测试入口 → scenario_*（见下方各 case 的 variant 字段）

P5  提示词 5：完整牌局剧本（全角色可控 + 多牌组）
    System  → PLAY_SCRIPT_PROMPT + build_play_script_prompt()
    User    → PLAY_SCRIPT_USER_TEMPLATE
    测试入口 → gen_play_script / gen_play_script_antagonist
────────────────────────────────────────────────────────────
"""

# ---- 提示词 5：完整牌局剧本编排需求 ----

SAMPLE_PLAY_SCRIPT_BRIEF_MULTI = {
    "title": "多牌型组合轮测剧本",
    "objective": "通过 3 个牌组轮测主打出牌、跟牌对抗、炸弹压制，全角色由剧本控制",
    "target_card_types": [
        "single",
        "couple",
        "triple",
        "bomb",
        "single_series",
        "four",
    ],
    "robot_role": "farmer_up",
    "notes": "每组牌局需含对手 script 出牌与 robot 应对；牌面不重复。",
}

SAMPLE_PLAY_SCRIPT_BRIEF_ANTAGONIST = {
    "title": "跟牌对抗专项剧本",
    "objective": "2 个牌组专注跟牌：对手先出，机器人压牌/Pass/要不起",
    "target_card_types": ["single", "couple", "bomb", "rocket"],
    "robot_role": "landlord",
    "notes": "强调 controlled_by=script 的对手步骤与 Btn_Pass/Btn_NoAfford。",
}

SAMPLE_RULES = """## 斗地主规则（样例）
- 3 人玩法，一副 54 张牌
- 牌面大小：3 < 4 < … < K < A < 2 < 小王 < 大王
- 炸弹（四张相同）可压非炸弹牌型；火箭（大小王）最大
- 顺子至少 5 张连续单牌，不能含 2 和大小王
- 叫地主后确定地主，地主 20 张、农民各 17 张
"""

SAMPLE_USER_HINT = "请额外覆盖「手牌只剩一张时主动出牌」的边界场景。"

SAMPLE_CARD_TYPE_EXAMPLES = """样例组合（single）：
- cards 抽象：任意单张中型牌面
- type=single, minor_size=0

样例组合（couple）：
- cards 抽象：任意对子
- type=couple, minor_size=0
"""

SAMPLE_TEST_CASE_ACTIVE = {
    "title": "主打出牌-单张识别",
    "prompt": "验证玩家主动出一张单张时，系统正确识别为 single 并允许出牌",
    "expected": "出牌成功且识别为 single",
    "tags": ["牌型识别", "主打出牌", "single"],
}

SAMPLE_TEST_CASE_FOLLOW = {
    "title": "跟牌对抗-单张压制",
    "prompt": "对手出一张较小单张，我方出更大单张应压牌成功",
    "expected": "压牌成功，验证同类牌型大小比较",
    "tags": ["同类压制", "跟牌对抗", "single"],
}

SAMPLE_TEST_CASE_SPECIAL = {
    "title": "特殊牌型-四带两单",
    "prompt": "验证四张相同带两个单张（four, minor_size=2）与炸弹的区分",
    "expected": "出牌成功识别为 four，非 bomb",
    "tags": ["特殊组合", "特殊牌型", "four"],
}

# ---- 1. 测试用例生成（CSV）----

LLM_TEST_CASE_GEN_CASES = [
    {
        "id": "gen_active",
        "name": "测试用例生成-主打出牌",
        "kind": "active",
        "direction": "主打出牌",
        "rules": SAMPLE_RULES,
        "user_hint": "",
        "prompt_index": "P1",
        "prompt_index_label": "提示词 1：主打出牌测试",
        "prompt_system": "ACTIVE_PROMPT → build_active_prompt()",
        "prompt_user": "ACTIVE_USER_TEMPLATE",
        "prompt_location": "prompts.py L180 ACTIVE_PROMPT, L219 ACTIVE_USER_TEMPLATE, L361 build_active_prompt()",
    },
    {
        "id": "gen_follow",
        "name": "测试用例生成-跟牌对抗",
        "kind": "follow",
        "direction": "跟牌对抗",
        "rules": SAMPLE_RULES,
        "user_hint": "",
        "prompt_index": "P2",
        "prompt_index_label": "提示词 2：跟牌对抗测试",
        "prompt_system": "FOLLOW_PROMPT → build_follow_prompt()",
        "prompt_user": "FOLLOW_USER_TEMPLATE",
        "prompt_location": "prompts.py L233 FOLLOW_PROMPT, L277 FOLLOW_USER_TEMPLATE, L369 build_follow_prompt()",
    },
    {
        "id": "gen_special",
        "name": "测试用例生成-特殊牌型",
        "kind": "special",
        "direction": "特殊牌型",
        "rules": SAMPLE_RULES,
        "user_hint": SAMPLE_USER_HINT,
        "prompt_index": "P3",
        "prompt_index_label": "提示词 3：特殊牌型测试",
        "prompt_system": "SPECIAL_PROMPT → build_special_prompt()",
        "prompt_user": "SPECIAL_USER_TEMPLATE",
        "prompt_location": "prompts.py L291 SPECIAL_PROMPT, L341 SPECIAL_USER_TEMPLATE, L377 build_special_prompt()",
    },
]

# ---- 2. 测试场景生成（JSON）----

LLM_SCENARIO_GEN_CASES = [
    {
        "id": "scenario_robot_active",
        "name": "场景生成-主打出牌×机器人主动",
        "variant": "robot_active",
        "variant_label": "机器人主动",
        "test_case": SAMPLE_TEST_CASE_ACTIVE,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": "",
        "prompt_index": "P4",
        "prompt_index_label": "提示词 4：测试场景生成 × 机器人主动",
        "prompt_system": "SCENARIO_PROMPT + _scenario_variant_extra('robot_active') → build_scenario_variant_prompt()",
        "prompt_user": "SCENARIO_VARIANT_USER_TEMPLATES['robot_active']",
        "prompt_location": "prompts.py SCENARIO_PROMPT, SCENARIO_VARIANTS, build_scenario_variant_prompt()",
    },
    {
        "id": "scenario_landlord_leads",
        "name": "场景生成-跟牌对抗×地主先手",
        "variant": "landlord_leads",
        "variant_label": "地主先手",
        "test_case": SAMPLE_TEST_CASE_FOLLOW,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": "",
        "prompt_index": "P4",
        "prompt_index_label": "提示词 4：测试场景生成 × 地主先手",
        "prompt_system": "SCENARIO_PROMPT + _scenario_variant_extra('landlord_leads') → build_scenario_variant_prompt()",
        "prompt_user": "SCENARIO_VARIANT_USER_TEMPLATES['landlord_leads']",
        "prompt_location": "prompts.py SCENARIO_PROMPT, SCENARIO_VARIANTS, build_scenario_variant_prompt()",
    },
    {
        "id": "scenario_farmer_up_leads",
        "name": "场景生成-跟牌对抗×上家先手",
        "variant": "farmer_up_leads",
        "variant_label": "上家先手",
        "test_case": SAMPLE_TEST_CASE_FOLLOW,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": "",
        "prompt_index": "P4",
        "prompt_index_label": "提示词 4：测试场景生成 × 上家先手",
        "prompt_system": "SCENARIO_PROMPT + _scenario_variant_extra('farmer_up_leads') → build_scenario_variant_prompt()",
        "prompt_user": "SCENARIO_VARIANT_USER_TEMPLATES['farmer_up_leads']",
        "prompt_location": "prompts.py SCENARIO_PROMPT, SCENARIO_VARIANTS, build_scenario_variant_prompt()",
    },
    {
        "id": "scenario_no_afford_chain",
        "name": "场景生成-跟牌对抗×要不起链",
        "variant": "no_afford_chain",
        "variant_label": "要不起链",
        "test_case": SAMPLE_TEST_CASE_FOLLOW,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": "",
        "prompt_index": "P4",
        "prompt_index_label": "提示词 4：测试场景生成 × 要不起链",
        "prompt_system": "SCENARIO_PROMPT + _scenario_variant_extra('no_afford_chain') → build_scenario_variant_prompt()",
        "prompt_user": "SCENARIO_VARIANT_USER_TEMPLATES['no_afford_chain']",
        "prompt_location": "prompts.py SCENARIO_PROMPT, SCENARIO_VARIANTS, build_scenario_variant_prompt()",
    },
    {
        "id": "scenario_edge_cards",
        "name": "场景生成-特殊牌型×边界牌面",
        "variant": "edge_cards",
        "variant_label": "边界牌面",
        "test_case": SAMPLE_TEST_CASE_SPECIAL,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": "",
        "prompt_index": "P4",
        "prompt_index_label": "提示词 4：测试场景生成 × 边界牌面",
        "prompt_system": "SCENARIO_PROMPT + _scenario_variant_extra('edge_cards') → build_scenario_variant_prompt()",
        "prompt_user": "SCENARIO_VARIANT_USER_TEMPLATES['edge_cards']",
        "prompt_location": "prompts.py SCENARIO_PROMPT, SCENARIO_VARIANTS, build_scenario_variant_prompt()",
    },
    {
        "id": "scenario_farmer_down_leads",
        "name": "场景生成-主打出牌×下家先手",
        "variant": "farmer_down_leads",
        "variant_label": "下家先手",
        "test_case": SAMPLE_TEST_CASE_ACTIVE,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": "",
        "prompt_index": "P4",
        "prompt_index_label": "提示词 4：测试场景生成 × 下家先手",
        "prompt_system": "SCENARIO_PROMPT + _scenario_variant_extra('farmer_down_leads') → build_scenario_variant_prompt()",
        "prompt_user": "SCENARIO_VARIANT_USER_TEMPLATES['farmer_down_leads']",
        "prompt_location": "prompts.py SCENARIO_PROMPT, SCENARIO_VARIANTS, build_scenario_variant_prompt()",
    },
]

# ---- 3. 完整牌局剧本（P5）----

LLM_PLAY_SCRIPT_CASES = [
    {
        "id": "gen_play_script",
        "name": "完整牌局剧本-多牌组轮测",
        "script_brief": SAMPLE_PLAY_SCRIPT_BRIEF_MULTI,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": "2 个牌组：G1主打出牌、G2跟牌对抗；init_hands 只写用到的控牌。",
        "prompt_index": "P5",
        "prompt_index_label": "提示词 5：完整牌局剧本 × 多牌组轮测",
        "prompt_system": "PLAY_SCRIPT_PROMPT → build_play_script_prompt()",
        "prompt_user": "PLAY_SCRIPT_USER_TEMPLATE → build_play_script_messages()",
        "prompt_location": "prompts.py PLAY_SCRIPT_PROMPT, build_play_script_prompt(), build_play_script_messages()",
    },
    {
        "id": "gen_play_script_antagonist",
        "name": "完整牌局剧本-跟牌对抗专项",
        "script_brief": SAMPLE_PLAY_SCRIPT_BRIEF_ANTAGONIST,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": "",
        "prompt_index": "P5",
        "prompt_index_label": "提示词 5：完整牌局剧本 × 跟牌对抗专项",
        "prompt_system": "PLAY_SCRIPT_PROMPT → build_play_script_prompt()",
        "prompt_user": "PLAY_SCRIPT_USER_TEMPLATE → build_play_script_messages()",
        "prompt_location": "prompts.py PLAY_SCRIPT_PROMPT, build_play_script_prompt(), build_play_script_messages()",
    },
]

ALL_LLM_CASES = {
    c["id"]: c
    for c in LLM_TEST_CASE_GEN_CASES + LLM_SCENARIO_GEN_CASES + LLM_PLAY_SCRIPT_CASES
}
