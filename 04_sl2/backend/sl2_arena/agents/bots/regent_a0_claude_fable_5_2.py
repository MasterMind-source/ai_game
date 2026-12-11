"""储君（REGENT）A0 算法：星能经济 + 王权之刃成长的稳健型决策机器人。

角色：REGENT（储君）
难度：A0（无额外飞升惩罚）
起始遗物：Divine Right（开局获得星能，需在长线战斗中把星能换成伤害或护甲）

战斗思路：把星能当作第二资源，先算本回合的护甲缺口，再用低费高效率牌填缺口，
剩余的星能优先喂给 Forge / Sovereign Blade 这类会随回合数放大的牌。
非战斗思路：卡组保持轻薄，升级优先于休息（除非血量低于 45%），路线偏好
按血量与金币动态加权，药水只在真正有暴毙风险或收尾时使用。
"""

import math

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
    unblocked_damage,
)

# ---------------------------------------------------------------------------
# 纯函数工具
# ---------------------------------------------------------------------------

_CANON = {
    "monster": "Monster",
    "enemy": "Monster",
    "combat": "Monster",
    "fight": "Monster",
    "elite": "Elite",
    "restsite": "RestSite",
    "rest": "RestSite",
    "campfire": "RestSite",
    "shop": "Shop",
    "store": "Shop",
    "treasure": "Treasure",
    "chest": "Treasure",
    "unknown": "Unknown",
    "event": "Unknown",
    "question": "Unknown",
    "boss": "Boss",
    "secondboss": "SecondBoss",
}

_RARITY_BONUS = {
    "common": 0.0,
    "uncommon": 2.0,
    "rare": 4.5,
    "special": 0.5,
    "basic": -0.5,
}


def _num(value, default=0.0):
    """把任意协议字段安全地转成有限浮点数。"""
    try:
        if isinstance(value, bool):
            return 1.0 if value else 0.0
        out = float(value)
        if math.isfinite(out):
            return out
    except Exception:
        pass
    return float(default)


def _canon_type(value):
    key = (
        str(value or "")
        .strip()
        .lower()
        .replace(" ", "")
        .replace("_", "")
        .replace("-", "")
    )
    if key in _CANON:
        return _CANON[key]
    for alias, canon in _CANON.items():
        if key.startswith(alias):
            return canon
    return str(value or "").strip() or "Unknown"


def _candidate_card(candidate):
    """选择界面候选可能把卡牌数据放在 card / params 子字典里。"""
    if not isinstance(candidate, dict):
        return {}
    for key in ("card", "params", "item"):
        inner = candidate.get(key)
        if isinstance(inner, dict):
            return inner
    return candidate


def _text_of(mapping, keys):
    if not isinstance(mapping, dict):
        return ""
    parts = []
    for key in keys:
        value = mapping.get(key)
        if value:
            parts.append(str(value))
    return " ".join(parts)


def _deck_card_value(card, deck_size=15, profile=None):
    """估算一张牌放进卡组的边际价值，用于选牌 / 商店 / 移除。"""
    if not isinstance(card, dict):
        return 0.0
    try:
        f = parse_card_features(card)
    except Exception:
        return 2.0
    if f.is_curse_or_status:
        return -14.0

    value = 3.5
    value += _num(f.total_damage) * 0.55
    value += _num(f.block) * 0.45
    value += _num(f.heal) * 0.9
    value += _num(f.draw) * 1.6
    value += _num(f.energy_gain) * 3.2
    value += _num(f.star_gain) * 1.5
    value += _num(f.apply_vulnerable) * 2.2
    value += _num(f.apply_weak) * 2.0
    value += _num(f.apply_poison) * 1.6
    value += _num(f.gain_strength) * 3.4
    value += _num(f.gain_dexterity) * 2.8
    value += _num(f.gain_focus) * 3.0
    if f.is_aoe:
        value += 3.0

    rarity = str(card.get("rarity") or "").strip().lower()
    value += _RARITY_BONUS.get(rarity, 0.5)

    cost = _num(f.energy_cost, 1.0)
    if not f.is_x_cost:
        value -= max(0.0, cost - 1.0) * 1.2
    value -= _num(f.star_cost) * 0.9

    if f.exhausts:
        value -= 1.3
    if f.ethereal:
        value -= 1.1
    if f.unplayable:
        value -= 8.0
    if f.upgraded:
        value += 0.8
    if f.innate:
        value += 0.6
    if f.retains:
        value += 1.0

    if profile:
        size = profile.get("size", 15)
        need_attack = profile.get("attacks", 0) < max(4, size // 3)
        need_block = profile.get("skills", 0) < max(4, size // 3)
        ctype = str(f.card_type or "").lower()
        if need_attack and ctype == "attack":
            value += 2.0
        if need_block and ctype == "skill" and _num(f.block) > 0:
            value += 2.0
        if profile.get("star_cards", 0) >= 2 and (
            _num(f.star_gain) > 0 or _num(f.star_cost) > 0
        ):
            value += 1.2

    if deck_size > 22:
        value -= (deck_size - 22) * 0.35
    return value


def _fresh_state(seed=""):
    """构造一份全新的单局状态字典（纯数据，避免额外类定义）。"""
    return {
        "seed": str(seed or ""),
        "floor": -1,
        "skipped": set(),
        "shop": set(),
        "event": set(),
        "cache_key": None,
        "cache": None,
    }


class RegentA0Bot(BaseArenaBot):
    """REGENT / A0 决策机器人。"""

    # ------------------------------------------------------------------
    # 运行期状态
    # ------------------------------------------------------------------
    def _state(self):
        try:
            state = self._regent_state
        except AttributeError:
            state = None
        if not isinstance(state, dict):
            state = _fresh_state()
            self._regent_state = state
        return state

    def on_run_start(self, seed: str) -> None:
        self._regent_state = _fresh_state(seed)

    @staticmethod
    def _floor_key(ctx):
        return (int(_num(ctx.act_index)), int(_num(ctx.total_floor)))

    def _sync_floor(self, ctx):
        self._state()["floor"] = int(_num(ctx.total_floor))

    # ------------------------------------------------------------------
    # 通用输出封装
    # ------------------------------------------------------------------
    @staticmethod
    def _legal(observation):
        out = []
        for action in (observation or {}).get("legalActions") or []:
            if isinstance(action, dict) and isinstance(action.get("actionId"), int):
                out.append(action)
        return out

    @staticmethod
    def _pick(actions, scores):
        best = None
        best_score = -1e18
        for action in actions:
            score = _num(scores.get(action.get("actionId")), -1e18)
            if score > best_score:
                best_score = score
                best = action
        return best

    def _finalize(self, actions, scores, best, summary, thinking=""):
        """按分数降序给出至多三个互不相同的候选，被选动作固定排在第一。"""
        best_id = best.get("actionId")
        ranked = sorted(
            actions,
            key=lambda a: (
                -_num(scores.get(a.get("actionId")), -1e9),
                int(a.get("actionId") or 0),
            ),
        )
        ordered = [best] + [a for a in ranked if a.get("actionId") != best_id]

        pairs = []
        seen = set()
        for action in ordered:
            aid = action.get("actionId")
            if aid in seen:
                continue
            seen.add(aid)
            pairs.append((action, _num(scores.get(aid), 0.0)))
            if len(pairs) >= 3:
                break

        if not pairs:
            return safe_fallback_decision(
                {"legalActions": list(actions)}, "无候选可评估"
            )
        while len(pairs) < 3:
            pairs.append((pairs[0][0], pairs[0][1] - float(len(pairs))))
        return choose_action(best, summary=summary, thinking=thinking, scored=pairs)

    # ------------------------------------------------------------------
    # 卡组画像
    # ------------------------------------------------------------------
    def _deck_profile(self, ctx):
        deck = [c for c in (ctx.master_deck or []) if isinstance(c, dict)]
        state = self._state()
        key = (int(_num(ctx.total_floor)), len(deck), int(_num(ctx.act_index)))
        cached = state.get("cache")
        if state.get("cache_key") == key and isinstance(cached, dict):
            return cached

        attacks = skills = powers = bad = star_cards = 0
        for card in deck:
            try:
                f = parse_card_features(card)
            except Exception:
                f = None
            ctype = str(card.get("type") or card.get("cardType") or "").strip().lower()
            if f is not None:
                ctype = str(f.card_type or ctype).strip().lower()
                if f.is_curse_or_status:
                    bad += 1
                if _num(f.star_gain) > 0 or _num(f.star_cost) > 0:
                    star_cards += 1
            elif "curse" in ctype or "status" in ctype:
                bad += 1
            if ctype == "attack":
                attacks += 1
            elif ctype == "skill":
                skills += 1
            elif ctype == "power":
                powers += 1

        profile = {
            "size": len(deck),
            "attacks": attacks,
            "skills": skills,
            "powers": powers,
            "bad": bad,
            "star_cards": star_cards,
            "star_scaling": star_cards >= 2,
        }
        state["cache_key"] = key
        state["cache"] = profile
        return profile

    @staticmethod
    def _player_power(ctx, needles):
        try:
            powers = (((ctx.observation or {}).get("player") or {}).get("powers")) or []
        except Exception:
            return 0.0
        total = 0.0
        for power in powers:
            if not isinstance(power, dict):
                continue
            label = str(power.get("id") or power.get("name") or "").upper()
            for needle in needles:
                if needle.upper() in label:
                    amount = power.get("amount")
                    if amount is None:
                        amount = power.get("stacks")
                    total += _num(amount)
                    break
        return total

    # ------------------------------------------------------------------
    # 战斗
    # ------------------------------------------------------------------
    def decide_combat(self, observation):
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "战斗中无合法行动")
            self._sync_floor(ctx)

            enemies = list(ctx.living_enemies or [])
            try:
                incoming = int(total_incoming_damage(enemies))
            except Exception:
                incoming = 0

            player = (observation or {}).get("player") or {}
            try:
                leak = int(unblocked_damage(player, enemies))
            except Exception:
                leak = max(0, incoming - int(_num(ctx.block)))
            leak = min(leak, max(0, incoming - int(_num(ctx.block))))

            hp = max(1, int(_num(ctx.hp)))
            lethal_risk = leak > 0 and leak >= hp
            need_block = leak > 0 and (lethal_risk or leak * 2 >= hp)

            profile = self._deck_profile(ctx)
            turn = max(1, int(_num(ctx.turn, 1)))

            scores = {}
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind == "play_card":
                    score = self._score_play(
                        ctx,
                        action,
                        incoming,
                        leak,
                        need_block,
                        profile,
                        turn,
                        lethal_risk,
                    )
                elif kind == "use_potion":
                    score = self._score_potion(
                        ctx, action, incoming, need_block, lethal_risk
                    )
                elif kind == "end_turn":
                    score = 0.25 if enemies else 60.0
                    if lethal_risk:
                        score -= 5.0
                elif kind == "drop_potion":
                    score = -100.0
                else:
                    score = -6.0
                if not math.isfinite(_num(score, -50.0)):
                    score = -50.0
                scores[action.get("actionId")] = float(score)

            best = self._pick(actions, scores)
            if best is None:
                return safe_fallback_decision(observation, "无法评估战斗行动")
            summary = self._combat_summary(ctx, best, incoming, leak, turn, lethal_risk)
            return self._finalize(actions, scores, best, summary)
        except Exception:
            return safe_fallback_decision(observation, "战斗决策异常，安全兜底")

    def _score_play(
        self, ctx, action, incoming, leak, need_block, profile, turn, lethal_risk
    ):
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = None
        if not isinstance(card, dict):
            return -5.0
        try:
            f = parse_card_features(card)
        except Exception:
            return -5.0
        if f.unplayable or f.is_curse_or_status:
            return -45.0

        strength = self._player_power(ctx, ("STRENGTH", "力量"))
        dexterity = self._player_power(ctx, ("DEXTERITY", "敏捷"))

        hits = max(1, int(_num(f.hits, 1)))
        raw_damage = _num(f.total_damage)
        damage = raw_damage + strength * hits if raw_damage > 0 else 0.0
        block = _num(f.block) + (dexterity if _num(f.block) > 0 else 0.0)

        score = 0.0
        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        living = list(ctx.living_enemies or [])

        if damage > 0:
            if f.is_aoe:
                dealt = 0.0
                for enemy in living:
                    dealt += min(damage, max(0.0, float(effective_hp(enemy))))
                score += dealt * 1.05
                if len(living) >= 2:
                    score += 2.0
            elif isinstance(target, dict):
                hp_left = max(0.0, float(effective_hp(target)))
                score += min(damage, hp_left) * 1.15
                if hp_left <= damage:
                    score += 45.0
                    if hp_left <= damage * 0.5:
                        score += 10.0
                else:
                    score -= max(0.0, damage - hp_left) * 0.15
            else:
                score += damage * 0.9

        if block > 0:
            gap = max(0.0, incoming - _num(ctx.block))
            score += min(block, gap) * 1.25
            score += max(0.0, block - gap) * 0.18
            if need_block and block >= leak:
                score += 14.0

        if _num(f.heal) > 0:
            missing = max(0.0, _num(ctx.max_hp) - _num(ctx.hp))
            score += min(_num(f.heal), missing) * 2.2
            if missing <= 0:
                score += 4.0

        score += _num(f.draw) * 3.2
        score += _num(f.energy_gain) * 5.0

        stars = _num(f.star_gain)
        if stars > 0:
            score += stars * (2.4 if profile.get("star_scaling") else 1.4)

        scale = 1.0 + min(0.6, 0.08 * max(0, turn - 1))
        score += _num(f.apply_vulnerable) * (3.4 if damage > 0 else 2.6)
        score += _num(f.apply_weak) * 3.0
        score += _num(f.apply_poison) * 2.6
        score += _num(f.gain_strength) * 5.5 * scale
        score += _num(f.gain_dexterity) * 4.5 * scale
        score += _num(f.gain_focus) * 5.0 * scale

        cost = _num(f.energy_cost, 1.0)
        if not f.is_x_cost:
            score -= cost * 0.9
            if cost > _num(ctx.energy):
                score -= 40.0
        score -= _num(f.star_cost) * 1.6
        if _num(f.star_cost) > 0 and _num(ctx.stars) <= _num(f.star_cost):
            score -= 3.0

        if f.exhausts:
            score -= 1.4
        if need_block and block <= 0 and damage > 0:
            score *= 0.75
        if lethal_risk and block <= 0:
            score -= 6.0
        return score

    def _score_potion(self, ctx, action, incoming, need_block, lethal_risk):
        params = action.get("params") or {}
        text = _text_of(params, ("renderedDesc", "description", "name", "title", "id"))
        try:
            effect = parse_effect_text(text)
        except Exception:
            effect = None
        score = 2.0
        if effect is not None:
            score += _num(effect.damage) * 0.9
            if incoming > 0:
                score += min(_num(effect.block), incoming) * 1.3
            score += _num(effect.heal) * 1.8
            score += _num(effect.draw) * 2.0
            score += _num(effect.energy_gain) * 2.4
            score += _num(effect.aoe) * 4.0
            score -= _num(effect.curse_risk) * 8.0
            if need_block and _num(effect.block) > 0:
                score += 14.0
            if lethal_risk and (_num(effect.block) > 0 or _num(effect.heal) > 0):
                score += 20.0
        if not need_block and _num(ctx.hp_ratio, 1.0) > 0.5 and not lethal_risk:
            score -= 14.0
        return score - 1.5

    def _combat_summary(self, ctx, action, incoming, leak, turn, lethal_risk):
        kind = str(action.get("kind") or "")
        if kind == "play_card":
            try:
                card = card_for_action(ctx, action) or {}
            except Exception:
                card = {}
            name = str(card.get("name") or card.get("id") or "卡牌")
            try:
                f = parse_card_features(card)
            except Exception:
                f = None
            bits = []
            if f is not None:
                if _num(f.total_damage) > 0:
                    bits.append("输出%d" % int(_num(f.total_damage)))
                if _num(f.block) > 0:
                    bits.append("格挡%d" % int(_num(f.block)))
                if _num(f.star_gain) > 0:
                    bits.append("星能+%d" % int(_num(f.star_gain)))
                if _num(f.star_cost) > 0:
                    bits.append("星能-%d" % int(_num(f.star_cost)))
            detail = "、".join(bits) if bits else "运转"
            risk = "，有暴毙风险" if lethal_risk else ""
            return "第%d回合 使用%s（%s），预计承伤%d、护甲外漏%d%s" % (
                turn,
                name,
                detail,
                incoming,
                leak,
                risk,
            )
        if kind == "use_potion":
            return "第%d回合 用药剂抢节奏，预计承伤%d、护甲外漏%d" % (
                turn,
                incoming,
                leak,
            )
        if kind == "end_turn":
            return "第%d回合 结束回合，预计承伤%d（护甲外漏%d）" % (
                turn,
                incoming,
                leak,
            )
        return "第%d回合 选择%s" % (turn, kind or "其他动作")

    # ------------------------------------------------------------------
    # 卡牌奖励
    # ------------------------------------------------------------------
    def decide_card_reward(self, observation):
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "选牌界面无合法行动")
            self._sync_floor(ctx)

            state = self._state()
            key = self._floor_key(ctx)
            already_skipped = key in state["skipped"]
            profile = self._deck_profile(ctx)
            deck_size = profile["size"]

            takes = {}
            for action in actions:
                if str(action.get("kind") or "") == "card_take":
                    try:
                        card = card_for_action(ctx, action)
                    except Exception:
                        card = None
                    if not isinstance(card, dict):
                        card = action.get("params") or {}
                    takes[action.get("actionId")] = _deck_card_value(
                        card, deck_size, profile
                    )

            best_take = max(takes.values()) if takes else -999.0
            skip_base = 0.0
            if deck_size >= 20:
                skip_base += 4.0
            if profile["bad"] >= 1:
                skip_base += 1.5
            if best_take < 9.0:
                skip_base += 9.0 - best_take

            scores = {}
            for action in actions:
                aid = action.get("actionId")
                kind = str(action.get("kind") or "")
                if kind == "card_take":
                    value = takes.get(aid)
                    scores[aid] = float((best_take if value is None else value) + 1.0)
                elif kind == "card_alternative":
                    try:
                        alt = str(classify_card_alternative(action) or "").lower()
                    except Exception:
                        alt = ""
                    is_skip = "skip" in alt or "leave" in alt or "cancel" in alt
                    if is_skip:
                        scores[aid] = -400.0 if already_skipped else float(skip_base)
                    else:
                        scores[aid] = float(skip_base - 6.0)
                elif kind == "reward_skip":
                    scores[aid] = 400.0 if already_skipped else float(skip_base - 1.0)
                else:
                    scores[aid] = -12.0

            # 已跳过过的卡牌奖励：不要再打开同一张 CardReward
            if already_skipped and not any(v >= 400.0 for v in scores.values()):
                for aid, value in takes.items():
                    scores[aid] = 400.0 + value

            best = self._pick(actions, scores)
            if best is None:
                return safe_fallback_decision(observation, "无法评估选牌")

            best_kind = str(best.get("kind") or "")
            if best_kind == "card_alternative":
                try:
                    alt = str(classify_card_alternative(best) or "").lower()
                except Exception:
                    alt = ""
                if (
                    "skip" in alt or "leave" in alt or "cancel" in alt
                ) and not already_skipped:
                    state["skipped"].add(key)
            elif best_kind == "reward_skip":
                state["skipped"].add(key)

            name = "跳过"
            if best_kind == "card_take":
                card = card_for_action(ctx, best) or {}
                name = str(card.get("name") or card.get("id") or "卡牌")
            summary = "选牌：%s（卡组%d张，最优候选价值%.1f）" % (
                name,
                deck_size,
                best_take,
            )
            return self._finalize(actions, scores, best, summary)
        except Exception:
            return safe_fallback_decision(observation, "选牌决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 通用奖励
    # ------------------------------------------------------------------
    def decide_reward(self, observation):
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "奖励界面无合法行动")
            self._sync_floor(ctx)

            state = self._state()
            already_skipped = self._floor_key(ctx) in state["skipped"]
            slots = len(ctx.open_potion_slots or ())
            scores = {}

            for action in actions:
                aid = action.get("actionId")
                kind = str(action.get("kind") or "")
                params = action.get("params") or {}
                if kind == "reward_take":
                    rtype = str(params.get("type") or "").lower()
                    if "card" in rtype:
                        score = -300.0 if already_skipped else 34.0
                    elif "relic" in rtype:
                        score = 62.0
                    elif "gold" in rtype:
                        score = 42.0 + _num(params.get("gold")) * 0.05
                    elif "potion" in rtype:
                        score = 24.0 if slots > 0 else -28.0
                    elif "key" in rtype:
                        score = 76.0
                    else:
                        score = 14.0
                elif kind == "reward_skip":
                    score = 15.0 if already_skipped else 2.0
                else:
                    score = -10.0
                scores[aid] = float(score)

            best = self._pick(actions, scores)
            if best is None:
                return safe_fallback_decision(observation, "无法评估奖励")
            params = best.get("params") or {}
            summary = "领取奖励：%s（金币%d，空药水槽%d）" % (
                str(params.get("type") or best.get("kind") or "奖励"),
                int(_num(ctx.gold)),
                slots,
            )
            return self._finalize(actions, scores, best, summary)
        except Exception:
            return safe_fallback_decision(observation, "奖励决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 地图
    # ------------------------------------------------------------------
    def _map_weights(self, ctx, profile):
        hp = _num(ctx.hp_ratio, 1.0)
        weights = {
            "Monster": 1.0,
            "Elite": 1.4,
            "RestSite": 1.1,
            "Shop": 0.9,
            "Treasure": 1.5,
            "Unknown": 1.0,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        if hp < 0.35:
            weights.update(
                {
                    "Elite": 0.05,
                    "Monster": 0.6,
                    "RestSite": 3.0,
                    "Shop": 1.4,
                    "Unknown": 0.6,
                }
            )
        elif hp < 0.6:
            weights.update({"Elite": 0.6, "RestSite": 2.0, "Shop": 1.2})
        elif hp > 0.85:
            weights.update({"Elite": 2.6, "RestSite": 0.7})

        if _num(ctx.gold) >= 200:
            weights["Shop"] = max(weights["Shop"], 1.8)
        if profile.get("size", 15) < 13:
            weights["Monster"] = max(weights["Monster"], 1.3)
            if hp > 0.7:
                weights["Elite"] = max(weights["Elite"], 1.6)
        if profile.get("bad", 0) >= 2:
            weights["Shop"] = max(weights["Shop"], 2.0)
        return weights

    def decide_map(self, observation):
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "地图无合法路径")
            self._sync_floor(ctx)

            profile = self._deck_profile(ctx)
            weights = self._map_weights(ctx, profile)
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None

            scores = {}
            for action in actions:
                aid = action.get("actionId")
                params = action.get("params") or {}
                node_type = _canon_type(params.get("type"))
                score = _num(weights.get(node_type, 0.8)) * 1.6
                if node_type in ("Boss", "SecondBoss"):
                    score = 1.2
                elif node_type == "Treasure":
                    score += 0.5

                col = params.get("col")
                row = params.get("row")
                if graph is not None and isinstance(col, int) and isinstance(row, int):
                    try:
                        score += _num(graph.best_path_score(col, row, weights))
                    except Exception:
                        pass
                    try:
                        counts = graph.reachable_type_counts(col, row) or {}
                        score += _num(counts.get("RestSite")) * 0.15
                        score += _num(counts.get("Elite")) * 0.05
                    except Exception:
                        pass
                    score -= _num(row) * 0.01

                if node_type == "RestSite" and _num(ctx.hp_ratio, 1.0) < 0.45:
                    score += 2.0
                if node_type == "Elite" and _num(ctx.hp_ratio, 1.0) < 0.4:
                    score -= 3.0
                scores[aid] = float(score)

            best = self._pick(actions, scores)
            if best is None:
                return safe_fallback_decision(observation, "无法评估路径")
            node_type = _canon_type((best.get("params") or {}).get("type"))
            summary = "走%s路线（血量%d/%d，金币%d）" % (
                node_type,
                int(_num(ctx.hp)),
                int(_num(ctx.max_hp)),
                int(_num(ctx.gold)),
            )
            return self._finalize(actions, scores, best, summary)
        except Exception:
            return safe_fallback_decision(observation, "地图决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 商店
    # ------------------------------------------------------------------
    def decide_shop(self, observation):
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "商店无合法行动")
            self._sync_floor(ctx)

            state = self._state()
            profile = self._deck_profile(ctx)
            floor = int(_num(ctx.total_floor))
            gold = _num(ctx.gold)
            slots = len(ctx.open_potion_slots or ())

            scores = {}
            for action in actions:
                aid = action.get("actionId")
                params = action.get("params") or {}
                try:
                    cls = str(classify_shop_action(action) or "").lower()
                except Exception:
                    cls = ""
                if str(action.get("kind") or "") == "shop_leave" or cls == "leave":
                    scores[aid] = 0.4
                    continue

                entry = str(params.get("entryType") or "").lower()
                cost = _num(params.get("cost"))

                if entry == "card":
                    try:
                        card = card_for_action(ctx, action)
                    except Exception:
                        card = None
                    if not isinstance(card, dict):
                        card = params
                    score = (
                        _deck_card_value(card, profile["size"], profile) * 1.15 - 6.0
                    )
                elif entry == "relic":
                    score = 15.0
                elif entry == "potion":
                    score = 4.0 if slots > 0 else -40.0
                elif entry in ("card_removal", "removal"):
                    if profile["size"] > 12:
                        score = 9.0 + min(6.0, profile["bad"] * 3.0)
                    else:
                        score = 3.0
                else:
                    score = 1.0

                score -= cost * 0.045
                if cost > gold:
                    score -= 500.0
                handle = str(action.get("handle") or aid)
                if (floor, handle) in state["shop"]:
                    score -= 500.0
                scores[aid] = float(score)

            best = self._pick(actions, scores)
            if best is None:
                return safe_fallback_decision(observation, "无法评估商店")
            if str(best.get("kind") or "") != "shop_leave":
                try:
                    cls = str(classify_shop_action(best) or "").lower()
                except Exception:
                    cls = ""
                if cls != "leave":
                    state["shop"].add(
                        (floor, str(best.get("handle") or best.get("actionId")))
                    )

            params = best.get("params") or {}
            summary = "商店：%s（%s，花费%d，余%d）" % (
                str(
                    params.get("title")
                    or params.get("name")
                    or params.get("entryType")
                    or "离开"
                ),
                str(best.get("kind") or ""),
                int(_num(params.get("cost"))),
                int(gold),
            )
            return self._finalize(actions, scores, best, summary)
        except Exception:
            return safe_fallback_decision(observation, "商店决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 营火
    # ------------------------------------------------------------------
    @staticmethod
    def _upgradable_count(ctx):
        count = 0
        for card in ctx.master_deck or []:
            if not isinstance(card, dict):
                continue
            upgrade = card.get("upgrade")
            upgraded = bool(card.get("upgraded")) or _num(upgrade) > 0
            if not upgraded:
                count += 1
        return count

    def decide_rest(self, observation):
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "营火无合法行动")
            self._sync_floor(ctx)

            hp_ratio = _num(ctx.hp_ratio, 1.0)
            missing = max(0.0, _num(ctx.max_hp) - _num(ctx.hp))
            upgradable = self._upgradable_count(ctx)
            scores = {}

            for action in actions:
                aid = action.get("actionId")
                try:
                    cls = str(classify_rest_action(action) or "").lower()
                except Exception:
                    cls = ""
                prompt = str((action.get("params") or {}).get("title") or "").lower()
                label = cls + " " + prompt

                if any(k in label for k in ("rest", "sleep", "heal", "休息", "回复")):
                    score = 8.0 + missing * 0.18
                    if hp_ratio > 0.8:
                        score -= 14.0
                    if hp_ratio < 0.5:
                        score += 6.0
                elif any(k in label for k in ("smith", "upgrade", "锻造", "升级")):
                    score = 9.0
                    if hp_ratio < 0.45:
                        score -= 9.0
                    if upgradable <= 0:
                        score -= 40.0
                    score += min(4.0, upgradable * 0.8)
                elif any(
                    k in label for k in ("dig", "toke", "lift", "recall", "挖", "祈")
                ):
                    score = 6.0
                    if hp_ratio < 0.4:
                        score -= 4.0
                else:
                    score = 2.0
                scores[aid] = float(score)

            best = self._pick(actions, scores)
            if best is None:
                return safe_fallback_decision(observation, "无法评估营火")
            summary = "营火决策（血量%d/%d，可升级%d张）" % (
                int(_num(ctx.hp)),
                int(_num(ctx.max_hp)),
                upgradable,
            )
            return self._finalize(actions, scores, best, summary)
        except Exception:
            return safe_fallback_decision(observation, "营火决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 事件
    # ------------------------------------------------------------------
    def decide_event(self, observation):
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "事件无合法行动")
            self._sync_floor(ctx)

            state = self._state()
            floor = int(_num(ctx.total_floor))
            hp_ratio = _num(ctx.hp_ratio, 1.0)
            scores = {}

            for action in actions:
                aid = action.get("actionId")
                params = action.get("params") or {}
                text = _text_of(
                    params,
                    ("title", "description", "renderedDesc", "text", "name", "id"),
                )
                try:
                    effect = parse_effect_text(text)
                except Exception:
                    effect = None

                score = 5.0
                if effect is not None:
                    score += _num(effect.max_hp_gain) * 4.0
                    score -= _num(effect.max_hp_loss) * 5.0
                    score -= _num(effect.hp_loss) * (2.5 if hp_ratio > 0.45 else 5.0)
                    score += _num(effect.gold_gain) * 0.06
                    score -= _num(effect.gold_loss) * 0.06
                    score += _num(effect.obtain_relic) * 12.0
                    score += _num(effect.obtain_card) * 3.0
                    score += _num(effect.obtain_potion) * 2.0
                    score += _num(effect.upgrade_card) * 3.2
                    score += _num(effect.remove_card) * 3.6
                    score -= _num(effect.curse_risk) * 10.0
                    score += _num(effect.heal) * 0.6

                if hp_ratio < 0.3:
                    score -= 2.0
                if (floor, str(action.get("handle") or aid)) in state["event"]:
                    score -= 800.0
                scores[aid] = float(score)

            best = self._pick(actions, scores)
            if best is None:
                return safe_fallback_decision(observation, "无法评估事件选项")
            state["event"].add((floor, str(best.get("handle") or best.get("actionId"))))
            params = best.get("params") or {}
            summary = "事件选择：%s（血量%d/%d）" % (
                str(params.get("title") or params.get("name") or "选项"),
                int(_num(ctx.hp)),
                int(_num(ctx.max_hp)),
            )
            return self._finalize(actions, scores, best, summary)
        except Exception:
            return safe_fallback_decision(observation, "事件决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 宝箱 / 幕间
    # ------------------------------------------------------------------
    def decide_treasure(self, observation):
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "宝箱无合法行动")
            scores = {}
            for action in actions:
                kind = str(action.get("kind") or "")
                scores[action.get("actionId")] = (
                    12.0 if kind == "treasure_open" else 0.0
                )
            best = self._pick(actions, scores)
            if best is None:
                return safe_fallback_decision(observation, "无法评估宝箱")
            return self._finalize(actions, scores, best, "开启宝箱，获取遗物")
        except Exception:
            return safe_fallback_decision(observation, "宝箱决策异常，安全兜底")

    def decide_act(self, observation):
        try:
            ctx = extract_context(observation)
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "幕间无合法行动")
            scores = {}
            for action in actions:
                kind = str(action.get("kind") or "")
                scores[action.get("actionId")] = 12.0 if kind == "act_proceed" else 0.0
            best = self._pick(actions, scores)
            if best is None:
                return safe_fallback_decision(observation, "无法评估幕间")
            summary = "进入第%d幕（血量%d/%d）" % (
                int(_num(ctx.act_index)) + 1,
                int(_num(ctx.hp)),
                int(_num(ctx.max_hp)),
            )
            return self._finalize(actions, scores, best, summary)
        except Exception:
            return safe_fallback_decision(observation, "幕间决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 选择界面
    # ------------------------------------------------------------------
    def decide_selection(self, observation, scope):
        try:
            if not isinstance(scope, dict) or not scope:
                scope = (observation or {}).get("selectionScope") or {}
            candidates = [
                c
                for c in (scope.get("candidates") or [])
                if isinstance(c, dict) and isinstance(c.get("index"), int)
            ]
            if not candidates:
                return safe_fallback_decision(observation, "选择界面无候选项")

            ctx = extract_context(observation)
            self._sync_floor(ctx)
            deck_size = len(ctx.master_deck or [])

            promo = str(scope.get("prompt") or "")
            try:
                intent = str(classify_selection_intent(scope) or "")
            except Exception:
                intent = ""
            blob = (promo + " " + intent).lower()

            min_n = int(_num(scope.get("min"), 0))
            max_n = int(_num(scope.get("max"), len(candidates)))
            if max_n <= 0:
                max_n = len(candidates)
            allow_empty = bool(scope.get("allowEmpty"))
            cancelable = bool(scope.get("cancelable"))

            downgrade_intent = any(
                k in blob
                for k in (
                    "discard",
                    "弃置",
                    "丢弃",
                    "exhaust",
                    "消耗",
                    "remove",
                    "移除",
                    "delete",
                    "transform",
                    "变化",
                    "转变",
                    "献祭",
                    "sacrifice",
                )
            )
            upgrade_intent = any(k in blob for k in ("upgrade", "升级", "强化"))

            scored = []
            for candidate in candidates:
                card = _candidate_card(candidate)
                try:
                    value = _deck_card_value(card, deck_size)
                except Exception:
                    value = 4.0
                if upgrade_intent:
                    try:
                        feat = parse_card_features(card)
                        if feat.upgraded:
                            value -= 40.0
                    except Exception:
                        pass
                scored.append((value, candidate.get("index")))

            if downgrade_intent:
                ranked = [idx for _, idx in sorted(scored, key=lambda t: (t[0], t[1]))]
            else:
                ranked = [idx for _, idx in sorted(scored, key=lambda t: (-t[0], t[1]))]

            ranked = ranked[:max_n] if max_n < len(ranked) else ranked
            prefer_min = not (upgrade_intent or (min_n <= 0 and not downgrade_intent))
            prefer_cancel = bool(
                allow_empty and cancelable and min_n <= 0 and not ranked
            )

            summary = "选择%d张（共%d个候选，意图：%s）" % (
                max(min_n, 1) if ranked else 0,
                len(candidates),
                intent or "常规",
            )
            return make_selection_decision(
                scope,
                ranked,
                prefer_cancel=prefer_cancel,
                prefer_min=prefer_min,
                summary=summary,
                thinking="按卡组边际价值排序",
            )
        except Exception:
            return safe_fallback_decision(observation, "选择决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 其他
    # ------------------------------------------------------------------
    def decide_other(self, observation):
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "无可执行行动")
            priority = {
                "act_proceed": 12.0,
                "treasure_open": 12.0,
                "card_take": 10.0,
                "reward_take": 10.0,
                "rest_choose": 8.0,
                "event_choose": 8.0,
                "map_go": 6.0,
                "use_potion": 2.0,
                "shop_leave": 1.0,
                "reward_skip": 0.0,
                "card_alternative": -1.0,
                "end_turn": -2.0,
            }
            scores = {}
            for action in actions:
                kind = str(action.get("kind") or "")
                scores[action.get("actionId")] = priority.get(kind, 0.0)
            best = self._pick(actions, scores)
            if best is None:
                return safe_fallback_decision(observation, "无法评估动作")
            summary = "执行%s" % str(best.get("kind") or "动作")
            return self._finalize(actions, scores, best, summary)
        except Exception:
            return safe_fallback_decision(observation, "其他阶段决策异常，安全兜底")


ALGORITHMS = {
    "regent_a0_claude_fable_5_2": (
        lambda params: RegentA0Bot(),
        {
            "display_name": "储君A0 · Claude-Fable-5.2",
            "family": "Regent-A0",
            "color": "#e879f9",
            "version": "1.0.0",
            "description": "储君 A0：以星能经济为核心，先补护甲缺口再把剩余星能投入铸剑成长，轻薄卡组与动态路线权重。",
        },
    ),
}
