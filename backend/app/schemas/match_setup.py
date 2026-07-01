"""对局前置初始化配置 — 主角 / 配角两套操作模版（游戏无关）。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SetupActionTemplate(BaseModel):
    """单条可参考的操作模版（约束模型选用 Btn_*，非强制逐步照抄）。"""

    action: str = Field(..., description="Btn_* 枚举，如 Btn_Ready、Btn_CallLord")
    cards: list[str] = Field(default_factory=list, description="关联牌面 Card_*，无牌则为 []")
    description: str = Field(default="", description="该操作在业务上的含义")
    optional: bool = Field(default=False, description="是否为可选分支操作")


class MatchSetupConfig(BaseModel):
    """
    对局前置初始化配置（泛化，适用于斗地主 / 双扣 / 麻将等）。

    - protagonist_*：被测主角机器人（自动化执行 robot_script）
    - supporting_*：配角机器人（由剧本 / 陪跑逻辑驱动）
    """

    game_label: str = Field(default="", description="游戏名称，仅作上下文，如「斗地主」")
    protagonist_robot_id: str = Field(
        default="0",
        description="主角机器人编号：执行 protagonist_actions；其余编号执行 supporting_actions",
    )
    supporting_robot_ids: list[str] = Field(
        default_factory=lambda: ["1", "2"],
        description="配角机器人编号列表",
    )
    protagonist_templates: list[SetupActionTemplate] = Field(
        default_factory=list,
        description="主角允许/参考的操作模版池",
    )
    supporting_templates: list[SetupActionTemplate] = Field(
        default_factory=list,
        description="配角允许/参考的操作模版池",
    )
    setup_objective: str = Field(
        default="",
        description="前置阶段要达成的目标，如「完成叫分并进入出牌阶段」",
    )
    notes: str = Field(default="", description="额外约束或业务说明")


class MatchSetupActionStep(BaseModel):
    """单条前置动作（主角/配角序列中的元素）。"""

    step: int
    command: str = Field(..., description="Btn_* 枚举")
    cards: list[str] = Field(default_factory=list)
    purpose: str = Field(default="", description="本步业务目的")


class MatchSetupOutput(BaseModel):
    """
    对局前置初始化 LLM 输出（仅两套动作序列）。

    调用方读取配置后，将 protagonist_actions 派给 protagonist_robot_id，
    将 supporting_actions 派给各 supporting_robot_ids。
    """

    setup_mode: Literal["match_init"] = "match_init"
    setup_title: str = ""
    setup_summary: str = ""
    config_ref: dict = Field(default_factory=dict)
    protagonist_actions: list[MatchSetupActionStep] = Field(
        default_factory=list,
        description="主角应执行的前置动作序列（斗地主=地主，麻将=首出者等）",
    )
    supporting_actions: list[MatchSetupActionStep] = Field(
        default_factory=list,
        description="配角应执行的前置动作序列（各配角共用同一套，由调用方拆分派发）",
    )
    verify_points: list[str] = Field(default_factory=list)


def normalize_match_setup_config(raw: dict | MatchSetupConfig | None) -> MatchSetupConfig | None:
    if raw is None:
        return None
    if isinstance(raw, MatchSetupConfig):
        return raw
    if not isinstance(raw, dict):
        raise TypeError("match_setup_config 须为 dict 或 MatchSetupConfig")
    return MatchSetupConfig.model_validate(raw)


def parse_match_setup_llm_output(text: str) -> dict:
    """解析 generate_match_setup 的 JSON 输出。"""
    import json
    import re

    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        cleaned = cleaned[start : end + 1]
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise ValueError("match_setup 输出根节点不是 JSON 对象")
    return data


def parse_match_setup_config_infer_output(text: str) -> dict:
    """解析 infer_match_setup_config 的 JSON 输出。"""
    data = parse_match_setup_llm_output(text)
    required = ("protagonist_templates", "supporting_templates")
    for key in required:
        if key not in data:
            raise ValueError(f"推断配置缺少字段: {key}")
    return data


def dispatch_match_setup_to_robots(
    setup_output: dict,
    match_setup_config: dict | MatchSetupConfig | None = None,
) -> dict[str, list[dict]]:
    """
    将 protagonist_actions / supporting_actions 按 robot_id 拆分派发。

    返回 { robot_id: [动作步骤, ...] }，各配角获得相同的 supporting_actions 副本。
    """
    cfg = normalize_match_setup_config(match_setup_config) or MatchSetupConfig()
    ref = setup_output.get("config_ref") or setup_output.get("config") or {}
    if not isinstance(ref, dict):
        ref = {}
    if match_setup_config is not None:
        protagonist_id = str(cfg.protagonist_robot_id)
        supporting_ids = list(cfg.supporting_robot_ids or [])
    else:
        protagonist_id = str(ref.get("protagonist_robot_id") or cfg.protagonist_robot_id)
        supporting_ids = ref.get("supporting_robot_ids") or cfg.supporting_robot_ids
    if not isinstance(supporting_ids, list):
        supporting_ids = [str(supporting_ids)]

    protagonist_actions = list(setup_output.get("protagonist_actions") or [])
    supporting_actions = list(setup_output.get("supporting_actions") or [])

    dispatched: dict[str, list[dict]] = {protagonist_id: protagonist_actions}
    for rid in supporting_ids:
        dispatched[str(rid)] = list(supporting_actions)
    return dispatched
