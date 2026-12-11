"""储君（REGENT）A0 决策机器人。

算法 ID：regent_a0_claude_sonnet_5_5

角色特化要点
------------
* 角色 / 升格：REGENT，Ascension 0，起始遗物「君权神授」在开局提供星辰。
* 战斗经济：星辰是与能量并列的第二资源，只有在能量用尽或需要斩杀时才消耗星辰；
  能量优先换「伤害 / 有效格挡」，剩余能量再换抽牌与成长。
* 成长计划：前两回合优先铺力量 / 专注 / 锻造类成长；「君王之刃」类符文随战斗回合数
  线性升值，长战斗（精英、Boss）中额外加权。
* 路线偏好：血量 > 70% 主动找精英，< 45% 抓休息点并回避精英，金币 > 250 时优先商店。
* 治疗 / 删牌：休息点血量低于 55% 休息，否则锻造升级；商店优先删除诅咒，其次买遗物。
* 消耗品策略：只在「本回合会被打死」或「药水能直接斩杀」时使用，普通战斗尽量保留。
* 选牌屏意图：弃置 / 消耗 / 移除类选最差；升级类选最优；获得类选质量最高。

所有动作决策统一走 ``choose_action(action, summary=..., scored=[(action, score), ...])``，
候选按分数降序，且在合法动作 >= 3 时给出 3 个互不相同的候选。
"""

from __future__ import annotations

from typing import Any, Iterable

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_reward_action,
    classify_rest_action,
    classify_selection_intent,
    classify_shop_action,
    deterministic_rng,
    effective_hp,
    enemy_incoming_damage,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)

ALGO_ID = "regent_a0_claude_sonnet_5_5"

_COMBAT_KINDS = ("play_card", "end_turn", "use_potion", "drop_potion")
_DISCARD_HINTS = (
    "discard",
    "exhaust",
    "remove",
    "transform",
    "lose",
    "destroy",
    "弃",
    "消耗",
    "移除",
    "失去",
    "销毁",
    "转化",
)
_UPGRADE_HINTS = ("upgrade", "smith", "improve", "升级", "锻造", "强化")
_REST_HINTS = ("rest", "heal", "休息", "恢复", "回复")
_SMITH_HINTS = ("smith", "upgrade", "锻造", "升级", "强化")


# --------------------------------------------------------------------------- #
# 数值工具
# --------------------------------------------------------------------------- #
def _num(value: Any, default: float = 0.0) -> float:
    """把任意 observation 字段安全地转成有限浮点数。"""
    if value is None:
        return default
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if out != out:  # NaN
        return default
    if out in (float("inf"), float("-inf")):
        return default
    return out


def _clamp(value: float, low: float, high: float) -> float:
    if value < low:
        return low
    if value > high:
        return high
    return value


def _action_id(action: Any) -> int:
    if isinstance(action, dict):
        aid = action.get("actionId")
        if isinstance(aid, int):
            return aid
    return 1 << 30


def _action_blob(action: Any) -> str:
    """把动作参数拼成可检索的小写文本。"""
    if not isinstance(action, dict):
        return ""
    params = action.get("params") or {}
    if not isinstance(params, dict):
        return str(action.get("kind") or "").lower()
    parts = [str(action.get("kind") or "")]
    for key in (
        "id",
        "name",
        "title",
        "type",
        "cardType",
        "entryType",
        "renderedDesc",
        "description",
    ):
        val = params.get(key)
        if val is not None:
            parts.append(str(val))
    return " ".join(parts).lower()


def _as_card(card: Any) -> dict:
    if isinstance(card, dict):
        return card
    if isinstance(card, str):
        return {"renderedDesc": card, "name": card}
    return {}


# --------------------------------------------------------------------------- #
# Bot
# --------------------------------------------------------------------------- #
class RegentA0Bot(BaseArenaBot):
    """储君 A0 启发式机器人。"""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        try:
            super().__init__(*args, **kwargs)
        except TypeError:
            try:
                super().__init__()
            except Exception:
                pass
        except Exception:
            pass
        self._seed = ""
        self._skipped_card_rewards: set[tuple[int, int]] = set()
        self._shop_seen: set[tuple[int, int, str]] = set()
        self._event_seen: set[tuple[int, int, str]] = set()

    # ------------------------------------------------------------------ #
    # 生命周期
    # ------------------------------------------------------------------ #
    def on_run_start(self, seed: str) -> None:
        self._seed = seed or ""
        self._skipped_card_rewards = set()
        self._shop_seen = set()
        self._event_seen = set()
        try:
            super().on_run_start(seed)
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    # 通用决策收尾
    # ------------------------------------------------------------------ #
    def _rank(
        self,
        scored: Iterable[tuple[dict, float]],
        observation: dict | None = None,
        limit: int = 3,
    ) -> list[tuple[dict, float]]:
        """去重、按分数降序取前 N 个合法动作。"""
        best: dict[int, tuple[float, dict]] = {}
        for item in scored or ():
            try:
                action, score = item
            except (TypeError, ValueError):
                continue
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if not isinstance(aid, int):
                continue
            val = _num(score, 0.0)
            prev = best.get(aid)
            if prev is None or val > prev[0]:
                best[aid] = (val, action)
        if not best:
            return []

        jitter: dict[int, float] = {}
        try:
            seq = 0
            if isinstance(observation, dict):
                seq = int(_num(observation.get("decisionSeq"), 0))
            rng = deterministic_rng(self._seed, seq, "rank")
            for aid in best:
                jitter[aid] = rng.random()
        except Exception:
            jitter = {}

        ordered = sorted(
            best.items(),
            key=lambda kv: (-kv[1][0], jitter.get(kv[0], 0.0), kv[0]),
        )
        out: list[tuple[dict, float]] = []
        for aid, (val, action) in ordered[: max(1, limit)]:
            out.append((action, round(val, 4)))
        return out

    def _record_choice(self, ctx, action: dict) -> None:
        """登记已选动作，用于防止商店 / 事件 / 选牌屏反复空转。"""
        kind = str(action.get("kind") or "")
        params = action.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        key = (
            int(_num(getattr(ctx, "act_index", 0))),
            int(_num(getattr(ctx, "total_floor", 0))),
        )
        try:
            if kind == "shop_buy":
                sig = str(params.get("id") or params.get("entryType") or kind)
                self._shop_seen.add((key[0], key[1], sig))
            elif kind == "event_choose":
                sig = str(
                    params.get("id")
                    or params.get("index")
                    or params.get("title")
                    or kind
                )
                self._event_seen.add((key[0], key[1], sig))
            elif str(getattr(ctx, "awaiting", "")) == "card" and kind != "card_take":
                # 任何在选牌屏「不拿牌」的选择都意味着拒绝该次卡牌奖励，
                # 否则 reward_take(CardReward) 会再次打开同一屏，形成死循环。
                self._skipped_card_rewards.add(key)
        except Exception:
            pass

    def _finish(self, ctx, scored, summary_fn, thinking: str = ""):
        observation = getattr(ctx, "observation", {}) or {}
        ranked = self._rank(scored, observation)
        if not ranked:
            return safe_fallback_decision(observation, "无可用候选，安全兜底")
        action = ranked[0][0]
        try:
            summary = summary_fn(action) if callable(summary_fn) else str(summary_fn)
        except Exception:
            summary = "按局面评分选择"
        if not isinstance(summary, str) or not summary.strip():
            summary = "按局面评分选择"
        try:
            self._record_choice(ctx, action)
        except Exception:
            pass
        try:
            return choose_action(
                action,
                summary=summary,
                thinking=thinking,
                scored=tuple(ranked),
            )
        except Exception:
            return safe_fallback_decision(observation, summary)

    # ------------------------------------------------------------------ #
    # 卡牌估值
    # ------------------------------------------------------------------ #
    def _card_quality_raw(self, card: Any) -> float:
        card = _as_card(card)
        try:
            f = parse_card_features(card)
        except Exception:
            return 0.0

        if f.unplayable or f.is_curse_or_status:
            return -18.0

        score = 0.0
        dmg = _num(f.total_damage)
        if dmg > 0:
            score += min(dmg, 26.0) * 0.55
            if f.is_aoe:
                score += 6.0
        score += min(_num(f.block), 20.0) * 0.45
        score += _num(f.apply_vulnerable) * 2.6
        score += _num(f.apply_weak) * 2.4
        score += _num(f.apply_poison) * 2.2
        score += _num(f.gain_strength) * 5.0
        score += _num(f.gain_dexterity) * 4.0
        score += _num(f.gain_focus) * 4.5
        score += _num(f.star_gain) * 1.6
        score += _num(f.draw) * 1.3
        score += _num(f.energy_gain) * 3.2
        score += min(_num(f.heal), 20.0) * 0.8

        cost = _num(f.energy_cost)
        if cost > 0:
            score -= cost * 1.45
        score -= _num(f.star_cost) * 1.2
        if f.is_x_cost:
            score += 1.5
        if f.exhausts:
            score -= 1.6
        if f.ethereal:
            score -= 1.0
        if f.retains:
            score += 1.2
        if f.innate:
            score += 1.0

        ctype = str(f.card_type or "").lower()
        if ctype.startswith("power"):
            score += 3.5
        rarity = str(f.rarity or "").lower()
        if "rare" in rarity:
            score += 4.5
        elif "uncommon" in rarity:
            score += 2.0
        if f.upgraded:
            score += 0.6
        if f.has_enchantment:
            score += 1.5
        if f.has_affliction:
            score -= 1.5

        text = " ".join(
            str(card.get(k) or "") for k in ("name", "renderedDesc", "description")
        )
        low = text.lower()
        if "forge" in low or "锻造" in text or "铸造" in text:
            score += 4.2
        if "sovereign" in low or "君王" in text or "王权" in text:
            score += 5.0
        if "star" in low or "星辰" in text or "星" in text:
            score += 0.9
        return score

    def _card_value(self, ctx, card: Any) -> float:
        score = self._card_quality_raw(card)
        try:
            deck_size = len(getattr(ctx, "master_deck", ()) or ())
        except Exception:
            deck_size = 0
        if deck_size < 12:
            score += 2.0
        elif deck_size > 30:
            score -= 1.5
        return score

    def _count_curses(self, ctx) -> int:
        total = 0
        for card in getattr(ctx, "master_deck", ()) or ():
            try:
                if parse_card_features(card).is_curse_or_status:
                    total += 1
            except Exception:
                continue
        return total

    def _count_unupgraded(self, ctx) -> int:
        total = 0
        for card in getattr(ctx, "master_deck", ()) or ():
            try:
                f = parse_card_features(card)
                if not f.upgraded and not f.is_curse_or_status:
                    total += 1
            except Exception:
                continue
        return total

    # ------------------------------------------------------------------ #
    # 战斗
    # ------------------------------------------------------------------ #
    def decide_combat(self, observation: dict):
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "战斗上下文解析失败")

        legal = observation.get("legalActions") or []
        if not legal:
            return safe_fallback_decision(observation, "战斗阶段无合法动作")

        kinds = {str(a.get("kind") or "") for a in legal if isinstance(a, dict)}
        if not kinds.intersection(_COMBAT_KINDS):
            return self.decide_other(observation)

        scored: list[tuple[dict, float]] = []
        for action in legal:
            if not isinstance(action, dict):
                continue
            try:
                scored.append((action, self._score_combat_action(ctx, action)))
            except Exception:
                scored.append((action, -5.0))
        return self._finish(ctx, scored, lambda a: self._combat_summary(ctx, a))

    def _score_combat_action(self, ctx, action: dict) -> float:
        kind = str(action.get("kind") or "")
        if kind == "play_card":
            return self._score_play(ctx, action)
        if kind == "end_turn":
            return self._score_end_turn(ctx)
        if kind == "use_potion":
            return self._score_potion(ctx, action)
        if kind == "drop_potion":
            return -80.0
        return -5.0

    def _score_play(self, ctx, action: dict) -> float:
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = None
        card = _as_card(card)
        if not card:
            return -60.0
        try:
            f = parse_card_features(card)
        except Exception:
            return -60.0
        if f.unplayable:
            return -70.0
        if f.is_curse_or_status:
            return -45.0

        targets = list(getattr(ctx, "hittable_enemies", ()) or ())
        living = list(getattr(ctx, "living_enemies", ()) or ())
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        incoming = _num(total_incoming_damage(living))
        score = 0.0

        # ---- 伤害 ----
        dmg = _num(f.total_damage)
        if dmg > 0:
            if f.is_aoe:
                aoe_val = 0.0
                for enemy in targets:
                    aoe_val += min(dmg, max(1.0, _num(effective_hp(enemy))))
                score += aoe_val * 1.02
            elif target is not None:
                hp = max(1.0, _num(effective_hp(target)))
                score += min(dmg, hp) + max(0.0, dmg - hp) * 0.20
            else:
                score += dmg * 0.90

            if target is not None:
                try:
                    if f.can_kill(target):
                        score += 40.0
                        if len(living) <= 1:
                            score += 30.0
                except Exception:
                    pass
                # 优先击杀高威胁目标
                score += min(_num(enemy_incoming_damage(target)), 24.0) * 0.28

        # ---- 格挡 ----
        block = _num(f.block)
        if block > 0:
            need = max(0.0, incoming - _num(getattr(ctx, "block", 0)))
            score += min(block, need) * 1.15
            score += max(0.0, block - need) * 0.22

        # ---- 减益 ----
        if f.apply_vulnerable:
            score += _num(f.apply_vulnerable) * (3.4 if len(targets) > 1 else 2.6)
        if f.apply_weak:
            score += _num(f.apply_weak) * (2.2 + min(incoming, 12.0) * 0.12)
        if f.apply_poison:
            score += _num(f.apply_poison) * 2.0

        # ---- 成长 / 资源 ----
        turn = int(_num(getattr(ctx, "turn", 1), 1))
        growth = (
            _num(f.gain_strength) * 5.5
            + _num(f.gain_dexterity) * 4.2
            + _num(f.gain_focus) * 4.6
        )
        if growth > 0:
            if turn <= 2:
                growth *= 1.25
            score += growth
        score += _num(f.star_gain) * 1.8
        score += _num(f.draw) * 1.4
        score += _num(f.energy_gain) * 3.0
        score += min(_num(f.heal), 20.0) * 0.9

        # ---- 费用 ----
        cost = _num(f.energy_cost)
        if cost > 0:
            score -= cost * 2.1
        star_cost = _num(f.star_cost)
        if star_cost > 0:
            score -= star_cost * 1.3
            if _num(getattr(ctx, "stars", 0)) - star_cost < 0:
                score -= 6.0
        if f.exhausts:
            score -= 1.2

        return score

    def _score_end_turn(self, ctx) -> float:
        player = (getattr(ctx, "observation", {}) or {}).get("player") or {}
        living = list(getattr(ctx, "living_enemies", ()) or ())
        try:
            unblocked = _num(unblocked_damage(player, living))
        except Exception:
            unblocked = 0.0
        hp = max(1.0, _num(getattr(ctx, "hp", 1.0)))

        if unblocked >= hp:
            return -400.0

        base = -1.5
        if unblocked > 0:
            base -= 18.0 * (unblocked / hp)
        if _num(getattr(ctx, "energy", 0)) <= 0:
            base += 22.0
        return base

    def _score_potion(self, ctx, action: dict) -> float:
        params = action.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        desc = str(params.get("renderedDesc") or params.get("description") or "")
        if not desc:
            pid = params.get("id") or params.get("potionId")
            for potion in getattr(ctx, "potions", ()) or ():
                if not isinstance(potion, dict):
                    continue
                if pid is not None and (
                    potion.get("id") == pid or potion.get("potionId") == pid
                ):
                    desc = str(potion.get("renderedDesc") or "")
                    break
        try:
            eff = parse_effect_text(desc or "")
        except Exception:
            eff = None

        player = (getattr(ctx, "observation", {}) or {}).get("player") or {}
        living = list(getattr(ctx, "living_enemies", ()) or ())
        try:
            unblocked = _num(unblocked_damage(player, living))
        except Exception:
            unblocked = 0.0
        hp = max(1.0, _num(getattr(ctx, "hp", 1.0)))
        hp_ratio = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)

        value = 0.0
        if eff is not None:
            value += _num(getattr(eff, "damage", 0)) * 1.0
            if _num(getattr(eff, "aoe", 0)) > 0:
                value += 5.0
            value += _num(getattr(eff, "block", 0)) * 1.0
            value += _num(getattr(eff, "heal", 0)) * 1.1
            value += _num(getattr(eff, "energy_gain", 0)) * 2.5
            value += _num(getattr(eff, "draw", 0)) * 1.2
            value += _num(getattr(eff, "obtain_relic", 0)) * 2.0
            value -= _num(getattr(eff, "hp_loss", 0)) * 1.5
            value -= _num(getattr(eff, "curse_risk", 0)) * 6.0

        if value <= 0:
            return -30.0

        danger = unblocked >= hp or hp_ratio < 0.35
        room = str(getattr(ctx, "room_type", "") or "")
        if danger:
            return value + 32.0
        if room in ("Elite", "Boss", "SecondBoss") and hp_ratio < 0.7:
            return value * 0.5 + 2.0
        return value * 0.15 - 8.0

    # ------------------------------------------------------------------ #
    # 卡牌奖励
    # ------------------------------------------------------------------ #
    def decide_card_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "选牌上下文解析失败")

        legal = observation.get("legalActions") or []
        if not legal:
            return safe_fallback_decision(observation, "选牌阶段无合法动作")

        scored: list[tuple[dict, float]] = []
        takes: list[float] = []
        for action in legal:
            if not isinstance(action, dict):
                continue
            if str(action.get("kind") or "") == "card_take":
                try:
                    card = card_for_action(ctx, action)
                except Exception:
                    card = None
                val = self._card_value(ctx, card)
                takes.append(val)
                scored.append((action, val))

        best = max(takes) if takes else -99.0
        deck_size = len(getattr(ctx, "master_deck", ()) or ())
        threshold = 3.6 + (1.2 if deck_size > 30 else 0.0)
        skip_score = 8.0 if best < threshold else -14.0

        for action in legal:
            if not isinstance(action, dict):
                continue
            if str(action.get("kind") or "") != "card_take":
                scored.append((action, skip_score))

        return self._finish(ctx, scored, lambda a: self._card_reward_summary(ctx, a))

    def _card_reward_summary(self, ctx, action: dict) -> str:
        kind = str(action.get("kind") or "")
        if kind == "card_take":
            try:
                card = _as_card(card_for_action(ctx, action))
            except Exception:
                card = {}
            name = str(card.get("name") or "该牌")
            return f"卡牌奖励选择 {name}，提升卡组质量"
        return "跳过该卡牌奖励，保持卡组精简"

    # ------------------------------------------------------------------ #
    # 奖励屏
    # ------------------------------------------------------------------ #
    def decide_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "奖励上下文解析失败")

        legal = observation.get("legalActions") or []
        if not legal:
            return safe_fallback_decision(observation, "奖励阶段无合法动作")

        key = (
            int(_num(getattr(ctx, "act_index", 0))),
            int(_num(getattr(ctx, "total_floor", 0))),
        )
        scored: list[tuple[dict, float]] = []
        for action in legal:
            if not isinstance(action, dict):
                continue
            try:
                scored.append((action, self._score_reward_action(ctx, action, key)))
            except Exception:
                scored.append((action, 0.0))
        return self._finish(ctx, scored, lambda a: self._reward_summary(ctx, a))

    def _score_reward_action(self, ctx, action: dict, key: tuple[int, int]) -> float:
        kind = str(action.get("kind") or "")
        params = action.get("params") or {}
        if not isinstance(params, dict):
            params = {}

        cls = ""
        try:
            cls = str(classify_reward_action(action) or "")
        except Exception:
            cls = ""
        if cls == "skip" or kind == "reward_skip":
            return 1.0

        if kind != "reward_take":
            return 0.0

        rtype = str(params.get("type") or "").lower()
        if "gold" in rtype:
            return 30.0
        if "relic" in rtype:
            return 62.0
        if "potion" in rtype:
            return 20.0 if getattr(ctx, "open_potion_slots", ()) else 2.0
        if "card" in rtype:
            if key in self._skipped_card_rewards:
                return -45.0
            return 46.0
        return 18.0

    def _reward_summary(self, ctx, action: dict) -> str:
        kind = str(action.get("kind") or "")
        if kind == "reward_skip":
            return "跳过该奖励，避免卡组膨胀"
        params = action.get("params") or {}
        rtype = str(params.get("type") or "奖励")
        return f"领取 {rtype}"

    # ------------------------------------------------------------------ #
    # 地图
    # ------------------------------------------------------------------ #
    def decide_map(self, observation: dict):
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "地图上下文解析失败")

        legal = observation.get("legalActions") or []
        if not legal:
            return safe_fallback_decision(observation, "地图阶段无合法动作")

        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        weights = self._map_weights(ctx)
        scored: list[tuple[dict, float]] = []
        for action in legal:
            if not isinstance(action, dict):
                continue
            if str(action.get("kind") or "") != "map_go":
                scored.append((action, -20.0))
                continue
            params = action.get("params") or {}
            if not isinstance(params, dict):
                params = {}
            node_type = str(params.get("type") or "")
            try:
                scored.append(
                    (
                        action,
                        self._score_map_node(ctx, graph, params, node_type, weights),
                    )
                )
            except Exception:
                scored.append((action, weights.get(node_type, 2.4)))
        return self._finish(ctx, scored, lambda a: self._map_summary(ctx, a))

    def _map_weights(self, ctx) -> dict[str, float]:
        hp_ratio = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
        gold = _num(getattr(ctx, "gold", 0))
        weights = {
            "Monster": 3.0,
            "Elite": 2.2,
            "RestSite": 3.2,
            "Shop": 2.0,
            "Treasure": 4.6,
            "Unknown": 3.2,
            "Boss": 1.0,
            "SecondBoss": 1.0,
        }
        if hp_ratio < 0.45:
            weights["RestSite"] += 5.0
            weights["Elite"] -= 3.0
            weights["Monster"] -= 1.2
        elif hp_ratio > 0.75:
            weights["Elite"] += 3.4
        if gold >= 250:
            weights["Shop"] += 3.0
        elif gold < 80:
            weights["Shop"] -= 1.5
        if int(_num(getattr(ctx, "act_index", 0))) >= 2:
            weights["Elite"] += 1.0
        return weights

    def _score_map_node(
        self, ctx, graph, params: dict, node_type: str, weights: dict
    ) -> float:
        score = _num(weights.get(node_type, 2.4), 2.4)
        col = params.get("col")
        row = params.get("row")

        if graph is not None and isinstance(col, int) and isinstance(row, int):
            try:
                look = _num(graph.best_path_score(col, row, weights))
                score += _clamp(look, -20.0, 45.0) * 0.25
            except Exception:
                pass
            if node_type == "RestSite":
                try:
                    dist = graph.distance_to_next(col, row, "RestSite")
                    if (
                        dist is not None
                        and _num(getattr(ctx, "hp_ratio", 1.0), 1.0) < 0.5
                    ):
                        score += max(0.0, 3.0 - _num(dist))
                except Exception:
                    pass

        hp_ratio = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
        if node_type == "Elite" and hp_ratio < 0.5:
            score -= 6.0
        if node_type == "Shop" and _num(getattr(ctx, "gold", 0)) < 60:
            score -= 2.0
        return score

    def _map_summary(self, ctx, action: dict) -> str:
        params = action.get("params") or {}
        node_type = str(params.get("type") or "未知节点")
        if node_type == "Elite":
            return "血量健康，主动挑战精英以获取遗物"
        if node_type == "RestSite":
            return "前往休息点，恢复血量或升级关键卡"
        if node_type == "Shop":
            return "前往商店，删除诅咒并补充资源"
        if node_type == "Treasure":
            return "前往宝箱，免费获取遗物"
        return f"前往 {node_type} 节点"

    # ------------------------------------------------------------------ #
    # 商店
    # ------------------------------------------------------------------ #
    def decide_shop(self, observation: dict):
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "商店上下文解析失败")

        legal = observation.get("legalActions") or []
        if not legal:
            return safe_fallback_decision(observation, "商店阶段无合法动作")

        gold = _num(getattr(ctx, "gold", 0))
        scored: list[tuple[dict, float]] = []
        for action in legal:
            if not isinstance(action, dict):
                continue
            try:
                scored.append((action, self._score_shop_action(ctx, action, gold)))
            except Exception:
                scored.append((action, 0.0))
        return self._finish(ctx, scored, lambda a: self._shop_summary(ctx, a))

    def _score_shop_action(self, ctx, action: dict, gold: float) -> float:
        kind = str(action.get("kind") or "")
        if kind == "shop_leave":
            return 0.0
        if kind != "shop_buy":
            return 0.0

        params = action.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        cost = _num(params.get("cost"))
        if cost > gold:
            return -120.0

        entry = str(params.get("entryType") or "other").lower()
        sig = (
            int(_num(getattr(ctx, "act_index", 0))),
            int(_num(getattr(ctx, "total_floor", 0))),
            str(params.get("id") or params.get("title") or entry),
        )
        if sig in self._shop_seen:
            return -60.0

        if entry == "card_removal":
            curses = self._count_curses(ctx)
            if curses > 0:
                score = 72.0
            elif len(getattr(ctx, "master_deck", ()) or ()) >= 18:
                score = 22.0
            else:
                score = 6.0
        elif entry == "relic":
            score = 46.0
            if _num(getattr(ctx, "hp_ratio", 1.0), 1.0) < 0.4:
                score -= 8.0
        elif entry == "potion":
            score = 14.0 if getattr(ctx, "open_potion_slots", ()) else -40.0
        elif entry == "card":
            try:
                card = card_for_action(ctx, action)
            except Exception:
                card = None
            score = self._card_value(ctx, card) * 1.25 if card else 8.0
        else:
            score = 5.0

        score -= cost * 0.05
        if gold - cost < 60:
            score -= 4.0
        return score

    def _shop_summary(self, ctx, action: dict) -> str:
        kind = str(action.get("kind") or "")
        if kind == "shop_leave":
            return "离开商店，保留金币用于后续路线"
        params = action.get("params") or {}
        entry = str(params.get("entryType") or "商品")
        try:
            cls = str(classify_shop_action(action) or entry)
        except Exception:
            cls = entry
        return f"购买 {cls}，补强卡组或移除废牌"

    # ------------------------------------------------------------------ #
    # 休息点
    # ------------------------------------------------------------------ #
    def decide_rest(self, observation: dict):
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "休息点上下文解析失败")

        legal = observation.get("legalActions") or []
        if not legal:
            return safe_fallback_decision(observation, "休息点无合法动作")

        hp_ratio = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
        unupgraded = self._count_unupgraded(ctx)

        scored: list[tuple[dict, float]] = []
        for action in legal:
            if not isinstance(action, dict):
                continue
            score = 8.0
            try:
                cls = str(classify_rest_action(action) or "")
            except Exception:
                cls = ""
            params = action.get("params") or {}
            if not isinstance(params, dict):
                params = {}
            blob = " ".join(
                [cls]
                + [
                    str(params.get(k) or "")
                    for k in ("id", "title", "name", "renderedDesc", "description")
                ]
            ).lower()

            if any(hint in blob for hint in _SMITH_HINTS):
                score = 16.0 if unupgraded > 0 else -15.0
            elif any(hint in blob for hint in _REST_HINTS):
                score = 42.0 if hp_ratio < 0.55 else 6.0
            scored.append((action, score))

        return self._finish(ctx, scored, lambda a: self._rest_summary(ctx, a))

    def _rest_summary(self, ctx, action: dict) -> str:
        hp_ratio = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
        try:
            cls = str(classify_rest_action(action) or "")
        except Exception:
            cls = ""
        if any(hint in cls.lower() for hint in _SMITH_HINTS):
            return "休息点锻造：升级关键卡，强化卡组上限"
        if hp_ratio < 0.55:
            return "休息点休息：回复血量，为后续战斗续航"
        return "休息点选择最优收益项"

    # ------------------------------------------------------------------ #
    # 事件
    # ------------------------------------------------------------------ #
    def decide_event(self, observation: dict):
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "事件上下文解析失败")

        legal = observation.get("legalActions") or []
        if not legal:
            return safe_fallback_decision(observation, "事件阶段无合法动作")

        scored: list[tuple[dict, float]] = []
        for action in legal:
            if not isinstance(action, dict):
                continue
            try:
                scored.append((action, self._score_event_action(ctx, action)))
            except Exception:
                scored.append((action, 1.0))
        return self._finish(ctx, scored, lambda a: self._event_summary(ctx, a))

    def _score_event_action(self, ctx, action: dict) -> float:
        kind = str(action.get("kind") or "")
        if kind != "event_choose":
            return 1.0

        params = action.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        text = " ".join(
            str(params.get(k) or "")
            for k in ("title", "name", "description", "renderedDesc")
        )
        sig = (
            int(_num(getattr(ctx, "act_index", 0))),
            int(_num(getattr(ctx, "total_floor", 0))),
            str(params.get("id") or params.get("index") or text[:40]),
        )
        if sig in self._event_seen:
            return -60.0

        try:
            eff = parse_effect_text(text or "")
        except Exception:
            return 4.0

        hp = max(1.0, _num(getattr(ctx, "hp", 1.0)))
        hp_loss = _num(getattr(eff, "hp_loss", 0))
        score = 4.0
        score += _num(getattr(eff, "max_hp_gain", 0)) * 6.0
        score -= _num(getattr(eff, "max_hp_loss", 0)) * 7.0
        score += _num(getattr(eff, "heal", 0)) * 1.0
        score -= hp_loss * 1.6
        score += _num(getattr(eff, "gold_gain", 0)) * 0.12
        score -= _num(getattr(eff, "gold_loss", 0)) * 0.10
        score += _num(getattr(eff, "obtain_relic", 0)) * 30.0
        score += _num(getattr(eff, "obtain_potion", 0)) * 5.0
        score += _num(getattr(eff, "obtain_card", 0)) * 6.0
        score += _num(getattr(eff, "upgrade_card", 0)) * 8.0
        score += _num(getattr(eff, "remove_card", 0)) * 7.0
        score -= _num(getattr(eff, "curse_risk", 0)) * 12.0
        score += _num(getattr(eff, "draw", 0)) * 0.5
        score += _num(getattr(eff, "energy_gain", 0)) * 1.0

        if hp_loss >= hp:
            score -= 100.0
        return score

    def _event_summary(self, ctx, action: dict) -> str:
        params = action.get("params") or {}
        title = str(params.get("title") or params.get("name") or "")
        if title:
            return f"事件选择「{title}」，按收益与风险评分取舍"
        return "事件选择收益最高、风险最低的分支"

    # ------------------------------------------------------------------ #
    # 宝箱 / 幕间
    # ------------------------------------------------------------------ #
    def decide_treasure(self, observation: dict):
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "宝箱上下文解析失败")

        legal = observation.get("legalActions") or []
        if not legal:
            return safe_fallback_decision(observation, "宝箱阶段无合法动作")

        scored: list[tuple[dict, float]] = []
        for action in legal:
            if not isinstance(action, dict):
                continue
            kind = str(action.get("kind") or "")
            scored.append((action, 40.0 if kind == "treasure_open" else 0.0))
        return self._finish(ctx, scored, lambda a: "开启宝箱，获取遗物")

    def decide_act(self, observation: dict):
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "幕间上下文解析失败")

        legal = observation.get("legalActions") or []
        if not legal:
            return safe_fallback_decision(observation, "幕间无合法动作")

        scored: list[tuple[dict, float]] = []
        for action in legal:
            if not isinstance(action, dict):
                continue
            kind = str(action.get("kind") or "")
            scored.append((action, 40.0 if kind == "act_proceed" else 0.0))
        act = int(_num(getattr(ctx, "act_index", 0)))
        return self._finish(ctx, scored, lambda a: f"推进到第 {act + 1} 幕后续路线")

    # ------------------------------------------------------------------ #
    # 兜底：其它任意阶段
    # ------------------------------------------------------------------ #
    def decide_other(self, observation: dict):
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "通用阶段上下文解析失败")

        legal = observation.get("legalActions") or []
        if not legal:
            return safe_fallback_decision(observation, "无合法动作，安全兜底")

        scored: list[tuple[dict, float]] = []
        for action in legal:
            if not isinstance(action, dict):
                continue
            kind = str(action.get("kind") or "")
            try:
                if kind == "play_card":
                    score = self._score_play(ctx, action)
                elif kind == "end_turn":
                    score = self._score_end_turn(ctx)
                elif kind == "use_potion":
                    score = self._score_potion(ctx, action)
                elif kind in ("treasure_open", "act_proceed"):
                    score = 24.0
                elif kind in ("reward_skip", "shop_leave"):
                    score = 1.0
                elif kind == "drop_potion":
                    score = -60.0
                elif kind == "map_go":
                    score = 12.0
                elif kind == "card_take":
                    try:
                        score = self._card_value(ctx, card_for_action(ctx, action))
                    except Exception:
                        score = 0.0
                elif kind == "event_choose":
                    score = self._score_event_action(ctx, action)
                elif kind == "rest_choose":
                    score = 10.0
                else:
                    score = 0.0
            except Exception:
                score = 0.0
            scored.append((action, score))

        return self._finish(ctx, scored, lambda a: "通用阶段按评分推进")

    # ------------------------------------------------------------------ #
    # 选择屏
    # ------------------------------------------------------------------ #
    def decide_selection(self, observation: dict, scope: dict | None = None):
        try:
            ctx = extract_context(observation)
        except Exception:
            ctx = None

        if not isinstance(scope, dict):
            scope = observation.get("selectionScope") or {}
        if not isinstance(scope, dict):
            scope = {}

        candidates = [c for c in (scope.get("candidates") or ()) if isinstance(c, dict)]
        if not candidates:
            return safe_fallback_decision(observation, "选择屏没有候选")

        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:
            intent = ""
        prompt = str(scope.get("prompt") or "")
        blob = (intent + " " + prompt).lower()
        discard_like = any(hint in blob for hint in _DISCARD_HINTS)
        upgrade_like = any(hint in blob for hint in _UPGRADE_HINTS)

        valued: list[tuple[int, float]] = []
        for cand in candidates:
            idx = cand.get("index")
            if not isinstance(idx, int):
                continue
            quality = (
                self._card_value(ctx, cand)
                if ctx is not None
                else self._card_quality_raw(cand)
            )
            if upgrade_like:
                quality = -quality
            valued.append((idx, quality))
        if not valued:
            return safe_fallback_decision(observation, "选择屏候选无有效索引")

        descending = upgrade_like or (not discard_like)
        valued.sort(key=lambda pair: (-pair[1] if descending else pair[1], pair[0]))
        ranked_indices = [idx for idx, _ in valued]

        min_count = int(_num(scope.get("min"), 0))
        max_raw = scope.get("max")
        max_count = (
            len(ranked_indices)
            if max_raw is None
            else int(_num(max_raw, len(ranked_indices)))
        )
        max_count = max(0, min(max_count, len(ranked_indices)))

        if discard_like or upgrade_like:
            want = max_count if max_count > 0 else min_count
        elif min_count >= 1:
            want = min_count
        else:
            want = 1 if max_count >= 1 else 0
        want = max(0, min(want, max_count))

        if want <= 0:
            allow_empty = bool(scope.get("allowEmpty"))
            cancelable = bool(scope.get("cancelable"))
            if allow_empty or cancelable:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=True,
                    prefer_min=True,
                    summary="放弃该选择，避免负面代价",
                )
            want = max(1, min_count)

        chosen = ranked_indices[:want]
        if not chosen:
            return safe_fallback_decision(observation, "选择屏无可用索引")

        if discard_like:
            summary = f"选择 {len(chosen)} 张最差卡牌进行处理"
        elif upgrade_like:
            summary = f"选择 {len(chosen)} 张最优卡牌进行升级"
        else:
            summary = f"选择 {len(chosen)} 张质量最高的卡牌"

        try:
            return make_selection_decision(
                scope,
                chosen,
                prefer_cancel=False,
                prefer_min=not (discard_like or upgrade_like),
                summary=summary,
            )
        except Exception:
            return safe_fallback_decision(observation, "选择屏决策失败")


# --------------------------------------------------------------------------- #
# 注册
# --------------------------------------------------------------------------- #
ALGORITHMS = {
    ALGO_ID: (
        lambda params: RegentA0Bot(),
        {
            "display_name": "储君A0 · Claude-Sonnet-5.5",
            "family": "Regent-A0",
            "color": "#c084fc",
            "version": "1.0.0",
            "description": (
                "储君 A0 专用启发式：把星辰视作与能量并列的第二资源，"
                "前两回合优先铺力量/专注/锻造成长，长战斗中君王之刃类卡牌随回合数升值；"
                "血量高于 70% 主动找精英，低于 45% 抓休息点并回避精英，"
                "金币充足时优先商店删诅咒、买遗物；"
                "药水只在致命威胁或可直接斩杀时使用；"
                "选牌屏按意图排序——弃置/消耗选最差、升级选最优、获得选最高质量，"
                "并对卡牌奖励跳过做 (act, floor) 记录，避免重复开启同一奖励屏。"
            ),
        },
    ),
}
