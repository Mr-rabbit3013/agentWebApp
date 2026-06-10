"""
RPA / 自动化测试用 UI 按钮与牌面枚举（与客户端一致）。
场景 JSON 中 cards 必须为 Card_* 字符串数组；机器人操作为 Btn_*。
"""

# ---- 按钮类 ----
BTN_ENUMS: dict[str, str] = {
    "Btn_CallLord": "叫地主",
    "Btn_NoCall": "不叫",
    "Btn_Pass": "不出",
    "Btn_Double": "加倍",
    "Btn_SuperDouble": "超级加倍",
    "Btn_ShowCards": "明牌",
    "Btn_RobeLord": "抢地主",
    "Btn_NoAfford": "要不起",
    "Btn_Throw": "出牌",
    "Btn_Tips": "提示",
    "Btn_Ready": "准备",
    "Btn_Start": "开始",
    "Btn_Quit": "退出",
    "Btn_Hosting": "托管",
    "Btn_Cancel": "取消",
    "Btn_Confirm": "确定",
}

# ---- 牌面花色（红/黑 × 点数）----
CARD_ENUMS: dict[str, str] = {
    "Card_RA": "红A",
    "Card_BA": "黑A",
    "Card_R2": "红2",
    "Card_B2": "黑2",
    "Card_R3": "红3",
    "Card_B3": "黑3",
    "Card_R4": "红4",
    "Card_B4": "黑4",
    "Card_R5": "红5",
    "Card_B5": "黑5",
    "Card_R6": "红6",
    "Card_B6": "黑6",
    "Card_R7": "红7",
    "Card_B7": "黑7",
    "Card_R8": "红8",
    "Card_B8": "黑8",
    "Card_R9": "红9",
    "Card_B9": "黑9",
    "Card_RX": "红10",
    "Card_BX": "黑10",
    "Card_RJ": "红J",
    "Card_BJ": "黑J",
    "Card_RQ": "红Q",
    "Card_BQ": "黑Q",
    "Card_RK": "红K",
    "Card_BK": "黑K",
    "Card_BL": "小王",
    "Card_RB": "大王",
}

# 旧版简写（3~B）到枚举的参考映射，供提示词说明
LEGACY_RANK_HINT = """
简写 → 枚举（需指定红/黑花色，同点数两张牌分别为 Card_R* 与 Card_B*）：
3→Card_R3/Card_B3, 4→Card_R4/Card_B4, … 9→Card_R9/Card_B9,
10/X→Card_RX/Card_BX, J→Card_RJ/Card_BJ, Q→Card_RQ/Card_BQ,
K→Card_RK/Card_BK, A→Card_RA/Card_BA, 2→Card_R2/Card_B2,
L/小王→Card_BL, B/大王→Card_RB
"""


def format_btn_enum_doc() -> str:
    lines = [f"- {code}：{label}" for code, label in BTN_ENUMS.items()]
    return "\n".join(lines)


def format_card_enum_doc() -> str:
    lines = [f"- {code}：{label}" for code, label in CARD_ENUMS.items()]
    return "\n".join(lines)


# 精简版（P5 牌局剧本等长输出场景，减少 token）
PLAY_SCRIPT_AUTOMATION_ENUM_SECTION = """
# 枚举约束（禁止自造名称）
- 按钮：Btn_Throw(出牌)、Btn_Pass(不出)、Btn_NoAfford(要不起)、Btn_Tips(提示)；叫地主/加倍等用 Btn_CallLord/Btn_NoCall/Btn_Double
- 牌面：Card_R3~Card_RB，红R/黑B前缀，如 Card_R5、Card_BA、Card_BL(小王)、Card_RB(大王)
- cards 必须为 JSON 数组 ["Card_R5","Card_B5"]，禁止逗号字符串
- 出牌：Btn_Throw + cards≥1；不出/要不起：Btn_Pass/Btn_NoAfford + cards=[]
"""

SCENARIO_ROBOT_ROLE_SECTION = """
## 房间机器人编号（必须严格遵守）
- 测试房间固定 **3 个机器人**，编号为字符串 **"0"**、**"1"**、**"2"**
- **禁止**使用 landlord / farmer_up / farmer_down / 地主 / 上家 / 下家 等座位称谓
- `play_sequence[].actor`、`table_state.current_turn` 只能为 **"0" | "1" | "2"**
- `backend_payload.init_hands` 与 `table_state.hands` 的 key 只能为 **"0" | "1" | "2"**
- `protagonist_robot_id`：主角机器人编号；该编号执行**主角**初始化序列（protagonist_actions）及对战 `robot_script`，其余编号执行**陪打**初始化序列（supporting_actions）与 `play_sequence` 配角步骤
- `robot_script[].robot_id` 须与 `protagonist_robot_id` 一致；`robot_script` 仅写主角可执行出牌步骤
- 出牌轮转与 suppress_pattern 用编号表述，如 **0→1→2**、**1号领出→0号压牌→2号Pass**
"""

SCENARIO_AUTOMATION_ENUM_SECTION = """
# 自动化枚举（必须严格遵守，禁止自造枚举名）

{robot_roles}

## 按钮类 command / action 只能使用以下 Btn_*：
{btn_enums}

## 牌面 cards 只能使用以下 Card_*，且必须为 JSON 数组，例如 ["Card_R3","Card_B3"]：
{card_enums}

## 常用机器人脚本映射
- 出牌：command=Btn_Throw，cards 为要打出的 Card_* 数组（至少 1 张）
- 不出/过：command=Btn_Pass，cards=[]
- 要不起：command=Btn_NoAfford，cards=[]
- 提示：command=Btn_Tips，cards=[]
- 叫地主/不叫/加倍等：对应 Btn_CallLord、Btn_NoCall、Btn_Double 等，cards=[]

{legacy_hint}
""".format(
    robot_roles=SCENARIO_ROBOT_ROLE_SECTION.strip(),
    btn_enums=format_btn_enum_doc(),
    card_enums=format_card_enum_doc(),
    legacy_hint=LEGACY_RANK_HINT.strip(),
)
