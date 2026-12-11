"""故障（Defect）A0 · DeepSeek-Flash

以充能 / 激发节奏、集中叠层与球槽经济为核心的价值型机器人。
战斗内：先算承伤与斩杀，再按伤害、格挡、集中、充能价值排序。
战斗外：遗物 > 删牌 > 关键卡 > 金币；路线兼顾休息点与精英收益。
所有动作决策均通过 ``choose_action`` 返回至多三个按分数降序的候选。
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    GameContext,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_shop_action,
    effective_hp,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)

_EPS = 1e-6
_BAD = -1.0e6


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------


def _num(value: Any, default: float = 0.0) -> float:
    """把任意值安全地转成有限浮点数。"""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(out):
        return default
    return out


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _aid(action: Any) -> int:
    if isinstance(action, dict):
        return _int(action.get("actionId"), 1 << 30)
    return 1 << 30


def _blob(*parts: Any) -> str:
    """把若干字段拼成用于关键词匹配的小写字符串。"""
    chunks: List[str] = []
    for part in parts:
        if isinstance(part, dict):
            for key in ("id", "name", "title", "description", "renderedDesc", "type"):
                raw = part.get(key)
                if raw:
                    chunks.append(str(raw))
        elif part:
            chunks.append(str(part))
    return " ".join(chunks).lower()


# ---------------------------------------------------------------------------
# 机器人
# ---------------------------------------------------------------------------


class DefectA0FlashBot(BaseArenaBot):
    """故障 A0：球槽经济驱动的价值型决策机器人。"""

    CHARACTER = "DEFECT"
    ASCENSION = 0
    MAX_CANDIDATES = 3

    _KIND_PRIORITY: Dict[str, float] = {
        "act_proceed": 90.0,
        "treasure_open": 80.0,
        "map_go": 60.0,
        "rest_choose": 55.0,
        "event_choose": 50.0,
        "reward_take": 45.0,
        "card_take": 44.0,
        "shop_leave": 40.0,
        "end_turn": 30.0,
        "play_card": 26.0,
        "reward_skip": 20.0,
        "card_alternative": 6.0,
        "use_potion": 4.0,
        "drop_potion": 1.0,
    }

    # -- 生命周期 ---------------------------------------------------------

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._skipped_rewards: set = set()
        self._screen_sig: Any = None
        self._screen_repeats: int = 0

    def on_run_start(self, seed: str) -> None:
        self._skipped_rewards = set()
        self._screen_sig = None
        self._screen_repeats = 0

    def _decide(self, observation: dict):
        try:
            decision = super()._decide(observation)
            if decision is None:
                return safe_fallback_decision(observation, "无决策产出，安全兜底")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "决策异常，安全兜底")

    # -- 排序与出决策 -----------------------------------------------------

    def _rank(self, actions: Iterable[Any], scorer) -> List[Tuple[float, dict]]:
        ranked: List[Tuple[float, dict]] = []
        for action in actions or ():
            if not isinstance(action, dict):
                continue
            try:
                score = _num(scorer(action), _BAD)
            except Exception:
                score = _BAD
            ranked.append((score, action))
        ranked.sort(key=lambda item: (-item[0], _aid(item[1])))
        return ranked

    def _build(
        self, ranked: List[Tuple[float, dict]], summary: str, thinking: str = ""
    ):
        if not ranked:
            return None
        top = ranked[: self.MAX_CANDIDATES]
        best = top[0][1]
        scored = [(action, round(_num(score, _BAD), 3)) for score, action in top]
        return choose_action(best, summary=summary, thinking=thinking, scored=scored)

    def _choose(self, actions: Iterable[Any], scorer, summary: str, thinking: str = ""):
        return self._build(self._rank(actions, scorer), summary, thinking)

    # -- 观察读取 ---------------------------------------------------------

    @staticmethod
    def _living_enemies(observation: dict) -> List[dict]:
        out: List[dict] = []
        for enemy in observation.get("enemies") or ():
            if not isinstance(enemy, dict):
                continue
            if enemy.get("dead") or enemy.get("isDead"):
                continue
            if enemy.get("hittable") is False:
                continue
            if _num(enemy.get("hp"), 1.0) <= 0.0:
                continue
            out.append(enemy)
        return out

    @staticmethod
    def _has_power(powers: Any, *needles: str) -> bool:
        if not powers:
            return False
        for power in powers:
            if isinstance(power, dict):
                text = " ".join(
                    str(power.get(key) or "")
                    for key in ("id", "name", "powerId", "type", "description")
                )
            else:
                text = str(power)
            low = text.lower()
            for needle in needles:
                if needle.lower() in low:
                    return True
        return False

    @staticmethod
    def _deck_stats(ctx: GameContext) -> Dict[str, int]:
        stats = {
            "attacks": 0,
            "skills": 0,
            "powers": 0,
            "curses": 0,
            "size": 0,
            "upgraded": 0,
        }
        deck = ctx.master_deck or ()
        stats["size"] = len(deck)
        for card in deck:
            if not isinstance(card, dict):
                continue
            ctype = str(card.get("type") or card.get("cardType") or "").lower()
            if "attack" in ctype:
                stats["attacks"] += 1
            elif "skill" in ctype:
                stats["skills"] += 1
            elif "power" in ctype:
                stats["powers"] += 1
            if "curse" in ctype or "status" in ctype:
                stats["curses"] += 1
            if card.get("upgrade") or card.get("upgraded"):
                stats["upgraded"] += 1
        return stats

    @staticmethod
    def _legal_actions(observation: dict) -> List[dict]:
        return [
            action
            for action in (observation.get("legalActions") or ())
            if isinstance(action, dict)
        ]

    # -- 战斗 -------------------------------------------------------------

    def decide_combat(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "战斗无合法行动")

            player = observation.get("player") or {}
            enemies = self._living_enemies(observation)
            incoming = _num(total_incoming_damage(enemies))
            unblocked = _num(unblocked_damage(player, enemies))
            energy = _num(ctx.energy)

            def scorer(action: dict) -> float:
                kind = str(action.get("kind") or "")
                if kind == "play_card":
                    return self._score_play(
                        ctx, action, enemies, incoming, unblocked, energy
                    )
                if kind == "use_potion":
                    return self._score_potion(ctx, action, enemies, incoming, unblocked)
                if kind == "drop_potion":
                    return -25.0
                if kind == "end_turn":
                    base = 2.0
                    if not enemies:
                        base += 40.0
                    if energy <= _EPS:
                        base += 3.0
                    return base
                return 0.5

            summary = self._combat_summary(ctx, enemies, incoming)
            decision = self._choose(actions, scorer, summary)
            if decision is None:
                return safe_fallback_decision(observation, "战斗决策兜底")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "战斗决策异常兜底")

    @staticmethod
    def _combat_summary(ctx: GameContext, enemies: List[dict], incoming: float) -> str:
        if not enemies:
            return "战场已清空：结束回合收尾"
        turn = _int(ctx.turn, 1)
        block = _int(ctx.block)
        return (
            f"第{turn}回合：承伤约{int(round(incoming))}，"
            f"当前格挡{block}，按输出与生存收益排序"
        )

    def _score_play(
        self,
        ctx: GameContext,
        action: dict,
        enemies: List[dict],
        incoming: float,
        unblocked: float,
        energy: float,
    ) -> float:
        card = card_for_action(ctx, action)
        if not isinstance(card, dict) or not card:
            return _BAD
        try:
            feats = parse_card_features(card)
        except Exception:
            return 1.0

        if getattr(feats, "unplayable", False) or getattr(
            feats, "is_curse_or_status", False
        ):
            return -500.0

        cost = _num(getattr(feats, "energy_cost", 0.0))
        is_x = bool(getattr(feats, "is_x_cost", False))
        if is_x or cost < 0.0:
            cost = energy
        if cost > energy + _EPS:
            return _BAD

        star_cost = _num(getattr(feats, "star_cost", 0.0))
        if star_cost > _num(ctx.stars) + _EPS:
            return _BAD

        score = 6.0 - 1.2 * cost
        if is_x and energy < 2.0:
            score -= 14.0

        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        damage = _num(getattr(feats, "total_damage", 0.0))
        if damage <= 0.0:
            hits = max(1.0, _num(getattr(feats, "hits", 1.0), 1.0))
            damage = _num(getattr(feats, "damage", 0.0)) * hits

        is_aoe = bool(getattr(feats, "is_aoe", False))
        effective = damage * len(enemies) if (is_aoe and enemies) else damage

        if target is not None and effective > 0.0:
            if self._has_power(target.get("powers"), "Vulnerable", "易伤"):
                effective *= 1.5
            if self._has_power(target.get("powers"), "Weak", "虚弱"):
                effective += 1.0

        score += effective * 1.0

        if target is not None and damage > 0.0:
            try:
                if feats.can_kill(target):
                    score += 28.0
            except Exception:
                pass
            if len(enemies) > 1:
                try:
                    remaining = _num(effective_hp(target), 999.0)
                except Exception:
                    remaining = 999.0
                if remaining <= effective:
                    score += 9.0

        block = _num(getattr(feats, "block", 0.0))
        if block > 0.0:
            need = max(0.0, incoming - _num(ctx.block))
            score += min(block, need) * 1.25 + max(0.0, block - need) * 0.18

        score += _num(getattr(feats, "draw", 0.0)) * 5.0
        score += _num(getattr(feats, "energy_gain", 0.0)) * 11.0
        score += _num(getattr(feats, "star_gain", 0.0)) * 0.5
        score += _num(getattr(feats, "apply_vulnerable", 0.0)) * 8.0
        score += _num(getattr(feats, "apply_weak", 0.0)) * (
            9.0 if incoming > 0.0 else 4.0
        )
        score += _num(getattr(feats, "apply_poison", 0.0)) * 0.8
        score += _num(getattr(feats, "gain_strength", 0.0)) * 9.0
        score += _num(getattr(feats, "gain_dexterity", 0.0)) * 7.0
        score += _num(getattr(feats, "gain_focus", 0.0)) * 16.0
        score += _num(getattr(feats, "heal", 0.0)) * 1.5

        if getattr(feats, "exhausts", False):
            score -= 2.0
        if getattr(feats, "ethereal", False):
            score -= 3.0

        score += self._orb_bonus(card, ctx, incoming, unblocked)
        return score

    @staticmethod
    def _orb_bonus(
        card: dict, ctx: GameContext, incoming: float, unblocked: float
    ) -> float:
        low = _blob(card)
        orb_count = len(ctx.orbs or ())
        bonus = 0.0
        channels = ("充能" in low) or ("channel" in low)
        if channels:
            bonus += 5.0
            if orb_count >= 3:
                bonus -= 2.0
            if ("闪电" in low) or ("lightning" in low):
                bonus += 2.0
            if ("冰霜" in low) or ("frost" in low):
                bonus += 6.0 if (unblocked > 0.0 or incoming > _num(ctx.block)) else 1.0
            if ("黑暗" in low) or ("dark" in low):
                bonus += 4.0
            if ("等离子" in low) or ("plasma" in low):
                bonus += 7.0
        if ("激发" in low) or ("evoke" in low):
            bonus += 7.0 if orb_count > 0 else -6.0
        if ("集中" in low) or ("focus" in low):
            bonus += 6.0
        if ("球槽" in low) or ("orb slot" in low):
            bonus += 6.0
        return bonus

    @staticmethod
    def _potion_of(ctx: GameContext, action: dict) -> Optional[dict]:
        params = action.get("params") or {}
        potions = ctx.potions or ()
        slot = params.get("slot", params.get("slotIndex", params.get("index")))
        if isinstance(slot, int) and 0 <= slot < len(potions):
            entry = potions[slot]
            if isinstance(entry, dict) and not entry.get("empty"):
                return entry
        pid = params.get("potionId") or params.get("id")
        if pid:
            for entry in potions:
                if isinstance(entry, dict) and entry.get("id") == pid:
                    return entry
        return None

    def _score_potion(
        self,
        ctx: GameContext,
        action: dict,
        enemies: List[dict],
        incoming: float,
        unblocked: float,
    ) -> float:
        potion = self._potion_of(ctx, action)
        if potion is None:
            return 1.0
        desc = _blob(potion)
        try:
            effect = parse_effect_text(desc)
        except Exception:
            return 1.0

        score = -6.0
        damage = _num(getattr(effect, "damage", 0.0))
        if damage > 0.0:
            score += damage * 0.9
            if enemies:
                lowest = min(_num(e.get("hp"), 999.0) for e in enemies)
                if damage >= lowest:
                    score += 12.0
        block = _num(getattr(effect, "block", 0.0))
        if block > 0.0 and unblocked > 0.0:
            score += min(block, unblocked) * 1.1
        heal = _num(getattr(effect, "heal", 0.0))
        if heal > 0.0:
            score += heal * (1.4 if _num(ctx.hp_ratio, 1.0) < 0.5 else 0.2)
        score += _num(getattr(effect, "energy_gain", 0.0)) * 6.0
        score += _num(getattr(effect, "draw", 0.0)) * 4.0
        return score

    # -- 卡牌奖励 ---------------------------------------------------------

    def _reward_key(self, ctx: GameContext) -> Tuple[int, int]:
        return (_int(ctx.act_index), _int(ctx.total_floor))

    def _is_skip_intent(self, action: dict) -> bool:
        kind = str(action.get("kind") or "")
        if kind == "reward_skip":
            return True
        if kind != "card_alternative":
            return False
        try:
            intent = str(classify_card_alternative(action) or "").lower()
        except Exception:
            intent = ""
        text = _blob(action.get("params"))
        return ("skip" in intent) or ("skip" in text) or ("跳过" in text)

    def decide_card_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "无卡牌奖励选项")

            key = self._reward_key(ctx)
            skipped = key in self._skipped_rewards
            stats = self._deck_stats(ctx)

            def scorer(action: dict) -> float:
                kind = str(action.get("kind") or "")
                if kind == "card_take":
                    card = card_for_action(ctx, action)
                    if not isinstance(card, dict):
                        card = action.get("params") or {}
                    return self._card_value(card, ctx, stats)
                if kind == "card_alternative":
                    if self._is_skip_intent(action):
                        return _BAD if skipped else self._skip_card_score(ctx)
                    return -1.0
                if kind == "reward_skip":
                    return _BAD if skipped else self._skip_card_score(ctx)
                return 0.0

            ranked = self._rank(actions, scorer)
            if not ranked:
                return safe_fallback_decision(observation, "卡牌奖励兜底")

            chosen = ranked[0][1]
            if self._is_skip_intent(chosen):
                self._skipped_rewards.add(key)

            summary = (
                f"第{_int(ctx.total_floor)}层卡牌奖励：按牌组缺口、充能与集中价值取牌"
            )
            decision = self._build(ranked, summary)
            if decision is None:
                return safe_fallback_decision(observation, "卡牌奖励兜底")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "卡牌奖励异常兜底")

    @staticmethod
    def _skip_card_score(ctx: GameContext) -> float:
        size = len(ctx.master_deck or ())
        return 8.0 + 0.35 * max(0, size - 18)

    def _card_value(
        self,
        card: Any,
        ctx: GameContext,
        stats: Optional[Dict[str, int]] = None,
    ) -> float:
        if not isinstance(card, dict):
            return 0.0
        stats = stats if stats is not None else self._deck_stats(ctx)
        try:
            feats = parse_card_features(card)
        except Exception:
            feats = None

        low = _blob(card)

        if feats is not None and (
            getattr(feats, "is_curse_or_status", False)
            or getattr(feats, "unplayable", False)
        ):
            return -30.0

        value = 6.0
        if feats is not None:
            total = _num(getattr(feats, "total_damage", 0.0))
            if total <= 0.0:
                hits = max(1.0, _num(getattr(feats, "hits", 1.0), 1.0))
                total = _num(getattr(feats, "damage", 0.0)) * hits
            value += total * 0.75
            if getattr(feats, "is_aoe", False):
                value += 6.0
            value += _num(getattr(feats, "block", 0.0)) * 0.75
            value += _num(getattr(feats, "draw", 0.0)) * 4.5
            value += _num(getattr(feats, "energy_gain", 0.0)) * 9.0
            value += _num(getattr(feats, "gain_focus", 0.0)) * 14.0
            value += _num(getattr(feats, "gain_strength", 0.0)) * 7.0
            value += _num(getattr(feats, "gain_dexterity", 0.0)) * 6.0
            value += _num(getattr(feats, "apply_vulnerable", 0.0)) * 5.0
            value += _num(getattr(feats, "apply_weak", 0.0)) * 4.5
            value += _num(getattr(feats, "apply_poison", 0.0)) * 0.8
            value += _num(getattr(feats, "heal", 0.0)) * 0.8

            cost = _num(getattr(feats, "energy_cost", 0.0))
            if cost > 1.0:
                value -= 1.4 * (cost - 1.0)
            if getattr(feats, "exhausts", False):
                value -= 2.5
            if getattr(feats, "ethereal", False):
                value -= 2.0
            if getattr(feats, "retains", False):
                value += 1.0
            if getattr(feats, "innate", False):
                value += 1.5
            if getattr(feats, "upgraded", False):
                value -= 1.0

            ctype = str(getattr(feats, "card_type", "") or "").lower()
            if "attack" in ctype and stats.get("attacks", 0) < 4:
                value += 4.0
            if "skill" in ctype and stats.get("skills", 0) < 4:
                value += 3.0

        rarity = str(card.get("rarity") or "").lower()
        if "rare" in rarity:
            value += 5.0
        elif "uncommon" in rarity:
            value += 2.5

        value += self._keyword_value(low)
        return value

    @staticmethod
    def _keyword_value(low: str) -> float:
        value = 0.0
        if "充能" in low or "channel" in low:
            value += 4.5
        if "激发" in low or "evoke" in low:
            value += 3.0
        if "闪电" in low or "lightning" in low:
            value += 2.0
        if "冰霜" in low or "frost" in low:
            value += 2.5
        if "黑暗" in low or "dark" in low:
            value += 2.0
        if "等离子" in low or "plasma" in low:
            value += 4.0
        if "集中" in low or "focus" in low:
            value += 7.0
        if "球槽" in low or "orb slot" in low:
            value += 5.0
        if "抽牌" in low or "draw" in low:
            value += 1.5
        return value

    # -- 普通奖励 ---------------------------------------------------------

    def decide_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "无奖励可选")

            key = self._reward_key(ctx)
            skipped = key in self._skipped_rewards
            open_slots = len(ctx.open_potion_slots or ())
            stats = self._deck_stats(ctx)

            def scorer(action: dict) -> float:
                kind = str(action.get("kind") or "")
                params = action.get("params") or {}
                if kind == "reward_skip":
                    return 0.5
                if kind == "card_take":
                    card = card_for_action(ctx, action)
                    if not isinstance(card, dict):
                        card = params
                    return self._card_value(card, ctx, stats)
                if kind == "card_alternative":
                    return _BAD if skipped else self._skip_card_score(ctx)
                if kind != "reward_take":
                    return 0.0

                rtype = str(
                    params.get("type") or params.get("rewardType") or ""
                ).lower()
                if "card" in rtype:
                    return _BAD if skipped else 30.0
                if "relic" in rtype:
                    return 45.0
                if "gold" in rtype:
                    return 26.0 + min(10.0, _num(params.get("gold")) * 0.2)
                if "potion" in rtype:
                    return 22.0 if open_slots > 0 else 2.0
                if "key" in rtype:
                    return 20.0
                return 15.0

            summary = "奖励取舍：遗物优先，其次金币与可用药剂"
            decision = self._choose(actions, scorer, summary)
            if decision is None:
                return safe_fallback_decision(observation, "奖励决策兜底")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "奖励决策异常兜底")

    # -- 地图 -------------------------------------------------------------

    @staticmethod
    def _map_weights(ctx: GameContext) -> Dict[str, float]:
        hp = _num(ctx.hp_ratio, 1.0)
        size = len(ctx.master_deck or ())
        gold = _num(ctx.gold)
        return {
            "Monster": 1.1 if size < 15 else 0.85,
            "Elite": 1.35 if (hp > 0.75 and size >= 12) else 0.35,
            "RestSite": 1.7 if hp < 0.55 else 0.9,
            "Shop": 1.4 if gold >= 180 else 0.6,
            "Treasure": 1.45,
            "Unknown": 1.0,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }

    def decide_map(self, observation: dict):
        try:
            ctx = extract_context(observation)
            all_actions = self._legal_actions(observation)
            if not all_actions:
                return safe_fallback_decision(observation, "地图无合法行动")

            actions = [
                action
                for action in all_actions
                if str(action.get("kind") or "") == "map_go"
            ] or all_actions

            weights = self._map_weights(ctx)
            graph = None
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None

            def scorer(action: dict) -> float:
                params = action.get("params") or {}
                node_type = str(params.get("type") or "")
                base = weights.get(node_type, 1.0) * 10.0
                col = params.get("col")
                row = params.get("row")
                path = 0.0
                if graph is not None and isinstance(col, int) and isinstance(row, int):
                    try:
                        path = _num(graph.best_path_score(col, row, weights)) * 1.5
                    except Exception:
                        path = 0.0
                return base + path

            summary = "路线规划：平衡休息点恢复、精英与宝箱收益"
            decision = self._choose(actions, scorer, summary)
            if decision is None:
                return safe_fallback_decision(observation, "地图决策兜底")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "地图决策异常兜底")

    # -- 防重复追踪 -------------------------------------------------------

    def _track_screen(self, observation: dict, phase: str) -> int:
        handles: List[str] = []
        for action in observation.get("legalActions") or ():
            if isinstance(action, dict):
                handles.append(str(action.get("handle") or action.get("actionId")))
        sig = (
            phase,
            observation.get("actIndex"),
            observation.get("totalFloor"),
            str(observation.get("encounterId")),
            tuple(sorted(handles)),
        )
        if sig == self._screen_sig:
            self._screen_repeats += 1
        else:
            self._screen_sig = sig
            self._screen_repeats = 0
        return self._screen_repeats

    # -- 商店 -------------------------------------------------------------

    def decide_shop(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "商店无合法行动")

            repeats = self._track_screen(observation, "shop")
            force_leave = repeats >= 2
            gold = _num(ctx.gold)
            stats = self._deck_stats(ctx)
            open_slots = len(ctx.open_potion_slots or ())

            def is_leave_action(action: dict) -> bool:
                if str(action.get("kind") or "") == "shop_leave":
                    return True
                try:
                    return str(classify_shop_action(action) or "").lower() == "leave"
                except Exception:
                    return False

            def scorer(action: dict) -> float:
                if is_leave_action(action):
                    return 14.0 if force_leave else 6.0
                if str(action.get("kind") or "") != "shop_buy":
                    return 0.0
                if force_leave:
                    return _BAD

                params = action.get("params") or {}
                entry = str(params.get("entryType") or "").lower()
                cost = _num(params.get("cost"))
                if cost > gold + _EPS:
                    return _BAD

                if "removal" in entry:
                    if stats.get("curses", 0) > 0:
                        base = 34.0
                    else:
                        base = 15.0 + max(0, stats.get("size", 0) - 16) * 1.2
                elif entry == "relic":
                    base = 30.0
                elif entry == "card":
                    card = card_for_action(ctx, action)
                    if not isinstance(card, dict):
                        card = params
                    base = self._card_value(card, ctx, stats) * 0.72
                elif entry == "potion":
                    base = 10.0 if open_slots > 0 else 1.0
                else:
                    base = 8.0

                if gold - cost < 60.0:
                    base -= 6.0
                base -= cost * 0.06
                return base

            summary = "商店消费：删牌与关键遗物优先，避免透支金币"
            decision = self._choose(actions, scorer, summary)
            if decision is None:
                return safe_fallback_decision(observation, "商店决策兜底")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "商店决策异常兜底")

    # -- 休息处 -----------------------------------------------------------

    def decide_rest(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "休息处无合法行动")

            hp = _num(ctx.hp_ratio, 1.0)
            stats = self._deck_stats(ctx)
            upgradable = max(0, stats.get("size", 0) - stats.get("upgraded", 0))

            def scorer(action: dict) -> float:
                params = action.get("params") or {}
                try:
                    cls = str(classify_rest_action(action) or "").lower()
                except Exception:
                    cls = ""
                text = _blob(params) + " " + cls

                if any(
                    key in text for key in ("smith", "锻造", "upgrade", "升级", "强化")
                ):
                    if upgradable <= 0:
                        return 4.0
                    return 58.0 if hp > 0.55 else 20.0
                if any(key in text for key in ("rest", "休息", "heal", "回复", "治疗")):
                    return (1.0 - hp) * 120.0 + 4.0
                if any(key in text for key in ("lift", "举起", "strength")):
                    return 30.0
                if any(key in text for key in ("dig", "挖掘", "relic", "遗物")):
                    return 34.0
                if any(key in text for key in ("recall", "回忆", "key", "钥匙")):
                    return 28.0
                return 12.0

            summary = "休息处：血量健康则升级核心牌，否则优先回复生命"
            decision = self._choose(actions, scorer, summary)
            if decision is None:
                return safe_fallback_decision(observation, "休息处决策兜底")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "休息处决策异常兜底")

    # -- 事件 -------------------------------------------------------------

    def decide_event(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "事件无合法行动")

            repeats = self._track_screen(observation, "event")
            force_proceed = repeats >= 2
            hp = _num(ctx.hp_ratio, 1.0)
            max_hp = max(1.0, _num(ctx.max_hp, 70.0))

            def scorer(action: dict) -> float:
                params = action.get("params") or {}
                text = _blob(params)
                is_leave = any(
                    key in text
                    for key in (
                        "leave",
                        "离开",
                        "proceed",
                        "继续",
                        "ignore",
                        "放弃",
                    )
                )
                if force_proceed:
                    return 1000.0 if is_leave else -1000.0

                score = 0.0
                try:
                    effect = parse_effect_text(text)
                except Exception:
                    effect = None
                if effect is not None:
                    score += _num(getattr(effect, "obtain_relic", 0.0)) * 40.0
                    score += _num(getattr(effect, "max_hp_gain", 0.0)) * 8.0
                    score += _num(getattr(effect, "heal", 0.0)) * 1.2
                    score += _num(getattr(effect, "gold_gain", 0.0)) * 0.45
                    score += _num(getattr(effect, "energy_gain", 0.0)) * 5.0
                    score += _num(getattr(effect, "remove_card", 0.0)) * 20.0
                    score += _num(getattr(effect, "upgrade_card", 0.0)) * 14.0
                    score += _num(getattr(effect, "transform_card", 0.0)) * 8.0
                    score += _num(getattr(effect, "obtain_card", 0.0)) * 6.0
                    score += _num(getattr(effect, "obtain_potion", 0.0)) * 8.0
                    risk = 1.8 if hp < 0.5 else 1.0
                    score -= (
                        _num(getattr(effect, "hp_loss", 0.0)) * (60.0 / max_hp) * risk
                    )
                    score -= _num(getattr(effect, "max_hp_loss", 0.0)) * 9.0
                    score -= _num(getattr(effect, "gold_loss", 0.0)) * 0.25
                    score -= _num(getattr(effect, "curse_risk", 0.0)) * 40.0

                if "诅咒" in text or "curse" in text:
                    score -= 30.0
                if is_leave:
                    score += 6.0
                if hp < 0.35 and any(
                    key in text for key in ("失去生命", "生命", "hp", "damage", "伤害")
                ):
                    score -= 25.0
                return score

            summary = "事件抉择：优先增益与删牌，低血时规避生命代价"
            decision = self._choose(actions, scorer, summary)
            if decision is None:
                return safe_fallback_decision(observation, "事件决策兜底")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "事件决策异常兜底")

    # -- 宝箱与幕间 -------------------------------------------------------

    def decide_treasure(self, observation: dict):
        try:
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "宝箱无合法行动")

            def scorer(action: dict) -> float:
                return (
                    100.0 if str(action.get("kind") or "") == "treasure_open" else 5.0
                )

            decision = self._choose(actions, scorer, "开启宝箱，获取遗物资源")
            if decision is None:
                return safe_fallback_decision(observation, "宝箱决策兜底")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "宝箱决策异常兜底")

    def decide_act(self, observation: dict):
        try:
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "幕间无合法行动")

            def scorer(action: dict) -> float:
                return 100.0 if str(action.get("kind") or "") == "act_proceed" else 5.0

            decision = self._choose(actions, scorer, "推进到下一幕，继续本轮流程")
            if decision is None:
                return safe_fallback_decision(observation, "幕间决策兜底")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "幕间决策异常兜底")

    # -- 通用兜底 ---------------------------------------------------------

    def decide_other(self, observation: dict):
        try:
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "无合法行动")

            kinds = {str(action.get("kind") or "") for action in actions}
            if "play_card" in kinds or "end_turn" in kinds:
                return self.decide_combat(observation)
            if "map_go" in kinds:
                return self.decide_map(observation)
            if "shop_buy" in kinds or "shop_leave" in kinds:
                return self.decide_shop(observation)
            if "rest_choose" in kinds:
                return self.decide_rest(observation)
            if "event_choose" in kinds:
                return self.decide_event(observation)
            if "treasure_open" in kinds:
                return self.decide_treasure(observation)
            if "act_proceed" in kinds:
                return self.decide_act(observation)

            def scorer(action: dict) -> float:
                return self._KIND_PRIORITY.get(str(action.get("kind") or ""), 5.0)

            decision = self._choose(actions, scorer, "常规推进：选择可推进流程的行动")
            if decision is None:
                return safe_fallback_decision(observation, "通用决策兜底")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "通用决策异常兜底")

    # -- 选择界面 ---------------------------------------------------------

    @staticmethod
    def _selection_intent(scope: dict) -> str:
        prompt = _blob(
            {
                "title": scope.get("prompt"),
                "description": scope.get("screen"),
                "name": scope.get("selectionId"),
            }
        )
        if any(key in prompt for key in ("弃置", "丢弃", "discard")):
            return "discard"
        if any(key in prompt for key in ("消耗", "耗尽", "exhaust")):
            return "exhaust"
        if any(key in prompt for key in ("移除", "删除", "remove")):
            return "remove"
        if any(key in prompt for key in ("升级", "强化", "upgrade")):
            return "upgrade"
        if any(key in prompt for key in ("转化", "transform")):
            return "transform"
        if any(key in prompt for key in ("复制", "duplicate", "copy")):
            return "copy"
        if any(key in prompt for key in ("加入", "获得", "选择", "add", "choose")):
            return "add"
        if any(key in prompt for key in ("保留", "retain")):
            return "retain"
        return "neutral"

    def _candidate_score(self, candidate: dict, ctx: GameContext, intent: str) -> float:
        value = self._card_value(candidate, ctx)
        low = _blob(candidate)
        if intent in ("discard", "exhaust", "remove", "transform"):
            score = -value
            if "诅咒" in low or "curse" in low:
                score += 60.0
            if intent == "transform":
                score += 2.0
            return score
        if intent == "upgrade":
            if candidate.get("upgrade") or candidate.get("upgraded"):
                return value - 60.0
            return value + 5.0
        if intent == "copy":
            return value + 4.0
        if intent == "add":
            return value + 2.0
        if intent == "retain":
            return value
        return value

    def decide_selection(self, observation: dict, scope: Optional[dict] = None):
        try:
            scope = scope or observation.get("selectionScope") or {}
            if not isinstance(scope, dict):
                scope = {}
            candidates = [
                candidate
                for candidate in (scope.get("candidates") or ())
                if isinstance(candidate, dict)
                and isinstance(candidate.get("index"), int)
            ]
            if not candidates:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=True,
                    summary="无候选：按提示取消选择",
                )

            ctx = extract_context(observation)
            intent = self._selection_intent(scope)
            scored: List[Tuple[float, int]] = []
            for candidate in candidates:
                try:
                    value = self._candidate_score(candidate, ctx, intent)
                except Exception:
                    value = _BAD
                scored.append((_num(value, _BAD), _int(candidate.get("index"))))
            scored.sort(key=lambda item: (-item[0], item[1]))
            indices = [index for _, index in scored]

            cancelable = bool(scope.get("cancelable"))
            allow_empty = bool(scope.get("allowEmpty"))
            prefer_cancel = bool(cancelable and allow_empty and scored[0][0] < 0.0)
            prefer_min = intent in ("discard", "exhaust", "remove")

            summary = self._selection_summary(intent, len(candidates))
            return make_selection_decision(
                scope,
                indices,
                prefer_cancel=prefer_cancel,
                prefer_min=prefer_min,
                summary=summary,
            )
        except Exception:
            return safe_fallback_decision(observation, "选择界面异常兜底")

    @staticmethod
    def _selection_summary(intent: str, count: int) -> str:
        mapping = {
            "discard": "选择界面：优先弃置低价值与诅咒牌",
            "exhaust": "选择界面：优先消耗低价值牌",
            "remove": "选择界面：优先移除诅咒与低效牌",
            "upgrade": "选择界面：优先升级核心输出牌",
            "transform": "选择界面：优先转化诅咒牌",
            "copy": "选择界面：优先复制高价值牌",
            "add": "选择界面：按牌组缺口补强",
            "retain": "选择界面：保留核心牌",
            "neutral": "选择界面：按综合价值排序",
        }
        return f"{mapping.get(intent, '选择界面：按综合价值排序')}（候选{count}张）"


ALGORITHMS = {
    "defect_a0_deepseek_flash": (
        lambda params: DefectA0FlashBot(),
        {
            "display_name": "故障A0 · DeepSeek-Flash",
            "family": "Defect-A0",
            "color": "#38bdf8",
            "version": "1.0.0",
            "description": (
                "故障 A0 价值型机器人：充能与激发节奏、集中叠层、"
                "冰霜防御与等离子提速；遗物/删牌优先，路线兼顾休息点与精英。"
            ),
        },
    ),
}
