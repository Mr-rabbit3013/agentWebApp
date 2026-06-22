"""
RPA / 自动化测试用 UI 按钮与牌面枚举（与客户端一致）。
场景 JSON 中 cards 必须为 Card_* 字符串数组；机器人操作为 Btn_*。

造牌服务（POST /api/makedeal/start）使用 0–107 内部牌号，见 CARD_MAKE_DEAL_* 与转化函数。
"""

from __future__ import annotations

from typing import Literal, Sequence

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

# ---- 造牌服务内部牌号（两副牌 0–107）----
# 与发牌配置表一致：♦0–12 ♣13–25 ♥26–38 ♠39–51 小王52 大王53；第二副 +54。
# 场景 Card_* 约定：Card_R*=红(♥) 第一副，Card_B*=黑(♣) 第一副；第二副在 ID 上 +54。
MAKE_DEAL_DECK_SIZE = 54
MAKE_DEAL_TWO_DECK_MAX_ID = 107
MAKE_DEAL_DECK2_OFFSET = 54

# 四花色 × 点数 → 第一副牌起始 ID（♦2=0 … ♠A=51）
MAKE_DEAL_SUIT_BASE: dict[str, int] = {
    "D": 0,   # ♦ 方块
    "C": 13,  # ♣ 梅花
    "H": 26,  # ♥ 红桃
    "S": 39,  # ♠ 黑桃
}

# Card_R / Card_B 前缀 → 花色（场景枚举与造牌 ID 的绑定）
MAKE_DEAL_COLOR_SUIT: dict[str, str] = {
    "R": "H",  # 红 → ♥
    "B": "C",  # 黑 → ♣
}

# 点数字符 → 花色内偏移（2=0 … A=12）
MAKE_DEAL_RANK_OFFSET: dict[str, int] = {
    "2": 0,
    "3": 1,
    "4": 2,
    "5": 3,
    "6": 4,
    "7": 5,
    "8": 6,
    "9": 7,
    "X": 8,  # 10
    "J": 9,
    "Q": 10,
    "K": 11,
    "A": 12,
}

# 业务 index 行（2→1 … 大王→15）
MAKE_DEAL_RANK_INDEX: dict[str, int] = {
    "2": 1,
    "3": 2,
    "4": 3,
    "5": 4,
    "6": 5,
    "7": 6,
    "8": 7,
    "9": 8,
    "X": 9,
    "J": 10,
    "Q": 11,
    "K": 12,
    "A": 13,
    "BL": 14,
    "RB": 15,
}

# 特殊 index（级牌/癞子相关）
MAKE_DEAL_SPECIAL_INDEX: dict[str, int] = {
    "2": 20,
    "BL": 21,
    "RB": 22,
}

MAKE_DEAL_JOKER_IDS: dict[str, int] = {
    "Card_BL": 52,
    "Card_RB": 53,
}


def _parse_card_enum_rank(card_enum: str) -> tuple[str, str] | None:
    """解析 Card_R5 / Card_BA → (color R|B, rank 2|3|…|A|X|J|Q|K)。"""
    if not card_enum.startswith("Card_"):
        return None
    body = card_enum[5:]
    if body in ("BL", "RB"):
        return "", body
    if len(body) < 2:
        return None
    color, rank = body[0], body[1:]
    if color not in MAKE_DEAL_COLOR_SUIT or rank not in MAKE_DEAL_RANK_OFFSET:
        return None
    return color, rank


def _make_deal_id_from_parts(color: str, rank: str, deck: int) -> int:
    suit = MAKE_DEAL_COLOR_SUIT[color]
    base = MAKE_DEAL_SUIT_BASE[suit] + MAKE_DEAL_RANK_OFFSET[rank]
    if deck == 2:
        base += MAKE_DEAL_DECK2_OFFSET
    return base


def build_card_make_deal_id_map(deck: Literal[1, 2] = 1) -> dict[str, int]:
    """构建 Card_* → 造牌 ID 映射（deck=1 为 0–53，deck=2 为 54–107）。"""
    mapping: dict[str, int] = {}
    for card_enum in CARD_ENUMS:
        mapping[card_enum] = card_enum_to_make_deal_id(card_enum, deck=deck)
    return mapping


# 第一副 / 第二副完整键值对（Card_* → 造牌 ID）
CARD_MAKE_DEAL_ID_DECK1: dict[str, int] = {}
CARD_MAKE_DEAL_ID_DECK2: dict[str, int] = {}


def card_enum_to_make_deal_id(card_enum: str, deck: Literal[1, 2] = 1) -> int:
    """
    将场景 Card_* 枚举转为造牌接口内部牌号。

    :param card_enum: 如 Card_R5、Card_BA、Card_BL
    :param deck: 1=第一副(0–53)，2=第二副(54–107)
    :raises ValueError: 未知牌枚举或 deck 非法
    """
    if deck not in (1, 2):
        raise ValueError(f"deck 须为 1 或 2，当前: {deck}")

    key = (card_enum or "").strip()
    if key in MAKE_DEAL_JOKER_IDS:
        card_id = MAKE_DEAL_JOKER_IDS[key]
        return card_id + (MAKE_DEAL_DECK2_OFFSET if deck == 2 else 0)

    parsed = _parse_card_enum_rank(key)
    if not parsed:
        raise ValueError(f"无法识别的 Card 枚举: {card_enum!r}")

    color, rank = parsed
    if not color:
        raise ValueError(f"大小王请使用 Card_BL / Card_RB，当前: {card_enum!r}")

    return _make_deal_id_from_parts(color, rank, deck)


def card_enums_to_make_deal_pipe(
    cards: Sequence[str],
    deck: Literal[1, 2] = 1,
) -> str:
    """Card_* 列表 → 造牌接口 `|` 分隔字符串，如 \"29|16|42\"。"""
    if not cards:
        return ""
    return "|".join(str(card_enum_to_make_deal_id(c, deck=deck)) for c in cards)


def card_enums_to_make_deal_ids(
    cards: Sequence[str],
    deck: Literal[1, 2] = 1,
) -> list[int]:
    """Card_* 列表 → 造牌 ID 整数列表。"""
    return [card_enum_to_make_deal_id(c, deck=deck) for c in cards]


def make_deal_id_to_card_enum(card_id: int) -> str:
    """造牌 ID → 场景 Card_* 枚举（♦/♠ 映射为 R/B 以便脚本表达）。"""
    deck_offset = MAKE_DEAL_DECK2_OFFSET if card_id >= MAKE_DEAL_DECK_SIZE else 0
    cid = card_id - deck_offset if card_id >= MAKE_DEAL_DECK_SIZE else card_id
    if cid == 52:
        return "Card_BL"
    if cid == 53:
        return "Card_RB"
    suit_color = {"H": "R", "C": "B", "D": "R", "S": "B"}
    for rank, offset in MAKE_DEAL_RANK_OFFSET.items():
        for suit, base in MAKE_DEAL_SUIT_BASE.items():
            if base + offset == cid:
                return f"Card_{suit_color[suit]}{rank}"
    raise ValueError(f"无法将造牌 ID 转为 Card 枚举: {card_id}")


def robot_role_to_chair_seat(role: str | int, role_count: int = 3) -> int:
    """机器人编号 → 造牌服务 Chair 座位号（三人局 1/2 对坐倒序）。"""
    try:
        r = int(str(role).strip())
    except (TypeError, ValueError):
        return 0
    rc = max(2, min(9, int(role_count or 3)))
    if rc == 3 and r in (1, 2):
        return 3 - r
    return r


def chair_seat_to_robot_role(chair_seat: str | int, role_count: int = 3) -> int:
    """造牌服务 Chair 座位号 → 机器人编号。"""
    try:
        c = int(str(chair_seat).strip())
    except (TypeError, ValueError):
        return 0
    rc = max(2, min(9, int(role_count or 3)))
    if rc == 3 and c in (1, 2):
        return 3 - c
    return c


def init_hands_to_make_deal_chairs(
    init_hands: dict[str, Sequence[str]],
    deck: Literal[1, 2] = 1,
    role_count: int = 3,
) -> dict[str, str]:
    """
    将 backend_payload.init_hands（key 为 \"0\"|\"1\"|\"2\"）转为 Chair0/1/2 造牌字段。

    三人局时机器人 1/2 与 Chair1/Chair2 对坐倒序映射。
    返回 {\"Chair0\": \"1|14|27|...\", ...}
    """
    chair_keys = ("0", "1", "2")
    out: dict[str, str] = {}
    for role in chair_keys:
        chair_seat = robot_role_to_chair_seat(role, role_count)
        cards = init_hands.get(role) or init_hands.get(f"Chair{role}") or []
        out[f"Chair{chair_seat}"] = card_enums_to_make_deal_pipe(cards, deck=deck)
    return out


def _init_make_deal_maps() -> None:
    global CARD_MAKE_DEAL_ID_DECK1, CARD_MAKE_DEAL_ID_DECK2
    CARD_MAKE_DEAL_ID_DECK1 = build_card_make_deal_id_map(deck=1)
    CARD_MAKE_DEAL_ID_DECK2 = build_card_make_deal_id_map(deck=2)


_init_make_deal_maps()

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
- `protagonist_robot_id`：主角机器人编号，**必须等于 play_sequence 第一个 Btn_Throw 的 actor**（谁先领出谁就是主角）；该编号即**地主（Banker）**并拿底牌
- **`play_sequence` 是完整对局剧本（最重要）**：按 step 顺序写出 **0、1、2 三个编号每一轮须执行的动作**，含主角与**全部配角**的 Btn_Throw / Btn_Pass / Btn_NoAfford 等；**禁止**只写主角步骤或省略配角 Pass/要不起
- `robot_script`：仅写**主角**在 play_sequence 中对应的关键出牌步骤（与 protagonist 步骤对齐，便于自动化派发）；**配角动作只写在 play_sequence**，不要写进 robot_script
- `snippet_end`：片段结束牌权（lead_actor / closure_type / protagonist_blocked_at_end），须与 play_sequence 末步一致
- 完整对局由主角先领出；组牌续出由主角打完手牌
- 出牌轮转与 suppress_pattern 用编号表述，如 **0→1→2**、**0领出→1压→2Pass→0再领出**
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
