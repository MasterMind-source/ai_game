"""FOOL A0 bot.

Starting relic: Song Bow.
Combat economy: spend legal energy efficiently, order setup before attacks, and
use stars when the visible card effects justify their cost.
Scaling: favor repeatable damage, draw, energy, and useful star generation.
Routes: accept early fights and occasional elites when HP and supplies permit.
Recovery: heal when threatened; otherwise favor strong upgrades and removing
weak cards or curses. Save consumables for meaningful damage prevention or
difficult fights. Selection screens follow their prompt and count constraints.
"""

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    effective_hp,
    enemy_incoming_damage,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)


class FoolA0Bot(BaseArenaBot):
    def on_run_start(self, seed: str) -> None:
        self._seed = seed
        self._skipped_card_rewards = set()
        self._screen_key = None
        self._attempted = set()

    @staticmethod
    def _text(value) -> str:
        return str(value or "").lower()

    @staticmethod
    def _params(action: dict) -> dict:
        value = action.get("params")
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _actions(observation: dict) -> list[dict]:
        return [
            action
            for action in (observation.get("legalActions") or [])
            if isinstance(action, dict) and isinstance(action.get("actionId"), int)
        ]

    @staticmethod
    def _floor(ctx) -> tuple:
        return (ctx.act_index, ctx.total_floor)

    @staticmethod
    def _description(item: dict) -> str:
        return str(
            item.get("renderedDesc")
            or item.get("description")
            or item.get("desc")
            or ""
        )

    def _card_score(self, card: dict, ctx, *, deck: bool = False) -> float:
        if not isinstance(card, dict):
            return 0.0
        features = parse_card_features(card)
        name = self._text(card.get("name") or card.get("id"))
        description = self._text(self._description(card))
        score = (
            features.total_damage * 0.43
            + features.block * 0.38
            + features.draw * 5.0
            + features.energy_gain * 7.0
            + features.star_gain * 3.5
            + features.apply_vulnerable * 3.5
            + features.apply_weak * 3.0
            + features.apply_poison * 1.1
            + features.gain_strength * 7.0
            + features.gain_dexterity * 6.0
            + features.gain_focus * 3.0
            + features.heal * (0.4 if deck else 0.7)
        )
        if features.is_aoe and len(ctx.living_enemies) > 1:
            score += 5.0
        if features.hits > 1:
            score += 1.0
        if features.upgraded:
            score += 2.0
        if features.has_enchantment:
            score += 2.0
        if features.is_curse_or_status or features.unplayable:
            score -= 35.0
        if features.ethereal:
            score -= 1.0
        if features.exhausts and deck:
            score -= 1.0
        if features.innate and deck:
            score += 1.5
        if (
            "song bow" in description
            or "歌之弓" in description
            or "歌弓" in description
        ):
            score += 3.0
        if "star" in description or "星" in description:
            score += 1.0
        if "strike" in name or "打击" in name:
            score -= 4.0 if deck else 0.0
        if "defend" in name or "防御" in name:
            score -= 3.0 if deck else 0.0
        cost = features.energy_cost
        if isinstance(cost, (int, float)) and cost >= 0:
            score -= max(0, cost - 1) * (3.5 if deck else 1.5)
        if features.star_cost:
            score -= features.star_cost * (1.8 if deck else 2.5)
        return score

    def _incoming(self, ctx) -> int:
        return max(0, total_incoming_damage(ctx.living_enemies) - ctx.block)

    def _play_score(self, action: dict, ctx) -> float:
        card = card_for_action(ctx, action)
        if not isinstance(card, dict):
            card = {}
        features = parse_card_features(card)
        target = target_enemy_for_action(ctx, action)
        incoming = self._incoming(ctx)
        description = self._text(self._description(card))
        score = 25.0 + self._card_score(card, ctx)
        if features.block:
            prevented = min(features.block, incoming)
            score += prevented * (1.3 if ctx.hp_ratio < 0.5 else 0.9)
            score -= max(0, features.block - incoming) * 0.30
        if features.heal:
            score += min(features.heal, max(0, ctx.max_hp - ctx.hp)) * 1.3
        if target:
            remaining = effective_hp(target)
            if features.total_damage >= remaining > 0:
                score += 17.0 + min(enemy_incoming_damage(target), 18) * 0.7
            elif features.total_damage > remaining > 0:
                score -= min(features.total_damage - remaining, 20) * 0.25
            if target.get("hittable") is False or target.get("dead"):
                score -= 50.0
        if features.is_aoe:
            score += max(0, len(ctx.living_enemies) - 1) * 5.0
        if features.apply_vulnerable or features.apply_weak:
            score += 4.0 if ctx.turn <= 2 else 1.0
        if features.gain_strength or features.gain_dexterity:
            score += 7.0 if ctx.turn <= 2 else 2.0
        if features.draw and ctx.energy <= 0 and not features.energy_gain:
            score -= 4.0
        if features.star_cost and ctx.stars < features.star_cost:
            score -= 30.0
        if "song bow" in description or "歌之弓" in description:
            score += 3.0
        return score

    def _potion_score(self, action: dict, ctx) -> float:
        params = self._params(action)
        text = self._text(
            " ".join(
                str(params.get(key) or "")
                for key in ("name", "id", "renderedDesc", "description")
            )
        )
        incoming = self._incoming(ctx)
        elite_or_boss = self._text(ctx.room_type) in ("elite", "boss", "secondboss")
        score = 8.0
        if elite_or_boss:
            score += 30.0
        if incoming >= 12 or incoming >= ctx.hp:
            score += 27.0
        if ctx.hp_ratio < 0.35:
            score += 12.0
        if "heal" in text or "治疗" in text or "恢复生命" in text:
            score += min(max(0, ctx.max_hp - ctx.hp), 20) * 1.2
            if ctx.hp_ratio > 0.8:
                score -= 25.0
        if "block" in text or "格挡" in text:
            score += min(incoming, 15) * 0.8
        if ("damage" in text or "伤害" in text) and len(ctx.living_enemies) == 1:
            score += 5.0
        if ctx.open_potion_slots:
            score -= 8.0
        return score

    def _reward_score(self, action: dict, ctx) -> float:
        params = self._params(action)
        kind = self._text(params.get("type") or params.get("rewardType"))
        if "card" in kind:
            if self._floor(ctx) in self._skipped_card_rewards:
                return -100.0
            return 26.0
        if "relic" in kind:
            return 65.0
        if "gold" in kind:
            return 32.0 + min(float(params.get("gold") or 0), 100) * 0.15
        if "potion" in kind:
            return 38.0 if ctx.open_potion_slots else 12.0
        return 30.0

    def _map_score(self, action: dict, ctx, graph) -> float:
        params = self._params(action)
        node_type = self._text(params.get("type"))
        hp = ctx.hp_ratio
        weights = {
            "Monster": 3.0 if hp > 0.45 else -1.0,
            "Elite": 7.0 if hp > 0.72 else (-5.0 if hp > 0.48 else -14.0),
            "RestSite": 2.0 if hp > 0.75 else 11.0,
            "Shop": 5.0 if ctx.gold >= 100 else 0.0,
            "Treasure": 8.0,
            "Unknown": 2.5 if hp > 0.45 else 0.0,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        aliases = {
            "monster": "Monster",
            "combat": "Monster",
            "elite": "Elite",
            "restsite": "RestSite",
            "rest": "RestSite",
            "shop": "Shop",
            "treasure": "Treasure",
            "unknown": "Unknown",
            "event": "Unknown",
            "boss": "Boss",
            "secondboss": "SecondBoss",
        }
        score = weights.get(aliases.get(node_type, ""), 0.0)
        if graph is not None:
            try:
                score += 0.5 * graph.best_path_score(
                    int(params.get("col")), int(params.get("row")), weights
                )
            except (TypeError, ValueError, KeyError, AttributeError):
                pass
        return score

    def _shop_score(self, action: dict, ctx) -> float:
        params = self._params(action)
        entry = self._text(params.get("entryType"))
        cost = float(params.get("cost") or 0)
        if entry == "card":
            card = card_for_action(ctx, action)
            value = self._card_score(
                card if isinstance(card, dict) else {}, ctx, deck=True
            )
            return value * 0.8 - cost * 0.13
        if entry == "relic":
            return 55.0 - cost * 0.12
        if entry == "potion":
            return (23.0 if ctx.open_potion_slots else -20.0) - cost * 0.12
        if entry == "card_removal":
            weak = any(
                parse_card_features(card).is_curse_or_status
                or "strike" in self._text(card.get("name") or card.get("id"))
                for card in ctx.master_deck
                if isinstance(card, dict)
            )
            return (42.0 if weak else 14.0) - cost * 0.10
        return 8.0 - cost * 0.12

    def _choice_score(self, action: dict, ctx) -> float:
        params = self._params(action)
        text = " ".join(
            str(params.get(key) or "")
            for key in ("title", "name", "description", "renderedDesc", "text")
        )
        effects = parse_effect_text(text)
        score = (
            effects.damage * 0.15
            + effects.block * 0.2
            + min(effects.heal, max(0, ctx.max_hp - ctx.hp)) * 1.2
            + effects.max_hp_gain * 2.0
            - effects.max_hp_loss * 2.5
            - effects.hp_loss * (2.0 if ctx.hp_ratio < 0.45 else 1.2)
            + effects.gold_gain * 0.17
            - effects.gold_loss * 0.13
            + effects.draw * 3.0
            + effects.energy_gain * 5.0
            + effects.upgrade_card * 12.0
            + effects.remove_card * 11.0
            + effects.transform_card * 5.0
            - effects.curse_risk * 14.0
            + effects.obtain_relic * 35.0
            + effects.obtain_potion * (14.0 if ctx.open_potion_slots else 3.0)
            + effects.obtain_card * 4.0
        )
        lowered = self._text(text)
        if "rest" in lowered or "休息" in lowered or "睡觉" in lowered:
            score += 10.0 + max(0, 0.65 - ctx.hp_ratio) * 55.0
        if (
            "smith" in lowered
            or "upgrade" in lowered
            or "锻造" in lowered
            or "升级" in lowered
        ):
            score += 17.0 if ctx.hp_ratio > 0.55 else 5.0
        if "remove" in lowered or "移除" in lowered:
            score += 9.0
        return score

    def _alternative_is_skip(self, action: dict) -> bool:
        params = self._params(action)
        text = self._text(
            " ".join(
                str(params.get(key) or "")
                for key in ("id", "type", "name", "title", "choice", "description")
            )
        )
        return "skip" in text or "跳过" in text

    def _screen_attempt(self, observation: dict, ctx, action: dict) -> float:
        if action.get("kind") not in ("shop_buy", "event_choose"):
            return 0.0
        params = self._params(action)
        identity = (
            action.get("kind"),
            str(action.get("handle") or ""),
            str(
                params.get("id") or params.get("choiceId") or params.get("index") or ""
            ),
        )
        return -1000.0 if identity in self._attempted else 0.0

    def _score(self, action: dict, observation: dict, ctx, graph) -> float:
        kind = action.get("kind")
        if kind == "play_card":
            return self._play_score(action, ctx)
        if kind == "end_turn":
            return -5.0
        if kind == "use_potion":
            return self._potion_score(action, ctx)
        if kind == "drop_potion":
            return -30.0 if ctx.open_potion_slots else -8.0
        if kind == "card_take":
            card = card_for_action(ctx, action)
            return self._card_score(
                card if isinstance(card, dict) else {}, ctx, deck=True
            )
        if kind == "card_alternative":
            return (
                -3.0
                if self._alternative_is_skip(action)
                else self._choice_score(action, ctx)
            )
        if kind == "reward_take":
            return self._reward_score(action, ctx)
        if kind == "reward_skip":
            return 0.0
        if kind == "shop_buy":
            return self._shop_score(action, ctx) + self._screen_attempt(
                observation, ctx, action
            )
        if kind == "shop_leave":
            return 0.0
        if kind == "treasure_open":
            return 50.0
        if kind == "act_proceed":
            return 50.0
        if kind == "map_go":
            return self._map_score(action, ctx, graph)
        if kind in ("event_choose", "rest_choose"):
            return self._choice_score(action, ctx) + self._screen_attempt(
                observation, ctx, action
            )
        return 0.0

    @staticmethod
    def _summary(action: dict) -> str:
        kind = action.get("kind")
        messages = {
            "play_card": "按当前目标与攻防收益出牌",
            "end_turn": "结束回合，保留后续资源",
            "use_potion": "用药剂应对当前战斗压力",
            "drop_potion": "整理药剂槽位",
            "card_take": "选择有助于牌组成长的卡牌",
            "card_alternative": "按当前牌组选择奖励选项",
            "reward_take": "领取当前收益较高的奖励",
            "reward_skip": "跳过不合适的奖励",
            "shop_buy": "购买当前牌组需要的物品",
            "shop_leave": "保留金币并离开商店",
            "treasure_open": "开启宝箱获取资源",
            "act_proceed": "继续前进",
            "map_go": "结合生命值与后续路线选择节点",
            "event_choose": "选择收益与风险更合适的事件选项",
            "rest_choose": "根据生命值选择休息点行动",
        }
        return messages.get(kind, "选择当前合法行动")

    def _decide_actions(self, observation: dict):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation)
        ctx = extract_context(observation)
        screen = (
            ctx.act_index,
            ctx.total_floor,
            self._text(ctx.awaiting),
            self._text(ctx.room_type),
            self._text(ctx.event_data.get("id"))
            if isinstance(ctx.event_data, dict)
            else "",
        )
        if screen != self._screen_key:
            self._screen_key = screen
            self._attempted.clear()

        graph = None
        if any(action.get("kind") == "map_go" for action in actions):
            try:
                graph = MapGraph.from_observation(observation)
            except (TypeError, ValueError, KeyError, AttributeError):
                pass

        ranked = sorted(
            (
                (action, float(self._score(action, observation, ctx, graph)))
                for action in actions
            ),
            key=lambda pair: (-pair[1], pair[0]["actionId"]),
        )
        chosen = ranked[0][0]

        if chosen.get("kind") == "card_alternative" and self._alternative_is_skip(
            chosen
        ):
            self._skipped_card_rewards.add(self._floor(ctx))
        if chosen.get("kind") in ("shop_buy", "event_choose"):
            params = self._params(chosen)
            self._attempted.add(
                (
                    chosen.get("kind"),
                    str(chosen.get("handle") or ""),
                    str(
                        params.get("id")
                        or params.get("choiceId")
                        or params.get("index")
                        or ""
                    ),
                )
            )

        return choose_action(
            chosen,
            summary=self._summary(chosen),
            scored=ranked[:3],
        )

    def decide_selection(self, observation: dict, scope: dict):
        ctx = extract_context(observation)
        candidates = [
            candidate
            for candidate in (scope.get("candidates") or [])
            if isinstance(candidate, dict) and isinstance(candidate.get("index"), int)
        ]
        prompt = self._text(scope.get("prompt"))
        intent = self._text(scope.get("screen")) + " " + prompt
        discard = any(
            word in intent
            for word in (
                "discard",
                "exhaust",
                "remove",
                "transform",
                "弃",
                "消耗",
                "移除",
                "变化",
            )
        )
        upgrade = any(word in intent for word in ("upgrade", "smith", "升级", "锻造"))
        scored = []
        for candidate in candidates:
            card = candidate.get("card")
            if not isinstance(card, dict):
                card = candidate
            value = self._card_score(card, ctx, deck=True)
            if upgrade and parse_card_features(card).upgraded:
                value -= 20.0
            scored.append((candidate["index"], -value if discard else value))
        scored.sort(key=lambda pair: (-pair[1], pair[0]))

        minimum = scope.get("min", 0)
        maximum = scope.get("max", len(candidates))
        minimum = minimum if isinstance(minimum, int) else 0
        maximum = maximum if isinstance(maximum, int) else len(candidates)
        count = min(max(minimum, 0), max(maximum, 0), len(scored))
        indices = [index for index, _ in scored[:count]]
        return make_selection_decision(
            scope,
            indices,
            prefer_min=True,
            summary="按选择提示与牌组价值挑选卡牌",
        )

    def decide_combat(self, observation: dict):
        return self._decide_actions(observation)

    def decide_card_reward(self, observation: dict):
        return self._decide_actions(observation)

    def decide_reward(self, observation: dict):
        return self._decide_actions(observation)

    def decide_map(self, observation: dict):
        return self._decide_actions(observation)

    def decide_shop(self, observation: dict):
        return self._decide_actions(observation)

    def decide_rest(self, observation: dict):
        return self._decide_actions(observation)

    def decide_event(self, observation: dict):
        return self._decide_actions(observation)

    def decide_treasure(self, observation: dict):
        return self._decide_actions(observation)

    def decide_act(self, observation: dict):
        return self._decide_actions(observation)

    def decide_other(self, observation: dict):
        return self._decide_actions(observation)


ALGORITHMS = {
    "fool_a0_gpt6sol": (
        lambda params: FoolA0Bot(),
        {
            "display_name": "愚者A0 · GPT-6-Sol",
            "family": "Fool-A0",
            "color": "#f97316",
            "version": "1.0.0",
            "description": "愚者A0：依照可见牌效安排出牌、成长路线与资源使用。",
        },
    ),
}
