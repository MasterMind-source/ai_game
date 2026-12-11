"""DEFECT A0：故障A0 · GPT-6-Sol。

角色与经济：
- 故障机器人，进阶 0；初始遗物 Cracked Core（破损核心）提供闪电球。
- 战斗中按实际能量、费用和合法目标决策，先处理致命威胁，再建立冰霜、
  集中与充能球循环；保留能量给更有效的防御，避免无收益的 X 费消耗。
- 以集中、冰霜和额外球位作为持续成长，结合闪电、黑暗与激发收尾。
  估算球位、回合末被动和满球时的先进先出激发收益。
- 战斗外选择适量精英，低血量优先火堆和安全路线；以未来路径评价分支。
  优先移除诅咒和基础攻击，健康时升级，危险时休息。
- 药水用于避免显著失血、完成击杀或为艰难战斗建立成长；不主动丢弃。
- 选择界面遵循提示区分弃置、消耗、移除、升级、变换及获取，
  使用候选索引并交由 SDK 约束选择数量。

所有行动均通过 choose_action 输出，附带至多三个降序排列的合法行动。
状态仅保存在实例内；每局重置跳过的卡牌奖励和商店、事件尝试记录。
"""

import math
import re

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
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


def _number(value, default=0.0):
    try:
        result = float(value)
        return result if math.isfinite(result) else float(default)
    except (TypeError, ValueError):
        return float(default)


def _text(obj):
    if not isinstance(obj, dict):
        return str(obj or "").lower()
    return " ".join(
        str(obj.get(key) or "")
        for key in ("id", "name", "title", "type", "renderedDesc", "description")
    ).lower()


def _contains(text, words):
    return any(word in text for word in words)


def _orb_kind(orb):
    text = _text(orb)
    if _contains(text, ("frost", "冰霜")):
        return "frost"
    if _contains(text, ("lightning", "闪电")):
        return "lightning"
    if _contains(text, ("dark", "黑暗")):
        return "dark"
    if _contains(text, ("plasma", "等离子")):
        return "plasma"
    return ""


class DefectA0GPT6SolBot(BaseArenaBot):
    def __init__(self):
        super().__init__()
        self.on_run_start("")

    def on_run_start(self, seed: str) -> None:
        self._skipped_cards = set()
        self._attempted = {}
        self._cached_key = None
        self._cached_decision = None

    @staticmethod
    def _floor(ctx):
        return (ctx.act_index, ctx.total_floor)

    @staticmethod
    def _actions(observation):
        return [
            action
            for action in (observation.get("legalActions") or [])
            if isinstance(action, dict) and isinstance(action.get("actionId"), int)
        ]

    def _pick(self, observation, scored, summary):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, reason="当前没有可选行动")
        key = (
            observation.get("runId"),
            observation.get("decisionSeq"),
            observation.get("awaiting"),
            observation.get("actIndex"),
            observation.get("totalFloor"),
            tuple(
                (a["actionId"], a.get("kind"), repr(a.get("params"))) for a in actions
            ),
        )
        if key == self._cached_key and self._cached_decision is not None:
            return self._cached_decision

        scores = {a["actionId"]: _number(score, -1000000) for a, score in scored}
        ranked = sorted(
            (
                (action, scores.get(action["actionId"], -1000000.0))
                for action in actions
            ),
            key=lambda pair: (-pair[1], pair[0]["actionId"]),
        )
        decision = choose_action(
            ranked[0][0],
            summary=summary,
            scored=ranked[:3],
        )
        self._cached_key = key
        self._cached_decision = decision
        return decision

    @staticmethod
    def _orb_state(ctx):
        orbs = [orb for orb in ctx.orbs if isinstance(orb, dict)]
        active = [orb for orb in orbs if not orb.get("empty") and _orb_kind(orb)]
        # The standard starting capacity is three. Empty observed entries and
        # additional active entries can expose a larger current capacity.
        capacity = max(3, len(orbs))
        frost = sum(_orb_kind(orb) == "frost" for orb in active)
        lightning = sum(_orb_kind(orb) == "lightning" for orb in active)
        return active, capacity, frost, lightning

    @staticmethod
    def _channel_counts(card):
        text = _text(card)
        result = {}
        for kind, names in (
            ("frost", ("frost", "冰霜")),
            ("lightning", ("lightning", "闪电")),
            ("dark", ("dark", "黑暗")),
            ("plasma", ("plasma", "等离子")),
        ):
            if not _contains(text, names):
                continue
            # Merely mentioning an orb is not necessarily channeling it.
            if not _contains(text, ("channel", "生成", "充能")):
                continue
            count = 1
            for name in names:
                match = re.search(
                    r"(\d+)\s*(?:个|颗|枚)?\s*" + re.escape(name),
                    text,
                )
                if match:
                    count = max(count, min(10, int(match.group(1))))
            result[kind] = count
        return result

    def _card_value(self, ctx, card):
        f = parse_card_features(card)
        if f.is_curse_or_status or f.unplayable:
            return -35.0
        active, capacity, frost, _ = self._orb_state(ctx)
        text = _text(card)
        channels = self._channel_counts(card)
        deck_size = len(ctx.master_deck)
        value = (
            0.65 * f.total_damage
            + 0.85 * f.block
            + 2.8 * f.draw
            + 4.0 * f.energy_gain
            + 4.0 * f.heal
            + 7.0 * f.gain_focus
            + 3.0 * f.gain_dexterity
            + 2.0 * f.gain_strength
            + 1.8 * f.apply_weak
            + 1.2 * f.apply_vulnerable
            + 0.8 * f.apply_poison
            - 2.4 * max(0, f.energy_cost - 1)
        )
        value += channels.get("frost", 0) * (5.5 if frost < 2 else 3.5)
        value += channels.get("lightning", 0) * 3.0
        value += channels.get("dark", 0) * 3.5
        value += channels.get("plasma", 0) * 5.0
        if _contains(text, ("capacitor", "扩容", "orb slots", "充能球栏位")):
            value += 8 if len(active) >= capacity - 1 else 4
        if _contains(text, ("defragment", "碎片整理", "biased cognition", "偏差认知")):
            value += 9
        if _contains(text, ("electrodynamics", "电动力学")):
            value += 8
        if _contains(text, ("echo form", "回响形态")):
            value += 8 if ctx.act_index >= 2 else 4
        if _contains(text, ("consume", "耗尽")) and capacity <= 3:
            value -= 2
        if _contains(text, ("strike", "打击")):
            value -= 5
        if _contains(text, ("claw", "爪击")):
            copies = sum(_contains(_text(c), ("claw", "爪击")) for c in ctx.master_deck)
            value += min(6, copies * 2) - 3
        if f.upgraded:
            value += 1.5
        if f.card_type.lower() == "power" and deck_size < 16:
            value += 1
        return value

    def _combat_card_score(self, ctx, action, incoming, frost_guard):
        card = card_for_action(ctx, action)
        f = parse_card_features(card)
        target = target_enemy_for_action(ctx, action)
        if f.unplayable or f.is_curse_or_status:
            return -1000.0

        enemies = list(ctx.living_enemies)
        need = max(0.0, incoming - ctx.block - frost_guard)
        urgent = need >= ctx.hp or ctx.hp_ratio < 0.30
        damage = max(0.0, f.total_damage)
        attack_value = 0.0
        kill_value = 0.0

        if f.is_aoe:
            for enemy in enemies:
                hp = max(1.0, effective_hp(enemy))
                attack_value += min(damage, hp)
                if damage >= hp:
                    kill_value += 9 + 1.7 * enemy_incoming_damage(enemy)
        elif target is not None:
            hp = max(1.0, effective_hp(target))
            attack_value = min(damage, hp)
            if damage >= hp and damage > 0:
                kill_value += 10 + 1.9 * enemy_incoming_damage(target)
            elif damage > 0:
                attack_value += 3.0 * damage / hp
        elif not enemies:
            attack_value = 0.0
        else:
            attack_value = damage * 0.6

        useful_block = min(max(0.0, f.block), need)
        block_weight = 2.7 if urgent else 1.65
        score = (
            attack_value
            + kill_value
            + block_weight * useful_block
            + 0.10 * max(0, f.block - need)
            + 3.5 * f.draw
            + 6.0 * f.energy_gain
            + 3.0 * f.star_gain
            + min(max(0, ctx.max_hp - ctx.hp), f.heal) * 4.0
        )
        turns_left = 1.0 if sum(effective_hp(e) for e in enemies) < 15 else 2.5
        score += f.gain_focus * (5 + len(ctx.orbs) * 1.7) * turns_left
        score += f.gain_dexterity * 3.0 * turns_left
        score += f.gain_strength * 1.8 * turns_left
        score += f.apply_poison * turns_left
        if target is not None:
            score += min(
                enemy_incoming_damage(target) * 0.25,
                f.apply_weak * 3.5,
            )
            score += f.apply_vulnerable * (
                2.5 if ctx.energy > max(0, f.energy_cost) else 0.6
            )

        active, capacity, _, _ = self._orb_state(ctx)
        channels = self._channel_counts(card)
        queue = [_orb_kind(orb) for orb in active]
        for kind, count in channels.items():
            for _ in range(count):
                if len(queue) >= capacity:
                    first = queue.pop(0)
                    if first == "frost":
                        score += min(5, max(0, need - f.block)) * block_weight
                    elif first == "lightning":
                        score += 6
                    elif first == "dark":
                        score += 7
                    elif first == "plasma":
                        score += 7
                queue.append(kind)
                if kind == "frost":
                    score += 2.5 + min(2, max(0, need - f.block)) * block_weight
                elif kind == "lightning":
                    score += 4
                elif kind == "dark":
                    score += 3.5 * turns_left
                else:
                    score += 5

        text = _text(card)
        if _contains(text, ("evoke", "激发")) and active:
            first = _orb_kind(active[0])
            if first == "frost":
                score += min(5, max(0, need - f.block)) * block_weight
            elif first in ("lightning", "dark"):
                score += 7
            elif first == "plasma":
                score += 7
        if _contains(text, ("capacitor", "扩容", "orb slots", "充能球栏位")):
            score += 5 if len(active) >= capacity - 1 else 1
        if _contains(text, ("electrodynamics", "电动力学")):
            score += 7 * max(0, len(enemies) - 1)
        if f.card_type.lower() == "power":
            score += 2 * turns_left
            if need > ctx.hp * 0.4 and not f.block:
                score -= 7
        cost = ctx.energy if f.is_x_cost else max(0, f.energy_cost)
        score -= cost * (3.3 if need > 0 else 2.0)
        if f.is_x_cost and ctx.energy <= 0 and score < 1:
            score -= 5
        if f.ethereal:
            score += 0.7
        if f.exhausts and score <= 1:
            score -= 1.0
        return score

    def decide_combat(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        _, _, frost, lightning = self._orb_state(ctx)
        incoming = total_incoming_damage(ctx.living_enemies)
        frost_guard = frost * 2
        need = max(0, incoming - ctx.block - frost_guard)
        scored = []
        for action in self._actions(observation):
            kind = action.get("kind")
            params = action.get("params") or {}
            if kind == "play_card":
                score = self._combat_card_score(ctx, action, incoming, frost_guard)
            elif kind == "end_turn":
                score = -0.5 if need == 0 else -3.0
                if len(ctx.living_enemies) == 1 and lightning * 3 >= effective_hp(
                    ctx.living_enemies[0]
                ):
                    score += 5
            elif kind == "use_potion":
                potion = self._potion(ctx, params)
                effect = parse_effect_text(_text(potion))
                target = target_enemy_for_action(ctx, action)
                damage = effect.damage
                score = -8.0
                score += min(effect.block, need) * 2.2
                score += min(effect.heal, max(0, ctx.max_hp - ctx.hp)) * (
                    2.5 if ctx.hp_ratio < 0.5 else 0.8
                )
                score += min(damage, effective_hp(target)) if target else damage * 0.6
                if target is not None and damage >= effective_hp(target) and damage > 0:
                    score += 15 + 2 * enemy_incoming_damage(target)
                if need >= ctx.hp:
                    score += 30
                if _contains(
                    _text(potion),
                    ("focus", "集中", "dexterity", "敏捷", "strength", "力量"),
                ):
                    score += (
                        11 if incoming > 12 or ctx.room_type in ("Elite", "Boss") else 3
                    )
                score += effect.energy_gain * (4 if ctx.hand else 0)
                score += effect.draw * (2 if ctx.energy else 0)
                if not ctx.open_potion_slots:
                    score += 2
            elif kind == "drop_potion":
                score = -1000
            else:
                score = -100
            scored.append((action, score))
        return self._pick(
            observation,
            scored,
            "优先击杀威胁与补足防御，结合冰霜被动、球位和集中安排能量。",
        )

    @staticmethod
    def _potion(ctx, params):
        # Potion action details may already contain the rendered effect.
        if params.get("renderedDesc"):
            return params
        identities = {
            str(params.get(key))
            for key in ("potionId", "potionInstanceId", "id")
            if params.get(key) is not None
        }
        for potion in ctx.potions:
            if not isinstance(potion, dict) or potion.get("empty"):
                continue
            if identities and any(
                str(potion.get(key)) in identities
                for key in ("id", "potionInstanceId")
                if potion.get(key) is not None
            ):
                return potion
            if params.get("slot") is not None and potion.get("slot") == params["slot"]:
                return potion
        return params

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        threshold = 7.5 + max(0, len(ctx.master_deck) - 16) * 0.45
        scored = []
        for action in self._actions(observation):
            if action.get("kind") == "card_take":
                score = self._card_value(ctx, card_for_action(ctx, action)) - threshold
            elif action.get("kind") == "card_alternative":
                alternative = str(classify_card_alternative(action)).lower()
                score = 0 if "skip" in alternative else -2
            else:
                score = -20
            scored.append((action, score))
        decision = self._pick(
            observation, scored, "优先补充冰霜、集中和高效牌；收益不足时保持牌组精简。"
        )
        chosen = next(
            (a for a, _ in scored if a["actionId"] == decision.action_id), None
        )
        if (
            chosen is not None
            and chosen.get("kind") == "card_alternative"
            and "skip" in str(classify_card_alternative(chosen)).lower()
        ):
            self._skipped_cards.add(self._floor(ctx))
        return decision

    def decide_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        scored = []
        for action in self._actions(observation):
            kind = action.get("kind")
            params = action.get("params") or {}
            text = _text(params)
            if kind == "reward_skip":
                score = 0
            elif kind == "reward_take":
                if "cardreward" in text:
                    score = -100 if self._floor(ctx) in self._skipped_cards else 10
                elif "potion" in text:
                    score = 15 if ctx.open_potion_slots else -5
                elif "relic" in text:
                    score = 40
                elif "gold" in text:
                    score = 25 + 0.01 * _number(params.get("gold"))
                else:
                    score = 20
            else:
                score = -20
            scored.append((action, score))
        return self._pick(
            observation, scored, "领取有效奖励，已跳过的本层卡牌奖励不再重复打开。"
        )

    def _screen_key(self, observation, ctx):
        return (
            ctx.act_index,
            ctx.total_floor,
            observation.get("awaiting"),
            ctx.room_type,
            ctx.encounter_id,
            repr(observation.get("event") or {}),
        )

    def _persistent_choice(self, observation, ctx, scored, summary):
        key = self._screen_key(observation, ctx)
        attempted = self._attempted.setdefault(key, set())
        adjusted = []
        for action, score in scored:
            signature = (action.get("kind"), repr(action.get("params") or {}))
            if signature in attempted:
                score -= 100000
            adjusted.append((action, score))
        decision = self._pick(observation, adjusted, summary)
        chosen = next(
            (a for a, _ in adjusted if a["actionId"] == decision.action_id), None
        )
        if chosen is not None:
            attempted.add((chosen.get("kind"), repr(chosen.get("params") or {})))
        return decision

    def decide_shop(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        scored = []
        has_bad_cards = any(
            parse_card_features(card).is_curse_or_status
            or _contains(_text(card), ("strike", "打击"))
            for card in ctx.master_deck
        )
        for action in self._actions(observation):
            kind = action.get("kind")
            params = action.get("params") or {}
            cost = max(0, _number(params.get("cost")))
            entry = str(params.get("entryType") or "").lower()
            score = -100.0
            if kind == "shop_leave":
                score = 0
            elif kind == "shop_buy":
                if entry == "card":
                    score = (
                        self._card_value(ctx, card_for_action(ctx, action))
                        - 9
                        - cost * 0.08
                    )
                elif entry == "card_removal":
                    score = (15 if has_bad_cards else 2) - cost * 0.065
                elif entry == "relic":
                    score = 15 - cost * 0.065
                    if _contains(
                        _text(params),
                        (
                            "focus",
                            "集中",
                            "frost",
                            "冰霜",
                            "orb",
                            "充能球",
                            "energy",
                            "能量",
                        ),
                    ):
                        score += 7
                elif entry == "potion":
                    score = (
                        (7 if ctx.hp_ratio < 0.5 else 2) - cost * 0.12
                        if ctx.open_potion_slots
                        else -30
                    )
                else:
                    score = self._effect_value(ctx, _text(params)) - cost * 0.08
                if cost > ctx.gold:
                    score = -1000
            scored.append((action, score))
        return self._persistent_choice(
            observation,
            ctx,
            scored,
            "优先移除劣质牌并购买关键成长；购买不推进时改选或离店。",
        )

    def _effect_value(self, ctx, text):
        e = parse_effect_text(text)
        missing = max(0, ctx.max_hp - ctx.hp)
        return (
            min(e.heal, missing) * (1.8 if ctx.hp_ratio < 0.55 else 0.7)
            + e.max_hp_gain * 1.6
            - e.max_hp_loss * 2.0
            - e.hp_loss * (3.5 if ctx.hp_ratio < 0.45 else 1.3)
            + e.gold_gain * 0.06
            - e.gold_loss * 0.07
            + e.upgrade_card * 7
            + e.remove_card * 10
            + e.transform_card * 5
            + e.obtain_relic * 19
            + e.obtain_potion * (4 if ctx.open_potion_slots else 0)
            + e.obtain_card * 1.5
            - e.curse_risk * 19
        )

    def decide_event(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        scored = []
        for action in self._actions(observation):
            text = _text(action.get("params") or {})
            score = self._effect_value(ctx, text)
            if _contains(text, ("leave", "离开", "proceed", "继续")):
                score += 0.25
            if _contains(text, ("fight", "战斗")):
                score += 3 if ctx.hp_ratio > 0.7 else -10
            scored.append((action, score))
        return self._persistent_choice(
            observation,
            ctx,
            scored,
            "比较事件的治疗、移除与遗物收益，控制失血和诅咒风险，避免重复无效选择。",
        )

    def decide_rest(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        missing = max(0, ctx.max_hp - ctx.hp)
        scored = []
        for action in self._actions(observation):
            text = _text(action.get("params") or {})
            score = self._effect_value(ctx, text)
            if _contains(text, ("rest", "休息", "heal", "治疗")):
                score = min(missing, ctx.max_hp * 0.30) * 0.8
                if ctx.hp_ratio < 0.45:
                    score += 22
            elif _contains(text, ("smith", "upgrade", "升级", "锻造")):
                score = 13 if ctx.hp_ratio >= 0.6 else 6
            elif _contains(text, ("remove", "移除", "toke")):
                score = 12
            scored.append((action, score))
        return self._pick(
            observation,
            scored,
            "危险血线优先休息，血量充足时升级核心成长或移除劣质牌。",
        )

    def decide_map(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        healthy = ctx.hp_ratio >= 0.68
        weights = {
            "Monster": 2.0 if healthy else 0.2,
            "Elite": 5.0 if healthy and len(ctx.master_deck) >= 12 else -6.0,
            "RestSite": 3.0 if healthy else 8.0,
            "Shop": 4.0 if ctx.gold >= 160 else 0.1,
            "Treasure": 6.0,
            "Unknown": 2.0 if healthy else 3.0,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        graph = MapGraph.from_observation(observation)
        scored = []
        for action in self._actions(observation):
            params = action.get("params") or {}
            if action.get("kind") != "map_go":
                scored.append((action, -100))
                continue
            col = params.get("col")
            row = params.get("row")
            node_type = str(params.get("type") or "")
            score = weights.get(node_type, 1.0)
            if isinstance(col, int) and isinstance(row, int):
                score += 0.35 * graph.best_path_score(col, row, weights)
                distance = graph.distance_to_next(col, row, "RestSite")
                if ctx.hp_ratio < 0.45:
                    score += 6.0 / (1 + distance) if distance is not None else -5
            scored.append((action, score))
        return self._pick(
            observation,
            scored,
            "结合后续路径评价路线；健康时争取精英收益，低血量靠近火堆。",
        )

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        ctx = extract_context(observation)
        intent = str(classify_selection_intent(scope)).lower()
        prompt = (str(scope.get("prompt") or "") + " " + intent).lower()
        removal = _contains(prompt, ("remove", "移除", "purge"))
        transform = _contains(prompt, ("transform", "变化", "变换"))
        discard = _contains(prompt, ("discard", "弃置", "丢弃"))
        exhaust = _contains(prompt, ("exhaust", "消耗"))
        upgrade = _contains(prompt, ("upgrade", "升级"))
        ranked = []
        for candidate in scope.get("candidates") or []:
            if not isinstance(candidate, dict) or not isinstance(
                candidate.get("index"), int
            ):
                continue
            f = parse_card_features(candidate)
            value = self._card_value(ctx, candidate)
            text = _text(candidate)
            if removal or transform:
                score = -value
                if f.is_curse_or_status:
                    score += 60
                if _contains(text, ("strike", "打击")):
                    score += 10
            elif discard or exhaust:
                score = -value
                if f.is_curse_or_status or f.unplayable:
                    score += 45
                if f.energy_cost > ctx.energy:
                    score += 8
                if f.retains:
                    score -= 2
                if exhaust and f.card_type.lower() == "power":
                    score -= 8
            elif upgrade:
                score = value + f.gain_focus * 3 + f.draw
                if f.upgraded:
                    score -= 100
                if _contains(text, ("defragment", "碎片整理", "capacitor", "扩容")):
                    score += 7
            else:
                score = value
                cards = candidate.get("cards")
                if isinstance(cards, list):
                    score = sum(
                        self._card_value(ctx, card)
                        for card in cards
                        if isinstance(card, dict)
                    )
            ranked.append((candidate["index"], _number(score)))
        ranked.sort(key=lambda pair: (-pair[1], pair[0]))
        return make_selection_decision(
            scope,
            [index for index, _ in ranked],
            prefer_cancel=False,
            prefer_min=True,
            summary=(
                "按提示优先处理诅咒与低效牌，并保留核心成长；遵守候选索引及选择数量。"
                if removal or transform or discard or exhaust
                else "按提示优先选择或升级冰霜、集中与高效核心牌，遵守选择范围。"
            ),
        )

    def decide_treasure(self, observation: dict) -> AgentDecision:
        return self._pick(
            observation,
            [
                (a, 10 if a.get("kind") == "treasure_open" else 0)
                for a in self._actions(observation)
            ],
            "开启宝箱，获取本层资源。",
        )

    def decide_act(self, observation: dict) -> AgentDecision:
        return self._pick(
            observation,
            [
                (a, 10 if a.get("kind") == "act_proceed" else 0)
                for a in self._actions(observation)
            ],
            "完成当前阶段，推进下一幕。",
        )

    def decide_other(self, observation: dict) -> AgentDecision:
        actions = self._actions(observation)
        kinds = {a.get("kind") for a in actions}
        # Some ordinary-action observations use awaiting == "none".
        routes = (
            ("play_card", self.decide_combat),
            ("end_turn", self.decide_combat),
            ("card_take", self.decide_card_reward),
            ("reward_take", self.decide_reward),
            ("reward_skip", self.decide_reward),
            ("shop_buy", self.decide_shop),
            ("shop_leave", self.decide_shop),
            ("rest_choose", self.decide_rest),
            ("event_choose", self.decide_event),
            ("map_go", self.decide_map),
            ("treasure_open", self.decide_treasure),
            ("act_proceed", self.decide_act),
        )
        for kind, hook in routes:
            if kind in kinds:
                return hook(observation)
        return self._pick(
            observation,
            [(a, -10 if a.get("kind") == "drop_potion" else 0) for a in actions],
            "根据当前合法行动推进，保留可用资源。",
        )


ALGORITHMS = {
    "defect_a0_gpt6sol": (
        lambda params: DefectA0GPT6SolBot(),
        {
            "display_name": "故障A0 · GPT-6-Sol",
            "family": "Defect-A0",
            "color": "#f97316",
            "version": "1.0.0",
            "description": (
                "故障机器人A0：以冰霜、集中与充能球循环建立攻防，"
                "结合合法目标、路线风险和资源价值决策，并防止奖励及事件循环。"
            ),
        },
    ),
}
