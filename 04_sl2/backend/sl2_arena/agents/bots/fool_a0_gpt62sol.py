"""愚者（FOOL）进阶 0，起始遗物为歌弓（Song Bow）。

战斗中按当前费用安排能量与星星。优先消除致命攻击，再用抽牌、
回能和产星衔接可支付的牌。通过易伤、多段攻击和持久增益提高输出。
歌弓的出牌时机依据当前遗物说明，且只在可判断对应条件时调整顺序。

战斗外用地图的后续路线权衡精英、营火与商店。血量吃紧时优先保命，
稳定时升级核心牌。优先移除诅咒和低效基础牌。药水用于防止重伤、
结束危险战斗或改善首领战。选牌依据提示判断移除、升级、弃置或获取。
"""

from math import isfinite
import re

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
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


def _number(value, default=0.0):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return result if isfinite(result) else default


def _text(*values):
    return " ".join(str(value) for value in values if value is not None).casefold()


def _key(value):
    return re.sub(r"[^a-z0-9\u3400-\u9fff]", "", _text(value))


def _label(data):
    return _text(data.get("type"), data.get("id"), data.get("name"), data.get("title"))


def _description(data):
    return _text(data.get("renderedDesc"), data.get("description"))


def _card_reward(action):
    return "cardreward" in _key(action.get("params", {}).get("type"))


def _skip_card(action):
    params = action.get("params", {})
    label = _key(classify_card_alternative(action)) + _key(_label(params))
    return any(word in label for word in ("skip", "pass", "跳过", "略过", "放弃"))


def _identity(action):
    params = action.get("params", {})
    return (
        action["kind"],
        _text(params.get("entryType"), params.get("type")),
        str(
            params.get("id")
            or params.get("name")
            or params.get("title")
            or action.get("handle")
            or action["actionId"]
        ),
        str(params.get("index", "")),
        str(params.get("slot", "")),
    )


def _rank(observation, evaluate):
    ranked = []
    seen = set()
    for action in observation.get("legalActions") or ():
        action_id = action["actionId"]
        if action_id in seen:
            continue
        seen.add(action_id)
        score, summary = evaluate(action)
        score = max(-1_000_000.0, min(1_000_000.0, _number(score, -1_000_000.0)))
        ranked.append((score, action_id, action, summary))
    ranked.sort(key=lambda row: (-row[0], row[1]))
    if not ranked:
        return safe_fallback_decision(observation, reason="当前没有可选动作")

    scored = []
    for score, _, action, _ in ranked[:3]:
        if scored and score >= scored[-1][1]:
            score = scored[-1][1] - 0.001
        scored.append((action, score))
    return choose_action(ranked[0][2], summary=ranked[0][3], scored=scored)


def _hp_ratio(ctx):
    return max(0.0, min(1.0, _number(ctx.hp_ratio)))


def _basic_card(card):
    card_id = str(card.get("id") or "").upper()
    return (
        card_id in {"STRIKE", "DEFEND", "BASIC_STRIKE", "BASIC_DEFEND"}
        or bool(
            re.match(
                r"^(STRIKE|DEFEND)_(IRONCLAD|SILENT|DEFECT|REGENT|NECROBINDER|FOOL)$",
                card_id,
            )
        )
        or _key(card.get("name")) in {"strike", "defend", "打击", "防御"}
    )


def _draft_value(card, f, ctx):
    if f.is_curse_or_status or f.unplayable:
        return -12.0

    cost = max(0.0, f.energy_cost)
    if f.is_x_cost:
        cost = max(1.0, cost)
    deck_size = len(ctx.master_deck)
    value = (
        0.40 * f.total_damage
        + (2.2 if f.is_aoe and f.total_damage > 0 else 0.0)
        + (0.46 if _hp_ratio(ctx) < 0.65 else 0.35) * f.block
        + 0.85 * f.heal
        + 2.05 * f.draw
        + 2.40 * f.energy_gain
        + 1.75 * f.star_gain
        + 0.85 * f.apply_weak
        + 0.65 * f.apply_vulnerable
        + 0.65 * f.apply_poison
        + 2.50 * f.gain_strength
        + 2.15 * f.gain_dexterity
        + 1.10 * f.gain_focus
        - 2.20 * cost
        - 0.70 * max(0, f.star_cost)
    )
    if _key(f.card_type) == "power":
        value += 1.0
    if f.upgraded:
        value += 0.45
    if f.ethereal:
        value -= 0.6
    if _basic_card(card):
        value -= 2.5
    card_id = card.get("id")
    if card_id:
        copies = sum(entry.get("id") == card_id for entry in ctx.master_deck)
        value -= max(0, copies - 1) * (0.8 + 0.35 * cost)
    value -= max(0, deck_size - 15) * 0.12
    return value


def _removal_value(card, f, ctx):
    if f.is_curse_or_status or f.unplayable:
        return 14.0
    value = -_draft_value(card, f, ctx)
    if _basic_card(card):
        value += 5.0
        if _hp_ratio(ctx) < 0.6 and _key(f.card_type) == "attack":
            value += 0.8
    if f.upgraded:
        value -= 2.0
    return value


def _upgrade_value(card, f, ctx):
    if f.upgraded or f.is_curse_or_status or f.unplayable:
        return -12.0
    value = 0.55 * _draft_value(card, f, ctx)
    value += 1.3 * (f.draw > 0 or f.energy_gain > 0 or f.star_gain > 0)
    value += 1.1 * (f.is_aoe or f.hits > 1 or _key(f.card_type) == "power")
    value -= 1.5 * _basic_card(card)
    return value


def _potions(ctx):
    return [
        potion for potion in ctx.potions if not potion.get("empty") and potion.get("id")
    ]


def _potion_for_action(ctx, action):
    params = action.get("params", {})
    filled = _potions(ctx)
    slot = params.get("slot")
    if slot is not None:
        return next(
            (potion for potion in filled if str(potion.get("slot")) == str(slot)), {}
        )
    potion_id = params.get("id")
    matches = [
        potion for potion in filled if potion_id and potion.get("id") == potion_id
    ]
    if len(matches) == 1:
        return matches[0]
    return filled[0] if len(filled) == 1 else {}


def _potion_value(data):
    effect = parse_effect_text(_description(data))
    return (
        0.42 * effect.damage * (1.5 if effect.aoe else 1.0)
        + 0.42 * effect.block
        + 0.85 * effect.heal
        + 1.45 * effect.energy_gain
        + 1.05 * effect.draw
    )


def _song_bow_opening(ctx):
    if ctx.turn != 1:
        return ""
    for relic in ctx.relics:
        if not any(
            name in _key(_label(relic)) for name in ("songbow", "歌弓", "鸣歌之弓")
        ):
            continue
        description = _description(relic)
        for card_type, pattern in (
            ("attack", r"first\s+card.{0,24}attack|第一张牌.{0,12}攻击"),
            ("skill", r"first\s+card.{0,24}skill|第一张牌.{0,12}技能"),
        ):
            if re.search(pattern, description):
                return card_type
    return ""


class FoolA0Bot(BaseArenaBot):
    def __init__(self):
        super().__init__()
        self.on_run_start("")

    def on_run_start(self, seed: str) -> None:
        self._skipped_card_rewards = set()
        self._opened_card_reward = None
        self._screen_floor = None
        self._screen_attempts = {}
        self._opening_play = None

    def _floor(self, ctx):
        return (ctx.act_index, ctx.total_floor)

    def _screen_decision(self, observation, ctx, screen, evaluate, memory, exits):
        floor = self._floor(ctx)
        if self._screen_floor != floor:
            self._screen_floor = floor
            self._screen_attempts.clear()
        attempts = self._screen_attempts.setdefault((screen, memory), {})
        seq = observation.get("decisionSeq")
        actions = observation.get("legalActions") or ()
        action_by_id = {action["actionId"]: action for action in actions}

        def score(action):
            value, summary = evaluate(action)
            key = _identity(action)
            if key not in exits and key in attempts and attempts[key] != seq:
                return value - 10_000.0, "当前选项已尝试，优先选择可推进的动作"
            return value, summary

        decision = _rank(observation, score)
        chosen = action_by_id.get(decision.action_id)
        if chosen is not None and _identity(chosen) not in exits:
            attempts.setdefault(_identity(chosen), seq)
        return decision

    def decide_combat(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = observation.get("legalActions") or ()
        combat_kinds = {"play_card", "end_turn", "use_potion"}
        if not any(action["kind"] in combat_kinds for action in actions):
            return self.decide_other(observation)

        enemies = ctx.hittable_enemies
        incoming = total_incoming_damage(ctx.living_enemies)
        block_gap = max(0, incoming - ctx.block)
        lethal_incoming = block_gap >= max(1, ctx.hp)
        danger = 1.0 + 0.65 * (1.0 - _hp_ratio(ctx)) + 0.85 * lethal_incoming
        encounter = _key(ctx.room_type)
        important_fight = "boss" in encounter or "elite" in encounter
        remaining_hp = sum(effective_hp(enemy) for enemy in enemies)
        seq = observation.get("decisionSeq")
        opening = (self._floor(ctx), ctx.turn)
        song_bow_type = (
            _song_bow_opening(ctx)
            if self._opening_play is None
            or self._opening_play == (opening, seq)
            or self._opening_play[0] != opening
            else ""
        )
        plays = {}
        for action in actions:
            if action["kind"] == "play_card":
                card = card_for_action(ctx, action) or {}
                plays[action["actionId"]] = (
                    card,
                    parse_card_features(card),
                    target_enemy_for_action(ctx, action),
                )

        def impact(damage, targets, block=0, weak=0):
            prevented = 0.0
            damage_value = 0.0
            kills = 0
            for enemy in targets:
                hp = effective_hp(enemy)
                attack = enemy_incoming_damage(enemy)
                if damage > 0 and hp > 0 and damage >= hp:
                    kills += 1
                    prevented += attack
                elif weak > 0 and attack > 0:
                    prevented += min(attack, max(1, int(0.25 * attack)))
                damage_value += min(max(0, hp), max(0, damage))
            covered = min(block_gap, max(0, block) + prevented)
            finish = bool(kills and kills == len(ctx.living_enemies))
            value = 0.62 * damage_value + danger * covered + 5.0 * kills
            if lethal_incoming and block_gap - covered < ctx.hp:
                value += 14.0
            if finish:
                value += 55.0
            return value, kills, covered, finish

        card_scores = {}
        safe_card = False
        finishing_card = False
        for action_id, (card, f, target) in plays.items():
            targets = enemies if f.is_aoe else ((target,) if target is not None else ())
            value, kills, covered, finish = impact(
                f.total_damage, targets, f.block, f.apply_weak
            )
            safe_card |= lethal_incoming and block_gap - covered < ctx.hp
            finishing_card |= finish
            cost = max(0, ctx.energy if f.is_x_cost else f.energy_cost)
            energy_after = max(0, ctx.energy - cost + f.energy_gain)
            stars_after = max(0, ctx.stars - max(0, f.star_cost) + f.star_gain)
            other_cards = [
                candidate
                for other_id, (other, candidate, _) in plays.items()
                if other_id != action_id
                and other
                and (
                    not card.get("cardInstanceId")
                    or other.get("cardInstanceId") != card.get("cardInstanceId")
                )
            ]
            can_follow_attack = any(
                _key(other.card_type) == "attack"
                and (
                    energy_after > 0
                    if other.is_x_cost
                    else max(0, other.energy_cost) <= energy_after
                )
                and max(0, other.star_cost) <= stars_after
                for other in other_cards
            )
            drawn = min(
                max(0, f.draw), max(0, ctx.draw_pile_count) + len(ctx.discard_pile)
            )
            draw_value = drawn * (2.0 if energy_after > 0 or stars_after > 0 else 0.6)
            vulnerability = f.apply_vulnerable if targets and not kills else 0
            scaling = (
                f.gain_strength * (2.7 if can_follow_attack else 1.55)
                + f.gain_dexterity * 1.45
                + f.gain_focus * (1.4 if ctx.orbs else 0.3)
                + f.apply_poison * (0.60 if targets and not finish else 0.0)
            )
            if important_fight or remaining_hp > 45:
                scaling *= 1.25
            value += (
                draw_value
                + 1.55 * f.energy_gain
                + (1.65 if ctx.stars < 3 else 0.85) * f.star_gain
                + (1.6 if can_follow_attack else 0.45) * vulnerability
                + scaling
                + 1.55 * min(max(0, ctx.max_hp - ctx.hp), max(0, f.heal))
                - 0.85 * cost
                - 0.52 * max(0, f.star_cost)
            )
            if f.exhausts and not kills and not finish:
                value -= 0.5
            if not card or f.is_curse_or_status or f.unplayable:
                value -= 4.0
            if song_bow_type and _key(f.card_type) == song_bow_type and value > 0:
                value += 2.5

            if finish:
                summary = "预计这一张牌可以结束战斗"
            elif kills:
                summary = "优先击倒目标，减少敌方后续行动"
            elif covered:
                summary = "降低本回合即将承受的伤害"
            elif song_bow_type and _key(f.card_type) == song_bow_type and value > 0:
                summary = "按歌弓当前说明安排首回合出牌"
            elif draw_value or f.energy_gain or f.star_gain:
                summary = "先补充手牌、能量或星星，衔接后续出牌"
            elif scaling or (vulnerability and can_follow_attack):
                summary = "先建立增益或易伤，提高后续输出"
            elif f.heal:
                summary = "利用当前机会恢复生命"
            else:
                summary = "按当前费用和目标血量选择输出"
            card_scores[action_id] = (value, summary)

        def evaluate(action):
            kind = action["kind"]
            if kind == "play_card":
                return card_scores[action["actionId"]]
            if kind == "end_turn":
                return 0.0, "当前可用动作的收益有限，结束回合"
            if kind == "use_potion":
                potion = _potion_for_action(ctx, action)
                if not potion:
                    return -18.0, "保留效果尚不明确的药水"
                effect = parse_effect_text(_description(potion))
                target = target_enemy_for_action(ctx, action)
                targets = (
                    enemies if effect.aoe else ((target,) if target is not None else ())
                )
                if target is None and not effect.aoe and len(enemies) == 1:
                    targets = enemies
                value, kills, covered, finish = impact(
                    effect.damage, targets, effect.block
                )
                value += (
                    min(max(0, ctx.max_hp - ctx.hp), max(0, effect.heal)) * 1.55
                    + 1.4 * effect.energy_gain
                    + (1.3 if ctx.energy > 0 else 0.4) * effect.draw
                )
                value -= (
                    12.0 - 3.0 * important_fight - 2.0 * (not ctx.open_potion_slots)
                )
                if finishing_card or (safe_card and lethal_incoming and not finish):
                    value -= 45.0
                if finish or (lethal_incoming and block_gap - covered < ctx.hp):
                    return value, "药水可结束战斗或化解致命攻势"
                if kills or covered:
                    return value, "用药水减轻这一轮的攻击压力"
                return value, "权衡药水的即时收益和后续战斗价值"
            if kind == "drop_potion":
                return -30.0, "战斗中保留现有药水"
            return -100.0, "当前战斗优先处理敌方行动"

        decision = _rank(observation, evaluate)
        if decision.action_id in plays and self._opening_play != (opening, seq):
            if self._opening_play is None or self._opening_play[0] != opening:
                self._opening_play = (opening, seq)
        return decision

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        floor = self._floor(ctx)

        def evaluate(action):
            if action["kind"] == "card_take":
                card = card_for_action(ctx, action) or {}
                f = parse_card_features(card)
                threshold = 0.7 if len(ctx.master_deck) < 13 else 1.7
                return _draft_value(
                    card, f, ctx
                ) - threshold, "补充能改善输出、防御或资源循环的牌"
            if action["kind"] == "card_alternative":
                if _skip_card(action):
                    return 0.0, "跳过牌组收益偏低的卡牌奖励"
                params = action.get("params", {})
                effect = parse_effect_text(_description(params))
                score = 1.35 * effect.max_hp_gain + 0.08 * effect.gold_gain
                score += min(effect.heal, max(0, ctx.max_hp - ctx.hp))
                score -= (
                    effect.hp_loss + 1.5 * effect.max_hp_loss + 4.0 * effect.curse_risk
                )
                return score - 0.1, "选择卡牌以外的即时奖励"
            return -100.0, "优先处理当前卡牌奖励"

        decision = _rank(observation, evaluate)
        for action in observation.get("legalActions") or ():
            if action["actionId"] != decision.action_id:
                continue
            if action["kind"] == "card_alternative" and _skip_card(action):
                if self._opened_card_reward == floor:
                    self._skipped_card_rewards.add(floor)
            if action["kind"] in {"card_take", "card_alternative"}:
                self._opened_card_reward = None
            break
        return decision

    def decide_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        floor = self._floor(ctx)
        actions = observation.get("legalActions") or ()
        offered_potions = [
            action.get("params", {})
            for action in actions
            if action["kind"] == "reward_take"
            and "potion" in _key(action.get("params", {}).get("type"))
        ]

        def evaluate(action):
            kind = action["kind"]
            params = action.get("params", {})
            reward_type = _key(params.get("type"))
            if kind == "reward_skip":
                return 0.0, "当前没有值得继续领取的奖励"
            if kind == "drop_potion":
                held = _potion_for_action(ctx, action)
                if held and offered_potions and not ctx.open_potion_slots:
                    upgrade = max(map(_potion_value, offered_potions)) - _potion_value(
                        held
                    )
                    if _description(held) and upgrade >= 3.0:
                        return 2.0, "腾出药水栏，换取当前收益更高的药水"
                return -26.0, "保留已有药水"
            if kind != "reward_take":
                return -100.0, "优先处理战利品"
            if _card_reward(action):
                if floor in self._skipped_card_rewards:
                    return -20_000.0, "本层已经跳过这份卡牌奖励"
                return 6.0, "查看卡牌奖励是否有合适的补强"
            if "relic" in reward_type:
                return 13.0, "领取提供持续收益的遗物"
            if "gold" in reward_type:
                return 8.0 + 0.03 * _number(
                    params.get("gold")
                ), "领取金币，用于移除或补强"
            if "potion" in reward_type:
                if ctx.open_potion_slots:
                    return 4.0 + 0.2 * _potion_value(
                        params
                    ), "药水栏有空位，补充应急资源"
                return -18.0, "药水栏已满，保留现有药水"
            return 1.0, "领取当前可用的战利品"

        decision = _rank(observation, evaluate)
        if any(
            action["actionId"] == decision.action_id
            and action["kind"] == "reward_take"
            and _card_reward(action)
            for action in actions
        ):
            self._opened_card_reward = floor
        return decision

    def decide_map(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        graph = MapGraph.from_observation(observation)
        hp = _hp_ratio(ctx)
        attack_count = sum(
            _key(card.get("type") or card.get("cardType")) == "attack"
            and not _basic_card(card)
            for card in ctx.master_deck
        )
        prepared = min(3, attack_count) * 0.6 + min(2, len(_potions(ctx))) * 0.45
        weights = {
            "Monster": 1.7 if hp >= 0.58 else -1.1,
            "Elite": -5.0 + 5.2 * hp + prepared,
            "RestSite": 1.1 + 5.0 * (1.0 - hp),
            "Shop": min(2.5, max(-0.5, (_number(ctx.gold) - 55) / 42)),
            "Treasure": 2.7,
            "Unknown": 1.1 if hp < 0.58 else 0.5,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }

        def evaluate(action):
            if action["kind"] != "map_go":
                return -100.0, "优先选择地图上的合法路线"
            params = action.get("params", {})
            col, row = params.get("col"), params.get("row")
            node_type = params.get("type")
            value = 0.0
            if isinstance(col, int) and isinstance(row, int):
                value = _number(graph.best_path_score(col, row, weights))
            value += 0.8 * weights.get(node_type, 0.0)
            if node_type == "Elite" and hp < 0.48:
                value -= 4.5
            if node_type == "RestSite" and hp < 0.55:
                return value, "血量偏低，选择能尽快到达营火的路线"
            if node_type == "Elite":
                return value, "权衡当前血量、牌组和药水后选择精英路线"
            if node_type == "Shop" and ctx.gold >= 75:
                return value, "金币充足，优先考虑商店及其后续路线"
            return value, "综合前方营火、商店和战斗风险选择路线"

        return _rank(observation, evaluate)

    def decide_shop(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = observation.get("legalActions") or ()
        exits = {
            _identity(action) for action in actions if action["kind"] == "shop_leave"
        }
        deck = [(card, parse_card_features(card)) for card in ctx.master_deck]
        removal = max((_removal_value(card, f, ctx) for card, f in deck), default=-8.0)

        def evaluate(action):
            if action["kind"] == "shop_leave":
                return 0.0, "保留金币，离开当前商店"
            if action["kind"] == "drop_potion":
                held = _potion_for_action(ctx, action)
                upgrades = [
                    _potion_value(offer.get("params", {}))
                    for offer in actions
                    if offer["kind"] == "shop_buy"
                    and offer.get("params", {}).get("entryType") == "potion"
                    and 0
                    <= _number(offer.get("params", {}).get("cost"), -1)
                    <= ctx.gold
                ]
                if (
                    held
                    and _description(held)
                    and upgrades
                    and not ctx.open_potion_slots
                ):
                    if max(upgrades) - _potion_value(held) >= 6.0:
                        return 0.5, "替换收益明显偏低的药水"
                return -25.0, "保留当前药水"
            if action["kind"] != "shop_buy":
                return -100.0, "优先处理商店商品"
            params = action.get("params", {})
            cost = _number(params.get("cost"), -1)
            if cost < 0 or cost > ctx.gold:
                return -35.0, "商品价格或购买收益尚不明确"
            entry = params.get("entryType")
            price = cost * (0.057 if ctx.gold >= 160 else 0.075)
            if entry == "card_removal":
                return 4.2 + max(-3.0, removal) - price, "优先移除诅咒或低效基础牌"
            if entry == "card":
                card = card_for_action(ctx, action) or {}
                value = _draft_value(card, parse_card_features(card), ctx)
                return value - price - 0.5, "购买能补足牌组短板的卡牌"
            if entry == "relic":
                effect = parse_effect_text(_description(params))
                value = 7.0 + 0.9 * effect.max_hp_gain + 1.4 * effect.energy_gain
                value += 0.75 * effect.draw + 0.25 * effect.block + 0.16 * effect.damage
                value -= 1.2 * effect.hp_loss + 4.0 * effect.curse_risk
                return value - price, "比较遗物的持续收益与当前价格"
            if entry == "potion":
                if not ctx.open_potion_slots:
                    return -22.0, "药水栏已满，暂缓购买"
                value = _potion_value(params) + 2.0 * (1.0 - _hp_ratio(ctx))
                return value - price - 1.0, "用空药水栏补充高价值应急手段"
            return -5.0 - price, "当前优先把金币留给明确的补强"

        memory = (
            ctx.gold,
            len(ctx.master_deck),
            len(ctx.relics),
            tuple(
                (str(potion.get("slot")), str(potion.get("id")))
                for potion in _potions(ctx)
            ),
        )
        return self._screen_decision(observation, ctx, "shop", evaluate, memory, exits)

    def decide_rest(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        missing_hp = max(0, ctx.max_hp - ctx.hp)
        hp = _hp_ratio(ctx)
        upgrade = max(
            (
                _upgrade_value(card, parse_card_features(card), ctx)
                for card in ctx.master_deck
            ),
            default=-8.0,
        )

        def evaluate(action):
            if action["kind"] != "rest_choose":
                return -100.0, "优先处理当前营火选项"
            params = action.get("params", {})
            label = _key(classify_rest_action(action)) + _key(_label(params))
            effect = parse_effect_text(_description(params))
            if (
                any(word in label for word in ("heal", "rest", "休息", "治疗"))
                or effect.heal
            ):
                estimated_heal = effect.heal or int(0.30 * ctx.max_hp)
                recovered = min(missing_hp, estimated_heal)
                value = recovered * (0.32 + 0.95 * (1.0 - hp))
                if recovered and hp < 0.40:
                    value += 5.0
                return value, "恢复生命，提高接下来几场战斗的容错"
            if (
                any(word in label for word in ("smith", "upgrade", "锻造", "升级"))
                or effect.upgrade_card
            ):
                return 3.5 + upgrade, "血量允许时升级收益最高的核心牌"
            if effect.remove_card:
                return 5.0, "利用营火移除低效牌"
            return (
                0.5 + effect.max_hp_gain - 1.2 * effect.hp_loss,
                "比较营火选项的长期收益",
            )

        return _rank(observation, evaluate)

    def decide_event(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        event = ctx.event_data or {}
        actions = observation.get("legalActions") or ()

        def is_exit(action):
            params = action.get("params", {})
            label = _key(_label(params))
            return action["kind"] == "act_proceed" or any(
                word in label
                for word in ("leave", "proceed", "continue", "离开", "继续")
            )

        exits = {_identity(action) for action in actions if is_exit(action)}
        choices = tuple(sorted(_identity(action) for action in actions))
        memory = (str(event.get("id") or event.get("title") or ""), choices)

        def evaluate(action):
            if _identity(action) in exits:
                return 0.0, "结束当前事件，继续前进"
            if action["kind"] != "event_choose":
                return -100.0, "优先处理当前事件选项"
            params = action.get("params", {})
            effect = parse_effect_text(_description(params))
            hp = _hp_ratio(ctx)
            hp_loss = max(0, effect.hp_loss) + max(0, effect.max_hp_loss)
            if hp_loss >= ctx.hp and hp_loss > 0:
                return -50.0, "避免可能耗尽当前生命的事件代价"
            value = (
                min(max(0, ctx.max_hp - ctx.hp), effect.heal)
                * (0.75 + 0.6 * (1.0 - hp))
                + 1.3 * effect.max_hp_gain
                + 0.07 * effect.gold_gain
                - 0.07 * effect.gold_loss
                + 6.0 * effect.remove_card
                + 4.0 * effect.upgrade_card
                + 2.0 * effect.transform_card
                + 7.0 * effect.obtain_relic
                + 0.8 * effect.obtain_card
                + 1.8 * effect.obtain_potion * bool(ctx.open_potion_slots)
                - (1.1 + 0.9 * (1.0 - hp)) * hp_loss
                - 6.0 * effect.curse_risk
            )
            summary = (
                "权衡事件的生命代价与长期收益"
                if hp_loss
                else "按事件说明选择能改善生存或牌组的选项"
            )
            return value, summary

        return self._screen_decision(observation, ctx, "event", evaluate, memory, exits)

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        ctx = extract_context(observation)
        prompt = _text(scope.get("prompt"))
        intent = _key(classify_selection_intent(scope))
        screen = _key(scope.get("screen"))
        combat_selection = ctx.in_combat or screen in {
            "nplayerhand",
            "ncombatpilecardselectscreen",
        }

        if "upgrade" in intent or re.search(r"upgrad|升级|强化", prompt):
            mode = "upgrade"
        elif "transform" in intent or re.search(
            r"transform|变化|变换|转化|转换", prompt
        ):
            mode = "remove"
        elif "exhaust" in intent or re.search(r"exhaust|消耗|放逐", prompt):
            mode = "exhaust"
        elif "remove" in intent or re.search(r"remove|移除|删除", prompt):
            mode = "remove"
        elif re.search(
            r"discard.{0,16}(pile|to (your )?hand)|from.{0,16}discard|从弃牌堆", prompt
        ):
            mode = "take"
        elif "discard" in intent or re.search(r"discard|弃置|丢弃", prompt):
            mode = "discard"
        elif (
            re.search(r"放回|置于.{0,8}牌堆顶|top of.{0,12}deck", prompt)
            and screen == "nplayerhand"
        ):
            mode = "discard"
        else:
            mode = "take"

        pool = (*ctx.hand, *ctx.discard_pile, *ctx.exhaust_pile, *ctx.master_deck)
        by_instance = {
            str(card["cardInstanceId"]): card
            for card in pool
            if card.get("cardInstanceId") is not None
        }
        by_model = {}
        for card in pool:
            if card.get("id") is not None:
                by_model.setdefault(str(card["id"]), card)
        incoming = max(0, total_incoming_damage(ctx.living_enemies) - ctx.block)

        def card_value(candidate, identity=None):
            source = identity or candidate
            instance_id = source.get("cardInstanceId") or source.get("handle")
            model_id = source.get("id")
            card = (
                by_instance.get(str(instance_id)) or by_model.get(str(model_id)) or {}
            )
            card = {**card, **candidate}
            f = parse_card_features(card)
            if mode == "upgrade":
                return _upgrade_value(card, f, ctx)
            if mode == "remove":
                return _removal_value(card, f, ctx)
            if not combat_selection:
                return _draft_value(card, f, ctx) - 1.0
            if f.is_curse_or_status or f.unplayable:
                value = -14.0
            else:
                cost = max(0, ctx.energy if f.is_x_cost else f.energy_cost)
                value = (
                    0.5 * f.total_damage
                    + min(incoming, f.block)
                    + 1.4 * f.draw
                    + 1.8 * f.energy_gain
                    + 1.5 * f.star_gain
                    + 1.4 * f.gain_strength
                    + 0.6 * f.apply_weak
                    + 0.9 * min(max(0, ctx.max_hp - ctx.hp), f.heal)
                    - 1.3 * cost
                    - 0.65 * max(0, f.star_cost)
                )
                if f.total_damage and any(
                    f.can_kill(enemy) for enemy in ctx.hittable_enemies
                ):
                    value += 4.0
                if cost > ctx.energy or f.star_cost > ctx.stars:
                    value -= 4.0
            return -value if mode in {"discard", "exhaust"} else value

        ranked = []
        for candidate in scope.get("candidates") or ():
            index = candidate.get("index")
            if type(index) is not int:
                continue
            bundle = candidate.get("cards")
            card = candidate.get("card")
            if screen == "nchooseabundleselectionscreen" and isinstance(bundle, list):
                value = sum(
                    card_value(entry) for entry in bundle if isinstance(entry, dict)
                )
            elif isinstance(card, dict):
                value = card_value(card, {**candidate, **card})
            else:
                value = card_value(candidate)
            ranked.append((_number(value), index))
        ranked.sort(key=lambda item: (-item[0], item[1]))

        summaries = {
            "remove": "优先处理诅咒和低效基础牌",
            "upgrade": "优先升级对牌组贡献最大的牌",
            "discard": "保留当前回合更有用的牌",
            "exhaust": "优先消耗当前战斗中价值较低的牌",
            "take": "按提示选择当前收益最高的牌或牌组",
        }
        minimum = int(_number(scope.get("min")))
        maximum = max(minimum, int(_number(scope.get("max"), minimum)))
        beneficial = [index for value, index in ranked if value > 0]
        can_decline = minimum == 0 or bool(scope.get("allowEmpty"))
        prefer_cancel = bool(scope.get("cancelable")) and can_decline and not beneficial
        if len(beneficial) > minimum:
            indices = beneficial[:maximum]
            prefer_min = False
        else:
            indices = [index for _, index in ranked]
            prefer_min = True
        return make_selection_decision(
            scope,
            indices,
            prefer_cancel=prefer_cancel,
            prefer_min=prefer_min,
            summary=summaries[mode],
        )

    def decide_treasure(self, observation: dict) -> AgentDecision:
        return _rank(
            observation,
            lambda action: (
                (10.0, "打开宝箱，获取可用的遗物奖励")
                if action["kind"] == "treasure_open"
                else (-10.0, "处理当前宝箱界面的可用动作")
            ),
        )

    def decide_act(self, observation: dict) -> AgentDecision:
        return _rank(
            observation,
            lambda action: (
                (10.0, "完成本幕结算，进入下一幕")
                if action["kind"] == "act_proceed"
                else (-10.0, "处理当前结算界面的可用动作")
            ),
        )

    def decide_other(self, observation: dict) -> AgentDecision:
        kinds = {action["kind"] for action in observation.get("legalActions") or ()}
        for matching, hook in (
            ({"card_take", "card_alternative"}, self.decide_card_reward),
            ({"reward_take", "reward_skip"}, self.decide_reward),
            ({"shop_buy", "shop_leave"}, self.decide_shop),
            ({"rest_choose"}, self.decide_rest),
            ({"event_choose"}, self.decide_event),
            ({"treasure_open"}, self.decide_treasure),
            ({"map_go"}, self.decide_map),
            ({"act_proceed"}, self.decide_act),
            ({"play_card", "end_turn", "use_potion"}, self.decide_combat),
        ):
            if kinds & matching:
                return hook(observation)
        return _rank(observation, lambda action: (0.0, "选择当前界面提供的合法动作"))


ALGORITHMS = {
    "fool_a0_gpt62sol": (
        lambda params: FoolA0Bot(),
        {
            "display_name": "愚者A0 · GPT-6.2-Sol",
            "family": "Fool-A0",
            "color": "#fb923c",
            "version": "1.0.0",
            "description": "愚者进阶 0，依据歌弓说明、能量与星星安排出牌，并按血量评估路线。",
        },
    ),
}
