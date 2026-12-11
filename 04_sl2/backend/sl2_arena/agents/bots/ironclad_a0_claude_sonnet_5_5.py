"""铁甲战士 A0 机器人 —— ironclad_a0_claude_sonnet_5_5.

角色：IRONCLAD，飞升等级：0，起始遗物：燃烧之血。
战斗结束后回复 6 点生命属于预期资源，但它不是承受可避免致命伤害的理由：
能避免的伤害仍然要挡，能斩杀的回合仍然要斩。

战斗内优先：斩杀 > 挡下必吃伤害 > 施加易伤/虚弱 > 过牌与能量 > 廉价输出。
战斗外优先：只加能补短板的牌，优先删打击/防御，篝火按血量取舍，
精英与商店按血量/金币/牌组强度动态评估，药水留给精英与 Boss。
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_reward_action,
    classify_selection_intent,
    classify_shop_action,
    deterministic_rng,
    effective_hp,
    enemy_incoming_damage,
    enemy_intent_tags,
    extract_context,
    group_actions,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)

# ---------------------------------------------------------------------------
# 通用小工具（全部无副作用、不会抛异常）
# ---------------------------------------------------------------------------

_FINITE_CAP = 1.0e15
_STRIKE_IDS = ("STRIKE_IRONCLAD", "STRIKE", "打击")
_DEFEND_IDS = ("DEFEND_IRONCLAD", "DEFEND", "防御")


def _num(value: Any, default: float = 0.0) -> float:
    """把任意观测字段安全转成 float；bool 视为 0/1 层数。"""
    try:
        if isinstance(value, bool):
            return 1.0 if value else 0.0
        out = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(out):
        return default
    return out


def _ratio(value: Any, default: float = 1.0) -> float:
    out = _num(value, default)
    return min(1.0, max(0.0, out))


def _aid(action: Any) -> int:
    if not isinstance(action, dict):
        return -1
    try:
        return int(action.get("actionId"))
    except (TypeError, ValueError):
        return -1


def _kind(action: Any) -> str:
    if not isinstance(action, dict):
        return ""
    return str(action.get("kind") or "")


def _fin(value: Any) -> float:
    out = _num(value, 0.0)
    if out > _FINITE_CAP:
        return _FINITE_CAP
    if out < -_FINITE_CAP:
        return -_FINITE_CAP
    return out


def _ehp(enemy: Any) -> float:
    if not isinstance(enemy, dict):
        return 1.0
    try:
        value = effective_hp(enemy)
        if value is not None:
            return max(1.0, _num(value, 1.0))
    except Exception:
        pass
    return max(1.0, _num(enemy.get("hp", enemy.get("currentHp", 1)), 1.0))


def _power_amount(enemy: Any, *names: str) -> float:
    """读取敌人身上的能力层数（易伤/虚弱/力量……），容忍多种字段拼写。"""
    if not isinstance(enemy, dict):
        return 0.0
    total = 0.0
    needles = tuple(n.lower() for n in names)
    for power in enemy.get("powers") or ():
        if not isinstance(power, dict):
            continue
        key = " ".join(
            str(power.get(k) or "")
            for k in ("id", "name", "powerId", "powerName", "title")
        ).lower()
        if not key:
            continue
        if any(n in key for n in needles):
            total += _num(
                power.get("amount", power.get("stacks", power.get("value", 0))), 0.0
            )
    return total


def _threat(enemy: Any) -> float:
    """给敌人排危险度：当前意图伤害 + 增益/减益倾向。"""
    if not isinstance(enemy, dict):
        return 0.0
    try:
        damage = _num(enemy_incoming_damage(enemy), 0.0)
    except Exception:
        damage = _num(enemy.get("intentDamage", 0), 0.0)
    bonus = 0.0
    try:
        tags = " ".join(str(t).lower() for t in (enemy_intent_tags(enemy) or ()))
    except Exception:
        tags = ""
    if "buff" in tags or "strength" in tags or "强化" in tags or "力量" in tags:
        bonus += 2.5
    if "debuff" in tags or "虚弱" in tags or "易伤" in tags:
        bonus += 1.0
    if "attack" in tags or "攻击" in tags:
        bonus += 0.5
    return damage + bonus


def _incoming(ctx: Any) -> int:
    """本回合我方还要承受的净伤害（已扣掉当前格挡）。"""
    try:
        raw = _num(total_incoming_damage(getattr(ctx, "living_enemies", ()) or ()), 0.0)
    except Exception:
        raw = 0.0
        for enemy in getattr(ctx, "living_enemies", ()) or ():
            try:
                raw += _num(enemy_incoming_damage(enemy), 0.0)
            except Exception:
                continue
    block = _num(getattr(ctx, "block", 0), 0.0)
    return max(0, int(round(raw - block)))


_POTION_SLOT_KEYS = (
    "slot",
    "potionSlot",
    "slotIndex",
    "potionIndex",
    "index",
    "handIndex",
)


def _potion_for_action(ctx: Any, action: dict) -> Optional[dict]:
    params = action.get("params") or {}
    potions = list(getattr(ctx, "potions", ()) or ())
    idx: Optional[int] = None
    for key in _POTION_SLOT_KEYS:
        if key in params:
            try:
                idx = int(params[key])
                break
            except (TypeError, ValueError):
                continue
    if idx is not None and 0 <= idx < len(potions):
        candidate = potions[idx]
        if isinstance(candidate, dict):
            return candidate
    ident = params.get("potionId") or params.get("id")
    if ident:
        for candidate in potions:
            if isinstance(candidate, dict) and candidate.get("id") == ident:
                return candidate
    for candidate in potions:
        if isinstance(candidate, dict) and not candidate.get("empty"):
            return candidate
    return None


_SEL_LOW_KEYS = (
    "弃置",
    "弃掉",
    "丢弃",
    "移除",
    "消耗",
    "删除",
    "失去",
    "转化",
    "变化",
    "变换",
    "discard",
    "exhaust",
    "remove",
    "lose",
    "transform",
    "sacrifice",
)
_SEL_HIGH_KEYS = (
    "升级",
    "强化",
    "复制",
    "加入手牌",
    "获得",
    "抽取",
    "upgrade",
    "duplicate",
    "add",
    "gain",
    "copy",
)


def _selection_mode(intent: str, prompt: str) -> str:
    text = (str(intent or "") + " " + str(prompt or "")).lower()
    for key in _SEL_LOW_KEYS:
        if key.lower() in text:
            return "low"
    for key in _SEL_HIGH_KEYS:
        if key.lower() in text:
            return "high"
    return "high"


def _is_upgrade_intent(intent: str, prompt: str) -> bool:
    text = (str(intent or "") + " " + str(prompt or "")).lower()
    return "升级" in text or "强化" in text or "upgrade" in text or "smith" in text


def _upgrade_bonus(card: Any) -> float:
    """升级选择的偏好：优先尚未升级、升级收益大的牌。"""
    try:
        feats = parse_card_features(card)
    except Exception:
        return 0.0
    if getattr(feats, "upgraded", False):
        return -30.0
    if getattr(feats, "is_curse_or_status", False):
        return -40.0
    bonus = 0.0
    damage = _num(getattr(feats, "total_damage", 0))
    if damage <= 0:
        damage = _num(getattr(feats, "damage", 0))
    block = _num(getattr(feats, "block", 0))
    cost = _num(getattr(feats, "energy_cost", 0))
    bonus += min(damage, 14.0) * 0.40
    bonus += min(block, 12.0) * 0.32
    if cost >= 2:
        bonus += 0.9
    if getattr(feats, "is_aoe", False):
        bonus += 0.7
    return bonus


# ---------------------------------------------------------------------------
# 机器人
# ---------------------------------------------------------------------------


class IroncladA0Bot(BaseArenaBot):
    """铁甲战士 A0：斩杀优先、挡伤精确、卡组精简、路线按血量取舍。"""

    CHARACTER = "IRONCLAD"
    ASCENSION = 0

    def __init__(self) -> None:
        try:
            super().__init__()
        except Exception:
            pass
        self._seed = ""
        self._skipped_card_rewards: set = set()
        self._shop_log: Dict[Tuple[int, int], set] = {}
        self._event_log: Dict[Tuple[int, int], set] = {}
        self._decision_count = 0

    # -- 生命周期 ---------------------------------------------------------

    def on_run_start(self, seed: str, *args: Any, **kwargs: Any) -> None:
        self._seed = str(seed or "")
        self._skipped_card_rewards = set()
        self._shop_log = {}
        self._event_log = {}
        self._decision_count = 0

    # -- 阶段钩子（全部容忍额外参数，避免调度签名差异） --------------------

    def decide_combat(
        self, observation: dict, *args: Any, **kwargs: Any
    ) -> AgentDecision:
        return self._guard(lambda obs: self._combat(obs), observation, "战斗")

    def decide_card_reward(
        self, observation: dict, *args: Any, **kwargs: Any
    ) -> AgentDecision:
        return self._guard(lambda obs: self._card_reward(obs), observation, "选牌")

    def decide_reward(
        self, observation: dict, *args: Any, **kwargs: Any
    ) -> AgentDecision:
        return self._guard(lambda obs: self._reward(obs), observation, "奖励")

    def decide_map(self, observation: dict, *args: Any, **kwargs: Any) -> AgentDecision:
        return self._guard(lambda obs: self._map(obs), observation, "路线")

    def decide_shop(
        self, observation: dict, *args: Any, **kwargs: Any
    ) -> AgentDecision:
        return self._guard(lambda obs: self._shop(obs), observation, "商店")

    def decide_rest(
        self, observation: dict, *args: Any, **kwargs: Any
    ) -> AgentDecision:
        return self._guard(lambda obs: self._rest(obs), observation, "营地")

    def decide_event(
        self, observation: dict, *args: Any, **kwargs: Any
    ) -> AgentDecision:
        return self._guard(lambda obs: self._event(obs), observation, "事件")

    def decide_treasure(
        self, observation: dict, *args: Any, **kwargs: Any
    ) -> AgentDecision:
        return self._guard(lambda obs: self._treasure(obs), observation, "宝箱")

    def decide_act(self, observation: dict, *args: Any, **kwargs: Any) -> AgentDecision:
        return self._guard(lambda obs: self._act(obs), observation, "幕间")

    def decide_selection(
        self, observation: dict, scope: Optional[dict] = None, *args: Any, **kwargs: Any
    ) -> AgentDecision:
        # 调度层会以 decide_selection(observation, scope) 调用；也兼容只传 observation。
        resolved = scope if isinstance(scope, dict) and scope else None
        return self._guard(
            lambda obs: self._selection(obs, resolved), observation, "选择"
        )

    def decide_other(
        self, observation: dict, *args: Any, **kwargs: Any
    ) -> AgentDecision:
        return self._guard(lambda obs: self._other(obs), observation, "其他")

    # -- 决策骨架 ---------------------------------------------------------

    def _guard(self, fn, observation: dict, label: str) -> AgentDecision:
        try:
            decision = fn(observation)
            if decision is not None:
                return decision
        except Exception:
            pass
        return self._safety(observation, f"{label}阶段改用安全兜底")

    @staticmethod
    def _actions(observation: dict) -> List[dict]:
        raw = observation.get("legalActions") or ()
        out: List[dict] = []
        for action in raw:
            if isinstance(action, dict) and _aid(action) >= 0:
                out.append(action)
        return out

    @staticmethod
    def _floor_key(ctx: Any) -> Tuple[int, int]:
        return (
            int(_num(getattr(ctx, "act_index", 0), 0)),
            int(_num(getattr(ctx, "total_floor", 0), 0)),
        )

    def _sorted_scored(self, scored: Iterable) -> List[Tuple[dict, float]]:
        cleaned: List[Tuple[dict, float]] = []
        seen = set()
        for pair in scored:
            try:
                action, value = pair
            except (TypeError, ValueError):
                continue
            if not isinstance(action, dict):
                continue
            aid = _aid(action)
            if aid < 0 or aid in seen:
                continue
            seen.add(aid)
            cleaned.append((action, _fin(value)))
        cleaned.sort(key=lambda item: (-item[1], _aid(item[0])))
        return cleaned

    @staticmethod
    def _ensure_all(actions: Sequence[dict], scored: List, base: float = 0.0) -> List:
        seen = set()
        for action, _value in scored:
            if isinstance(action, dict):
                seen.add(_aid(action))
        for action in actions:
            if _aid(action) not in seen:
                scored.append((action, base))
        return scored

    def _tally(
        self, scored, summary: str, thinking: str = ""
    ) -> Optional[AgentDecision]:
        """统一出口：按分数降序排列，最高分动作被选中，附前三名候选。"""
        ordered = self._sorted_scored(scored)
        if not ordered:
            return None
        top = ordered[:3]
        return choose_action(
            top[0][0],
            summary=summary,
            thinking=thinking,
            scored=[(action, score) for action, score in top],
        )

    def _safety(self, observation: dict, reason: str) -> AgentDecision:
        """异常兜底：仍然给出合法的、带候选列表的决策。"""
        try:
            actions = self._actions(observation)
            if not actions:
                return safe_fallback_decision(observation, reason)
            scored = []
            for index, action in enumerate(actions):
                scored.append((action, 1.0 - index * 1.0e-3))
            decision = self._tally(scored, reason)
            if decision is not None:
                return decision
        except Exception:
            pass
        try:
            return safe_fallback_decision(observation, reason)
        except Exception:
            return AgentDecision(
                action_id=0,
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

    # -- 战斗 -------------------------------------------------------------

    def _combat(self, observation: dict) -> Optional[AgentDecision]:
        ctx = extract_context(observation)
        actions = self._actions(observation)
        if not actions:
            return None
        by_kind = group_actions(actions)
        plays = list(by_kind.get("play_card") or ())
        potions = list(by_kind.get("use_potion") or ())
        drops = list(by_kind.get("drop_potion") or ())
        ends = list(by_kind.get("end_turn") or ())

        incoming = _incoming(ctx)
        hp_ratio = _ratio(getattr(ctx, "hp_ratio", 1.0))

        vuln_applier = False
        biggest = 0.0
        for card in getattr(ctx, "hand", ()) or ():
            try:
                feats = parse_card_features(card)
            except Exception:
                continue
            if _num(getattr(feats, "apply_vulnerable", 0)) > 0:
                vuln_applier = True
            hit = _num(getattr(feats, "total_damage", 0))
            if hit <= 0:
                hit = _num(getattr(feats, "damage", 0))
            if hit > biggest:
                biggest = hit

        scored: List[Tuple[dict, float]] = []
        for action in plays:
            scored.append(
                (
                    action,
                    self._score_play(
                        ctx, action, incoming, vuln_applier, biggest, hp_ratio
                    ),
                )
            )
        for action in potions:
            scored.append((action, self._score_potion(ctx, action, incoming, hp_ratio)))
        for action in drops:
            scored.append((action, -40.0))
        end_base = 8.0 if (not plays and not potions) else 0.0
        for action in ends:
            scored.append((action, end_base))
        self._ensure_all(actions, scored, base=-6.0)

        ordered = self._sorted_scored(scored)
        if not ordered:
            return None
        summary = self._combat_summary(ctx, ordered[0][0], incoming, hp_ratio)
        return self._tally(scored, summary)

    def _score_play(
        self,
        ctx: Any,
        action: dict,
        incoming: int,
        vuln_applier: bool,
        biggest: float,
        hp_ratio: float,
    ) -> float:
        card = card_for_action(ctx, action)
        if not card:
            return -9.0
        try:
            feats = parse_card_features(card)
        except Exception:
            return -9.0
        if getattr(feats, "is_curse_or_status", False):
            return -30.0

        energy = _num(getattr(ctx, "energy", 0))
        cost = _num(getattr(feats, "energy_cost", 0))
        damage = _num(getattr(feats, "total_damage", 0))
        if damage <= 0:
            damage = _num(getattr(feats, "damage", 0)) * max(
                1.0, _num(getattr(feats, "hits", 1), 1.0)
            )
        living = list(getattr(ctx, "living_enemies", ()) or ())
        score = 0.0

        if getattr(feats, "is_x_cost", False):
            score += energy * 1.7

        # 伤害与斩杀
        if damage > 0 and living:
            if getattr(feats, "is_aoe", False):
                total = 0.0
                kills = 0
                for enemy in living:
                    ehp = _ehp(enemy)
                    total += min(damage, ehp)
                    if damage >= ehp:
                        kills += 1
                score += total * 1.2
                if kills:
                    score += kills * (45.0 + 8.0 * kills)
            else:
                target = target_enemy_for_action(ctx, action)
                if not isinstance(target, dict):
                    target = living[0]
                ehp = _ehp(target)
                dealt = min(damage, ehp)
                score += dealt
                if damage >= ehp:
                    # 斩杀：优先干掉最危险的敌人
                    score += 55.0 + _threat(target) * 7.0
                else:
                    applies_vuln = _num(getattr(feats, "apply_vulnerable", 0))
                    if (
                        vuln_applier
                        and applies_vuln <= 0
                        and _power_amount(target, "vulnerable", "易伤") <= 0
                    ):
                        # 手上有易伤牌，先上易伤再打更划算
                        score -= 0.18 * dealt
                    if (
                        applies_vuln > 0
                        and _power_amount(target, "vulnerable", "易伤") > 0
                    ):
                        score -= 3.0
        elif damage > 0:
            score += damage * 0.6

        # 格挡只按真实会吃到的伤害计价
        block = _num(getattr(feats, "block", 0))
        if block > 0:
            covered = min(block, float(incoming))
            score += covered
            score += (block - covered) * 0.22

        heal = _num(getattr(feats, "heal", 0))
        if heal > 0:
            score += heal * (1.9 if hp_ratio < 0.5 else 0.9)

        score += _num(getattr(feats, "draw", 0)) * 1.8
        score += _num(getattr(feats, "energy_gain", 0)) * 2.4
        score += _num(getattr(feats, "star_gain", 0)) * 0.8

        vulnerable = _num(getattr(feats, "apply_vulnerable", 0))
        if vulnerable > 0:
            score += vulnerable * (2.6 if biggest >= 10.0 else 1.6)
        weak = _num(getattr(feats, "apply_weak", 0))
        if weak > 0:
            score += weak * (2.2 if incoming > 0 else 0.6)
        poison = _num(getattr(feats, "apply_poison", 0))
        if poison > 0:
            score += poison * 1.6
        score += _num(getattr(feats, "gain_strength", 0)) * 2.8
        score += _num(getattr(feats, "gain_dexterity", 0)) * 2.2
        score += _num(getattr(feats, "gain_focus", 0)) * 1.5

        if getattr(feats, "exhausts", False):
            score -= 0.4
        if getattr(feats, "ethereal", False):
            score -= 1.5
        if getattr(feats, "retains", False):
            score += 0.5
        if getattr(feats, "upgraded", False):
            score += 0.3
        score -= cost * 0.35
        return _fin(score)

    def _score_potion(
        self, ctx: Any, action: dict, incoming: int, hp_ratio: float
    ) -> float:
        potion = _potion_for_action(ctx, action)
        text = ""
        if isinstance(potion, dict):
            text = " ".join(
                str(potion.get(key) or "")
                for key in ("renderedDesc", "description", "name", "id", "title")
            ).lower()
        score = 0.5
        hp = max(1, int(_num(getattr(ctx, "hp", 1), 1)))
        lethal_risk = incoming >= hp
        room = str(getattr(ctx, "room_type", "") or "").lower()

        if any(k in text for k in ("回复", "治疗", "heal", "regain")):
            score += 9.0 if hp_ratio < 0.55 else 1.0
        if any(k in text for k in ("格挡", "护甲", "block", "armor")):
            score += 8.0 if lethal_risk else (4.0 if incoming >= 8 else 0.5)
        if any(k in text for k in ("造成", "伤害", "damage", "deal")):
            score += 7.0 if (lethal_risk or hp_ratio < 0.4) else 2.0
        if any(k in text for k in ("力量", "strength", "敏捷", "dexterity")):
            score += 5.0 if _num(getattr(ctx, "turn", 0)) <= 2 else 1.0
        if any(
            k in text for k in ("虚弱", "weak", "易伤", "vulnerable", "中毒", "poison")
        ):
            score += 5.5 if lethal_risk else 4.0
        if any(k in text for k in ("抽", "draw")):
            score += 3.0
        if (
            "boss" in room
            or "elite" in room
            or "boss" in str(getattr(ctx, "encounter_id", "")).lower()
        ):
            score += 1.5
        return _fin(score)

    def _combat_summary(
        self, ctx: Any, action: dict, incoming: int, hp_ratio: float
    ) -> str:
        kind = _kind(action)
        tail = f"预计承伤 {incoming}，血量 {hp_ratio:.0%}"
        if kind == "play_card":
            card = card_for_action(ctx, action) or {}
            name = str(card.get("name") or card.get("id") or "卡牌")
            target = target_enemy_for_action(ctx, action)
            if isinstance(target, dict):
                tname = str(target.get("name") or target.get("id") or "目标")
                return f"出牌「{name}」→ {tname}，{tail}"
            return f"出牌「{name}」，{tail}"
        if kind == "use_potion":
            return f"使用药水保命/增益，{tail}"
        if kind == "end_turn":
            return f"结束回合，{tail}"
        return f"战斗动作 {kind}，{tail}"

    # -- 奖励与选牌 -------------------------------------------------------

    def _reward(self, observation: dict) -> Optional[AgentDecision]:
        ctx = extract_context(observation)
        actions = self._actions(observation)
        if not actions:
            return None
        takes = [a for a in actions if _kind(a) == "reward_take"]
        skips = [a for a in actions if _kind(a) == "reward_skip"]
        if not takes and not skips:
            return self._card_reward(observation)

        key = self._floor_key(ctx)
        gold = int(_num(getattr(ctx, "gold", 0), 0))
        open_slots = len(tuple(getattr(ctx, "open_potion_slots", ()) or ()))
        deck_size = len(tuple(getattr(ctx, "master_deck", ()) or ()))
        bloat = self._deck_bloat(ctx)
        skipped_here = key in self._skipped_card_rewards

        scored: List[Tuple[dict, float]] = []
        for action in takes:
            params = action.get("params") or {}
            try:
                reward_type = str(classify_reward_action(action) or "")
            except Exception:
                reward_type = ""
            label = (
                reward_type
                + " "
                + str(params.get("type") or params.get("rewardType") or "")
            ).lower()
            if "gold" in label or "金币" in label:
                value = 6.0
            elif "relic" in label or "遗物" in label:
                value = 10.0
            elif "potion" in label or "药水" in label:
                value = 5.0 if open_slots else -5.0
            elif "card" in label or "牌" in label:
                value = 8.0
                if skipped_here:
                    value = -30.0
                if deck_size >= 20 and bloat > 0:
                    value -= 1.5
            elif "emerald" in label or "key" in label or "钥匙" in label:
                value = 5.0
            else:
                value = 3.0
            scored.append((action, value))
        for action in skips:
            scored.append((action, 0.5))
        self._ensure_all(actions, scored, base=-2.0)

        return self._tally(scored, f"领取奖励：金币 {gold}，药水空位 {open_slots}")

    def _card_reward(self, observation: dict) -> Optional[AgentDecision]:
        ctx = extract_context(observation)
        actions = self._actions(observation)
        if not actions:
            return None
        takes = [a for a in actions if _kind(a) == "card_take"]
        alternatives = [a for a in actions if _kind(a) == "card_alternative"]
        if not takes and not alternatives:
            return self._reward(observation)

        key = self._floor_key(ctx)
        deck = tuple(getattr(ctx, "master_deck", ()) or ())
        deck_size = len(deck)
        profile = self._profile(deck)
        already_skipped = key in self._skipped_card_rewards

        seq = int(_num(observation.get("decisionSeq", 0), 0))
        jitter = 0.0
        try:
            rng = deterministic_rng(
                self._seed or str(observation.get("runId") or ""), seq, "card_reward"
            )
            jitter = (rng.random() - 0.5) * 0.01
        except Exception:
            jitter = 0.0

        scored: List[Tuple[dict, float]] = []
        best_value = -1.0e9
        for action in takes:
            card = card_for_action(ctx, action) or (action.get("params") or {})
            value = self._card_value(card, profile) + jitter
            if already_skipped:
                value = -50.0
            if value > best_value:
                best_value = value
            scored.append((action, value))

        if deck_size >= 16:
            skip_value = 6.5
        elif deck_size >= 12:
            skip_value = 4.2
        else:
            skip_value = -100.0
        if best_value >= 13.0:
            skip_value -= 4.0
        if already_skipped:
            skip_value = 120.0

        for action in alternatives:
            params = action.get("params") or {}
            text = " ".join(
                str(params.get(k) or "")
                for k in ("title", "name", "description", "renderedDesc", "id")
            ).lower()
            try:
                cls = str(classify_card_alternative(action) or "").lower()
            except Exception:
                cls = ""
            is_skip = "skip" in cls or "跳过" in text or "放弃" in text
            scored.append(
                (action, skip_value if is_skip else min(skip_value, best_value - 1.0))
            )
        self._ensure_all(actions, scored, base=-6.0)

        ordered = self._sorted_scored(scored)
        if not ordered:
            return None
        chosen = ordered[0][0]
        chosen_params = chosen.get("params") or {}
        chosen_text = " ".join(
            str(chosen_params.get(k) or "") for k in ("title", "name", "id")
        ).lower()
        try:
            chosen_cls = str(classify_card_alternative(chosen) or "").lower()
        except Exception:
            chosen_cls = ""
        if _kind(chosen) == "card_alternative" and (
            "skip" in chosen_cls or "跳过" in chosen_text
        ):
            self._skipped_card_rewards.add(key)

        summary = f"选牌：最佳价值 {best_value:.1f}，牌组 {deck_size} 张，" + (
            "跳过以保持精简" if skip_value >= best_value else "取牌补强"
        )
        return self._tally(scored, summary)

    def _card_value(self, card: Any, profile: Optional[dict] = None) -> float:
        """卡牌价值评估：按费用效率、效果类型与牌组短板打分。"""
        try:
            feats = parse_card_features(card)
        except Exception:
            return 0.0
        if getattr(feats, "is_curse_or_status", False):
            return -50.0
        if getattr(feats, "unplayable", False):
            return -35.0

        cost = _num(getattr(feats, "energy_cost", 0))
        damage = _num(getattr(feats, "total_damage", 0))
        if damage <= 0:
            damage = _num(getattr(feats, "damage", 0)) * max(
                1.0, _num(getattr(feats, "hits", 1), 1.0)
            )
        block = _num(getattr(feats, "block", 0))
        draw = _num(getattr(feats, "draw", 0))
        energy_gain = _num(getattr(feats, "energy_gain", 0))
        vulnerable = _num(getattr(feats, "apply_vulnerable", 0))
        weak = _num(getattr(feats, "apply_weak", 0))
        poison = _num(getattr(feats, "apply_poison", 0))
        strength = _num(getattr(feats, "gain_strength", 0))
        dexterity = _num(getattr(feats, "gain_dexterity", 0))
        is_aoe = bool(getattr(feats, "is_aoe", False))
        cost_eff = max(0.5, cost)

        value = 0.0
        value += min(damage, 24.0) / cost_eff * (1.35 if is_aoe else 1.0)
        value += min(block, 18.0) / cost_eff * 0.85
        value += draw * 2.0 + energy_gain * 3.2
        value += (
            vulnerable * 2.0
            + weak * 1.7
            + poison * 1.4
            + strength * 2.6
            + dexterity * 2.1
        )

        if cost == 0:
            value += 1.2
        if getattr(feats, "is_x_cost", False):
            value += 1.0
        if getattr(feats, "exhausts", False):
            value -= 0.4
        if getattr(feats, "ethereal", False):
            value -= 1.6
        if getattr(feats, "retains", False):
            value += 0.6
        if getattr(feats, "upgraded", False):
            value += 0.4

        rarity = str(getattr(feats, "rarity", "") or "").lower()
        if rarity == "rare":
            value += 2.6
        elif rarity == "uncommon":
            value += 1.0
        elif rarity == "basic":
            value -= 1.8
        elif rarity == "curse":
            value -= 30.0

        if profile:
            if is_aoe and profile["aoe"] < 1:
                value += 3.0
            if block > 0 and profile["block_cards"] < 5:
                value += 1.2
            if damage > 0 and profile["attacks"] < 8:
                value += 1.5
            if draw > 0 and profile["draw"] < 2:
                value += 1.5
        return _fin(value)

    def _profile(self, deck: Sequence) -> Optional[dict]:
        if not deck:
            return None
        attacks = 0
        block_cards = 0
        aoe = 0
        draw = 0
        for card in deck:
            try:
                feats = parse_card_features(card)
            except Exception:
                continue
            if (
                _num(getattr(feats, "total_damage", 0)) > 0
                or _num(getattr(feats, "damage", 0)) > 0
            ):
                attacks += 1
            if _num(getattr(feats, "block", 0)) > 0:
                block_cards += 1
            if getattr(feats, "is_aoe", False):
                aoe += 1
            if _num(getattr(feats, "draw", 0)) > 0:
                draw += 1
        return {
            "attacks": attacks,
            "block_cards": block_cards,
            "aoe": aoe,
            "draw": draw,
        }

    @staticmethod
    def _deck_bloat(ctx: Any) -> int:
        count = 0
        for card in getattr(ctx, "master_deck", ()) or ():
            if not isinstance(card, dict):
                continue
            ident = str(card.get("id") or card.get("name") or "").upper()
            if ident in _STRIKE_IDS or ident in _DEFEND_IDS:
                count += 1
        return count

    # -- 地图 -------------------------------------------------------------

    def _map(self, observation: dict) -> Optional[AgentDecision]:
        ctx = extract_context(observation)
        actions = [a for a in self._actions(observation) if _kind(a) == "map_go"]
        if not actions:
            return None

        hp_ratio = _ratio(getattr(ctx, "hp_ratio", 1.0))
        gold = int(_num(getattr(ctx, "gold", 0), 0))
        deck_size = len(tuple(getattr(ctx, "master_deck", ()) or ()))
        open_slots = len(tuple(getattr(ctx, "open_potion_slots", ()) or ()))

        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        weights = {
            "Monster": 0.7,
            "Elite": 1.0,
            "RestSite": 1.0,
            "Shop": 1.0,
            "Treasure": 1.4,
            "Unknown": 0.9,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        if hp_ratio >= 0.75 and deck_size >= 12:
            weights["Elite"] = 1.5
        elif hp_ratio >= 0.55:
            weights["Elite"] = 0.7
        else:
            weights["Elite"] = -1.6
        weights["RestSite"] = 1.5 if hp_ratio < 0.6 else 0.8
        weights["Shop"] = 1.2 if gold >= 120 else 0.4

        scored: List[Tuple[dict, float]] = []
        for action in actions:
            params = action.get("params") or {}
            node_type = str(params.get("type") or "")
            col = params.get("col")
            row = params.get("row")
            value = 0.0
            if graph is not None and isinstance(col, int) and isinstance(row, int):
                try:
                    value = _num(graph.best_path_score(col, row, weights), 0.0)
                except Exception:
                    value = 0.0
            value += self._node_tilt(node_type, hp_ratio, gold, open_slots)
            scored.append((action, value))
        self._ensure_all(actions, scored, base=0.0)

        ordered = self._sorted_scored(scored)
        if not ordered:
            return None
        best_type = str((ordered[0][0].get("params") or {}).get("type") or "?")
        summary = f"选路「{best_type}」：血量 {hp_ratio:.0%}，金币 {gold}，药水空位 {open_slots}"
        return self._tally(scored, summary)

    @staticmethod
    def _node_tilt(
        node_type: str, hp_ratio: float, gold: int, open_slots: int
    ) -> float:
        node = str(node_type or "")
        if node == "Elite":
            if hp_ratio >= 0.75:
                return 2.4
            if hp_ratio >= 0.5:
                return 0.8
            return -2.6
        if node == "RestSite":
            return 2.8 if hp_ratio < 0.55 else 1.0
        if node == "Shop":
            return 2.0 if gold >= 120 else (0.8 if gold >= 60 else 0.2)
        if node == "Treasure":
            return 2.4
        if node == "Unknown":
            return 1.2
        if node == "Monster":
            return 0.9 if hp_ratio > 0.5 else 0.3
        if node in ("Boss", "SecondBoss"):
            return 0.5
        return 0.5

    # -- 商店 -------------------------------------------------------------

    def _shop(self, observation: dict) -> Optional[AgentDecision]:
        ctx = extract_context(observation)
        actions = self._actions(observation)
        if not actions:
            return None

        gold = int(_num(getattr(ctx, "gold", 0), 0))
        open_slots = len(tuple(getattr(ctx, "open_potion_slots", ()) or ()))
        key = self._floor_key(ctx)
        log = self._shop_log.setdefault(key, set())

        if len(log) >= 5:
            scored = []
            for action in actions:
                kind = _kind(action)
                if kind == "shop_leave":
                    scored.append((action, 100.0))
                elif kind == "shop_buy":
                    scored.append((action, -30.0))
                else:
                    scored.append((action, -5.0))
            self._ensure_all(actions, scored, base=-5.0)
            return self._tally(scored, "本店已连续多次购买，直接离开避免空转")

        scored = []
        for action in actions:
            kind = _kind(action)
            if kind == "shop_leave":
                scored.append((action, 0.0))
                continue
            if kind != "shop_buy":
                continue
            params = action.get("params") or {}
            try:
                entry_type = str(classify_shop_action(action) or "")
            except Exception:
                entry_type = ""
            label = (entry_type + " " + str(params.get("entryType") or "")).lower()
            cost = int(_num(params.get("cost", 0), 0))
            handle = str(params.get("handle") or params.get("id") or "")
            if cost > gold or handle in log:
                scored.append((action, -50.0))
                continue
            if "removal" in label or "移除" in label or "删除" in label:
                value = 9.0 + min(3.0, self._deck_bloat(ctx) * 1.0)
            elif "relic" in label or "遗物" in label:
                value = 7.0
            elif "potion" in label or "药水" in label:
                value = 4.5 if open_slots else -2.0
            elif "card" in label or "牌" in label:
                value = self._card_value(params) * 0.55
            else:
                value = 1.0
            value -= cost / 60.0
            scored.append((action, value))
        self._ensure_all(actions, scored, base=-8.0)

        ordered = self._sorted_scored(scored)
        if not ordered:
            return None
        chosen = ordered[0][0]
        if _kind(chosen) == "shop_buy":
            params = chosen.get("params") or {}
            log.add(
                str(params.get("handle") or params.get("id") or f"buy:{_aid(chosen)}")
            )

        summary = f"商店：金币 {gold}，优先删牌/关键遗物，药水空位 {open_slots}"
        return self._tally(scored, summary)

    # -- 营地 -------------------------------------------------------------

    def _rest(self, observation: dict) -> Optional[AgentDecision]:
        ctx = extract_context(observation)
        actions = [a for a in self._actions(observation) if _kind(a) == "rest_choose"]
        if not actions:
            return None

        hp_ratio = _ratio(getattr(ctx, "hp_ratio", 1.0))
        max_hp = int(_num(getattr(ctx, "max_hp", 80), 80))
        hp = int(_num(getattr(ctx, "hp", max_hp), max_hp))
        appetite = self._upgrade_appetite(ctx)

        scored = []
        for action in actions:
            params = action.get("params") or {}
            text = " ".join(
                str(params.get(k) or "")
                for k in ("id", "title", "name", "description", "renderedDesc")
            ).lower()
            try:
                cls = str(classify_rest_action(action) or "").lower()
            except Exception:
                cls = ""
            text = text + " " + cls

            if any(
                k in text for k in ("休息", "回复", "治疗", "rest", "heal", "recover")
            ):
                value = 4.0 + (1.0 - hp_ratio) * 14.0
                if hp_ratio < 0.45:
                    value += 3.0
                if hp >= max_hp:
                    value = -6.0
            elif any(k in text for k in ("锻造", "升级", "smith", "upgrade", "强化")):
                value = 6.5 - (1.0 - hp_ratio) * 6.0 + appetite * 2.5
                if hp_ratio < 0.4:
                    value -= 4.0
            elif any(k in text for k in ("移除", "remove")):
                value = 7.0 + self._deck_bloat(ctx) * 1.5
            elif any(k in text for k in ("挖掘", "dig", "祈祷", "lift")):
                value = 4.0
            else:
                value = 1.5
            scored.append((action, value))
        self._ensure_all(actions, scored, base=0.0)

        summary = (
            f"营地：血量 {hp_ratio:.0%}（{hp}/{max_hp}），按生存优先决定休息或锻造"
        )
        return self._tally(scored, summary)

    def _upgrade_appetite(self, ctx: Any) -> float:
        pending = 0
        for card in getattr(ctx, "master_deck", ()) or ():
            try:
                feats = parse_card_features(card)
            except Exception:
                continue
            if getattr(feats, "upgraded", False):
                continue
            if getattr(feats, "is_curse_or_status", False):
                continue
            rarity = str(getattr(feats, "rarity", "") or "").lower()
            if rarity in ("uncommon", "rare"):
                pending += 1
        if pending >= 3:
            return 1.0
        if pending >= 1:
            return 0.5
        return 0.1

    # -- 事件 -------------------------------------------------------------

    def _event(self, observation: dict) -> Optional[AgentDecision]:
        ctx = extract_context(observation)
        actions = [a for a in self._actions(observation) if _kind(a) == "event_choose"]
        if not actions:
            return None

        hp_ratio = _ratio(getattr(ctx, "hp_ratio", 1.0))
        key = self._floor_key(ctx)
        tried = self._event_log.setdefault(key, set())

        scored = []
        for action in actions:
            params = action.get("params") or {}
            ident = str(
                params.get("id") or params.get("handle") or params.get("index") or ""
            )
            text = " ".join(
                str(params.get(k) or "")
                for k in ("title", "name", "description", "renderedDesc")
            )
            value = 0.0
            try:
                effect = parse_effect_text(text)
            except Exception:
                effect = None
            if effect is not None:
                value += _num(getattr(effect, "heal", 0)) * (
                    2.2 if hp_ratio < 0.6 else 0.8
                )
                value += _num(getattr(effect, "max_hp_gain", 0)) * 7.0
                value -= _num(getattr(effect, "max_hp_loss", 0)) * 6.0
                value -= _num(getattr(effect, "hp_loss", 0)) * (
                    7.0 if hp_ratio < 0.45 else 2.5
                )
                value += _num(getattr(effect, "gold_gain", 0)) * 0.6
                value -= _num(getattr(effect, "gold_loss", 0)) * 0.5
                value -= _num(getattr(effect, "curse_risk", 0)) * 9.0
                value += _num(getattr(effect, "remove_card", 0)) * 6.0
                value += _num(getattr(effect, "upgrade_card", 0)) * 5.0
                value += _num(getattr(effect, "transform_card", 0)) * 2.5
                value += _num(getattr(effect, "obtain_relic", 0)) * 9.0
                value += _num(getattr(effect, "obtain_potion", 0)) * 2.0
                value += _num(getattr(effect, "obtain_card", 0)) * 2.0
                value += _num(getattr(effect, "draw", 0)) * 0.5
                value += _num(getattr(effect, "energy_gain", 0)) * 1.5
                value += _num(getattr(effect, "block", 0)) * 0.3
            else:
                value += 1.0
            low = text.lower()
            if "诅咒" in low or "curse" in low:
                value -= 6.0
            if any(k in low for k in ("离开", "leave", "结束", "continue", "继续")):
                value -= 2.5
            if ident and ident in tried:
                value -= 40.0
            scored.append((action, value))
        self._ensure_all(actions, scored, base=-3.0)

        ordered = self._sorted_scored(scored)
        if not ordered:
            return None
        best_params = ordered[0][0].get("params") or {}
        tried.add(
            str(
                best_params.get("id")
                or best_params.get("handle")
                or best_params.get("index")
                or ""
            )
        )

        summary = f"事件抉择：血量 {hp_ratio:.0%}，优先换取遗物与删牌，避免高诅咒风险"
        return self._tally(scored, summary)

    # -- 宝箱 / 幕间 ------------------------------------------------------

    def _treasure(self, observation: dict) -> Optional[AgentDecision]:
        actions = self._actions(observation)
        if not actions:
            return None
        scored = []
        for action in actions:
            if _kind(action) == "treasure_open":
                scored.append((action, 10.0))
            else:
                scored.append((action, 0.0))
        self._ensure_all(actions, scored, base=0.0)
        return self._tally(scored, "开启宝箱，拿取全部宝物")

    def _act(self, observation: dict) -> Optional[AgentDecision]:
        ctx = extract_context(observation)
        actions = self._actions(observation)
        if not actions:
            return None
        scored = []
        for action in actions:
            if _kind(action) == "act_proceed":
                scored.append((action, 10.0))
            else:
                scored.append((action, 0.0))
        self._ensure_all(actions, scored, base=0.0)
        hp_ratio = _ratio(getattr(ctx, "hp_ratio", 1.0))
        return self._tally(
            scored, f"进入下一幕：当前血量 {hp_ratio:.0%}，先补状态再推进"
        )

    # -- 选择界面 ---------------------------------------------------------

    def _selection(
        self, observation: dict, scope: Optional[dict] = None
    ) -> Optional[AgentDecision]:
        if not isinstance(scope, dict) or not scope:
            scope = observation.get("selectionScope") or {}
        if not isinstance(scope, dict):
            scope = {}

        candidates = [c for c in (scope.get("candidates") or ()) if isinstance(c, dict)]
        min_count = int(_num(scope.get("min", 0), 0))
        max_count = int(_num(scope.get("max", 0), 0))
        allow_empty = bool(scope.get("allowEmpty"))
        cancelable = bool(scope.get("cancelable"))
        prompt = str(scope.get("prompt") or "")
        screen = str(scope.get("screen") or "")

        if not candidates:
            if allow_empty or cancelable:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=True,
                    summary="没有合适候选，放弃本次选择",
                )
            return None

        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:
            intent = ""

        mode = _selection_mode(intent, prompt)
        upgrade_choice = _is_upgrade_intent(intent, prompt)

        ranked_pairs: List[Tuple[int, float]] = []
        for candidate in candidates:
            index = candidate.get("index")
            if not isinstance(index, int):
                continue
            value = self._card_value(candidate)
            if upgrade_choice:
                value += _upgrade_bonus(candidate)
            ranked_pairs.append((index, _fin(value)))
        if not ranked_pairs:
            return None

        if mode == "high":
            ranked_pairs.sort(key=lambda item: (-item[1], item[0]))
        else:
            ranked_pairs.sort(key=lambda item: (item[1], item[0]))
        ranked = [index for index, _value in ranked_pairs]

        if max_count <= 0:
            max_count = min_count if min_count > 0 else 1
        if mode == "high":
            take = min(max_count, len(ranked))
        else:
            take = min(max(min_count, 1), len(ranked))
        if take <= 0:
            take = 1
        chosen = ranked[:take]

        if mode == "high":
            summary = (
                f"选择界面（{screen or '未知'}）：按卡牌价值从高到低取 {len(chosen)} 张"
            )
        else:
            summary = (
                f"选择界面（{screen or '未知'}）：优先剔除价值最低的 {len(chosen)} 张"
            )
        return make_selection_decision(
            scope,
            chosen,
            prefer_cancel=False,
            prefer_min=False,
            summary=summary,
        )

    # -- 兜底分发 ---------------------------------------------------------

    def _other(self, observation: dict) -> Optional[AgentDecision]:
        actions = self._actions(observation)
        if not actions:
            return None
        kinds = {_kind(a) for a in actions}
        if "play_card" in kinds or "end_turn" in kinds:
            return self._combat(observation)
        if "map_go" in kinds:
            return self._map(observation)
        if "card_take" in kinds or "card_alternative" in kinds:
            return self._card_reward(observation)
        if "reward_take" in kinds or "reward_skip" in kinds:
            return self._reward(observation)
        if "shop_buy" in kinds or "shop_leave" in kinds:
            return self._shop(observation)
        if "rest_choose" in kinds:
            return self._rest(observation)
        if "event_choose" in kinds:
            return self._event(observation)
        if "treasure_open" in kinds:
            return self._treasure(observation)
        if "act_proceed" in kinds:
            return self._act(observation)
        return self._safety(observation, "常规阶段无匹配可用动作，安全兜底")


ALGORITHMS = {
    "ironclad_a0_claude_sonnet_5_5": (
        lambda params: IroncladA0Bot(),
        {
            "display_name": "铁甲A0 · Claude-Sonnet-5.5",
            "family": "Ironclad-A0",
            "color": "#c084fc",
            "version": "1.0.1",
            "description": "铁甲战士 A0：燃烧之血续航、斩杀优先、精确挡伤、卡组精简与血量感知选路。",
        },
    ),
}
