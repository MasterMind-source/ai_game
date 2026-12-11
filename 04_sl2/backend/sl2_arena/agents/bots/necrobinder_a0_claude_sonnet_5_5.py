"""NECROBINDER A0 —— 亡灵 · Claude-Sonnet-5.5

厄运斩杀 + 奥斯提护航：战斗内先算斩杀线再补防，路线偏向低风险与资源转化。
"""

from __future__ import annotations

import math
from typing import Any, Sequence

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    GameContext,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_selection_intent,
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

# ---------------------------------------------------------------------------
# 词表：Necrobinder 关键词（英/中双语，兼容本地化文本）
# ---------------------------------------------------------------------------

_DOOM_KEYS = ("doom", "厄运", "末日")
_SUMMON_KEYS = ("summon", "召唤")
_OSTY_KEYS = ("osty", "奥斯蒂", "奥斯提")
_SOUL_KEYS = ("soul", "灵魂")

_NEGATIVE_INTENT_KEYS = (
    "discard",
    "exhaust",
    "remove",
    "transform",
    "lose",
    "sacrifice",
    "give",
    "弃置",
    "丢弃",
    "消耗",
    "移除",
    "删除",
    "失去",
    "牺牲",
    "变化",
    "献祭",
)
_POSITIVE_INTENT_KEYS = (
    "upgrade",
    "copy",
    "duplicate",
    "choose",
    "add",
    "obtain",
    "retain",
    "select",
    "pick",
    "升级",
    "复制",
    "选择",
    "获得",
    "添加",
    "保留",
)

_RARITY_VALUE = {
    "basic": 0.7,
    "starter": 0.7,
    "common": 1.2,
    "uncommon": 2.4,
    "rare": 3.8,
    "special": 2.0,
    "curse": -8.0,
    "status": -8.0,
    "0": 0.7,
    "1": 1.2,
    "2": 2.4,
    "3": 3.8,
}


# ---------------------------------------------------------------------------
# 纯函数工具
# ---------------------------------------------------------------------------


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except Exception:
        return default
    if not math.isfinite(out):
        return default
    return out


def _text_of(node: Any) -> str:
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return ""
    parts: list[str] = []
    for key in ("renderedDesc", "description", "text", "name", "title", "id"):
        value = node.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
    return " ".join(parts)


def _has_any(text: str, keys: Sequence[str]) -> bool:
    return any(key in text for key in keys)


def _card_type(card: Any) -> str:
    if not isinstance(card, dict):
        return ""
    raw = card.get("type") or card.get("cardType") or ""
    return str(raw).strip().lower()


def _doom_on(enemy: Any) -> float:
    """读取敌人身上的厄运层数。"""
    if not isinstance(enemy, dict):
        return 0.0
    total = 0.0
    for power in enemy.get("powers") or ():
        if not isinstance(power, dict):
            continue
        name = str(power.get("name") or power.get("id") or "").lower()
        if _has_any(name, _DOOM_KEYS):
            total += _safe_float(power.get("amount"))
    return total


def _features(card: Any):
    try:
        return parse_card_features(card)
    except Exception:
        return None


def _effects(text: Any):
    try:
        return parse_effect_text(text if isinstance(text, str) else "")
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Bot
# ---------------------------------------------------------------------------


class NecrobinderA0Bot(BaseArenaBot):
    """亡灵 A0：厄运斩杀、奥斯提护航、稳健的路线与资源规划。"""

    CHARACTER = "NECROBINDER"
    ASCENSION = 0

    def __init__(self) -> None:
        super().__init__()
        self._seed = ""
        self._map_graph: MapGraph | None = None
        self._reset_run_state()

    # -- 运行期状态 ---------------------------------------------------------

    def _reset_run_state(self) -> None:
        self._skipped_card_rewards: set[tuple[int, int]] = set()
        self._screen_key: tuple[int, int] | None = None
        self._shop_attempts: set[str] = set()
        self._shop_buys = 0
        self._event_attempts: set[str] = set()
        self._rest_attempts: set[str] = set()
        self._map_graph = None

    def on_run_start(self, seed: str) -> None:
        self._seed = str(seed or "")
        self._reset_run_state()

    # -- 基础设施 -----------------------------------------------------------

    @staticmethod
    def _floor_key(ctx: GameContext) -> tuple[int, int]:
        return (
            _safe_int(getattr(ctx, "act_index", 0)),
            _safe_int(getattr(ctx, "total_floor", 0)),
        )

    def _sync_screens(self, ctx: GameContext) -> None:
        key = self._floor_key(ctx)
        if key != self._screen_key:
            self._screen_key = key
            self._shop_attempts = set()
            self._shop_buys = 0
            self._event_attempts = set()
            self._rest_attempts = set()

    def _threat(self, ctx: GameContext) -> tuple[float, float]:
        enemies = list(ctx.living_enemies or ())
        player = ctx.observation.get("player") or {}
        try:
            incoming = _safe_float(total_incoming_damage(enemies))
            unblocked = _safe_float(unblocked_damage(player, enemies))
        except Exception:
            return 0.0, 0.0
        return incoming, unblocked

    @staticmethod
    def _osty(ctx: GameContext) -> dict | None:
        for ally in ctx.allies or ():
            if not isinstance(ally, dict):
                continue
            name = str(ally.get("name") or ally.get("id") or "").lower()
            if _has_any(name, _OSTY_KEYS):
                return ally
        return None

    def _graph(self, ctx: GameContext) -> MapGraph | None:
        if self._map_graph is None:
            try:
                self._map_graph = MapGraph.from_observation(ctx.observation)
            except Exception:
                self._map_graph = None
        return self._map_graph

    # -- 统一决策出口 -------------------------------------------------------

    def _pick(self, ctx: GameContext, actions: Any, summary: str):
        self._map_graph = None
        self._sync_screens(ctx)

        rows: list[dict] = []
        for action in actions or ():
            if isinstance(action, dict) and isinstance(action.get("actionId"), int):
                rows.append(action)
        if not rows:
            return safe_fallback_decision(ctx.observation, "无合法动作，安全兜底")

        scored: list[tuple[dict, float]] = []
        for action in rows:
            try:
                value = float(self._score(ctx, action))
            except Exception:
                value = 0.0
            if not math.isfinite(value):
                value = 0.0
            scored.append((action, value))
        scored.sort(key=lambda pair: (-pair[1], _safe_int(pair[0].get("actionId"))))

        best = scored[0][0]
        top = scored[:3] if len(scored) > 3 else scored

        try:
            self._remember(ctx, best)
        except Exception:
            pass

        try:
            return choose_action(best, summary=summary, scored=top, thinking="")
        except Exception:
            return safe_fallback_decision(ctx.observation, "决策异常，安全兜底")

    def _remember(self, ctx: GameContext, action: dict) -> None:
        kind = str(action.get("kind") or "")
        handle = str(action.get("handle") or action.get("actionId"))
        if kind == "card_alternative":
            try:
                if classify_card_alternative(action) == "skip":
                    self._skipped_card_rewards.add(self._floor_key(ctx))
            except Exception:
                pass
        elif kind == "shop_buy":
            self._shop_attempts.add(handle)
            self._shop_buys += 1
        elif kind == "event_choose":
            self._event_attempts.add(handle)
        elif kind == "rest_choose":
            self._rest_attempts.add(handle)

    def _score(self, ctx: GameContext, action: dict) -> float:
        kind = str(action.get("kind") or "")
        if kind == "play_card":
            return self._score_play(ctx, action)
        if kind == "end_turn":
            return self._score_end_turn(ctx, action)
        if kind == "use_potion":
            return self._score_use_potion(ctx, action)
        if kind == "drop_potion":
            return 0.0
        if kind == "card_take":
            return self._score_card_take(ctx, action)
        if kind == "card_alternative":
            return self._score_card_alternative(ctx, action)
        if kind == "reward_take":
            return self._score_reward_take(ctx, action)
        if kind == "reward_skip":
            return self._score_reward_skip(ctx, action)
        if kind == "shop_buy":
            return self._score_shop_buy(ctx, action)
        if kind == "shop_leave":
            return self._score_shop_leave(ctx, action)
        if kind == "map_go":
            return self._score_map_go(ctx, action)
        if kind == "event_choose":
            return self._score_event_choose(ctx, action)
        if kind == "rest_choose":
            return self._score_rest_choose(ctx, action)
        if kind == "treasure_open":
            return 14.0
        if kind == "act_proceed":
            return 14.0
        return 0.5

    # -- 卡牌估值 -----------------------------------------------------------

    def _card_value(self, card: Any, ctx: GameContext | None = None) -> float:
        if card is None:
            return 0.0
        feats = _features(card)
        if feats is None:
            return 0.5
        if feats.unplayable or feats.is_curse_or_status:
            return -8.0

        rarity = card.get("rarity") if isinstance(card, dict) else None
        value = _RARITY_VALUE.get(str(rarity).strip().lower(), 1.2)

        cost = _safe_int(feats.energy_cost, 0)
        if cost < 0:
            cost = 0
        efficiency = 1.0 + 0.28 * cost

        damage = _safe_float(feats.total_damage)
        if damage > 0:
            value += damage * 0.42 / efficiency
            if feats.is_aoe:
                value += 1.6
            if _safe_int(feats.hits, 1) > 1:
                value += 0.4

        block = _safe_float(feats.block)
        if block > 0:
            value += block * 0.34 / efficiency

        heal = _safe_float(feats.heal)
        if heal > 0:
            value += heal * 0.40

        draw = _safe_float(feats.draw)
        if draw > 0:
            value += draw * 1.15

        energy_gain = _safe_float(feats.energy_gain)
        if energy_gain > 0:
            value += energy_gain * 1.70

        star_gain = _safe_float(feats.star_gain)
        if star_gain > 0:
            value += star_gain * 0.70

        if feats.apply_vulnerable:
            value += min(_safe_float(feats.apply_vulnerable), 3.0) * 1.10
        if feats.apply_weak:
            value += min(_safe_float(feats.apply_weak), 3.0) * 0.95
        if feats.apply_poison:
            value += min(_safe_float(feats.apply_poison), 12.0) * 0.28
        if feats.gain_strength:
            value += min(_safe_float(feats.gain_strength), 5.0) * 1.50
        if feats.gain_dexterity:
            value += min(_safe_float(feats.gain_dexterity), 5.0) * 1.40
        if feats.gain_focus:
            value += min(_safe_float(feats.gain_focus), 5.0) * 1.50

        if feats.retains:
            value += 0.35
        if feats.exhausts:
            value -= 0.35
        if feats.ethereal:
            value -= 0.50
        if feats.is_x_cost:
            value += 0.60

        text = _text_of(card).lower()
        if _has_any(text, _SUMMON_KEYS) or _has_any(text, _OSTY_KEYS):
            value += 1.30 if ctx is None or self._osty(ctx) is None else 0.55
        if _has_any(text, _DOOM_KEYS):
            value += 1.10
        if _has_any(text, _SOUL_KEYS):
            value += 0.60

        return value

    def _upgrade_potential(self, ctx: GameContext) -> float:
        best = 0.0
        for card in list(ctx.master_deck or ())[:48]:
            feats = _features(card)
            if feats is None or feats.upgraded or feats.is_curse_or_status:
                continue
            best = max(best, self._card_value(card, ctx))
        return min(best * 0.45, 4.5)

    def _junk_count(self, ctx: GameContext) -> int:
        count = 0
        for card in list(ctx.master_deck or ()):
            feats = _features(card)
            if feats is not None and feats.is_curse_or_status:
                count += 1
        return count

    def _basic_count(self, ctx: GameContext) -> int:
        count = 0
        for card in list(ctx.master_deck or ()):
            if _card_type(card) not in ("attack", "skill"):
                continue
            rarity = (
                str((card or {}).get("rarity") or "").strip().lower()
                if isinstance(card, dict)
                else ""
            )
            if rarity in ("basic", "starter", "0"):
                count += 1
        return count

    # -- 战斗 ---------------------------------------------------------------

    def _score_play(self, ctx: GameContext, action: dict) -> float:
        card = card_for_action(ctx, action)
        if not card:
            return -6.0
        feats = _features(card)
        if feats is None:
            return -6.0
        if feats.unplayable or feats.is_curse_or_status:
            return -9.0

        cost = _safe_int(feats.energy_cost, 0)
        energy = _safe_int(ctx.energy, 0)
        if cost > 0 and cost > energy and not feats.is_x_cost:
            return -9.0

        enemies = list(ctx.living_enemies or ())
        incoming, unblocked = self._threat(ctx)
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        score = 0.0

        damage = _safe_float(feats.total_damage)
        if damage > 0.0:
            score += damage * 0.95
            if feats.is_aoe:
                score += damage * 0.28 * max(len(enemies) - 1, 0)
            if target is not None:
                hp_left = _safe_float(effective_hp(target), 99.0)
                try:
                    lethal = bool(feats.can_kill(target))
                except Exception:
                    lethal = False
                doom = _doom_on(target)
                if lethal:
                    score += 55.0 + min(hp_left, 90.0) * 0.09
                else:
                    score -= min(hp_left, 80.0) * 0.035
                    if doom > 0.0 and hp_left <= doom:
                        score -= damage * 0.55
            elif enemies:
                score -= 0.5

        block = _safe_float(feats.block)
        if block > 0.0:
            useful = min(block, max(unblocked, 0.0))
            score += useful * 0.85 + (block - useful) * 0.12
            if unblocked <= 0.0:
                score -= block * 0.30

        heal = _safe_float(feats.heal)
        if heal > 0.0:
            score += heal * (0.55 if ctx.hp_ratio < 0.60 else 0.25)

        draw = _safe_float(feats.draw)
        if draw > 0.0:
            score += draw * 1.10
        energy_gain = _safe_float(feats.energy_gain)
        if energy_gain > 0.0:
            score += energy_gain * 1.60
        star_gain = _safe_float(feats.star_gain)
        if star_gain > 0.0:
            score += star_gain * 0.60

        if feats.apply_vulnerable and enemies:
            score += min(_safe_float(feats.apply_vulnerable), 3.0) * 1.40
        if feats.apply_weak:
            score += min(_safe_float(feats.apply_weak), 3.0) * (
                1.20 if incoming > 0 else 0.40
            )
        if feats.apply_poison:
            score += min(_safe_float(feats.apply_poison), 15.0) * 0.45
        if feats.gain_strength:
            score += min(_safe_float(feats.gain_strength), 5.0) * 1.80
        if feats.gain_dexterity:
            score += min(_safe_float(feats.gain_dexterity), 5.0) * 1.50
        if feats.gain_focus:
            score += min(_safe_float(feats.gain_focus), 5.0) * 1.50

        text = _text_of(card).lower()
        if _has_any(text, _SUMMON_KEYS) or _has_any(text, _OSTY_KEYS):
            osty = self._osty(ctx)
            if osty is None:
                score += 2.60
            else:
                osty_hp = _safe_float(osty.get("hp"))
                osty_max = _safe_float(osty.get("max_hp"), osty_hp or 1.0) or 1.0
                score += 1.60 if (osty_hp / osty_max) < 0.50 else 0.60
        if _has_any(text, _DOOM_KEYS):
            score += 1.10
            lowest = min(
                (_safe_float(e.get("hp"), 99.0) for e in enemies), default=99.0
            )
            if lowest <= 25.0:
                score += 2.00
        if _has_any(text, _SOUL_KEYS):
            score += 0.70

        if cost == 0:
            score += 0.40
        else:
            score -= cost * 0.15
        if feats.is_x_cost:
            score += min(energy, 3) * 0.80
        if cost >= 2 and energy <= 1:
            score -= 2.0

        return score

    def _score_end_turn(self, ctx: GameContext, action: dict) -> float:
        if not ctx.in_combat:
            return 3.0
        if _safe_int(ctx.energy, 0) <= 0:
            return 15.0
        base = 1.2
        incoming, unblocked = self._threat(ctx)
        if unblocked <= 0.0 and incoming > 0.0:
            base += 0.6
        return base

    def _score_use_potion(self, ctx: GameContext, action: dict) -> float:
        potions = list(ctx.potions or ())
        params = action.get("params") or {}
        index = params.get("potionIndex", params.get("slot", params.get("index", 0)))
        index = _safe_int(index, 0)
        potion = potions[index] if 0 <= index < len(potions) else {}
        text = str(
            (potion or {}).get("renderedDesc")
            or (potion or {}).get("description")
            or ""
        )

        effects = _effects(text)
        enemies = list(ctx.living_enemies or ())
        incoming, unblocked = self._threat(ctx)

        score = 1.6
        if effects is not None:
            damage = _safe_float(effects.damage)
            if damage > 0:
                score += damage * 0.90
                if effects.aoe:
                    score += 2.0
                lowest = min(
                    (_safe_float(e.get("hp"), 99.0) for e in enemies), default=99.0
                )
                if enemies and lowest <= damage:
                    score += 25.0
            block = _safe_float(effects.block)
            if block > 0:
                score += min(block, max(unblocked, 0.0)) * 1.00
            heal = _safe_float(effects.heal)
            if heal > 0:
                score += heal * (0.70 if ctx.hp_ratio < 0.50 else 0.15)
            draw = _safe_float(effects.draw)
            if draw > 0:
                score += draw * 1.00
            energy_gain = _safe_float(effects.energy_gain)
            if energy_gain > 0:
                score += energy_gain * 1.20

        if unblocked >= max(_safe_float(ctx.hp) * 0.50, 1.0) or ctx.hp_ratio < 0.25:
            score += 4.0
        if not ctx.in_combat:
            score -= 1.0
        return score

    # -- 卡牌奖励 -----------------------------------------------------------

    def _score_card_take(self, ctx: GameContext, action: dict) -> float:
        card = card_for_action(ctx, action)
        if not card:
            return -5.0
        value = self._card_value(card, ctx)
        if value <= 0.0:
            return -9.0

        deck = list(ctx.master_deck or ())
        attacks = sum(1 for c in deck if _card_type(c) == "attack")
        skills = sum(1 for c in deck if _card_type(c) == "skill")
        picked_type = _card_type(card)
        if picked_type == "attack" and attacks < 4:
            value += 0.80
        if picked_type == "skill" and attacks > max(skills, 1) * 1.6:
            value += 0.70
        if picked_type == "power":
            value += 0.90
        return value

    def _score_card_alternative(self, ctx: GameContext, action: dict) -> float:
        try:
            kind = classify_card_alternative(action)
        except Exception:
            kind = ""
        if kind == "skip":
            if self._floor_key(ctx) in self._skipped_card_rewards:
                return -20.0
            return 1.6
        return 0.8

    # -- 奖励面板 -----------------------------------------------------------

    def _score_reward_take(self, ctx: GameContext, action: dict) -> float:
        params = action.get("params") or {}
        reward_type = str(params.get("type") or "").lower()
        if "card" in reward_type:
            if self._floor_key(ctx) in self._skipped_card_rewards:
                return -12.0
            return 6.0
        if "gold" in reward_type:
            return 7.0 + min(_safe_float(params.get("gold")), 100.0) * 0.01
        if "relic" in reward_type:
            return 9.0
        if "potion" in reward_type:
            return 6.5 if ctx.open_potion_slots else 2.5
        return 5.0

    def _score_reward_skip(self, ctx: GameContext, action: dict) -> float:
        if self._floor_key(ctx) in self._skipped_card_rewards:
            return 10.0
        return 0.8

    # -- 商店 ---------------------------------------------------------------

    def _score_shop_buy(self, ctx: GameContext, action: dict) -> float:
        params = action.get("params") or {}
        handle = str(action.get("handle") or "")
        if handle and handle in self._shop_attempts:
            return -10.0

        entry = str(params.get("entryType") or "").lower()
        cost = _safe_int(params.get("cost"), 0)
        gold = _safe_int(ctx.gold, 0)
        if cost > gold:
            return -10.0

        if entry == "card":
            card = card_for_action(ctx, action)
            value = self._card_value(card, ctx)
            if value <= 0.0:
                return -6.0
            value += 0.60
        elif entry == "relic":
            desc = str(params.get("renderedDesc") or params.get("description") or "")
            effects = _effects(desc)
            value = 4.00
            if effects is not None:
                value += _safe_float(effects.obtain_relic) * 1.00
                value += _safe_float(effects.damage) * 0.10
                value += _safe_float(effects.block) * 0.10
                value += _safe_float(effects.energy_gain) * 1.00
                value += _safe_float(effects.draw) * 0.60
                value -= _safe_float(effects.curse_risk) * 1.20
        elif entry == "potion":
            return (3.2 if ctx.open_potion_slots else -8.0) - cost * 0.02
        elif entry == "card_removal":
            value = (
                2.5
                + self._junk_count(ctx) * 2.5
                + min(self._basic_count(ctx), 6) * 0.60
            )
        else:
            value = 1.5

        return value - cost * 0.025

    def _score_shop_leave(self, ctx: GameContext, action: dict) -> float:
        base = 0.70
        if self._shop_buys == 0:
            base += 0.40
        return base

    # -- 地图 ---------------------------------------------------------------

    def _map_weights(self, ctx: GameContext) -> dict[str, float]:
        hp_ratio = ctx.hp_ratio
        gold = _safe_int(ctx.gold, 0)
        act_index = _safe_int(ctx.act_index, 0)
        healthy = hp_ratio > 0.68
        return {
            "Monster": 1.00,
            "Elite": (1.55 if healthy else 0.25)
            + (0.20 if act_index == 0 and healthy else 0.0),
            "RestSite": 2.30
            if hp_ratio < 0.50
            else (1.00 if hp_ratio < 0.80 else 0.55),
            "Shop": 1.45 if gold >= 120 else (0.85 if gold >= 60 else 0.40),
            "Treasure": 1.80,
            "Unknown": 1.10,
            "Boss": 0.00,
            "SecondBoss": 0.00,
        }

    def _node_bonus(self, ctx: GameContext, node_type: str) -> float:
        node = str(node_type or "").strip().lower()
        hp_ratio = ctx.hp_ratio
        gold = _safe_int(ctx.gold, 0)
        if node in ("restsite", "rest"):
            return 3.0 if hp_ratio < 0.50 else 0.6
        if node == "elite":
            return 2.5 if hp_ratio > 0.70 else -1.2
        if node == "shop":
            return 1.5 if gold >= 90 else -0.5
        if node == "treasure":
            return 1.2
        if node in ("unknown", "event"):
            return 0.8
        if node == "monster":
            return 0.5
        return 0.0

    def _score_map_go(self, ctx: GameContext, action: dict) -> float:
        params = action.get("params") or {}
        col = _safe_int(params.get("col"), -1)
        row = _safe_int(params.get("row"), -1)
        node_type = str(params.get("type") or "")

        score = self._node_bonus(ctx, node_type)
        graph = self._graph(ctx)
        if graph is not None and col >= 0 and row >= 0:
            try:
                score += _safe_float(
                    graph.best_path_score(col, row, self._map_weights(ctx))
                )
            except Exception:
                pass
        return score

    # -- 事件 ---------------------------------------------------------------

    def _score_event_choose(self, ctx: GameContext, action: dict) -> float:
        handle = str(action.get("handle") or "")
        if handle and handle in self._event_attempts:
            return -12.0

        params = action.get("params") or {}
        text = " ".join(
            str(params.get(key) or "")
            for key in ("title", "name", "description", "renderedDesc")
        )
        low = text.lower()
        effects = _effects(text)

        score = 1.0
        if effects is not None:
            score += _safe_float(effects.obtain_relic) * 4.00
            score += _safe_float(effects.obtain_card) * 1.00
            score += _safe_float(effects.obtain_potion) * 1.20
            score += _safe_float(effects.gold_gain) * 0.06
            score -= _safe_float(effects.gold_loss) * 0.05
            score += _safe_float(effects.heal) * 0.09
            score += _safe_float(effects.max_hp_gain) * 0.70
            score -= _safe_float(effects.max_hp_loss) * 0.55
            hp_loss = _safe_float(effects.hp_loss)
            if hp_loss > 0:
                score -= hp_loss * 0.30 * (2.0 if ctx.hp_ratio < 0.45 else 1.0)
            score += _safe_float(effects.upgrade_card) * 0.90
            score += _safe_float(effects.remove_card) * 0.90
            score += _safe_float(effects.transform_card) * 0.40
            score -= _safe_float(effects.curse_risk) * 2.00

        if _has_any(low, ("curse", "诅咒", "诅咒牌")):
            score -= 1.20
        if _has_any(low, ("relic", "遗物")):
            score += 1.00
        if ctx.hp_ratio < 0.30 and _has_any(low, ("hp", "生命", "血量")):
            score -= 4.0
        if _has_any(low, _DOOM_KEYS):
            score += 0.30
        return score

    # -- 休息处 -------------------------------------------------------------

    def _score_rest_choose(self, ctx: GameContext, action: dict) -> float:
        handle = str(action.get("handle") or "")
        if handle and handle in self._rest_attempts:
            return -12.0

        params = action.get("params") or {}
        blob = " ".join(
            str(params.get(key) or "")
            for key in (
                "id",
                "optionId",
                "title",
                "name",
                "description",
                "renderedDesc",
            )
        ).lower()

        rest = _has_any(blob, ("rest", "heal", "sleep", "休息", "回复", "治疗", "睡眠"))
        smith = _has_any(blob, ("smith", "upgrade", "锻造", "升级", "强化"))
        remove = _has_any(blob, ("remove", "toke", "移除", "删除"))

        if rest:
            score = 2.5
            if ctx.hp_ratio < 0.45:
                score += 6.0
            elif ctx.hp_ratio < 0.70:
                score += 2.5
            elif ctx.hp_ratio > 0.92:
                score -= 3.0
            return score

        if smith:
            score = 2.2 + self._upgrade_potential(ctx)
            if ctx.hp_ratio < 0.35:
                score -= 3.5
            return score

        if remove:
            score = (
                1.8
                + self._junk_count(ctx) * 1.6
                + min(self._basic_count(ctx), 6) * 0.35
            )
            if ctx.hp_ratio < 0.35:
                score -= 2.5
            return score

        return 1.0

    # -- 选择界面 -----------------------------------------------------------

    def _selection_value(self, candidate: Any, ctx: GameContext | None) -> float:
        if not isinstance(candidate, dict):
            return 0.0
        bundle = candidate.get("cards")
        if isinstance(bundle, (list, tuple)) and bundle:
            return sum(self._card_value(card, ctx) for card in bundle)
        if not any(
            key in candidate
            for key in ("renderedDesc", "id", "name", "type", "cardType")
        ):
            return 0.0
        return self._card_value(candidate, ctx)

    def decide_selection(self, observation: dict, scope: dict | None = None):
        if scope is None:
            scope = observation.get("selectionScope") or {}
        try:
            ctx = extract_context(observation)
        except Exception:
            ctx = None

        try:
            candidates = [
                c for c in (scope.get("candidates") or ()) if isinstance(c, dict)
            ]
        except Exception:
            candidates = []

        prompt = str(scope.get("prompt") or "").lower()
        try:
            intent = str(classify_selection_intent(scope) or "").lower()
        except Exception:
            intent = ""

        blob = intent + " " + prompt
        negative = _has_any(blob, _NEGATIVE_INTENT_KEYS) and not (
            _has_any(intent, ("upgrade", "升级"))
            and not _has_any(intent, _NEGATIVE_INTENT_KEYS[:6])
        )

        rows: list[tuple[int, float]] = []
        for candidate in candidates:
            index = candidate.get("index")
            if not isinstance(index, int):
                continue
            rows.append((index, self._selection_value(candidate, ctx)))

        if not rows:
            try:
                return make_selection_decision(scope, [], summary="无候选，直接确认")
            except Exception:
                return safe_fallback_decision(observation, "选择界面兜底")

        rows.sort(key=lambda pair: (pair[1] if negative else -pair[1], pair[0]))
        ranked = [index for index, _ in rows]

        summary = "弃置低价值牌" if negative else "挑选最高价值牌"
        try:
            return make_selection_decision(
                scope,
                ranked,
                prefer_cancel=False,
                prefer_min=negative,
                summary=f"亡灵A0：{summary}",
                thinking="",
            )
        except Exception:
            return safe_fallback_decision(observation, "选择界面兜底")

    # -- 阶段钩子 -----------------------------------------------------------

    def decide_combat(self, observation: dict):
        ctx = extract_context(observation)
        _, unblocked = self._threat(ctx)
        summary = (
            f"亡灵A0：能量{_safe_int(ctx.energy)}，预计承伤{max(unblocked, 0.0):.0f}，"
            f"先算斩杀线再补防"
        )
        return self._pick(ctx, observation.get("legalActions") or (), summary)

    def decide_card_reward(self, observation: dict):
        ctx = extract_context(observation)
        summary = "亡灵A0：按曲线与强度取牌，弱牌直接跳过"
        return self._pick(ctx, observation.get("legalActions") or (), summary)

    def decide_reward(self, observation: dict):
        ctx = extract_context(observation)
        if self._floor_key(ctx) in self._skipped_card_rewards:
            summary = "亡灵A0：该卡牌奖励已跳过，直接结束领奖避免循环"
        else:
            summary = "亡灵A0：先收金币遗物药水，再评估卡牌"
        return self._pick(ctx, observation.get("legalActions") or (), summary)

    def decide_map(self, observation: dict):
        ctx = extract_context(observation)
        summary = (
            f"亡灵A0：血量{ctx.hp_ratio * 100:.0f}%、金币{_safe_int(ctx.gold)}，"
            f"按后续路径期望选点"
        )
        return self._pick(ctx, observation.get("legalActions") or (), summary)

    def decide_shop(self, observation: dict):
        ctx = extract_context(observation)
        summary = f"亡灵A0：金币{_safe_int(ctx.gold)}，只买性价比高于留钱的货"
        return self._pick(ctx, observation.get("legalActions") or (), summary)

    def decide_rest(self, observation: dict):
        ctx = extract_context(observation)
        summary = f"亡灵A0：血量{ctx.hp_ratio * 100:.0f}%，在治疗与锻造间取舍"
        return self._pick(ctx, observation.get("legalActions") or (), summary)

    def decide_event(self, observation: dict):
        ctx = extract_context(observation)
        summary = "亡灵A0：优先遗物与上限收益，规避诅咒与致命掉血"
        return self._pick(ctx, observation.get("legalActions") or (), summary)

    def decide_treasure(self, observation: dict):
        ctx = extract_context(observation)
        return self._pick(
            ctx, observation.get("legalActions") or (), "亡灵A0：开箱取宝"
        )

    def decide_act(self, observation: dict):
        ctx = extract_context(observation)
        summary = f"亡灵A0：已击败{_safe_int(ctx.bosses_defeated)}个Boss，推进下一幕"
        return self._pick(ctx, observation.get("legalActions") or (), summary)

    def decide_other(self, observation: dict):
        ctx = extract_context(observation)
        return self._pick(
            ctx, observation.get("legalActions") or (), "亡灵A0：按阶段常规处理"
        )


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------

ALGORITHMS = {
    "necrobinder_a0_claude_sonnet_5_5": (
        lambda params: NecrobinderA0Bot(),
        {
            "display_name": "亡灵A0 · Claude-Sonnet-5.5",
            "family": "Necrobinder-A0",
            "color": "#c084fc",
            "version": "1.0.0",
            "description": "亡灵A0：厄运斩杀与奥斯提护航，战斗先算斩杀线再补防，路线与商店稳健运营。",
        },
    ),
}
