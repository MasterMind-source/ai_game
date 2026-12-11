"""猎手（SILENT）A0 算法：毒、弃牌与 Shiv 协同，保护血线并稳健规划路线。

模块导出 ``ALGORITHMS``，供 ``sl2_arena`` 注册表在导入时读取。
"""

from __future__ import annotations

import math

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_reward_action,
    classify_selection_intent,
    classify_shop_action,
    enemy_incoming_damage,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #


def _finite(value, default=0.0):
    """把任意输入压成有限浮点数。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float(default)
    if not math.isfinite(number):
        return float(default)
    return number


def _legal_actions(observation):
    """返回带整数 actionId 的合法动作字典列表。"""
    if not isinstance(observation, dict):
        return []
    raw = observation.get("legalActions")
    if not isinstance(raw, list):
        return []
    rows = []
    for row in raw:
        if isinstance(row, dict) and isinstance(row.get("actionId"), int):
            rows.append(row)
    return rows


def _kind(action):
    return str(action.get("kind") or "")


def _params(action):
    params = action.get("params")
    return params if isinstance(params, dict) else {}


def _blob(*sources):
    parts = []
    for source in sources:
        if isinstance(source, dict):
            for key in ("name", "title", "id", "renderedDesc", "description", "prompt"):
                value = source.get(key)
                if isinstance(value, str):
                    parts.append(value)
        elif isinstance(source, str):
            parts.append(source)
    return " ".join(parts).lower()


def _power_amount(rows, needle):
    """在 powers / intent 之类的结构中检索指定关键词的层数。"""
    total = 0.0
    if isinstance(rows, dict):
        for key, value in rows.items():
            if needle in str(key).lower():
                if isinstance(value, dict):
                    total += _finite(value.get("amount"))
                else:
                    total += _finite(value)
    elif isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            label = _blob(row)
            if needle in label:
                amount = row.get("amount")
                if amount is None:
                    amount = row.get("stacks")
                total += _finite(amount)
    return total


def _enemy_power(enemy, needle):
    if not isinstance(enemy, dict):
        return 0.0
    total = 0.0
    for key in ("powers", "powerList", "statuses", "buffs"):
        total += _power_amount(enemy.get(key), needle)
    return total


def _enemy_hp(enemy):
    if not isinstance(enemy, dict):
        return 0.0
    hp = enemy.get("hp")
    if hp is None:
        hp = enemy.get("currentHp")
    return _finite(hp)


# 猎手关键牌的价值微调（按名称子串匹配）。
_SILENT_PRIORITY = {
    "footwork": 6.0,
    "noxious fumes": 7.0,
    "accuracy": 5.0,
    "infinite blades": 5.5,
    "well-laid plans": 5.0,
    "well laid plans": 5.0,
    "tools of the trade": 5.5,
    "after image": 5.5,
    "envenom": 5.0,
    "wraith form": 9.0,
    "catalyst": 6.0,
    "corpse explosion": 6.5,
    "blur": 3.5,
    "backflip": 4.0,
    "die die die": 5.5,
    "adrenaline": 6.0,
    "calculated gamble": 4.0,
    "nightmare": 4.0,
    "burst": 5.0,
    "predator": 3.0,
    "leg sweep": 3.5,
    "dash": 3.0,
    "cloak and dagger": 3.5,
    "blade dance": 3.5,
    "terror": 3.0,
    "bouncing flask": 3.5,
    "crippling cloud": 3.5,
    "deadly poison": 3.0,
    "poisoned stab": 3.0,
    "sucker punch": 2.5,
    "phantasmal killer": 4.0,
    "distraction": 2.0,
    "setup": 2.0,
    "concentrate": 1.5,
    "acrobatics": 2.5,
    "expertise": 2.5,
    "escape plan": 2.5,
    "deflect": 2.0,
}

_UPGRADE_HINTS = ("upgrade", "smith", "升级", "强化")
_REMOVE_HINTS = ("remove", "purge", "移除", "删除")
_EXHAUST_HINTS = ("exhaust", "消耗")
_TRANSFORM_HINTS = ("transform", "变化", "转化")
_DISCARD_HINTS = ("discard", "弃置", "丢弃", "弃")


class SilentA0ClaudeFable52Bot(BaseArenaBot):
    """猎手 A0 机器人：先保血线，再滚毒与 Shiv 的中长期收益。"""

    _skipped_card_rewards = frozenset()
    _shop_attempted = frozenset()
    _event_attempted = frozenset()

    # ------------------------------------------------------------------ #
    # 生命周期
    # ------------------------------------------------------------------ #
    def on_run_start(self, seed: str) -> None:
        try:
            super().on_run_start(seed)
        except Exception:
            pass
        self._seed = str(seed)
        self._skipped_card_rewards = set()
        self._shop_attempted = set()
        self._event_attempted = set()

    def _remember(self, name, key):
        bucket = getattr(self, name, None)
        if not isinstance(bucket, set):
            bucket = set()
            setattr(self, name, bucket)
        bucket.add(key)

    def _recalled(self, name, key):
        bucket = getattr(self, name, None)
        if bucket is None:
            return False
        try:
            return key in bucket
        except TypeError:
            return False

    # ------------------------------------------------------------------ #
    # 统一动作输出：保证三候选、降序、首个即所选
    # ------------------------------------------------------------------ #
    def _emit(self, observation, chosen, scores, summary, thinking=""):
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "没有可执行的合法动作")
        by_id = {}
        for action in actions:
            by_id.setdefault(action["actionId"], action)
        if not isinstance(chosen, dict) or chosen.get("actionId") not in by_id:
            chosen = max(
                by_id.values(),
                key=lambda item: (
                    _finite(scores.get(item["actionId"]), 0.0),
                    -item["actionId"],
                ),
            )
        chosen_id = chosen["actionId"]
        best = max([_finite(scores.get(aid)) for aid in by_id] or [0.0])
        rows = []
        for aid, action in by_id.items():
            value = _finite(scores.get(aid))
            if aid == chosen_id:
                value = best + 10.0
            rows.append((action, float(value)))
        rows.sort(key=lambda pair: (-pair[1], pair[0]["actionId"]))
        take = 3 if len(rows) >= 3 else len(rows)
        scored = [(action, score) for action, score in rows[:take]]
        return choose_action(chosen, summary=summary, thinking=thinking, scored=scored)

    def _safe(self, observation, summary):
        try:
            actions = _legal_actions(observation)
            if actions:
                scores = {action["actionId"]: 1.0 for action in actions}
                return self._emit(observation, actions[0], scores, summary)
        except Exception:
            pass
        return safe_fallback_decision(observation, summary)

    # ------------------------------------------------------------------ #
    # 卡牌估值
    # ------------------------------------------------------------------ #
    def _deck_needs(self, ctx):
        attacks = skills = powers = total = 0
        for card in ctx.master_deck or ():
            if not isinstance(card, dict):
                continue
            total += 1
            kind = str(card.get("type") or card.get("cardType") or "").lower()
            if kind.startswith("attack"):
                attacks += 1
            elif kind.startswith("skill"):
                skills += 1
            elif kind.startswith("power"):
                powers += 1
        return attacks, skills, powers, total

    def _card_value(self, ctx, card):
        if not card:
            return 0.0
        if not isinstance(card, dict):
            try:
                card = {"name": str(card), "renderedDesc": str(card)}
            except Exception:
                return 0.5
        try:
            features = parse_card_features(card)
        except Exception:
            return 1.0
        if features.unplayable or features.is_curse_or_status:
            return -12.0
        value = 0.0
        value += _finite(features.total_damage) * 0.60
        value += _finite(features.block) * 0.55
        value += _finite(features.draw) * 2.2
        value += _finite(features.energy_gain) * 3.0
        value += _finite(features.apply_poison) * 2.6
        value += _finite(features.apply_weak) * 1.9
        value += _finite(features.apply_vulnerable) * 2.1
        value += _finite(features.gain_dexterity) * 4.5
        value += _finite(features.gain_strength) * 3.0
        value += _finite(features.gain_focus) * 1.5
        value += _finite(features.heal) * 0.8
        if features.is_aoe:
            value += 2.5
        cost = _finite(features.energy_cost)
        value -= max(0.0, cost - 1.0) * 0.9
        card_type = str(features.card_type or "").lower()
        if card_type.startswith("power"):
            value += 3.0
        elif card_type.startswith("skill"):
            value += 0.8
        rarity = str(card.get("rarity") or "").lower()
        if "rare" in rarity:
            value += 3.0
        elif "uncommon" in rarity:
            value += 1.5
        name = str(card.get("name") or "").lower()
        for key, bonus in _SILENT_PRIORITY.items():
            if key in name:
                value += bonus * 0.8
                break
        if "strike" in name or "defend" in name:
            value -= 3.0
        if features.is_x_cost:
            value += 1.0
        attacks, _skills, _powers, total = self._deck_needs(ctx)
        if card_type.startswith("attack") and attacks < 5 and total >= 8:
            value += 2.5
        return value

    # ------------------------------------------------------------------ #
    # 选择界面
    # ------------------------------------------------------------------ #
    def decide_selection(self, observation, scope=None):
        if not isinstance(scope, dict):
            scope = (
                observation.get("selectionScope")
                if isinstance(observation, dict)
                else None
            )
        if not isinstance(scope, dict):
            scope = {}
        try:
            return self._selection(observation, scope)
        except Exception:
            try:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=True,
                    prefer_min=True,
                    summary="选择兜底：取消",
                )
            except Exception:
                return safe_fallback_decision(observation, "选择界面兜底")

    def _selection(self, observation, scope):
        ctx = extract_context(observation)
        candidates = scope.get("candidates") or []
        rows = []
        for position, candidate in enumerate(candidates):
            if not isinstance(candidate, dict):
                continue
            index = candidate.get("index")
            if not isinstance(index, int):
                index = position
            rows.append((index, candidate))
        if not rows:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=True,
                prefer_min=True,
                summary="没有候选，取消选择",
            )

        try:
            intent = str(classify_selection_intent(scope) or "").lower()
        except Exception:
            intent = ""
        screen = str(scope.get("screen") or "").lower()
        prompt = str(scope.get("prompt") or "").lower()
        combined = " ".join((intent, screen, prompt))

        discard_mode = any(token in combined for token in _DISCARD_HINTS)
        upgrade_mode = any(token in combined for token in _UPGRADE_HINTS)
        remove_mode = any(token in combined for token in _REMOVE_HINTS)
        exhaust_mode = any(token in combined for token in _EXHAUST_HINTS)
        transform_mode = any(token in combined for token in _TRANSFORM_HINTS)

        scored = []
        for index, candidate in rows:
            candidate_type = str(
                candidate.get("type") or candidate.get("cardType") or ""
            ).lower()
            if candidate_type in ("relic", "potion"):
                base = 3.0 if candidate_type == "relic" else 2.0
                scored.append((index, base))
                continue
            value = self._card_value(ctx, candidate)
            name = str(candidate.get("name") or "").lower()
            upgraded = (
                bool(candidate.get("upgraded")) or _finite(candidate.get("upgrade")) > 0
            )
            is_curse = "curse" in candidate_type or "curse" in name
            is_status = "status" in candidate_type
            is_basic = "strike" in name or "defend" in name

            if discard_mode:
                score = -value
                if is_curse:
                    score += 100.0
                if is_status:
                    score += 60.0
                if is_basic:
                    score += 8.0
            elif upgrade_mode:
                score = value * 0.6
                score += 3.0 if candidate_type.startswith("power") else 0.0
                score += 1.0 if is_basic else 0.0
                score -= 12.0 if upgraded else 0.0
            elif remove_mode:
                score = -value * 0.4
                if is_curse:
                    score += 120.0
                if is_status:
                    score += 60.0
                if is_basic:
                    score += 30.0
            elif exhaust_mode:
                score = -value * 0.5
                if is_curse:
                    score += 110.0
                if is_status:
                    score += 70.0
            elif transform_mode:
                score = -value * 0.4
                if is_curse:
                    score += 100.0
                if is_basic:
                    score += 25.0
            else:
                score = value
                if is_curse:
                    score -= 20.0
                if upgraded:
                    score += 0.5
            scored.append((index, float(score)))

        scored.sort(key=lambda pair: (-pair[1], pair[0]))
        ranked = [index for index, _score in scored]

        min_count = int(_finite(scope.get("min"), 0))
        max_count = int(_finite(scope.get("max"), 0))
        if max_count <= 0:
            max_count = max(min_count, 1)
        allow_empty = bool(scope.get("allowEmpty"))
        cancelable = bool(scope.get("cancelable"))

        count = min(max_count, len(ranked))
        if count < min_count:
            count = min(min_count, len(ranked))
        if count <= 0 and not allow_empty:
            count = min(1, len(ranked))
        selected = ranked[:count]
        if not selected and allow_empty:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=cancelable,
                prefer_min=True,
                summary="没有合意的候选，取消选择",
            )

        prefer_min = (
            bool(discard_mode or exhaust_mode or remove_mode) or count <= min_count
        )
        mode_text = "弃置"
        if upgrade_mode:
            mode_text = "升级"
        elif remove_mode:
            mode_text = "移除"
        elif exhaust_mode:
            mode_text = "消耗"
        elif transform_mode:
            mode_text = "变化"
        summary = f"按{mode_text}目标排序，选择 {count} 个候选"
        return make_selection_decision(
            scope,
            selected,
            prefer_cancel=False,
            prefer_min=prefer_min,
            summary=summary,
            thinking="猎手A0：优先处理诅咒与基础牌，保留成长性卡牌。",
        )

    # ------------------------------------------------------------------ #
    # 战斗
    # ------------------------------------------------------------------ #
    def decide_combat(self, observation):
        try:
            return self._combat(observation)
        except Exception:
            return self._safe(observation, "战斗决策兜底")

    def _combat(self, observation):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "战斗中无可用动作")

        player = (
            observation.get("player")
            if isinstance(observation.get("player"), dict)
            else {}
        )
        hp = _finite(player.get("hp"), _finite(ctx.hp))
        max_hp = _finite(player.get("maxHp"), _finite(ctx.max_hp, 1.0))
        if max_hp <= 0:
            max_hp = 1.0
        block = _finite(player.get("block"), _finite(ctx.block))
        energy = _finite(player.get("energy"), _finite(ctx.energy))
        enemies = list(ctx.living_enemies or ())
        enemy_count = len(enemies)
        try:
            incoming = _finite(total_incoming_damage(enemies))
        except Exception:
            incoming = 0.0
            for enemy in enemies:
                try:
                    incoming += _finite(enemy_incoming_damage(enemy))
                except Exception:
                    continue
        unblocked = max(0.0, incoming - block)
        turn = int(_finite(ctx.turn, 1))
        room = str(ctx.room_type or observation.get("roomType") or "")
        poison_total = 0.0
        for enemy in enemies:
            poison_total += _enemy_power(enemy, "poison")

        scores = {}
        best_play = 0.0
        for action in actions:
            kind = _kind(action)
            aid = action["actionId"]
            if kind == "play_card":
                value = self._score_play(
                    ctx,
                    action,
                    hp,
                    max_hp,
                    unblocked,
                    energy,
                    enemy_count,
                    turn,
                    poison_total,
                )
                scores[aid] = value
                if value > best_play:
                    best_play = value
            elif kind == "use_potion":
                scores[aid] = self._score_potion(
                    ctx, action, hp, max_hp, incoming, room, enemy_count
                )
            elif kind == "drop_potion":
                scores[aid] = 0.05
            elif kind == "end_turn":
                scores[aid] = 0.3
            else:
                scores[aid] = 0.2

        for action in actions:
            if _kind(action) != "end_turn":
                continue
            aid = action["actionId"]
            value = 0.3
            if energy <= 0:
                value = 1.6
            if best_play < 2.0:
                value = 4.0
            if hp <= max_hp * 0.3 and unblocked > 0 and best_play < 1.0:
                value = 0.5
            scores[aid] = value

        chosen = max(
            actions,
            key=lambda act: (_finite(scores.get(act["actionId"])), -act["actionId"]),
        )
        kind = _kind(chosen)
        if kind == "play_card":
            card = card_for_action(ctx, chosen) or {}
            name = str(card.get("name") or "卡牌")
            summary = f"第{turn}回合出牌：{name}"
        elif kind == "use_potion":
            potion = _params(chosen)
            summary = f"第{turn}回合使用药水：{potion.get('name') or '药水'}"
        elif kind == "end_turn":
            summary = f"第{turn}回合结束回合，保留资源"
        else:
            summary = f"第{turn}回合执行：{kind}"
        return self._emit(
            observation,
            chosen,
            scores,
            summary,
            thinking="猎手A0：先看斩杀与承伤，再滚毒/Shiv。",
        )

    def _score_play(
        self,
        ctx,
        action,
        hp,
        max_hp,
        unblocked,
        energy,
        enemy_count,
        turn,
        poison_total,
    ):
        card = card_for_action(ctx, action)
        if not isinstance(card, dict) or not card:
            return 0.2
        try:
            features = parse_card_features(card)
        except Exception:
            return 0.2
        if features.unplayable or features.is_curse_or_status:
            return -40.0

        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        total_damage = _finite(features.total_damage)
        lethal = False
        if total_damage > 0 and isinstance(target, dict):
            try:
                lethal = bool(features.can_kill(target))
            except Exception:
                lethal = False

        score = 0.0
        if lethal:
            score += 52.0 + min(28.0, total_damage)
        else:
            score += total_damage * 0.85
            if features.is_aoe and enemy_count > 1:
                score += total_damage * 0.42 * (enemy_count - 1)

        card_block = _finite(features.block)
        score += card_block * (2.5 if unblocked > 0 else 0.5)
        if unblocked >= max(1.0, hp * 0.5):
            score += card_block * 1.5

        score += _finite(features.apply_poison) * 2.3
        score += _finite(features.apply_weak) * 1.9
        score += _finite(features.apply_vulnerable) * 2.1
        score += _finite(features.draw) * (2.0 if energy > 0 else 0.8)
        score += _finite(features.energy_gain) * 3.0
        score += _finite(features.star_gain) * 0.4
        score += _finite(features.gain_dexterity) * 4.2
        score += _finite(features.gain_strength) * 2.6
        score += _finite(features.gain_focus) * 1.2
        score += _finite(features.heal) * (2.2 if hp <= max_hp * 0.5 else 0.6)

        card_type = str(features.card_type or "").lower()
        if card_type.startswith("power"):
            score += 6.0
            if turn <= 2:
                score += 2.5
        if features.exhausts:
            score -= 0.7
        if features.ethereal:
            score -= 3.0
        if features.is_x_cost:
            score += 1.2

        name = str(card.get("name") or "").lower()
        for key, bonus in _SILENT_PRIORITY.items():
            if key in name:
                score += bonus
                break
        if "catalyst" in name:
            score += 14.0 if poison_total > 0 else -4.0
        if "corpse explosion" in name and enemy_count > 1:
            score += 4.0
        if "backflip" in name and unblocked > 0:
            score += 1.0
        return score

    def _score_potion(self, ctx, action, hp, max_hp, incoming, room, enemy_count):
        params = _params(action)
        text = _blob(params)
        score = 0.3
        if not text:
            return score
        try:
            features = parse_effect_text(text)
        except Exception:
            return score
        damage = _finite(features.damage)
        if damage > 0:
            score += damage * 0.9
            if features.aoe and enemy_count > 1:
                score += damage * 0.4 * (enemy_count - 1)
            if room in ("Boss", "Elite"):
                score += damage * 0.3
        score += _finite(features.block) * 1.4
        score += _finite(features.draw) * 1.1
        score += _finite(features.energy_gain) * 2.0
        score += _finite(features.heal) * 1.2
        score += _finite(features.max_hp_gain) * 4.0
        if incoming >= hp * 0.6:
            score += _finite(features.block) * 1.5 + 1.0
        if hp <= max_hp * 0.3:
            score += 1.5
        if score < 3.0 and room not in ("Boss", "Elite"):
            score = min(score, 0.6)
        return score

    # ------------------------------------------------------------------ #
    # 卡牌奖励
    # ------------------------------------------------------------------ #
    def decide_card_reward(self, observation):
        try:
            return self._card_reward(observation)
        except Exception:
            return self._safe(observation, "卡牌奖励兜底")

    def _card_reward(self, observation):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "卡牌奖励无可用动作")

        scores = {}
        best_action = None
        best_value = -1e9
        for action in actions:
            if _kind(action) != "card_take":
                continue
            card = card_for_action(ctx, action)
            value = self._card_value(ctx, card)
            scores[action["actionId"]] = value
            if value > best_value:
                best_value = value
                best_action = action

        skip_action = None
        for action in actions:
            if _kind(action) != "card_alternative":
                continue
            try:
                alternative = str(classify_card_alternative(action) or "").lower()
            except Exception:
                alternative = ""
            if "skip" in alternative:
                skip_action = action
                scores[action["actionId"]] = -6.0
            else:
                scores[action["actionId"]] = -2.0

        _attacks, _skills, _powers, deck_total = self._deck_needs(ctx)
        if best_action is None:
            chosen = skip_action or actions[0]
        elif skip_action is not None and best_value < 1.5 and deck_total >= 12:
            chosen = skip_action
        else:
            chosen = best_action

        if skip_action is not None and chosen is skip_action:
            self._remember("_skipped_card_rewards", (ctx.act_index, ctx.total_floor))

        if _kind(chosen) == "card_take":
            card = card_for_action(ctx, chosen) or {}
            summary = f"选取卡牌：{card.get('name') or '候选牌'}"
        else:
            summary = "跳过本次卡牌奖励，保持牌组精简"
        return self._emit(
            observation,
            chosen,
            scores,
            summary,
            thinking="猎手A0：优先毒、抽牌与敏捷成长。",
        )

    # ------------------------------------------------------------------ #
    # 常规奖励
    # ------------------------------------------------------------------ #
    def decide_reward(self, observation):
        try:
            return self._reward(observation)
        except Exception:
            return self._safe(observation, "奖励界面兜底")

    def _reward(self, observation):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "奖励界面无可用动作")
        key = (ctx.act_index, ctx.total_floor)
        skipped_card = self._recalled("_skipped_card_rewards", key)
        has_potion_slot = bool(ctx.open_potion_slots)
        deck_total = len(list(ctx.master_deck or ()))

        scores = {}
        for action in actions:
            aid = action["actionId"]
            kind = _kind(action)
            params = _params(action)
            if kind == "reward_take":
                try:
                    reward_kind = str(classify_reward_action(action) or "").lower()
                except Exception:
                    reward_kind = ""
                label = _blob(params)
                if "skip" in reward_kind:
                    scores[aid] = 0.0
                    continue
                if "gold" in label:
                    scores[aid] = 5.0 + _finite(params.get("gold")) * 0.03
                elif "relic" in label:
                    scores[aid] = 9.0
                elif "potion" in label:
                    scores[aid] = 4.0 if has_potion_slot else 0.4
                elif "card" in label:
                    value = 7.0
                    if skipped_card:
                        value = 0.2
                    if deck_total >= 30:
                        value -= 2.0
                    scores[aid] = value
                else:
                    scores[aid] = 3.0
            elif kind == "reward_skip":
                scores[aid] = 0.0
            else:
                scores[aid] = 0.4

        chosen = max(
            actions,
            key=lambda act: (_finite(scores.get(act["actionId"])), -act["actionId"]),
        )
        kind = _kind(chosen)
        if kind == "reward_take":
            summary = f"领取奖励：{_params(chosen).get('type') or '奖励'}"
        elif kind == "reward_skip":
            summary = "跳过剩余奖励，继续前进"
        else:
            summary = f"奖励界面执行：{kind}"
        return self._emit(
            observation,
            chosen,
            scores,
            summary,
            thinking="猎手A0：遗物优先，金币与药水按需。",
        )

    # ------------------------------------------------------------------ #
    # 地图
    # ------------------------------------------------------------------ #
    def decide_map(self, observation):
        try:
            return self._map(observation)
        except Exception:
            return self._safe(observation, "地图决策兜底")

    def _map(self, observation):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "地图无可用动作")
        hp = _finite(ctx.hp)
        max_hp = _finite(ctx.max_hp, 1.0)
        if max_hp <= 0:
            max_hp = 1.0
        hp_ratio = hp / max_hp
        gold = _finite(ctx.gold)
        act_index = int(_finite(ctx.act_index, 0))

        weights = {
            "Monster": 2.0,
            "Elite": 0.6 if hp_ratio < 0.6 else 3.2,
            "RestSite": 3.2 if hp_ratio < 0.55 else 1.8,
            "Shop": 2.4 if gold >= 120 else 0.9,
            "Treasure": 3.0,
            "Unknown": 2.2,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }

        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        scores = {}
        for action in actions:
            aid = action["actionId"]
            if _kind(action) != "map_go":
                scores[aid] = 0.1
                continue
            params = _params(action)
            col = int(_finite(params.get("col"), 0))
            row = int(_finite(params.get("row"), 0))
            node_type = str(params.get("type") or "Unknown")
            value = weights.get(node_type, 1.5)
            if graph is not None:
                try:
                    value += graph.best_path_score(col, row, weights) * 0.6
                except Exception:
                    pass
                try:
                    distance = graph.distance_to_next(col, row, "RestSite")
                    if distance is not None and distance <= 2 and hp_ratio < 0.6:
                        value += 1.0
                except Exception:
                    pass
            if node_type == "Elite" and hp_ratio < 0.5:
                value -= 6.0
            if node_type == "Elite" and act_index == 0 and hp_ratio < 0.85:
                value -= 2.0
            if node_type == "Shop" and gold < 80:
                value -= 1.5
            scores[aid] = value

        chosen = max(
            actions,
            key=lambda act: (_finite(scores.get(act["actionId"])), -act["actionId"]),
        )
        node_type = str(_params(chosen).get("type") or "Unknown")
        summary = f"前往 {node_type} 节点，血线 {int(hp_ratio * 100)}%"
        return self._emit(
            observation,
            chosen,
            scores,
            summary,
            thinking="猎手A0：低血先找休息点，高血围绕精英与商店。",
        )

    # ------------------------------------------------------------------ #
    # 商店
    # ------------------------------------------------------------------ #
    def decide_shop(self, observation):
        try:
            return self._shop(observation)
        except Exception:
            return self._safe(observation, "商店决策兜底")

    def _shop(self, observation):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "商店无可用动作")
        gold = _finite(ctx.gold)
        deck = list(ctx.master_deck or ())
        hp = _finite(ctx.hp)
        max_hp = _finite(ctx.max_hp, 1.0)
        if max_hp <= 0:
            max_hp = 1.0
        hp_ratio = hp / max_hp
        floor = ctx.total_floor

        scores = {}
        leave_action = None
        for action in actions:
            aid = action["actionId"]
            kind = _kind(action)
            params = _params(action)
            if kind == "shop_leave":
                leave_action = action
                scores[aid] = 0.0
                continue
            if kind != "shop_buy":
                scores[aid] = 0.3
                continue
            try:
                entry = str(classify_shop_action(action) or "").lower()
            except Exception:
                entry = str(params.get("entryType") or "").lower()
            if not entry:
                entry = str(params.get("entryType") or "").lower()
            cost = _finite(params.get("cost"))
            handle = str(
                params.get("handle") or action.get("handle") or params.get("id") or ""
            )
            if self._recalled("_shop_attempted", (floor, handle)):
                scores[aid] = -20.0
                continue
            if cost > gold:
                scores[aid] = -10.0
                continue

            if entry == "card":
                card = card_for_action(ctx, action)
                if not isinstance(card, dict):
                    card = params
                value = self._card_value(ctx, card) - max(0.0, cost - 40.0) * 0.05
                scores[aid] = value + 0.5
            elif entry == "relic":
                scores[aid] = 6.5 - cost * 0.012
            elif entry == "potion":
                scores[aid] = 2.2 if ctx.open_potion_slots else -5.0
            elif entry == "card_removal":
                removal = (
                    5.0
                    if any(
                        isinstance(card, dict)
                        and (
                            "strike" in str(card.get("name") or "").lower()
                            or "defend" in str(card.get("name") or "").lower()
                        )
                        for card in deck
                    )
                    else 0.8
                )
                if hp_ratio < 0.4:
                    removal += 0.5
                scores[aid] = removal
            else:
                scores[aid] = 1.0

        buyable = [act for act in actions if _kind(act) == "shop_buy"]
        best_buy = None
        best_value = -1e9
        for action in buyable:
            value = _finite(scores.get(action["actionId"]))
            if value > best_value:
                best_value = value
                best_buy = action

        if best_buy is not None and best_value >= 2.0:
            chosen = best_buy
            self._remember(
                "_shop_attempted",
                (
                    floor,
                    str(
                        _params(chosen).get("handle")
                        or chosen.get("handle")
                        or _params(chosen).get("id")
                        or ""
                    ),
                ),
            )
            summary = f"购买商店物品：{_params(chosen).get('title') or _params(chosen).get('id') or '商品'}"
        elif leave_action is not None:
            chosen = leave_action
            summary = "离开商店，保留金币"
        else:
            chosen = max(
                actions,
                key=lambda act: (
                    _finite(scores.get(act["actionId"])),
                    -act["actionId"],
                ),
            )
            summary = f"商店执行：{_kind(chosen)}"
        return self._emit(
            observation,
            chosen,
            scores,
            summary,
            thinking="猎手A0：优先高价值卡与关键遗物，其余留金币。",
        )

    # ------------------------------------------------------------------ #
    # 休息点
    # ------------------------------------------------------------------ #
    def decide_rest(self, observation):
        try:
            return self._rest(observation)
        except Exception:
            return self._safe(observation, "休息点决策兜底")

    def _rest(self, observation):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "休息点无可用动作")
        hp = _finite(ctx.hp)
        max_hp = _finite(ctx.max_hp, 1.0)
        if max_hp <= 0:
            max_hp = 1.0
        hp_ratio = hp / max_hp

        scores = {}
        for action in actions:
            aid = action["actionId"]
            if _kind(action) != "rest_choose":
                scores[aid] = 0.2
                continue
            try:
                choice = str(classify_rest_action(action) or "").lower()
            except Exception:
                choice = ""
            if not choice:
                choice = _blob(_params(action))
            if "rest" in choice or "heal" in choice or "休息" in choice:
                value = 4.0 + (6.0 if hp_ratio < 0.55 else 0.0)
                if hp_ratio < 0.35:
                    value += 4.0
            elif "smith" in choice or "upgrade" in choice or "升级" in choice:
                value = 5.0 if hp_ratio >= 0.55 else 1.2
            else:
                value = 1.0
            scores[aid] = value

        chosen = max(
            actions,
            key=lambda act: (_finite(scores.get(act["actionId"])), -act["actionId"]),
        )
        label = _blob(_params(chosen)) or _kind(chosen)
        summary = f"休息点选择：{label[:20]}，当前血量 {int(hp_ratio * 100)}%"
        return self._emit(
            observation,
            chosen,
            scores,
            summary,
            thinking="猎手A0：血线不足先休息，否则升级核心牌。",
        )

    # ------------------------------------------------------------------ #
    # 事件
    # ------------------------------------------------------------------ #
    def decide_event(self, observation):
        try:
            return self._event(observation)
        except Exception:
            return self._safe(observation, "事件决策兜底")

    def _event(self, observation):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "事件无可用动作")
        hp = _finite(ctx.hp)
        max_hp = _finite(ctx.max_hp, 1.0)
        if max_hp <= 0:
            max_hp = 1.0
        hp_ratio = hp / max_hp
        floor = ctx.total_floor
        act_index = ctx.act_index

        scores = {}
        for action in actions:
            aid = action["actionId"]
            if _kind(action) != "event_choose":
                scores[aid] = 0.2
                continue
            params = _params(action)
            text = _blob(params)
            value = 1.0
            if text:
                try:
                    features = parse_effect_text(text)
                except Exception:
                    features = None
                if features is not None:
                    value += _finite(features.max_hp_gain) * 7.0
                    value += _finite(features.heal) * (1.4 if hp_ratio < 0.7 else 0.6)
                    value += _finite(features.gold_gain) * 0.06
                    value += _finite(features.obtain_relic) * 9.0
                    value += _finite(features.obtain_potion) * 1.5
                    value += _finite(features.obtain_card) * 1.2
                    value += _finite(features.upgrade_card) * 3.0
                    value += _finite(features.remove_card) * 4.0
                    value += _finite(features.draw) * 0.5
                    value -= _finite(features.hp_loss) * (
                        3.0 if hp_ratio < 0.5 else 1.2
                    )
                    value -= _finite(features.max_hp_loss) * 9.0
                    value -= _finite(features.gold_loss) * 0.05
                    value -= _finite(features.curse_risk) * 6.0
            handle = str(
                params.get("handle") or action.get("handle") or params.get("id") or ""
            )
            if self._recalled("_event_attempted", (act_index, floor, handle)):
                value -= 25.0
            scores[aid] = value

        chosen = max(
            actions,
            key=lambda act: (_finite(scores.get(act["actionId"])), -act["actionId"]),
        )
        params = _params(chosen)
        handle = str(
            params.get("handle") or chosen.get("handle") or params.get("id") or ""
        )
        self._remember("_event_attempted", (act_index, floor, handle))
        label = str(params.get("title") or params.get("name") or _kind(chosen))
        summary = f"事件选择：{label[:20]}"
        return self._emit(
            observation,
            chosen,
            scores,
            summary,
            thinking="猎手A0：偏好最大生命与遗物，规避诅咒。",
        )

    # ------------------------------------------------------------------ #
    # 宝箱 / 章节推进 / 其他
    # ------------------------------------------------------------------ #
    def decide_treasure(self, observation):
        try:
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "宝箱无可用动作")
            scores = {}
            for action in actions:
                scores[action["actionId"]] = (
                    5.0 if _kind(action) == "treasure_open" else 0.2
                )
            chosen = max(
                actions,
                key=lambda act: (
                    _finite(scores.get(act["actionId"])),
                    -act["actionId"],
                ),
            )
            return self._emit(observation, chosen, scores, "开启宝箱，获取遗物")
        except Exception:
            return self._safe(observation, "宝箱决策兜底")

    def decide_act(self, observation):
        try:
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "章节界面无可用动作")
            scores = {}
            for action in actions:
                scores[action["actionId"]] = (
                    5.0 if _kind(action) == "act_proceed" else 0.2
                )
            chosen = max(
                actions,
                key=lambda act: (
                    _finite(scores.get(act["actionId"])),
                    -act["actionId"],
                ),
            )
            return self._emit(observation, chosen, scores, "进入下一章节")
        except Exception:
            return self._safe(observation, "章节决策兜底")

    def decide_other(self, observation):
        try:
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "无可用动作")
            priority = {
                "act_proceed": 5.0,
                "treasure_open": 5.0,
                "map_go": 4.0,
                "reward_take": 4.0,
                "card_take": 3.0,
                "rest_choose": 3.0,
                "event_choose": 3.0,
                "shop_buy": 2.0,
                "play_card": 2.0,
                "end_turn": 1.0,
                "use_potion": 1.5,
                "card_alternative": 0.5,
                "reward_skip": 0.4,
                "shop_leave": 0.3,
                "drop_potion": 0.1,
            }
            scores = {
                action["actionId"]: priority.get(_kind(action), 0.5)
                for action in actions
            }
            chosen = max(
                actions,
                key=lambda act: (
                    _finite(scores.get(act["actionId"])),
                    -act["actionId"],
                ),
            )
            return self._emit(observation, chosen, scores, f"通用决策：{_kind(chosen)}")
        except Exception:
            return self._safe(observation, "通用决策兜底")


ALGORITHMS = {
    "silent_a0_claude_fable_5_2": (
        lambda params: SilentA0ClaudeFable52Bot(),
        {
            "display_name": "猎手A0 · Claude-Fable-5.2",
            "family": "Silent-A0",
            "color": "#e879f9",
            "version": "1.0.0",
            "description": "猎手A0算法：零费弱点压制、毒与Shiv滚动收益，按血线规划路线与升级。",
        },
    ),
}
