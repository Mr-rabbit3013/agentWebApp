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

P4  提示词 4：测试场景生成（两阶段 Agent，样例用例：主打出牌-单张）
    直接生成  scenario_direct_single   → pipeline（Planner + Builder 首条场景）
    边界列表  scenario_planner_single  → build_scenario_planner_messages()
    边界搭建  scenario_build_single    → build_scenario_build_messages(boundary_tag)
    全部场景  scenario_all_single      → Planner + 全部 boundary_tags 并行 Builder

P4b 提示词 4b：对局前置初始化（主角/配角两套操作模版）
    测试入口  match_setup_ddz          → LLMService.generate_match_setup()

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

SAMPLE_SCENARIO_USER_HINT = "单牌场景须覆盖小王压、大王压、炸弹压、王炸压与逐级递增压制。"

# ---- 提示词 4b：对局前置初始化（斗地主样例配置，结构可复用于双扣/麻将等）----

SAMPLE_MATCH_SETUP_CONFIG_DDZ = {
    "game_label": "斗地主",
    "protagonist_robot_id": "0",
    "supporting_robot_ids": ["1", "2"],
    "setup_objective": "三名机器人完成准备与叫地主流程，主角成为地主并进入出牌阶段",
    "notes": "配角配合让主角叫地主成功；若主角不叫则配角不叫或 Pass",
    "protagonist_templates": [
        {"action": "Btn_Ready", "description": "点击准备，进入待开局状态"},
        {"action": "Btn_CallLord", "description": "叫地主"},
        {"action": "Btn_NoCall", "description": "不叫地主", "optional": True},
        {"action": "Btn_RobeLord", "description": "抢地主", "optional": True},
        {"action": "Btn_Double", "description": "加倍", "optional": True},
        {"action": "Btn_Pass", "description": "跳过当前可选操作", "optional": True},
    ],
    "supporting_templates": [
        {"action": "Btn_Ready", "description": "点击准备"},
        {"action": "Btn_NoCall", "description": "不叫地主，配合主角拿地主"},
        {"action": "Btn_CallLord", "description": "叫地主", "optional": True},
        {"action": "Btn_Pass", "description": "不出/跳过"},
        {"action": "Btn_NoAfford", "description": "要不起（若规则适用）", "optional": True},
    ],
}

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

SAMPLE_BOUNDARY_TAG_SMALL_JOKER = {
    "tag_id": "single_beat_small_joker",
    "label": "单牌-小王压制",
    "category": "boundary",
    "focus": "领出单牌后被小王压住",
    "suppress_pattern": "单牌→小王",
    "priority": 1,
}

SAMPLE_BOUNDARY_TAG_ESCALATION = {
    "tag_id": "single_escalation",
    "label": "单牌-逐级递增压制",
    "category": "escalation",
    "focus": "领出小单→更大单压→第三方Pass",
    "suppress_pattern": "单3→单5→Pass",
    "priority": 2,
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

# ---- 2. 测试场景生成（Planner + Builder）----

# 单张出牌（主打出牌）场景测试共用样例
SAMPLE_SCENARIO_TEST_CASE_SINGLE = SAMPLE_TEST_CASE_ACTIVE

LLM_SCENARIO_GEN_CASES = [
    {
        "id": "scenario_direct_single",
        "name": "场景生成-单张用例直接生成场景",
        "stage": "pipeline",
        "test_case": SAMPLE_SCENARIO_TEST_CASE_SINGLE,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": SAMPLE_SCENARIO_USER_HINT,
        "prompt_index": "P4",
        "prompt_index_label": "提示词 4：用例→Planner→Builder 首条场景",
        "prompt_system": "build_scenario_planner_messages() + build_scenario_build_messages()",
        "prompt_user": "pipeline",
        "prompt_location": "prompts.py build_scenario_planner_messages + build_scenario_build_messages",
    },
    {
        "id": "scenario_planner_single",
        "name": "场景生成-单张用例拆解边界标签列表",
        "stage": "planner",
        "test_case": SAMPLE_SCENARIO_TEST_CASE_SINGLE,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": SAMPLE_SCENARIO_USER_HINT,
        "prompt_index": "P4",
        "prompt_index_label": "提示词 4 阶段1：Planner 边界标签列表",
        "prompt_system": "SCENARIO_PLANNER_PROMPT → build_scenario_planner_messages()",
        "prompt_user": "SCENARIO_PLANNER_USER_TEMPLATE",
        "prompt_location": "prompts.py SCENARIO_PLANNER_PROMPT, build_scenario_planner_messages()",
    },
    {
        "id": "scenario_build_single",
        "name": "场景生成-单张边界标签搭建场景",
        "stage": "build",
        "boundary_tag": SAMPLE_BOUNDARY_TAG_SMALL_JOKER,
        "test_case": SAMPLE_SCENARIO_TEST_CASE_SINGLE,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": SAMPLE_SCENARIO_USER_HINT,
        "prompt_index": "P4",
        "prompt_index_label": "提示词 4 阶段2：Builder 按边界标签造场景",
        "prompt_system": "SCENARIO_BUILD_PROMPT → build_scenario_build_messages()",
        "prompt_user": "SCENARIO_BUILD_USER_TEMPLATE",
        "prompt_location": "prompts.py SCENARIO_BUILD_PROMPT, build_scenario_build_messages()",
    },
    {
        "id": "scenario_all_single",
        "name": "场景生成-单张用例全部边界场景",
        "stage": "all",
        "test_case": SAMPLE_SCENARIO_TEST_CASE_SINGLE,
        "rules": SAMPLE_RULES,
        "card_type_examples": SAMPLE_CARD_TYPE_EXAMPLES,
        "user_hint": SAMPLE_SCENARIO_USER_HINT,
        "prompt_index": "P4",
        "prompt_index_label": "提示词 4：Planner + 全部 boundary_tags 并行 Builder",
        "prompt_system": "build_scenario_planner_messages() + build_scenario_build_messages() × N",
        "prompt_user": "all tags parallel build",
        "prompt_location": "test_prompts.py _run_scenario_all()",
    },
]

# ---- 2b. 对局前置初始化（P4b）----

LLM_MATCH_SETUP_CASES = [
    {
        "id": "match_setup_ddz",
        "name": "对局前置初始化-斗地主样例（主角叫地主）",
        "rules": SAMPLE_RULES,
        "match_setup_config": SAMPLE_MATCH_SETUP_CONFIG_DDZ,
        "user_hint": "主角走叫地主路径；配角序列须含不叫（Btn_NoCall）配合主角成为地主。",
        "prompt_index": "P4b",
        "prompt_index_label": "提示词 4b：对局前置初始化（主角/配角模版）",
        "prompt_system": "MATCH_SETUP_PROMPT → build_match_setup_messages()",
        "prompt_user": "MATCH_SETUP_USER_TEMPLATE",
        "prompt_location": "prompts.py MATCH_SETUP_PROMPT, build_match_setup_messages(); llm_service.generate_match_setup()",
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
        "user_hint": "",
        "prompt_index": "P5",
        "prompt_index_label": "提示词 5：完整牌局剧本",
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
        "prompt_index_label": "提示词 5：完整牌局剧本（对抗）",
        "prompt_system": "PLAY_SCRIPT_PROMPT → build_play_script_prompt()",
        "prompt_user": "PLAY_SCRIPT_USER_TEMPLATE → build_play_script_messages()",
        "prompt_location": "prompts.py PLAY_SCRIPT_PROMPT, build_play_script_prompt(), build_play_script_messages()",
    },
]

ALL_LLM_CASES = {
    c["id"]: c
    for c in LLM_TEST_CASE_GEN_CASES + LLM_SCENARIO_GEN_CASES + LLM_MATCH_SETUP_CASES + LLM_PLAY_SCRIPT_CASES
}
