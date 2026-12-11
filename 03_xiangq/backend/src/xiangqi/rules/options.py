"""Typed Xiangqi rule options and self-describing metadata schema for /api/meta."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from xiangqi.core.constants import STANDARD_INITIAL_FEN


class XiangqiRuleOptions(BaseModel):
    initial_fen: str = STANDARD_INITIAL_FEN
    stalemate_is_loss: bool = True
    flying_general_forbidden: bool = True
    repetition_limit: int = Field(default=3, ge=2, le=10)
    enable_perpetual_check_loss: bool = True
    enable_perpetual_chase_loss: bool = True
    natural_limit_plies: int = Field(default=120, ge=20, le=400)
    pawn_cross_resets_limit: bool = False
    insufficient_material_draw: bool = True
    max_plies: int = Field(default=300, ge=40, le=1000)
    time_control_mode: Literal["per_move_budget", "fischer_clock", "unlimited"] = "per_move_budget"
    move_time_budget_ms: int = Field(default=100, ge=20, le=5000)
    hard_timeout_ms: int = Field(default=500, ge=100, le=15000)
    allow_undo: bool = True
    handicap_preset: Literal["none", "left_horse", "right_horse", "two_horses", "left_rook"] = "none"


RULE_OPTIONS_SCHEMA: list[dict[str, Any]] = [
    {
        "key": "stalemate_is_loss",
        "group": "一、基础胜负规则",
        "label": "困毙判负（国标）",
        "description": "无合法走法时即使未被将军亦判负",
        "control": "toggle",
        "default": True,
    },
    {
        "key": "flying_general_forbidden",
        "group": "一、基础胜负规则",
        "label": "将帅禁止照面（飞将非法）",
        "description": "红帅黑将同列且中间无子视为非法局面",
        "control": "toggle",
        "default": True,
    },
    {
        "key": "repetition_limit",
        "group": "二、重复与禁着裁决",
        "label": "重复局面触发阈值",
        "description": "同一局面重复出现达到此次数时触发长将/长捉/和棋裁决",
        "control": "number",
        "default": 3,
        "min": 2,
        "max": 6,
        "step": 1,
    },
    {
        "key": "enable_perpetual_check_loss",
        "group": "二、重复与禁着裁决",
        "label": "单方长将判负",
        "description": "重复循环内单方连续将军判长将方负",
        "control": "toggle",
        "default": True,
    },
    {
        "key": "enable_perpetual_chase_loss",
        "group": "二、重复与禁着裁决",
        "label": "单方长捉无根大子判负",
        "description": "重复循环内持续捉同一无根大子判长捉方负，复杂未知棋例降级作和",
        "control": "toggle",
        "default": True,
    },
    {
        "key": "natural_limit_plies",
        "group": "三、限着与和棋",
        "label": "自然限着半回合数",
        "description": "默认 120 半回合（60 回合）无吃子判和",
        "control": "number",
        "default": 120,
        "min": 40,
        "max": 300,
        "step": 10,
    },
    {
        "key": "insufficient_material_draw",
        "group": "三、限着与和棋",
        "label": "双方无进攻子力即时判和",
        "description": "无车马炮兵卒时立即判死和",
        "control": "toggle",
        "default": True,
    },
    {
        "key": "max_plies",
        "group": "三、限着与和棋",
        "label": "单局最大半回合上限",
        "description": "防止极端超长拉锯",
        "control": "number",
        "default": 300,
        "min": 80,
        "max": 800,
        "step": 20,
    },
    {
        "key": "move_time_budget_ms",
        "group": "四、计时与让子",
        "label": "AI 单步思考预算 (ms)",
        "description": "竞技场默认 100ms/步",
        "control": "number",
        "default": 100,
        "min": 50,
        "max": 2000,
        "step": 50,
    },
    {
        "key": "hard_timeout_ms",
        "group": "四、计时与让子",
        "label": "沙箱硬超时强杀阈值 (ms)",
        "description": "超过此阈值由父进程直接终止策略进程",
        "control": "number",
        "default": 500,
        "min": 200,
        "max": 10000,
        "step": 100,
    },
    {
        "key": "allow_undo",
        "group": "四、计时与让子",
        "label": "允许人类悔棋",
        "description": "仅人机对弈模式生效",
        "control": "toggle",
        "default": True,
    },
    {
        "key": "handicap_preset",
        "group": "四、计时与让子",
        "label": "红方让子配置",
        "description": "不对称让子攻防测试",
        "control": "select",
        "default": "none",
        "options": [
            {"value": "none", "label": "不让子（平先）"},
            {"value": "left_horse", "label": "让左马"},
            {"value": "right_horse", "label": "让右马"},
            {"value": "two_horses", "label": "让双马"},
            {"value": "left_rook", "label": "让左车"},
        ],
    },
]
