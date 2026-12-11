"""Defect A0 policy for SL2 Arena.

Combat: Cracked Core starts fights with Lightning. Use energy to prevent
dangerous HP loss and finish enemies, then build Frost, Focus, and reliable
orb cycling. Account for slot capacity and the oldest orb before channeling.

Run: Favor early card rewards and affordable upgrades. Take elites with a
healthy HP buffer and a deck that can handle their damage. Rest when healing
protects the route, and remove curses or redundant starter cards. Spend
potions to secure kills or prevent meaningful HP loss.

Selection: Follow the prompt and selection bounds. Preserve engine cards
when removing or discarding, and prioritize immediate utility when retrieving
a card or choosing one to play.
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
    classify_rest_action,
    classify_reward_action,
    classify_selection_intent,
    classify_shop_action,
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


_ORB_NAMES = {
    "frost": ("frost", "冰霜"),
    "lightning": ("lightning", "闪电"),
    "dark": ("dark", "黑暗"),
    "plasma": ("plasma", "等离子"),
    "glass": ("glass", "玻璃"),
}
_ORB_PATTERN = "|".join(alias for aliases in _ORB_NAMES.values() for alias in aliases)
_CHANNEL = re.compile(
    rf"\bchannel\s+(?:(\d+|an?|one|two|three)\s+)?({_ORB_PATTERN})\b"
    rf"|(?:生成|引导|充能)\s*(\d+)?\s*(?:个|颗|层)?\s*({_ORB_PATTERN})",
    re.IGNORECASE,
)
_EVOKE = re.compile(r"\bevoke(?:s)?\b|激发|唤起", re.IGNORECASE)
_STARTER_ATTACKS = {"strike", "strike_defect"}
_STARTER_BLOCKS = {"defend", "defend_defect"}


def _number(value, default=0.0):
    if isinstance(value, (int, float)) and math.isfinite(value):
        return float(value)
    if isinstance(value, str) and len(value) < 20:
        try:
            parsed = float(value)
        except ValueError:
            return default
        return parsed if math.isfinite(parsed) else default
    return default


def _text(item):
    return str(
        item.get("renderedDesc") or item.get("description") or item.get("desc") or ""
    )


def _key(value):
    return re.sub(r"[\W_]+", "", str(value or "").casefold())


def _card_id(card):
    return str(card.get("id") or "").casefold().split(":")[-1].split(".")[-1]


def _orb_kind(value):
    name = str(value or "").casefold()
    for kind, aliases in _ORB_NAMES.items():
        if any(alias in name for alias in aliases):
            return kind
    return ""


def _channels(text):
    result = []
    for match in _CHANNEL.finditer(text):
        english_count, english_kind, chinese_count, chinese_kind = match.groups()
        count = (english_count or chinese_count or "1").lower()
        count = {"a": "1", "an": "1", "one": "1", "two": "2", "three": "3"}.get(
            count, count
        )
        result.extend([_orb_kind(english_kind or chinese_kind)] * min(int(count), 12))
    return result


def _potion_value(potion):
    effects = parse_effect_text(_text(potion))
    return (
        2.0
        + 0.38 * effects.damage
        + 0.42 * effects.block
        + 0.65 * effects.heal
        + 1.6 * effects.draw
        + 2.1 * effects.energy_gain
        + 1.3 * effects.aoe
    )


def _card_reward(action):
    params = action.get("params") or {}
    return action.get("kind") == "reward_take" and _key(
        params.get("type") or params.get("rewardType")
    ) in {"card", "cardreward"}


def _skip_card(action):
    if action.get("kind") != "card_alternative":
        return False
    params = action.get("params") or {}
    fields = (
        classify_card_alternative(action),
        params.get("type"),
        params.get("id"),
        params.get("title"),
    )
    return any(
        _key(field)
        in {"skip", "skipcard", "cardskip", "skipreward", "跳过", "跳过卡牌"}
        for field in fields
    )


class DefectA0Bot(BaseArenaBot):
    def __init__(self):
        super().__init__()
        self.on_run_start("")

    def on_run_start(self, seed: str) -> None:
        self._pending_card_floor = None
        self._skipped_card_floors = set()
        self._screen = None
        self._attempts = {}

    def _deck_profile(self, ctx):
        attacks = frost = orb_cards = starter_attacks = 0
        for card in ctx.master_deck:
            features = parse_card_features(card)
            channels = _channels(_text(card))
            attacks += features.card_type.casefold() == "attack" and features.damage > 0
            frost += "frost" in channels
            orb_cards += bool(channels)
            starter_attacks += _card_id(card) in _STARTER_ATTACKS
        return attacks, frost, orb_cards, starter_attacks

    def _card_value(self, card, features, ctx, deck):
        attacks, frost, orb_cards, _ = deck
        channels = _channels(_text(card))
        damage = features.total_damage
        early = ctx.act_index <= 1 and ctx.total_floor < 10
        cost = max(0.0, features.energy_cost)
        score = -2.3 - 1.45 * cost
        score += min(damage, 28) * (0.34 if early and attacks < 7 else 0.23)
        score += min(features.block, 22) * (0.36 if frost < 2 else 0.27)
        score += 2.2 * features.draw + 3.25 * features.energy_gain
        score += 0.55 * features.heal + 0.7 * features.apply_weak
        score += 0.55 * features.apply_vulnerable + 0.5 * features.apply_poison
        score += features.gain_focus * (4.0 + min(orb_cards, 5) * 0.45)
        score += 1.3 * features.gain_dexterity + 0.85 * features.gain_strength
        score += sum(
            (4.6 if frost < 2 else 3.4)
            if orb == "frost"
            else (2.6 if early else 2.0)
            if orb == "lightning"
            else 2.5
            for orb in channels
        )
        if features.is_aoe and damage:
            score += min(4.5, 0.23 * damage)
        if _EVOKE.search(_text(card)):
            score += 1.2 + 0.3 * min(orb_cards, 5)
        if features.upgraded:
            score += 1.1
        if features.has_enchantment:
            score += 0.8
        if features.has_affliction:
            score -= 1.0
        if _card_id(card) in _STARTER_ATTACKS | _STARTER_BLOCKS:
            score -= 4.0
        if features.is_curse_or_status or features.unplayable:
            score -= 20.0
        return score

    def _remove_value(self, card, features, ctx, deck):
        card_id = _card_id(card)
        if features.is_curse_or_status:
            return 15.0
        if card_id in _STARTER_ATTACKS:
            return 6.5 if deck[0] > 4 else 3.5
        if card_id in _STARTER_BLOCKS:
            return 5.5 if deck[1] >= 2 else 3.0
        return 1.0 - self._card_value(card, features, ctx, deck)

    def _orb_state(self, ctx):
        orbs = []
        open_slots = 0
        for orb in ctx.orbs:
            data = orb if isinstance(orb, dict) else {"type": orb}
            identity = data.get("id") or data.get("type") or data.get("name")
            if data.get("empty") or not identity or _key(identity) in {"empty", "none"}:
                open_slots += 1
            else:
                orbs.append((_orb_kind(identity), data))
        player = ctx.observation.get("player") or {}
        capacity = player.get("orbSlots")
        if not isinstance(capacity, (int, float)):
            capacity = player.get("maxOrbSlots")
        if not isinstance(capacity, (int, float)):
            capacity = len(orbs) + open_slots if open_slots else max(3, len(orbs))
        return orbs, max(len(orbs), int(_number(capacity, 3)))

    def _orb_effects(self, card, ctx, orbs, capacity):
        text = _text(card)
        queue = list(orbs)
        evoked = []
        evoke = _EVOKE.search(text)
        if evoke and queue:
            first_clause = text[evoke.start() :].split(".", 1)[0].casefold()
            if "all" in first_clause or "所有" in first_clause:
                evoked.extend(queue)
                queue.clear()
            else:
                first = queue.pop(0)
                evoked.append(first)
                if (
                    "twice" in first_clause
                    or "两次" in first_clause
                    or "2次" in first_clause
                ):
                    evoked.append(first)
        channels = _channels(text) if capacity else []
        for kind in channels:
            if len(queue) >= capacity:
                evoked.append(queue.pop(0))
            queue.append((kind, {}))

        block = damage = energy = 0.0
        for kind, orb in evoked:
            if kind == "frost":
                block += _number(orb.get("evokeAmount"), 5.0)
            elif kind == "lightning":
                damage += _number(orb.get("evokeAmount"), 8.0)
            elif kind == "dark":
                damage += _number(orb.get("evokeAmount"), 6.0)
            elif kind == "plasma":
                energy += _number(orb.get("evokeAmount"), 2.0)

        old_frost = sum(
            _number(orb.get("passiveAmount"), 2.0)
            for kind, orb in orbs
            if kind == "frost"
        )
        new_frost = sum(
            _number(orb.get("passiveAmount"), 2.0)
            for kind, orb in queue
            if kind == "frost"
        )
        long_fight = sum(effective_hp(enemy) for enemy in ctx.living_enemies) >= 28
        setup = sum(
            2.9 if kind == "frost" else 2.2 if kind == "lightning" else 2.0
            for kind, _ in queue
        ) - sum(
            2.9 if kind == "frost" else 2.2 if kind == "lightning" else 2.0
            for kind, _ in orbs
        )
        if not long_fight:
            setup *= 0.55
        return block + new_frost - old_frost, damage, energy, setup

    def _play_score(self, action, ctx, incoming, uncovered, orbs, capacity):
        card = card_for_action(ctx, action)
        if not card:
            return -40.0, "牌面信息不足"
        target = target_enemy_for_action(ctx, action)
        features = parse_card_features(card)
        if features.is_curse_or_status or features.unplayable:
            return -25.0, "保留可发挥作用的手牌"

        targets = (
            ctx.hittable_enemies if features.is_aoe else (target,) if target else ()
        )
        raw_damage = max(0.0, features.total_damage)
        damage = prevented = 0.0
        kills = 0
        for enemy in targets:
            enemy_hp = effective_hp(enemy)
            damage += min(raw_damage, enemy_hp)
            if raw_damage > 0 and raw_damage >= enemy_hp:
                kills += 1
                prevented += enemy_incoming_damage(enemy)

        if kills and kills == len(ctx.living_enemies):
            return 150.0 + 0.1 * kills, "直接击杀剩余敌人，结束战斗"

        orb_block, orb_damage, orb_energy, setup = self._orb_effects(
            card, ctx, orbs, capacity
        )
        remaining = max(0.0, uncovered - prevented)
        extra_block = features.block + orb_block
        covered = (
            min(remaining, extra_block)
            if extra_block >= 0
            else (
                max(0.0, incoming - ctx.block - extra_block)
                - max(0.0, incoming - ctx.block)
            )
            * -1.0
        )
        weak_prevention = 0.0
        if target and not kills and features.apply_weak:
            weak_prevention = min(
                max(0.0, remaining - max(0.0, covered)),
                0.22 * enemy_incoming_damage(target),
            )
        urgency = 1.35 if ctx.hp_ratio <= 0.45 else 0.98
        if uncovered >= ctx.hp:
            urgency += 0.8

        cost = ctx.energy if features.is_x_cost else max(0.0, features.energy_cost)
        focus = max(0.0, features.gain_focus)
        orb_count = sum(kind not in {"", "plasma"} for kind, _ in orbs)
        scaling = focus * (2.6 + 0.85 * min(orb_count, 4))
        scaling += 1.8 * features.gain_dexterity + 1.45 * features.gain_strength
        if not ctx.living_enemies or max(map(effective_hp, ctx.living_enemies)) < 14:
            scaling *= 0.52

        available_draw = min(features.draw, ctx.draw_pile_count + len(ctx.discard_pile))
        draw = available_draw * (1.65 if ctx.energy > cost else 0.55)
        recovery = min(features.heal, max(0, ctx.max_hp - ctx.hp))
        kill_value = 5.1 * kills + urgency * min(uncovered, prevented)
        block_value = urgency * (covered + weak_prevention)
        damage_value = 0.57 * damage + 0.38 * orb_damage
        score = (
            kill_value
            + block_value
            + damage_value
            + scaling
            + setup
            + draw
            + 2.5 * (features.energy_gain + orb_energy)
            + 0.85 * recovery
            + (0.65 * features.apply_vulnerable + 0.7 * features.apply_poison)
            * (1.0 if targets and not kills else 0.0)
            - 0.95 * cost
            - 0.2
        )
        if (
            uncovered >= ctx.hp
            and uncovered - prevented - covered - weak_prevention < ctx.hp
        ):
            score += 12.0

        if kills:
            summary = "击杀目标，减少敌方后续行动"
        elif block_value > 0 and block_value >= max(damage_value, scaling):
            summary = "用格挡和冰霜覆盖当前来袭伤害"
        elif scaling + setup >= max(2.0, damage_value, block_value):
            summary = "布置充能球与集中，提高后续回合收益"
        elif draw + features.energy_gain + orb_energy >= max(2.0, damage_value):
            summary = "补充手牌或能量，继续本回合"
        else:
            summary = "利用当前能量压低敌方血量"
        return score, summary

    def _potion_score(self, action, ctx, uncovered):
        params = action.get("params") or {}
        slot = params.get("slot", params.get("slotIndex", params.get("potionSlot")))
        potion = next(
            (p for p in ctx.potions if slot is not None and p.get("slot") == slot),
            {},
        )
        if not potion and params.get("id"):
            potion = next((p for p in ctx.potions if p.get("id") == params["id"]), {})
        effects = parse_effect_text(_text(potion) or _text(params))
        target = target_enemy_for_action(ctx, action)
        targets = ctx.hittable_enemies if effects.aoe else (target,) if target else ()
        kills = [
            enemy
            for enemy in targets
            if effects.damage > 0 and effects.damage >= effective_hp(enemy)
        ]
        if kills and len(kills) == len(ctx.living_enemies):
            return 143.0, "用药水直接结束战斗"
        prevented = min(uncovered, total_incoming_damage(kills))
        protected = min(max(0.0, uncovered - prevented), effects.block) + prevented
        healed = min(effects.heal, max(0, ctx.max_hp - ctx.hp))
        important = _key(ctx.room_type) in {"elite", "boss", "secondboss"}
        score = (
            (1.35 if important or ctx.hp_ratio < 0.45 else 0.9) * protected
            + 6.0 * len(kills)
            + 0.9 * healed
            + (0.42 if important else 0.22)
            * sum(min(effects.damage, effective_hp(enemy)) for enemy in targets)
            - (6.5 if ctx.open_potion_slots else 4.0)
        )
        if important and ctx.energy >= 1 and len(ctx.hand) <= 3:
            score += min(effects.draw, 3) * 1.5 + min(effects.energy_gain, 3) * 1.6
        if uncovered >= ctx.hp and uncovered - protected < ctx.hp + healed:
            score += 18.0
        return score, "用药水阻止血量损失或完成击杀"

    def _reward_score(self, action, ctx, floor):
        params = action.get("params") or {}
        if action.get("kind") == "reward_skip":
            return 0.0, "领取完可用收益，继续前进"
        reward = _key(params.get("type") or params.get("rewardType"))
        tag = _key(classify_reward_action(action))
        if _card_reward(action):
            if floor in self._skipped_card_floors:
                return -200.0, "本层卡牌奖励已跳过"
            return 6.0, "查看能补强牌组的卡牌奖励"
        if "gold" in reward or "gold" in tag or params.get("gold"):
            return 12.0 + 0.03 * _number(params.get("gold")), "领取金币，为商店留出预算"
        if "relic" in reward or "relic" in tag:
            return 18.0, "领取能持续提供收益的遗物"
        if "potion" in reward or "potion" in tag:
            if ctx.open_potion_slots:
                return 9.0, "用空槽补充药水"
            return -2.0, "药水槽已满，保留现有药水"
        return 3.0, "领取当前奖励"

    def _shop_score(self, action, ctx, deck):
        params = action.get("params") or {}
        kind = _key(classify_shop_action(action))
        entry = _key(params.get("entryType"))
        if kind == "leave" or action.get("kind") == "shop_leave":
            return 0.0, "保留金币，离开商店"
        cost = max(0.0, _number(params.get("cost")))
        if cost > ctx.gold:
            return -80.0, "当前金币不足"
        penalty = cost / (34.0 if ctx.gold >= 170 else 25.0)
        if entry == "card":
            card = card_for_action(ctx, action)
            value = self._card_value(card, parse_card_features(card), ctx, deck)
            return value - penalty, "购买能改善充能球或攻防曲线的牌"
        if entry in {"cardremoval", "remove"}:
            best = max(
                (
                    self._remove_value(card, parse_card_features(card), ctx, deck)
                    for card in ctx.master_deck
                ),
                default=-5.0,
            )
            return best - penalty, "移除诅咒或拖慢牌组的基础牌"
        if entry == "relic":
            text = _text(params).casefold()
            synergy = (
                2.5 if re.search(r"\bfocus\b|\borbs?\b|集中|充能球", text) else 0.0
            )
            return 6.0 + synergy - penalty, "购买可持续发挥作用的遗物"
        if entry == "potion":
            if not ctx.open_potion_slots:
                return -15.0, "药水槽已满"
            need = 1.3 if ctx.hp_ratio < 0.55 else 0.0
            return 0.45 * _potion_value(
                params
            ) + need - 1.0 - penalty, "补充近期可用的药水"
        return -3.0 - penalty, "保留预算给收益更明确的商品"

    def _rest_score(self, action, ctx, deck):
        params = action.get("params") or {}
        tag = _key(classify_rest_action(action))
        label = _key(str(params.get("id") or "") + str(params.get("title") or ""))
        missing = max(0, ctx.max_hp - ctx.hp)
        if tag in {"heal", "rest"} or any(
            word in label for word in ("heal", "rest", "休息", "治疗")
        ):
            healing = parse_effect_text(_text(params)).heal or max(1, 0.30 * ctx.max_hp)
            threshold = 0.67 if ctx.act_index >= 2 else 0.59
            score = 0.21 * min(missing, healing) + 17.0 * (threshold - ctx.hp_ratio)
            return score, "恢复血量，为后续战斗留出余量"
        if tag in {"upgrade", "smith"} or any(
            word in label for word in ("smith", "upgrade", "锻造", "升级")
        ):
            best = max(
                (
                    self._card_value(card, features, ctx, deck)
                    for card in ctx.master_deck
                    if not (features := parse_card_features(card)).upgraded
                    and not features.is_curse_or_status
                ),
                default=-8.0,
            )
            return 4.0 + 0.12 * max(
                -8.0, min(12.0, best)
            ), "升级常用牌，改善后续回合效率"
        effects = parse_effect_text(_text(params))
        return (
            1.0
            + 0.30 * min(missing, effects.heal)
            + 3.0 * effects.remove_card
            + 2.0 * effects.obtain_relic,
            "选择当前可兑现的营地收益",
        )

    def _map_score(self, action, ctx, graph, deck):
        params = action.get("params") or {}
        attacks, frost, orb_cards, _ = deck
        healthy = ctx.hp_ratio >= (0.76 if ctx.act_index <= 1 else 0.81)
        prepared = attacks >= 5 and (frost >= 1 or orb_cards >= 3)
        weights = {
            "Monster": 2.4 if ctx.act_index <= 1 and ctx.total_floor < 9 else 1.1,
            "Elite": 3.9 if healthy and prepared else -4.5 - 5.0 * (1.0 - ctx.hp_ratio),
            "RestSite": 1.6 + 7.0 * (1.0 - ctx.hp_ratio),
            "Shop": 3.3 if ctx.gold >= 120 else 1.2 if ctx.gold >= 65 else -0.6,
            "Treasure": 3.0,
            "Unknown": 1.4 if ctx.hp_ratio < 0.58 else 0.9,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        node_type = _key(params.get("type"))
        normalized = {_key(name): weight for name, weight in weights.items()}
        immediate = normalized.get(node_type, 0.0)
        col, row = params.get("col"), params.get("row")
        future = 0.0
        if isinstance(col, int) and isinstance(row, int):
            future = _number(graph.best_path_score(col, row, weights))
            if ctx.hp_ratio < 0.60:
                rest = graph.distance_to_next(col, row, "RestSite")
                if rest is not None:
                    immediate += 2.2 / (1.0 + max(0, rest))
        if node_type == "restsite":
            summary = "路线可尽早获得休息或升级机会"
        elif node_type == "elite" and healthy and prepared:
            summary = "当前血量和牌组可以承担精英战"
        elif node_type == "shop" and ctx.gold >= 65:
            summary = "当前金币可以在这条路线的商店兑现"
        else:
            summary = "按血量、牌组和后续节点选择路线"
        return immediate + 0.40 * future, summary

    def _event_score(self, action, ctx):
        params = action.get("params") or {}
        title = _key(str(params.get("id") or "") + str(params.get("title") or ""))
        if any(
            word in title for word in ("leave", "proceed", "continue", "离开", "继续")
        ):
            return 0.0, "结束当前事件，继续前进"
        effects = parse_effect_text(_text(params))
        risk = 1.75 + 1.65 * (1.0 - ctx.hp_ratio)
        if effects.hp_loss > 0 and effects.hp_loss >= ctx.hp:
            return -90.0, "避开可能耗尽当前血量的代价"
        score = (
            0.49 * min(max(0, ctx.max_hp - ctx.hp), effects.heal)
            + 0.78 * effects.max_hp_gain
            + 0.066 * effects.gold_gain
            + 5.8 * effects.obtain_relic
            + 4.4 * effects.remove_card
            + 3.0 * effects.upgrade_card
            + 1.15 * effects.transform_card
            + (1.1 if ctx.open_potion_slots else 0.0) * effects.obtain_potion
            + 0.8 * effects.obtain_card
            - risk * effects.hp_loss
            - 0.94 * effects.max_hp_loss
            - 0.057 * effects.gold_loss
            - 7.0 * effects.curse_risk
        )
        if effects.gold_loss > ctx.gold:
            score -= 35.0
        return score, "按血量、金币与牌组评估事件交换"

    def _attempt_key(self, action, ctx, floor):
        kind = action.get("kind")
        if kind not in {"shop_buy", "event_choose"}:
            return None
        params = action.get("params") or {}
        event = (ctx.event_data or {}) if kind == "event_choose" else {}
        screen = (
            floor,
            kind,
            event.get("id") or event.get("eventId") or event.get("title"),
        )
        if screen != self._screen:
            self._screen = screen
            self._attempts.clear()
        identity = (
            params.get("id")
            or params.get("title")
            or params.get("index")
            or action.get("handle")
            or action["actionId"]
        )
        return (
            str(params.get("entryType") or ""),
            str(identity),
            str(params.get("index", "")),
            str(params.get("cost", "")),
        )

    def _score_action(self, action, ctx, floor, deck, graph, combat):
        kind = action.get("kind")
        params = action.get("params") or {}
        if kind == "play_card":
            return self._play_score(action, ctx, *combat)
        if kind == "use_potion":
            return self._potion_score(action, ctx, combat[1])
        if kind == "end_turn":
            return 0.0, "结束回合，结算充能球被动"
        if kind == "drop_potion":
            return -55.0, "保留已有药水"
        if kind == "card_take":
            card = card_for_action(ctx, action)
            return self._card_value(card, parse_card_features(card), ctx, deck), (
                "选取能强化充能球体系或补足攻防的牌"
            )
        if kind == "card_alternative":
            if _skip_card(action):
                return 0.0, "跳过补强有限的卡牌"
            effects = parse_effect_text(_text(params))
            gold = max(_number(params.get("gold")), effects.gold_gain)
            value = (
                0.07 * gold
                + 0.6 * effects.max_hp_gain
                + 0.35 * min(max(0, ctx.max_hp - ctx.hp), effects.heal)
                - 1.5 * effects.hp_loss
                - 0.9 * effects.max_hp_loss
            )
            return value, "领取替代收益，控制牌组厚度"
        if kind in {"reward_take", "reward_skip"}:
            return self._reward_score(action, ctx, floor)
        if kind in {"shop_buy", "shop_leave"}:
            return self._shop_score(action, ctx, deck)
        if kind == "rest_choose":
            return self._rest_score(action, ctx, deck)
        if kind == "map_go":
            return self._map_score(action, ctx, graph, deck)
        if kind == "event_choose":
            return self._event_score(action, ctx)
        if kind == "treasure_open":
            return 5.0, "打开宝箱，领取资源"
        if kind == "act_proceed":
            return 5.0, "完成当前幕，继续前进"
        return -5.0, "选择当前可执行的行动"

    def _decide_actions(self, observation: dict) -> AgentDecision:
        actions = observation.get("legalActions") or ()
        if not actions:
            return safe_fallback_decision(observation, reason="当前没有可评分的行动")

        ctx = extract_context(observation)
        floor = (ctx.act_index, ctx.total_floor)
        seq = _number(observation.get("decisionSeq"), -1.0)
        kinds = {action.get("kind") for action in actions}
        if self._pending_card_floor != floor:
            self._pending_card_floor = None
        if self._screen and self._screen[0] != floor:
            self._screen = None
            self._attempts.clear()

        deck_kinds = {"card_take", "shop_buy", "rest_choose", "map_go"}
        deck = self._deck_profile(ctx) if kinds & deck_kinds else (0, 0, 0, 0)
        graph = MapGraph.from_observation(observation) if "map_go" in kinds else None
        combat = (0.0, 0.0, (), 0)
        if kinds & {"play_card", "use_potion", "end_turn"}:
            incoming = total_incoming_damage(ctx.living_enemies)
            orbs, capacity = self._orb_state(ctx)
            frost_block = sum(
                _number(orb.get("passiveAmount"), 2.0)
                for kind, orb in orbs
                if kind == "frost"
            )
            combat = (
                incoming,
                max(0.0, incoming - ctx.block - frost_block),
                orbs,
                capacity,
            )

        ranked = []
        seen = set()
        for action in actions:
            action_id = action["actionId"]
            if action_id in seen:
                continue
            seen.add(action_id)
            score, summary = self._score_action(action, ctx, floor, deck, graph, combat)
            attempt = self._attempt_key(action, ctx, floor)
            if attempt in self._attempts:
                count, last_seq = self._attempts[attempt]
                previous = count - int(last_seq == seq)
                if previous:
                    score -= 1000.0 + min(previous, 100)
                    summary = "当前选择已尝试，优先推进或选择其他选项"
            ranked.append((_number(score, -200.0), action, summary))

        ranked.sort(key=lambda row: (-row[0], row[1]["actionId"]))
        _, choice, summary = ranked[0]
        attempt = self._attempt_key(choice, ctx, floor)
        if attempt is not None:
            count, last_seq = self._attempts.get(attempt, (0, None))
            if last_seq != seq:
                self._attempts[attempt] = (count + 1, seq)
        if _card_reward(choice):
            self._pending_card_floor = floor
        elif choice.get("kind") == "card_alternative":
            if _skip_card(choice) and self._pending_card_floor == floor:
                self._skipped_card_floors.add(floor)
            self._pending_card_floor = None
        elif choice.get("kind") == "card_take":
            self._pending_card_floor = None

        return choose_action(
            choice,
            summary=summary,
            scored=[(action, score) for score, action, _ in ranked[:3]],
        )

    decide_combat = _decide_actions
    decide_card_reward = _decide_actions
    decide_reward = _decide_actions
    decide_map = _decide_actions
    decide_shop = _decide_actions
    decide_rest = _decide_actions
    decide_event = _decide_actions
    decide_treasure = _decide_actions
    decide_act = _decide_actions
    decide_other = _decide_actions

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        ctx = extract_context(observation)
        deck = self._deck_profile(ctx)
        intent = _key(classify_selection_intent(scope))
        prompt = str(scope.get("prompt") or "").casefold()
        removing = intent in {
            "remove",
            "remove_card",
            "removecard",
            "transform",
        } or bool(re.search(r"\bremove\b|\btransform\b|移除|删除|转化|变形", prompt))
        upgrading = intent in {"upgrade", "upgradecard", "smith"} or bool(
            re.search(r"\bupgrade\b|\bsmith\b|升级|锻造", prompt)
        )
        shedding = intent in {
            "discard",
            "exhaust",
            "discardcard",
            "exhaustcard",
        } or bool(re.search(r"\bdiscard\b|\bexhaust\b|弃置|丢弃|消耗", prompt))
        retrieving = intent in {
            "retrieve",
            "return",
            "play",
            "retain",
            "fetch",
        } or bool(
            re.search(
                r"\b(?:return|retrieve|play|retain)\b|拿回|取回|放回|打出|保留", prompt
            )
        )
        screen = _key(scope.get("screen"))
        if screen == "ncombatpilecardselectscreen" and not (
            removing or shedding or upgrading
        ):
            retrieving = True

        known = {}
        for pile in (ctx.master_deck, ctx.discard_pile, ctx.exhaust_pile, ctx.hand):
            for card in pile:
                for field in ("cardInstanceId", "handle", "id"):
                    if card.get(field):
                        known[card[field]] = card

        incoming = max(0, total_incoming_damage(ctx.living_enemies) - ctx.block)
        ranked = []
        for candidate in scope.get("candidates") or ():
            index = candidate.get("index")
            if not isinstance(index, int):
                continue
            if screen == "nchooseabundleselectionscreen":
                effects = parse_effect_text(_text(candidate))
                score = (
                    5.0 * effects.obtain_relic
                    + 3.5 * effects.remove_card
                    + 2.7 * effects.upgrade_card
                    + 0.8 * effects.obtain_card
                    + 0.45 * min(max(0, ctx.max_hp - ctx.hp), effects.heal)
                    + 0.06 * effects.gold_gain
                    - 0.06 * effects.gold_loss
                    - 1.8 * effects.hp_loss
                    - 6.0 * effects.curse_risk
                )
            else:
                source = (
                    known.get(candidate.get("cardInstanceId"))
                    or known.get(candidate.get("handle"))
                    or known.get(candidate.get("id"))
                    or {}
                )
                card = {**source, **candidate}
                features = parse_card_features(card)
                quality = self._card_value(card, features, ctx, deck)
                if removing:
                    score = self._remove_value(card, features, ctx, deck)
                elif upgrading:
                    score = 1.0 + 0.50 * quality + 0.55 * features.energy_cost
                    if features.upgraded or features.is_curse_or_status:
                        score -= 16.0
                elif shedding:
                    score = -0.55 * quality + max(
                        0.0, features.energy_cost - ctx.energy
                    )
                    score -= 0.36 * min(incoming, features.block)
                    if features.is_curse_or_status or features.unplayable:
                        score += 10.0
                elif retrieving or ctx.in_combat:
                    score = (
                        0.45 * quality
                        + 0.40 * features.total_damage
                        + 0.63 * min(incoming, features.block)
                        + 1.65 * features.energy_gain
                        + 0.8 * features.draw
                        - 2.0 * max(0.0, features.energy_cost - ctx.energy)
                    )
                else:
                    score = quality
            ranked.append((_number(score), index))

        ranked.sort(key=lambda row: (-row[0], row[1]))
        minimum = max(0, int(_number(scope.get("min"), 1)))
        maximum = max(minimum, int(_number(scope.get("max"), minimum)))
        worthwhile = sum(score > 0 for score, _ in ranked)
        count = min(maximum, max(minimum, worthwhile))
        prefer_cancel = bool(scope.get("cancelable")) and (
            not ranked or (worthwhile == 0 and (removing or upgrading))
        )
        if not ranked and not scope.get("allowEmpty") and not prefer_cancel:
            return safe_fallback_decision(
                observation, reason="交由当前选择界面处理空候选"
            )

        if removing:
            summary = "优先移除诅咒或可替换的基础牌"
        elif upgrading:
            summary = "优先升级常用的攻防牌或充能球组件"
        elif shedding:
            summary = "弃置当前价值较低的牌，保留攻防手段"
        elif retrieving or ctx.in_combat:
            summary = "优先选择能解决本回合攻防需求的牌"
        else:
            summary = "按提示选择能改善牌组的选项"
        return make_selection_decision(
            scope,
            [index for _, index in ranked[:count]],
            prefer_cancel=prefer_cancel,
            prefer_min=False,
            summary=summary,
        )


ALGORITHMS = {
    "defect_a0_gpt62sol": (
        lambda params: DefectA0Bot(),
        {
            "display_name": "故障A0 · GPT-6.2-Sol",
            "family": "Defect-A0",
            "color": "#fb923c",
            "version": "1.0.0",
            "description": "故障进阶零策略，围绕冰霜、集中与充能球轮转安排攻防。",
        },
    ),
}
