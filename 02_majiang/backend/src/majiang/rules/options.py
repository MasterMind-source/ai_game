"""Typed, granular, pluggable rule options and UI metadata schema for Sichuan Blood Battle."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Literal

from pydantic import BaseModel, Field


class FanRuleOption(BaseModel):
    enabled: bool = True
    fan: int = Field(default=1, ge=0, le=8)


class SichuanFanRules(BaseModel):
    seven_pairs: FanRuleOption = Field(default_factory=lambda: FanRuleOption(enabled=True, fan=2))
    qing_yi_se: FanRuleOption = Field(default_factory=lambda: FanRuleOption(enabled=True, fan=2))
    dui_dui_hu: FanRuleOption = Field(default_factory=lambda: FanRuleOption(enabled=True, fan=1))
    dai_yao_jiu: FanRuleOption = Field(default_factory=lambda: FanRuleOption(enabled=True, fan=2))
    jiang_dui: FanRuleOption = Field(default_factory=lambda: FanRuleOption(enabled=True, fan=3))
    jin_gou_diao: FanRuleOption = Field(default_factory=lambda: FanRuleOption(enabled=True, fan=1))
    men_qing: FanRuleOption = Field(default_factory=lambda: FanRuleOption(enabled=False, fan=1))
    zhong_zhang: FanRuleOption = Field(default_factory=lambda: FanRuleOption(enabled=False, fan=1))
    gen: FanRuleOption = Field(default_factory=lambda: FanRuleOption(enabled=True, fan=1))
    tian_di_hu: FanRuleOption = Field(default_factory=lambda: FanRuleOption(enabled=True, fan=3))
    haidi: FanRuleOption = Field(default_factory=lambda: FanRuleOption(enabled=True, fan=1))


class SichuanRuleOptions(BaseModel):
    """All granular, individually toggleable rules for Sichuan Blood Battle (no dead options)."""

    # 1. Setup rules
    enable_swap_three: bool = True
    swap_three_mode: Literal["same_suit", "any_suit"] = "same_suit"
    swap_three_direction: Literal["random", "clockwise", "counterclockwise", "opposite"] = "random"
    enable_ding_que: bool = True
    must_discard_missing_first: bool = True

    # 2. Play & response rules (Sichuan prohibits Chi by definition)
    allow_multi_hu: bool = True
    enable_pass_hu_lock: bool = True
    pass_hu_lock_scope: Literal["same_turn", "same_tile"] = "same_turn"
    allow_rob_gang: bool = True
    gang_requires_non_missing: bool = True

    # 3. Win & fan rules
    base_score: int = Field(default=1, ge=1, le=100)
    initial_points: int = Field(default=100, ge=0, le=100000)
    max_fan: int = Field(default=16, ge=0, le=1024)  # 0 = uncapped
    allow_dragon_seven_pairs: bool = True
    zimo_rule: Literal["add_fan", "add_base", "none"] = "add_fan"
    gang_shang_hua_rule: Literal["as_zimo", "as_dianpao"] = "as_zimo"
    call_transfer: bool = True
    fan_rules: SichuanFanRules = Field(default_factory=SichuanFanRules)

    # 4. Gang scoring (刮风下雨)
    enable_gang_scoring: bool = True
    dian_gang_points: int = Field(default=2, ge=0, le=20)
    gua_feng_points: int = Field(default=1, ge=0, le=20)
    xia_yu_points: int = Field(default=2, ge=0, le=20)
    gua_feng_immediate_only: bool = False

    # 5. Blood battle & exhaustive draw settlement
    blood_battle_mode: Literal["until_one_left", "single_win"] = "until_one_left"
    check_flower_pig: bool = True
    flower_pig_multiplier: int = Field(default=0, ge=0, le=256)  # 0 = follow max_fan (fallback 16 if uncapped)
    check_ting: bool = True
    enable_tui_shui: bool = True


def deep_merge_dict(base: dict[str, Any], overrides: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge overrides into a deep copy of base."""
    merged = deepcopy(base)
    for key, val in overrides.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge_dict(merged[key], val)
        else:
            merged[key] = deepcopy(val)
    return merged


def get_sichuan_option_schema() -> list[dict[str, Any]]:
    """Self-describing grouped metadata schema aligned 1:1 with SichuanRuleOptions."""
    return [
        {
            "group_id": "setup",
            "title": "一、开局装配",
            "fields": [
                {"key": "enable_swap_three", "label": "开启换三张", "type": "boolean", "default": True},
                {
                    "key": "swap_three_mode",
                    "label": "换三张模式",
                    "type": "select",
                    "default": "same_suit",
                    "depends_on": "enable_swap_three",
                    "options": [
                        {"value": "same_suit", "label": "同色换三张（标准）"},
                        {"value": "any_suit", "label": "任意花色换三张"},
                    ],
                },
                {
                    "key": "swap_three_direction",
                    "label": "换三张方向",
                    "type": "select",
                    "default": "random",
                    "depends_on": "enable_swap_three",
                    "options": [
                        {"value": "random", "label": "随机方向"},
                        {"value": "clockwise", "label": "固定顺时针"},
                        {"value": "counterclockwise", "label": "固定逆时针"},
                        {"value": "opposite", "label": "固定对家互换"},
                    ],
                },
                {"key": "enable_ding_que", "label": "开启定缺", "type": "boolean", "default": True},
                {
                    "key": "must_discard_missing_first",
                    "label": "强制优先打缺门牌",
                    "type": "boolean",
                    "default": True,
                    "depends_on": "enable_ding_que",
                },
            ],
        },
        {
            "group_id": "play",
            "title": "二、行牌与响应",
            "fields": [
                {"key": "allow_multi_hu", "label": "允许一炮多响（关=截胡）", "type": "boolean", "default": True},
                {"key": "enable_pass_hu_lock", "label": "开启过胡锁（过水不胡）", "type": "boolean", "default": True},
                {
                    "key": "pass_hu_lock_scope",
                    "label": "过胡锁范围",
                    "type": "select",
                    "default": "same_turn",
                    "depends_on": "enable_pass_hu_lock",
                    "options": [
                        {"value": "same_turn", "label": "锁同巡所有胡牌"},
                        {"value": "same_tile", "label": "仅锁同张牌"},
                    ],
                },
                {"key": "allow_rob_gang", "label": "允许抢杠胡", "type": "boolean", "default": True},
                {
                    "key": "gang_requires_non_missing",
                    "label": "禁止杠缺门花色",
                    "type": "boolean",
                    "default": True,
                    "depends_on": "enable_ding_que",
                },
            ],
        },
        {
            "group_id": "scoring",
            "title": "三、胡牌与番型",
            "fields": [
                {"key": "base_score", "label": "底分", "type": "number", "min": 1, "max": 100, "default": 1},
                {"key": "initial_points", "label": "初始积分", "type": "number", "min": 0, "max": 10000, "default": 100},
                {
                    "key": "max_fan",
                    "label": "封顶倍数",
                    "type": "select",
                    "default": 16,
                    "options": [
                        {"value": 8, "label": "8倍（3番封顶）"},
                        {"value": 16, "label": "16倍（4番封顶）"},
                        {"value": 32, "label": "32倍（5番封顶）"},
                        {"value": 64, "label": "64倍（6番封顶）"},
                        {"value": 0, "label": "不封顶"},
                    ],
                },
                {
                    "key": "zimo_rule",
                    "label": "自摸计分方式",
                    "type": "select",
                    "default": "add_fan",
                    "options": [
                        {"value": "add_fan", "label": "自摸加番（×2）"},
                        {"value": "add_base", "label": "自摸加底（+1底分）"},
                        {"value": "none", "label": "自摸不额外加"},
                    ],
                },
                {
                    "key": "gang_shang_hua_rule",
                    "label": "点杠开花结算",
                    "type": "select",
                    "default": "as_zimo",
                    "options": [
                        {"value": "as_zimo", "label": "算自摸（三家共赔）"},
                        {"value": "as_dianpao", "label": "算点炮（点杠者包赔，不加自摸）"},
                    ],
                },
                {"key": "call_transfer", "label": "呼叫转移（杠上炮转杠钱）", "type": "boolean", "default": True},
                {"key": "fan_rules.seven_pairs.enabled", "label": "番型：暗七对", "type": "boolean", "default": True},
                {"key": "fan_rules.seven_pairs.fan", "label": "  └ 暗七对番数", "type": "number", "min": 0, "max": 8, "default": 2, "depends_on": "fan_rules.seven_pairs.enabled"},
                {"key": "allow_dragon_seven_pairs", "label": "  └ 允许龙七对（四张作两对）", "type": "boolean", "default": True, "depends_on": "fan_rules.seven_pairs.enabled"},
                {"key": "fan_rules.qing_yi_se.enabled", "label": "番型：清一色", "type": "boolean", "default": True},
                {"key": "fan_rules.qing_yi_se.fan", "label": "  └ 清一色番数", "type": "number", "min": 0, "max": 8, "default": 2, "depends_on": "fan_rules.qing_yi_se.enabled"},
                {"key": "fan_rules.dui_dui_hu.enabled", "label": "番型：对对胡", "type": "boolean", "default": True},
                {"key": "fan_rules.dui_dui_hu.fan", "label": "  └ 对对胡番数", "type": "number", "min": 0, "max": 8, "default": 1, "depends_on": "fan_rules.dui_dui_hu.enabled"},
                {"key": "fan_rules.dai_yao_jiu.enabled", "label": "番型：带幺九", "type": "boolean", "default": True},
                {"key": "fan_rules.dai_yao_jiu.fan", "label": "  └ 带幺九番数", "type": "number", "min": 0, "max": 8, "default": 2, "depends_on": "fan_rules.dai_yao_jiu.enabled"},
                {"key": "fan_rules.jiang_dui.enabled", "label": "番型：将对（2/5/8）", "type": "boolean", "default": True},
                {"key": "fan_rules.jiang_dui.fan", "label": "  └ 将对番数", "type": "number", "min": 0, "max": 8, "default": 3, "depends_on": "fan_rules.jiang_dui.enabled"},
                {"key": "fan_rules.jin_gou_diao.enabled", "label": "番型：金钩钓", "type": "boolean", "default": True},
                {"key": "fan_rules.jin_gou_diao.fan", "label": "  └ 金钩钓番数", "type": "number", "min": 0, "max": 8, "default": 1, "depends_on": "fan_rules.jin_gou_diao.enabled"},
                {"key": "fan_rules.men_qing.enabled", "label": "变体番型：门前清", "type": "boolean", "default": False},
                {"key": "fan_rules.men_qing.fan", "label": "  └ 门前清番数", "type": "number", "min": 0, "max": 8, "default": 1, "depends_on": "fan_rules.men_qing.enabled"},
                {"key": "fan_rules.zhong_zhang.enabled", "label": "变体番型：中张（断幺九）", "type": "boolean", "default": False},
                {"key": "fan_rules.zhong_zhang.fan", "label": "  └ 中张番数", "type": "number", "min": 0, "max": 8, "default": 1, "depends_on": "fan_rules.zhong_zhang.enabled"},
                {"key": "fan_rules.gen.enabled", "label": "根 / 带杠加番", "type": "boolean", "default": True},
                {"key": "fan_rules.gen.fan", "label": "  └ 每根番数", "type": "number", "min": 0, "max": 8, "default": 1, "depends_on": "fan_rules.gen.enabled"},
                {"key": "fan_rules.tian_di_hu.enabled", "label": "天胡 / 地胡", "type": "boolean", "default": True},
                {"key": "fan_rules.tian_di_hu.fan", "label": "  └ 天地胡番数", "type": "number", "min": 0, "max": 8, "default": 3, "depends_on": "fan_rules.tian_di_hu.enabled"},
                {"key": "fan_rules.haidi.enabled", "label": "海底捞月 / 海底炮", "type": "boolean", "default": True},
                {"key": "fan_rules.haidi.fan", "label": "  └ 海底番数", "type": "number", "min": 0, "max": 8, "default": 1, "depends_on": "fan_rules.haidi.enabled"},
            ],
        },
        {
            "group_id": "gang",
            "title": "四、刮风下雨（即时杠钱）",
            "fields": [
                {"key": "enable_gang_scoring", "label": "开启即时刮风下雨", "type": "boolean", "default": True},
                {"key": "dian_gang_points", "label": "点杠（明杠）倍数", "type": "number", "min": 0, "max": 20, "default": 2, "depends_on": "enable_gang_scoring"},
                {"key": "gua_feng_points", "label": "刮风（补杠）每家倍数", "type": "number", "min": 0, "max": 20, "default": 1, "depends_on": "enable_gang_scoring"},
                {"key": "xia_yu_points", "label": "下雨（暗杠）每家倍数", "type": "number", "min": 0, "max": 20, "default": 2, "depends_on": "enable_gang_scoring"},
                {"key": "gua_feng_immediate_only", "label": "仅现摸立刻补杠才收刮风钱", "type": "boolean", "default": False, "depends_on": "enable_gang_scoring"},
            ],
        },
        {
            "group_id": "flow",
            "title": "五、血战与流局结算",
            "fields": [
                {
                    "key": "blood_battle_mode",
                    "label": "终局模式",
                    "type": "select",
                    "default": "until_one_left",
                    "options": [
                        {"value": "until_one_left", "label": "血战到底（打至剩1家）"},
                        {"value": "single_win", "label": "一胡即止"},
                    ],
                },
                {"key": "check_flower_pig", "label": "流局查花猪", "type": "boolean", "default": True, "depends_on": "enable_ding_que"},
                {"key": "flower_pig_multiplier", "label": "花猪赔付倍数（0=跟随封顶）", "type": "number", "min": 0, "max": 256, "default": 0, "depends_on": "check_flower_pig"},
                {"key": "check_ting", "label": "流局查大叫", "type": "boolean", "default": True},
                {"key": "enable_tui_shui", "label": "流局未听牌退税（退杠钱）", "type": "boolean", "default": True, "depends_on": "enable_gang_scoring"},
            ],
        },
    ]
