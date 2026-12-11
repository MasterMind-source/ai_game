"""猎手 A0 决策机器人（Silent-A0 · Claude-Sonnet-5.5）。

角色 SILENT / 升华 A0：
- 起始 70 HP，无先天战后回复，蛇之戒首回合多抽两张；
- 中和 0 费施虚弱，生存者格挡并触发弃牌选择；
- 主要收益来自毒伤滚雪球、小刀铺场、虚弱 + 敏捷的高效防御。

所有动作决策统一通过 ``choose_action(..., scored=[(action, score), ...])`` 返回，
在合法动作 >= 3 时给出三个互不相同的候选，按分数降序、被选动作置首。
"""

from __future__ import annotations

import math
from typing import Any

from sl2_arena.agents.base import AgentDecision
from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_selection_intent,
    classify_shop_action,
    effective_hp,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)

# --------------------------------------------------------------------------- #
# 常量与工具
# --------------------------------------------------------------------------- #


def _norm(text: Any) -> str:
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def _num(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(out):
        return default
    return out


_POSITIVE_HINTS = (
    "选择",
    "获得",
    "加入",
    "升级",
    "复制",
    "启用",
    "choose",
    "add",
    "gain",
    "upgrade",
    "copy",
    "pick",
    "obtain",
)

_NEGATIVE_HINTS = (
    "弃置",
    "丢弃",
    "消耗",
    "移除",
    "失去",
    "放逐",
    "discard",
    "exhaust",
    "remove",
    "lose",
)

# 猎手高价值卡牌（键为 _norm 处理后的 id / name）
_CARD_PRIORITY = {
    "wraithform": 9.6,
    "afterimage": 9.0,
    "noxiousfumes": 8.6,
    "corpseexplosion": 8.5,
    "footwork": 8.0,
    "envenom": 7.6,
    "welllaidplans": 7.5,
    "legsweep": 7.5,
    "terror": 7.0,
    "adrenaline": 7.0,
    "dash": 7.0,
    "catalyst": 7.0,
    "bouncingflask": 7.0,
    "diediedie": 7.0,
    "toolsofthetrade": 6.6,
    "backflip": 6.6,
    "deadlypoison": 6.5,
    "bladedance": 6.5,
    "burst": 6.5,
    "predator": 6.5,
    "alloutattack": 6.5,
    "phantasmalkiller": 6.0,
    "accuracy": 6.0,
    "acrobatics": 6.0,
    "skewer": 6.0,
    "suckerpunch": 6.0,
    "sneakystrike": 5.6,
    "daggerthrow": 5.5,
    "calculatedgamble": 5.5,
    "riddlewithholes": 5.5,
    "unload": 5.5,
    "bullettime": 5.5,
    "infiniteblades": 5.5,
    "dodgeandroll": 5.5,
    "poisonedstab": 5.5,
    "nightmare": 5.5,
    "cloakanddagger": 5.0,
    "blur": 5.0,
    "bane": 5.0,
    "finisher": 5.0,
    "choke": 5.0,
    "endlessagony": 5.0,
    "malaise": 5.0,
    "stormofsteel": 5.0,
    "grandfinale": 5.0,
    "quickslash": 5.0,
    "escapeplan": 4.5,
    "reflex": 4.5,
    "tactician": 4.5,
    "flechettes": 4.5,
    "expertise": 4.5,
    "alchemize": 4.0,
    "doppelganger": 4.0,
    "distraction": 3.5,
    "deflect": 3.5,
    "slice": 3.5,
    "setup": 3.0,
    "concentrate": 3.0,
    "prepared": 2.5,
    "strike": 0.5,
    "defend": 1.0,
}

_NODE_LABELS = {
    "monster": "怪物",
    "elite": "精英",
    "restsite": "营火",
    "rest": "营火",
    "shop": "商店",
    "treasure": "宝箱",
    "unknown": "未知",
    "event": "事件",
    "boss": "首领",
    "secondboss": "第二首领",
}


# --------------------------------------------------------------------------- #
# 机器人
# --------------------------------------------------------------------------- #


class SilentA0ClaudeSonnet55Bot(BaseArenaBot):
    """SILENT A0 策略机器人：毒伤 + 小刀 + 虚弱敏捷的均衡构建。"""

    MAX_CANDIDATES = 3

    # ------------------------------------------------------------------ 状态
    def on_run_start(self, seed: str) -> None:
        self._reset_state(seed)

    def _reset_state(self, seed: str) -> None:
        self._seed = str(seed or "")
        # 已被跳过的卡牌奖励，键为 (actIndex, totalFloor)
        self._skipped_card_rewards = set()
        # 当前商店已尝试过的条目 handle，防止非推进循环
        self._shop_touches = {}
        # 当前事件已尝试过的选项 handle，防止非推进循环
        self._event_touches = {}

    def _ensure_state(self) -> None:
        if not hasattr(self, "_skipped_card_rewards"):
            self._reset_state(getattr(self, "_seed", "") or "")

    @staticmethod
    def _legal(observation: dict) -> list:
        actions = observation.get("legalActions") or []
        return [action for action in actions if isinstance(action, dict)]

    @staticmethod
    def _screen_key(ctx) -> tuple:
        return (
            int(_num(getattr(ctx, "act_index", 0), 0.0)),
            int(_num(getattr(ctx, "total_floor", 0), 0.0)),
        )

    # ------------------------------------------------------------- 统一结算
    def _decide_with(self, observation, pairs, summary_fn, thinking="", on_choose=None):
        """按评分降序给出至多三个互不相同的候选，并返回被选动作。"""
        self._ensure_state()
        clean = []
        for item in pairs:
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                continue
            action, score = item
            if not isinstance(action, dict):
                continue
            clean.append([action, _num(score, 0.0)])
        if not clean:
            return safe_fallback_decision(observation, reason="没有可用动作，安全兜底")

        clean.sort(
            key=lambda pair: (
                -pair[1],
                str(pair[0].get("handle") or ""),
                int(_num(pair[0].get("actionId"), 0.0)),
            )
        )

        ordered = []
        previous = None
        for action, value in clean:
            if previous is not None and value >= previous:
                value = previous - 1e-4
            previous = value
            ordered.append((action, value))

        top = ordered[: self.MAX_CANDIDATES]
        chosen = top[0][0]

        if on_choose is not None:
            try:
                on_choose(chosen)
            except Exception:
                pass

        try:
            summary = str(summary_fn(chosen, top) or "")
        except Exception:
            summary = ""
        if not summary:
            summary = "按综合评分执行最优动作。"

        return choose_action(chosen, summary=summary, thinking=thinking, scored=top)

    # ---------------------------------------------------------------- 战斗
    def _incoming(self, ctx) -> int:
        try:
            return max(0, int(_num(total_incoming_damage(ctx.living_enemies), 0.0)))
        except Exception:
            return 0

    def decide_combat(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="战斗无可用动作")

            incoming = self._incoming(ctx)
            pairs = []
            card_scores = []
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind == "play_card":
                    value = self._score_play(ctx, action, incoming)
                    card_scores.append(value)
                    pairs.append((action, value))
                elif kind == "use_potion":
                    pairs.append((action, self._score_potion(ctx, action)))
                elif kind == "end_turn":
                    pairs.append((action, None))
                elif kind == "drop_potion":
                    pairs.append((action, -3.0))
                else:
                    pairs.append((action, self._generic_score(ctx, action)))

            best_card = max(card_scores, default=-99.0)
            end_turn_base = 3.4 if best_card <= 1.6 else 0.9
            filled = [
                (action, end_turn_base if score is None else score)
                for action, score in pairs
            ]

            return self._decide_with(
                observation,
                filled,
                lambda chosen, top: self._combat_summary(ctx, chosen, incoming),
            )
        except Exception:
            return safe_fallback_decision(observation, reason="战斗决策兜底")

    def _score_play(self, ctx, action, incoming) -> float:
        card = None
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = None
        if not isinstance(card, dict):
            return 0.2

        try:
            feats = parse_card_features(card)
        except Exception:
            return 1.0

        if feats.unplayable:
            return -40.0

        damage = _num(feats.total_damage, 0.0)
        block = _num(feats.block, 0.0)
        draw = _num(feats.draw, 0.0)
        if feats.is_curse_or_status and damage <= 0 and block <= 0 and draw <= 0:
            return -20.0

        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        living = list(getattr(ctx, "living_enemies", ()) or ())
        score = 0.4

        # 伤害与斩杀
        if damage > 0:
            if feats.is_aoe:
                effective = damage * min(3, max(1, len(living)))
            else:
                effective = damage
            score += min(effective, 45.0) * 1.05
            if _num(feats.hits, 1.0) >= 3:
                score += 1.0
            if isinstance(target, dict):
                hp = max(0.0, _num(effective_hp(target), 0.0))
                if damage >= hp:
                    if len(living) <= 1 and not feats.is_aoe:
                        score += 180.0
                    elif not feats.is_aoe:
                        score += 65.0
                    else:
                        score += 45.0

        # 格挡只按“真正需要的量”计价
        if block > 0:
            need = max(0.0, float(incoming) - _num(getattr(ctx, "block", 0), 0.0))
            if need > 0:
                score += min(block, need) * 1.25 + max(0.0, block - need) * 0.2
            else:
                score += block * 0.22

        # 减益与毒
        poison = _num(feats.apply_poison, 0.0)
        if poison > 0:
            bonus = poison * 2.1
            if isinstance(target, dict) and _num(target.get("hp"), 0.0) >= 40:
                bonus *= 1.25
            if _num(getattr(ctx, "turn", 0), 0.0) <= 2:
                bonus *= 1.15
            score += bonus
        if _num(feats.apply_vulnerable, 0.0) > 0:
            score += _num(feats.apply_vulnerable, 0.0) * 1.5
        if _num(feats.apply_weak, 0.0) > 0:
            score += _num(feats.apply_weak, 0.0) * (1.7 if incoming > 0 else 0.7)

        # 资源与成长
        turn = _num(getattr(ctx, "turn", 0), 0.0)
        if draw > 0:
            score += draw * 2.0
        if _num(feats.energy_gain, 0.0) > 0:
            score += _num(feats.energy_gain, 0.0) * 5.5
        if _num(feats.star_gain, 0.0) > 0:
            score += _num(feats.star_gain, 0.0) * 1.0
        if _num(feats.heal, 0.0) > 0:
            score += _num(feats.heal, 0.0) * 1.4
        if _num(feats.gain_dexterity, 0.0) > 0:
            score += _num(feats.gain_dexterity, 0.0) * max(1.2, 3.6 - 0.35 * turn)
        if _num(feats.gain_strength, 0.0) > 0:
            score += _num(feats.gain_strength, 0.0) * max(1.0, 4.6 - 0.45 * turn)
        if _num(feats.gain_focus, 0.0) > 0:
            score += _num(feats.gain_focus, 0.0) * 3.0

        # 费用效率
        cost = 0.0 if feats.is_x_cost else _num(feats.energy_cost, 0.0)
        if cost > 0:
            score -= cost * 1.0
        else:
            score += 0.5
        if feats.exhausts:
            score -= 0.7
        card_type = str(feats.card_type or "").lower()
        if "power" in card_type or "能力" in card_type:
            if turn <= 4:
                score += 2.5

        return score

    def _score_potion(self, ctx, action) -> float:
        desc = self._potion_desc(ctx, action)
        effect = None
        try:
            effect = parse_effect_text(desc)
        except Exception:
            effect = None

        value = 0.0
        if effect is not None:
            value += _num(effect.damage, 0.0) * 1.0
            value += _num(effect.block, 0.0) * 0.8
            value += _num(effect.heal, 0.0) * 1.2
            value += _num(effect.draw, 0.0) * 1.0
            value += _num(effect.energy_gain, 0.0) * 2.0
            value += _num(effect.aoe, 0.0) * 4.0

        if value <= 0:
            value = 4.0

        room = str(getattr(ctx, "room_type", "") or "").lower()
        encounter = str(getattr(ctx, "encounter_id", "") or "").lower()
        urgent = (
            _num(getattr(ctx, "hp_ratio", 1.0), 1.0) <= 0.5
            or room in ("boss", "elite")
            or "boss" in encounter
        )
        if not urgent:
            return value * 0.12
        return value * 1.1 + 0.5

    @staticmethod
    def _potion_desc(ctx, action) -> str:
        params = action.get("params") or {}
        desc = str(params.get("renderedDesc") or params.get("description") or "")
        if desc:
            return desc
        slot = params.get("slot")
        if slot is None:
            slot = params.get("index")
        for potion in getattr(ctx, "potions", ()) or ():
            if not isinstance(potion, dict) or potion.get("empty"):
                continue
            if slot is not None and potion.get("slot") == slot:
                return str(potion.get("renderedDesc") or "")
        return ""

    def _combat_summary(self, ctx, chosen, incoming) -> str:
        kind = str(chosen.get("kind") or "")
        if kind == "play_card":
            card = None
            try:
                card = card_for_action(ctx, chosen)
            except Exception:
                card = None
            if not isinstance(card, dict):
                card = {}
            name = str(card.get("name") or card.get("id") or "卡牌")
            if incoming > 0:
                return f"打出《{name}》，本回合需应对 {incoming} 点来袭伤害。"
            return f"打出《{name}》，推进输出节奏。"
        if kind == "use_potion":
            return "饮下药水控场，优先化解当前威胁。"
        if kind == "end_turn":
            return "手牌收益已尽，结束回合保留节奏。"
        if kind == "drop_potion":
            return "丢弃低价值药水腾出栏位。"
        return "执行最优战斗动作。"

    # ---------------------------------------------------------------- 选牌
    def decide_card_reward(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="选牌无可用动作")

            profile = self._deck_profile(ctx)
            takes = []
            alternatives = []
            for action in actions:
                if str(action.get("kind") or "") == "card_take":
                    card = None
                    try:
                        card = card_for_action(ctx, action)
                    except Exception:
                        card = None
                    if not isinstance(card, dict):
                        card = action.get("params") or {}
                    value = self._card_value(card) + self._deck_need_bonus(
                        card, profile
                    )
                    if profile["total"] >= 26:
                        value -= 1.5
                    cost = _num(card.get("energyCost"), 0.0)
                    if 0 < cost <= 1:
                        value += 0.4
                    takes.append((action, value))
                else:
                    alternatives.append(action)

            best_value = max((value for _, value in takes), default=-99.0)
            skip_mode = best_value < 3.4 and profile["total"] >= 18

            pairs = list(takes)
            for action in alternatives:
                kind = ""
                try:
                    kind = str(classify_card_alternative(action) or "").lower()
                except Exception:
                    kind = ""
                if "skip" in kind or "跳过" in kind or "leave" in kind:
                    pairs.append((action, 20.0 if skip_mode else best_value - 1.2))
                elif "reroll" in kind or "重" in kind:
                    pairs.append((action, 2.0 if skip_mode else best_value - 3.0))
                else:
                    pairs.append((action, 0.5))

            if not pairs:
                return safe_fallback_decision(observation, reason="选牌无可选项")

            key = self._screen_key(ctx)

            def _mark(chosen):
                if str(chosen.get("kind") or "") == "card_take":
                    return
                kind = ""
                try:
                    kind = str(classify_card_alternative(chosen) or "").lower()
                except Exception:
                    kind = ""
                if "skip" in kind or "跳过" in kind:
                    self._skipped_card_rewards.add(key)

            return self._decide_with(
                observation,
                pairs,
                lambda chosen, top: self._card_reward_summary(ctx, chosen, skip_mode),
                on_choose=_mark,
            )
        except Exception:
            return safe_fallback_decision(observation, reason="选牌决策兜底")

    def _card_reward_summary(self, ctx, chosen, skip_mode) -> str:
        if str(chosen.get("kind") or "") != "card_take":
            if skip_mode:
                return "卡牌收益不足当前牌组曲线，跳过本次选牌。"
            return "放弃本次选牌。"
        card = None
        try:
            card = card_for_action(ctx, chosen)
        except Exception:
            card = None
        if not isinstance(card, dict):
            card = {}
        name = str(card.get("name") or card.get("id") or "卡牌")
        return f"选取《{name}》补强牌组。"

    # ---------------------------------------------------------------- 奖励
    def decide_reward(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="奖励无可用动作")

            pairs = []
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind == "reward_skip":
                    pairs.append((action, 0.4))
                elif kind == "reward_take":
                    pairs.append((action, self._reward_take_score(ctx, action)))
                else:
                    pairs.append((action, self._generic_score(ctx, action)))

            return self._decide_with(
                observation,
                pairs,
                lambda chosen, top: self._reward_summary(ctx, chosen),
            )
        except Exception:
            return safe_fallback_decision(observation, reason="奖励决策兜底")

    def _reward_take_score(self, ctx, action) -> float:
        params = action.get("params") or {}
        ptype = str(params.get("type") or params.get("rewardType") or "").lower()
        key = self._screen_key(ctx)
        if "card" in ptype:
            if key in self._skipped_card_rewards:
                return -60.0
            return 6.0
        if "gold" in ptype:
            return 9.0
        if "relic" in ptype:
            return 10.0
        if "potion" in ptype:
            return 7.5 if getattr(ctx, "open_potion_slots", ()) else 4.0
        if "key" in ptype or "blue" in ptype:
            return 6.5
        if "skip" in ptype:
            return 0.2
        return 5.0

    def _reward_summary(self, ctx, chosen) -> str:
        if str(chosen.get("kind") or "") == "reward_skip":
            return "本房间奖励已取尽，跳过剩余选项继续推进。"
        params = chosen.get("params") or {}
        ptype = str(params.get("type") or params.get("rewardType") or "").lower()
        label = "奖励"
        if "card" in ptype:
            label = "卡牌奖励"
        elif "gold" in ptype:
            label = "金币"
        elif "relic" in ptype:
            label = "遗物"
        elif "potion" in ptype:
            label = "药水"
        return f"领取{label}，提升本次爬塔上限。"

    # ---------------------------------------------------------------- 地图
    def decide_map(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="地图无可选节点")

            graph = None
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None
            weights = self._map_weights(ctx)

            pairs = []
            for action in actions:
                params = action.get("params") or {}
                node_type = str(params.get("type") or "")
                score = 3.0 + self._node_value(ctx, node_type)
                col = params.get("col")
                row = params.get("row")
                if graph is not None and isinstance(col, int) and isinstance(row, int):
                    try:
                        score += (
                            _num(graph.best_path_score(col, row, weights), 0.0) * 0.9
                        )
                    except Exception:
                        pass
                pairs.append((action, score))

            return self._decide_with(
                observation,
                pairs,
                lambda chosen, top: self._map_summary(ctx, chosen),
            )
        except Exception:
            return safe_fallback_decision(observation, reason="地图决策兜底")

    def _map_weights(self, ctx) -> dict:
        hp = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
        gold = _num(getattr(ctx, "gold", 0), 0.0)
        return {
            "Monster": 1.0,
            "Elite": 1.7 if hp > 0.6 else -2.0,
            "RestSite": 1.6 if hp < 0.6 else 0.9,
            "Shop": 1.2 if gold >= 120 else 0.4,
            "Treasure": 1.1,
            "Unknown": 1.0,
            "Boss": 0.6,
            "SecondBoss": 0.5,
        }

    def _node_value(self, ctx, node_type: str) -> float:
        key = _norm(node_type)
        hp = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
        gold = _num(getattr(ctx, "gold", 0), 0.0)
        if key in ("elite", "精英"):
            return 2.2 if hp > 0.6 else -5.0
        if key in ("restsite", "rest", "campfire", "休整", "营火"):
            return 3.2 if hp < 0.55 else 1.0
        if key in ("shop", "商店"):
            return 2.4 if gold >= 120 else 0.6
        if key in ("treasure", "宝箱"):
            return 2.2
        if key in ("monster", "combat", "怪物"):
            return 1.4
        if key in ("unknown", "event", "未知"):
            return 1.6
        if key in ("boss", "secondboss", "首领"):
            return 2.8
        return 0.8

    def _map_summary(self, ctx, chosen) -> str:
        params = chosen.get("params") or {}
        node_type = str(params.get("type") or "")
        label = _NODE_LABELS.get(_norm(node_type), node_type or "节点")
        hp = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
        if hp < 0.5:
            return f"前往{label}，优先寻找回复与安全路线。"
        return f"前往{label}，在收益与风险之间取平衡。"

    # ---------------------------------------------------------------- 商店
    def decide_shop(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="商店无可用动作")

            key = self._screen_key(ctx)
            touched = self._shop_touches.setdefault(key, set())
            profile = self._deck_profile(ctx)

            buys = []
            leaves = []
            for action in actions:
                kind = ""
                try:
                    kind = str(classify_shop_action(action) or "")
                except Exception:
                    kind = ""
                if kind == "leave" or str(action.get("kind") or "") == "shop_leave":
                    leaves.append(action)
                    continue
                params = action.get("params") or {}
                entry = str(params.get("entryType") or "").lower()
                cost = _num(params.get("cost"), 0.0)
                value = self._shop_entry_value(ctx, action, entry, profile, cost)
                handle = str(action.get("handle") or "")
                if handle and handle in touched:
                    value -= 12.0
                buys.append((action, value))

            best_buy = max((value for _, value in buys), default=-99.0)
            leave_score = 1.2 if best_buy > 3.0 else 6.0
            pairs = list(buys)
            for action in leaves:
                pairs.append((action, leave_score))

            if not pairs:
                return safe_fallback_decision(observation, reason="商店无可执行动作")

            def _mark(chosen):
                if str(chosen.get("kind") or "") == "shop_leave":
                    return
                touched.add(str(chosen.get("handle") or ""))

            return self._decide_with(
                observation,
                pairs,
                lambda chosen, top: self._shop_summary(ctx, chosen),
                on_choose=_mark,
            )
        except Exception:
            return safe_fallback_decision(observation, reason="商店决策兜底")

    def _shop_entry_value(self, ctx, action, entry, profile, cost) -> float:
        gold = _num(getattr(ctx, "gold", 0), 0.0)

        if entry == "card":
            card = None
            try:
                card = card_for_action(ctx, action)
            except Exception:
                card = None
            if not isinstance(card, dict):
                card = action.get("params") or {}
            value = self._card_value(card) * 0.75
            feats = None
            try:
                feats = parse_card_features(card)
            except Exception:
                feats = None
            if feats is not None:
                if profile["attacks"] < 8 and (
                    _num(feats.total_damage, 0.0) > 0
                    or _num(feats.apply_poison, 0.0) > 0
                ):
                    value += 1.5
                if profile["block"] < 5 and _num(feats.block, 0.0) > 0:
                    value += 1.0
            if value < 3.0:
                value = -1.0
        elif entry == "relic":
            value = 7.0
        elif entry == "potion":
            value = 3.2 if getattr(ctx, "open_potion_slots", ()) else -6.0
        elif entry == "card_removal":
            removable = profile["curses"] + profile["basics"]
            value = 8.5 if removable > 0 else -5.0
        else:
            value = 1.0

        remain = gold - cost
        value -= max(0.0, 70.0 - remain) * 0.04
        if cost <= 0:
            value += 0.5
        return value

    def _shop_summary(self, ctx, chosen) -> str:
        if str(chosen.get("kind") or "") == "shop_leave":
            return "商店无高性价比条目，保留金币离店。"
        params = chosen.get("params") or {}
        entry = str(params.get("entryType") or "").lower()
        if entry == "card":
            title = str(
                params.get("title") or params.get("name") or params.get("id") or "卡牌"
            )
            return f"购入《{title}》强化牌组。"
        if entry == "relic":
            return "购入遗物，获取长期被动收益。"
        if entry == "potion":
            return "补充药水，为精英或首领战留后手。"
        if entry == "card_removal":
            return "付费删卡，压缩牌组提升稳定性。"
        return "购入当前性价比最高的商品。"

    # ---------------------------------------------------------------- 营火
    def decide_rest(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="营火无可用动作")

            profile = self._deck_profile(ctx)
            hp = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
            pairs = []
            for action in actions:
                kind = ""
                try:
                    kind = str(classify_rest_action(action) or "").lower()
                except Exception:
                    kind = ""
                if not kind:
                    kind = str((action.get("params") or {}).get("id") or "").lower()

                if "rest" in kind or "heal" in kind or "休息" in kind:
                    score = 12.0 - hp * 10.0
                elif (
                    "smith" in kind
                    or "upgrade" in kind
                    or "锻造" in kind
                    or "升级" in kind
                ):
                    score = 9.0 if hp > 0.55 else 2.0
                    if profile["total"] > 0 and profile["upgrades"] >= profile["total"]:
                        score -= 6.0
                elif "leave" in kind or "proceed" in kind:
                    score = 0.3
                else:
                    score = 1.0
                pairs.append((action, score))

            return self._decide_with(
                observation,
                pairs,
                lambda chosen, top: self._rest_summary(ctx, chosen),
            )
        except Exception:
            return safe_fallback_decision(observation, reason="营火决策兜底")

    def _rest_summary(self, ctx, chosen) -> str:
        kind = ""
        try:
            kind = str(classify_rest_action(chosen) or "").lower()
        except Exception:
            kind = ""
        if "rest" in kind or "heal" in kind or "休息" in kind:
            return "营火休息，恢复生命以换取后续路线容错。"
        if "smith" in kind or "upgrade" in kind or "锻造" in kind or "升级" in kind:
            return "营火锻造，升级关键牌提升长期输出与防御。"
        return "完成营火交互并继续推进。"

    # ---------------------------------------------------------------- 事件
    def decide_event(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="事件无可用动作")

            key = self._screen_key(ctx)
            touched = self._event_touches.setdefault(key, set())
            event = observation.get("event") or {}
            base_text = " ".join(
                str(event.get(field) or "")
                for field in ("title", "description", "name")
            )

            pairs = []
            for action in actions:
                params = action.get("params") or {}
                text = " ".join(
                    [
                        base_text,
                        str(params.get("title") or ""),
                        str(params.get("description") or ""),
                        str(params.get("renderedDesc") or ""),
                    ]
                )
                effect = None
                try:
                    effect = parse_effect_text(text)
                except Exception:
                    effect = None

                score = 1.0
                if effect is not None:
                    score += _num(effect.max_hp_gain, 0.0) * 2.2
                    score -= _num(effect.max_hp_loss, 0.0) * 3.0
                    score -= _num(effect.hp_loss, 0.0) * 1.2
                    score += _num(effect.heal, 0.0) * 0.15
                    score += _num(effect.gold_gain, 0.0) * 0.05
                    score -= _num(effect.gold_loss, 0.0) * 0.05
                    score += _num(effect.remove_card, 0.0) * 3.0
                    score += _num(effect.upgrade_card, 0.0) * 2.0
                    score += _num(effect.obtain_relic, 0.0) * 4.0
                    score += _num(effect.obtain_potion, 0.0) * 0.8
                    score += _num(effect.obtain_card, 0.0) * 0.6
                    score -= _num(effect.curse_risk, 0.0) * 6.0

                lowered = text.lower()
                if _num(getattr(ctx, "hp_ratio", 1.0), 1.0) < 0.4 and (
                    "失去" in text or "lose" in lowered
                ):
                    score -= 5.0
                if _num(getattr(ctx, "gold", 0), 0.0) < 60 and (
                    "金币" in text and "失去" in text
                ):
                    score -= 2.0

                handle = str(action.get("handle") or "")
                if handle and handle in touched:
                    score -= 10.0
                pairs.append((action, score))

            def _mark(chosen):
                touched.add(str(chosen.get("handle") or ""))

            return self._decide_with(
                observation,
                pairs,
                lambda chosen, top: self._event_summary(ctx, event, chosen),
                on_choose=_mark,
            )
        except Exception:
            return safe_fallback_decision(observation, reason="事件决策兜底")

    def _event_summary(self, ctx, event, chosen) -> str:
        params = chosen.get("params") or {}
        title = str(
            params.get("title") or params.get("name") or event.get("title") or "选项"
        )
        return f"事件选择「{title}」，按期望收益与血量风险权衡。"

    # ------------------------------------------------------------ 宝箱/幕间
    def decide_treasure(self, observation: dict) -> AgentDecision:
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="宝箱无可用动作")
            pairs = []
            for action in actions:
                kind = str(action.get("kind") or "")
                pairs.append((action, 12.0 if kind == "treasure_open" else 1.0))
            return self._decide_with(
                observation,
                pairs,
                lambda chosen, top: "开启宝箱，获取遗物或金币收益。",
            )
        except Exception:
            return safe_fallback_decision(observation, reason="宝箱决策兜底")

    def decide_act(self, observation: dict) -> AgentDecision:
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="幕间无可用动作")
            pairs = []
            for action in actions:
                kind = str(action.get("kind") or "")
                pairs.append((action, 12.0 if kind == "act_proceed" else 1.0))
            return self._decide_with(
                observation,
                pairs,
                lambda chosen, top: "进入下一幕，继续推进爬塔路线。",
            )
        except Exception:
            return safe_fallback_decision(observation, reason="幕间决策兜底")

    # ---------------------------------------------------------------- 通用
    def decide_other(self, observation: dict) -> AgentDecision:
        try:
            actions = self._legal(observation)
            scope = observation.get("selectionScope")
            if not actions:
                if scope:
                    return self.decide_selection(observation, scope)
                return safe_fallback_decision(observation, reason="无合法动作")

            ctx = extract_context(observation)
            pairs = [(action, self._generic_score(ctx, action)) for action in actions]
            return self._decide_with(
                observation,
                pairs,
                lambda chosen, top: "执行当前阶段的最优交互。",
            )
        except Exception:
            return safe_fallback_decision(observation, reason="通用决策兜底")

    def _generic_score(self, ctx, action) -> float:
        kind = str(action.get("kind") or "")
        if kind == "play_card":
            return self._score_play(ctx, action, self._incoming(ctx))
        if kind == "use_potion":
            return self._score_potion(ctx, action)
        if kind == "end_turn":
            return 0.9
        if kind == "drop_potion":
            return -3.0
        if kind in ("treasure_open", "act_proceed"):
            return 12.0
        if kind == "map_go":
            node_type = str((action.get("params") or {}).get("type") or "")
            return 3.0 + self._node_value(ctx, node_type)
        if kind == "reward_take":
            return self._reward_take_score(ctx, action)
        if kind == "reward_skip":
            return 0.4
        if kind == "card_take":
            card = None
            try:
                card = card_for_action(ctx, action)
            except Exception:
                card = None
            if not isinstance(card, dict):
                card = action.get("params") or {}
            return self._card_value(card)
        if kind == "card_alternative":
            return 1.0
        if kind == "shop_buy":
            return 1.0
        if kind == "shop_leave":
            return 2.0
        if kind == "rest_choose":
            return 2.0
        if kind == "event_choose":
            return 1.5
        return 0.5

    # ---------------------------------------------------------------- 选择
    def decide_selection(self, observation: dict, scope) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            fallback_scope = observation.get("selectionScope") or {}
            real_scope = scope if isinstance(scope, dict) and scope else fallback_scope
            return self._select(ctx, real_scope)
        except Exception:
            return safe_fallback_decision(observation, reason="选择阶段兜底")

    def _select(self, ctx, scope) -> AgentDecision:
        scope = scope if isinstance(scope, dict) else {}
        candidates = [
            candidate
            for candidate in (scope.get("candidates") or [])
            if isinstance(candidate, dict) and isinstance(candidate.get("index"), int)
        ]
        if not candidates:
            if scope.get("allowEmpty") or scope.get("cancelable"):
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=True,
                    summary="没有可选项，取消本次选择。",
                )
            return safe_fallback_decision(
                getattr(ctx, "observation", {}) or {},
                reason="选择范围为空",
            )

        prompt = str(scope.get("prompt") or "")
        intent = ""
        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:
            intent = ""
        screen = str(scope.get("screen") or "")
        blob = (prompt + " " + intent).lower()

        low_mode = self._is_disposal_selection(screen, blob)

        entries = [
            (candidate, self._selection_value(ctx, candidate))
            for candidate in candidates
        ]
        if low_mode:
            entries.sort(key=lambda item: (item[1], item[0]["index"]))
        else:
            entries.sort(key=lambda item: (-item[1], item[0]["index"]))
        ranked = [item[0]["index"] for item in entries]

        need = int(_num(scope.get("min"), 0.0))
        take = max(1, need)
        if low_mode:
            summary = f"弃置/消耗价值最低的 {take} 张牌，保住关键牌。"
        else:
            summary = f"从 {len(candidates)} 个选项中选取价值最高的 {take} 张。"

        return make_selection_decision(
            scope,
            ranked,
            prefer_cancel=False,
            prefer_min=True,
            summary=summary,
            thinking="按卡牌价值排序后按上下界提交。",
        )

    @staticmethod
    def _is_disposal_selection(screen: str, blob: str) -> bool:
        negative = any(hint in blob for hint in _NEGATIVE_HINTS)
        positive = any(hint in blob for hint in _POSITIVE_HINTS)
        if negative and not positive:
            return True
        if positive and not negative:
            return False
        if negative and positive:
            return (
                "弃置" in blob
                or "discard" in blob
                or "消耗" in blob
                or "exhaust" in blob
                or "移除" in blob
            )
        return False

    def _selection_value(self, ctx, candidate: dict) -> float:
        cards = candidate.get("cards")
        if isinstance(cards, list) and cards:
            values = [
                self._card_value(card) for card in cards if isinstance(card, dict)
            ]
            if values:
                return sum(values) / len(values)
            return 0.0
        return self._card_value(candidate)

    # ------------------------------------------------------------ 卡牌估值
    def _card_value(self, card: Any) -> float:
        if not isinstance(card, dict):
            return 0.0

        key = _norm(card.get("id") or card.get("name") or "")
        value = _CARD_PRIORITY.get(key, 0.0)

        feats = None
        try:
            feats = parse_card_features(card)
        except Exception:
            feats = None

        if feats is not None:
            value += min(_num(feats.total_damage, 0.0), 24.0) * 0.22
            value += min(_num(feats.block, 0.0), 24.0) * 0.24
            value += _num(feats.apply_poison, 0.0) * 0.8
            value += _num(feats.apply_weak, 0.0) * 0.45
            value += _num(feats.apply_vulnerable, 0.0) * 0.5
            value += _num(feats.draw, 0.0) * 0.7
            value += _num(feats.energy_gain, 0.0) * 1.5
            value += _num(feats.star_gain, 0.0) * 0.3
            value += _num(feats.gain_dexterity, 0.0) * 1.0
            value += _num(feats.gain_strength, 0.0) * 0.7
            value += _num(feats.gain_focus, 0.0) * 1.0
            value += _num(feats.heal, 0.0) * 0.5
            cost = 0.0 if feats.is_x_cost else _num(feats.energy_cost, 0.0)
            if cost > 0:
                value -= cost * 0.55
            if feats.is_curse_or_status:
                value -= 14.0
            if feats.unplayable:
                value -= 6.0

        rarity = str(card.get("rarity") or "").lower()
        if rarity in ("rare", "稀有"):
            value += 1.4
        elif rarity in ("uncommon", "罕见"):
            value += 0.7

        return value

    def _deck_need_bonus(self, card: Any, profile: dict) -> float:
        try:
            feats = parse_card_features(card)
        except Exception:
            return 0.0
        bonus = 0.0
        if profile["attacks"] < 8 and (
            _num(feats.total_damage, 0.0) > 0 or _num(feats.apply_poison, 0.0) > 0
        ):
            bonus += 1.6
        if profile["block"] < 5 and _num(feats.block, 0.0) > 0:
            bonus += 1.2
        if profile["poison"] < 2 and _num(feats.apply_poison, 0.0) > 0:
            bonus += 1.0
        if feats.is_curse_or_status:
            bonus -= 3.0
        return bonus

    def _deck_profile(self, ctx) -> dict:
        attacks = 0
        skills = 0
        powers = 0
        block_cards = 0
        poison_cards = 0
        curses = 0
        basics = 0
        upgrades = 0
        total = 0

        for card in getattr(ctx, "master_deck", ()) or ():
            if not isinstance(card, dict):
                continue
            total += 1

            key = _norm(card.get("id") or card.get("name") or "")
            if key in ("strike", "defend"):
                basics += 1

            card_type = str(card.get("type") or card.get("cardType") or "").lower()
            if "attack" in card_type or "攻击" in card_type:
                attacks += 1
            elif "skill" in card_type or "技能" in card_type:
                skills += 1
            elif "power" in card_type or "能力" in card_type:
                powers += 1

            try:
                feats = parse_card_features(card)
            except Exception:
                feats = None
            if feats is not None:
                if _num(feats.block, 0.0) > 0:
                    block_cards += 1
                if _num(feats.apply_poison, 0.0) > 0:
                    poison_cards += 1
                if feats.is_curse_or_status:
                    curses += 1

            if card.get("upgraded") or _num(card.get("upgrade"), 0.0) > 0:
                upgrades += 1

        return {
            "total": total,
            "attacks": attacks,
            "skills": skills,
            "powers": powers,
            "block": block_cards,
            "poison": poison_cards,
            "curses": curses,
            "basics": basics,
            "upgrades": upgrades,
        }


ALGORITHMS = {
    "silent_a0_claude_sonnet_5_5": (
        lambda params: SilentA0ClaudeSonnet55Bot(),
        {
            "display_name": "猎手A0 · Claude-Sonnet-5.5",
            "family": "Silent-A0",
            "color": "#c084fc",
            "version": "1.0.0",
            "description": (
                "猎手 A0 策略：毒伤滚雪球与小刀铺场双线，虚弱配敏捷做高效防御，"
                "按血量与金币动态选择路线，优先高效格挡、关键升级与基础牌移除。"
            ),
        },
    ),
}
