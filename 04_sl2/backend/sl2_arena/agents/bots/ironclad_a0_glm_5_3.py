"""铁甲 A0 · GLM-5.3 — Ironclad Ascension 0 arena bot."""

from __future__ import annotations

import math

from sl2_arena.agents.sdk import (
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
    unblocked_damage,
)

# ---------------------------------------------------------------------------
# small numeric / data helpers (module level, allocation-light)
# ---------------------------------------------------------------------------

_CANON_NODES = (
    "Monster",
    "Elite",
    "RestSite",
    "Shop",
    "Treasure",
    "Unknown",
    "Boss",
    "SecondBoss",
)

_NODE_ALIAS = {
    "monster": "Monster",
    "combat": "Monster",
    "enemy": "Monster",
    "fight": "Monster",
    "elite": "Elite",
    "rest": "RestSite",
    "restsite": "RestSite",
    "rest_site": "RestSite",
    "campfire": "RestSite",
    "shop": "Shop",
    "merchant": "Shop",
    "treasure": "Treasure",
    "chest": "Treasure",
    "unknown": "Unknown",
    "event": "Unknown",
    "?": "Unknown",
    "boss": "Boss",
    "secondboss": "SecondBoss",
    "second_boss": "SecondBoss",
}


def _num(value, default=0.0):
    try:
        if value is None:
            return float(default)
        out = float(value)
    except (TypeError, ValueError):
        return float(default)
    if math.isnan(out) or math.isinf(out):
        return float(default)
    return out


def _clamp(value, lo=-1e6, hi=1e6):
    out = _num(value, 0.0)
    if out < lo:
        return float(lo)
    if out > hi:
        return float(hi)
    return out


def _norm_node(name):
    if not isinstance(name, str):
        return ""
    raw = name.strip()
    if raw in _CANON_NODES:
        return raw
    return _NODE_ALIAS.get(raw.lower().replace(" ", ""), raw)


def _feat(obj):
    try:
        return parse_card_features(obj)
    except Exception:
        return None


def _powers_of(entity):
    names = []
    if not isinstance(entity, dict):
        return names
    powers = entity.get("powers")
    if powers is None:
        powers = entity.get("statuses")
    if isinstance(powers, dict):
        powers = list(powers.values())
    if not isinstance(powers, (list, tuple)):
        return names
    for item in powers:
        if isinstance(item, dict):
            for key in ("id", "name", "powerId", "modelId", "title"):
                val = item.get(key)
                if isinstance(val, str):
                    names.append(val.lower())
        elif isinstance(item, str):
            names.append(item.lower())
    return names


def _has_power(entity, needle):
    needle = needle.lower()
    for name in _powers_of(entity):
        if needle in name:
            return True
    return False


def _enemy_danger(enemy):
    if not isinstance(enemy, dict):
        return 0.0
    try:
        dmg = _num(enemy_incoming_damage(enemy), 0.0)
    except Exception:
        dmg = 0.0
    return dmg * 1.6 + _num(enemy.get("hp"), 0.0) * 0.12


class IroncladA0Bot(BaseArenaBot):
    """Bruiser plan: trade HP for tempo, convert Vulnerable + Strength into lethal."""

    def __init__(self) -> None:
        try:
            super().__init__()
        except Exception:
            pass
        self._reset_state()

    # -- per-run state ------------------------------------------------------
    def _reset_state(self) -> None:
        self._skipped_card_rewards = set()
        self._attempts = {}
        self._event_last = None

    def on_run_start(self, seed: str) -> None:
        self._reset_state()

    # -- action plumbing ----------------------------------------------------
    def _legal(self, observation):
        rows = (
            observation.get("legalActions") if isinstance(observation, dict) else None
        )
        if not isinstance(rows, list):
            return []
        out = []
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("actionId"), int):
                out.append(row)
        return out

    def _rank(self, actions, scores):
        return sorted(
            actions,
            key=lambda a: (
                -_clamp(_num(scores.get(a.get("actionId")), 0.0)),
                _num(a.get("actionId"), 0.0),
            ),
        )

    def _finish(self, ranked, scores, summary):
        top = ranked[:3]
        scored = [
            (a, float(_clamp(_num(scores.get(a.get("actionId")), 0.0)))) for a in top
        ]
        return choose_action(ranked[0], summary=summary, scored=scored)

    def _generic(self, observation, summary):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "无可用行动，安全兜底")
        scores = {}
        for a in actions:
            kind = str(a.get("kind") or "")
            scores[a.get("actionId")] = (
                2.5
                if kind
                in (
                    "act_proceed",
                    "treasure_open",
                    "reward_take",
                    "map_go",
                    "shop_leave",
                )
                else 1.0
            )
        ranked = self._rank(actions, scores)
        return self._finish(ranked, scores, summary)

    # ------------------------------------------------------------------
    # selection screens
    # ------------------------------------------------------------------
    def decide_selection(self, observation, scope=None):
        try:
            return self._selection(observation, scope)
        except Exception:
            return safe_fallback_decision(observation, "选择界面异常兜底")

    def _selection(self, observation, scope=None):
        if not isinstance(scope, dict):
            scope = (
                observation.get("selectionScope")
                if isinstance(observation, dict)
                else None
            )
        if not isinstance(scope, dict):
            return safe_fallback_decision(observation, "缺少选择上下文")
        candidates = scope.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            return safe_fallback_decision(observation, "选择界面无候选")

        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:
            intent = ""
        prompt = str(scope.get("prompt") or "")
        blob = (intent + " " + prompt).lower()
        negative = any(
            key in blob
            for key in (
                "remove",
                "discard",
                "exhaust",
                "transform",
                "sacrifice",
                "lose",
                "移除",
                "弃置",
                "弃",
                "消耗",
                "变化",
                "失去",
            )
        )

        scored = []
        for cand in candidates:
            if not isinstance(cand, dict):
                continue
            idx = cand.get("index")
            if not isinstance(idx, int):
                continue
            feat = _feat(cand)
            base = self._card_static_score(feat, 0)
            is_junk = bool(
                feat is not None and getattr(feat, "is_curse_or_status", False)
            )
            if negative:
                val = -base
                if is_junk:
                    val += 120.0
            else:
                val = base
                if is_junk:
                    val = -30.0
            scored.append((idx, val))

        if not scored:
            return safe_fallback_decision(observation, "选择界面无法评分")

        scored.sort(key=lambda item: (-item[1], item[0]))
        ranked = [pair[0] for pair in scored]

        min_n = int(_num(scope.get("min"), 0))
        allow_empty = bool(scope.get("allowEmpty"))
        cancelable = bool(scope.get("cancelable"))
        prefer_min = not (min_n <= 0 and not allow_empty)
        prefer_cancel = bool(allow_empty and cancelable and scored[0][1] < 0.5)

        return make_selection_decision(
            scope,
            ranked,
            prefer_cancel=prefer_cancel,
            prefer_min=prefer_min,
            summary="按当前目标收益排序选取",
        )

    # ------------------------------------------------------------------
    # combat
    # ------------------------------------------------------------------
    def decide_combat(self, observation):
        try:
            return self._combat(observation)
        except Exception:
            return safe_fallback_decision(observation, "战斗决策异常兜底")

    def _combat(self, observation):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "战斗中没有可用行动")

        raw_player = None
        if isinstance(ctx.observation, dict):
            raw_player = ctx.observation.get("player")
        player = raw_player if isinstance(raw_player, dict) else {}

        enemies = [e for e in (ctx.living_enemies or ()) if isinstance(e, dict)]

        try:
            incoming = _num(total_incoming_damage(enemies), 0.0)
        except Exception:
            incoming = 0.0
        try:
            unblocked = _num(unblocked_damage(player, enemies), 0.0)
        except Exception:
            unblocked = max(0.0, incoming - _num(ctx.block, 0.0))

        scores = {}
        play_scores = []
        lethal_available = False

        for act in actions:
            aid = act.get("actionId")
            kind = act.get("kind")
            if kind == "play_card":
                value, lethal = self._score_play(ctx, act, enemies, incoming, unblocked)
                scores[aid] = value
                play_scores.append(value)
                if lethal:
                    lethal_available = True
            elif kind == "use_potion":
                scores[aid] = self._score_potion(ctx, act, enemies, unblocked)
            elif kind == "drop_potion":
                scores[aid] = -80.0
            elif kind == "end_turn":
                continue
            else:
                scores[aid] = 0.0

        best_play = max(play_scores) if play_scores else -1e9
        has_good_play = best_play > 1.0
        if lethal_available and has_good_play:
            end_score = -45.0
        elif not has_good_play:
            end_score = 14.0
        else:
            end_score = max(0.5, 6.5 - best_play * 0.3)

        for act in actions:
            if act.get("kind") == "end_turn":
                scores[act.get("actionId")] = end_score

        ranked = self._rank(actions, scores)
        return self._finish(ranked, scores, self._combat_summary(ctx, ranked[0]))

    def _score_play(self, ctx, action, enemies, incoming, unblocked):
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = None
        if not isinstance(card, dict):
            return (-6.0, False)
        feat = _feat(card)
        if feat is None:
            return (0.0, False)
        if getattr(feat, "is_curse_or_status", False) or getattr(
            feat, "unplayable", False
        ):
            return (-60.0, False)

        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None
        if not isinstance(target, dict):
            target = None

        score = 0.0
        damage = _num(getattr(feat, "total_damage", 0), 0.0)
        multiplier = (
            1.5 if (target is not None and _has_power(target, "vulnerable")) else 1.0
        )
        eff_damage = damage * multiplier
        lethal = False

        if target is not None and damage > 0.0:
            ehp = _num(effective_hp(target), 0.0)
            if ehp > 0.0 and eff_damage >= ehp:
                lethal = True

        if eff_damage > 0.0:
            score += min(eff_damage, 40.0)
            if lethal:
                score += 55.0 + _enemy_danger(target)
            if getattr(feat, "is_aoe", False) and len(enemies) > 1:
                splash = 0.0
                for other in enemies:
                    if other is target:
                        continue
                    splash += eff_damage
                score += min(splash, 30.0) * 0.55

        block = _num(getattr(feat, "block", 0), 0.0)
        if block > 0.0:
            useful = min(block, max(unblocked, 0.0))
            score += useful * 1.05 + (block - useful) * 0.3

        heal = _num(getattr(feat, "heal", 0), 0.0)
        if heal > 0.0:
            score += min(heal, 20.0) * (1.3 if _num(ctx.hp_ratio, 1.0) < 0.4 else 0.6)

        score += _num(getattr(feat, "draw", 0), 0.0) * 1.8
        score += _num(getattr(feat, "energy_gain", 0), 0.0) * 3.5
        score += _num(getattr(feat, "star_gain", 0), 0.0) * 0.8
        score += _num(getattr(feat, "apply_vulnerable", 0), 0.0) * (
            2.2 if target is not None else 1.5
        )
        score += _num(getattr(feat, "apply_weak", 0), 0.0) * (
            2.0 if incoming > 0.0 else 1.0
        )
        score += _num(getattr(feat, "apply_poison", 0), 0.0) * 1.6
        score += _num(getattr(feat, "gain_strength", 0), 0.0) * 2.8
        score += _num(getattr(feat, "gain_dexterity", 0), 0.0) * 2.2
        score += _num(getattr(feat, "gain_focus", 0), 0.0) * 2.0

        if getattr(feat, "is_x_cost", False):
            cost = _num(ctx.energy, 0.0)
        else:
            cost = _num(getattr(feat, "energy_cost", 0), 0.0)
            if cost < 0:
                cost = 0.0
        score -= cost * 0.4
        if getattr(feat, "exhausts", False):
            score -= 0.8

        return (score, lethal)

    def _find_potion(self, ctx, action):
        params = action.get("params") if isinstance(action.get("params"), dict) else {}
        handle = params.get("potionHandle") or params.get("handle")
        pid = params.get("potionId") or params.get("id")
        slot = params.get("slot")
        if slot is None:
            slot = params.get("index")
        for potion in ctx.potions or ():
            if not isinstance(potion, dict):
                continue
            if handle and potion.get("handle") == handle:
                return potion
            if pid and potion.get("id") == pid:
                return potion
        if slot is not None:
            for potion in ctx.potions or ():
                if isinstance(potion, dict) and potion.get("slot") == slot:
                    return potion
        return None

    def _score_potion(self, ctx, action, enemies, unblocked):
        potion = self._find_potion(ctx, action)
        if not isinstance(potion, dict):
            return -6.0
        desc = str(potion.get("renderedDesc") or potion.get("description") or "")
        score = -6.0
        eff = None
        if desc:
            try:
                eff = parse_effect_text(desc)
            except Exception:
                eff = None
        if eff is not None:
            dmg = _num(getattr(eff, "damage", 0), 0.0)
            score += dmg * 0.9
            score += _num(getattr(eff, "block", 0), 0.0) * (
                0.9 if unblocked > 0.0 else 0.3
            )
            score += _num(getattr(eff, "heal", 0), 0.0) * (
                1.2 if _num(ctx.hp_ratio, 1.0) < 0.45 else 0.4
            )
            score += _num(getattr(eff, "energy_gain", 0), 0.0) * 3.0
            score += _num(getattr(eff, "draw", 0), 0.0) * 1.5
            score += _num(getattr(eff, "obtain_card", 0), 0.0) * 2.0
            score += _num(getattr(eff, "max_hp_gain", 0), 0.0) * 2.0
            score -= _num(getattr(eff, "hp_loss", 0), 0.0) * 1.0
            score -= _num(getattr(eff, "curse_risk", 0), 0.0) * 8.0
            if dmg > 0.0 and enemies:
                weakest = min(enemies, key=lambda e: _num(effective_hp(e), 1e9))
                if dmg >= _num(effective_hp(weakest), 1e9):
                    score += 20.0
        return score

    def _combat_summary(self, ctx, action):
        kind = action.get("kind")
        if kind == "play_card":
            name = "卡牌"
            try:
                card = card_for_action(ctx, action)
                if isinstance(card, dict):
                    name = str(card.get("name") or name)
            except Exception:
                pass
            return f"打出「{name}」以最大化当前节奏收益"
        if kind == "end_turn":
            return "结束回合，等待更有利的手牌"
        if kind == "use_potion":
            return "使用药水化解当前威胁"
        if kind == "drop_potion":
            return "清理多余药水腾出槽位"
        return "保持当前行动"

    # ------------------------------------------------------------------
    # card reward / reward screens
    # ------------------------------------------------------------------
    def decide_card_reward(self, observation):
        try:
            return self._card_reward(observation)
        except Exception:
            return safe_fallback_decision(observation, "选牌界面异常兜底")

    def _card_reward(self, observation):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "选牌界面无可用选项")

        key = (_num(ctx.act_index, 0), _num(ctx.total_floor, 0))
        deck_size = len(ctx.master_deck or ())
        scores = {}

        for act in actions:
            aid = act.get("actionId")
            kind = act.get("kind")
            params = act.get("params") if isinstance(act.get("params"), dict) else {}
            if kind == "card_take":
                try:
                    card = card_for_action(ctx, act)
                except Exception:
                    card = None
                if not isinstance(card, dict):
                    card = params
                scores[aid] = self._card_static_score(_feat(card), deck_size)
            elif kind == "card_alternative":
                try:
                    tag = str(classify_card_alternative(act) or "").lower()
                except Exception:
                    tag = ""
                scores[aid] = 3.2 if tag == "skip" else 0.5
            elif kind == "reward_skip":
                scores[aid] = 3.2
            else:
                scores[aid] = 0.0

        ranked = self._rank(actions, scores)
        chosen = ranked[0]
        if self._is_card_skip(chosen):
            self._skipped_card_rewards.add(key)
            summary = "跳过本次卡牌奖励，保持牌组浓度"
        else:
            summary = "选取高价值卡牌强化牌组"
        return self._finish(ranked, scores, summary)

    def decide_reward(self, observation):
        try:
            return self._reward(observation)
        except Exception:
            return safe_fallback_decision(observation, "奖励界面异常兜底")

    def _reward(self, observation):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "奖励界面无可用选项")

        key = (_num(ctx.act_index, 0), _num(ctx.total_floor, 0))
        skipped_before = key in self._skipped_card_rewards
        scores = {}

        for act in actions:
            aid = act.get("actionId")
            kind = act.get("kind")
            params = act.get("params") if isinstance(act.get("params"), dict) else {}
            if kind == "reward_take":
                rtype = str(
                    params.get("type")
                    or params.get("rewardType")
                    or params.get("reward")
                    or ""
                ).lower()
                if "gold" in rtype:
                    value = 6.0
                elif "relic" in rtype:
                    value = 9.0
                elif "potion" in rtype:
                    value = 5.0 if ctx.open_potion_slots else 0.5
                elif "card" in rtype:
                    value = -60.0 if skipped_before else 7.0
                else:
                    value = 4.0
                scores[aid] = value
            elif kind == "reward_skip":
                scores[aid] = 2.0
            elif kind == "card_take":
                try:
                    card = card_for_action(ctx, act)
                except Exception:
                    card = None
                if not isinstance(card, dict):
                    card = params
                scores[aid] = self._card_static_score(
                    _feat(card), len(ctx.master_deck or ())
                )
            elif kind == "card_alternative":
                try:
                    tag = str(classify_card_alternative(act) or "").lower()
                except Exception:
                    tag = ""
                scores[aid] = 3.2 if tag == "skip" else 0.0
            else:
                scores[aid] = 0.0

        ranked = self._rank(actions, scores)
        chosen = ranked[0]
        if self._is_card_skip(chosen):
            self._skipped_card_rewards.add(key)
        return self._finish(ranked, scores, "领取奖励并保持牌组精简")

    def _is_card_skip(self, action):
        kind = action.get("kind")
        if kind == "reward_skip":
            return True
        if kind == "card_alternative":
            try:
                return str(classify_card_alternative(action) or "").lower() == "skip"
            except Exception:
                return False
        return False

    def _card_static_score(self, feat, deck_size):
        if feat is None:
            return 0.0
        if getattr(feat, "is_curse_or_status", False):
            return -25.0
        score = 0.0
        score += min(_num(getattr(feat, "total_damage", 0), 0.0), 24.0) * 0.42
        score += min(_num(getattr(feat, "block", 0), 0.0), 18.0) * 0.30
        score += _num(getattr(feat, "draw", 0), 0.0) * 2.2
        score += _num(getattr(feat, "energy_gain", 0), 0.0) * 4.0
        score += _num(getattr(feat, "gain_strength", 0), 0.0) * 2.8
        score += _num(getattr(feat, "gain_dexterity", 0), 0.0) * 2.0
        score += _num(getattr(feat, "gain_focus", 0), 0.0) * 2.0
        score += (
            _num(getattr(feat, "apply_vulnerable", 0), 0.0)
            + _num(getattr(feat, "apply_weak", 0), 0.0)
        ) * 1.6
        score += _num(getattr(feat, "apply_poison", 0), 0.0) * 1.3

        rarity = str(getattr(feat, "rarity", "") or "").lower()
        if "rare" in rarity:
            score += 3.5
        elif "uncommon" in rarity:
            score += 1.6
        elif "basic" in rarity or "starter" in rarity:
            score -= 2.5

        if getattr(feat, "upgraded", False):
            score += 1.0
        card_type = str(getattr(feat, "card_type", "") or "").lower()
        if "power" in card_type:
            score += 2.0

        cost = _num(getattr(feat, "energy_cost", 0), 0.0)
        if cost <= 0.0 and not getattr(feat, "is_x_cost", False):
            score += 1.5
        else:
            score -= cost * 0.3

        if deck_size > 22:
            score -= (deck_size - 22) * 0.12
        return score

    # ------------------------------------------------------------------
    # map routing
    # ------------------------------------------------------------------
    def decide_map(self, observation):
        try:
            return self._map(observation)
        except Exception:
            return safe_fallback_decision(observation, "地图界面异常兜底")

    def _map_weights(self, ctx):
        hp = _num(ctx.hp_ratio, 1.0)
        weights = {
            "Monster": 0.9,
            "Elite": 1.3,
            "RestSite": 1.1,
            "Shop": 0.8,
            "Treasure": 1.2,
            "Unknown": 1.0,
            "Boss": 0.2,
            "SecondBoss": 0.2,
        }
        if hp < 0.4:
            weights.update(
                {
                    "RestSite": 2.6,
                    "Elite": 0.1,
                    "Shop": 1.3,
                    "Monster": 0.5,
                    "Unknown": 0.7,
                }
            )
        elif hp < 0.6:
            weights.update({"RestSite": 1.8, "Elite": 0.55, "Unknown": 0.9})
        elif hp > 0.85:
            weights.update({"Elite": 1.8, "RestSite": 0.9})
        if _num(ctx.gold, 0.0) >= 160.0:
            weights["Shop"] = max(weights["Shop"], 1.5)
        return weights

    def _map(self, observation):
        ctx = extract_context(observation)
        actions = [a for a in self._legal(observation) if a.get("kind") == "map_go"]
        if not actions:
            return self._generic(observation, "沿当前路线推进")

        weights = self._map_weights(ctx)
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        scores = {}
        for act in actions:
            aid = act.get("actionId")
            params = act.get("params") if isinstance(act.get("params"), dict) else {}
            value = 0.0

            if graph is not None:
                try:
                    value = _num(
                        graph.best_path_score(
                            int(_num(params.get("col"), 0)),
                            int(_num(params.get("row"), 0)),
                            weights,
                        ),
                        0.0,
                    )
                except Exception:
                    value = 0.0

            node = _norm_node(params.get("type"))
            value += weights.get(node, 0.8) * 0.8
            scores[aid] = value

        ranked = self._rank(actions, scores)
        return self._finish(ranked, scores, "按可达路径收益选择下一节点")

    # ------------------------------------------------------------------
    # shop
    # ------------------------------------------------------------------
    def _removable_count(self, ctx):
        count = 0
        for card in ctx.master_deck or ():
            if not isinstance(card, dict):
                continue
            cid = str(card.get("id") or "").upper()
            if "STRIKE" in cid or "DEFEND" in cid:
                count += 1
        return count

    def decide_shop(self, observation):
        try:
            return self._shop(observation)
        except Exception:
            return safe_fallback_decision(observation, "商店界面异常兜底")

    def _shop(self, observation):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "商店界面无可用选项")

        removables = self._removable_count(ctx)
        gold = _num(ctx.gold, 0.0)
        scores = {}

        for act in actions:
            aid = act.get("actionId")
            kind = act.get("kind")
            params = act.get("params") if isinstance(act.get("params"), dict) else {}

            if kind == "shop_leave":
                scores[aid] = 2.5
                continue
            if kind != "shop_buy":
                scores[aid] = 0.0
                continue

            entry = str(params.get("entryType") or params.get("type") or "").lower()
            cost = _num(
                params.get("cost") or params.get("price") or params.get("goldCost"), 0.0
            )
            if cost > gold:
                scores[aid] = -100.0
                continue

            if entry == "relic":
                value = 13.0 - cost * 0.02
            elif entry == "card_removal":
                value = (13.0 if removables > 0 else 1.0) - cost * 0.015
            elif entry == "potion":
                value = 5.0 if ctx.open_potion_slots else -12.0
            elif entry == "card":
                try:
                    card = card_for_action(ctx, act)
                except Exception:
                    card = None
                if not isinstance(card, dict):
                    card = params
                value = self._card_static_score(_feat(card), len(ctx.master_deck or ()))
                if value < 4.5:
                    value -= 6.0
                value -= cost * 0.02
            else:
                value = 2.0

            handle = params.get("handle") or params.get("id") or aid
            key = f"shop:{_num(ctx.act_index, 0)}:{_num(ctx.total_floor, 0)}:{handle}"
            if self._attempts.get(key, 0) > 0:
                value = -100.0
            scores[aid] = value

        ranked = self._rank(actions, scores)
        chosen = ranked[0]
        if chosen.get("kind") == "shop_buy":
            params = (
                chosen.get("params") if isinstance(chosen.get("params"), dict) else {}
            )
            handle = params.get("handle") or params.get("id") or chosen.get("actionId")
            key = f"shop:{_num(ctx.act_index, 0)}:{_num(ctx.total_floor, 0)}:{handle}"
            self._attempts[key] = self._attempts.get(key, 0) + 1
        return self._finish(ranked, scores, "优先购买高价值遗物或删牌服务")

    # ------------------------------------------------------------------
    # rest site
    # ------------------------------------------------------------------
    def decide_rest(self, observation):
        try:
            return self._rest(observation)
        except Exception:
            return safe_fallback_decision(observation, "营火界面异常兜底")

    def _rest(self, observation):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "营火界面无可用选项")

        missing = max(0.0, _num(ctx.max_hp, 0.0) - _num(ctx.hp, 0.0))
        hp_ratio = _num(ctx.hp_ratio, 1.0)
        upgradable = 0
        for card in ctx.master_deck or ():
            if isinstance(card, dict) and _num(card.get("upgrade"), 0) == 0:
                upgradable += 1

        heal_score = min(missing, 50.0) * 0.55
        if hp_ratio < 0.45:
            heal_score += 10.0
        elif hp_ratio > 0.8:
            heal_score -= 6.0

        smith_score = 9.5 if upgradable > 0 else 1.0
        if hp_ratio > 0.85:
            smith_score += 4.0
        if hp_ratio < 0.35:
            smith_score -= 8.0

        scores = {}
        for act in actions:
            aid = act.get("actionId")
            params = act.get("params") if isinstance(act.get("params"), dict) else {}
            try:
                tag = str(classify_rest_action(act) or "").lower()
            except Exception:
                tag = ""
            text = " ".join(
                str(params.get(key) or "")
                for key in (
                    "id",
                    "name",
                    "title",
                    "option",
                    "renderedDesc",
                    "description",
                    "type",
                )
            ).lower()
            blob = tag + " " + text
            if any(k in blob for k in ("smith", "upgrade", "锻造", "升级", "强化")):
                scores[aid] = smith_score
            elif any(
                k in blob for k in ("rest", "heal", "sleep", "休息", "回复", "治疗")
            ):
                scores[aid] = heal_score
            else:
                scores[aid] = 2.0

        ranked = self._rank(actions, scores)
        return self._finish(ranked, scores, "按血量安全线决定休息或锻牌")

    # ------------------------------------------------------------------
    # events
    # ------------------------------------------------------------------
    def decide_event(self, observation):
        try:
            return self._event(observation)
        except Exception:
            return safe_fallback_decision(observation, "事件界面异常兜底")

    def _event(self, observation):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "事件界面无可用选项")

        signature = (
            _num(ctx.act_index, 0),
            _num(ctx.total_floor, 0),
            str(ctx.encounter_id or ""),
        )
        last = self._event_last
        scores = {}

        for act in actions:
            aid = act.get("actionId")
            params = act.get("params") if isinstance(act.get("params"), dict) else {}
            text = " ".join(
                str(params.get(key) or "")
                for key in ("renderedDesc", "description", "title", "name", "text")
            )
            value = 1.0
            eff = None
            if text:
                try:
                    eff = parse_effect_text(text)
                except Exception:
                    eff = None
            if eff is not None:
                value += _num(getattr(eff, "max_hp_gain", 0), 0.0) * 3.0
                value += _num(getattr(eff, "heal", 0), 0.0) * 0.7
                value += _num(getattr(eff, "gold_gain", 0), 0.0) * 0.35
                value += _num(getattr(eff, "obtain_relic", 0), 0.0) * 8.0
                value += _num(getattr(eff, "obtain_potion", 0), 0.0) * 3.0
                value += _num(getattr(eff, "obtain_card", 0), 0.0) * 2.0
                value += _num(getattr(eff, "upgrade_card", 0), 0.0) * 5.0
                value += _num(getattr(eff, "remove_card", 0), 0.0) * 6.0
                value -= _num(getattr(eff, "hp_loss", 0), 0.0) * 0.9
                value -= _num(getattr(eff, "gold_loss", 0), 0.0) * 0.35
                value -= _num(getattr(eff, "curse_risk", 0), 0.0) * 9.0
                value -= _num(getattr(eff, "max_hp_loss", 0), 0.0) * 3.0

            low = text.lower()
            if any(k in low for k in ("leave", "ignore", "离开", "转身")):
                value = max(value, 1.5)

            choice_id = params.get("index")
            if choice_id is None:
                choice_id = params.get("id")
            if choice_id is None:
                choice_id = aid
            choice_key = f"{signature}:{choice_id}"

            if (
                last is not None
                and last[0] == signature
                and last[1] == choice_key
                and last[2] >= 2
            ):
                value = -100.0

            scores[aid] = value

        ranked = self._rank(actions, scores)
        chosen = ranked[0]
        params = chosen.get("params") if isinstance(chosen.get("params"), dict) else {}
        choice_id = params.get("index")
        if choice_id is None:
            choice_id = params.get("id")
        if choice_id is None:
            choice_id = chosen.get("actionId")
        choice_key = f"{signature}:{choice_id}"
        repeat = 1
        if last is not None and last[0] == signature and last[1] == choice_key:
            repeat = last[2] + 1
        self._event_last = (signature, choice_key, repeat)

        return self._finish(ranked, scores, "选择收益与风险平衡的事件选项")

    # ------------------------------------------------------------------
    # treasure / act / other
    # ------------------------------------------------------------------
    def decide_treasure(self, observation):
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "宝箱界面无可用选项")
            scores = {}
            for act in actions:
                scores[act.get("actionId")] = (
                    10.0 if act.get("kind") == "treasure_open" else 1.0
                )
            ranked = self._rank(actions, scores)
            return self._finish(ranked, scores, "开启宝箱获取遗物")
        except Exception:
            return safe_fallback_decision(observation, "宝箱界面异常兜底")

    def decide_act(self, observation):
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, "幕间界面无可用选项")
            scores = {}
            for act in actions:
                scores[act.get("actionId")] = (
                    10.0 if act.get("kind") == "act_proceed" else 1.0
                )
            ranked = self._rank(actions, scores)
            return self._finish(ranked, scores, "推进到下一幕")
        except Exception:
            return safe_fallback_decision(observation, "幕间界面异常兜底")

    def decide_other(self, observation):
        try:
            return self._generic(observation, "按常规优先级处理当前界面")
        except Exception:
            return safe_fallback_decision(observation, "通用界面异常兜底")


ALGORITHMS = {
    "ironclad_a0_glm_5_3": (
        lambda params: IroncladA0Bot(),
        {
            "display_name": "铁甲A0 · GLM-5.3",
            "family": "Ironclad-A0",
            "color": "#34d399",
            "version": "1.0.0",
            "description": "铁甲战士 A0 节奏型机器人：以脆弱+力量滚雪球，按血量安全线规划精英与营火路线。",
        },
    ),
}
