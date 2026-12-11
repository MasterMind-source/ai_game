"""故障 A0 · Claude-Opus-5.5 — DEFECT / A0 算法模块。

角色：DEFECT（故障机器人），觉醒等级 A0。
起始遗物：Cracked Core（破碎核心）——战斗开始时自动充能 1 个闪电球，
因此第一回合起就存在被动输出，不需要额外的启动回合。

战斗经济：
- 闪电球（Lightning）承担主要输出，靠球位数量放大每回合的免费伤害；
  冰霜球（Frost）提供零能量的格挡，是把"能量换成伤害、球位换成防御"
  的关键；黑暗球（Dark）用于对付高血量精英与 Boss 的爆发；等离子球
  （Plasma）回补能量，让高费回合成立。
- 核心资源是球位（orb slots）与集中（Focus）。球位决定同时存在的被动
  触发数量，集中决定每次触发与激发的数值。故升级/选牌优先"集中 > 球位 >
  单体伤害 > 群体伤害"。
- 激发（Evoke）只在能斩杀、或需要把黑暗球变现、或本回合结束后球位溢出
  时才使用；否则保留被动触发，收益更高。

成长规划：A0 容错较高，第 1 幕以普通战斗积累卡牌与金币，血量 ≥ 70% 时吃
精英拿遗物；第 2 幕补足 AOE 与集中；第 3 幕靠商店移除瘦身 + 关键升级冲 Boss。

路线偏好：宝物 > 精英（血量健康）> 休整 > 未知 > 商店 > 普通战斗。血量低于
45% 时精英转为负权重、休整权重上调。

治疗与移除：休整点血量 < 45% 必治疗，否则优先锻造升级。商店移除优先清理
诅咒/状态牌与多余的打击、防御。

消耗品策略：药水只在致命回合或高压回合使用，普通回合保留；药水槽满时优先
丢弃价值最低的一瓶。

选牌界面意图：按提示语判断方向——弃置/消耗/移除/变化取价值最低，升级/复制/
挑选取价值最高；严格遵守 min/max、allowEmpty、cancelable 与有序约束。
"""

from __future__ import annotations

import math

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    effective_hp,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)

try:  # 仅作为最后兜底使用
    from sl2_arena.agents.sdk import AgentDecision as _AgentDecision
except Exception:  # pragma: no cover
    _AgentDecision = None


# --------------------------------------------------------------------------
# 常量
# --------------------------------------------------------------------------

ALGORITHM_ID = "defect_a0_claude_opus_5_5"

_ORB_KEYWORDS = (
    "充能",
    "激发",
    "集中",
    "闪电",
    "冰霜",
    "黑暗",
    "等离子",
    "球",
    "Channel",
    "Evoke",
    "Focus",
    "Lightning",
    "Frost",
    "Dark",
    "Plasma",
    "Orb",
)

_LEAVE_WORDS = ("离开", "离去", "走开", "退出", "算了", "leave", "depart", "back out")

_NODE_LABEL = {
    "Monster": "普通战斗",
    "Elite": "精英",
    "RestSite": "休整点",
    "Shop": "商店",
    "Treasure": "宝物",
    "Unknown": "未知事件",
    "Boss": "首领",
    "SecondBoss": "双首领",
}

_SHOP_LABEL = {
    "card": "卡牌",
    "relic": "遗物",
    "potion": "药水",
    "card_removal": "移除服务",
    "other": "商品",
}

_RARITY_TEXT = {
    "basic": 0.0,
    "starter": 0.0,
    "common": 0.0,
    "uncommon": 1.4,
    "rare": 3.0,
    "special": 2.6,
    "curse": -4.0,
    "status": -3.0,
}

_SEL_VERB = {
    "remove": "移除牌组中价值最低的牌",
    "upgrade": "升级价值最高的牌",
    "transform": "变化价值最低的牌",
    "discard": "弃置价值最低的牌",
    "exhaust": "消耗价值最低的牌",
    "duplicate": "复制价值最高的牌",
    "draw": "挑选价值最高的牌",
    "choose": "按牌组价值排序选择",
}

_SEL_HARMFUL = frozenset(("remove", "discard", "exhaust", "transform"))


# --------------------------------------------------------------------------
# 数值与文本工具
# --------------------------------------------------------------------------


def _num(value, default=0.0):
    """把任意协议字段安全地转成有限浮点数。"""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(out):
        return default
    return out


def _action_id(action):
    try:
        return int(action.get("actionId"))
    except (TypeError, ValueError, AttributeError):
        return 0


def _legal_actions(observation):
    rows = observation.get("legalActions") or ()
    out = []
    try:
        iterator = list(rows)
    except TypeError:
        return out
    for row in iterator:
        if not isinstance(row, dict):
            continue
        aid = row.get("actionId")
        if isinstance(aid, bool):
            continue
        try:
            int(aid)
        except (TypeError, ValueError):
            continue
        out.append(row)
    return out


def _card_text(card):
    if not isinstance(card, dict):
        return ""
    parts = []
    for key in ("renderedDesc", "description", "text", "name", "id"):
        value = card.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
    return " ".join(parts)


def _action_text(action):
    params = action.get("params") or {}
    if not isinstance(params, dict):
        return ""
    parts = []
    for key in (
        "title",
        "name",
        "id",
        "renderedDesc",
        "description",
        "text",
        "label",
        "prompt",
    ):
        value = params.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
    return " ".join(parts)


def _is_power(features):
    return str(getattr(features, "card_type", "") or "").strip().lower() in (
        "power",
        "能力",
    )


def _rarity_bonus(rarity):
    if isinstance(rarity, bool):
        return 0.0
    if isinstance(rarity, (int, float)):
        return {0: 0.0, 1: 1.4, 2: 3.0, 3: 2.6}.get(int(rarity), 0.4)
    text = str(rarity or "").strip().lower()
    if not text:
        return 0.0
    if text in _RARITY_TEXT:
        return _RARITY_TEXT[text]
    if "rare" in text:
        return 3.0
    if "uncommon" in text:
        return 1.4
    if "common" in text or "basic" in text:
        return 0.0
    if "curse" in text:
        return -4.0
    if "status" in text:
        return -3.0
    return 0.4


# --------------------------------------------------------------------------
# 卡牌价值模型
# --------------------------------------------------------------------------


def _card_value_core(features, text=""):
    """卡牌内在价值（与稀有度、重复张数无关）。"""
    value = 0.0
    value += _num(features.total_damage) * 0.55
    value += _num(features.block) * 0.50
    value += _num(features.draw) * 2.20
    value += _num(features.energy_gain) * 5.50
    value += _num(features.star_gain) * 1.00
    value += _num(features.apply_vulnerable) * 1.80
    value += _num(features.apply_weak) * 1.60
    value += _num(features.apply_poison) * 1.50
    value += _num(features.gain_focus) * 7.50
    value += _num(features.gain_strength) * 5.00
    value += _num(features.gain_dexterity) * 4.50
    value += _num(features.heal) * 1.00

    if features.is_aoe:
        value += 2.50
    if _is_power(features):
        value += 5.00
    if features.is_x_cost:
        value += 1.00
    if _num(features.hits) >= 2 and _num(features.total_damage) >= 8:
        value += 0.60

    cost = _num(features.energy_cost)
    efficiency = value * 0.85 if features.is_x_cost else value / max(1.0, cost)
    value = 0.50 * value + 0.50 * efficiency

    if features.exhausts:
        value -= 0.80
    if features.ethereal:
        value -= 1.50
    if features.retains:
        value += 0.40
    if text and any(key in text for key in _ORB_KEYWORDS):
        value += 1.20
    return value


def _card_reward_value(card, duplicate_counts=None):
    """选牌/商店用的卡牌评分。"""
    if not isinstance(card, dict):
        return 0.0
    try:
        features = parse_card_features(card)
    except Exception:
        return 0.0
    if features.is_curse_or_status or features.unplayable:
        return -25.0

    value = _card_value_core(features, _card_text(card))
    value += _rarity_bonus(card.get("rarity"))
    if features.upgraded:
        value += 0.60
    if features.has_enchantment:
        value += 1.00

    if duplicate_counts:
        name = str(card.get("name") or card.get("id") or "")
        if name:
            copies = int(_num(duplicate_counts.get(name), 0.0))
            if copies >= 1:
                value -= 1.40 * min(copies, 3)
    return value


def _deck_name_counts(deck):
    counts = {}
    try:
        iterator = list(deck or ())
    except TypeError:
        return counts
    for card in iterator:
        if not isinstance(card, dict):
            continue
        name = str(card.get("name") or card.get("id") or "")
        if name:
            counts[name] = counts.get(name, 0) + 1
    return counts


def _removal_value(ctx):
    """商店移除服务对本牌组的价值。"""
    deck = list(ctx.master_deck or ())
    if not deck:
        return 1.0
    curses = 0
    basics = 0
    for card in deck:
        if not isinstance(card, dict):
            continue
        try:
            features = parse_card_features(card)
        except Exception:
            continue
        if features.is_curse_or_status:
            curses += 1
        name = str(card.get("name") or card.get("id") or "")
        if name in ("Strike", "Defend", "打击", "防御"):
            basics += 1
    value = 2.0 + curses * 4.0 + min(basics, 6) * 0.35
    if len(deck) <= 10:
        value -= 2.5
    return value


# --------------------------------------------------------------------------
# 战斗评分
# --------------------------------------------------------------------------


def _score_play(ctx, action, threat_need, lethal):
    card = card_for_action(ctx, action)
    if not isinstance(card, dict):
        return -20.0
    try:
        features = parse_card_features(card)
    except Exception:
        return -10.0
    if features.is_curse_or_status or features.unplayable:
        return -35.0

    target = target_enemy_for_action(ctx, action)
    score = 0.0

    damage = _num(features.total_damage)
    if damage > 0:
        if isinstance(target, dict) and not target.get("dead"):
            enemy_hp = max(1.0, _num(effective_hp(target), 1.0))
            try:
                kills = bool(features.can_kill(target))
            except Exception:
                kills = damage >= enemy_hp
            if kills:
                score += 22.0 + min(damage, enemy_hp) * 0.40
            else:
                score += min(damage, enemy_hp) * 0.95
                if damage > enemy_hp:
                    score -= (damage - enemy_hp) * 0.30
        else:
            score += damage * 0.90
        if features.is_aoe:
            extra = 0
            try:
                extra = max(0, len(ctx.hittable_enemies) - 1)
            except Exception:
                extra = 0
            score += damage * 0.35 * extra

    block = _num(features.block)
    if block > 0:
        if threat_need > 0:
            useful = min(block, threat_need)
            score += useful * 1.40 + (block - useful) * 0.20
        else:
            score += block * 0.25

    score += _num(features.apply_vulnerable) * 3.00
    score += _num(features.apply_weak) * 2.80
    score += _num(features.apply_poison) * 2.20
    score += _num(features.gain_focus) * 9.00
    score += _num(features.gain_strength) * 5.00
    score += _num(features.gain_dexterity) * 4.50
    score += _num(features.draw) * 3.20
    score += _num(features.energy_gain) * 7.00
    score += _num(features.star_gain) * 1.20
    score += _num(features.heal) * 1.20

    if features.is_aoe:
        score += 3.50
    if _is_power(features):
        score += 6.00
    if features.exhausts:
        score -= 1.80
    if features.ethereal:
        score -= 5.00
    if features.retains:
        score += 0.40
    if any(key in _card_text(card) for key in _ORB_KEYWORDS):
        score += 2.50

    cost = _num(features.energy_cost)
    if not features.is_x_cost:
        score -= cost * 0.80
        if cost <= 0:
            score += 0.80
    if lethal and block <= 0 and damage <= 0:
        score -= 4.0
    return score


def _score_potion(ctx, action, threat_need, lethal):
    params = action.get("params") or {}
    text = ""
    if isinstance(params, dict):
        for key in ("renderedDesc", "description", "title", "name", "id"):
            value = params.get(key)
            if isinstance(value, str) and value:
                text += " " + value
    score = 1.0
    if lethal:
        score += 13.0
    elif threat_need >= 8:
        score += min(threat_need, 24) * 0.30
    else:
        score -= 1.2
    if any(key in text for key in ("格挡", "Block", "护盾")):
        score += min(threat_need, 20) * 0.25
    if any(key in text for key in ("伤害", "Damage", "攻击")):
        living = list(ctx.living_enemies or ())
        if living and _num(ctx.energy) <= 0:
            score += 5.0
    return score


def _combat_summary(ctx, best, threat_need, lethal):
    kind = str(best.get("kind") or "")
    if kind == "end_turn":
        return "结束回合，保留格挡与球位被动迎接敌方攻击"
    if kind == "use_potion":
        return "使用药水化解当前威胁，避免血量被压穿"
    if kind == "play_card":
        card = card_for_action(ctx, best) or {}
        name = str(card.get("name") or card.get("id") or "卡牌")
        target = target_enemy_for_action(ctx, best)
        if lethal:
            return "危机回合：打出《%s》优先压低致命伤害" % name
        if isinstance(target, dict) and target.get("name"):
            return "打出《%s》指向 %s，兼顾充能与格挡" % (name, target.get("name"))
        return "打出《%s》，维持充能与输出节奏" % name
    return "执行当前评分最高的战斗动作"


# --------------------------------------------------------------------------
# 排序 / 提交
# --------------------------------------------------------------------------


def _score_all(actions, scorer):
    scored = []
    for action in actions:
        try:
            value = _num(scorer(action), -1e6)
        except Exception:
            value = -1e6
        scored.append((action, value))
    scored.sort(key=lambda pair: (-pair[1], _action_id(pair[0])))
    return scored


def _finish(scored, summary, thinking=""):
    top = scored[:3] if len(scored) >= 3 else scored
    best = top[0][0]
    return choose_action(
        best,
        summary=summary,
        thinking=thinking,
        scored=[(action, score) for action, score in top],
    )


def _fallback(observation, reason):
    try:
        return safe_fallback_decision(observation, reason)
    except Exception:
        pass
    if _AgentDecision is not None:
        try:
            return _AgentDecision(
                action_id=None,
                indices=None,
                cancel=False,
                thinking="",
                summary=reason,
                latency_ms=0,
                tokens={},
                fallback_used=True,
                top_candidates=(),
                decision_summary=reason,
            )
        except Exception:
            pass
    return safe_fallback_decision(observation, reason)


# --------------------------------------------------------------------------
# 选择界面
# --------------------------------------------------------------------------


def _as_scope(observation, scope):
    if isinstance(scope, dict):
        return scope
    candidate = (
        observation.get("selectionScope") if isinstance(observation, dict) else None
    )
    if isinstance(candidate, dict):
        return candidate
    return {}


def _selection_intent(scope):
    parts = []
    if isinstance(scope, dict):
        for key in ("prompt", "screen", "selectionId"):
            value = scope.get(key)
            if isinstance(value, str):
                parts.append(value)
    text = " ".join(parts).lower()

    checks = (
        ("remove", ("remove", "删除", "移除", "去掉", "移出")),
        ("upgrade", ("upgrade", "smith", "升级", "强化", "锻造")),
        ("transform", ("transform", "变化", "转化", "转变")),
        ("discard", ("discard", "弃置", "弃掉", "丢弃")),
        ("exhaust", ("exhaust", "消耗", "除外", "放逐")),
        ("duplicate", ("duplicate", "copy", "复制", "拷贝")),
        ("draw", ("draw", "抽取", "挑选")),
    )
    for intent, keys in checks:
        if any(key in text for key in keys):
            return intent
    return "choose"


def _candidate_value(candidate, intent):
    try:
        features = parse_card_features(candidate)
    except Exception:
        return 0.0
    value = _card_value_core(features, _card_text(candidate))
    if intent == "upgrade":
        upgraded = (
            bool(candidate.get("upgraded")) or _num(candidate.get("upgrade"), 0.0) > 0
        )
        value += -3.0 if upgraded else 2.0
    return value


def _rank_selection(scope, candidates):
    intent = _selection_intent(scope)
    descending = intent not in _SEL_HARMFUL
    scored = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        index = candidate.get("index")
        if isinstance(index, bool) or not isinstance(index, int):
            continue
        scored.append((index, _candidate_value(candidate, intent)))
    if descending:
        scored.sort(key=lambda pair: (-pair[1], pair[0]))
    else:
        scored.sort(key=lambda pair: (pair[1], pair[0]))
    return [index for index, _ in scored]


# --------------------------------------------------------------------------
# 路线权重
# --------------------------------------------------------------------------


def _map_weights(ctx):
    hp_ratio = _num(ctx.hp_ratio, 1.0)
    gold = _num(ctx.gold)
    act_index = int(_num(ctx.act_index))

    weights = {
        "Monster": 1.0,
        "Elite": 2.2,
        "RestSite": 1.2,
        "Shop": 1.2,
        "Treasure": 2.6,
        "Unknown": 1.5,
        "Boss": 0.0,
        "SecondBoss": 0.0,
    }

    if hp_ratio < 0.45:
        weights["Elite"] = -1.2
        weights["RestSite"] = 2.8
        weights["Shop"] = 1.8
    elif hp_ratio < 0.65:
        weights["Elite"] = 0.8
        weights["RestSite"] = 2.0
    else:
        weights["Elite"] = 2.6

    if act_index == 0:
        weights["Elite"] = min(weights["Elite"], 1.6)

    if gold >= 150:
        weights["Shop"] = max(weights["Shop"], 2.2)
    elif gold < 60:
        weights["Shop"] = min(weights["Shop"], 0.7)

    return weights


def _generic_score(action):
    kind = str(action.get("kind") or "")
    if kind in ("act_proceed", "treasure_open", "map_go"):
        return 5.0
    if kind == "reward_take":
        return 4.0
    if kind in ("card_take", "event_choose", "rest_choose"):
        return 3.0
    if kind == "end_turn":
        return 0.5
    if kind == "play_card":
        return 0.2
    if kind in ("shop_leave", "reward_skip", "card_alternative"):
        return 0.0
    if kind == "use_potion":
        return -1.0
    if kind == "drop_potion":
        return -5.0
    if kind == "shop_buy":
        return 0.5
    return 0.1


# --------------------------------------------------------------------------
# 机器人
# --------------------------------------------------------------------------


class DefectA0Bot(BaseArenaBot):
    """DEFECT / A0 充能体：以集中与球位为核心，稳定滚雪球。"""

    def __init__(self, *args, **kwargs):
        try:
            super().__init__(*args, **kwargs)
        except Exception:
            try:
                super().__init__()
            except Exception:
                pass
        self._reset_state("")

    # -- 每局重置 ---------------------------------------------------------

    def _reset_state(self, seed):
        self._seed = str(seed or "")
        self._skipped_card_rewards = set()
        self._shop_bought = set()
        self._event_tries = {}

    def on_run_start(self, seed: str) -> None:
        try:
            self._reset_state(seed)
        except Exception:
            pass

    # -- 战斗 -------------------------------------------------------------

    def decide_combat(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return _fallback(observation, "战斗阶段无可用行动")

            enemies = list(ctx.living_enemies or ())
            if not enemies:
                enemies = list(ctx.enemies or ())
            incoming = _num(total_incoming_damage(enemies), 0.0)
            need = max(0.0, incoming - _num(ctx.block, 0.0))
            lethal = need > 0 and need >= _num(ctx.hp, 1.0)

            def scorer(action):
                kind = str(action.get("kind") or "")
                if kind == "play_card":
                    return _score_play(ctx, action, need, lethal)
                if kind == "use_potion":
                    return _score_potion(ctx, action, need, lethal)
                if kind == "end_turn":
                    return 0.0
                if kind == "drop_potion":
                    return -50.0
                return -5.0

            scored = _score_all(actions, scorer)
            summary = _combat_summary(ctx, scored[0][0], need, lethal)
            return _finish(scored, summary)
        except Exception:
            return _fallback(observation, "战斗决策兜底")

    # -- 卡牌奖励 ---------------------------------------------------------

    def decide_card_reward(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return _fallback(observation, "卡牌奖励无可选行动")

            key = (int(_num(ctx.act_index)), int(_num(ctx.total_floor)))
            skip_forced = key in self._skipped_card_rewards
            duplicates = _deck_name_counts(ctx.master_deck)

            def scorer(action):
                kind = str(action.get("kind") or "")
                if kind == "card_take":
                    return _card_reward_value(card_for_action(ctx, action), duplicates)
                if kind == "reward_skip":
                    return 2.2 if not skip_forced else 500.0
                if kind == "card_alternative":
                    return 1.4 if not skip_forced else 480.0
                return -8.0

            scored = _score_all(actions, scorer)
            best = scored[0][0]
            kind = str(best.get("kind") or "")
            if kind in ("reward_skip", "card_alternative"):
                self._skipped_card_rewards.add(key)
                summary = "跳过本次卡牌奖励，保持牌组精简"
            else:
                card = card_for_action(ctx, best) or {}
                name = str(card.get("name") or card.get("id") or "卡牌")
                summary = "选取《%s》，补强充能与输出" % name
            return _finish(scored, summary)
        except Exception:
            return _fallback(observation, "卡牌奖励兜底")

    # -- 通用奖励 ---------------------------------------------------------

    def decide_reward(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return _fallback(observation, "奖励阶段无可选行动")

            try:
                open_slots = len(ctx.open_potion_slots or ())
            except Exception:
                open_slots = 0

            def scorer(action):
                kind = str(action.get("kind") or "")
                params = action.get("params") or {}
                if kind == "reward_take":
                    rtype = str(params.get("type") or "").lower()
                    if "gold" in rtype:
                        return 6.0 + _num(params.get("gold")) * 0.05
                    if "relic" in rtype:
                        return 9.5
                    if "potion" in rtype:
                        return 3.6 if open_slots > 0 else 0.2
                    if "card" in rtype:
                        return 6.5
                    if "key" in rtype:
                        return 7.5
                    return 3.0
                if kind == "reward_skip":
                    return 0.0
                return -6.0

            scored = _score_all(actions, scorer)
            best = scored[0][0]
            params = best.get("params") or {}
            rtype = str(params.get("type") or "").lower()
            if str(best.get("kind") or "") == "reward_skip":
                summary = "放弃本次收益不佳的奖励"
            elif "card" in rtype:
                summary = "领取卡牌奖励，进入选牌评估"
            elif "relic" in rtype:
                summary = "领取遗物，强化整局成长曲线"
            elif "gold" in rtype:
                summary = "领取金币，为商店与移除蓄资"
            elif "potion" in rtype:
                summary = "领取药水，补充应急手段"
            else:
                summary = "领取当前奖励"
            return _finish(scored, summary)
        except Exception:
            return _fallback(observation, "奖励决策兜底")

    # -- 地图 -------------------------------------------------------------

    def decide_map(self, observation):
        try:
            ctx = extract_context(observation)
            actions = [
                action
                for action in _legal_actions(observation)
                if str(action.get("kind") or "") == "map_go"
            ]
            if not actions:
                return _fallback(observation, "地图阶段无可选路径")

            weights = _map_weights(ctx)
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None
            strong = _num(ctx.hp_ratio, 1.0) >= 0.70

            def scorer(action):
                params = action.get("params") or {}
                node_type = str(params.get("type") or "")
                score = _num(weights.get(node_type), 1.0) * 3.2
                col = params.get("col")
                row = params.get("row")
                if graph is not None:
                    try:
                        score += _num(graph.best_path_score(col, row, weights)) * 0.70
                    except Exception:
                        pass
                    try:
                        counts = graph.reachable_type_counts(col, row) or {}
                        score += _num(counts.get("Elite")) * (0.45 if strong else -0.75)
                        score += _num(counts.get("RestSite")) * 0.25
                        score += _num(counts.get("Shop")) * 0.15
                    except Exception:
                        pass
                return score

            scored = _score_all(actions, scorer)
            best = scored[0][0]
            node_type = str((best.get("params") or {}).get("type") or "")
            label = _NODE_LABEL.get(node_type, node_type or "路径")
            summary = "路线选择：前往%s，兼顾后续收益与当前血量" % label
            return _finish(scored, summary)
        except Exception:
            return _fallback(observation, "地图决策兜底")

    # -- 商店 -------------------------------------------------------------

    def decide_shop(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return _fallback(observation, "商店阶段无可选行动")

            gold = _num(ctx.gold)
            try:
                open_slots = len(ctx.open_potion_slots or ())
            except Exception:
                open_slots = 0
            floor = int(_num(ctx.total_floor))
            bought = self._shop_bought

            def scorer(action):
                kind = str(action.get("kind") or "")
                if kind == "shop_leave":
                    return 0.0
                if kind != "shop_buy":
                    return -6.0
                params = action.get("params") or {}
                cost = _num(params.get("cost"), 0.0)
                if cost > gold:
                    return -60.0
                key = (floor, str(action.get("handle") or _action_id(action)))
                if key in bought:
                    return -45.0
                entry = str(params.get("entryType") or "other").lower()
                reserve_penalty = -2.0 if gold - cost < 40 else 0.0
                if entry == "card":
                    card = card_for_action(ctx, action) or params
                    return _card_reward_value(card) - cost * 0.05 + reserve_penalty
                if entry == "relic":
                    return 9.0 - cost * 0.02 + reserve_penalty
                if entry == "potion":
                    if open_slots <= 0:
                        return -3.0
                    return 3.2 - cost * 0.05
                if entry == "card_removal":
                    return _removal_value(ctx) - cost * 0.05
                return 0.4

            scored = _score_all(actions, scorer)
            best = scored[0][0]
            if str(best.get("kind") or "") == "shop_buy":
                key = (floor, str(best.get("handle") or _action_id(best)))
                bought.add(key)
                params = best.get("params") or {}
                entry = str(params.get("entryType") or "").lower()
                label = str(
                    params.get("title")
                    or params.get("name")
                    or params.get("id")
                    or "商品"
                )
                summary = "购买%s《%s》，补强当前牌组" % (
                    _SHOP_LABEL.get(entry, "商品"),
                    label,
                )
            else:
                summary = "离开商店，保留金币用于后续升级与移除"
            return _finish(scored, summary)
        except Exception:
            return _fallback(observation, "商店决策兜底")

    # -- 休整点 -----------------------------------------------------------

    def decide_rest(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return _fallback(observation, "休整点无可选行动")

            hp_ratio = _num(ctx.hp_ratio, 1.0)
            upgradeable = 0
            for card in ctx.master_deck or ():
                if not isinstance(card, dict):
                    continue
                try:
                    features = parse_card_features(card)
                except Exception:
                    continue
                if features.is_curse_or_status or features.upgraded:
                    continue
                upgradeable += 1

            def scorer(action):
                if str(action.get("kind") or "") != "rest_choose":
                    return -6.0
                text = _action_text(action).lower()
                if any(
                    key in text for key in ("smith", "upgrade", "锻造", "升级", "敲")
                ):
                    value = 7.0 if upgradeable > 0 else -5.0
                    if hp_ratio < 0.45:
                        value -= 6.0
                    return value
                if any(
                    key in text
                    for key in ("rest", "heal", "恢复", "休息", "睡觉", "治疗")
                ):
                    value = (1.0 - hp_ratio) * 16.0 + 1.0
                    if hp_ratio > 0.80:
                        value -= 4.0
                    return value
                if any(
                    key in text
                    for key in ("dig", "toil", "lift", "recall", "记忆", "挖掘")
                ):
                    return 2.0
                return 0.5

            scored = _score_all(actions, scorer)
            best = scored[0][0]
            text = _action_text(best).lower()
            if any(key in text for key in ("smith", "upgrade", "锻造", "升级", "敲")):
                summary = "锻造升级核心卡牌，提升整套牌的上限"
            elif hp_ratio < 0.45:
                summary = "休息回血，避免带着残血进入下一场战斗"
            else:
                summary = "休整点按血量与升级收益择优处理"
            return _finish(scored, summary)
        except Exception:
            return _fallback(observation, "休整点决策兜底")

    # -- 事件 -------------------------------------------------------------

    def decide_event(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return _fallback(observation, "事件阶段无可选行动")

            key = (int(_num(ctx.act_index)), int(_num(ctx.total_floor)))
            tries = self._event_tries.get(key) or {}
            hp_ratio = _num(ctx.hp_ratio, 1.0)

            def scorer(action):
                if str(action.get("kind") or "") != "event_choose":
                    return -6.0
                tag = str(action.get("handle") or _action_id(action))
                text = _action_text(action)
                value = 0.0
                if text:
                    try:
                        effects = parse_effect_text(text)
                    except Exception:
                        effects = None
                    if effects is not None:
                        value += _num(effects.gold_gain) * 0.08
                        value += _num(effects.obtain_relic) * 6.0
                        value += _num(effects.obtain_card) * 2.0
                        value += _num(effects.obtain_potion) * 1.0
                        value += _num(effects.max_hp_gain) * 0.80
                        value += _num(effects.heal) * 0.12
                        value += _num(effects.upgrade_card) * 2.5
                        value += _num(effects.remove_card) * 2.5
                        value += _num(effects.transform_card) * 1.5
                        value += _num(effects.draw) * 0.05
                        value += _num(effects.energy_gain) * 0.10
                        value -= _num(effects.gold_loss) * 0.06
                        value -= _num(effects.max_hp_loss) * 1.4
                        value -= _num(effects.hp_loss) * (
                            2.0 if hp_ratio < 0.5 else 0.55
                        )
                        value -= _num(effects.curse_risk) * 3.0
                    low = text.lower()
                    if any(word in low for word in _LEAVE_WORDS):
                        value -= 2.5
                value -= _num(tries.get(tag), 0.0) * 6.0
                return value

            scored = _score_all(actions, scorer)
            best = scored[0][0]
            tag = str(best.get("handle") or _action_id(best))
            updated = dict(tries)
            updated[tag] = _num(tries.get(tag), 0.0) + 1.0
            self._event_tries[key] = updated

            text = _action_text(best)
            if text:
                summary = "选择事件选项「%s」，追求最大净收益" % text[:24]
            else:
                summary = "选择当前净收益最高的事件选项"
            return _finish(scored, summary)
        except Exception:
            return _fallback(observation, "事件决策兜底")

    # -- 宝箱 -------------------------------------------------------------

    def decide_treasure(self, observation):
        try:
            actions = _legal_actions(observation)
            if not actions:
                return _fallback(observation, "宝箱阶段无可选行动")

            def scorer(action):
                return 5.0 if str(action.get("kind") or "") == "treasure_open" else -2.0

            return _finish(_score_all(actions, scorer), "开启宝箱，获取遗物与金币")
        except Exception:
            return _fallback(observation, "宝箱决策兜底")

    # -- 幕间 -------------------------------------------------------------

    def decide_act(self, observation):
        try:
            actions = _legal_actions(observation)
            if not actions:
                return _fallback(observation, "幕间阶段无可选行动")

            def scorer(action):
                return 6.0 if str(action.get("kind") or "") == "act_proceed" else 1.0

            return _finish(
                _score_all(actions, scorer), "推进到下一幕，重新规划路线与资源"
            )
        except Exception:
            return _fallback(observation, "幕间决策兜底")

    # -- 通用兜底 ---------------------------------------------------------

    def decide_other(self, observation):
        try:
            actions = _legal_actions(observation)
            if not actions:
                return _fallback(observation, "无可执行行动")
            return _finish(
                _score_all(actions, _generic_score), "按通用优先级推进当前界面"
            )
        except Exception:
            return _fallback(observation, "通用决策兜底")

    # -- 选择界面 ---------------------------------------------------------

    def decide_selection(self, observation, scope=None):
        """选择界面：位置参数 scope 由框架传入，缺省时回落到 observation。"""
        try:
            resolved = _as_scope(observation, scope)
        except Exception:
            resolved = {}

        try:
            candidates = list(resolved.get("candidates") or ())
        except TypeError:
            candidates = []

        try:
            intent = _selection_intent(resolved)
            ranked = _rank_selection(resolved, candidates)
            prefer_min = intent in _SEL_HARMFUL
            prefer_cancel = bool(resolved.get("cancelable")) and not ranked
            summary = _SEL_VERB.get(intent, _SEL_VERB["choose"])
            return make_selection_decision(
                resolved,
                ranked,
                prefer_cancel=prefer_cancel,
                prefer_min=prefer_min,
                summary=summary,
                thinking="按牌组价值排序",
            )
        except Exception:
            pass

        try:
            return make_selection_decision(
                resolved,
                [],
                prefer_cancel=True,
                prefer_min=True,
                summary="取消本次选择",
                thinking="",
            )
        except Exception:
            pass

        return _fallback(observation, "选择阶段兜底")


# --------------------------------------------------------------------------
# 注册
# --------------------------------------------------------------------------

ALGORITHMS = {
    ALGORITHM_ID: (
        lambda params: DefectA0Bot(),
        {
            "display_name": "故障A0 · Claude-Opus-5.5",
            "family": "Defect-A0",
            "color": "#a78bfa",
            "version": "1.0.0",
            "description": (
                "DEFECT A0 充能体：以集中与球位为核心安排能量与格挡，"
                "闪电主输出、冰霜稳防御、黑暗打爆发，路线偏好精英与宝物，"
                "商店优先移除诅咒与基础牌。"
            ),
        },
    ),
}
