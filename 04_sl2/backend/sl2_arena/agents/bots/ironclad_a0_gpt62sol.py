"""IRONCLAD A0.

战斗中用击杀和格挡减少掉血，利用易伤、多段攻击、力量与消耗联动。
燃烧之血提供战后回复。危险回合优先保命，药水优先留给精英和首领。

战斗外根据血量、牌组和药水比较完整路线。血量不足以支撑下一段路线时休息，
其余时候优先升级常用牌。商店优先移除诅咒和低效初始牌。
选牌界面根据提示处理升级、弃置、消耗、取回、转换和卡牌组合。

战斗预估使用公开手牌和当前意图，最多比较三步。抽牌和敌方特殊反应按
启发式估值。此模块尚未在 Arena 运行时验证。
"""

from dataclasses import dataclass
from math import isfinite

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
    enemy_attack_hits,
    enemy_incoming_damage,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
)


def _number(value, default=0.0):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return result if isfinite(result) else default


def _key(value):
    return "".join(c for c in str(value or "").casefold() if c.isalnum())


def _text(row):
    return " ".join(
        str(row.get(field) or "")
        for field in ("id", "type", "title", "name", "description", "renderedDesc")
    ).casefold()


def _has(text, *terms):
    return any(term in text for term in terms)


def _params(action):
    return action.get("params") or {}


def _actions(observation):
    return observation.get("legalActions") or ()


def _rank(rows):
    return sorted(
        ((action, _number(score), reason) for action, score, reason in rows),
        key=lambda row: (-row[1], row[0]["actionId"]),
    )


def _decision(observation, rows):
    ranked = _rank(rows)
    if not ranked:
        legal = _actions(observation)
        if not legal:
            return safe_fallback_decision(observation, reason="当前没有普通行动")
        ranked = _rank((a, 0.0, "推进当前界面") for a in legal)
    action, _, summary = ranked[0]
    return choose_action(
        action,
        summary=summary,
        scored=[(candidate, score) for candidate, score, _ in ranked[:3]],
    )


def _power(entity, name, chinese):
    powers = entity.get("powers") or ()
    if isinstance(powers, dict):
        powers = [
            dict(value, id=key)
            if isinstance(value, dict)
            else {"id": key, "amount": value}
            for key, value in powers.items()
        ]
    for power in powers:
        if not isinstance(power, dict):
            continue
        identity = _key(power.get("id") or power.get("name") or power.get("type"))
        if name in identity or chinese in identity:
            return _number(
                power.get("amount", power.get("stacks", power.get("value", 1)))
            )
    return 0.0


def _burning_blood(ctx):
    if any(
        _has(_key(_text(relic)), "burningblood", "燃烧之血") for relic in ctx.relics
    ):
        return 6.0
    return 0.0


def _danger(ctx):
    room = _key(ctx.room_type)
    return _has(room, "elite", "boss", "精英", "首领")


class _Deck:
    def __init__(self, cards):
        self.cards = tuple(cards)
        self.entries = [(card, parse_card_features(card)) for card in self.cards]
        self.size = len(self.entries)
        self.aoe = sum(f.is_aoe and f.total_damage > 0 for _, f in self.entries)
        self.attacks = sum(_key(f.card_type) == "attack" for _, f in self.entries)
        self.hits = sum(
            max(0, f.hits - 1) for _, f in self.entries if f.total_damage > 0
        )
        self.guard = sum(f.block >= 7 or f.apply_weak > 0 for _, f in self.entries)
        self.scaling = sum(
            f.gain_strength > 0 or f.gain_dexterity > 0 for _, f in self.entries
        )
        self.exhaust = sum(f.exhausts for _, f in self.entries)
        self.synergy = sum(
            _has(_key(card.get("id")), "feelnopain", "darkembrace", "charonsashes")
            for card, _ in self.entries
        )
        self.frontload = sum(
            f.total_damage >= 8
            and (
                f.energy_cost is None
                or _number(f.energy_cost, 1) <= 1
                or f.total_damage >= 15
            )
            for _, f in self.entries
        )

    def value(self, card, f=None, early=False):
        f = parse_card_features(card) if f is None else f
        kind = _key(f.card_type or card.get("type") or card.get("cardType"))
        identity = _key(card.get("id") or card.get("name"))
        if f.is_curse_or_status or kind in ("curse", "status"):
            return -9.0
        if f.unplayable:
            return -5.0
        cost = max(0.0, _number(f.energy_cost, 1))
        damage = f.total_damage * (
            1.0 + (0.45 if f.is_aoe and self.aoe < 2 else 0.22 if f.is_aoe else 0)
        )
        strength = f.gain_strength * (1.15 + 0.2 * min(self.hits, 6))
        utility = (
            (0.40 if early else 0.33) * damage
            + (0.39 if self.guard < 4 else 0.30) * f.block
            + 0.80 * f.draw
            + 1.65 * f.energy_gain
            + 0.55 * f.heal
            + 0.58 * f.apply_vulnerable
            + 0.8 * f.apply_weak
            + strength
            + 1.5 * f.gain_dexterity
            + 0.20 * f.apply_poison
        )
        if kind == "power":
            utility += 0.6 if not early else 0.2
        if f.exhausts and kind != "power":
            utility += 0.25 * min(3, self.synergy)
        if f.is_x_cost:
            utility += 0.65
            cost = max(cost, 1.5)
        if _has(identity, "feelnopain", "darkembrace"):
            utility += 1.1 + min(3.0, 0.65 * self.exhaust)
        if _has(identity, "inflame", "spotweakness", "demonform", "limitbreak"):
            utility += 0.35 * min(6, self.hits)
        if _has(identity, "shrugitoff", "pommelstrike", "battletrance"):
            utility += 0.65
        if (
            _has(identity, "immolate", "whirlwind", "cleave", "thunderclap")
            and not self.aoe
        ):
            utility += 0.75
        if identity.startswith(("strike", "defend")) and identity not in (
            "strike",
            "defend",
        ):
            if _has(identity, "ironclad", "starter"):
                utility -= 0.9
        elif identity in ("strike", "defend", "打击", "防御"):
            utility -= 0.9
        return utility - 1.02 * cost

    def draft(self, card, early):
        f = parse_card_features(card)
        identity = _key(card.get("id") or card.get("name"))
        copies = (
            sum(
                _key(entry.get("id") or entry.get("name")) == identity
                for entry, _ in self.entries
            )
            if identity
            else 0
        )
        score = self.value(card, f, early) - 2.0 - 0.45 * copies
        if early and self.frontload < 4 and f.total_damage >= 8:
            score += 0.65
        if not early and self.scaling == 0 and f.gain_strength:
            score += 0.9
        if self.guard < 3 and f.block >= 7:
            score += 0.6
        if self.size >= 20:
            score -= 0.55 + min(0.9, (self.size - 20) * 0.035)
        return score

    def removal(self, card, f=None):
        f = parse_card_features(card) if f is None else f
        if f.is_curse_or_status or _key(f.card_type) in ("curse", "status"):
            return 9.0
        identity = _key(card.get("id") or card.get("name"))
        score = 2.4 - self.value(card, f)
        if identity in ("strike", "strikeironclad", "打击"):
            score += 1.5 if self.attacks >= 5 or self.frontload >= 2 else 0.3
        if identity in ("defend", "defendironclad", "防御"):
            score += 0.45 if self.guard >= 4 else -0.45
        if identity == "bash":
            score -= 2.0
        if f.upgraded:
            score -= 1.0
        return score

    def upgrade(self, card, f=None):
        f = parse_card_features(card) if f is None else f
        if f.is_curse_or_status or f.upgraded:
            return -3.0
        identity = _key(card.get("id") or card.get("name"))
        score = 0.65 + 0.24 * max(0.0, self.value(card, f))
        if f.is_aoe or f.hits >= 2:
            score += 0.75
        if 8 <= f.total_damage <= 12 or 6 <= f.block <= 9:
            score += 0.45
        if _has(
            identity,
            "bash",
            "armaments",
            "inflame",
            "truegrit",
            "battletrance",
            "offering",
        ):
            score += 0.9
        if identity in (
            "strike",
            "strikeironclad",
            "defend",
            "defendironclad",
            "打击",
            "防御",
        ):
            score -= 0.9
        return score


@dataclass(frozen=True)
class _Move:
    action: dict
    token: tuple
    targets: tuple = ()
    cost: float = 0.0
    x_cost: bool = False
    damage: float = 0.0
    hits: int = 1
    block: float = 0.0
    heal: float = 0.0
    self_damage: float = 0.0
    draw: float = 0.0
    energy: float = 0.0
    vulnerable: float = 0.0
    weak: float = 0.0
    strength: float = 0.0
    dexterity: float = 0.0
    attack: bool = False
    skill_block: bool = False
    bonus: float = 0.0
    potion: bool = False


@dataclass(frozen=True)
class _Position:
    hp: float
    foes: tuple
    vulnerable: tuple
    weakened: tuple
    block: float
    energy: float
    strength: float
    dexterity: float
    used: frozenset = frozenset()
    utility: float = 0.0


def _potion_value(row):
    text = _text(row)
    if not text.strip():
        return 0.0
    effect = parse_effect_text(text)
    return (
        2.0
        + 0.16 * effect.damage
        + 0.14 * effect.block
        + 0.24 * effect.heal
        + 0.42 * effect.draw
        + 0.90 * effect.energy_gain
        + (
            1.8
            if _has(
                text, "fairy", "ghost", "varja", "vulnerable", "仙灵", "无实体", "易伤"
            )
            else 0.0
        )
    )


def _potion_for(ctx, action):
    params = _params(action)
    slot = params.get("slot", params.get("potionSlot", params.get("slotIndex")))
    identity = params.get("potionId") or params.get("id")
    for index, potion in enumerate(ctx.potions):
        if not potion or potion.get("empty"):
            continue
        if slot is not None and str(potion.get("slot", index)) == str(slot):
            return potion, index
        if identity and identity == potion.get("id"):
            return potion, index
    return params, slot if slot is not None else identity or action["actionId"]


class IroncladA0Bot(BaseArenaBot):
    def on_run_start(self, seed: str) -> None:
        self._skipped_card_rewards = set()
        self._screen = None
        self._attempts = {}

    def _room(self, ctx):
        return ctx.act_index, ctx.total_floor

    def _screen_choice(self, observation, screen, rows):
        if getattr(self, "_screen", None) != screen:
            self._screen = screen
            self._attempts = {}
        seq = observation.get("decisionSeq")
        adjusted = []
        for action, score, reason, signature in rows:
            if (
                signature is not None
                and signature in self._attempts
                and self._attempts[signature] != seq
            ):
                score -= 1_000.0
                reason = "尝试其他选项后继续推进"
            adjusted.append((action, score, reason))
        ranked = _rank(adjusted)
        if ranked:
            chosen = ranked[0][0]
            for action, _, _, signature in rows:
                if action is chosen and signature is not None:
                    self._attempts[signature] = seq
                    break
        return _decision(observation, ranked)

    def _play_move(
        self, ctx, action, indices, aoe_targets, cache, horizon, exhaust_bonus
    ):
        params = _params(action)
        instance = params.get("cardInstanceId")
        hand_index = params.get("handIndex")
        token = ("card", instance if instance is not None else hand_index)
        if token not in cache:
            card = card_for_action(ctx, action) or {}
            cache[token] = card, parse_card_features(card)
        card, f = cache[token]
        enemy = target_enemy_for_action(ctx, action)
        target = indices.get(id(enemy))
        targets = aoe_targets if f.is_aoe else (target,) if target is not None else ()
        attack = _key(f.card_type or card.get("type")) == "attack"
        identity = _key(card.get("id") or card.get("name"))
        draw = min(max(0, ctx.draw_pile_count) + len(ctx.discard_pile), max(0, f.draw))
        side = 0.25 * f.apply_poison + (exhaust_bonus if f.exhausts else 0.0)
        if _has(identity, "feelnopain", "darkembrace"):
            side += min(3.0, horizon) * 0.75
        if f.triggers_selection and _has(identity, "armaments", "warcry", "headbutt"):
            side += 0.8
        if _has(identity, "secondwind", "fiendfire"):
            side += 0.45 * sum(
                _key(item.get("type") or item.get("cardType")) in ("curse", "status")
                for item in ctx.hand
            )
        self_damage = 0
        if _has(identity, "hemokinesis", "bloodletting", "offering"):
            self_damage = parse_effect_text(_text(card)).hp_loss
        return _Move(
            action=action,
            token=token,
            targets=targets,
            cost=max(0.0, _number(f.energy_cost, 1)),
            x_cost=f.is_x_cost,
            damage=max(0.0, f.total_damage),
            hits=max(1, int(f.hits)),
            block=f.block,
            heal=f.heal,
            draw=draw,
            energy=f.energy_gain,
            vulnerable=f.apply_vulnerable,
            weak=f.apply_weak,
            strength=f.gain_strength,
            dexterity=f.gain_dexterity,
            attack=attack,
            skill_block=_key(f.card_type) == "skill" and f.block > 0,
            self_damage=self_damage,
            bonus=side,
        )

    def _potion_move(self, ctx, action, indices, aoe_targets, initial_risk):
        row, slot = _potion_for(ctx, action)
        target = indices.get(id(target_enemy_for_action(ctx, action)))
        text = _text(row)
        effect = parse_effect_text(text)
        vulnerable = 2 if _has(text, "vulnerable", "易伤") and target is not None else 0
        weak = 2 if _has(text, "weak", "虚弱") and target is not None else 0
        strength = 2 if _has(text, "strength potion", "力量药水") else 0
        if not any(
            (
                effect.damage,
                effect.block,
                effect.heal,
                effect.energy_gain,
                effect.draw,
                vulnerable,
                weak,
                strength,
            )
        ):
            return None
        reserve = 2.8 if _danger(ctx) else 7.6
        if not ctx.open_potion_slots:
            reserve -= 0.75
        if initial_risk >= max(1, ctx.hp - 4):
            reserve *= 0.35
        elif initial_risk >= 10 and ctx.hp_ratio < 0.5:
            reserve *= 0.70
        return _Move(
            action=action,
            token=("potion", slot),
            targets=aoe_targets
            if effect.aoe
            else (target,)
            if target is not None
            else (),
            damage=effect.damage,
            block=effect.block,
            heal=effect.heal,
            draw=effect.draw,
            energy=effect.energy_gain,
            vulnerable=vulnerable,
            weak=weak,
            strength=strength,
            bonus=-reserve,
            potion=True,
        )

    def _apply_move(self, state, move, player_weak, horizon, max_hp):
        cost = state.energy if move.x_cost else move.cost
        if move.token in state.used or cost > state.energy or state.hp <= 0:
            return None
        if state.hp <= move.self_damage:
            return None
        targets = [index for index in move.targets if state.foes[index] > 0]
        if move.targets and not targets:
            return None
        hp = list(state.foes)
        vulnerable = list(state.vulnerable)
        weakened = list(state.weakened)
        hits = int(cost) if move.x_cost and move.attack else move.hits
        for index in targets:
            if move.damage > 0:
                per_hit = move.damage / move.hits
                if move.attack:
                    per_hit = max(0.0, per_hit + state.strength)
                    if player_weak:
                        per_hit = int(per_hit * 0.75)
                    if vulnerable[index]:
                        per_hit = int(per_hit * 1.5)
                hp[index] = max(0.0, hp[index] - per_hit * hits)
            if hits or not move.attack:
                vulnerable[index] = max(vulnerable[index], move.vulnerable)
                weakened[index] = max(weakened[index], move.weak)
        block = move.block + (state.dexterity if move.skill_block else 0.0)
        remaining = state.energy - cost + move.energy
        return _Position(
            hp=min(max_hp, state.hp - move.self_damage + move.heal),
            foes=tuple(hp),
            vulnerable=tuple(vulnerable),
            weakened=tuple(weakened),
            block=state.block + max(0.0, block),
            energy=remaining,
            strength=state.strength + move.strength,
            dexterity=state.dexterity + move.dexterity,
            used=state.used | {move.token},
            utility=state.utility
            + move.bonus
            + move.draw * (0.55 + 0.43 * min(3.0, remaining))
            + 0.22 * move.energy
            + 0.10 * min(4.0, horizon) * max(0.0, move.strength),
        )

    def decide_combat(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = _actions(observation)
        enemies = tuple(ctx.living_enemies)
        if not enemies or not any(
            a["kind"] in ("play_card", "end_turn", "use_potion") for a in actions
        ):
            return self.decide_other(observation)

        indices = {id(enemy): index for index, enemy in enumerate(enemies)}
        hittable = {id(enemy) for enemy in ctx.hittable_enemies}
        aoe_targets = tuple(
            i for i, enemy in enumerate(enemies) if id(enemy) in hittable
        )
        enemy_hp = tuple(max(1, effective_hp(enemy)) for enemy in enemies)
        incoming = tuple(max(0, enemy_incoming_damage(enemy)) for enemy in enemies)
        hits = tuple(max(1, enemy_attack_hits(enemy)) for enemy in enemies)
        player = observation.get("player") or {}
        initial = _Position(
            hp=ctx.hp,
            foes=enemy_hp,
            vulnerable=tuple(_power(enemy, "vulnerable", "易伤") for enemy in enemies),
            weakened=tuple(_power(enemy, "weak", "虚弱") for enemy in enemies),
            block=ctx.block,
            energy=ctx.energy,
            strength=_power(player, "strength", "力量"),
            dexterity=_power(player, "dexterity", "敏捷"),
        )
        player_weak = _power(player, "weak", "虚弱") > 0
        risk = max(0, sum(incoming) - ctx.block)
        sustain = _burning_blood(ctx)
        horizon = min(6.0, sum(enemy_hp) / max(10.0, 4.5 * ctx.max_energy))
        exhaust_bonus = 0.55 * _power(player, "feelnopain", "无惧疼痛") + 0.9 * _power(
            player, "darkembrace", "黑暗之拥"
        )

        def evaluate(state):
            live = [i for i, hp in enumerate(state.foes) if hp > 0]
            if not live:
                recovered = min(sustain, max(0, ctx.max_hp - state.hp))
                return (
                    28.0 + 0.7 * sum(enemy_hp) + 1.35 * (state.hp - ctx.hp + recovered)
                )
            expected = 0.0
            progress = 0.0
            for i in live:
                attack = incoming[i]
                if state.weakened[i] > 0 and initial.weakened[i] <= 0:
                    attack = hits[i] * int(0.75 * attack / hits[i])
                expected += attack
                if not initial.vulnerable[i] and state.vulnerable[i] > 0:
                    progress += min(2.6, 0.095 * state.foes[i]) * min(
                        1, state.vulnerable[i] / 2
                    )
                if not initial.weakened[i] and state.weakened[i] >= 2:
                    progress += 0.55
            damage_taken = max(0.0, expected - state.block)
            progress += 0.56 * sum(old - new for old, new in zip(enemy_hp, state.foes))
            progress += sum(
                4.5 + 0.12 * attack
                for hp, attack in zip(state.foes, incoming)
                if hp <= 0
            )
            scaling = min(4.5, horizon) * (
                0.9 * (state.strength - initial.strength)
                + 0.65 * (state.dexterity - initial.dexterity)
            )
            loss_weight = 1.05 + (0.45 if ctx.hp_ratio < 0.50 else 0.0)
            near_lethal = max(0.0, damage_taken - max(0.0, state.hp - 6.0))
            lethal = (
                65.0 + 2.0 * (damage_taken - state.hp)
                if damage_taken >= state.hp
                else 0.0
            )
            return (
                progress
                + scaling
                + state.utility
                + 1.35 * (state.hp - ctx.hp)
                - loss_weight * damage_taken
                - 1.5 * near_lethal
                - lethal
            )

        baseline = evaluate(initial)
        cache = {}
        moves = []
        rows = []
        for action in actions:
            kind = action["kind"]
            if kind == "play_card":
                moves.append(
                    self._play_move(
                        ctx,
                        action,
                        indices,
                        aoe_targets,
                        cache,
                        horizon,
                        exhaust_bonus,
                    )
                )
            elif kind == "use_potion":
                move = self._potion_move(ctx, action, indices, aoe_targets, risk)
                if move is not None:
                    moves.append(move)
                else:
                    rows.append((action, -40.0, "保留效果尚不明确的药水"))
            elif kind == "end_turn":
                rows.append((action, 0.0, "结束回合，保留消耗品"))
            elif kind == "drop_potion":
                rows.append((action, -70.0, "保留药水槽内的资源"))

        best = {}
        frontier = []
        for move in moves:
            state = self._apply_move(initial, move, player_weak, horizon, ctx.max_hp)
            if state is None:
                rows.append((move.action, -50.0, "当前行动缺少有利后续"))
                continue
            gain = evaluate(state) - baseline
            if move.potion and not any(state.foes):
                gain -= max(0.0, -move.bonus) * 0.7
            elif move.potion:
                gain -= 0.35
            if not any(state.foes):
                reason = "立即结束战斗，避免敌方行动"
            elif any(
                old > 0 and new <= 0 for old, new in zip(initial.foes, state.foes)
            ):
                reason = "优先击杀可触及的敌人，减少后续威胁"
            elif move.potion:
                reason = "使用药水改善危险回合"
            elif risk > 0 and move.block > 0:
                reason = "用格挡吸收本回合的预计伤害"
            elif move.strength or move.vulnerable or move.weak or move.draw:
                reason = "建立力量、减益或抽牌收益"
            else:
                reason = "用当前能量推进伤害和击杀"
            best[move.action["actionId"]] = (move.action, gain, reason)
            if any(state.foes):
                frontier.append((gain, gain, move, state))

        # 只比较公开手牌中的后续动作，抽牌仅计入收益。
        for depth in (2, 3):
            frontier.sort(key=lambda row: (-row[0], row[2].action["actionId"]))
            next_frontier = []
            seen = set()
            for _, first_gain, first, state in frontier[:14]:
                for move in moves:
                    if move.potion:
                        continue
                    follow = self._apply_move(
                        state, move, player_weak, horizon, ctx.max_hp
                    )
                    if follow is None:
                        continue
                    terminal = not any(follow.foes)
                    final_gain = evaluate(follow) - baseline
                    if terminal and first.potion:
                        final_gain -= max(0.0, -first.bonus) * 0.7
                    discount = 0.87 if depth == 2 else 0.77
                    score = (
                        first_gain
                        + discount * (final_gain - first_gain)
                        - 0.14 * (depth - 1)
                    )
                    action_id = first.action["actionId"]
                    if score > best[action_id][1]:
                        reason = (
                            "先用药水创造本回合的优势"
                            if first.potion
                            else (
                                "先铺垫可见手牌的击杀顺序"
                                if terminal
                                else "配合可见手牌兼顾输出和防御"
                            )
                        )
                        best[action_id] = (first.action, score, reason)
                    if not terminal and depth < 3:
                        signature = (action_id, follow)
                        if signature not in seen:
                            seen.add(signature)
                            next_frontier.append((score, first_gain, first, follow))
            frontier = next_frontier
        rows.extend(best.values())
        return _decision(observation, rows)

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        deck = _Deck(ctx.master_deck)
        rows = []
        alternatives = {}
        for action in _actions(observation):
            if action["kind"] == "card_take":
                card = card_for_action(ctx, action) or {}
                score = (
                    deck.draft(card, ctx.act_index <= 1 and ctx.total_floor < 16)
                    if card
                    else -1.0
                )
                rows.append((action, score, "补入能改善当前牌组的卡牌"))
            elif action["kind"] == "card_alternative":
                params = _params(action)
                text = _key(classify_card_alternative(action)) + _key(_text(params))
                effect = parse_effect_text(_text(params))
                benefit = (
                    0.10 * effect.gold_gain
                    + 0.65 * effect.max_hp_gain
                    + 0.25 * effect.heal
                    + 2.0 * effect.upgrade_card
                    + 2.0 * effect.remove_card
                )
                skip = _has(text, "skip", "pass", "跳过", "放弃") or benefit <= 0
                alternatives[action["actionId"]] = skip
                reason = (
                    "跳过低收益卡牌，保持牌组稳定"
                    if benefit <= 0
                    else "领取比当前卡牌更有价值的替代奖励"
                )
                rows.append((action, benefit, reason))
        ranked = _rank(rows)
        if ranked and alternatives.get(ranked[0][0]["actionId"], False):
            if not hasattr(self, "_skipped_card_rewards"):
                self._skipped_card_rewards = set()
            self._skipped_card_rewards.add(self._room(ctx))
        return _decision(observation, ranked)

    def _reward_type(self, action):
        params = _params(action)
        return (
            _key(classify_reward_action(action))
            + _key(params.get("type"))
            + _key(params.get("rewardType"))
        )

    def decide_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = _actions(observation)
        skipped = self._room(ctx) in getattr(self, "_skipped_card_rewards", ())
        has_skip = any(a["kind"] == "reward_skip" for a in actions)
        filled = [p for p in ctx.potions if p and not p.get("empty")]
        has_open_slot = bool(ctx.open_potion_slots)
        rows = []
        replacement = None
        for action in actions:
            if action["kind"] != "reward_take":
                continue
            params = _params(action)
            kind = self._reward_type(action)
            if "card" in kind:
                score = -1_000.0 if skipped else 4.3
                reason = (
                    "该卡牌奖励本层已跳过"
                    if skipped
                    else "查看卡牌奖励，寻找牌组需要的补强"
                )
            elif "relic" in kind:
                score, reason = 11.0, "领取遗物以获得持续收益"
            elif "gold" in kind:
                score = 6.0 + min(3.0, _number(params.get("gold")) / 50)
                reason = "领取金币，为移除和关键补强留预算"
            elif "potion" in kind:
                potion = params.get("potion")
                value = _potion_value(potion if isinstance(potion, dict) else params)
                if has_open_slot:
                    score, reason = 4.6 + value * 0.2, "用空槽储备后续战斗的药水"
                else:
                    score, reason = -5.0, "药水槽已满，先比较替换收益"
                    if filled:
                        replacement = (
                            value if replacement is None else max(replacement, value)
                        )
            else:
                score, reason = 3.0, "领取可用奖励"
            rows.append((action, score, reason))
        for action in actions:
            if action["kind"] == "reward_skip":
                rows.append((action, 0.0, "结束奖励界面，继续前进"))
            elif action["kind"] == "drop_potion":
                potion, _ = _potion_for(ctx, action)
                improvement = (replacement or 0.0) - _potion_value(potion)
                score = improvement - 1.8 if replacement is not None else -12.0
                rows.append((action, score, "腾出药水槽给明显更强的奖励药水"))
        if skipped and not has_skip:
            unskipped = [row for row in rows if row[1] > -1_000.0]
            if unskipped:
                rows = unskipped
        return _decision(observation, rows)

    def decide_map(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        deck = _Deck(ctx.master_deck)
        graph = MapGraph.from_observation(observation)
        potions = sum(bool(p) and not p.get("empty") for p in ctx.potions)
        readiness = (
            3.6 * (ctx.hp_ratio - 0.62)
            + 0.38 * min(3, potions)
            + 0.22 * min(5, deck.frontload)
            + 0.21 * min(3, deck.scaling)
            + 0.2 * min(2, deck.aoe)
            - 0.2 * max(0, ctx.act_index - 1)
        )
        low_hp = max(0.0, 0.70 - ctx.hp_ratio)
        weights = {
            "Monster": 1.05
            + (0.25 if ctx.total_floor < 8 else 0)
            + _burning_blood(ctx) / 40
            - 3.0 * low_hp,
            "Elite": 0.4 + 2.5 * readiness - (1.6 if ctx.hp_ratio < 0.38 else 0),
            "RestSite": 1.05 + 4.0 * low_hp,
            "Shop": min(2.25, max(-0.6, (ctx.gold - 55) / 62)),
            "Treasure": 2.35,
            "Unknown": 0.80 + 1.1 * low_hp,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        rows = []
        for action in _actions(observation):
            if action["kind"] != "map_go":
                continue
            params = _params(action)
            node_type = params.get("type")
            col, row = params.get("col"), params.get("row")
            score = weights.get(node_type, 0.0)
            rest_distance = None
            if isinstance(col, int) and isinstance(row, int):
                score = _number(graph.best_path_score(col, row, weights), score)
                rest_distance = graph.distance_to_next(col, row, "RestSite")
            if node_type == "Elite" and readiness < 0.5:
                score -= 2.0 + 4.0 * low_hp
                if rest_distance is None or rest_distance > 2:
                    score -= 1.25
            if low_hp and rest_distance is not None:
                score += 2.4 * low_hp / (1 + max(0, rest_distance))
            if node_type == "RestSite" and low_hp:
                score += 2.0 * low_hp
            reason = "比较后续路线，兼顾奖励、血量与营地"
            if node_type == "RestSite" and low_hp:
                reason = "优先接近营地，为后续战斗保留血量"
            elif node_type == "Elite" and readiness >= 0.5:
                reason = "血量和战斗资源支持这条精英路线"
            rows.append((action, score, reason))
        return _decision(observation, rows)

    def decide_shop(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        deck = _Deck(ctx.master_deck)
        removal = max((deck.removal(card, f) for card, f in deck.entries), default=0.0)
        screen = (
            "shop",
            self._room(ctx),
            ctx.gold,
            deck.size,
            len(ctx.relics),
            tuple((p or {}).get("id") for p in ctx.potions),
        )
        rows = []
        for action in _actions(observation):
            params = _params(action)
            kind = _key(params.get("entryType") or classify_shop_action(action))
            if action["kind"] == "shop_leave" or kind == "leave":
                rows.append((action, 0.0, "保留金币并离开商店", None))
                continue
            if action["kind"] != "shop_buy":
                continue
            cost = max(0.0, _number(params.get("cost")))
            price = cost / 44.0 + (0.6 if ctx.gold - cost < 35 else 0.0)
            signature = (
                kind,
                _key(params.get("id") or params.get("name") or params.get("title")),
                cost,
            )
            if kind == "cardremoval":
                score, reason = (
                    removal + 1.2 - price,
                    "移除诅咒或低效初始牌，提高抽牌质量",
                )
            elif kind == "card":
                card = card_for_action(ctx, action) or {}
                score = (
                    deck.draft(card, ctx.act_index <= 1 and ctx.total_floor < 16)
                    - price
                    if card
                    else -2.0
                )
                reason = "购买能补足当前牌组短板的卡牌"
            elif kind == "relic":
                effect = parse_effect_text(_text(params))
                score = (
                    3.5
                    + 0.35 * effect.draw
                    + 0.7 * effect.energy_gain
                    + 0.2 * effect.heal
                    - price
                )
                reason = "购买能持续改善战斗表现的遗物"
            elif kind == "potion":
                score = (
                    0.52 * _potion_value(params)
                    - price
                    + (0.5 if ctx.hp_ratio < 0.45 else 0)
                )
                if not ctx.open_potion_slots:
                    score -= 7.0
                reason = "为下一场高风险战斗储备药水"
            else:
                score, reason = -1.5 - price, "比较商店的其他服务"
            if cost > ctx.gold:
                score -= 200.0
            rows.append((action, score, reason, signature))
        return self._screen_choice(observation, screen, rows)

    def decide_rest(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        deck = _Deck(ctx.master_deck)
        upgrade = max((deck.upgrade(card, f) for card, f in deck.entries), default=0.0)
        missing = max(0.0, ctx.max_hp - ctx.hp)
        pressure = 0.0
        if ctx.map_data:
            graph = MapGraph.from_observation(observation)
            current = graph.current_coord
            if isinstance(current, (tuple, list)) and len(current) == 2:
                col, row = current
                for danger in ("Boss", "Elite", "SecondBoss"):
                    distance = graph.distance_to_next(col, row, danger)
                    if distance is not None and 1 <= distance <= 3:
                        pressure = max(pressure, (4 - distance) * 0.045)
        threshold = (
            0.56 + pressure - min(0.075, _burning_blood(ctx) / max(1, ctx.max_hp))
        )
        rows = []
        for action in _actions(observation):
            if action["kind"] != "rest_choose":
                continue
            params = _params(action)
            label = _key(classify_rest_action(action)) + _key(_text(params))
            if _has(label, "smith", "upgrade", "锻造", "升级"):
                score, reason = 2.25 + upgrade, "升级常用牌，改善多场战斗的效率"
            elif _has(label, "heal", "rest", "sleep", "休息", "治疗", "回复"):
                effect = parse_effect_text(_text(params))
                healing = min(missing, effect.heal or 0.30 * ctx.max_hp)
                score = healing / 6.0 + 12.0 * max(0.0, threshold - ctx.hp_ratio)
                reason = "回复血量，为附近的高风险战斗留余量"
            elif _has(label, "remove", "toke", "移除"):
                score = 0.65 + max(
                    (deck.removal(card, f) for card, f in deck.entries), default=0.0
                )
                reason = "移除拖累牌组的卡牌"
            else:
                score, reason = 1.0, "选择当前营地可用的服务"
            rows.append((action, score, reason))
        return _decision(observation, rows)

    def decide_event(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        event = ctx.event_data or {}
        deck = _Deck(ctx.master_deck)
        best_remove = max(
            (deck.removal(card, f) for card, f in deck.entries), default=0.0
        )
        actions = [
            a
            for a in _actions(observation)
            if a["kind"] in ("event_choose", "act_proceed")
        ]
        screen = (
            "event",
            self._room(ctx),
            event.get("id"),
            event.get("title"),
            event.get("description"),
            event.get("finished"),
        )
        rows = []
        for action in actions:
            params = _params(action)
            text = _text(params)
            effect = parse_effect_text(text)
            loss = max(0.0, effect.hp_loss)
            heal = min(max(0, ctx.max_hp - ctx.hp), effect.heal)
            score = (
                heal * (0.19 + 0.22 * (1 - ctx.hp_ratio))
                - loss * (0.24 + 0.58 * (1 - ctx.hp_ratio))
                + 0.52 * effect.max_hp_gain
                - 0.73 * effect.max_hp_loss
                + 0.041 * effect.gold_gain
                - 0.046 * effect.gold_loss
                + 4.6 * effect.obtain_relic
                + 2.3 * effect.upgrade_card
                + max(1.1, best_remove) * effect.remove_card
                + 1.15 * effect.transform_card
                + 0.9 * effect.obtain_card
                + (1.25 if ctx.open_potion_slots else 0.1) * effect.obtain_potion
                - 3.4 * effect.curse_risk
            )
            if loss >= ctx.hp and loss:
                score -= 500.0
            if effect.gold_loss > ctx.gold:
                score -= 100.0
            if _has(text, "fight", "combat", "battle", "战斗", "开战"):
                score -= 0.7 + 4.0 * max(0.0, 0.65 - ctx.hp_ratio)
            if _has(text, "lose all gold", "失去所有金币", "失去全部金币"):
                score -= 0.046 * ctx.gold
            proceed = action["kind"] == "act_proceed" or _has(
                text,
                "leave",
                "continue",
                "proceed",
                "离开",
                "继续",
                "返回",
            )
            if proceed:
                score += 0.25
            signature = (
                (
                    params.get("id"),
                    params.get("index", params.get("choiceIndex")),
                    text,
                )
                if action["kind"] != "act_proceed"
                else None
            )
            reason = "选择稳妥的推进选项" if proceed else "衡量事件收益、掉血与诅咒风险"
            rows.append((action, score, reason, signature))
        return self._screen_choice(observation, screen, rows)

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        ctx = extract_context(observation)
        deck = _Deck(ctx.master_deck)
        prompt = str(scope.get("prompt") or "").casefold()
        label = _key(classify_selection_intent(scope)) + _key(prompt)
        screen = _key(scope.get("screen"))
        upgrade = _has(label, "upgrade", "smith", "升级", "锻造")
        transform = _has(label, "transform", "转换", "变化", "变换", "变形")
        remove = _has(label, "remove", "purge", "移除", "删除", "删去")
        discard = _has(label, "discard", "弃置", "弃掉", "丢弃", "弃牌")
        exhaust = _has(label, "exhaust", "消耗", "烧掉")
        retrieve = _has(
            label, "return", "retrieve", "topdeck", "取回", "放回", "返回", "牌堆顶"
        )
        stash = _has(label, "retain", "保留")
        hand_screen = screen == "nplayerhand"
        risk = max(
            0.0, sum(enemy_incoming_damage(e) for e in ctx.living_enemies) - ctx.block
        )
        pool = (*ctx.hand, *ctx.master_deck, *ctx.discard_pile, *ctx.exhaust_pile)
        by_instance = {}
        by_model = {}
        for card in pool:
            if not isinstance(card, dict):
                continue
            instance = card.get("cardInstanceId")
            if instance is not None:
                by_instance[instance] = card
            model = card.get("id")
            if model is not None:
                by_model.setdefault(model, card)

        def full(candidate):
            instance = candidate.get("cardInstanceId") or candidate.get("handle")
            card = by_instance.get(instance) or by_model.get(candidate.get("id")) or {}
            return dict(card, **candidate)

        scored = []
        for candidate in scope.get("candidates") or ():
            index = candidate.get("index")
            if not isinstance(index, int):
                continue
            card = full(candidate)
            f = parse_card_features(card)
            bundle = candidate.get("cards")
            if screen == "nchooseabundleselectionscreen" and isinstance(
                bundle, (list, tuple)
            ):
                values = [
                    deck.draft(full(item), ctx.act_index <= 1)
                    for item in bundle
                    if isinstance(item, dict)
                ]
                score = (
                    sum(max(-3.0, value) for value in values)
                    if values
                    else deck.draft(card, ctx.act_index <= 1)
                )
            elif upgrade:
                score = deck.upgrade(card, f)
            elif transform or remove:
                score = deck.removal(card, f)
            elif exhaust or discard:
                score = -deck.value(card, f) - 0.6 * min(risk, f.block)
                if hand_screen and _number(f.energy_cost, 1) > ctx.energy:
                    score += 2.0
                if exhaust and f.ethereal:
                    score += 0.5
                if f.is_curse_or_status:
                    score += 3.0
            elif retrieve or stash or screen == "ncombatpilecardselectscreen":
                score = deck.value(card, f) + 0.35 * min(risk, f.block)
                if _number(f.energy_cost, 1) <= ctx.energy:
                    score += 0.7
                if any(f.can_kill(enemy) for enemy in ctx.hittable_enemies):
                    score += 2.5
            else:
                score = deck.draft(card, ctx.act_index <= 1)
                if ctx.in_combat:
                    score = deck.value(card, f) + 0.28 * min(risk, f.block)
            scored.append((score, index))

        scored.sort(key=lambda pair: (-pair[0], pair[1]))
        minimum = max(0, int(_number(scope.get("min"), 1)))
        maximum = max(minimum, int(_number(scope.get("max"), minimum)))
        required = max(minimum, 0 if scope.get("allowEmpty") else 1)
        positive = sum(
            score > (0.9 if discard or exhaust else 0.3) for score, _ in scored
        )
        desired = min(maximum, max(required, positive), len(scored))
        cancel = bool(
            scope.get("cancelable")
            and (
                not scored
                or (
                    scored[0][0] <= 0
                    and (
                        minimum == 0
                        or screen
                        in (
                            "nchooseacardselectionscreen",
                            "nchooseabundleselectionscreen",
                        )
                    )
                )
            )
        )
        if upgrade:
            reason = "优先升级常用牌和能改善伤害或格挡的牌"
        elif transform or remove:
            reason = "优先处理诅咒和低效初始牌"
        elif discard or exhaust:
            reason = "优先处理状态牌和本回合贡献低的牌"
        elif retrieve or stash:
            reason = "优先保留或取回能应对当前局面的牌"
        else:
            reason = "选择能补足当前牌组或战斗需求的选项"
        indices = [index for _, index in scored[:desired]]
        if not scope.get("ordered"):
            indices.sort()
        return make_selection_decision(
            scope,
            indices,
            prefer_cancel=cancel,
            prefer_min=False,
            summary="保留当前资源，跳过低收益选择" if cancel else reason,
        )

    def decide_treasure(self, observation: dict) -> AgentDecision:
        rows = [
            (action, 5.0, "开启宝箱，获取遗物或资源")
            for action in _actions(observation)
            if action["kind"] == "treasure_open"
        ]
        return _decision(observation, rows) if rows else self.decide_other(observation)

    def decide_act(self, observation: dict) -> AgentDecision:
        rows = [
            (action, 5.0, "进入下一阶段")
            for action in _actions(observation)
            if action["kind"] == "act_proceed"
        ]
        return _decision(observation, rows) if rows else self.decide_other(observation)

    def decide_other(self, observation: dict) -> AgentDecision:
        actions = _actions(observation)
        kinds = {action["kind"] for action in actions}
        if kinds & {"reward_take", "reward_skip"}:
            return self.decide_reward(observation)
        if kinds & {"card_take", "card_alternative"}:
            return self.decide_card_reward(observation)
        if kinds & {"shop_buy", "shop_leave"}:
            return self.decide_shop(observation)
        if "event_choose" in kinds:
            return self.decide_event(observation)
        if "rest_choose" in kinds:
            return self.decide_rest(observation)
        if "map_go" in kinds:
            return self.decide_map(observation)
        scores = {
            "treasure_open": (5.0, "开启宝箱"),
            "act_proceed": (4.0, "继续推进"),
            "end_turn": (0.0, "结束当前回合"),
            "drop_potion": (-10.0, "保留药水资源"),
        }
        return _decision(
            observation,
            [(a, *scores.get(a["kind"], (-1.0, "选择当前合法行动"))) for a in actions],
        )


ALGORITHMS = {
    "ironclad_a0_gpt62sol": (
        lambda params: IroncladA0Bot(),
        {
            "display_name": "铁甲A0 · GPT-6.2-Sol",
            "family": "Ironclad-A0",
            "color": "#fb923c",
            "version": "1.0.0",
            "description": "铁甲战士 A0。比较公开手牌的击杀与格挡顺序，按血量和牌组强度规划路线。",
        },
    ),
}
