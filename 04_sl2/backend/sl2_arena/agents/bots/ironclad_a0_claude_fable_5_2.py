"""铁甲 A0 机器人 · Claude-Fable-5.2

IRONCLAD / 升天 0 专用启发式机器人。
战斗内：致命优先、按预期未格挡伤害定挡、Vulnerable/Weak/力量协同。
战斗外：Burning Blood 战后回复预算、精英/休息点路线权衡、卡池纪律与药水克制。
所有行动决策统一走 choose_action(action, summary=..., scored=[(action_dict, score), ...])。
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    GameContext,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_reward_action,
    classify_shop_action,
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

_SCORE_CAP = 1.0e9


def _num(value: Any, default: float = 0.0) -> float:
    """安全转 float，非有限值回退。"""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(out):
        return default
    return out


def _clamp(value: float, low: float = -_SCORE_CAP, high: float = _SCORE_CAP) -> float:
    if not math.isfinite(value):
        return 0.0
    return max(low, min(high, value))


def _text_of(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def _enemy_power_names(enemy: dict) -> list[str]:
    """尽量从 powers/statuses 里取出小写名称列表。"""
    if not isinstance(enemy, dict):
        return []
    raw = enemy.get("powers") or enemy.get("statuses") or enemy.get("buffs") or ()
    names: list[str] = []
    if isinstance(raw, dict):
        raw = list(raw.keys())
    if not isinstance(raw, (list, tuple)):
        return names
    for entry in raw:
        if isinstance(entry, str):
            names.append(entry.lower())
        elif isinstance(entry, dict):
            for key in ("name", "title", "id", "powerId", "modelId"):
                val = entry.get(key)
                if val:
                    names.append(_text_of(val).lower())
                    break
    return names


def _has_power(enemy: dict, needle: str) -> bool:
    target = needle.lower()
    return any(target in name for name in _enemy_power_names(enemy))


def _card_type_of(card: Any) -> str:
    if not isinstance(card, dict):
        return ""
    return _text_of(card.get("type") or card.get("cardType") or "").lower()


def _is_upgraded(card: Any) -> bool:
    if not isinstance(card, dict):
        return False
    if card.get("upgraded"):
        return True
    return _num(card.get("upgrade"), 0.0) > 0 or _num(card.get("upgradeLevel"), 0.0) > 0


class IroncladA0Bot(BaseArenaBot):
    """IRONCLAD / A0：稳健血量经济 + 致命线优先的启发式。"""

    CHARACTER = "IRONCLAD"
    ASCENSION = 0
    STARTING_RELIC = "Burning Blood"
    BURNING_BLOOD_HEAL = 6

    # ------------------------------------------------------------------ state

    def _ensure_state(self) -> None:
        if getattr(self, "_ia0_ready", False):
            return
        self._ia0_ready = True
        self._ia0_seed = ""
        self._ia0_skipped = set()  # {(act_index, total_floor)} 已跳过的卡牌奖励
        self._ia0_shop_tried = {}  # {(act, floor): set(handle)}
        self._ia0_event_tried = {}  # {(act, floor): set(key)}
        self._ia0_last_action = None  # 最近一次被选中的合法行动字典

    def on_run_start(self, seed: str) -> None:
        self._ia0_ready = True
        self._ia0_seed = _text_of(seed)
        self._ia0_skipped = set()
        self._ia0_shop_tried = {}
        self._ia0_event_tried = {}
        self._ia0_last_action = None
        try:
            super().on_run_start(seed)
        except Exception:
            pass

    # ------------------------------------------------------------- primitives

    def _legal(self, observation: dict) -> list[dict]:
        rows = observation.get("legalActions") or []
        out: list[dict] = []
        if not isinstance(rows, (list, tuple)):
            return out
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("actionId"), int):
                out.append(row)
        return out

    def _resolve(
        self,
        ctx: GameContext,
        items: Sequence[tuple[float, dict]],
        summary: str,
        thinking: str = "",
    ):
        """统一出口：排序、去重、取前三，用 choose_action 提交。"""
        obs = ctx.observation if isinstance(ctx.observation, dict) else {}
        clean: list[tuple[float, int, dict]] = []
        for score, action in items:
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if not isinstance(aid, int):
                continue
            clean.append((_clamp(_num(score, 0.0)), aid, action))
        if not clean:
            return safe_fallback_decision(obs, "无合法行动")

        clean.sort(key=lambda row: (-row[0], row[1]))
        seen: set[int] = set()
        top: list[tuple[float, dict]] = []
        for score, aid, action in clean:
            if aid in seen:
                continue
            seen.add(aid)
            top.append((score, action))
            if len(top) >= 3:
                break

        best = top[0][1]
        self._ia0_last_action = best
        scored = tuple((action, score) for score, action in top)
        return choose_action(best, summary=summary, thinking=thinking, scored=scored)

    def _chosen(self) -> dict:
        last = getattr(self, "_ia0_last_action", None)
        return last if isinstance(last, dict) else {}

    # -------------------------------------------------------------- card value

    def _card_value(self, card: Any) -> float:
        """静态卡牌估值：用于奖励、商店、选牌屏与升级判断。"""
        try:
            feats = parse_card_features(card if card is not None else {})
        except Exception:
            return 0.0

        if getattr(feats, "unplayable", False) or getattr(
            feats, "is_curse_or_status", False
        ):
            return -25.0

        value = 0.0
        dmg = _num(getattr(feats, "total_damage", 0.0))
        if dmg <= 0.0:
            hits = max(1.0, _num(getattr(feats, "hits", 1.0), 1.0))
            dmg = _num(getattr(feats, "damage", 0.0)) * hits
        value += min(dmg, 45.0) * 0.60
        if getattr(feats, "is_aoe", False):
            value += 7.0
        value += min(_num(getattr(feats, "block", 0.0)), 30.0) * 0.40
        value += _num(getattr(feats, "draw", 0.0)) * 3.2
        value += _num(getattr(feats, "energy_gain", 0.0)) * 5.5
        value += _num(getattr(feats, "star_gain", 0.0)) * 0.4
        value += _num(getattr(feats, "apply_vulnerable", 0.0)) * 3.5
        value += _num(getattr(feats, "apply_weak", 0.0)) * 2.8
        value += _num(getattr(feats, "apply_poison", 0.0)) * 0.9
        value += _num(getattr(feats, "gain_strength", 0.0)) * 4.5
        value += _num(getattr(feats, "gain_dexterity", 0.0)) * 3.0
        value += _num(getattr(feats, "gain_focus", 0.0)) * 3.0
        value += _num(getattr(feats, "heal", 0.0)) * 1.0

        cost = _num(getattr(feats, "energy_cost", 0.0)) + _num(
            getattr(feats, "star_cost", 0.0)
        )
        value -= 0.7 * max(0.0, cost)
        if getattr(feats, "exhausts", False):
            value -= 0.8
        if getattr(feats, "ethereal", False):
            value -= 0.5
        if getattr(feats, "innate", False):
            value += 0.8
        if getattr(feats, "retains", False):
            value += 0.5

        rarity = _text_of(getattr(feats, "rarity", "")).lower()
        if "rare" in rarity:
            value += 3.0
        elif "uncommon" in rarity:
            value += 1.2
        if getattr(feats, "upgraded", False):
            value -= 1.5
        return value

    def _deck_bloat(self, ctx: GameContext) -> float:
        deck_size = len(ctx.master_deck or ())
        return max(0.0, float(deck_size - 20)) * 0.35

    def _deck_lacks_aoe(self, deck: Iterable[dict]) -> bool:
        for card in deck or ():
            try:
                if getattr(parse_card_features(card), "is_aoe", False):
                    return False
            except Exception:
                continue
        return True

    def _deck_attack_count(self, deck: Iterable[dict]) -> int:
        return sum(
            1 for card in (deck or ()) if _card_type_of(card).startswith("attack")
        )

    # ------------------------------------------------------------- selection

    def decide_selection(self, observation: dict, scope: dict):
        self._ensure_state()
        obs = observation if isinstance(observation, dict) else {}
        scope = scope if isinstance(scope, dict) else (obs.get("selectionScope") or {})
        if not isinstance(scope, dict):
            scope = {}

        candidates = [
            cand
            for cand in (scope.get("candidates") or [])
            if isinstance(cand, dict) and isinstance(cand.get("index"), int)
        ]
        screen = _text_of(scope.get("screen"))
        prompt = _text_of(scope.get("prompt"))
        try:
            intent = _text_of(classify_selection_intent(scope))
        except Exception:
            intent = ""
        blob = " ".join((screen, prompt, intent)).lower()

        send_away = False
        for keyword in (
            "升级",
            "upgrade",
            "smith",
            "锻造",
            "移除",
            "删除",
            "remove",
            "purge",
            "destroy",
            "变化",
            "转化",
            "transform",
            "弃",
            "discard",
            "消耗",
            "exhaust",
        ):
            if keyword in blob:
                send_away = True
                break

        keep_high = False
        for keyword in (
            "返回",
            "return",
            "retrieve",
            "取回",
            "复制",
            "copy",
            "duplicate",
            "选择",
            "choose",
            "获得",
            "add",
            "gain",
        ):
            if keyword in blob:
                keep_high = True
                break

        if send_away:
            polarity = -1.0
        elif keep_high:
            polarity = 1.0
        elif screen == "NPlayerHand":
            polarity = -1.0
        else:
            polarity = 1.0

        is_bundle = "bundle" in screen.lower()
        pairs: list[tuple[int, float]] = []
        for cand in candidates:
            try:
                if is_bundle:
                    parts = (
                        cand.get("cards")
                        or cand.get("cardIds")
                        or cand.get("entries")
                        or []
                    )
                    if isinstance(parts, (list, tuple)) and parts:
                        raw = sum(self._card_value(part) for part in parts)
                    else:
                        raw = self._card_value(cand)
                else:
                    raw = self._card_value(cand)
            except Exception:
                raw = 0.0
            pairs.append((int(cand["index"]), _clamp(polarity * raw)))

        pairs.sort(key=lambda row: (-row[1], row[0]))

        try:
            min_count = int(scope.get("min") or 0)
        except (TypeError, ValueError):
            min_count = 0
        try:
            max_count = int(scope.get("max") or 0)
        except (TypeError, ValueError):
            max_count = 0
        min_count = max(0, min_count)
        if max_count <= 0:
            max_count = len(pairs)
        max_count = max(min_count, max_count)
        if min_count > len(pairs):
            min_count = len(pairs)
        if max_count > len(pairs):
            max_count = len(pairs)

        take = min(max_count, len(pairs))
        if take < min_count:
            take = min_count
        indices = [row[0] for row in pairs[:take]]

        prefer_cancel = False
        if not candidates:
            prefer_cancel = bool(scope.get("cancelable"))
        elif (
            min_count == 0
            and scope.get("allowEmpty")
            and (not pairs or pairs[0][1] <= -5.0)
        ):
            prefer_cancel = True
        prefer_min = min_count > 0 and take <= min_count

        label = intent or prompt or screen or "选择"
        summary = "选择 %d 张牌（%s）" % (len(indices), label[:18])
        return make_selection_decision(
            scope,
            indices,
            prefer_cancel=prefer_cancel,
            prefer_min=prefer_min,
            summary=summary,
            thinking="",
        )

    # ----------------------------------------------------------------- combat

    def _score_play(self, ctx: GameContext, action: dict, incoming: float) -> float:
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = {}
        if not isinstance(card, dict) or not card:
            card = (
                action.get("params") if isinstance(action.get("params"), dict) else {}
            )
        if not isinstance(card, dict):
            card = {}

        try:
            feats = parse_card_features(card)
        except Exception:
            return 0.4

        if getattr(feats, "unplayable", False) or getattr(
            feats, "is_curse_or_status", False
        ):
            return -80.0

        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None
        if not isinstance(target, dict):
            target = None

        enemies = [e for e in (ctx.hittable_enemies or ()) if isinstance(e, dict)]
        score = 0.8  # 可打的牌略优于空过

        dmg = _num(getattr(feats, "total_damage", 0.0))
        if dmg <= 0.0:
            hits = max(1.0, _num(getattr(feats, "hits", 1.0), 1.0))
            dmg = _num(getattr(feats, "damage", 0.0)) * hits
        is_aoe = bool(getattr(feats, "is_aoe", False))

        if dmg > 0.0:
            score += dmg
            if is_aoe and len(enemies) > 1:
                score += dmg * 0.65 * (len(enemies) - 1)
            focus = (
                enemies if is_aoe else ([target] if target is not None else enemies[:1])
            )
            for enemy in focus:
                if not isinstance(enemy, dict):
                    continue
                if dmg >= _num(effective_hp(enemy), 1e9):
                    score += 55.0
                    score += min(25.0, _num(enemy_incoming_damage(enemy)) * 1.5)
                    break
            if target is not None and not is_aoe:
                score += min(10.0, _num(enemy_incoming_damage(target)) * 0.5)

        block = _num(getattr(feats, "block", 0.0))
        if block > 0.0:
            useful = min(block, max(0.0, incoming))
            score += useful * 1.0 + (block - useful) * 0.06

        vuln = _num(getattr(feats, "apply_vulnerable", 0.0))
        if vuln > 0.0:
            if target is None or not _has_power(target, "vulnerable"):
                score += (
                    4.5 + min(3.0, vuln * 0.8) + min(1.5, len(ctx.hand or ()) * 0.15)
                )

        weak = _num(getattr(feats, "apply_weak", 0.0))
        if weak > 0.0 and incoming > 0.0:
            score += min(6.5, incoming * 0.4) + min(2.0, weak * 0.5)

        score += _num(getattr(feats, "draw", 0.0)) * 2.4
        score += _num(getattr(feats, "energy_gain", 0.0)) * 3.6
        score += _num(getattr(feats, "star_gain", 0.0)) * 0.4
        score += _num(getattr(feats, "heal", 0.0)) * 1.1
        score += _num(getattr(feats, "apply_poison", 0.0)) * 0.8

        if _num(getattr(feats, "gain_strength", 0.0)) > 0.0:
            score += _num(getattr(feats, "gain_strength", 0.0)) * (
                8.0 if ctx.turn <= 2 else (4.5 if ctx.turn <= 4 else 1.8)
            )
        if _num(getattr(feats, "gain_dexterity", 0.0)) > 0.0:
            score += _num(getattr(feats, "gain_dexterity", 0.0)) * (
                6.0 if ctx.turn <= 2 else (3.1 if ctx.turn <= 4 else 1.2)
            )
        if _num(getattr(feats, "gain_focus", 0.0)) > 0.0:
            score += _num(getattr(feats, "gain_focus", 0.0)) * (
                5.0 if ctx.turn <= 2 else 2.5
            )

        if getattr(feats, "exhausts", False):
            score -= 0.6
        if getattr(feats, "ethereal", False):
            score -= 0.4
        score -= 0.35 * max(0.0, _num(getattr(feats, "energy_cost", 0.0)))
        return score

    def _score_potion(self, ctx: GameContext, incoming: float) -> float:
        hp = max(0.0, _num(ctx.hp))
        if hp > 0.0 and max(0.0, incoming - _num(ctx.block)) >= hp:
            return 40.0
        if ctx.hp_ratio <= 0.22:
            return 22.0
        room = _text_of(ctx.room_type).lower()
        if room in ("boss", "elite") and ctx.hp_ratio < 0.45 and incoming >= hp * 0.4:
            return 12.0
        return 0.3

    def _combat_summary(self, ctx: GameContext, action: dict) -> str:
        kind = _text_of(action.get("kind"))
        if kind == "play_card":
            try:
                card = card_for_action(ctx, action) or {}
            except Exception:
                card = {}
            name = _text_of(card.get("name") or card.get("id") or "卡牌")
            try:
                target = target_enemy_for_action(ctx, action)
            except Exception:
                target = None
            if isinstance(target, dict):
                tname = _text_of(target.get("name") or target.get("id") or "敌人")
                return "打出「%s」指向 %s" % (name, tname)
            return "打出「%s」" % name
        if kind == "end_turn":
            return "结束回合，保留资源"
        if kind == "use_potion":
            return "使用药水化解当前威胁"
        if kind == "drop_potion":
            return "弃置低价值药水"
        return "战斗决策"

    def decide_combat(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal(observation)
        incoming = _num(total_incoming_damage(ctx.living_enemies or ()))

        items: list[tuple[float, dict]] = []
        for action in actions:
            kind = _text_of(action.get("kind"))
            if kind == "play_card":
                items.append((self._score_play(ctx, action, incoming), action))
            elif kind == "end_turn":
                items.append((0.6, action))
            elif kind == "use_potion":
                items.append((self._score_potion(ctx, incoming), action))
            elif kind == "drop_potion":
                items.append((-30.0, action))
            else:
                items.append((0.4, action))

        if not items:
            return safe_fallback_decision(observation, "战斗无合法行动")

        top_action = max(items, key=lambda row: row[0])[1]
        summary = self._combat_summary(ctx, top_action)
        return self._resolve(ctx, items, summary)

    # ---------------------------------------------------------- card rewards

    def decide_card_reward(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal(observation)
        deck = ctx.master_deck or ()
        bloat = self._deck_bloat(ctx)
        attacks = self._deck_attack_count(deck)
        lacks_aoe = self._deck_lacks_aoe(deck)

        items: list[tuple[float, dict]] = []
        for action in actions:
            kind = _text_of(action.get("kind"))
            if kind not in ("card_take", "card_alternative"):
                items.append((0.5, action))
                continue

            if kind == "card_alternative":
                try:
                    alt = _text_of(classify_card_alternative(action)).lower()
                except Exception:
                    alt = ""
                if alt == "skip" or not alt:
                    items.append((3.0 + bloat, action))
                    continue

            try:
                card = card_for_action(ctx, action)
            except Exception:
                card = None
            if not isinstance(card, dict) or not card:
                params = action.get("params")
                card = params if isinstance(params, dict) else {}

            value = self._card_value(card) - bloat
            try:
                feats = parse_card_features(card)
            except Exception:
                feats = None
            if feats is not None:
                if attacks < 4 and _card_type_of(card).startswith("attack"):
                    value += 1.5
                if lacks_aoe and getattr(feats, "is_aoe", False):
                    value += 2.5
            items.append((value, action))

        if not items:
            return safe_fallback_decision(observation, "无卡牌奖励可选")

        decision = self._resolve(ctx, items, "评估卡牌奖励")
        chosen = self._chosen()
        if _text_of(chosen.get("kind")) == "card_alternative":
            try:
                alt = _text_of(classify_card_alternative(chosen)).lower()
            except Exception:
                alt = ""
            if alt == "skip":
                self._ia0_skipped.add((ctx.act_index, ctx.total_floor))
        return decision

    # -------------------------------------------------------------- rewards

    def decide_reward(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal(observation)
        floor_key = (ctx.act_index, ctx.total_floor)
        bloat = self._deck_bloat(ctx)
        has_free_slot = len(ctx.open_potion_slots) > 0

        items: list[tuple[float, dict]] = []
        for action in actions:
            kind = _text_of(action.get("kind"))
            params = (
                action.get("params") if isinstance(action.get("params"), dict) else {}
            )

            if kind == "reward_skip":
                items.append((2.0, action))
                continue
            if kind != "reward_take":
                items.append((0.5, action))
                continue

            try:
                reward_cls = _text_of(classify_reward_action(action)).lower()
            except Exception:
                reward_cls = ""
            rtype = " ".join(
                (
                    _text_of(params.get("type")),
                    _text_of(params.get("rewardType")),
                    reward_cls,
                )
            ).lower()

            if "gold" in rtype:
                score = 6.5 + min(2.0, _num(params.get("gold"), 0.0) * 0.05)
            elif "relic" in rtype:
                score = 13.0
            elif "potion" in rtype:
                score = 6.0 if has_free_slot else 1.0
            elif "card" in rtype:
                score = 5.0 - bloat
                if floor_key in self._ia0_skipped:
                    score = -50.0
            elif "key" in rtype:
                score = 9.0
            else:
                score = 4.0
            items.append((score, action))

        if not items:
            return safe_fallback_decision(observation, "无奖励可选")
        return self._resolve(ctx, items, "领取奖励")

    # ------------------------------------------------------------------ map

    def _map_weights(self, ctx: GameContext) -> dict[str, float]:
        hp = _num(ctx.hp_ratio, 1.0)
        weights = {
            "Monster": 1.0,
            "Elite": 2.6,
            "RestSite": 1.8,
            "Shop": 1.6,
            "Treasure": 2.2,
            "Unknown": 1.3,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        if hp < 0.55:
            weights["RestSite"] += 1.8 + (0.55 - hp) * 3.0
            weights["Elite"] -= 1.6
            weights["Monster"] -= 0.2
        elif hp > 0.80:
            weights["Elite"] += 0.7
        if len(ctx.potions or ()) >= 2:
            weights["Elite"] += 0.5
        if len(ctx.master_deck or ()) < 12:
            weights["Shop"] += 0.4
        if _num(ctx.gold) < 60.0:
            weights["Shop"] -= 0.8
        if hp < 0.35:
            weights["Elite"] -= 2.0
            weights["Monster"] -= 0.5
        return weights

    def decide_map(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal(observation)

        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None
        weights = self._map_weights(ctx)

        items: list[tuple[float, dict]] = []
        for action in actions:
            params = (
                action.get("params") if isinstance(action.get("params"), dict) else {}
            )
            node_type = _text_of(params.get("type"))
            col = params.get("col")
            row = params.get("row")
            score = 0.0
            if graph is not None and isinstance(col, int) and isinstance(row, int):
                try:
                    score = _num(graph.best_path_score(col, row, weights))
                except Exception:
                    score = 0.0
            if score <= 0.0:
                score = weights.get(node_type, 1.0)
            items.append((score, action))

        if not items:
            return safe_fallback_decision(observation, "地图无合法前进")
        return self._resolve(ctx, items, "选择下一步路线")

    # ----------------------------------------------------------------- shop

    def _score_shop_entry(self, ctx: GameContext, action: dict) -> float:
        params = action.get("params") if isinstance(action.get("params"), dict) else {}
        entry = _text_of(params.get("entryType")).lower()
        cost = _num(params.get("cost"), 999.0)
        gold = _num(ctx.gold)
        if cost > gold:
            return -50.0
        has_free_slot = len(ctx.open_potion_slots) > 0

        if entry == "card_removal":
            removable = 0
            for card in ctx.master_deck or ():
                cid = _text_of(card.get("id")).upper()
                name = _text_of(card.get("name")).upper()
                if (
                    "STRIKE" in cid
                    or "DEFEND" in cid
                    or "打击" in name
                    or "防御" in name
                ) and not _is_upgraded(card):
                    removable += 1
            if removable <= 0:
                return -20.0
            return 12.0 - cost * 0.03

        if entry == "relic":
            return 15.0 - cost * 0.04

        if entry == "potion":
            if not has_free_slot:
                return -6.0
            return 6.0 - cost * 0.03

        if entry == "card":
            try:
                card = card_for_action(ctx, action)
            except Exception:
                card = None
            if not isinstance(card, dict) or not card:
                card = params
            value = self._card_value(card)
            if value < 4.0:
                return value - 8.0
            bloat = self._deck_bloat(ctx)
            return value * 0.9 - cost * 0.05 - bloat

        return 2.0 - cost * 0.02

    def decide_shop(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal(observation)
        key = (ctx.act_index, ctx.total_floor)
        tried = self._ia0_shop_tried.get(key)
        if not isinstance(tried, set):
            tried = set()
            self._ia0_shop_tried[key] = tried

        items: list[tuple[float, dict]] = []
        for action in actions:
            try:
                kind_cls = _text_of(classify_shop_action(action)).lower()
            except Exception:
                kind_cls = ""
            params = (
                action.get("params") if isinstance(action.get("params"), dict) else {}
            )

            if kind_cls == "leave" or _text_of(action.get("kind")) == "shop_leave":
                items.append((0.0, action))
                continue

            score = self._score_shop_entry(ctx, action)
            handle = _text_of(action.get("handle") or params.get("id"))
            if handle and handle in tried:
                score -= 100.0
            items.append((score, action))

        if not items:
            return safe_fallback_decision(observation, "商店无合法操作")

        decision = self._resolve(ctx, items, "权衡商店购买")
        chosen = self._chosen()
        try:
            chosen_cls = _text_of(classify_shop_action(chosen)).lower()
        except Exception:
            chosen_cls = ""
        if chosen_cls and chosen_cls != "leave":
            params = (
                chosen.get("params") if isinstance(chosen.get("params"), dict) else {}
            )
            handle = _text_of(chosen.get("handle") or params.get("id"))
            if handle:
                tried.add(handle)
        return decision

    # ----------------------------------------------------------------- rest

    def _upgrade_value(self, ctx: GameContext) -> float:
        best = 0.0
        for card in ctx.master_deck or ():
            if _is_upgraded(card):
                continue
            best = max(best, self._card_value(card))
        return 3.5 + min(best, 14.0) * 0.55

    def decide_rest(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal(observation)
        hp_ratio = _num(ctx.hp_ratio, 1.0)
        missing = max(0.0, _num(ctx.max_hp) - _num(ctx.hp))
        heal_amount = _num(ctx.max_hp) * 0.30
        expected_combat_heal = float(self.BURNING_BLOOD_HEAL)

        items: list[tuple[float, dict]] = []
        for action in actions:
            try:
                rest_cls = _text_of(classify_rest_action(action)).lower()
            except Exception:
                rest_cls = ""
            params = (
                action.get("params") if isinstance(action.get("params"), dict) else {}
            )
            blob = " ".join(
                (
                    rest_cls,
                    _text_of(params.get("id")),
                    _text_of(params.get("title")),
                    _text_of(params.get("description")),
                )
            ).lower()

            score = 1.0
            if any(k in blob for k in ("smith", "upgrade", "升级", "锻造")):
                score = self._upgrade_value(ctx)
            elif any(k in blob for k in ("rest", "heal", "休息", "回复", "治疗")):
                useful = min(heal_amount, missing)
                score = useful * 0.35
                if hp_ratio < 0.40:
                    score += 6.0
                elif hp_ratio < 0.55:
                    score += 2.0
                if hp_ratio > 0.85:
                    score -= 5.0
            elif any(k in blob for k in ("lift", "dig", "toke", "recall")):
                score = 3.0
            else:
                score = 1.5

            if missing <= expected_combat_heal:
                score -= 1.5
            items.append((score, action))

        if not items:
            return safe_fallback_decision(observation, "休息点无合法操作")
        return self._resolve(ctx, items, "休息点：回复与强化的权衡")

    # ---------------------------------------------------------------- event

    def _score_event_option(self, ctx: GameContext, action: dict) -> float:
        params = action.get("params") if isinstance(action.get("params"), dict) else {}
        blob = " ".join(
            _text_of(params.get(key))
            for key in ("id", "title", "description", "renderedDesc", "prompt")
        )
        try:
            eff = parse_effect_text(blob)
        except Exception:
            return 1.0

        score = 1.0
        score += _num(getattr(eff, "gold_gain", 0.0)) * 0.08
        score -= _num(getattr(eff, "gold_loss", 0.0)) * 0.10
        score += _num(getattr(eff, "heal", 0.0)) * 0.25
        score += _num(getattr(eff, "max_hp_gain", 0.0)) * 1.2
        score -= _num(getattr(eff, "max_hp_loss", 0.0)) * 1.0
        score -= _num(getattr(eff, "hp_loss", 0.0)) * 0.20
        score += _num(getattr(eff, "draw", 0.0)) * 0.3
        score += 5.0 if getattr(eff, "obtain_relic", False) else 0.0
        score += 2.5 if getattr(eff, "obtain_potion", False) else 0.0
        score += 2.0 if getattr(eff, "remove_card", False) else 0.0
        score += 1.2 if getattr(eff, "upgrade_card", False) else 0.0
        score += 1.0 if getattr(eff, "transform_card", False) else 0.0
        score -= 6.0 if getattr(eff, "curse_risk", False) else 0.0

        if _num(ctx.hp_ratio, 1.0) < 0.35:
            score -= _num(getattr(eff, "hp_loss", 0.0)) * 0.30
        if "leave" in _text_of(params.get("id")).lower() or "离开" in blob:
            score += 0.5
        return score

    def decide_event(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal(observation)
        key = (ctx.act_index, ctx.total_floor)
        tried = self._ia0_event_tried.get(key)
        if not isinstance(tried, set):
            tried = set()
            self._ia0_event_tried[key] = tried

        items: list[tuple[float, dict]] = []
        chosen_key_of: dict[int, str] = {}
        for action in actions:
            params = (
                action.get("params") if isinstance(action.get("params"), dict) else {}
            )
            opt_key = _text_of(
                params.get("id") or params.get("index") or action.get("handle")
            )
            chosen_key_of[int(action["actionId"])] = opt_key
            score = self._score_event_option(ctx, action)
            if opt_key and opt_key in tried:
                score -= 100.0
            items.append((score, action))

        if not items:
            return safe_fallback_decision(observation, "事件无合法选项")

        decision = self._resolve(ctx, items, "评估事件选项的收益与风险")
        chosen = self._chosen()
        aid = chosen.get("actionId")
        if isinstance(aid, int):
            opt_key = chosen_key_of.get(aid, "")
            if opt_key:
                tried.add(opt_key)
        return decision

    # ------------------------------------------------------------- treasure

    def decide_treasure(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal(observation)
        items: list[tuple[float, dict]] = []
        for action in actions:
            kind = _text_of(action.get("kind"))
            if kind == "treasure_open":
                items.append((8.0, action))
            else:
                items.append((1.0, action))
        if not items:
            return safe_fallback_decision(observation, "宝箱无合法操作")
        return self._resolve(ctx, items, "开启宝箱")

    # ------------------------------------------------------------------ act

    def decide_act(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal(observation)
        items: list[tuple[float, dict]] = []
        for action in actions:
            kind = _text_of(action.get("kind"))
            items.append((8.0 if kind == "act_proceed" else 1.0, action))
        if not items:
            return safe_fallback_decision(observation, "章节推进无合法操作")
        return self._resolve(ctx, items, "推进到下一层")

    # ---------------------------------------------------------------- other

    def decide_other(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal(observation)
        defaults = {
            "reward_take": 4.0,
            "reward_skip": 1.0,
            "card_take": 4.0,
            "card_alternative": 1.0,
            "shop_buy": 3.0,
            "shop_leave": 0.5,
            "event_choose": 2.0,
            "rest_choose": 2.0,
            "map_go": 2.0,
            "act_proceed": 6.0,
            "treasure_open": 6.0,
            "play_card": 1.0,
            "end_turn": 0.5,
            "use_potion": 0.5,
            "drop_potion": -10.0,
        }
        items: list[tuple[float, dict]] = []
        for action in actions:
            kind = _text_of(action.get("kind"))
            items.append((defaults.get(kind, 1.0), action))
        if not items:
            return safe_fallback_decision(observation, "无合法行动")
        return self._resolve(ctx, items, "通用决策兜底")


ALGORITHMS = {
    "ironclad_a0_claude_fable_5_2": (
        lambda params: IroncladA0Bot(),
        {
            "display_name": "铁甲A0 · Claude-Fable-5.2",
            "family": "Ironclad-A0",
            "color": "#e879f9",
            "version": "1.0.1",
            "description": "铁甲升天0启发式：致命线优先、Burning Blood 血量经济、MapGraph 全路径选路与卡池纪律。",
        },
    ),
}
