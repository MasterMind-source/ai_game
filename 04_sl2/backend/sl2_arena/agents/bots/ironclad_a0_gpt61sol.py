"""IRONCLAD A0: deterministic, intent-aware Burning Blood tempo bot.

Combat: spend energy on kills that prevent attacks; block only useful damage.
Scale through Strength, Vulnerable, repeated attacks, and productive Exhaust.
Burning Blood is expected post-combat recovery, never protection from lethal.
Outside combat: pursue elites with health, potions, and a competent deck;
compare complete map paths, prefer useful upgrades and starter/curse removal.
Heal before dangerous routes when recovery is insufficient. Preserve potions
for elites/bosses unless they prevent major damage; respect slot opportunity.
Selections interpret prompts for discard/exhaust/remove/transform/upgrade,
return and bundles, with SDK enforcement of all selection count constraints.
"""

import json
import math

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    AgentDecision,
    MapGraph,
    extract_context,
    card_for_action,
    target_enemy_for_action,
    parse_card_features,
    parse_effect_text,
    effective_hp,
    enemy_incoming_damage,
    total_incoming_damage,
    classify_selection_intent,
    classify_card_alternative,
    make_selection_decision,
    choose_action,
    safe_fallback_decision,
)


def _number(value, default=0.0):
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (ValueError, TypeError, OverflowError):
        return default


def _text(item):
    if not isinstance(item, dict):
        return str(item or "")
    return " ".join(
        str(item.get(k) or "")
        for k in ("id", "name", "title", "description", "renderedDesc", "type")
    ).lower()


def _contains(text, words):
    return any(word in text for word in words)


class IroncladA0Bot(BaseArenaBot):
    def __init__(self):
        super().__init__()
        self.on_run_start("")

    def on_run_start(self, seed: str) -> None:
        self._skipped_cards = set()
        self._attempts = {}
        self._cached_key = None
        self._cached_decision = None

    @staticmethod
    def _floor(ctx):
        return (ctx.act_index, ctx.total_floor)

    @staticmethod
    def _signature(action):
        return (
            action.get("kind", ""),
            json.dumps(
                action.get("params") or {},
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        )

    def _screen(self, ctx, observation):
        event = observation.get("event") or {}
        return (
            self._floor(ctx),
            observation.get("awaiting"),
            ctx.room_type,
            event.get("id", event.get("title", "")),
        )

    def _quality(self, card, ctx):
        f = parse_card_features(card)
        if f.is_curse_or_status or f.unplayable:
            return -30.0
        cost = max(0.0, _number(f.energy_cost))
        damage = _number(f.total_damage)
        value = (
            damage * 0.70
            + _number(f.block) * 0.72
            + _number(f.draw) * 3.8
            + _number(f.energy_gain) * 5.0
            + _number(f.heal) * 3.0
            + _number(f.gain_strength) * 5.5
            + _number(f.apply_vulnerable) * 2.6
            + _number(f.apply_weak) * 2.7
            - cost * 3.5
        )
        if f.is_aoe:
            value += 5.0
        if f.upgraded:
            value += 2.0
        text = _text(card)
        if _contains(text, ("strike", "打击", "defend", "防御")):
            value -= 4.0
        if _contains(text, ("offering", "祭品", "battle trance", "战斗专注")):
            value += 9.0
        if f.exhausts and (f.draw or f.energy_gain or f.gain_strength):
            value += 2.5
        return value

    def _deck_threshold(self, ctx):
        size = len(ctx.master_deck)
        return 4.5 + max(0, size - 13) * 0.6 + max(0, ctx.act_index - 1)

    def _combat_score(self, ctx, action):
        kind = action.get("kind")
        incoming = total_incoming_damage(ctx.living_enemies)
        need = max(0.0, incoming - ctx.block)
        danger = need >= ctx.hp
        if kind == "end_turn":
            return -4.0 if need else 0.0
        if kind == "drop_potion":
            return -100.0
        if kind == "use_potion":
            params = action.get("params") or {}
            slot = params.get("slot", params.get("slotIndex", params.get("potionSlot")))
            potion = next((p for p in ctx.potions if p.get("slot") == slot), None)
            if potion is None:
                potion = params
            effect = parse_effect_text(_text(potion))
            enemy = target_enemy_for_action(ctx, action)
            damage = _number(effect.damage)
            kill = bool(enemy and damage >= effective_hp(enemy) and damage > 0)
            saved = min(need, _number(effect.block))
            if kill:
                saved += enemy_incoming_damage(enemy)
            benefit = (
                damage * 0.8
                + saved * 2.0
                + min(ctx.max_hp - ctx.hp, _number(effect.heal)) * 2.5
                + _number(effect.energy_gain) * 5
                + _number(effect.draw) * 2.5
            )
            reserve = (
                9 if _contains(str(ctx.room_type).lower(), ("elite", "boss")) else 19
            )
            if ctx.open_potion_slots:
                reserve += 3
            if danger:
                reserve = 0
                benefit += 12
            return benefit - reserve
        if kind != "play_card":
            return -20.0
        card = card_for_action(ctx, action)
        f = parse_card_features(card)
        enemy = target_enemy_for_action(ctx, action)
        if f.unplayable:
            return -100.0
        damage = _number(f.total_damage)
        # Descriptions may already include modifiers: do not multiply them twice.
        # A kill bonus uses the SDK's conservative visible-card damage estimate.
        victims = ctx.hittable_enemies if f.is_aoe else ([enemy] if enemy else [])
        dealt = sum(min(damage, effective_hp(e)) for e in victims)
        kills = [e for e in victims if damage > 0 and f.can_kill(e)]
        saved = sum(enemy_incoming_damage(e) for e in kills)
        useful_block = min(need, _number(f.block))
        score = dealt * 1.1 + useful_block * (2.0 if danger else 1.35)
        score += len(kills) * 16 + min(need, saved) * 2.1
        if kills and len(kills) == len(ctx.living_enemies):
            score += 90
        score += min(ctx.max_hp - ctx.hp, _number(f.heal)) * 3
        energy = _number(f.energy_cost)
        if f.is_x_cost:
            energy = ctx.energy
        score -= max(0, energy) * 1.8
        score += _number(f.energy_gain) * 7
        score += _number(f.draw) * (3.8 if ctx.energy > max(0, energy) else 0.9)
        score += _number(f.gain_strength) * (5 if ctx.turn <= 3 else 3)
        score += _number(f.apply_vulnerable) * (3.5 if ctx.energy > energy else 1)
        score += _number(f.apply_weak) * (3 if need else 1)
        if f.exhausts and (f.draw or f.energy_gain):
            score += 2
        if f.is_curse_or_status:
            score -= 5
        # Penalize visible self-harm, particularly when incoming damage is lethal.
        effect = parse_effect_text(str(card.get("renderedDesc") or ""))
        score -= _number(effect.hp_loss) * (6 if danger else 1.8)
        if ctx.hp <= _number(effect.hp_loss):
            score -= 200
        return score

    def _effect_score(self, ctx, params):
        text = _text(params)
        e = parse_effect_text(text)
        missing = max(0, ctx.max_hp - ctx.hp)
        value = min(missing, _number(e.heal)) * (1.8 if ctx.hp_ratio < 0.55 else 0.7)
        value += _number(e.max_hp_gain) * 1.5 + _number(e.gold_gain) * 0.13
        value -= _number(e.gold_loss) * 0.13 + _number(e.max_hp_loss) * 2
        value -= _number(e.hp_loss) * (3 if ctx.hp_ratio < 0.5 else 1.2)
        value += 15 * bool(e.obtain_relic) + 9 * bool(e.remove_card)
        value += 7 * bool(e.upgrade_card) + 3 * bool(e.transform_card)
        value += (5 if ctx.open_potion_slots else 0) * bool(e.obtain_potion)
        value -= 18 * _number(e.curse_risk)
        if _number(e.hp_loss) >= ctx.hp:
            value -= 1000
        return value

    def _map_scores(self, ctx, observation, actions):
        graph = MapGraph.from_observation(observation)
        ready = ctx.hp_ratio > 0.68 and len(ctx.master_deck) >= 12
        elite = 9 if ready else (-12 if ctx.hp_ratio < 0.45 else 1)
        weights = {
            "Monster": 2.0 if ctx.act_index <= 1 else 0.5,
            "Elite": elite,
            "RestSite": 9 if ctx.hp_ratio < 0.55 else 3,
            "Shop": 6 if ctx.gold >= 130 else -1,
            "Treasure": 9,
            "Unknown": 2,
            "Boss": 0,
            "SecondBoss": 0,
        }
        scores = {}
        for action in actions:
            if action.get("kind") != "map_go":
                continue
            p = action.get("params") or {}
            col, row = p.get("col"), p.get("row")
            if col is None or row is None:
                continue
            score = graph.best_path_score(col, row, weights)
            rest_distance = graph.distance_to_next(col, row, "RestSite")
            if ctx.hp_ratio < 0.5 and rest_distance is not None:
                score += 6.0 / (1 + max(0, rest_distance))
            scores[action["actionId"]] = _number(score)
        return scores

    def _score(self, ctx, observation, action, map_scores):
        kind = action.get("kind", "")
        p = action.get("params") or {}
        if kind in ("play_card", "end_turn", "use_potion", "drop_potion"):
            return self._combat_score(ctx, action)
        if kind == "card_take":
            return self._quality(
                card_for_action(ctx, action), ctx
            ) - self._deck_threshold(ctx)
        if kind == "card_alternative":
            alternative = str(classify_card_alternative(action)).lower()
            if "skip" in alternative or _contains(_text(p), ("skip", "跳过")):
                return 0.0
            return self._effect_score(ctx, p) + 0.1
        if kind == "reward_skip":
            return -1.0
        if kind == "reward_take":
            text = _text(p)
            if "cardreward" in text or str(p.get("type", "")).lower() == "card":
                return -100 if self._floor(ctx) in self._skipped_cards else 10
            if "potion" in text:
                return 7 if ctx.open_potion_slots else -3
            if "gold" in text:
                return 25 + _number(p.get("gold")) * 0.01
            if "relic" in text:
                return 30
            return 12 + self._effect_score(ctx, p)
        if kind == "map_go":
            return map_scores.get(action["actionId"], 0.0)
        if kind == "shop_leave":
            return 0.0
        if kind == "shop_buy":
            cost = _number(p.get("cost"))
            if cost > ctx.gold:
                return -1000
            entry = str(p.get("entryType", ""))
            score = -5.0
            if entry == "card":
                score = (
                    self._quality(card_for_action(ctx, action), ctx)
                    - self._deck_threshold(ctx)
                    - 2
                )
            elif entry == "card_removal":
                worst = min((self._quality(c, ctx) for c in ctx.master_deck), default=0)
                score = 13 if worst < -10 else (8 if worst < 3 else -3)
            elif entry == "relic":
                score = 15 + self._effect_score(ctx, p) * 0.3
            elif entry == "potion":
                score = (
                    (8 if ctx.hp_ratio < 0.6 else 3) if ctx.open_potion_slots else -20
                )
            else:
                score = self._effect_score(ctx, p)
            return score - cost * 0.065
        if kind == "rest_choose":
            text = _text(p)
            score = self._effect_score(ctx, p)
            if _contains(text, ("rest", "heal", "休息", "治疗", "恢复")):
                # Burning Blood is an allowance for one likely combat, not current HP.
                recovery = min(ctx.max_hp - ctx.hp, ctx.max_hp * 0.3)
                score = recovery * (1.1 if ctx.hp_ratio < 0.55 else 0.35)
                if ctx.hp_ratio < 0.35:
                    score += 25
            elif _contains(text, ("smith", "upgrade", "锻造", "升级")):
                score = 13 if ctx.hp_ratio >= 0.5 else 5
            elif _contains(text, ("remove", "purge", "移除")):
                score += 7
            return score
        if kind == "event_choose":
            return self._effect_score(ctx, p) + 1
        if kind == "treasure_open":
            return 30
        if kind == "act_proceed":
            return 30
        return -10.0

    def _decide_actions(self, observation):
        ctx = extract_context(observation)
        actions = list(observation.get("legalActions") or ())
        if not actions:
            return safe_fallback_decision(observation, reason="当前没有可执行动作")
        cache_key = json.dumps(
            observation, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        if cache_key == self._cached_key:
            return self._cached_decision
        maps = (
            self._map_scores(ctx, observation, actions)
            if any(a.get("kind") == "map_go" for a in actions)
            else {}
        )
        screen = self._screen(ctx, observation)
        attempts = self._attempts.setdefault(screen, {})
        scored = []
        for action in actions:
            score = self._score(ctx, observation, action, maps)
            if action.get("kind") in ("shop_buy", "event_choose"):
                # Persist across repeated screens; stable params ignore action-ID churn.
                score -= 10000 * attempts.get(self._signature(action), 0)
            scored.append((action, _number(score, -1000)))
        scored.sort(key=lambda pair: (-pair[1], pair[0]["actionId"]))
        chosen = scored[0][0]
        kind = chosen.get("kind")
        if kind in ("shop_buy", "event_choose"):
            signature = self._signature(chosen)
            attempts[signature] = attempts.get(signature, 0) + 1
        if kind == "card_alternative":
            alternative = str(classify_card_alternative(chosen)).lower()
            if "skip" in alternative or _contains(
                _text(chosen.get("params") or {}), ("skip", "跳过")
            ):
                self._skipped_cards.add(self._floor(ctx))
        summaries = {
            "play_card": "结合斩杀、敌方意图与有效格挡，优先提高本回合收益",
            "end_turn": "剩余行动收益不足，结束回合",
            "use_potion": "药水可显著降低风险或加速结束战斗",
            "drop_potion": "依据当前合法选项处理药水槽位",
            "card_take": "补强输出、防御或运转，控制牌组膨胀",
            "card_alternative": "比较选牌与替代收益，维持牌组质量",
            "reward_take": "领取有用奖励，避免重开奖励循环",
            "reward_skip": "其余奖励价值不足或已跳过，继续前进",
            "map_go": "综合后续整条路线、血量与休息点选择道路",
            "shop_buy": "按牌组提升与金币成本购买，避免重复无效操作",
            "shop_leave": "保留金币并离开商店",
            "rest_choose": "结合当前血量、战后恢复与升级收益选择营地行动",
            "event_choose": "权衡生命、金币与永久收益，避免重复选项",
            "treasure_open": "开启宝箱取得资源",
            "act_proceed": "继续下一阶段",
        }
        result = choose_action(
            chosen,
            summary=summaries.get(kind, "选择当前收益较高的合法行动"),
            scored=scored[:3],
        )
        self._cached_key, self._cached_decision = cache_key, result
        return result

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        ctx = extract_context(observation)
        intent = str(classify_selection_intent(scope)).lower()
        text = intent + " " + str(scope.get("prompt") or "").lower()
        negative = _contains(
            text,
            (
                "discard",
                "exhaust",
                "remove",
                "transform",
                "purge",
                "弃",
                "消耗",
                "移除",
                "变形",
                "转化",
            ),
        )
        upgrade = _contains(text, ("upgrade", "升级"))
        ranked = []
        for candidate in scope.get("candidates") or ():
            card = candidate.get("card") or candidate
            bundle = candidate.get("cards")
            quality = (
                sum(self._quality(c, ctx) for c in bundle)
                if isinstance(bundle, list)
                else self._quality(card, ctx)
            )
            score = -quality if negative else quality
            if negative and _contains(text, ("discard", "exhaust", "弃", "消耗")):
                f = parse_card_features(card)
                if _number(f.energy_cost) > ctx.energy:
                    score += 6
                if f.ethereal and "exhaust" in text:
                    score -= 2
            if upgrade:
                f = parse_card_features(card)
                score = (
                    quality * 0.5 + _number(f.draw) * 2 + _number(f.gain_strength) * 3
                )
                if f.upgraded:
                    score -= 50
            ranked.append((candidate["index"], _number(score)))
        ranked.sort(key=lambda pair: (-pair[1], pair[0]))
        return make_selection_decision(
            scope,
            [index for index, _ in ranked],
            prefer_min=True,
            prefer_cancel=False,
            summary="按提示选择：优化弃牌、消耗、移除、升级或取回目标",
        )

    def decide_combat(self, observation):
        return self._decide_actions(observation)

    def decide_card_reward(self, observation):
        return self._decide_actions(observation)

    def decide_reward(self, observation):
        return self._decide_actions(observation)

    def decide_map(self, observation):
        return self._decide_actions(observation)

    def decide_shop(self, observation):
        return self._decide_actions(observation)

    def decide_rest(self, observation):
        return self._decide_actions(observation)

    def decide_event(self, observation):
        return self._decide_actions(observation)

    def decide_treasure(self, observation):
        return self._decide_actions(observation)

    def decide_act(self, observation):
        return self._decide_actions(observation)

    def decide_other(self, observation):
        return self._decide_actions(observation)


ALGORITHMS = {
    "ironclad_a0_gpt61sol": (
        lambda params: IroncladA0Bot(),
        {
            "display_name": "铁甲A0 · GPT-6.1-Sol",
            "family": "Ironclad-A0",
            "color": "#f59e0b",
            "version": "1.0.0",
            "description": "铁甲A0：意图驱动的斩杀与有效格挡，兼顾燃烧之血恢复、路线规划和奖励防循环。",
        },
    ),
}
