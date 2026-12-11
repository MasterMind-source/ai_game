"""愚者（FOOL）A0 竞技场算法。

角色：愚者（FOOL），飞升 0 级，起始遗物 Song Bow。
打法取向：以牌序为核心，先铺低费/增益牌再打出高价值牌；
战斗内优先斩杀与有效格挡，战斗外优先删牌、升级与遗物。
"""

from __future__ import annotations

from typing import Any, Iterable

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_shop_action,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)

# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------

_SKIP_WORDS = ("skip", "跳过", "略过")
_UPGRADE_WORDS = ("升级", "upgrade", "强化", "锻造", "smith")
_REMOVE_WORDS = ("移除", "remove", "删除", "失去", "lose")
_DISCARD_WORDS = ("弃置", "弃掉", "discard", "消耗", "exhaust", "丢")
_HEAL_WORDS = ("休息", "回复", "治疗", "rest", "heal")


def _num(value: Any, default: float = 0.0) -> float:
    """把任意值安全地转成有限的 float。"""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if out != out or out in (float("inf"), float("-inf")):
        return default
    return out


def _text_of(*parts: Any) -> str:
    chunks = []
    for part in parts:
        if part is None:
            continue
        if isinstance(part, dict):
            chunks.extend(
                str(value)
                for value in part.values()
                if isinstance(value, (str, int, float))
            )
        else:
            chunks.append(str(part))
    return " ".join(chunks).lower()


def _has_any(text: str, words: Iterable[str]) -> bool:
    return any(word in text for word in words)


def _card_type(card: dict) -> str:
    if not isinstance(card, dict):
        return ""
    return str(card.get("type") or card.get("cardType") or "")


def _rarity_bonus(card: dict) -> float:
    if not isinstance(card, dict):
        return 0.0
    raw = str(card.get("rarity") or "").lower()
    if "rare" in raw or "稀有" in raw:
        return 4.0
    if "uncommon" in raw or "罕见" in raw:
        return 2.0
    if "special" in raw or "特殊" in raw:
        return 2.5
    return 0.0


def _card_quality(card: dict) -> float:
    """卡牌静态价值评估，用于选牌 / 删牌 / 商店 / 选择界面。"""
    if not isinstance(card, dict):
        return 0.0
    try:
        feats = parse_card_features(card)
    except Exception:
        return 0.0

    if feats.is_curse_or_status:
        return -40.0
    if feats.unplayable:
        return -25.0

    score = 0.0
    score += min(max(feats.total_damage, 0), 45) * 0.95
    score += max(feats.block, 0) * 0.65
    score += max(feats.heal, 0) * 0.9
    score += max(feats.draw, 0) * 3.2
    score += max(feats.energy_gain, 0) * 6.0
    score += max(feats.star_gain, 0) * 2.0
    score += max(feats.apply_vulnerable, 0) * 3.2
    score += max(feats.apply_weak, 0) * 2.8
    score += max(feats.apply_poison, 0) * 2.2
    score += max(feats.gain_strength, 0) * 5.0
    score += max(feats.gain_dexterity, 0) * 4.2
    score += max(feats.gain_focus, 0) * 3.5
    if feats.is_aoe:
        score += 4.0
    if feats.innate:
        score += 1.5
    if feats.retains:
        score += 1.5
    if feats.exhausts:
        score -= 2.0
    if feats.ethereal:
        score -= 1.5
    if feats.has_enchantment:
        score += 1.0
    if feats.has_affliction:
        score -= 3.0
    cost = feats.energy_cost if isinstance(feats.energy_cost, int) else 0
    if cost > 0:
        score -= cost * 2.0
    if feats.upgraded:
        score += 2.0
    return score


def _is_bad_card(card: dict) -> bool:
    if not isinstance(card, dict):
        return False
    try:
        feats = parse_card_features(card)
    except Exception:
        return False
    return bool(feats.is_curse_or_status or feats.unplayable)


def _is_skip_card_alternative(action: dict) -> bool:
    if not isinstance(action, dict):
        return False
    try:
        alt = str(classify_card_alternative(action) or "").lower()
    except Exception:
        alt = ""
    if _has_any(alt, _SKIP_WORDS):
        return True
    return _has_any(_text_of(action.get("params") or {}), _SKIP_WORDS)


# ---------------------------------------------------------------------------
# 机器人本体
# ---------------------------------------------------------------------------


class FoolA0Bot(BaseArenaBot):
    """愚者 A0：Song Bow 起手，节奏优先、牌序敏感。"""

    # -- 运行期状态 ---------------------------------------------------------

    def on_run_start(self, seed: str) -> None:
        self._fool_state = {
            "skipped_card_rewards": set(),
            "choice_counts": {},
        }

    def _state(self) -> dict:
        state = getattr(self, "_fool_state", None)
        if not isinstance(state, dict):
            state = {"skipped_card_rewards": set(), "choice_counts": {}}
            self._fool_state = state
        state.setdefault("skipped_card_rewards", set())
        state.setdefault("choice_counts", {})
        return state

    @staticmethod
    def _floor_key(ctx) -> tuple:
        return (getattr(ctx, "act_index", 0), getattr(ctx, "total_floor", 0))

    def _note_choice(self, ctx, action: dict) -> None:
        """记录选择，防止奖励 / 商店 / 事件回退成死循环。"""
        try:
            state = self._state()
            key = self._floor_key(ctx)
            kind = str(action.get("kind") or "")
            if kind == "card_alternative" and _is_skip_card_alternative(action):
                state["skipped_card_rewards"].add(key)
            elif kind in ("shop_buy", "event_choose"):
                counts = state["choice_counts"]
                count_key = (key, int(action.get("actionId") or -1))
                counts[count_key] = int(counts.get(count_key, 0)) + 1
                if len(counts) > 400:
                    counts.clear()
        except Exception:
            pass

    def _repeat_count(self, ctx, action: dict) -> int:
        try:
            key = self._floor_key(ctx)
            count_key = (key, int(action.get("actionId") or -1))
            return int(self._state()["choice_counts"].get(count_key, 0))
        except Exception:
            return 0

    # -- 统一决策出口 -------------------------------------------------------

    def _pick(self, ctx, scorer, label: str):
        observation = ctx.observation
        legal = [
            action
            for action in (observation.get("legalActions") or [])
            if isinstance(action, dict) and action.get("actionId") is not None
        ]
        if not legal:
            return safe_fallback_decision(observation, "没有可用的合法动作")

        rows: list[tuple[dict, float, str]] = []
        for action in legal:
            try:
                result = scorer(action)
                if isinstance(result, tuple) and len(result) >= 2:
                    score = _num(result[0], -100.0)
                    note = str(result[1])
                else:
                    score = _num(result, -100.0)
                    note = ""
            except Exception:
                score, note = -100.0, ""
            rows.append((action, score, note))

        rows.sort(key=lambda row: (-row[1], int(row[0].get("actionId") or 0)))
        top = rows[:3]
        best_action, best_score, best_note = top[0]

        self._note_choice(ctx, best_action)

        scored = [(row[0], row[1]) for row in top]
        label_text = best_note or str(best_action.get("kind") or "")
        summary = "{}｜{}".format(label, label_text)
        thinking = "评分{:.1f}，候选{}个".format(best_score, len(legal))
        return choose_action(
            best_action,
            summary=summary,
            thinking=thinking,
            scored=scored,
        )

    # -- 战斗 ---------------------------------------------------------------

    def decide_combat(self, observation: dict):
        ctx = extract_context(observation)
        return self._pick(
            ctx,
            lambda action: self._score_combat(ctx, action),
            "战斗",
        )

    def _score_combat(self, ctx, action: dict):
        kind = str(action.get("kind") or "")
        if kind == "play_card":
            return self._score_play(ctx, action)
        if kind == "end_turn":
            return self._score_end_turn(ctx)
        if kind == "use_potion":
            return self._score_potion(ctx, action)
        if kind == "drop_potion":
            return -600.0, "弃置药水"
        return self._score_generic(action)

    def _score_end_turn(self, ctx):
        incoming = total_incoming_damage(ctx.living_enemies)
        unblocked = max(0, incoming - ctx.block)
        score = 0.0
        note = "结束回合"
        if unblocked >= max(1, ctx.hp):
            score -= 2.0
            note = "结束回合（危险）"
        playable = 0
        for card in ctx.hand or ():
            try:
                feats = parse_card_features(card)
            except Exception:
                continue
            if feats.is_curse_or_status or feats.unplayable or feats.is_x_cost:
                continue
            cost = feats.energy_cost if isinstance(feats.energy_cost, int) else 0
            if cost <= ctx.energy:
                playable += 1
        score -= playable * 1.5
        return score, note

    def _score_play(self, ctx, action: dict):
        card = card_for_action(ctx, action)
        if not card:
            return -60.0, "无法识别卡牌"
        feats = parse_card_features(card)

        if feats.is_curse_or_status:
            return -90.0, "诅咒或状态牌"
        if feats.unplayable:
            return -80.0, "不可打出"

        incoming = total_incoming_damage(ctx.living_enemies)
        unblocked = max(0, incoming - ctx.block)
        hp = max(1, ctx.hp)

        score = 0.0
        note = ""

        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        if target is not None and feats.total_damage > 0:
            try:
                if feats.can_kill(target):
                    score += 150.0
                    note = "斩杀"
            except Exception:
                pass

        if feats.total_damage > 0:
            score += min(feats.total_damage, 45) * 1.15
            if not note:
                note = "输出{}".format(feats.total_damage)
            if unblocked >= hp:
                score += min(feats.total_damage, 20) * 0.7

        if feats.block > 0:
            if unblocked > 0:
                covered = min(feats.block, unblocked)
                score += covered * 1.4 + max(0, feats.block - covered) * 0.25
                if not note:
                    note = "格挡{}".format(feats.block)
            else:
                score += feats.block * 0.25
                if not note:
                    note = "预留格挡"

        if feats.heal > 0:
            missing = max(0, ctx.max_hp - ctx.hp)
            score += min(feats.heal, max(1, missing)) * 1.4 if missing else 0.5
            if not note:
                note = "回复{}".format(feats.heal)

        if feats.draw:
            score += feats.draw * 3.5
        if feats.energy_gain:
            score += feats.energy_gain * 7.0
        if feats.star_gain:
            score += feats.star_gain * 2.0
        if feats.apply_vulnerable:
            score += feats.apply_vulnerable * 3.5
        if feats.apply_weak:
            score += feats.apply_weak * (3.0 + min(unblocked, 20) * 0.2)
        if feats.apply_poison:
            score += feats.apply_poison * 2.4
        if feats.gain_strength:
            score += feats.gain_strength * 5.5
            note = note or "力量{}".format(feats.gain_strength)
        if feats.gain_dexterity:
            score += feats.gain_dexterity * 4.2
            note = note or "敏捷{}".format(feats.gain_dexterity)
        if feats.gain_focus:
            score += feats.gain_focus * 3.5
        if feats.is_aoe:
            score += 5.0 * max(1, len(ctx.hittable_enemies or ()))
        if feats.triggers_selection:
            score -= 1.0
        if feats.exhausts:
            score -= 3.0
        if feats.ethereal:
            score -= 2.0
        if feats.has_affliction:
            score -= 4.0

        cost = feats.energy_cost if isinstance(feats.energy_cost, int) else 0
        if cost > 0:
            score -= cost * 0.35
        if feats.is_x_cost and ctx.energy <= 0:
            score -= 10.0

        # 愚者节奏：低费铺垫牌先行（Song Bow 依赖牌序）
        if cost <= 1 and (feats.draw or feats.energy_gain or feats.apply_weak):
            score += 2.5

        if not note:
            note = str(card.get("name") or feats.card_type or "出牌")
        return score, note

    def _score_potion(self, ctx, action: dict):
        params = action.get("params") or {}
        blob = _text_of(
            params.get("renderedDesc"),
            params.get("description"),
            params.get("title"),
            params.get("name"),
        )
        effect = parse_effect_text(blob)

        incoming = total_incoming_damage(ctx.living_enemies)
        unblocked = max(0, incoming - ctx.block)

        score = 2.0
        note = "用药"
        if effect.damage:
            score += min(effect.damage, 60) * 0.85
            note = "药水输出"
        if effect.block:
            covered = min(effect.block, unblocked) if unblocked > 0 else 0
            score += covered * 1.2 + (1.0 if unblocked > 0 else 0.0)
            if note == "用药":
                note = "药水格挡"
        if effect.heal:
            score += effect.heal * (1.3 if ctx.hp_ratio < 0.6 else 0.2)
            if note == "用药":
                note = "药水回血"
        if effect.aoe:
            score += 6.0
        if effect.draw:
            score += effect.draw * 2.0
        if effect.energy_gain:
            score += effect.energy_gain * 4.0
        if effect.gold_gain:
            score += effect.gold_gain * 0.05
        if effect.curse_risk:
            score -= effect.curse_risk * 6.0
        if ctx.hp_ratio < 0.35:
            score += 6.0
        if unblocked >= max(1, ctx.hp):
            score += 8.0
        return score, note

    def _score_generic(self, action: dict):
        kind = str(action.get("kind") or "")
        table = {
            "play_card": 10.0,
            "end_turn": 0.0,
            "use_potion": 6.0,
            "drop_potion": -50.0,
            "card_take": 10.0,
            "card_alternative": 0.0,
            "reward_take": 12.0,
            "reward_skip": 0.0,
            "shop_buy": 6.0,
            "shop_leave": 0.0,
            "treasure_open": 20.0,
            "act_proceed": 25.0,
            "map_go": 12.0,
            "event_choose": 8.0,
            "rest_choose": 10.0,
        }
        return table.get(kind, -5.0), kind or "其他"

    # -- 选牌奖励 -----------------------------------------------------------

    def decide_card_reward(self, observation: dict):
        ctx = extract_context(observation)
        deck_size = len(ctx.master_deck or ())
        state = self._state()
        already_skipped = self._floor_key(ctx) in state["skipped_card_rewards"]

        def scorer(action: dict):
            kind = str(action.get("kind") or "")
            if kind == "card_take":
                card = card_for_action(ctx, action)
                if not card:
                    params = action.get("params")
                    card = params if isinstance(params, dict) else {}
                quality = _card_quality(card) + _rarity_bonus(card)
                if deck_size >= 32:
                    quality -= 6.0
                if deck_size >= 40:
                    quality -= 8.0
                if _card_type(card) == "Power":
                    quality += 2.0
                name = str(card.get("name") or card.get("id") or "卡牌")
                return quality, "选牌 " + name
            if kind == "card_alternative":
                if _is_skip_card_alternative(action):
                    base = -8.0 if already_skipped else -6.0
                    if deck_size >= 36:
                        base += 4.0
                    return base, "跳过卡牌"
                return -2.0, "其他选择"
            return -12.0, kind or "其他"

        return self._pick(ctx, scorer, "卡牌奖励")

    # -- 一般奖励 -----------------------------------------------------------

    def decide_reward(self, observation: dict):
        ctx = extract_context(observation)
        state = self._state()
        card_blocked = self._floor_key(ctx) in state["skipped_card_rewards"]

        def scorer(action: dict):
            kind = str(action.get("kind") or "")
            if kind == "reward_take":
                params = action.get("params") or {}
                rtype = str(params.get("type") or "")
                low = rtype.lower()
                if "card" in low:
                    if card_blocked:
                        return -60.0, "已跳过该卡牌奖励"
                    return 42.0, "查看卡牌奖励"
                if "gold" in low:
                    gold = _num(params.get("gold"), 0.0)
                    return 36.0 + min(gold, 100.0) * 0.1, "金币{}".format(int(gold))
                if "relic" in low:
                    return 62.0, "遗物"
                if "potion" in low:
                    return (30.0 if ctx.open_potion_slots else 6.0), "药水"
                if "key" in low:
                    return 20.0, "钥匙"
                return 26.0, rtype or "奖励"
            if kind == "reward_skip":
                if card_blocked:
                    return 14.0, "跳过（避免重复开启）"
                return 0.0, "跳过奖励"
            return -12.0, kind or "其他"

        return self._pick(ctx, scorer, "奖励")

    # -- 地图 ---------------------------------------------------------------

    def decide_map(self, observation: dict):
        ctx = extract_context(observation)
        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None
        weights = self._map_weights(ctx)

        def scorer(action: dict):
            if str(action.get("kind") or "") != "map_go":
                return -12.0, "非移动"
            params = action.get("params") or {}
            col = params.get("col")
            row = params.get("row")
            node_type = str(params.get("type") or "")
            score = 0.0
            if graph is not None and isinstance(col, int) and isinstance(row, int):
                try:
                    score += _num(graph.best_path_score(col, row, weights), 0.0)
                except Exception:
                    pass
            score += self._node_bonus(ctx, node_type)
            return score, node_type or "前进"

        return self._pick(ctx, scorer, "路线")

    def _map_weights(self, ctx) -> dict:
        hp_ratio = ctx.hp_ratio
        return {
            "Monster": 0.30,
            "Elite": 0.18 if hp_ratio < 0.60 else 0.42,
            "RestSite": 0.38 if hp_ratio < 0.60 else 0.18,
            "Shop": 0.30 if ctx.gold >= 120 else 0.10,
            "Treasure": 0.36,
            "Unknown": 0.18,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }

    def _node_bonus(self, ctx, node_type: str) -> float:
        kind = str(node_type or "").lower()
        if "secondboss" in kind:
            return 0.0
        if "boss" in kind:
            return 0.0
        if "elite" in kind:
            return 1.6 if ctx.hp_ratio > 0.65 else -3.2
        if "rest" in kind:
            return 3.2 if ctx.hp_ratio < 0.55 else 0.6
        if "shop" in kind:
            return 2.2 if ctx.gold >= 120 else 0.2
        if "treasure" in kind:
            return 2.4
        if "monster" in kind or kind == "combat":
            return 1.0
        if "unknown" in kind or "event" in kind:
            return 0.8
        return 0.0

    # -- 商店 ---------------------------------------------------------------

    def decide_shop(self, observation: dict):
        ctx = extract_context(observation)
        deck = ctx.master_deck or ()
        deck_size = len(deck)
        curses = sum(1 for card in deck if _is_bad_card(card))

        def scorer(action: dict):
            kind = str(action.get("kind") or "")
            if kind == "shop_leave":
                return 0.0, "离开商店"
            try:
                if str(classify_shop_action(action) or "") == "leave":
                    return 0.0, "离开商店"
            except Exception:
                pass
            if kind != "shop_buy":
                return -12.0, kind or "其他"

            if self._repeat_count(ctx, action) >= 2:
                return -80.0, "重复购买无效"

            params = action.get("params") or {}
            entry = str(params.get("entryType") or "")
            cost = _num(params.get("cost"), 0.0)
            if cost > ctx.gold:
                return -60.0, "金币不足"

            if entry == "card_removal":
                score = 14.0 + curses * 12.0
                if deck_size >= 22:
                    score += 6.0
                if ctx.gold < 100:
                    score -= 10.0
                return score, "删牌"
            if entry == "relic":
                score = 27.0
                if ctx.gold < 200:
                    score -= 6.0
                if deck_size < 12:
                    score += 2.0
                return score, "购买遗物"
            if entry == "potion":
                return (10.0 if ctx.open_potion_slots else -8.0), "购买药水"
            if entry == "card":
                quality = _card_quality(params) + _rarity_bonus(params)
                score = 5.0 + quality * 0.6
                if deck_size >= 34:
                    score -= 6.0
                return score, "购买卡牌"
            return 3.0, "其他商品"

        return self._pick(ctx, scorer, "商店")

    # -- 休息处 -------------------------------------------------------------

    def decide_rest(self, observation: dict):
        ctx = extract_context(observation)
        upgradeable = 0
        for card in ctx.master_deck or ():
            if not isinstance(card, dict):
                continue
            try:
                feats = parse_card_features(card)
            except Exception:
                continue
            if not feats.upgraded and not feats.is_curse_or_status:
                upgradeable += 1

        def scorer(action: dict):
            kind = str(action.get("kind") or "")
            if kind != "rest_choose":
                return -12.0, kind or "其他"
            params = action.get("params") or {}
            try:
                label = str(classify_rest_action(action) or "")
            except Exception:
                label = ""
            blob = _text_of(
                label,
                params.get("id"),
                params.get("type"),
                params.get("title"),
                params.get("name"),
            )

            if _has_any(blob, _HEAL_WORDS):
                healing = max(0, ctx.max_hp - ctx.hp)
                score = 6.0 + min(healing, 60) * 0.55
                if ctx.hp_ratio < 0.45:
                    score += 16.0
                elif ctx.hp_ratio < 0.65:
                    score += 6.0
                elif ctx.hp_ratio > 0.85:
                    score -= 18.0
                return score, "休息回血"

            if _has_any(blob, _UPGRADE_WORDS):
                score = 12.0 + min(upgradeable, 12) * 1.2
                if ctx.hp_ratio > 0.70:
                    score += 14.0
                elif ctx.hp_ratio < 0.40:
                    score -= 16.0
                if upgradeable <= 0:
                    score -= 20.0
                return score, "升级卡牌"

            return 8.0, "其他休息选项"

        return self._pick(ctx, scorer, "休息处")

    # -- 事件 ---------------------------------------------------------------

    def decide_event(self, observation: dict):
        ctx = extract_context(observation)

        def scorer(action: dict):
            kind = str(action.get("kind") or "")
            if kind != "event_choose":
                return -12.0, kind or "其他"
            if self._repeat_count(ctx, action) >= 2:
                return -80.0, "重复事件选项无效"

            params = action.get("params") or {}
            blob = _text_of(
                params.get("title"),
                params.get("name"),
                params.get("description"),
                params.get("renderedDesc"),
                params.get("id"),
            )
            effect = parse_effect_text(blob)

            score = 5.0
            note = str(params.get("title") or params.get("name") or "事件选项")

            score += effect.max_hp_gain * 3.0
            score -= effect.max_hp_loss * 2.2
            score -= effect.hp_loss * (1.9 if ctx.hp_ratio < 0.5 else 1.2)
            score += effect.gold_gain * 0.08
            score -= effect.gold_loss * 0.06
            score += effect.remove_card * 8.0
            score += effect.upgrade_card * 6.0
            score += effect.transform_card * 5.0
            score -= effect.curse_risk * 11.0
            score += effect.obtain_relic * 10.0
            score += effect.obtain_potion * 2.5
            score += effect.obtain_card * 3.0
            score += effect.heal * (1.0 if ctx.hp_ratio < 0.7 else 0.2)
            score += effect.draw * 1.5
            score += effect.energy_gain * 2.5

            if ctx.hp_ratio < 0.35 and effect.hp_loss > 0:
                score -= 12.0
            if ctx.gold < 60 and effect.gold_loss > 0:
                score -= 8.0
            return score, note

        return self._pick(ctx, scorer, "事件")

    # -- 宝箱 / 幕间 --------------------------------------------------------

    def decide_treasure(self, observation: dict):
        ctx = extract_context(observation)

        def scorer(action: dict):
            if str(action.get("kind") or "") == "treasure_open":
                return 24.0, "开启宝箱"
            return self._score_generic(action)

        return self._pick(ctx, scorer, "宝箱")

    def decide_act(self, observation: dict):
        ctx = extract_context(observation)

        def scorer(action: dict):
            if str(action.get("kind") or "") == "act_proceed":
                return 30.0, "进入下一幕"
            return self._score_generic(action)

        return self._pick(ctx, scorer, "幕间")

    def decide_other(self, observation: dict):
        ctx = extract_context(observation)
        return self._pick(ctx, self._score_generic, "其他")

    # -- 选择界面 -----------------------------------------------------------

    def decide_selection(self, observation: dict, scope: dict):
        scope = scope if isinstance(scope, dict) else {}
        try:
            ranked = self._rank_selection(scope)
        except Exception:
            ranked = [
                candidate["index"]
                for candidate in (scope.get("candidates") or [])
                if isinstance(candidate, dict)
                and isinstance(candidate.get("index"), int)
            ]

        if not ranked:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=bool(scope.get("cancelable")),
                prefer_min=True,
                summary="无合适候选，放弃选择",
            )

        return make_selection_decision(
            scope,
            ranked,
            prefer_cancel=False,
            prefer_min=True,
            summary="按价值排序选出 {} 项".format(len(ranked)),
        )

    def _rank_selection(self, scope: dict) -> list[int]:
        candidates = [
            candidate
            for candidate in (scope.get("candidates") or [])
            if isinstance(candidate, dict) and isinstance(candidate.get("index"), int)
        ]
        if not candidates:
            return []

        prompt = str(scope.get("prompt") or "")
        screen = str(scope.get("screen") or "")
        blob = (prompt + " " + screen).lower()

        want_worst = _has_any(blob, _DISCARD_WORDS + _REMOVE_WORDS)
        want_best = _has_any(blob, _UPGRADE_WORDS) or "bundle" in blob

        scored: list[tuple[int, float]] = []
        for candidate in candidates:
            value = _card_quality(candidate) + _rarity_bonus(candidate)
            if _is_bad_card(candidate):
                value -= 5.0
            scored.append((int(candidate["index"]), value))

        if want_worst and not want_best:
            scored.sort(key=lambda pair: (pair[1], pair[0]))
        else:
            scored.sort(key=lambda pair: (-pair[1], pair[0]))

        count_max = scope.get("max")
        count_min = scope.get("min")
        limit = int(count_max) if isinstance(count_max, int) and count_max > 0 else 1
        floor = int(count_min) if isinstance(count_min, int) and count_min > 0 else 0
        limit = max(limit, floor)
        return [index for index, _ in scored][:limit]


ALGORITHMS = {
    "fool_a0_claude_fable_5_2": (
        lambda params: FoolA0Bot(),
        {
            "display_name": "愚者A0 · Claude-Fable-5.2",
            "family": "Fool-A0",
            "color": "#e879f9",
            "version": "1.0.0",
            "description": (
                "愚者飞升 0 级算法：以 Song Bow 牌序节奏为核心，"
                "战斗中先斩杀与有效格挡，战斗外优先删牌、升级与遗物收益。"
            ),
        },
    ),
}
