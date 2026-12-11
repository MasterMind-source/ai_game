"""愚者 A0 机器人 —— DeepSeek-Flash 启发式策略。

角色：FOOL（愚者），升华：0。
起手遗物：Song Bow（歌之弓）。
战斗经济：以「低费高效 + 关键格挡」为核心，优先建立力量/敏捷/专注等成长，
          在 Song Bow 的排序与连携基础上最大化每点能量的产出。
成长路线：早期优先拿能力牌与永久增益，中期补足格挡密度，后期堆叠输出上限。
路线偏好：血量健康时主动吃精英换取遗物，血量偏低时绕行休息点与商店。
治疗/移除：低血量优先休息，卡组出现诅咒或基础牌比例过高时优先删牌。
消耗品策略：仅在致命阈值或关键节奏点使用药水，避免无谓浪费。
选择界面意图：按提示词区分「弃置/移除」（先出最差牌）与「升级/复制/获得」（先出最好牌）。
"""

from __future__ import annotations

import math

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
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
    unblocked_damage,
)

_MAX_CANDIDATES = 3


def _finite(value, default=0.0):
    """把任意输入安全地转成有限浮点数。"""
    try:
        out = float(value)
    except Exception:
        return default
    if not math.isfinite(out):
        return default
    return out


class FoolA0Bot(BaseArenaBot):
    """愚者 A0：Song Bow 起手，节奏压制 + 稳健发育。"""

    MAX_CANDIDATES = _MAX_CANDIDATES

    # ------------------------------------------------------------------
    # 运行期状态
    # ------------------------------------------------------------------
    def _state(self):
        st = getattr(self, "_fool_state", None)
        if not isinstance(st, dict):
            st = {
                "seed": "",
                "skipped_card_rewards": set(),
                "screen_attempts": {},
            }
            self._fool_state = st
        return st

    def on_run_start(self, seed: str) -> None:
        self._fool_state = {
            "seed": str(seed or ""),
            "skipped_card_rewards": set(),
            "screen_attempts": {},
        }

    # ------------------------------------------------------------------
    # 通用选择器
    # ------------------------------------------------------------------
    def _choose(
        self, observation, actions, score_fn, summary, thinking="", on_best=None
    ):
        legal = []
        seen = set()
        for action in actions or []:
            try:
                aid = int(action.get("actionId"))
            except Exception:
                continue
            if aid in seen:
                continue
            seen.add(aid)
            legal.append(action)
        if not legal:
            return self._safe(observation, "没有合法行动")

        scored = []
        for action in legal:
            try:
                raw = score_fn(action)
            except Exception:
                raw = 0.0
            scored.append((action, _finite(raw)))
        scored.sort(key=lambda item: (-item[1], int(item[0].get("actionId") or 0)))

        limit = (
            self.MAX_CANDIDATES if len(scored) >= self.MAX_CANDIDATES else len(scored)
        )
        top = scored[:limit]
        best = top[0][0]

        if on_best is not None:
            try:
                on_best(best, scored)
            except Exception:
                pass

        try:
            return choose_action(best, summary=summary, thinking=thinking, scored=top)
        except Exception:
            return self._safe(observation, summary)

    def _safe(self, observation, reason):
        actions = []
        try:
            actions = list((observation or {}).get("legalActions") or [])
        except Exception:
            actions = []
        if actions:
            try:
                decision = self._choose(observation, actions, lambda a: 0.0, reason)
                if decision is not None:
                    return decision
            except Exception:
                pass
        try:
            return safe_fallback_decision(observation or {}, reason)
        except Exception:
            pass
        try:
            return safe_fallback_decision({}, reason)
        except Exception:
            pass
        return AgentDecision(
            action_id=None,
            indices=None,
            cancel=True,
            thinking="",
            summary=reason,
        )

    # ------------------------------------------------------------------
    # 卡组分析
    # ------------------------------------------------------------------
    def _deck_profile(self, ctx):
        try:
            deck = list(ctx.master_deck or [])
        except Exception:
            deck = []

        total = 0
        attacks = 0
        skills = 0
        powers = 0
        block_cards = 0
        scaling = 0
        curses = 0
        basics = 0
        upgradable = 0

        for card in deck:
            try:
                feats = parse_card_features(card)
            except Exception:
                continue
            total += 1
            if feats.is_curse_or_status:
                curses += 1
            card_type = str(feats.card_type or "").lower()
            if "attack" in card_type:
                attacks += 1
            elif "skill" in card_type:
                skills += 1
            elif "power" in card_type:
                powers += 1
            if _finite(feats.block) > 0:
                block_cards += 1
            if (
                _finite(feats.gain_strength)
                or _finite(feats.gain_dexterity)
                or _finite(feats.gain_focus)
            ):
                scaling += 1
            if str(feats.rarity or "").lower() == "basic":
                basics += 1
            if not feats.upgraded:
                upgradable += 1

        total = max(total, 1)
        return {
            "total": total,
            "attacks": attacks,
            "skills": skills,
            "powers": powers,
            "block_cards": block_cards,
            "scaling": scaling,
            "curses": curses,
            "basics": basics,
            "upgradable": upgradable,
            "block_ratio": block_cards / total,
            "scaling_ratio": scaling / total,
            "basic_ratio": basics / total,
        }

    def _deck_needs_removal(self, profile):
        return profile["curses"] > 0 or profile["basic_ratio"] > 0.28

    def _card_value(self, card, profile):
        if not card:
            return -5.0
        try:
            feats = parse_card_features(card)
        except Exception:
            return 0.0
        if feats.is_curse_or_status:
            return -12.0

        rarity = str(feats.rarity or "").lower()
        value = {
            "rare": 8.0,
            "uncommon": 4.5,
            "common": 1.8,
            "basic": 0.2,
            "special": 6.0,
        }.get(rarity, 1.5)

        value += _finite(feats.total_damage) * 0.42
        value += _finite(feats.block) * 0.34
        value += _finite(feats.heal) * 0.6
        value += _finite(feats.draw) * 2.2
        value += _finite(feats.energy_gain) * 4.5
        value += _finite(feats.star_gain) * 0.6
        value += _finite(feats.apply_vulnerable) * 1.4
        value += _finite(feats.apply_weak) * 1.2
        value += _finite(feats.apply_poison) * 1.5
        value += _finite(feats.gain_strength) * 2.8
        value += _finite(feats.gain_dexterity) * 2.4
        value += _finite(feats.gain_focus) * 3.0
        if feats.is_aoe:
            value += 1.5
        if feats.is_x_cost:
            value += 1.2
        if feats.exhausts:
            value -= 0.8
        if feats.ethereal:
            value -= 1.2
        if feats.unplayable:
            value -= 8.0
        if feats.upgraded:
            value += 0.8

        card_type = str(feats.card_type or "").lower()
        if "power" in card_type:
            value += 2.2
        cost = _finite(feats.energy_cost)
        if cost >= 3:
            value -= (cost - 2) * 0.8

        if profile:
            if profile["block_ratio"] < 0.14 and _finite(feats.block) > 0:
                value += 2.4
            if profile["scaling_ratio"] < 0.08 and (
                "power" in card_type
                or _finite(feats.gain_strength)
                or _finite(feats.gain_dexterity)
                or _finite(feats.gain_focus)
            ):
                value += 3.0
            if profile["attacks"] * 2 < profile["total"] and "attack" in card_type:
                value += 1.5
        return value

    def _candidate_value(self, candidate, profile):
        try:
            bundle = candidate.get("cards")
        except Exception:
            bundle = None
        if isinstance(bundle, (list, tuple)) and bundle:
            values = [self._card_value(card, profile) for card in bundle]
            return (sum(values) / max(1, len(values))) + 0.5 * len(values)

        try:
            return self._card_value(candidate, profile)
        except Exception:
            pass

        text = ""
        try:
            text = " ".join(
                str(candidate.get(key) or "")
                for key in ("name", "renderedDesc", "description", "title")
            )
        except Exception:
            text = ""
        try:
            effect = parse_effect_text(text)
        except Exception:
            return 0.0
        return (
            _finite(effect.damage) * 0.2
            + _finite(effect.block) * 0.2
            + _finite(effect.heal) * 0.8
            + _finite(effect.max_hp_gain) * 3.0
            + _finite(effect.obtain_relic) * 10.0
            + _finite(effect.gold_gain) * 0.05
            - _finite(effect.curse_risk) * 5.0
        )

    # ------------------------------------------------------------------
    # 选择界面
    # ------------------------------------------------------------------
    def decide_selection(self, observation, scope):
        try:
            return self._decide_selection(observation, scope)
        except Exception:
            return self._selection_fallback(scope)

    def _selection_fallback(self, scope):
        try:
            candidates = list((scope or {}).get("candidates") or [])
            indices = []
            for cand in candidates:
                try:
                    indices.append(int(cand.get("index")))
                except Exception:
                    continue
            return make_selection_decision(
                scope or {},
                indices,
                prefer_cancel=False,
                prefer_min=True,
                summary="安全选择：按候选原顺序",
            )
        except Exception:
            try:
                return make_selection_decision(
                    {}, [], prefer_cancel=True, summary="安全跳过"
                )
            except Exception:
                return AgentDecision(
                    action_id=None,
                    indices=None,
                    cancel=True,
                    thinking="",
                    summary="安全跳过",
                )

    def _decide_selection(self, observation, scope):
        scope = scope or {}
        try:
            candidates = list(scope.get("candidates") or [])
        except Exception:
            candidates = []
        if not candidates:
            return make_selection_decision(
                scope, [], prefer_cancel=True, summary="无候选，直接跳过"
            )

        prompt = ""
        try:
            prompt = str(scope.get("prompt") or "")
        except Exception:
            prompt = ""
        intent = ""
        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:
            intent = ""
        descriptor = (prompt + " " + intent).lower()

        discard_like = any(
            key in descriptor
            for key in (
                "discard",
                "discardpile",
                "弃",
                "丢弃",
                "移除",
                "删除",
                "remove",
                "exhaust",
                "消耗",
                "失去",
            )
        )
        gain_like = any(
            key in descriptor
            for key in (
                "upgrade",
                "升级",
                "duplicate",
                "复制",
                "transform",
                "转化",
                "变化",
                "add",
                "获得",
                "obtain",
            )
        )

        profile = None
        try:
            ctx = extract_context(observation)
            profile = self._deck_profile(ctx)
        except Exception:
            profile = None

        scored = []
        for cand in candidates:
            try:
                index = int(cand.get("index"))
            except Exception:
                continue
            value = _finite(self._candidate_value(cand, profile))
            scored.append((index, value))
        if not scored:
            return make_selection_decision(
                scope, [], prefer_cancel=True, summary="无有效候选"
            )

        if discard_like and not gain_like:
            scored.sort(key=lambda item: (item[1], item[0]))
            ranked = [item[0] for item in scored]
            prefer_min = True
            label = "优先弃置/移除价值最低的牌"
        else:
            scored.sort(key=lambda item: (-item[1], item[0]))
            ranked = [item[0] for item in scored]
            prefer_min = False
            label = "优先选取价值最高的牌"

        return make_selection_decision(
            scope,
            ranked,
            prefer_cancel=False,
            prefer_min=prefer_min,
            summary=label,
            thinking=f"候选 {len(ranked)} 项，按牌面价值排序",
        )

    # ------------------------------------------------------------------
    # 战斗
    # ------------------------------------------------------------------
    def decide_combat(self, observation):
        try:
            ctx = extract_context(observation)
            actions = list(observation.get("legalActions") or [])
            if not actions:
                return self._safe(observation, "战斗中没有可用行动")

            try:
                player = observation.get("player") or {}
            except Exception:
                player = {}
            try:
                living = list(ctx.living_enemies or [])
            except Exception:
                living = []

            try:
                incoming = _finite(total_incoming_damage(living))
            except Exception:
                incoming = 0.0
            try:
                unblocked = _finite(unblocked_damage(player, living))
            except Exception:
                unblocked = incoming

            bundle = self._combat_bundle(ctx, incoming, unblocked, living)
            summary = self._combat_summary(bundle)

            def score(action):
                return self._score_combat_action(ctx, action, bundle)

            return self._choose(observation, actions, score, summary)
        except Exception:
            return self._safe(observation, "战斗决策异常，安全兜底")

    def _combat_bundle(self, ctx, incoming, unblocked, living):
        hp = _finite(getattr(ctx, "hp", 0), 1.0)
        if hp <= 0:
            hp = 1.0
        hp_ratio = _finite(getattr(ctx, "hp_ratio", 1.0), 1.0)
        energy = _finite(getattr(ctx, "energy", 0), 0.0)
        stars = _finite(getattr(ctx, "stars", 0), 0.0)
        turn = _finite(getattr(ctx, "turn", 0), 0.0)

        playable = 0
        affordable = 0
        hand_size = 0
        try:
            hand = list(ctx.hand or [])
        except Exception:
            hand = []
        for card in hand:
            hand_size += 1
            try:
                feats = parse_card_features(card)
            except Exception:
                continue
            if feats.unplayable or feats.is_curse_or_status:
                continue
            playable += 1
            cost_energy = _finite(feats.energy_cost)
            cost_star = _finite(feats.star_cost)
            if feats.is_x_cost:
                affordable += 1
            elif cost_energy <= energy and cost_star <= stars:
                affordable += 1

        return {
            "incoming": incoming,
            "unblocked": unblocked,
            "lethal": unblocked >= hp,
            "danger": unblocked >= hp * 0.5,
            "playable": playable,
            "affordable": affordable,
            "hand_size": hand_size,
            "enemies": len(living),
            "hp": hp,
            "hp_ratio": hp_ratio,
            "energy": energy,
            "stars": stars,
            "turn": turn,
        }

    def _combat_summary(self, bundle):
        if bundle["lethal"]:
            return "濒死阈值：优先格挡与治疗，阻止进入斩杀线"
        if bundle["unblocked"] > 0:
            return f"需挡下约 {int(bundle['unblocked'])} 点伤害，兼顾输出"
        if bundle["turn"] <= 2:
            return "开局铺场：优先成长与易伤，建立节奏优势"
        return "安全回合：最大化输出与增益，扩大优势"

    def _score_combat_action(self, ctx, action, bundle):
        kind = action.get("kind")
        if kind == "play_card":
            return self._score_play(ctx, action, bundle)
        if kind == "end_turn":
            return self._score_end_turn(bundle)
        if kind == "use_potion":
            return self._score_potion(action, bundle)
        if kind == "drop_potion":
            return -9.0
        if kind in ("act_proceed", "treasure_open"):
            return 3.0
        return 0.0

    def _score_end_turn(self, bundle):
        score = -2.0
        if bundle["affordable"] <= 0:
            score += 6.0
        elif bundle["affordable"] == 1:
            score -= 0.5
        if bundle["energy"] <= 0:
            score += 5.0
        if bundle["lethal"]:
            score -= 25.0
        return score

    def _score_potion(self, action, bundle):
        params = action.get("params") or {}
        desc = str(params.get("renderedDesc") or params.get("description") or "")
        low = desc.lower()
        score = 1.2
        if any(key in low for key in ("治疗", "回复", "heal", "恢复")):
            score += 8.0 if bundle["hp_ratio"] < 0.6 else 0.5
        if any(key in low for key in ("格挡", "block", "护盾", "护甲")):
            score += 5.5 if bundle["unblocked"] > 0 else 0.4
        if any(key in low for key in ("伤害", "damage", "爆炸", "火焰")):
            score += 6.0 if bundle["enemies"] > 0 else 0.0
        if any(
            key in low
            for key in (
                "力量",
                "strength",
                "敏捷",
                "dexterity",
                "能量",
                "energy",
                "抽牌",
                "draw",
            )
        ):
            score += 4.5 if bundle["turn"] <= 3 else 2.0
        if bundle["lethal"] and any(
            key in low for key in ("格挡", "block", "治疗", "回复", "heal")
        ):
            score += 6.0
        return score

    def _score_play(self, ctx, action, bundle):
        card = card_for_action(ctx, action)
        if not card:
            return -20.0
        try:
            feats = parse_card_features(card)
        except Exception:
            return 0.0
        if feats.unplayable or feats.is_curse_or_status:
            return -30.0

        score = 0.0
        incoming = bundle["incoming"]
        unblocked = bundle["unblocked"]
        enemies = bundle["enemies"]
        hp_ratio = bundle["hp_ratio"]
        turn = bundle["turn"]

        damage = _finite(feats.total_damage)
        if damage > 0:
            score += damage * 1.05
            if feats.is_aoe and enemies >= 2:
                score += damage * 0.35 * (enemies - 1)

        block = _finite(feats.block)
        if block > 0:
            need = max(0.0, unblocked)
            score += min(block, need) * 1.3
            if block > need:
                score += (block - need) * 0.2

        if feats.heal:
            score += _finite(feats.heal) * (2.0 if hp_ratio < 0.55 else 0.6)
        if feats.draw:
            score += _finite(feats.draw) * 1.8
        if feats.energy_gain:
            score += _finite(feats.energy_gain) * 5.0
        if feats.star_gain:
            score += _finite(feats.star_gain) * 0.9
        if feats.apply_vulnerable:
            score += _finite(feats.apply_vulnerable) * (2.6 if turn <= 3 else 1.2)
        if feats.apply_weak:
            score += _finite(feats.apply_weak) * (2.4 if incoming >= 10 else 1.0)
        if feats.apply_poison:
            score += _finite(feats.apply_poison) * 1.8
        if feats.gain_strength:
            score += _finite(feats.gain_strength) * (3.4 if turn <= 4 else 1.8)
        if feats.gain_dexterity:
            score += _finite(feats.gain_dexterity) * (2.8 if turn <= 4 else 1.4)
        if feats.gain_focus:
            score += _finite(feats.gain_focus) * 3.2
        if feats.is_x_cost:
            score += 2.0 + 0.5 * max(0.0, bundle["energy"])
        if feats.exhausts:
            score -= 0.6
        if feats.ethereal:
            score -= 0.8

        cost = _finite(feats.energy_cost)
        if cost > 0:
            score -= cost * 0.35
        cost_star = _finite(feats.star_cost)
        if cost_star > 0:
            score -= cost_star * 0.2

        if damage > 0:
            target = target_enemy_for_action(ctx, action)
            if target is not None:
                try:
                    if feats.can_kill(target):
                        score += 22.0
                        threat = _finite(enemy_incoming_damage(target))
                        score += min(18.0, threat * 1.4)
                except Exception:
                    pass
        return score

    # ------------------------------------------------------------------
    # 卡牌奖励
    # ------------------------------------------------------------------
    def decide_card_reward(self, observation):
        try:
            ctx = extract_context(observation)
            actions = list(observation.get("legalActions") or [])
            if not actions:
                return self._safe(observation, "卡牌奖励没有可用行动")

            profile = self._deck_profile(ctx)
            state = self._state()
            key = (ctx.act_index, ctx.total_floor)

            def score(action):
                kind = action.get("kind")
                if kind == "card_take":
                    card = card_for_action(ctx, action)
                    return self._card_value(card, profile)
                if kind == "card_alternative":
                    try:
                        label = str(classify_card_alternative(action) or "").lower()
                    except Exception:
                        label = ""
                    if "skip" in label:
                        return 0.0
                    return 0.5
                return 0.0

            def on_best(best, scored):
                if best.get("kind") != "card_alternative":
                    return
                try:
                    label = str(classify_card_alternative(best) or "").lower()
                except Exception:
                    label = ""
                if "skip" in label:
                    state["skipped_card_rewards"].add(key)

            return self._choose(
                observation,
                actions,
                score,
                "择优加入卡牌，收益不足时跳过",
                on_best=on_best,
            )
        except Exception:
            return self._safe(observation, "卡牌奖励异常，安全兜底")

    # ------------------------------------------------------------------
    # 通用奖励
    # ------------------------------------------------------------------
    def decide_reward(self, observation):
        try:
            ctx = extract_context(observation)
            actions = list(observation.get("legalActions") or [])
            if not actions:
                return self._safe(observation, "奖励界面没有可用行动")

            state = self._state()
            key = (ctx.act_index, ctx.total_floor)
            try:
                potion_slots = len(ctx.open_potion_slots or ())
            except Exception:
                potion_slots = 0

            def score(action):
                kind = action.get("kind")
                if kind == "reward_take":
                    params = action.get("params") or {}
                    rtype = str(params.get("type") or "").lower()
                    if "gold" in rtype:
                        return 20.0 + _finite(params.get("gold")) * 0.05
                    if "relic" in rtype:
                        return 30.0
                    if "potion" in rtype:
                        return 16.0 if potion_slots > 0 else -6.0
                    if "card" in rtype:
                        if key in state["skipped_card_rewards"]:
                            return -40.0
                        return 12.0
                    return 10.0
                if kind == "reward_skip":
                    return 0.0
                return 1.0

            return self._choose(
                observation,
                actions,
                score,
                "优先拿遗物与金币，卡牌奖励避免重复跳过",
            )
        except Exception:
            return self._safe(observation, "奖励决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 地图
    # ------------------------------------------------------------------
    def _map_weights(self, ctx):
        hp_ratio = _finite(getattr(ctx, "hp_ratio", 1.0), 1.0)
        gold = _finite(getattr(ctx, "gold", 0), 0.0)
        weights = {
            "Monster": 1.0,
            "Elite": 2.4,
            "RestSite": 2.2,
            "Shop": 1.9,
            "Treasure": 2.6,
            "Unknown": 1.5,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        if hp_ratio < 0.45:
            weights["RestSite"] = 4.2
            weights["Shop"] = 2.6
            weights["Elite"] = 0.6
            weights["Unknown"] = 1.0
        elif hp_ratio < 0.7:
            weights["RestSite"] = 3.0
            weights["Elite"] = 1.6
        elif hp_ratio > 0.85:
            weights["Elite"] = 3.2
        if gold < 60:
            weights["Shop"] = max(0.5, weights["Shop"] - 0.8)
        return weights

    def _map_weight(self, weights, node_type):
        if not isinstance(node_type, str):
            return 1.0
        for key in (node_type, node_type.lower(), node_type.capitalize()):
            if key in weights:
                return _finite(weights[key], 1.0)
        return 1.0

    def decide_map(self, observation):
        try:
            ctx = extract_context(observation)
            actions = list(observation.get("legalActions") or [])
            if not actions:
                return self._safe(observation, "地图没有可用行动")

            graph = None
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None

            weights = self._map_weights(ctx)
            hp_ratio = _finite(ctx.hp_ratio, 1.0)

            def score(action):
                if action.get("kind") != "map_go":
                    return -5.0
                params = action.get("params") or {}
                node_type = str(params.get("type") or "")
                local = self._map_weight(weights, node_type)
                total = local * 1.6

                col = params.get("col")
                row = params.get("row")
                if graph is not None and col is not None and row is not None:
                    try:
                        total += (
                            _finite(graph.best_path_score(int(col), int(row), weights))
                            * 0.9
                        )
                    except Exception:
                        pass
                low = node_type.lower()
                if low.startswith("elite") and hp_ratio < 0.45:
                    total -= 3.0
                if low.startswith("rest") and hp_ratio < 0.5:
                    total += 1.5
                return total

            return self._choose(
                observation, actions, score, "按血量与路线收益选择下一节点"
            )
        except Exception:
            return self._safe(observation, "地图决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 商店
    # ------------------------------------------------------------------
    def decide_shop(self, observation):
        try:
            ctx = extract_context(observation)
            actions = list(observation.get("legalActions") or [])
            if not actions:
                return self._safe(observation, "商店没有可用行动")

            state = self._state()
            screen_key = ("shop", ctx.act_index, ctx.total_floor)
            attempts = state["screen_attempts"].setdefault(screen_key, set())

            gold = _finite(ctx.gold)
            try:
                potion_slots = len(ctx.open_potion_slots or ())
            except Exception:
                potion_slots = 0
            profile = self._deck_profile(ctx)

            def score(action):
                kind = action.get("kind")
                if kind == "shop_leave":
                    return 0.0
                if kind != "shop_buy":
                    return -1.0

                handle = str(action.get("handle") or "")
                if handle and handle in attempts:
                    return -100.0

                params = action.get("params") or {}
                try:
                    entry = str(classify_shop_action(action) or "").lower()
                except Exception:
                    entry = str(params.get("entryType") or "other").lower()

                cost = _finite(params.get("cost"))
                if cost > gold:
                    return -50.0

                if "relic" in entry:
                    value = 26.0 - cost * 0.08
                elif "removal" in entry:
                    value = 16.0 if self._deck_needs_removal(profile) else 3.0
                    value -= cost * 0.05
                elif "card" in entry:
                    card = card_for_action(ctx, action)
                    value = self._card_value(card, profile) * 0.9 - cost * 0.06
                    if value < 3.0:
                        value *= 0.5
                elif "potion" in entry:
                    value = 8.0 if potion_slots > 0 else -20.0
                    value -= cost * 0.05
                else:
                    value = 2.0 - cost * 0.05

                remaining = gold - cost
                if remaining < 25 and value < 12.0:
                    value -= 3.0
                return value

            def on_best(best, scored):
                if best.get("kind") == "shop_buy":
                    handle = str(best.get("handle") or "")
                    if handle:
                        attempts.add(handle)

            return self._choose(
                observation,
                actions,
                score,
                "按金币与卡组需求择优购买，必要时离店",
                on_best=on_best,
            )
        except Exception:
            return self._safe(observation, "商店决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 休息处
    # ------------------------------------------------------------------
    def decide_rest(self, observation):
        try:
            ctx = extract_context(observation)
            actions = list(observation.get("legalActions") or [])
            if not actions:
                return self._safe(observation, "休息处没有可用行动")

            profile = self._deck_profile(ctx)
            hp_ratio = _finite(ctx.hp_ratio, 1.0)

            def score(action):
                kind = action.get("kind")
                if kind != "rest_choose":
                    return 0.0
                params = action.get("params") or {}
                try:
                    choice = str(classify_rest_action(action) or "").lower()
                except Exception:
                    choice = str(params.get("id") or params.get("title") or "").lower()
                text = " ".join(
                    (
                        choice,
                        str(params.get("title") or ""),
                        str(params.get("description") or ""),
                        str(params.get("renderedDesc") or ""),
                    )
                ).lower()

                if any(key in text for key in ("heal", "rest", "回复", "休息", "治疗")):
                    return (1.0 - hp_ratio) * 46.0 + 2.0
                if any(key in text for key in ("smith", "upgrade", "锻造", "升级")):
                    value = 16.0 if profile["upgradable"] > 0 else 2.0
                    if hp_ratio < 0.45:
                        value -= 8.0
                    return value
                if any(key in text for key in ("dig", "toke", "lift", "挖掘", "举重")):
                    return 8.0
                return 4.0

            return self._choose(
                observation, actions, score, "低血量优先休息，否则升级关键牌"
            )
        except Exception:
            return self._safe(observation, "休息决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 事件
    # ------------------------------------------------------------------
    def _event_name(self, observation):
        try:
            event = observation.get("event") or {}
            return str(event.get("id") or event.get("title") or "")
        except Exception:
            return ""

    def decide_event(self, observation):
        try:
            ctx = extract_context(observation)
            actions = list(observation.get("legalActions") or [])
            if not actions:
                return self._safe(observation, "事件没有可用行动")

            state = self._state()
            screen_key = (
                "event",
                ctx.act_index,
                ctx.total_floor,
                self._event_name(observation),
            )
            attempts = state["screen_attempts"].setdefault(screen_key, set())
            hp_ratio = _finite(ctx.hp_ratio, 1.0)

            def score(action):
                kind = action.get("kind")
                if kind in (
                    "act_proceed",
                    "reward_skip",
                    "shop_leave",
                    "map_go",
                    "treasure_open",
                ):
                    return 0.0
                if kind != "event_choose":
                    return 0.0

                handle = str(action.get("handle") or "")
                if handle and handle in attempts:
                    return -100.0

                params = action.get("params") or {}
                text = " ".join(
                    str(params.get(key) or "")
                    for key in ("title", "description", "renderedDesc", "text")
                )
                value = 0.0
                try:
                    effect = parse_effect_text(text)
                except Exception:
                    effect = None
                if effect is not None:
                    value += _finite(effect.damage) * 0.15
                    value += _finite(effect.block) * 0.2
                    value += _finite(effect.heal) * (1.2 if hp_ratio < 0.6 else 0.6)
                    value += _finite(effect.max_hp_gain) * 3.5
                    value -= _finite(effect.max_hp_loss) * 2.5
                    value -= _finite(effect.hp_loss) * (1.6 if hp_ratio < 0.5 else 0.8)
                    value += _finite(effect.gold_gain) * 0.06
                    value -= _finite(effect.gold_loss) * 0.05
                    value += _finite(effect.obtain_relic) * 14.0
                    value += _finite(effect.obtain_potion) * 4.0
                    value += _finite(effect.obtain_card) * 2.0
                    value += _finite(effect.upgrade_card) * 4.0
                    value += _finite(effect.remove_card) * 3.0
                    value += _finite(effect.transform_card) * 1.5
                    value -= _finite(effect.curse_risk) * 6.0

                low = text.lower()
                if any(key in low for key in ("离开", "leave", "结束", "退出")):
                    value = min(value, 0.5)
                if hp_ratio < 0.35 and any(
                    key in low for key in ("失去", "lose", "伤害", "damage")
                ):
                    value -= 6.0
                return value

            def on_best(best, scored):
                if best.get("kind") == "event_choose":
                    handle = str(best.get("handle") or "")
                    if handle:
                        attempts.add(handle)

            return self._choose(
                observation,
                actions,
                score,
                "选收益最高的事件选项，规避诅咒与过量生命损失",
                on_best=on_best,
            )
        except Exception:
            return self._safe(observation, "事件决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 宝箱
    # ------------------------------------------------------------------
    def decide_treasure(self, observation):
        try:
            actions = list(observation.get("legalActions") or [])
            if not actions:
                return self._safe(observation, "宝箱没有可用行动")

            def score(action):
                kind = action.get("kind")
                if kind == "treasure_open":
                    return 12.0
                if kind in ("act_proceed", "map_go"):
                    return 2.0
                return 0.0

            return self._choose(observation, actions, score, "开启宝箱获取奖励")
        except Exception:
            return self._safe(observation, "宝箱决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 章节推进
    # ------------------------------------------------------------------
    def decide_act(self, observation):
        try:
            actions = list(observation.get("legalActions") or [])
            if not actions:
                return self._safe(observation, "章节推进没有可用行动")

            def score(action):
                return 10.0 if action.get("kind") == "act_proceed" else 0.0

            return self._choose(observation, actions, score, "进入下一章节")
        except Exception:
            return self._safe(observation, "章节推进异常，安全兜底")

    # ------------------------------------------------------------------
    # 其他界面
    # ------------------------------------------------------------------
    def decide_other(self, observation):
        try:
            actions = list(observation.get("legalActions") or [])
            if not actions:
                return self._safe(observation, "没有可用行动")

            priority = {
                "treasure_open": 5.0,
                "act_proceed": 4.0,
                "reward_take": 3.0,
                "card_take": 2.5,
                "event_choose": 2.0,
                "rest_choose": 2.0,
                "shop_buy": 1.0,
                "map_go": 1.0,
                "play_card": 1.0,
                "use_potion": 0.5,
                "end_turn": 0.0,
                "reward_skip": 0.0,
                "shop_leave": 0.0,
                "drop_potion": -5.0,
            }

            def score(action):
                return priority.get(action.get("kind"), 0.5)

            return self._choose(observation, actions, score, "按优先级推进当前界面")
        except Exception:
            return self._safe(observation, "通用决策异常，安全兜底")


ALGORITHMS = {
    "fool_a0_deepseek_flash": (
        lambda params: FoolA0Bot(),
        {
            "display_name": "愚者A0 · DeepSeek-Flash",
            "family": "Fool-A0",
            "color": "#38bdf8",
            "version": "1.0.0",
            "description": (
                "愚者 A0 启发式机器人：Song Bow 起手，兼顾格挡与输出节奏，"
                "按卡组缺口选牌、控图、升级与用药。"
            ),
        },
    ),
}
