"""Silent A0 bot for SL2 Arena.

Character: SILENT, ascension 0; starting HP 70.
Starting relic: RING_OF_THE_SNAKE, providing two extra opening-turn cards.

Combat priorities:
- Spend actual energy efficiently; use Neutralize's free Weak before attacks.
- Prevent HP loss with efficient block and Weak, accounting for current block.
- Concentrate damage on kills; value poison lethal, poison scaling, Shivs and
  their observed payoffs, Dexterity, and card draw.
- Use Survivor's discard selection to preserve useful remaining-turn cards.
- Spend potions to prevent substantial damage or secure important kills.

Out-of-combat priorities:
- Silent has no innate post-combat healing: protect HP and retain rest access.
- Prefer efficient defense, poison/scaling, useful upgrades, and basic removals.
- Take elites when healthy and adequately equipped; reduce route risk at low HP.
- Heal when necessary, otherwise upgrade. Remove curses before basic cards.
- Selection screens follow their prompt, candidate indices, and count bounds.
  Discard/exhaust/remove weak cards; retrieve/play/retain useful cards.

All choices use public observations and deterministic, bounded heuristics.
"""

import json
import math

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    AgentDecision,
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
)


class SilentA0GPT61SolBot(BaseArenaBot):
    def on_run_start(self, seed: str) -> None:
        self._skipped_card_rewards = set()
        self._attempted_choices = {}

    def _ensure_state(self):
        if not hasattr(self, "_skipped_card_rewards"):
            self.on_run_start("")

    @staticmethod
    def _text(value):
        if isinstance(value, dict):
            return " ".join(
                str(value.get(key) or "")
                for key in (
                    "id",
                    "name",
                    "title",
                    "type",
                    "renderedDesc",
                    "description",
                    "text",
                    "label",
                )
            )
        return str(value or "")

    @staticmethod
    def _number(value, default=0.0):
        try:
            result = float(value)
            return result if math.isfinite(result) else default
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _floor(ctx):
        return ctx.act_index, ctx.total_floor

    def _signature(self, action):
        return (
            action.get("kind", ""),
            json.dumps(
                action.get("params") or {},
                sort_keys=True,
                ensure_ascii=False,
                default=str,
            ),
        )

    def _screen(self, ctx, phase):
        event = ctx.event_data or {}
        event_id = (
            event.get("id", event.get("title", "")) if isinstance(event, dict) else ""
        )
        return self._floor(ctx) + (phase, str(event_id))

    def _finish(self, observation, rows, summary, screen=None):
        """Return up to three distinct legal action dictionaries, chosen first."""
        self._ensure_state()
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(
                observation, reason="当前没有可评分的合法动作"
            )

        values = {}
        for action, score in rows:
            action_id = action.get("actionId")
            score = self._number(score, -100000.0)
            values[action_id] = max(values.get(action_id, -100000.0), score)

        unique = {}
        for action in actions:
            unique.setdefault(action["actionId"], action)
        ranked = sorted(
            unique.values(),
            key=lambda action: (
                -values.get(action["actionId"], -1000.0),
                action["actionId"],
            ),
        )
        chosen = ranked[0]
        if screen is not None:
            self._attempted_choices.setdefault(screen, set()).add(
                self._signature(chosen)
            )
        return choose_action(
            chosen,
            summary=summary,
            scored=[
                (action, values.get(action["actionId"], -1000.0))
                for action in ranked[:3]
            ],
        )

    def _power(self, entity, keyword):
        powers = entity.get("powers") or []
        if isinstance(powers, dict):
            powers = [
                dict(value, id=key)
                if isinstance(value, dict)
                else {"id": key, "amount": value}
                for key, value in powers.items()
            ]
        amount = 0.0
        for power in powers:
            if not isinstance(power, dict):
                continue
            if keyword in self._text(power).lower():
                amount += self._number(
                    power.get("amount", power.get("stacks", power.get("value", 0)))
                )
        return max(0.0, amount)

    def _card_value(self, ctx, card):
        f = parse_card_features(card)
        if f.is_curse_or_status or f.unplayable:
            return -25.0

        damage = self._number(f.total_damage)
        value = (
            damage * 0.62
            + self._number(f.block) * 0.90
            + self._number(f.draw) * 3.3
            + self._number(f.energy_gain) * 5.0
            + self._number(f.heal) * 2.3
            + self._number(f.apply_weak) * 2.8
            + self._number(f.apply_vulnerable) * 1.5
            + self._number(f.apply_poison) * 2.0
            + self._number(f.gain_dexterity) * 5.0
            + self._number(f.gain_strength) * 4.0
        )
        value -= max(0.0, self._number(f.energy_cost)) * 2.0
        value += 2.0 if f.upgraded else 0.0
        value += 2.0 if f.is_aoe else 0.0
        text = self._text(card).lower()

        deck_text = " ".join(self._text(c).lower() for c in ctx.master_deck)
        poison_build = any(k in deck_text for k in ("poison", "毒"))
        shiv_build = any(k in deck_text for k in ("shiv", "小刀"))
        if poison_build and any(k in text for k in ("poison", "毒")):
            value += 3.0
        if shiv_build and any(
            k in text
            for k in ("accuracy", "精准", "after image", "余像", "小刀", "shiv")
        ):
            value += 3.0
        if any(
            k in text
            for k in ("footwork", "步法", "noxious", "毒雾", "催化", "catalyst")
        ):
            value += 4.0
        if any(k in text for k in ("strike", "打击", "defend", "防御")):
            value -= 3.0
        if ctx.hp_ratio < 0.55:
            value += min(5.0, self._number(f.block) * 0.35)
        return value

    def decide_combat(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = extract_context(observation)
        incoming = self._number(total_incoming_damage(ctx.living_enemies))
        exposed = max(0.0, incoming - self._number(ctx.block))
        enemies = list(ctx.living_enemies)
        rows = []

        for action in observation.get("legalActions") or []:
            kind = action.get("kind")
            params = action.get("params") or {}
            score = -80.0

            if kind == "end_turn":
                score = 0.0
            elif kind == "play_card":
                card = card_for_action(ctx, action)
                f = parse_card_features(card)
                target = target_enemy_for_action(ctx, action)
                affected = enemies if f.is_aoe else ([target] if target else [])
                cost = (
                    self._number(ctx.energy)
                    if f.is_x_cost
                    else max(0.0, self._number(f.energy_cost))
                )
                score = 2.5 - 1.1 * cost - 1.5 * self._number(f.star_cost)
                damage = max(0.0, self._number(f.total_damage))

                for enemy in affected:
                    hp = max(1.0, self._number(effective_hp(enemy), 1.0))
                    poison = self._power(enemy, "poison") + self._power(enemy, "中毒")
                    dealt = min(damage, hp)
                    score += 0.95 * dealt
                    if damage >= hp and damage > 0:
                        score += 15.0 + 1.7 * enemy_incoming_damage(enemy)
                    elif damage + poison >= hp and damage > 0:
                        score += 9.0 + 0.8 * enemy_incoming_damage(enemy)
                    score += min(self._number(f.apply_poison), hp) * (
                        1.0 if hp <= damage + poison else 2.1
                    )
                    if poison >= hp and damage < hp:
                        score -= dealt * 0.7
                    if self._power(enemy, "weak") <= 0:
                        score += (
                            min(
                                exposed,
                                self._number(enemy_incoming_damage(enemy)) * 0.25,
                            )
                            * min(1.0, self._number(f.apply_weak))
                            * 1.6
                        )
                    score += self._number(f.apply_vulnerable) * (
                        2.6 if self._number(ctx.energy) > cost else 0.8
                    )

                block = max(0.0, self._number(f.block))
                score += min(block, exposed) * (1.65 if ctx.hp_ratio < 0.45 else 1.2)
                score += min(max(0.0, block - exposed), 4.0) * 0.06
                score += self._number(f.heal) * (2.8 if ctx.hp_ratio < 0.6 else 1.5)
                score += self._number(f.energy_gain) * 5.0
                score += self._number(f.draw) * (
                    3.2 if self._number(ctx.energy) > cost else 0.8
                )
                long_fight = any(self._number(e.get("hp")) > 35 for e in enemies)
                scale = 1.5 if long_fight else 0.8
                score += scale * (
                    self._number(f.gain_dexterity) * 4.5
                    + self._number(f.gain_strength) * 3.5
                )
                if str(f.card_type).lower() == "power":
                    score += 6.0 if long_fight else 1.0
                if f.ethereal:
                    score += 0.6
                if f.unplayable or f.is_curse_or_status:
                    score -= 50.0

                # Descriptions capture Silent effects not represented by numbers.
                text = self._text(card).lower()
                if any(k in text for k in ("shiv", "小刀")):
                    free_hand_space = max(0, 10 - len(ctx.hand) + 1)
                    score += min(free_hand_space, 3) * 2.1
                if any(k in text for k in ("catalyst", "催化")):
                    poison = max(
                        (
                            self._power(e, "poison") + self._power(e, "中毒")
                            for e in affected
                        ),
                        default=0.0,
                    )
                    score += min(30.0, poison * 2.0)
                if f.triggers_selection and exposed == 0 and block > 0:
                    score -= 1.5

            elif kind == "use_potion":
                target = target_enemy_for_action(ctx, action)
                potion = dict(params)
                slot = params.get(
                    "slot", params.get("slotIndex", params.get("potionSlot"))
                )
                for item in ctx.potions:
                    if not isinstance(item, dict) or item.get("empty"):
                        continue
                    if (slot is not None and item.get("slot") == slot) or (
                        params.get("potionId") is not None
                        and item.get("id") == params.get("potionId")
                    ):
                        potion = item
                        break
                effect = parse_effect_text(self._text(potion))
                score = -8.0
                score += min(exposed, self._number(effect.block)) * 1.7
                score += (
                    min(
                        self._number(ctx.max_hp) - self._number(ctx.hp),
                        self._number(effect.heal),
                    )
                    * 1.9
                )
                if target:
                    hp = self._number(effective_hp(target), 1.0)
                    score += min(hp, self._number(effect.damage)) * 0.65
                    if self._number(effect.damage) >= hp:
                        score += 12.0 + enemy_incoming_damage(target)
                elif effect.aoe:
                    score += sum(
                        min(self._number(effective_hp(e)), self._number(effect.damage))
                        * 0.6
                        for e in enemies
                    )
                if exposed >= max(8.0, self._number(ctx.hp) * 0.3):
                    score += 8.0
                if exposed >= self._number(ctx.hp):
                    score += 22.0
                if not ctx.open_potion_slots:
                    score += 2.0
                if exposed > 8:
                    score += self._number(effect.energy_gain) * 4.0
                    score += self._number(effect.draw) * 1.5

            rows.append((action, score))

        return self._finish(
            observation,
            rows,
            "优先击杀与虚弱减伤，按剩余威胁补防御；长战保留毒与成长收益。",
        )

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = extract_context(observation)
        rows = []
        deck_size = len(ctx.master_deck)
        threshold = 8.0 + max(0, deck_size - 16) * 0.55
        for action in observation.get("legalActions") or []:
            kind = action.get("kind")
            score = -20.0
            if kind == "card_take":
                score = self._card_value(ctx, card_for_action(ctx, action)) - threshold
            elif kind == "card_alternative":
                alternative = (
                    str(classify_card_alternative(action))
                    + " "
                    + self._text(action.get("params") or {})
                ).lower()
                score = 0.0 if any(k in alternative for k in ("skip", "跳过")) else -1.0
            rows.append((action, score))

        decision = self._finish(
            observation, rows, "只收取改善防御、毒或小刀体系的牌，避免无效扩张。"
        )
        chosen = next(
            (
                a
                for a in observation.get("legalActions") or []
                if a["actionId"] == decision.action_id
            ),
            None,
        )
        if chosen and chosen.get("kind") == "card_alternative":
            alternative = (
                str(classify_card_alternative(chosen))
                + " "
                + self._text(chosen.get("params") or {})
            ).lower()
            # A non-taking exit must not reopen the same CardReward.
            if any(k in alternative for k in ("skip", "跳过", "leave", "离开")):
                self._skipped_card_rewards.add(self._floor(ctx))
        return decision

    def decide_reward(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = extract_context(observation)
        rows = []
        skipped = self._floor(ctx) in self._skipped_card_rewards
        for action in observation.get("legalActions") or []:
            kind = action.get("kind")
            params = action.get("params") or {}
            text = self._text(params).lower()
            score = -30.0
            if kind == "reward_skip":
                score = 0.0
            elif kind == "reward_take":
                score = 12.0
                if "cardreward" in text or "card_reward" in text:
                    score = -100.0 if skipped else 5.0
                elif "relic" in text or "遗物" in text:
                    score = 25.0
                elif "gold" in text or "金币" in text:
                    score = 18.0
                elif "potion" in text or "药水" in text:
                    score = 10.0 if ctx.open_potion_slots else -3.0
            rows.append((action, score))
        return self._finish(
            observation, rows, "先领取遗物与金币，已跳过的本层卡牌奖励不再打开。"
        )

    def decide_map(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        graph = MapGraph.from_observation(observation)
        healthy = ctx.hp_ratio >= 0.75
        weights = {
            "Monster": 1.4 if ctx.hp_ratio >= 0.5 else -1.0,
            "Elite": 3.8 if healthy and len(ctx.master_deck) >= 14 else -4.0,
            "RestSite": 5.0 if ctx.hp_ratio < 0.6 else 2.2,
            "Shop": 3.2 if self._number(ctx.gold) >= 130 else 0.2,
            "Treasure": 4.2,
            "Unknown": 1.8 if ctx.hp_ratio < 0.6 else 1.2,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        rows = []
        for action in observation.get("legalActions") or []:
            score = -100.0
            if action.get("kind") == "map_go":
                p = action.get("params") or {}
                col, row = p.get("col"), p.get("row")
                score = weights.get(p.get("type"), 0.0)
                if col is not None and row is not None:
                    score += 0.45 * graph.best_path_score(col, row, weights)
                    distance = graph.distance_to_next(col, row, "RestSite")
                    if ctx.hp_ratio < 0.5 and distance is not None:
                        score += 5.0 / (1.0 + max(0, distance))
                if p.get("type") == "Elite" and ctx.hp_ratio < 0.55:
                    score -= 12.0
            rows.append((action, score))
        return self._finish(
            observation, rows, "猎手缺少战后自疗，结合后续休息点与血量控制精英风险。"
        )

    def decide_shop(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = extract_context(observation)
        screen = self._screen(ctx, "shop")
        attempted = self._attempted_choices.get(screen, set())
        rows = []
        for action in observation.get("legalActions") or []:
            kind = action.get("kind")
            p = action.get("params") or {}
            score = -50.0
            if kind == "shop_leave":
                score = 0.0
            elif kind == "shop_buy":
                cost = self._number(p.get("cost"))
                entry = str(p.get("entryType", "")).lower()
                if cost > self._number(ctx.gold):
                    score = -1000.0
                elif entry == "card_removal":
                    bad_cards = [
                        c
                        for c in ctx.master_deck
                        if parse_card_features(c).is_curse_or_status
                        or any(
                            k in self._text(c).lower()
                            for k in ("strike", "defend", "打击", "防御")
                        )
                    ]
                    score = (15.0 if bad_cards else -5.0) - cost * 0.055
                elif entry == "card":
                    score = (
                        self._card_value(ctx, card_for_action(ctx, action))
                        - 8.0
                        - cost * 0.07
                        - max(0, len(ctx.master_deck) - 20) * 0.5
                    )
                elif entry == "relic":
                    effect = parse_effect_text(self._text(p))
                    score = (
                        12.0
                        - cost * 0.045
                        + self._number(effect.heal) * 0.3
                        + self._number(effect.energy_gain) * 4.0
                    )
                elif entry == "potion":
                    score = (
                        4.0 + (4.0 if ctx.hp_ratio < 0.5 else 0.0) - cost * 0.12
                        if ctx.open_potion_slots
                        else -10.0
                    )
                if self._signature(action) in attempted:
                    score = -10000.0
            rows.append((action, score))
        return self._finish(
            observation,
            rows,
            "优先移除诅咒与基础牌，购买高效防御和成长；重复无进展选项后离店。",
            screen=screen,
        )

    def decide_rest(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        rows = []
        for action in observation.get("legalActions") or []:
            p = action.get("params") or {}
            text = (str(classify_rest_action(action)) + " " + self._text(p)).lower()
            score = 0.0
            if any(k in text for k in ("heal", "rest", "休息", "恢复", "治疗")):
                score = (
                    25.0
                    if ctx.hp_ratio < 0.55
                    else (11.0 if ctx.hp_ratio < 0.75 else -3.0)
                )
            if any(k in text for k in ("upgrade", "smith", "升级", "锻造")):
                available = any(
                    not parse_card_features(c).upgraded
                    and not parse_card_features(c).is_curse_or_status
                    for c in ctx.master_deck
                )
                score = (10.0 if ctx.hp_ratio >= 0.55 else 3.0) if available else -5.0
            if any(k in text for k in ("remove", "移除")):
                score = 8.0
            rows.append((action, score))
        return self._finish(
            observation, rows, "低血量优先休息保命，血量允许时升级关键防御与成长牌。"
        )

    def decide_event(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = extract_context(observation)
        screen = self._screen(ctx, "event")
        attempted = self._attempted_choices.get(screen, set())
        rows = []
        for action in observation.get("legalActions") or []:
            p = action.get("params") or {}
            text = self._text(p)
            lower = text.lower()
            effect = parse_effect_text(text)
            missing = max(0.0, self._number(ctx.max_hp) - self._number(ctx.hp))
            score = (
                min(missing, self._number(effect.heal)) * 1.4
                + self._number(effect.max_hp_gain) * 1.2
                + self._number(effect.gold_gain) * 0.055
                - self._number(effect.gold_loss) * 0.07
                + self._number(effect.obtain_relic) * 13.0
                + self._number(effect.remove_card) * 9.0
                + self._number(effect.upgrade_card) * 7.0
                + self._number(effect.transform_card) * 4.0
                - self._number(effect.curse_risk) * 16.0
                - self._number(effect.max_hp_loss) * 1.5
                - self._number(effect.hp_loss) * (2.6 if ctx.hp_ratio < 0.6 else 1.25)
            )
            if self._number(effect.hp_loss) >= self._number(ctx.hp):
                score -= 1000.0
            if any(
                k in lower for k in ("leave", "proceed", "continue", "离开", "继续")
            ):
                score += 0.5
            if self._signature(action) in attempted:
                score -= 10000.0
            rows.append((action, score))
        return self._finish(
            observation,
            rows,
            "按可见收益权衡生命与诅咒代价，已尝试但未推进的选项不再重复。",
            screen=screen,
        )

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        ctx = extract_context(observation)
        intent = (
            str(classify_selection_intent(scope)) + " " + str(scope.get("prompt") or "")
        ).lower()
        remove = any(k in intent for k in ("remove", "移除", "删除"))
        discard = any(k in intent for k in ("discard", "弃置", "丢弃"))
        exhaust = any(k in intent for k in ("exhaust", "消耗"))
        upgrade = any(k in intent for k in ("upgrade", "升级"))
        retain = any(k in intent for k in ("retain", "保留"))
        incoming = max(
            0.0,
            self._number(total_incoming_damage(ctx.living_enemies))
            - self._number(ctx.block),
        )
        ranked = []
        for candidate in scope.get("candidates") or []:
            index = candidate.get("index")
            if not isinstance(index, int):
                continue
            f = parse_card_features(candidate)
            value = self._card_value(ctx, candidate)
            text = self._text(candidate).lower()
            if remove or exhaust or discard:
                score = -value
                if f.is_curse_or_status or f.unplayable:
                    score += 45.0
                if any(k in text for k in ("strike", "defend", "打击", "防御")):
                    score += 5.0
                if discard:
                    if self._number(f.energy_cost) > self._number(ctx.energy):
                        score += 9.0
                    score -= min(incoming, self._number(f.block)) * 0.8
                    score -= self._number(f.energy_gain) * 4.0
                    if any(
                        k in text
                        for k in (
                            "when discarded",
                            "if discarded",
                            "被弃置",
                            "被丢弃",
                            "reflex",
                            "tactician",
                            "本能反应",
                            "战术大师",
                        )
                    ):
                        score += 18.0
                if exhaust and f.ethereal:
                    score += 2.0
            elif upgrade:
                score = value + 0.35 * self._number(f.block)
                if f.upgraded or f.is_curse_or_status:
                    score -= 100.0
            else:
                score = value
                if retain:
                    score += 2.0 if f.retains else 0.0
                elif self._number(f.energy_cost) > self._number(ctx.energy):
                    score -= 5.0
                score += min(incoming, self._number(f.block)) * 0.6
                # Bundle candidates may expose descriptive effects directly.
                if scope.get("screen") == "NChooseABundleSelectionScreen":
                    effect = parse_effect_text(self._text(candidate))
                    score += (
                        self._number(effect.obtain_relic) * 10.0
                        + self._number(effect.gold_gain) * 0.05
                        + self._number(effect.heal)
                        - self._number(effect.curse_risk) * 15.0
                    )
            ranked.append((index, self._number(score)))

        ranked.sort(key=lambda pair: (-pair[1], pair[0]))
        return make_selection_decision(
            scope,
            [index for index, _ in ranked],
            prefer_cancel=False,
            prefer_min=remove or discard or exhaust or upgrade,
            summary=(
                "按提示与数量限制选择：弃置低效牌，移除诅咒基础牌，"
                "升级或取回当前最有价值的牌。"
            ),
        )

    def decide_treasure(self, observation: dict) -> AgentDecision:
        return self._finish(
            observation,
            [
                (a, 10.0 if a.get("kind") == "treasure_open" else 0.0)
                for a in observation.get("legalActions") or []
            ],
            "开启宝箱，获取遗物提升后续战斗能力。",
        )

    def decide_act(self, observation: dict) -> AgentDecision:
        return self._finish(
            observation,
            [
                (a, 10.0 if a.get("kind") == "act_proceed" else 0.0)
                for a in observation.get("legalActions") or []
            ],
            "完成本幕结算，继续推进。",
        )

    def decide_other(self, observation: dict) -> AgentDecision:
        actions = observation.get("legalActions") or []
        kinds = {a.get("kind") for a in actions}
        if "play_card" in kinds or "end_turn" in kinds:
            return self.decide_combat(observation)
        routes = (
            ("card_take", self.decide_card_reward),
            ("card_alternative", self.decide_card_reward),
            ("reward_take", self.decide_reward),
            ("reward_skip", self.decide_reward),
            ("shop_buy", self.decide_shop),
            ("shop_leave", self.decide_shop),
            ("map_go", self.decide_map),
            ("rest_choose", self.decide_rest),
            ("event_choose", self.decide_event),
            ("treasure_open", self.decide_treasure),
            ("act_proceed", self.decide_act),
        )
        for kind, handler in routes:
            if kind in kinds:
                return handler(observation)
        return self._finish(
            observation,
            [
                (action, -10.0 if action.get("kind") == "drop_potion" else 0.0)
                for action in actions
            ],
            "依据当前合法选项稳定推进，保留可用消耗品。",
        )


ALGORITHMS = {
    "silent_a0_gpt61sol": (
        lambda params: SilentA0GPT61SolBot(),
        {
            "display_name": "猎手A0 · GPT-6.1-Sol",
            "family": "Silent-A0",
            "color": "#f59e0b",
            "version": "1.0.0",
            "description": (
                "猎手A0：重视虚弱与高效防御，以毒、小刀和成长构筑取胜；"
                "结合血量规划路线，管理药水、移除与奖励防循环。"
            ),
        },
    ),
}
