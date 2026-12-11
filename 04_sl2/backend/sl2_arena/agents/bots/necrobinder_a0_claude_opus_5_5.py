"""Necrobinder A0 bot — 亡灵 / 升天 0 契约化算法模块。

角色：NECROBINDER（亡灵）
初始遗物：Bound Phylactery（束缚魂匣），开局召唤骨仆 Osty。

战斗经济
--------
* Osty 是"免费的血包"：它活着时优先让 Osty 吃伤害，本轮少掉的血等于后面多打一回合。
  所以召唤类卡牌在 Osty 阵亡时给高权重，Osty 健在时只给小额补牌权重。
* Doom（厄运）是延迟收割：只有当敌方当前血线已经进入 Doom 的结算窗口
  （低血量敌人 + 剩余回合足够）时，才继续往 Doom 上加注，否则改用直接伤害。
* 输出与防御统一折算成"等效血量差"：能斩杀就斩杀，其次挡住本轮真实穿透伤害，
  最后才考虑铺场与过牌。

路线食欲
--------
* 血量 >= 70%：Elite / 宝箱加权，滚雪球。
* 血量 45%~70%：以普通怪与商店为主。
* 血量 < 45%：营火权重拉满，Elite 权重接近归零。

治疗 / 移除 / 消耗品
--------------------
* 营火：血线低于 55% 休息，否则锻造升级核心牌。
* 商店：优先删诅咒与基础牌，其次买遗物，卡牌按卡组缺口打分。
* 药水：只在斩杀窗口、致死伤害或 Boss/精英关键回合使用，其余情况保留。
"""

from __future__ import annotations

import math
import random

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_reward_action,
    classify_rest_action,
    classify_selection_intent,
    classify_shop_action,
    deterministic_rng,
    effective_hp,
    enemy_attack_hits,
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
    unblocked_damage,
)

# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------

_MAX_CANDIDATES = 3
_UNSCORED = -1_000_000.0


def _num(value, default=0.0) -> float:
    """把任意值安全地转成有限浮点数。"""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(out):
        return default
    return out


def _integer(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _fn(feat, name, default=0.0) -> float:
    """读取特征上的数值字段，缺失或异常时回落。"""
    if feat is None:
        return default
    return _num(getattr(feat, name, default), default)


def _fb(feat, name) -> bool:
    if feat is None:
        return False
    return bool(getattr(feat, name, False))


def _safe_features(obj):
    """解析卡牌特征，失败返回 None。"""
    if obj is None:
        return None
    try:
        return parse_card_features(obj)
    except Exception:
        return None


def _safe_effect(text):
    if not text:
        return None
    try:
        return parse_effect_text(text)
    except Exception:
        return None


def _safe_classify(classifier, action, default="") -> str:
    try:
        out = classifier(action)
    except Exception:
        return default
    return str(out or "").lower()


def _text_of(
    mapping, keys=("title", "name", "description", "renderedDesc", "id", "prompt")
) -> str:
    if not isinstance(mapping, dict):
        return ""
    parts = []
    for key in keys:
        value = mapping.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
    return " ".join(parts)


def _action_key(action) -> str:
    """动作的稳定指纹，用于反循环计数。"""
    if not isinstance(action, dict):
        return "?"
    handle = action.get("handle")
    if isinstance(handle, str) and handle:
        return handle
    params = action.get("params") or {}
    ident = params.get("id")
    if ident is None:
        ident = params.get("index")
    if ident is None:
        ident = params.get("title")
    return "{}|{}|{}".format(action.get("kind"), ident, action.get("actionId"))


def _enemy_text(enemy) -> str:
    if not isinstance(enemy, dict):
        return ""
    parts = []
    for key in ("name", "id", "modelId", "renderedName"):
        value = enemy.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
    for power in enemy.get("powers") or []:
        if isinstance(power, dict):
            for key in ("id", "name", "title", "description", "renderedDesc"):
                value = power.get(key)
                if isinstance(value, str) and value:
                    parts.append(value)
        elif isinstance(power, str):
            parts.append(power)
    for intent in enemy.get("intents") or []:
        if isinstance(intent, dict):
            for key in ("id", "name", "type", "renderedDesc"):
                value = intent.get(key)
                if isinstance(value, str) and value:
                    parts.append(value)
    return " ".join(parts).lower()


def _rank_and_choose(legal_actions, pairs, prefix, describe, thinking=""):
    """把 (动作, 分数) 收敛成 choose_action(...)，返回 (decision, chosen_action)。"""
    scores = {}
    for entry in pairs or ():
        if not isinstance(entry, (tuple, list)) or len(entry) != 2:
            continue
        action, score = entry
        if not isinstance(action, dict):
            continue
        action_id = action.get("actionId")
        if not isinstance(action_id, int):
            continue
        if action_id not in scores:
            scores[action_id] = _num(score)

    items = []
    seen = set()
    for action in legal_actions or ():
        if not isinstance(action, dict):
            continue
        action_id = action.get("actionId")
        if not isinstance(action_id, int) or action_id in seen:
            continue
        seen.add(action_id)
        items.append((action, scores.get(action_id, _UNSCORED)))

    if not items:
        return None, None

    items.sort(key=lambda pair: (-pair[1], pair[0].get("actionId", 0)))
    chosen = items[0][0]
    top = tuple(items[:_MAX_CANDIDATES])

    summary = prefix or "决策"
    try:
        detail = describe(chosen)
    except Exception:
        detail = ""
    if detail:
        summary = "{}｜{}".format(summary, detail) if prefix else detail

    decision = choose_action(chosen, summary=summary, thinking=thinking, scored=top)
    return decision, chosen


def _card_quality(feat) -> float:
    """脱离战斗语境下的卡牌质量分（奖励 / 商店 / 选择界面共用）。"""
    if feat is None:
        return 0.0
    if _fb(feat, "is_curse_or_status") or _fb(feat, "unplayable"):
        return -70.0

    score = 0.0
    damage = _fn(feat, "total_damage")
    score += damage * 0.55
    if _fb(feat, "is_aoe"):
        score += damage * 0.30 + 2.0
    score += _fn(feat, "block") * 0.50
    score += _fn(feat, "heal") * 0.80
    score += _fn(feat, "draw") * 1.70
    score += _fn(feat, "energy_gain") * 3.20
    score += _fn(feat, "star_gain") * 1.20
    score += _fn(feat, "apply_poison") * 1.80
    score += _fn(feat, "apply_vulnerable") * 2.00
    score += _fn(feat, "apply_weak") * 1.70
    score += _fn(feat, "gain_strength") * 5.00
    score += _fn(feat, "gain_dexterity") * 4.40
    score += _fn(feat, "gain_focus") * 4.20

    rarity = str(getattr(feat, "rarity", "") or "").lower()
    score += {
        "common": 0.0,
        "uncommon": 2.5,
        "rare": 5.5,
        "special": 3.0,
        "basic": -4.0,
    }.get(rarity, 0.0)

    cost = _fn(feat, "energy_cost")
    if cost > 0:
        score -= cost * 1.0
    if _fb(feat, "is_x_cost"):
        score -= 1.0
    if _fb(feat, "exhausts"):
        score -= 1.2
    if _fb(feat, "ethereal"):
        score -= 2.0
    return score


# ---------------------------------------------------------------------------
# Bot
# ---------------------------------------------------------------------------


class NecrobinderA0Bot(BaseArenaBot):
    """亡灵 A0：骨仆控场 + 斩杀手牌优先，血量驱动的路线与营火策略。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._seed = ""
        self._skipped_card_floors = set()
        self._shop_tried = {}
        self._event_tried = {}

    # -- 生命周期 ---------------------------------------------------------

    def on_run_start(self, seed: str) -> None:
        """只重置确定性状态，不触碰 SDK 内部。"""
        self._seed = str(seed or "")
        self._skipped_card_floors = set()
        self._shop_tried = {}
        self._event_tried = {}

    def _rng(self, observation, salt: str):
        seq = _integer((observation or {}).get("decisionSeq"), 0)
        try:
            return deterministic_rng(self._seed, seq, salt)
        except Exception:
            return random.Random(seq)

    # -- 入口 -------------------------------------------------------------

    def _decide(self, observation: dict) -> AgentDecision:
        try:
            scope = (observation or {}).get("selectionScope")
            if isinstance(scope, dict) and scope.get("candidates") is not None:
                return self.decide_selection(observation, scope)
            return super()._decide(observation)
        except Exception:
            return safe_fallback_decision(observation, "决策异常，安全兜底")

    # 各阶段钩子统一走 _dispatch，保证任何路由下都能正确决策。
    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        try:
            return self._selection(observation, scope)
        except Exception:
            try:
                candidates = [
                    c.get("index")
                    for c in ((scope or {}).get("candidates") or [])
                    if isinstance(c, dict) and isinstance(c.get("index"), int)
                ]
                return make_selection_decision(
                    scope or {},
                    candidates[:1],
                    summary="选择兜底",
                )
            except Exception:
                return safe_fallback_decision(observation, "选择兜底")

    def decide_combat(self, observation: dict) -> AgentDecision:
        return self._dispatch(observation)

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        return self._dispatch(observation)

    def decide_reward(self, observation: dict) -> AgentDecision:
        return self._dispatch(observation)

    def decide_map(self, observation: dict) -> AgentDecision:
        return self._dispatch(observation)

    def decide_shop(self, observation: dict) -> AgentDecision:
        return self._dispatch(observation)

    def decide_rest(self, observation: dict) -> AgentDecision:
        return self._dispatch(observation)

    def decide_event(self, observation: dict) -> AgentDecision:
        return self._dispatch(observation)

    def decide_treasure(self, observation: dict) -> AgentDecision:
        return self._dispatch(observation)

    def decide_act(self, observation: dict) -> AgentDecision:
        return self._dispatch(observation)

    def decide_other(self, observation: dict) -> AgentDecision:
        return self._dispatch(observation)

    # -- 调度 -------------------------------------------------------------

    def _dispatch(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "上下文解析失败")

        legal = [
            action
            for action in ((observation or {}).get("legalActions") or [])
            if isinstance(action, dict) and isinstance(action.get("actionId"), int)
        ]
        if not legal:
            return safe_fallback_decision(observation, "无可执行动作")

        try:
            result = self._route(ctx, observation, legal)
            if not result:
                result = self._by_kind(ctx, observation, legal)
            pairs, prefix = result
            decision, chosen = _rank_and_choose(
                legal,
                pairs,
                prefix,
                lambda action: self._describe(ctx, action),
            )
            if decision is None or chosen is None:
                return safe_fallback_decision(observation, "无有效候选")
            self._remember(ctx, chosen)
            return decision
        except Exception:
            return safe_fallback_decision(observation, "决策异常兜底")

    def _route(self, ctx, observation, legal):
        awaiting = str((observation or {}).get("awaiting") or "").strip().lower()
        table = {
            "card": self._card_reward,
            "reward": self._reward,
            "shop": self._shop,
            "map": self._map,
            "rest": self._rest,
            "event": self._event,
            "treasure": self._treasure,
            "act": self._act,
        }
        handler = table.get(awaiting)
        if handler is None:
            return None
        return handler(ctx, observation, legal)

    def _by_kind(self, ctx, observation, legal):
        try:
            groups = group_actions(legal)
        except Exception:
            groups = {}

        def has(*names):
            return any(name in groups for name in names)

        if has("play_card", "end_turn"):
            return self._combat(ctx, observation, legal)
        if has("card_take", "card_alternative"):
            result = self._card_reward(ctx, observation, legal)
            if result:
                return result
        if has("reward_take", "reward_skip"):
            result = self._reward(ctx, observation, legal)
            if result:
                return result
        if has("shop_buy", "shop_leave"):
            result = self._shop(ctx, observation, legal)
            if result:
                return result
        if has("map_go"):
            result = self._map(ctx, observation, legal)
            if result:
                return result
        if has("rest_choose"):
            result = self._rest(ctx, observation, legal)
            if result:
                return result
        if has("event_choose"):
            result = self._event(ctx, observation, legal)
            if result:
                return result
        if has("treasure_open"):
            result = self._treasure(ctx, observation, legal)
            if result:
                return result
        if has("act_proceed"):
            result = self._act(ctx, observation, legal)
            if result:
                return result
        if has("use_potion", "drop_potion"):
            return self._potion_management(ctx, observation, legal)
        return self._generic(ctx, observation, legal)

    def _remember(self, ctx, action) -> None:
        """记录已经尝试过的商店 / 事件选项，防止原地打转。"""
        floor_key = (ctx.act_index, ctx.total_floor)
        kind = action.get("kind")
        if kind == "shop_buy":
            bucket = self._shop_tried.setdefault(floor_key, {})
            key = _action_key(action)
            bucket[key] = bucket.get(key, 0) + 1
        elif kind == "event_choose":
            bucket = self._event_tried.setdefault(floor_key, {})
            key = _action_key(action)
            bucket[key] = bucket.get(key, 0) + 1

        for store in (self._shop_tried, self._event_tried):
            for key in list(store.keys()):
                if key != floor_key:
                    del store[key]
        current_act = ctx.act_index
        self._skipped_card_floors = {
            key for key in self._skipped_card_floors if key[0] == current_act
        }

    # -- 战斗 -------------------------------------------------------------

    def _threat_profile(self, living):
        attackers = 0
        biggest = 0.0
        for enemy in living:
            if not isinstance(enemy, dict):
                continue
            tags = ()
            try:
                tags = tuple(enemy_intent_tags(enemy))
            except Exception:
                tags = ()
            is_attack = any("attack" in str(tag).lower() for tag in tags)
            if is_attack or _num(enemy_incoming_damage(enemy)) > 0:
                attackers += 1
                biggest = max(biggest, _num(enemy_incoming_damage(enemy)))
                try:
                    enemy_attack_hits(enemy)
                except Exception:
                    pass
        return attackers, biggest

    def _combat(self, ctx, observation, legal):
        player = (observation or {}).get("player")
        if not isinstance(player, dict):
            player = {}
        living = [e for e in (ctx.living_enemies or []) if isinstance(e, dict)]
        incoming = _num(total_incoming_damage(living))
        open_damage = _num(unblocked_damage(player, living))
        energy = _num(ctx.energy)
        attackers, _biggest = self._threat_profile(living)

        pairs = []
        for action in legal:
            kind = action.get("kind")
            if kind == "play_card":
                pairs.append(
                    (
                        action,
                        self._card_play_score(
                            ctx, action, living, incoming, open_damage, energy
                        ),
                    )
                )
            elif kind == "use_potion":
                pairs.append(
                    (
                        action,
                        self._potion_combat_score(ctx, action, living, open_damage),
                    )
                )
            elif kind == "drop_potion":
                pairs.append((action, -90.0))
            elif kind == "end_turn":
                pairs.append((action, 5.0 if energy <= 0 else 0.6))
            else:
                pairs.append((action, -60.0))

        best = max((score for _, score in pairs), default=0.0)
        hp = max(_num(ctx.hp), 1.0)
        if best >= 60.0:
            prefix = "斩杀优先"
        elif open_damage >= hp * 0.4 or attackers >= 3:
            prefix = "稳血防守"
        else:
            prefix = "节奏出牌"
        return pairs, prefix

    def _scaling_horizon(self, ctx, living) -> float:
        horizon = 4.0
        room = str(ctx.room_type or "").lower()
        encounter = str(ctx.encounter_id or "").lower()
        if "boss" in room or "boss" in encounter:
            horizon = 8.0
        elif "elite" in room or "elite" in encounter:
            horizon = 6.0
        if len(living) >= 3:
            horizon += 1.0
        return horizon

    def _ally_alive(self, ctx) -> bool:
        for ally in ctx.allies or []:
            if not isinstance(ally, dict):
                continue
            if ally.get("dead") or ally.get("alive") is False:
                continue
            if _num(ally.get("hp"), 0.0) > 0:
                return True
        return False

    def _card_play_score(
        self, ctx, action, living, incoming, open_damage, energy
    ) -> float:
        card = card_for_action(ctx, action)
        if not isinstance(card, dict):
            card = {}
        feat = _safe_features(card)
        if feat is None:
            return 0.0
        if _fb(feat, "is_curse_or_status") or _fb(feat, "unplayable"):
            return -80.0

        target = target_enemy_for_action(ctx, action)
        hp = max(_num(ctx.hp), 0.0)
        max_hp = max(_num(ctx.max_hp), 1.0)
        horizon = self._scaling_horizon(ctx, living)
        desc = _text_of(card, ("renderedDesc", "description", "name")).lower()

        score = 0.0

        damage = _fn(feat, "total_damage")
        target_hp = _num(effective_hp(target)) if isinstance(target, dict) else 0.0
        kills = False
        if damage > 0 and isinstance(target, dict):
            try:
                kills = bool(feat.can_kill(target))
            except Exception:
                kills = 0.0 < target_hp <= damage

        if damage > 0:
            multiplier = 1.0
            target_text = _enemy_text(target)
            if "vulnerable" in target_text or "易伤" in target_text:
                multiplier += 0.35
            score += damage * multiplier
            if len(living) == 1:
                score += damage * 0.20
            if kills:
                score += 40.0
                score += 60.0 if len(living) <= 1 else min(target_hp * 0.40, 30.0)
            elif target_hp > 0 and damage > target_hp * 2.0:
                score -= (damage - target_hp) * 0.20

        block = _fn(feat, "block")
        if block > 0:
            if open_damage > 0:
                score += (
                    min(block, open_damage) * 1.30
                    + max(0.0, block - open_damage) * 0.20
                )
            else:
                score += block * 0.40
            if hp > 0 and open_damage >= hp:
                score += 25.0

        heal = _fn(feat, "heal")
        if heal > 0:
            missing = max(0.0, max_hp - hp)
            score += min(heal, missing if missing > 0 else heal) * 1.40
            if hp / max_hp < 0.35:
                score += 6.0

        score += _fn(feat, "apply_vulnerable") * 3.0
        score += _fn(feat, "apply_weak") * (2.4 + (2.0 if incoming > 0 else 0.0))
        score += _fn(feat, "apply_poison") * 2.6
        score += _fn(feat, "gain_strength") * (4.0 + horizon * 0.7)
        score += _fn(feat, "gain_dexterity") * (3.4 + horizon * 0.6)
        score += _fn(feat, "gain_focus") * (4.0 + horizon * 0.5)
        score += _fn(feat, "draw") * 1.5
        score += _fn(feat, "energy_gain") * 2.8
        score += _fn(feat, "star_gain") * 1.1

        cost = _fn(feat, "energy_cost")
        if cost > 0:
            score -= cost * 0.5
        if _fb(feat, "exhausts"):
            score -= 1.0
        if _fb(feat, "ethereal"):
            score -= 2.5

        # Osty：阵亡时召唤价值最高，健在时只是补一张牌。
        if "osty" in desc:
            score += 2.0 if self._ally_alive(ctx) else 7.0
        # Doom：只有敌方血线进入结算窗口才加注。
        if "doom" in desc or "厄运" in desc:
            lowest = min((_num(e.get("hp"), 999.0) for e in living), default=999.0)
            score += max(0.0, 26.0 - lowest * 0.35)

        if score > 0.5:
            score += 0.35
        return score

    def _potion_lookup(self, ctx, action):
        params = action.get("params") or {}
        pid = params.get("id")
        index = params.get("index")
        if index is None:
            index = params.get("slot")
        for potion in ctx.potions or []:
            if not isinstance(potion, dict) or potion.get("empty"):
                continue
            if pid is not None and potion.get("id") == pid:
                return potion
            if index is not None and potion.get("slot") == index:
                return potion
        return None

    def _potion_text(self, ctx, action) -> str:
        potion = self._potion_lookup(ctx, action)
        text = _text_of(potion, ("renderedDesc", "description", "name"))
        if text:
            return text
        return _text_of(
            action.get("params") or {}, ("renderedDesc", "description", "name", "title")
        )

    def _potion_combat_score(self, ctx, action, living, open_damage) -> float:
        eff = _safe_effect(self._potion_text(ctx, action))
        hp = max(_num(ctx.hp), 1.0)
        score = 0.0
        if eff is not None:
            damage = _fn(eff, "damage")
            if damage > 0:
                total_hp = sum(_num(effective_hp(e)) for e in living)
                score += damage * 0.9
                if living and damage >= total_hp:
                    score += 60.0
                elif any(damage >= _num(effective_hp(e)) for e in living):
                    score += 22.0
            block = _fn(eff, "block")
            if block > 0:
                if open_damage > 0:
                    score += min(block, open_damage) * 1.2
                else:
                    score += block * 0.35
            heal = _fn(eff, "heal")
            if heal > 0:
                score += min(heal, max(0.0, _num(ctx.max_hp) - hp)) * 1.3
            score += _fn(eff, "energy_gain") * 3.0 + _fn(eff, "draw") * 1.4
            score += _fn(eff, "aoe") * 4.0

        danger = open_damage >= max(1.0, hp * 0.45)
        if not danger and score < 14.0:
            score -= 14.0
        return score

    def _potion_quality(self, ctx, params) -> float:
        eff = _safe_effect(
            _text_of(params, ("renderedDesc", "description", "name", "title"))
        )
        if eff is None:
            return 0.0
        return (
            _fn(eff, "damage") * 0.8
            + _fn(eff, "block") * 0.6
            + _fn(eff, "heal") * 0.8
            + _fn(eff, "energy_gain") * 2.0
            + _fn(eff, "draw") * 1.2
        )

    def _potion_management(self, ctx, observation, legal):
        pairs = []
        for action in legal:
            kind = action.get("kind")
            if kind == "drop_potion":
                params = action.get("params") or {}
                quality = self._potion_quality(ctx, params)
                pairs.append((action, -20.0 - quality * 0.2))
            elif kind == "use_potion":
                pairs.append((action, -30.0))
            else:
                pairs.append((action, -40.0))
        return pairs, "整理药水"

    # -- 卡牌奖励 ---------------------------------------------------------

    def _deck_stats(self, ctx):
        stats = {"aoe": 0, "scaling": 0, "block": 0, "size": 0, "attacks": 0}
        for entry in (ctx.master_deck or [])[:60]:
            feat = _safe_features(entry)
            if feat is None:
                continue
            stats["size"] += 1
            if _fb(feat, "is_aoe") and _fn(feat, "total_damage") > 0:
                stats["aoe"] += 1
            if (
                _fn(feat, "gain_strength")
                or _fn(feat, "gain_dexterity")
                or _fn(feat, "gain_focus")
            ):
                stats["scaling"] += 1
            if _fn(feat, "block") > 0:
                stats["block"] += 1
            if _fn(feat, "damage") > 0:
                stats["attacks"] += 1
        return stats

    def _deck_fit(self, feat, stats) -> float:
        if feat is None or not stats:
            return 0.0
        score = 0.0
        if (
            _fb(feat, "is_aoe")
            and _fn(feat, "total_damage") > 0
            and stats.get("aoe", 0) < 2
        ):
            score += 4.0
        if (
            _fn(feat, "gain_strength")
            or _fn(feat, "gain_dexterity")
            or _fn(feat, "gain_focus")
        ) and stats.get("scaling", 0) < 3:
            score += 3.5
        if _fn(feat, "block") > 0 and stats.get("block", 0) < 6:
            score += 1.8
        if _fn(feat, "draw") >= 2 and stats.get("size", 0) < 22:
            score += 1.2
        return score

    def _card_reward(self, ctx, observation, legal):
        takes = [a for a in legal if a.get("kind") == "card_take"]
        alternatives = [a for a in legal if a.get("kind") == "card_alternative"]
        if not takes and not alternatives:
            return None

        floor_key = (ctx.act_index, ctx.total_floor)
        already_skipped = floor_key in self._skipped_card_floors
        stats = self._deck_stats(ctx)
        rng = self._rng(observation, "card_reward")

        pairs = []
        best_take = None
        for action in takes:
            card = card_for_action(ctx, action)
            if not isinstance(card, dict):
                card = action.get("params") or {}
            feat = _safe_features(card)
            quality = _card_quality(feat) + self._deck_fit(feat, stats)
            quality += rng.uniform(-0.05, 0.05)
            best_take = quality if best_take is None else max(best_take, quality)
            pairs.append((action, quality))

        skip_action = None
        for action in alternatives:
            if _safe_classify(classify_card_alternative, action) == "skip":
                skip_action = action
            else:
                pairs.append((action, -25.0))

        baseline = best_take if best_take is not None else 0.0
        should_skip = already_skipped or best_take is None or baseline < -8.0

        if skip_action is not None:
            if should_skip:
                pairs.append((skip_action, baseline + 12.0))
                if not already_skipped:
                    self._skipped_card_floors.add(floor_key)
            else:
                pairs.append((skip_action, baseline - 12.0))

        if not pairs:
            return None
        return pairs, ("跳过本层卡牌" if should_skip else "择优取牌")

    # -- 通用奖励 ---------------------------------------------------------

    def _reward(self, ctx, observation, legal):
        takes = [a for a in legal if a.get("kind") == "reward_take"]
        skips = [
            a
            for a in legal
            if a.get("kind") == "reward_skip"
            or _safe_classify(classify_reward_action, a) == "skip"
        ]
        if not takes and not skips:
            return None

        floor_key = (ctx.act_index, ctx.total_floor)
        already_skipped = floor_key in self._skipped_card_floors
        has_slots = bool(ctx.open_potion_slots)

        pairs = []
        best = None
        for action in takes:
            params = action.get("params") or {}
            reward_type = str(params.get("type") or "").lower()
            if "gold" in reward_type:
                score = 32.0
            elif "relic" in reward_type:
                score = 48.0
            elif "potion" in reward_type:
                score = 20.0 if has_slots else -5.0
            elif "card" in reward_type:
                score = 14.0 if not already_skipped else -70.0
            elif "key" in reward_type or "special" in reward_type:
                score = 40.0
            else:
                score = 18.0
            best = score if best is None else max(best, score)
            pairs.append((action, score))

        for action in skips:
            pairs.append((action, 0.0))

        prefix = "领取奖励" if (best is not None and best > 0) else "跳过本层奖励"
        return pairs, prefix

    # -- 商店 -------------------------------------------------------------

    def _removable_count(self, ctx) -> int:
        count = 0
        for entry in ctx.master_deck or []:
            feat = _safe_features(entry)
            if feat is None:
                continue
            if _fb(feat, "is_curse_or_status"):
                count += 1
                continue
            rarity = str(getattr(feat, "rarity", "") or "").lower()
            if (
                rarity == "basic"
                and _fn(feat, "energy_cost") <= 1.0
                and _fn(feat, "total_damage") <= 6.0
                and _fn(feat, "block") <= 5.0
            ):
                count += 1
        return count

    def _shop_item_score(self, ctx, action, params, entry, stats) -> float:
        entry_type = str(params.get("entryType") or entry or "").lower()
        score = 0.0
        if (
            "removal" in entry_type
            or entry_type == "card_removal"
            or "remove" in entry_type
        ):
            score = 26.0 if self._removable_count(ctx) > 0 else -10.0
        elif "relic" in entry_type:
            score = 34.0
        elif "potion" in entry_type:
            score = 14.0 if ctx.open_potion_slots else -12.0
        elif "card" in entry_type:
            card = card_for_action(ctx, action)
            feat = _safe_features(card if isinstance(card, dict) else params)
            score = _card_quality(feat) + self._deck_fit(feat, stats)
            score = max(-25.0, min(score, 40.0))
        else:
            score = 6.0

        cost = _num(params.get("cost"), 0.0)
        score -= cost * 0.035
        if cost > 0 and cost > _num(ctx.gold) * 0.7:
            score -= 4.0
        return score

    def _shop(self, ctx, observation, legal):
        buys = [a for a in legal if a.get("kind") == "shop_buy"]
        leaves = [a for a in legal if a.get("kind") == "shop_leave"]
        if not buys and not leaves:
            return None

        floor_key = (ctx.act_index, ctx.total_floor)
        tried = self._shop_tried.setdefault(floor_key, {})
        gold = _num(ctx.gold)
        stats = self._deck_stats(ctx)

        pairs = []
        for action in buys:
            params = action.get("params") or {}
            entry = _safe_classify(
                classify_shop_action, action, str(params.get("entryType") or "")
            )
            cost = _num(params.get("cost"), 0.0)
            if cost > gold:
                pairs.append((action, -200.0 - cost))
                continue
            score = self._shop_item_score(ctx, action, params, entry, stats)
            if tried.get(_action_key(action), 0) >= 1:
                score -= 60.0
            pairs.append((action, score))

        for action in leaves:
            pairs.append((action, 0.0))

        best = max((score for _, score in pairs), default=0.0)
        return pairs, ("购买关键物资" if best > 3.0 else "离开商店")

    # -- 地图 -------------------------------------------------------------

    def _map_weights(self, ctx):
        ratio = _num(ctx.hp_ratio, 1.0)
        gold = _num(ctx.gold)
        deck_size = len(ctx.master_deck or [])
        weights = {
            "Monster": 1.0,
            "Elite": 1.6,
            "RestSite": 3.0,
            "Shop": 2.0,
            "Treasure": 3.2,
            "Unknown": 1.5,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        if ratio < 0.45:
            weights["RestSite"] = 6.0
            weights["Elite"] = 0.4
            weights["Monster"] = 0.7
            weights["Unknown"] = 0.8
        elif ratio < 0.70:
            weights["RestSite"] = 4.0
            weights["Elite"] = 1.2
        if gold >= 150:
            weights["Shop"] = 3.5
        if deck_size >= 18 and ratio >= 0.70:
            weights["Elite"] = 2.6
        if deck_size < 14:
            weights["Monster"] = 1.4
            weights["Elite"] = 1.0
        return weights

    def _node_bonus(self, ctx, node_type) -> float:
        kind = str(node_type or "")
        ratio = _num(ctx.hp_ratio, 1.0)
        if kind == "RestSite":
            return 4.0 if ratio < 0.55 else 1.0
        if kind == "Elite":
            return 3.0 if ratio >= 0.70 else -6.0
        if kind == "Treasure":
            return 3.5
        if kind == "Shop":
            return 2.5 if _num(ctx.gold) >= 120 else 0.5
        if kind == "Unknown":
            return 1.5 if ratio >= 0.5 else -0.5
        if kind == "Monster":
            return 0.5
        return 0.0

    def _map(self, ctx, observation, legal):
        moves = [a for a in legal if a.get("kind") == "map_go"]
        if not moves:
            return None

        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        weights = self._map_weights(ctx)
        low_hp = _num(ctx.hp_ratio, 1.0) < 0.5

        pairs = []
        for action in moves:
            params = action.get("params") or {}
            col = _integer(params.get("col"), -1)
            row = _integer(params.get("row"), -1)
            node_type = str(params.get("type") or "")
            score = self._node_bonus(ctx, node_type)
            if graph is not None and col >= 0 and row >= 0:
                try:
                    score += _num(graph.best_path_score(col, row, weights)) * 8.0
                except Exception:
                    pass
                if low_hp:
                    try:
                        distance = graph.distance_to_next(col, row, "RestSite")
                        if distance is not None:
                            score += max(0.0, 6.0 - float(distance))
                    except Exception:
                        pass
            pairs.append((action, score))
        return pairs, "选择路线"

    # -- 营火 -------------------------------------------------------------

    def _upgrade_value(self, ctx) -> float:
        deck = ctx.master_deck or []
        unupgraded = 0
        for entry in deck[:40]:
            feat = _safe_features(entry)
            if feat is None:
                continue
            if not _fb(feat, "upgraded") and not _fb(feat, "is_curse_or_status"):
                unupgraded += 1
        return min(6.0, unupgraded * 0.6)

    def _rest(self, ctx, observation, legal):
        choices = [a for a in legal if a.get("kind") == "rest_choose"]
        if not choices:
            return None

        hp = _num(ctx.hp)
        max_hp = max(_num(ctx.max_hp), 1.0)
        ratio = hp / max_hp
        missing = max(0.0, max_hp - hp)

        pairs = []
        for action in choices:
            params = action.get("params") or {}
            text = _text_of(
                params, ("title", "name", "description", "renderedDesc", "id")
            )
            lower = text.lower()
            kind = _safe_classify(classify_rest_action, action)

            score = 0.0
            is_rest = (
                "rest" in kind
                or "heal" in kind
                or "rest" in lower
                or "heal" in lower
                or "休息" in text
                or "回复" in text
                or "治疗" in text
            )
            is_upgrade = (
                "smith" in kind
                or "upgrade" in kind
                or "smith" in lower
                or "upgrade" in lower
                or "锻造" in text
                or "升级" in text
            )
            if is_rest:
                score = min(missing, 30.0) * 1.1 + (16.0 if ratio < 0.55 else 1.0)
            if is_upgrade:
                candidate = 20.0 + self._upgrade_value(ctx)
                if ratio < 0.40:
                    candidate -= 12.0
                score = max(score, candidate) if is_rest else candidate
            if "dig" in kind or "dig" in lower:
                score = max(score, 12.0)
            if score == 0.0:
                score = 5.0
            pairs.append((action, score))

        return pairs, ("低血休息" if ratio < 0.55 else "锻造升级")

    # -- 事件 -------------------------------------------------------------

    def _event(self, ctx, observation, legal):
        choices = [a for a in legal if a.get("kind") == "event_choose"]
        others = [a for a in legal if a.get("kind") != "event_choose"]
        if not choices:
            return None

        floor_key = (ctx.act_index, ctx.total_floor)
        tried = self._event_tried.setdefault(floor_key, {})
        hp = max(_num(ctx.hp), 1.0)

        pairs = []
        for action in choices:
            params = action.get("params") or {}
            text = _text_of(
                params, ("title", "name", "description", "renderedDesc", "id", "prompt")
            )
            eff = _safe_effect(text)
            score = 0.0
            if eff is not None:
                score += _fn(eff, "max_hp_gain") * 3.0
                score += _fn(eff, "obtain_relic") * 9.0
                score += _fn(eff, "obtain_potion") * 2.0
                score += _fn(eff, "obtain_card") * 3.0
                score += _fn(eff, "gold_gain") * 0.35
                score += _fn(eff, "upgrade_card") * 2.0
                score += _fn(eff, "remove_card") * 2.5
                score += _fn(eff, "heal") * 0.5
                score -= _fn(eff, "hp_loss") * 0.7
                score -= _fn(eff, "max_hp_loss") * 3.5
                score -= _fn(eff, "gold_loss") * 0.3
                score -= _fn(eff, "curse_risk") * 7.0
                if _fn(eff, "hp_loss") + _fn(eff, "max_hp_loss") >= hp:
                    score -= 45.0
            if tried.get(_action_key(action), 0) >= 1:
                score -= 35.0
            pairs.append((action, score))

        for action in others:
            pairs.append((action, -15.0))

        return pairs, "事件抉择"

    # -- 宝箱 / 幕间 ------------------------------------------------------

    def _treasure(self, ctx, observation, legal):
        opens = [a for a in legal if a.get("kind") == "treasure_open"]
        if not opens:
            return None
        pairs = [(a, 10.0) for a in opens]
        for action in legal:
            if action.get("kind") != "treasure_open":
                pairs.append((action, -10.0))
        return pairs, "开启宝箱"

    def _act(self, ctx, observation, legal):
        proceeds = [a for a in legal if a.get("kind") == "act_proceed"]
        if not proceeds:
            return None
        pairs = [(a, 10.0) for a in proceeds]
        for action in legal:
            if action.get("kind") != "act_proceed":
                pairs.append((action, -10.0))
        return pairs, "推进下一幕"

    def _generic(self, ctx, observation, legal):
        pairs = []
        for action in legal:
            kind = str(action.get("kind") or "")
            score = 1.0
            if kind in ("reward_skip", "shop_leave", "end_turn"):
                score = 0.5
            elif kind == "drop_potion":
                score = -20.0
            pairs.append((action, score))
        return pairs, "常规推进"

    # -- 选择界面 ---------------------------------------------------------

    def _selection(self, observation, scope) -> AgentDecision:
        scope = scope if isinstance(scope, dict) else {}
        candidates = [
            c
            for c in (scope.get("candidates") or [])
            if isinstance(c, dict) and isinstance(c.get("index"), int)
        ]
        if not candidates:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=bool(scope.get("allowEmpty", False)),
                summary="无候选，直接跳过",
            )

        prompt = str(scope.get("prompt") or "")
        screen = str(scope.get("screen") or "")
        intent = _safe_classify(classify_selection_intent, scope)
        haystack = "{} {} {}".format(prompt, screen, intent).lower()

        low_bias_keys = (
            "弃置",
            "丢弃",
            "discard",
            "消耗",
            "exhaust",
            "移除",
            "remove",
            "删去",
            "失去",
            "lose",
            "销毁",
            "delete",
            "burn",
            "transmute",
            "变形",
        )
        low_bias = any(key in haystack for key in low_bias_keys)

        ctx = None
        try:
            ctx = extract_context(observation)
        except Exception:
            ctx = None
        stats = self._deck_stats(ctx) if ctx is not None else {}

        rng = self._rng(observation, "selection_" + str(scope.get("selectionId") or ""))
        scored = []
        for candidate in candidates:
            feat = _safe_features(candidate)
            quality = _card_quality(feat)
            if ctx is not None:
                quality += self._deck_fit(feat, stats) * 0.5
            quality += rng.uniform(-0.01, 0.01)
            scored.append((candidate["index"], quality))

        if low_bias:
            scored.sort(key=lambda pair: (pair[1], pair[0]))
        else:
            scored.sort(key=lambda pair: (-pair[1], pair[0]))

        ranked = [index for index, _ in scored]

        minimum = _integer(scope.get("min"), 1)
        maximum = _integer(scope.get("max"), max(minimum, 1))
        take_all = (not low_bias) and maximum > minimum
        prefer_min = not take_all

        summary = "弃弱" if low_bias else "取强"
        summary = "{}：{} 张".format(summary, len(ranked))
        return make_selection_decision(
            scope,
            ranked,
            prefer_cancel=False,
            prefer_min=prefer_min,
            summary=summary,
        )

    # -- HUD 描述 ---------------------------------------------------------

    def _describe(self, ctx, action) -> str:
        try:
            kind = action.get("kind")
            params = action.get("params") or {}
            if kind == "play_card":
                card = card_for_action(ctx, action)
                name = ""
                if isinstance(card, dict):
                    name = str(card.get("name") or card.get("id") or "")
                target = target_enemy_for_action(ctx, action)
                target_name = ""
                if isinstance(target, dict):
                    target_name = str(target.get("name") or target.get("id") or "")
                out = "打出《{}》".format(name or "卡牌")
                if target_name:
                    out += "→{}".format(target_name)
                return out
            if kind == "end_turn":
                return "结束回合"
            if kind == "use_potion":
                return "使用药水"
            if kind == "drop_potion":
                return "丢弃药水"
            if kind == "card_take":
                return "拿取《{}》".format(
                    params.get("name") or params.get("id") or "卡牌"
                )
            if kind == "card_alternative":
                return "跳过卡牌"
            if kind == "reward_take":
                return "领取{}".format(params.get("type") or "奖励")
            if kind == "reward_skip":
                return "跳过奖励"
            if kind == "shop_buy":
                return "购买{}".format(
                    params.get("title")
                    or params.get("id")
                    or params.get("entryType")
                    or "商品"
                )
            if kind == "shop_leave":
                return "离开商店"
            if kind == "map_go":
                return "前往{}".format(params.get("type") or "节点")
            if kind == "rest_choose":
                return "营火·{}".format(
                    params.get("title")
                    or params.get("name")
                    or params.get("id")
                    or "休息"
                )
            if kind == "event_choose":
                return "事件·{}".format(
                    params.get("title")
                    or params.get("name")
                    or params.get("id")
                    or "选项"
                )
            if kind == "treasure_open":
                return "开启宝箱"
            if kind == "act_proceed":
                return "进入下一幕"
            return str(kind or "动作")
        except Exception:
            return ""


ALGORITHMS = {
    "necrobinder_a0_claude_opus_5_5": (
        lambda params: NecrobinderA0Bot(),
        {
            "display_name": "亡灵A0 · Claude-Opus-5.5",
            "family": "Necrobinder-A0",
            "color": "#a78bfa",
            "version": "1.0.0",
            "description": (
                "亡灵 A0 骨仆控场流：让 Osty 顶伤害换取回合节奏，"
                "Doom 只在敌方血线进入结算窗口时加注；"
                "血量低于 45% 时路线强烈偏向营火，营火按血线在休息与锻造之间切换。"
            ),
        },
    ),
}
