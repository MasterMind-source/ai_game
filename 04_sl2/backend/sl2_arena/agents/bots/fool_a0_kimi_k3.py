from __future__ import annotations

import math
from typing import Any

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    GameContext,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_selection_intent,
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


class FoolA0KimiK3Bot(BaseArenaBot):
    """愚者 A0 通用策略：Song Bow 起手，重视节奏、抽牌与低风险路线。"""

    def __init__(self) -> None:
        super().__init__()
        self._reset_state()

    def _reset_state(self) -> None:
        self._skipped_card_rewards: set[tuple[int, int]] = set()
        self._shop_signature: Any = None
        self._shop_attempted: set[Any] = set()
        self._event_signature: Any = None
        self._event_attempted: set[Any] = set()

    def on_run_start(self, seed: str) -> None:
        self._reset_state()

    def _decide(self, observation: dict) -> AgentDecision:
        try:
            return super()._decide(observation)
        except Exception:
            return self._safe_decision(observation, "决策异常，执行安全兜底")

    # ------------------------------------------------------------------
    # Generic helpers
    # ------------------------------------------------------------------

    def _finite(self, value: Any, default: float = 0.0) -> float:
        try:
            v = float(value)
            if math.isfinite(v):
                return v
        except Exception:
            pass
        return default

    def _action_identity(self, action: dict) -> Any:
        aid = action.get("actionId")
        if aid is not None:
            return ("id", aid)
        return (
            "sig",
            action.get("kind"),
            action.get("handle"),
            repr(action.get("params") or {}),
        )

    def _sort_key(self, action: dict) -> tuple:
        aid = action.get("actionId")
        if isinstance(aid, int):
            return (0, aid)
        return (1, repr(action))

    def _action_key(self, action: dict) -> Any:
        return (
            action.get("actionId"),
            action.get("kind"),
            action.get("handle"),
            repr(action.get("params") or {}),
        )

    def _screen_signature(
        self, ctx: GameContext, actions: list[dict], tag: str
    ) -> tuple:
        event = ctx.observation.get("event") or {}
        return (
            tag,
            ctx.awaiting,
            ctx.act_index,
            ctx.total_floor,
            ctx.room_type,
            event.get("id"),
            event.get("title"),
            tuple(sorted(repr(self._action_key(a)) for a in actions)),
        )

    def _rank(
        self, actions: list[dict], pairs: list[tuple[dict, float]]
    ) -> list[tuple[dict, float]]:
        by_key: dict[Any, tuple[dict, float]] = {}
        for action, score in pairs:
            if not isinstance(action, dict):
                continue
            by_key[self._action_identity(action)] = (
                action,
                self._finite(score),
            )
        for action in actions:
            if not isinstance(action, dict):
                continue
            key = self._action_identity(action)
            if key not in by_key:
                by_key[key] = (action, 0.0)
        ranked = list(by_key.values())
        ranked.sort(key=lambda p: (-p[1], self._sort_key(p[0])))
        return ranked

    def _decision_from_ranked(
        self, ranked: list[tuple[dict, float]], summary: str
    ) -> AgentDecision:
        if not ranked:
            return safe_fallback_decision({}, reason=summary or "无合法动作")
        top = ranked[:3] if len(ranked) >= 3 else ranked
        return choose_action(
            top[0][0],
            summary=summary,
            thinking="",
            scored=top,
        )

    def _finish_ranked(
        self, ctx: GameContext | None, ranked: list[tuple[dict, float]], prefix: str
    ) -> AgentDecision:
        if not ranked:
            return self._safe_decision(
                ctx.observation if ctx is not None else {}, "无可执行动作"
            )
        label = self._label(ranked[0][0], ctx)
        summary = f"{prefix}：{label}" if prefix else f"选择{label}"
        return self._decision_from_ranked(ranked, summary)

    def _pick(
        self,
        ctx: GameContext,
        actions: list[dict],
        pairs: list[tuple[dict, float]],
        prefix: str,
    ) -> AgentDecision:
        if not actions:
            return self._safe_decision(ctx.observation, prefix or "无可执行动作")
        ranked = self._rank(actions, pairs)
        return self._finish_ranked(ctx, ranked, prefix)

    def _safe_decision(self, observation: dict, reason: str) -> AgentDecision:
        try:
            scope = observation.get("selectionScope")
            if isinstance(scope, dict):
                indices: list[int] = []
                for cand in scope.get("candidates") or []:
                    if isinstance(cand, dict):
                        idx = cand.get("index")
                        if isinstance(idx, int):
                            indices.append(idx)
                return make_selection_decision(
                    scope,
                    indices,
                    prefer_cancel=bool(scope.get("cancelable")),
                    prefer_min=True,
                    summary="安全选择",
                    thinking=reason,
                )

            actions = [
                a
                for a in (observation.get("legalActions") or [])
                if isinstance(a, dict)
            ]
            if actions:
                ranked = self._rank(actions, [(a, 0.0) for a in actions])
                top = ranked[:3] if len(ranked) >= 3 else ranked
                return choose_action(
                    top[0][0],
                    summary=reason,
                    thinking="",
                    scored=top,
                )
        except Exception:
            pass
        return safe_fallback_decision(observation, reason=reason)

    def _label(self, action: dict, ctx: GameContext | None = None) -> str:
        kind = str(action.get("kind") or "")
        params = action.get("params") or {}
        if kind == "play_card":
            card = None
            if ctx is not None:
                try:
                    card = card_for_action(ctx, action)
                except Exception:
                    card = None
            if isinstance(card, dict):
                return str(card.get("name") or card.get("id") or "卡牌")
            return str(params.get("cardInstanceId") or "卡牌")
        if kind == "use_potion":
            potion = self._potion_for_action(ctx, action) if ctx is not None else {}
            return str(
                potion.get("name")
                or potion.get("id")
                or params.get("potionId")
                or params.get("id")
                or "药水"
            )
        if kind == "drop_potion":
            return "丢弃药水"
        if kind == "card_take":
            return str(params.get("name") or params.get("id") or "卡牌")
        if kind == "card_alternative":
            try:
                alt = classify_card_alternative(action)
            except Exception:
                alt = ""
            return "跳过卡牌" if alt == "skip" else "卡牌替代选项"
        if kind == "reward_take":
            return f"{params.get('type') or '奖励'}奖励"
        if kind == "reward_skip":
            return "跳过奖励"
        if kind == "shop_buy":
            entry = str(params.get("entryType") or "商品")
            ident = str(params.get("id") or params.get("title") or "")
            return f"{entry}{('·' + ident) if ident else ''}"
        if kind == "shop_leave":
            return "离开商店"
        if kind == "map_go":
            return f"{params.get('type') or '节点'}节点"
        if kind == "rest_choose":
            return str(
                params.get("title")
                or params.get("name")
                or params.get("id")
                or "休息选项"
            )
        if kind == "event_choose":
            return str(
                params.get("title")
                or params.get("name")
                or params.get("id")
                or "事件选项"
            )
        if kind == "treasure_open":
            return "开启宝箱"
        if kind == "act_proceed":
            return "推进章节"
        if kind == "end_turn":
            return "结束回合"
        return kind or "动作"

    def _desc(self, obj: Any) -> str:
        if not isinstance(obj, dict):
            return str(obj or "")
        parts: list[str] = []
        for key in ("name", "title", "description", "renderedDesc", "text", "prompt"):
            value = obj.get(key)
            if value:
                parts.append(str(value))
        return " ".join(parts)

    # ------------------------------------------------------------------
    # Card / effect evaluation
    # ------------------------------------------------------------------

    def _features(self, card: Any) -> Any:
        try:
            return parse_card_features(card)
        except Exception:
            return None

    def _is_curse(self, card: Any) -> bool:
        f = self._features(card)
        if f is not None and (f.is_curse_or_status or f.unplayable):
            return True
        if isinstance(card, dict):
            ctype = str(card.get("type") or card.get("cardType") or "").lower()
            if "curse" in ctype or "status" in ctype or "诅咒" in ctype:
                return True
        return False

    def _deck_profile(self, ctx: GameContext) -> dict[str, int]:
        profile = {
            "size": len(ctx.master_deck),
            "attacks": 0,
            "skills": 0,
            "powers": 0,
            "curses": 0,
            "aoe": 0,
            "block": 0,
            "scaling": 0,
            "upgradable": 0,
        }
        for card in ctx.master_deck:
            f = self._features(card)
            if f is None:
                continue
            ctype = str(f.card_type or "").lower()
            if "attack" in ctype or "攻击" in ctype:
                profile["attacks"] += 1
            elif "skill" in ctype or "技能" in ctype:
                profile["skills"] += 1
            elif "power" in ctype or "能力" in ctype:
                profile["powers"] += 1
            if f.is_curse_or_status or f.unplayable:
                profile["curses"] += 1
            if f.is_aoe:
                profile["aoe"] += 1
            if f.block:
                profile["block"] += 1
            if f.gain_strength or f.gain_dexterity or f.gain_focus:
                profile["scaling"] += 1
            if not f.upgraded and not f.is_curse_or_status:
                profile["upgradable"] += 1
        return profile

    def _card_value(
        self,
        card: Any,
        ctx: GameContext | None,
        *,
        for_reward: bool = False,
        profile: dict[str, int] | None = None,
    ) -> float:
        f = self._features(card)
        if f is None:
            return 0.0
        if f.is_curse_or_status or f.unplayable:
            return -45.0

        desc = self._desc(card).lower()
        score = 0.0

        damage = float(f.total_damage or 0)
        if damage:
            score += damage * (1.12 + (0.10 if f.is_aoe else 0.0))
            if f.hits and f.hits > 1:
                score += float(f.hits) * 1.2

        block = float(f.block or 0)
        if block:
            score += block * 0.9

        score += float(f.heal or 0) * 1.1
        score += float(f.draw or 0) * 5.0
        score += float(f.energy_gain or 0) * 10.0
        score += float(f.star_gain or 0) * 3.0
        score += float(f.apply_vulnerable or 0) * 7.0
        score += float(f.apply_weak or 0) * 6.0
        score += float(f.apply_poison or 0) * 5.0
        score += float(f.gain_strength or 0) * 8.0
        score += float(f.gain_dexterity or 0) * 7.0
        score += float(f.gain_focus or 0) * 8.0

        ctype = str(f.card_type or "").lower()
        if "power" in ctype or "能力" in ctype:
            score += 7.0
        elif "skill" in ctype or "技能" in ctype:
            score += 2.5
        elif "attack" in ctype or "攻击" in ctype:
            score += 2.0

        rarity = str(f.rarity or "").lower()
        if "rare" in rarity or "稀有" in rarity:
            score += 7.0
        elif "uncommon" in rarity or "罕见" in rarity:
            score += 3.0

        if f.upgraded:
            score += 3.0
        if f.has_enchantment:
            score += 2.0
        if f.retains:
            score += 2.0
        if f.innate:
            score += 1.0
        if f.exhausts:
            score -= 2.0
        if f.ethereal:
            score -= 2.0
        if f.triggers_selection:
            score += 0.5

        cost = 0 if f.is_x_cost else max(0, int(f.energy_cost or 0))
        star_cost = max(0, int(f.star_cost or 0))
        score -= cost * (0.55 if for_reward else 1.0)
        score -= star_cost * 0.6
        if f.is_x_cost:
            score += 4.0

        # 愚者/ Song Bow 风格的关键词微调，仅作轻量加权。
        for keyword in (
            "song",
            "melody",
            "note",
            "tune",
            "chord",
            "旋律",
            "音符",
            "乐章",
            "和弦",
            "灵感",
        ):
            if keyword in desc:
                score += 1.5
                break

        if for_reward and ctx is not None:
            if profile is None:
                profile = self._deck_profile(ctx)
            if f.is_aoe and profile["aoe"] < 2:
                score += 5.0
            if block and profile["block"] < 3:
                score += 3.0
            if (
                f.gain_strength or f.gain_dexterity or f.gain_focus or "power" in ctype
            ) and profile["scaling"] < 2:
                score += 4.0
            if profile["size"] >= 32:
                score -= 4.0
            if profile["size"] <= 12 and "power" not in ctype:
                score += 1.5

        return score

    def _card_badness(
        self,
        card: Any,
        ctx: GameContext,
        profile: dict[str, int] | None = None,
    ) -> float:
        f = self._features(card)
        if f is None:
            return 0.0
        bad = 0.0
        if f.is_curse_or_status or f.unplayable:
            bad += 120.0
        ctype = str(f.card_type or "").lower()
        if "curse" in ctype or "status" in ctype or "诅咒" in ctype:
            bad += 80.0
        if f.ethereal:
            bad += 8.0
        if f.exhausts:
            bad += 2.0
        bad += max(0, int(f.energy_cost or 0) - 1) * 4.0
        bad -= self._card_value(card, ctx, profile=profile) * 0.35
        return bad

    # ------------------------------------------------------------------
    # Combat
    # ------------------------------------------------------------------

    def _unblocked(self, ctx: GameContext) -> int:
        living = list(ctx.living_enemies)
        if not living:
            return 0
        try:
            player = ctx.observation.get("player") or {}
            return int(unblocked_damage(player, living))
        except Exception:
            return max(0, total_incoming_damage(living) - int(ctx.block or 0))

    def _score_play_card(self, ctx: GameContext, action: dict) -> float:
        card = card_for_action(ctx, action)
        if not card:
            return -50.0
        f = self._features(card)
        if f is None:
            return 0.0
        if f.is_curse_or_status or f.unplayable:
            return -100.0

        living = list(ctx.living_enemies)
        incoming = total_incoming_damage(living)
        unblocked = self._unblocked(ctx)
        lethal = unblocked >= max(1, ctx.hp)

        score = 0.0
        cost = 0 if f.is_x_cost else max(0, int(f.energy_cost or 0))
        star_cost = max(0, int(f.star_cost or 0))

        target = target_enemy_for_action(ctx, action)
        damage = float(f.total_damage or 0)
        if damage:
            if f.is_aoe:
                score += damage * 1.15 * max(1, len(living))
                score += len(living) * 3.0
                if lethal and any(effective_hp(enemy) <= damage for enemy in living):
                    score += 10.0
            elif target is not None:
                hp = max(1, effective_hp(target))
                score += min(damage, hp) * 1.45
                if damage > hp:
                    score += 18.0
                if f.can_kill(target):
                    score += 45.0 + float(enemy_incoming_damage(target) or 0) * 1.2
                score += max(0, 30 - hp) * 0.15
            else:
                score += damage * 1.2
            if f.hits and f.hits > 1:
                score += float(f.hits) * 1.5

        block = float(f.block or 0)
        if block:
            pressure = max(unblocked, incoming * 0.5)
            score += block * (1.5 if pressure > 0 else 0.8)
            score += min(block, pressure) * 0.7
            if lethal and block >= unblocked:
                score += 35.0

        heal = float(f.heal or 0)
        if heal:
            score += heal * (2.2 if ctx.hp_ratio < 0.5 else 0.9)
            if lethal:
                score += 20.0

        score += float(f.draw or 0) * 5.5
        score += float(f.energy_gain or 0) * 11.0
        score += float(f.star_gain or 0) * 3.5
        score += float(f.apply_vulnerable or 0) * 8.0
        score += float(f.apply_weak or 0) * (7.0 if incoming > 0 else 3.0)
        score += float(f.apply_poison or 0) * 5.0
        score += float(f.gain_strength or 0) * (8.0 if ctx.turn > 2 else 6.0)
        score += float(f.gain_dexterity or 0) * (7.0 if incoming > 0 else 5.0)
        score += float(f.gain_focus or 0) * 8.0

        ctype = str(f.card_type or "").lower()
        if "power" in ctype or "能力" in ctype:
            score += 9.0 if ctx.turn <= 2 else 5.0
        if f.exhausts:
            score -= 2.0
        if f.ethereal:
            score -= 1.0
        if f.triggers_selection:
            score += 1.0

        score -= cost * 1.15
        score -= star_cost * 0.8
        if cost >= ctx.energy and not (damage or block or f.draw or f.energy_gain):
            score -= 4.0
        return score

    def _score_end_turn(self, ctx: GameContext, action: dict) -> float:
        score = -5.0
        if ctx.energy <= 0:
            score += 8.0
        playable = False
        for candidate in ctx.observation.get("legalActions") or []:
            if isinstance(candidate, dict) and candidate.get("kind") == "play_card":
                playable = True
                break
        if not playable:
            score += 10.0
        if self._unblocked(ctx) >= ctx.hp:
            score += 1.0
        return score

    def _potion_for_action(self, ctx: GameContext | None, action: dict) -> dict:
        if ctx is None:
            return {}
        params = action.get("params") or {}
        slot = params.get("slot", params.get("potionSlot", params.get("index")))
        pid = params.get("potionId") or params.get("id") or params.get("handle")
        for potion in ctx.potions:
            if not isinstance(potion, dict) or potion.get("empty"):
                continue
            if slot is not None and (
                potion.get("slot") == slot or potion.get("index") == slot
            ):
                return potion
            if pid is not None and (
                potion.get("id") == pid
                or potion.get("handle") == pid
                or potion.get("potionId") == pid
            ):
                return potion
        for potion in ctx.potions:
            if isinstance(potion, dict) and not potion.get("empty"):
                return potion
        return {}

    def _score_use_potion(self, ctx: GameContext, action: dict) -> float:
        potion = self._potion_for_action(ctx, action)
        text = self._desc(potion) or self._desc(action.get("params") or {})
        try:
            effect = parse_effect_text(text)
        except Exception:
            effect = None

        score = 3.0
        if effect is not None:
            score += float(effect.damage or 0) * 1.2
            score += float(effect.block or 0) * 1.2
            score += float(effect.heal or 0) * 1.5
            score += float(effect.draw or 0) * 4.0
            score += float(effect.energy_gain or 0) * 8.0
            score += float(effect.aoe or 0) * 4.0
            score += float(effect.obtain_relic or 0) * 10.0

        if ctx.in_combat:
            incoming = total_incoming_damage(ctx.living_enemies)
            block_value = float(effect.block or 0) if effect is not None else 0.0
            heal_value = float(effect.heal or 0) if effect is not None else 0.0
            if incoming >= ctx.hp and (block_value or heal_value):
                score += 35.0
            if effect is not None and effect.damage:
                for enemy in ctx.living_enemies:
                    if effective_hp(enemy) <= float(effect.damage):
                        score += 18.0
                        break
        else:
            score -= 12.0
        return score

    def decide_combat(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        pairs: list[tuple[dict, float]] = []
        for action in actions:
            try:
                score = self._generic_action_score(ctx, action)
            except Exception:
                score = 0.0
            pairs.append((action, score))
        return self._pick(ctx, actions, pairs, "战斗中优先")

    # ------------------------------------------------------------------
    # Card reward / reward
    # ------------------------------------------------------------------

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        key = (ctx.act_index, ctx.total_floor)
        profile = self._deck_profile(ctx)

        pairs: list[tuple[dict, float]] = []
        card_values: list[float] = []
        skip_actions: list[dict] = []

        for action in actions:
            kind = action.get("kind")
            if kind == "card_take":
                card = card_for_action(ctx, action) or action.get("params") or {}
                value = self._card_value(card, ctx, for_reward=True, profile=profile)
                card_values.append(value)
                pairs.append((action, value))
            elif kind == "card_alternative":
                try:
                    alt = classify_card_alternative(action)
                except Exception:
                    alt = ""
                if alt == "skip":
                    skip_actions.append(action)
                else:
                    pairs.append((action, 0.0))
            else:
                pairs.append((action, self._generic_action_score(ctx, action)))

        best_card = max(card_values) if card_values else -999.0
        for action in skip_actions:
            if key in self._skipped_card_rewards:
                score = 10.0
            elif best_card < 6.0:
                score = max(-20.0, best_card + 2.0)
            else:
                score = best_card - 5.0
            pairs.append((action, score))

        ranked = self._rank(actions, pairs)
        if not ranked:
            return self._safe_decision(observation, "卡牌奖励无可选项")

        best_action = ranked[0][0]
        if best_action.get("kind") == "card_alternative":
            try:
                if classify_card_alternative(best_action) == "skip":
                    self._skipped_card_rewards.add(key)
            except Exception:
                pass

        return self._finish_ranked(ctx, ranked, "卡牌奖励决策")

    def _reward_card_choices(self, params: dict) -> list[dict]:
        if not isinstance(params, dict):
            return []
        for key in ("cards", "cardChoices", "choices", "options", "rewards"):
            value = params.get(key)
            if isinstance(value, list):
                choices = [item for item in value if isinstance(item, dict)]
                if choices:
                    return choices
        card = params.get("card")
        if isinstance(card, dict):
            return [card]
        return []

    def decide_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        key = (ctx.act_index, ctx.total_floor)
        profile = self._deck_profile(ctx)

        card_reward_skipped = False
        pairs: list[tuple[dict, float]] = []

        for action in actions:
            kind = action.get("kind")
            if kind == "reward_take":
                params = action.get("params") or {}
                reward_type = str(params.get("type") or "").lower()
                if "card" in reward_type:
                    if key in self._skipped_card_rewards:
                        card_reward_skipped = True
                        score = -100.0
                    else:
                        choices = self._reward_card_choices(params)
                        if choices:
                            best = max(
                                self._card_value(
                                    card,
                                    ctx,
                                    for_reward=True,
                                    profile=profile,
                                )
                                for card in choices
                            )
                            score = max(4.0, best)
                        else:
                            score = 14.0
                elif "gold" in reward_type:
                    score = 22.0 + min(15.0, float(params.get("gold") or 0) * 0.1)
                elif "relic" in reward_type:
                    score = 55.0
                elif "potion" in reward_type:
                    score = 14.0 if ctx.open_potion_slots else 2.0
                else:
                    score = 10.0 + self._event_choice_score(ctx, action)
            elif kind == "reward_skip":
                score = 2.0
            else:
                score = self._generic_action_score(ctx, action)
            pairs.append((action, score))

        if card_reward_skipped:
            skip_ids = {
                action.get("actionId")
                for action in actions
                if action.get("kind") == "reward_skip"
            }
            pairs = [
                (action, 9.0 if action.get("actionId") in skip_ids else score)
                for action, score in pairs
            ]

        return self._pick(ctx, actions, pairs, "奖励选择")

    # ------------------------------------------------------------------
    # Map / shop / rest / event / treasure / act
    # ------------------------------------------------------------------

    def _canonical_node_type(self, node_type: Any) -> str:
        text = str(node_type or "").strip()
        low = text.lower()
        mapping = {
            "monster": "Monster",
            "elite": "Elite",
            "rest": "RestSite",
            "restsite": "RestSite",
            "shop": "Shop",
            "treasure": "Treasure",
            "unknown": "Unknown",
            "event": "Unknown",
            "boss": "Boss",
            "secondboss": "SecondBoss",
        }
        if text in (
            "Monster",
            "Elite",
            "RestSite",
            "Shop",
            "Treasure",
            "Unknown",
            "Boss",
            "SecondBoss",
        ):
            return text
        return mapping.get(low, "Unknown")

    def _map_weights(self, ctx: GameContext) -> dict[str, float]:
        hp = ctx.hp_ratio
        gold = ctx.gold
        open_slots = len(ctx.open_potion_slots)
        weights = {
            "Monster": 5.0,
            "Elite": 0.0,
            "RestSite": 5.0,
            "Shop": 3.0,
            "Treasure": 8.0,
            "Unknown": 4.0,
            "Boss": 12.0,
            "SecondBoss": 12.0,
        }
        if hp < 0.40:
            weights.update(
                {
                    "Elite": -20.0,
                    "RestSite": 16.0,
                    "Shop": 9.0,
                    "Unknown": -5.0,
                    "Monster": 3.0,
                    "Treasure": 10.0,
                }
            )
        elif hp < 0.60:
            weights.update(
                {
                    "Elite": -6.0,
                    "RestSite": 12.0,
                    "Shop": 7.0,
                    "Unknown": 1.0,
                    "Monster": 5.0,
                }
            )
        else:
            weights.update(
                {
                    "Elite": 9.0,
                    "RestSite": 4.0,
                    "Shop": 4.0,
                    "Unknown": 5.0,
                    "Monster": 5.0,
                }
            )
        if gold >= 150:
            weights["Shop"] += 7.0
        elif gold >= 90:
            weights["Shop"] += 3.0
        if open_slots == 0:
            weights["Shop"] += 2.0
        if ctx.act_index == 0:
            weights["Elite"] -= 2.0
        if ctx.bosses_defeated:
            weights["Elite"] += 1.0
        return weights

    def _score_map_action(
        self,
        ctx: GameContext,
        action: dict,
        graph: MapGraph | None,
        weights: dict[str, float],
    ) -> float:
        params = action.get("params") or {}
        try:
            col = int(params.get("col"))
        except Exception:
            col = -1
        try:
            row = int(params.get("row"))
        except Exception:
            row = -1

        node_type = self._canonical_node_type(params.get("type"))
        score = float(weights.get(node_type, 2.0))

        if graph is not None and col >= 0 and row >= 0:
            try:
                score += graph.best_path_score(col, row, weights) * 0.12
            except Exception:
                pass
            if ctx.hp_ratio < 0.50:
                try:
                    distance = graph.distance_to_next(col, row, "RestSite")
                    if distance is not None:
                        score += max(0.0, 8.0 - distance * 1.5)
                except Exception:
                    pass

        if node_type == "Elite" and ctx.hp_ratio < 0.50:
            score -= 12.0
        if node_type == "RestSite" and ctx.hp_ratio < 0.45:
            score += 10.0
        if node_type == "Shop" and ctx.gold < 60:
            score -= 5.0
        return score

    def decide_map(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None
        weights = self._map_weights(ctx)

        pairs: list[tuple[dict, float]] = []
        for action in actions:
            if action.get("kind") == "map_go":
                score = self._score_map_action(ctx, action, graph, weights)
            else:
                score = self._generic_action_score(ctx, action)
            pairs.append((action, score))
        return self._pick(ctx, actions, pairs, "路线选择")

    def _shop_choice_score(
        self,
        ctx: GameContext,
        action: dict,
        profile: dict[str, int] | None = None,
    ) -> float:
        params = action.get("params") or {}
        entry = str(params.get("entryType") or "").lower()
        try:
            cost = int(params.get("cost") or 0)
        except Exception:
            cost = 0

        if cost > ctx.gold:
            return -200.0

        score = 0.0
        reserve = 20 if ctx.hp_ratio < 0.60 else 30
        if cost > ctx.gold - reserve:
            score -= 6.0

        if "removal" in entry or "remove" in entry or "删除" in entry:
            curses = sum(1 for card in ctx.master_deck if self._is_curse(card))
            score = 36.0 + curses * 15.0
            if len(ctx.master_deck) > 18:
                score += 6.0
        elif "relic" in entry:
            score = 32.0
            if ctx.gold >= 200:
                score += 8.0
        elif "potion" in entry:
            score = 12.0 if ctx.open_potion_slots else -10.0
        elif "card" in entry:
            card = card_for_action(ctx, action)
            if not card:
                card = params
            value = self._card_value(card, ctx, for_reward=True, profile=profile)
            score = value * 1.25
            if value < 5.0:
                score -= 8.0
        else:
            text = self._desc(params)
            try:
                effect = parse_effect_text(text)
            except Exception:
                effect = None
            if effect is not None:
                score = (
                    float(effect.obtain_relic or 0) * 30.0
                    + float(effect.obtain_potion or 0) * 8.0
                    + float(effect.remove_card or 0) * 20.0
                    + float(effect.upgrade_card or 0) * 12.0
                    - float(effect.curse_risk or 0) * 20.0
                )

        score -= cost * 0.16
        return score

    def decide_shop(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        signature = self._screen_signature(ctx, actions, "shop")
        if signature != self._shop_signature:
            self._shop_signature = signature
            self._shop_attempted = set()

        profile = self._deck_profile(ctx)
        pairs: list[tuple[dict, float]] = []
        for action in actions:
            kind = action.get("kind")
            if kind == "shop_leave":
                score = 1.0
            elif kind == "shop_buy":
                score = self._shop_choice_score(ctx, action, profile)
                key = self._action_key(action)
                if key in self._shop_attempted:
                    score -= 120.0
            else:
                score = self._generic_action_score(ctx, action)
            pairs.append((action, score))

        ranked = self._rank(actions, pairs)
        if ranked and ranked[0][0].get("kind") == "shop_buy":
            self._shop_attempted.add(self._action_key(ranked[0][0]))
        return self._finish_ranked(ctx, ranked, "商店购买")

    def _rest_choice_score(self, ctx: GameContext, action: dict) -> float:
        params = action.get("params") or {}
        text = self._desc(params).lower()
        try:
            kind = str(classify_rest_action(action)).lower()
        except Exception:
            kind = ""

        is_rest = "rest" in kind or "heal" in kind or "休息" in text or "恢复" in text
        is_smith = (
            "smith" in kind or "upgrade" in kind or "锻造" in text or "升级" in text
        )

        score = 0.0
        if is_rest:
            score = 45.0 if ctx.hp_ratio < 0.55 else 10.0
            if ctx.hp_ratio < 0.35:
                score += 20.0
        elif is_smith:
            profile = self._deck_profile(ctx)
            score = 28.0 if ctx.hp_ratio > 0.55 else 12.0
            if profile["upgradable"] <= 0:
                score -= 25.0
        else:
            score = 6.0 + self._event_choice_score(ctx, action) * 0.5

        if ctx.hp_ratio < 0.40 and not is_rest:
            score -= 15.0
        return score

    def decide_rest(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        pairs: list[tuple[dict, float]] = []
        for action in actions:
            if action.get("kind") == "rest_choose":
                score = self._rest_choice_score(ctx, action)
            else:
                score = self._generic_action_score(ctx, action)
            pairs.append((action, score))
        return self._pick(ctx, actions, pairs, "休息点决策")

    def _event_choice_score(self, ctx: GameContext, action: dict) -> float:
        params = action.get("params") or {}
        text = self._desc(params)
        try:
            effect = parse_effect_text(text)
        except Exception:
            effect = None

        score = 0.0
        if effect is not None:
            score += float(effect.obtain_relic or 0) * 40.0
            score += float(effect.obtain_potion or 0) * 10.0
            score += float(effect.obtain_card or 0) * 8.0
            score += float(effect.upgrade_card or 0) * 15.0
            score += float(effect.remove_card or 0) * 22.0
            score += float(effect.transform_card or 0) * 10.0
            score += float(effect.max_hp_gain or 0) * 3.0
            score += float(effect.heal or 0) * 1.5
            score += float(effect.gold_gain or 0) * 0.2
            score += float(effect.draw or 0) * 3.0
            score += float(effect.energy_gain or 0) * 5.0
            score -= float(effect.hp_loss or 0) * (3.0 if ctx.hp_ratio < 0.50 else 0.7)
            score -= float(effect.max_hp_loss or 0) * 4.0
            score -= float(effect.gold_loss or 0) * 0.15
            score -= float(effect.curse_risk or 0) * 30.0
            score -= float(effect.damage or 0) * (1.5 if ctx.hp_ratio < 0.60 else 0.5)

        low = text.lower()
        if any(
            word in low
            for word in (
                "leave",
                "proceed",
                "continue",
                "离开",
                "继续",
                "结束",
                "放弃",
                "不拿",
                "拒绝",
            )
        ):
            score += 3.0
        if (
            any(word in low for word in ("fight", "battle", "战斗", "敌人", "精英"))
            and ctx.hp_ratio < 0.55
        ):
            score -= 10.0
        if ctx.hp_ratio < 0.45 and any(
            word in low for word in ("heal", "治疗", "恢复", "休息")
        ):
            score += 10.0
        if ctx.gold < 50 and any(
            word in low for word in ("gold", "金币", "支付", "花费")
        ):
            score -= 8.0
        return score

    def decide_event(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        signature = self._screen_signature(ctx, actions, "event")
        if signature != self._event_signature:
            self._event_signature = signature
            self._event_attempted = set()

        pairs: list[tuple[dict, float]] = []
        for action in actions:
            if action.get("kind") == "event_choose":
                score = self._event_choice_score(ctx, action)
                key = self._action_key(action)
                if key in self._event_attempted:
                    score -= 80.0
            else:
                score = self._generic_action_score(ctx, action)
            pairs.append((action, score))

        ranked = self._rank(actions, pairs)
        if ranked and ranked[0][0].get("kind") == "event_choose":
            self._event_attempted.add(self._action_key(ranked[0][0]))
        return self._finish_ranked(ctx, ranked, "事件选择")

    def decide_treasure(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        pairs = [
            (
                action,
                25.0 if action.get("kind") == "treasure_open" else 0.0,
            )
            for action in actions
        ]
        return self._pick(ctx, actions, pairs, "宝箱")

    def decide_act(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        pairs = [
            (
                action,
                25.0 if action.get("kind") == "act_proceed" else 0.0,
            )
            for action in actions
        ]
        return self._pick(ctx, actions, pairs, "章节推进")

    # ------------------------------------------------------------------
    # Selection screens
    # ------------------------------------------------------------------

    def _candidate_cards(self, candidate: dict) -> list[dict]:
        if not isinstance(candidate, dict):
            return []
        for key in (
            "cards",
            "cardChoices",
            "options",
            "items",
            "choices",
            "bundle",
            "rewards",
        ):
            value = candidate.get(key)
            if isinstance(value, list) and value:
                cards = [item for item in value if isinstance(item, dict)]
                if cards:
                    return cards
        card = candidate.get("card")
        if isinstance(card, dict):
            return [card]
        if any(
            key in candidate
            for key in (
                "id",
                "cardId",
                "name",
                "type",
                "cardType",
                "renderedDesc",
                "energyCost",
                "rarity",
            )
        ):
            return [candidate]
        return []

    def _selection_mode(self, text: str) -> str:
        low = text.lower()
        bad_words = (
            "discard",
            "exhaust",
            "remove",
            "transform",
            "downgrade",
            "弃置",
            "丢弃",
            "消耗",
            "移除",
            "删除",
            "变化",
            "转化",
            "降级",
            "失去",
        )
        play_words = ("play", "打出")
        good_words = (
            "upgrade",
            "copy",
            "duplicate",
            "retain",
            "obtain",
            "add",
            "choose",
            "升级",
            "复制",
            "保留",
            "获得",
            "加入",
            "挑选",
        )
        if any(word in low for word in bad_words):
            return "bad"
        if any(word in low for word in play_words):
            return "play"
        if any(word in low for word in good_words):
            return "good"
        return "good"

    def _selection_value(
        self,
        candidate: dict,
        ctx: GameContext,
        mode: str,
        profile: dict[str, int] | None = None,
    ) -> float:
        cards = self._candidate_cards(candidate)
        if cards:
            if mode == "bad":
                return sum(
                    self._card_badness(card, ctx, profile=profile) for card in cards
                )
            if mode == "play":
                total = 0.0
                for card in cards:
                    total += self._card_value(
                        card, ctx, for_reward=False, profile=profile
                    )
                    f = self._features(card)
                    if f is not None:
                        total += float(f.total_damage or 0) * 0.2
                        total += float(f.block or 0) * 0.1
                return total
            return sum(
                self._card_value(card, ctx, for_reward=True, profile=profile)
                for card in cards
            )

        text = self._desc(candidate)
        try:
            effect = parse_effect_text(text)
        except Exception:
            effect = None
        if effect is None:
            return 0.0

        if mode == "bad":
            return (
                float(effect.curse_risk or 0) * 20.0
                + float(effect.hp_loss or 0) * 2.0
                - float(effect.obtain_relic or 0) * 20.0
                - float(effect.upgrade_card or 0) * 10.0
            )

        return (
            float(effect.obtain_relic or 0) * 30.0
            + float(effect.obtain_potion or 0) * 8.0
            + float(effect.obtain_card or 0) * 6.0
            + float(effect.upgrade_card or 0) * 12.0
            + float(effect.remove_card or 0) * 15.0
            + float(effect.transform_card or 0) * 8.0
            + float(effect.heal or 0) * 1.2
            + float(effect.max_hp_gain or 0) * 2.0
            + float(effect.gold_gain or 0) * 0.1
            - float(effect.hp_loss or 0) * 2.0
            - float(effect.max_hp_loss or 0) * 3.0
            - float(effect.curse_risk or 0) * 20.0
        )

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            candidates = [
                c for c in (scope.get("candidates") or []) if isinstance(c, dict)
            ]
            prompt = str(scope.get("prompt") or "")
            screen = str(scope.get("screen") or "")
            try:
                intent = str(classify_selection_intent(scope) or "")
            except Exception:
                intent = ""
            text = f"{prompt} {screen} {intent}".lower()
            mode = self._selection_mode(text)
            profile = self._deck_profile(ctx)

            values: list[tuple[int, float]] = []
            for candidate in candidates:
                idx = candidate.get("index")
                if not isinstance(idx, int):
                    continue
                value = self._selection_value(candidate, ctx, mode, profile)
                values.append((idx, self._finite(value)))

            if not values:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=bool(scope.get("cancelable")),
                    prefer_min=True,
                    summary="没有可选目标，安全跳过",
                    thinking="",
                )

            values.sort(key=lambda item: (-item[1], item[0]))
            ranked_all = [idx for idx, _ in values]
            positive = [idx for idx, value in values if value > 0]

            min_n = int(scope.get("min") or 0)
            max_n = int(scope.get("max") or len(ranked_all) or 0)
            allow_empty = bool(scope.get("allowEmpty"))
            cancelable = bool(scope.get("cancelable"))

            prefer_cancel = False
            prefer_min = True
            ranked = ranked_all

            if mode in ("good", "play") and min_n == 0 and positive:
                ranked = positive
                prefer_min = False
            elif mode == "bad" and min_n == 0 and max_n > 0:
                prefer_min = False
            elif min_n > 0:
                prefer_min = True

            if (
                cancelable
                and allow_empty
                and min_n == 0
                and mode in ("good", "play")
                and not positive
            ):
                prefer_cancel = True

            summary_map = {
                "bad": "优先选择低价值、诅咒或状态牌",
                "good": "选择对牌组提升最大的牌",
                "play": "选择当前战斗收益最高的牌",
            }
            summary = summary_map.get(mode, "按提示选择最合适目标")
            if scope.get("ordered"):
                summary += "，保持排序"

            return make_selection_decision(
                scope,
                ranked,
                prefer_cancel=prefer_cancel,
                prefer_min=prefer_min,
                summary=summary,
                thinking="",
            )
        except Exception:
            return self._safe_decision(observation, "选择异常，安全兜底")

    # ------------------------------------------------------------------
    # Other / generic routing
    # ------------------------------------------------------------------

    def _generic_action_score(self, ctx: GameContext, action: dict) -> float:
        kind = action.get("kind")
        if kind == "play_card":
            return self._score_play_card(ctx, action)
        if kind == "end_turn":
            return self._score_end_turn(ctx, action)
        if kind == "use_potion":
            return self._score_use_potion(ctx, action)
        if kind == "drop_potion":
            return -10.0
        if kind == "card_take":
            card = card_for_action(ctx, action) or action.get("params") or {}
            return self._card_value(card, ctx, for_reward=True)
        if kind == "card_alternative":
            return 2.0
        if kind == "reward_take":
            params = action.get("params") or {}
            reward_type = str(params.get("type") or "").lower()
            if "gold" in reward_type:
                return 15.0
            if "relic" in reward_type:
                return 40.0
            if "potion" in reward_type:
                return 10.0 if ctx.open_potion_slots else 1.0
            if "card" in reward_type:
                return 10.0
            return 5.0
        if kind == "reward_skip":
            return 2.0
        if kind == "shop_buy":
            return self._shop_choice_score(ctx, action)
        if kind == "shop_leave":
            return 2.0
        if kind == "treasure_open":
            return 15.0
        if kind == "act_proceed":
            return 15.0
        if kind == "map_go":
            return self._score_map_action(ctx, action, None, self._map_weights(ctx))
        if kind == "rest_choose":
            return self._rest_choice_score(ctx, action)
        if kind == "event_choose":
            return self._event_choice_score(ctx, action)
        return 0.0

    def decide_other(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]

        graph = None
        if any(action.get("kind") == "map_go" for action in actions):
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None
        weights = self._map_weights(ctx)

        pairs: list[tuple[dict, float]] = []
        for action in actions:
            if action.get("kind") == "map_go":
                score = self._score_map_action(ctx, action, graph, weights)
            else:
                score = self._generic_action_score(ctx, action)
            pairs.append((action, score))
        return self._pick(ctx, actions, pairs, "当前房间")


ALGORITHMS = {
    "fool_a0_kimi_k3": (
        lambda params: FoolA0KimiK3Bot(),
        {
            "display_name": "愚者A0 · Kimi-K3",
            "family": "Fool-A0",
            "color": "#f472b6",
            "version": "1.0.0",
            "description": (
                "愚者 A0 策略：以 Song Bow 起手，优先低风险路线与节奏型出牌，"
                "兼顾抽牌、防御和资源转化；战斗中按伤害、格挡与击杀价值排序，"
                "奖励与商店保持牌组精简，事件和选择界面按提示安全决策。"
            ),
        },
    ),
}
