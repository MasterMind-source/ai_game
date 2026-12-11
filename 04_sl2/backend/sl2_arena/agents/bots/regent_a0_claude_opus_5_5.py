"""储君 A0 机器人 —— Regent-A0 · Claude-Opus-5.5.

角色：REGENT / 晋升 0。
核心思路：星位（Stars）与能量分开管理，起手用 Divine Right 给到的星去换
节奏，Forge / Sovereign Blade 类成长按战斗长度加权；防守端以「实际会被打到
的血量」为准，不做无意义格挡；路线端在血量、金币、遗物收益之间做贪心折中。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sl2_arena.agents.base import AgentDecision
from sl2_arena.agents.sdk import (
    BaseArenaBot,
    CardFeatures,
    EffectFeatures,
    GameContext,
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
    unblocked_damage,
)

MAX_CANDIDATES = 3
_LEAVE_WORDS = ("离开", "放弃", "跳过", "leave", "skip", "continue", "继续", "结束")


class RegentA0Bot(BaseArenaBot):
    """REGENT A0：星数经济 + 稳健贪心的启发式机器人。"""

    MAX_CANDIDATES = MAX_CANDIDATES

    # ------------------------------------------------------------------ 生命周期
    def __init__(self) -> None:
        try:
            super().__init__()
        except TypeError:
            pass
        self._seed = ""
        self._reset_run_state()

    def _reset_run_state(self) -> None:
        # 反循环状态：记录已跳过的卡牌奖励、已尝试的商店/事件选项
        self._skipped_card_rewards = set()
        self._tried_shop = set()
        self._tried_event = set()

    def on_run_start(self, seed: str) -> None:
        self._seed = str(seed or "")
        self._reset_run_state()

    # ------------------------------------------------------------------ 通用工具
    @staticmethod
    def _legal(observation: dict) -> List[dict]:
        raw = observation.get("legalActions") or []
        out: List[dict] = []
        for a in raw:
            if isinstance(a, dict) and isinstance(a.get("actionId"), int):
                out.append(a)
        return out

    @staticmethod
    def _features(card: Any) -> Optional[CardFeatures]:
        if not card:
            return None
        try:
            return parse_card_features(card)
        except Exception:
            return None

    @staticmethod
    def _text_of(action: dict) -> str:
        p = action.get("params") or {}
        bits = [
            str(p.get("title") or ""),
            str(p.get("name") or ""),
            str(p.get("renderedDesc") or ""),
            str(p.get("description") or ""),
            str(p.get("id") or ""),
        ]
        return " ".join(b for b in bits if b)

    @staticmethod
    def _effect_of(action: dict) -> Optional[EffectFeatures]:
        text = RegentA0Bot._text_of(action)
        if not text:
            return None
        try:
            return parse_effect_text(text)
        except Exception:
            return None

    @staticmethod
    def _living(ctx: GameContext) -> List[dict]:
        try:
            return [e for e in (ctx.living_enemies or []) if isinstance(e, dict)]
        except Exception:
            return []

    def _incoming(self, ctx: GameContext) -> Tuple[int, int]:
        """返回 (总来袭伤害, 扣掉当前格挡后的伤害)。"""
        living = self._living(ctx)
        total = 0
        try:
            total = int(total_incoming_damage(living) or 0)
        except Exception:
            for e in living:
                try:
                    total += int(enemy_incoming_damage(e) or 0)
                except Exception:
                    continue
        player = {}
        try:
            player = (ctx.observation or {}).get("player") or {}
        except Exception:
            player = {}
        unblocked = None
        try:
            unblocked = int(unblocked_damage(player, living) or 0)
        except Exception:
            unblocked = None
        if unblocked is None:
            unblocked = max(0, total - int(ctx.block or 0))
        return total, max(0, unblocked)

    # ------------------------------------------------------------------ 评分骨架
    def _ranked_pairs(self, actions: Sequence[dict], scores: Sequence[float]):
        pairs: List[Tuple[dict, float]] = []
        seen = set()
        for a, s in zip(actions, scores):
            aid = a.get("actionId")
            if not isinstance(aid, int) or aid in seen:
                continue
            seen.add(aid)
            try:
                v = float(s)
            except (TypeError, ValueError):
                v = 0.0
            if not math.isfinite(v):
                v = 0.0
            pairs.append((a, v))
        pairs.sort(key=lambda p: (-p[1], p[0].get("actionId", 0)))
        return pairs

    def _finish(
        self, observation: dict, pairs, summary: str, thinking: str = ""
    ) -> AgentDecision:
        if not pairs:
            return safe_fallback_decision(observation, "无合法可选动作，安全兜底")
        top = pairs[: self.MAX_CANDIDATES]
        return choose_action(top[0][0], summary=summary, thinking=thinking, scored=top)

    @staticmethod
    def _label(ctx: GameContext, action: dict) -> str:
        kind = str(action.get("kind") or "")
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = None
        if isinstance(card, dict) and card.get("name"):
            return str(card.get("name"))
        p = action.get("params") or {}
        for key in ("name", "title", "id", "type", "entryType"):
            if p.get(key):
                return str(p.get(key))
        return kind

    # ------------------------------------------------------------------ 卡牌价值
    def _card_value(self, card: Any) -> float:
        fe = self._features(card)
        if fe is None:
            return 0.0
        if fe.is_curse_or_status:
            return -60.0
        v = 0.0
        v += 1.6 * float(fe.total_damage or 0)
        v += 1.9 * float(fe.block or 0)
        v += 1.5 * float(fe.draw or 0)
        v += 2.2 * float(fe.energy_gain or 0)
        v += 1.8 * float(fe.star_gain or 0)
        v += 1.6 * float(fe.heal or 0)
        v += 7.0 * float(fe.gain_strength or 0)
        v += 6.0 * float(fe.gain_dexterity or 0)
        v += 6.5 * float(fe.gain_focus or 0)
        v += 3.0 * float(fe.apply_vulnerable or 0)
        v += 2.6 * float(fe.apply_weak or 0)
        v += 2.4 * float(fe.apply_poison or 0)
        if fe.is_aoe:
            v += 6.0
        if fe.exhausts:
            v -= 2.0
        if fe.ethereal:
            v -= 4.0
        if fe.has_affliction:
            v -= 6.0
        if fe.has_enchantment:
            v += 2.0
        cost = float(fe.energy_cost or 0)
        if cost >= 2.0:
            v -= 1.5 * (cost - 1.0)
        v -= 0.8 * float(fe.star_cost or 0)
        ctype = str(fe.card_type or "").lower()
        if "power" in ctype:
            v += 4.0
        if fe.is_x_cost:
            v += 1.0
        rar = fe.rarity
        if isinstance(rar, str):
            r = rar.lower()
            if "rare" in r:
                v += 7.0
            elif "uncommon" in r:
                v += 3.5
        return v

    # ------------------------------------------------------------------ 战斗
    def _score_play_card(self, ctx: GameContext, action: dict) -> float:
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = None
        if not card:
            p = action.get("params") or {}
            card = p if p.get("id") else None
        if not card:
            return -6.0
        fe = self._features(card)
        if fe is None:
            return 0.0
        if fe.unplayable:
            return -12.0
        if (
            fe.is_curse_or_status
            and float(fe.total_damage or 0) <= 0
            and float(fe.block or 0) <= 0
        ):
            return -14.0

        stars = int(ctx.stars or 0)
        energy = int(ctx.energy or 0)
        if float(fe.star_cost or 0) > stars:
            return -16.0
        if float(fe.energy_cost or 0) > energy and not fe.is_x_cost:
            return -16.0

        living = self._living(ctx)
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None
        total, unblocked = self._incoming(ctx)

        score = 0.0

        # --- 输出 ---
        dmg = float(fe.total_damage or 0)
        if dmg > 0:
            if fe.is_aoe:
                targets = living
            elif target:
                targets = [target]
            else:
                targets = living[:1]
            applied = 0.0
            kills = 0
            for e in targets:
                try:
                    hp_left = max(0, int(effective_hp(e) or 0))
                except Exception:
                    hp_left = int(e.get("hp") or 0)
                applied += min(dmg, hp_left)
                if dmg >= hp_left and hp_left > 0:
                    kills += 1
            score += 2.0 * applied
            score += 48.0 * kills
            if (
                targets
                and kills >= len(targets)
                and len(targets) >= len(living)
                and living
            ):
                score += 620.0  # 本回合清场 / 击杀

        # --- 防守 ---
        blk = float(fe.block or 0)
        if blk > 0:
            needed = float(unblocked)
            useful = min(blk, needed)
            score += 3.1 * useful + 0.45 * max(0.0, blk - useful)

        # --- 资源 ---
        if fe.draw:
            score += (
                1.6 * float(fe.draw)
                if (energy - float(fe.energy_cost or 0)) > 0
                else 0.6 * float(fe.draw)
            )
        if fe.energy_gain:
            score += 2.6 * float(fe.energy_gain)
        if fe.star_gain:
            star_need = 1.0 if stars < 6 else (0.45 if stars < 12 else 0.2)
            score += 1.9 * float(fe.star_gain) * star_need
        if fe.star_cost:
            score -= 0.5 * float(fe.star_cost)

        # --- 治疗 ---
        if fe.heal:
            room = max(0, int(ctx.max_hp or 0) - int(ctx.hp or 0))
            score += 2.0 * min(float(fe.heal), float(room))

        # --- 成长（按战斗长度加权） ---
        turn = int(ctx.turn or 1)
        power_factor = 1.0 if turn <= 2 else (0.55 if turn <= 5 else 0.22)
        growth = (
            10.0 * float(fe.gain_strength or 0)
            + 8.0 * float(fe.gain_dexterity or 0)
            + 9.0 * float(fe.gain_focus or 0)
        )
        if growth > 0:
            score += growth * power_factor

        # --- 削弱 ---
        if living:
            if fe.apply_vulnerable:
                score += 4.2 * float(fe.apply_vulnerable) * (1.0 if turn <= 6 else 0.5)
            if fe.apply_weak:
                score += (3.8 if total > 0 else 1.2) * float(fe.apply_weak)
            if fe.apply_poison:
                score += 3.0 * float(fe.apply_poison)

        # --- 杂项 ---
        if fe.ethereal:
            score += 1.2
        if float(fe.energy_cost or 0) == 0.0 and not fe.is_x_cost:
            score += 0.8
        if fe.is_x_cost and energy >= 3:
            score += 1.5
        if fe.triggers_selection:
            score -= 0.5
        return score

    def _score_use_potion(self, ctx: GameContext, action: dict) -> float:
        total, unblocked = self._incoming(ctx)
        hp = int(ctx.hp or 0)
        ratio = float(ctx.hp_ratio or 0.0)
        room = str(ctx.room_type or "")
        score = 2.0
        if unblocked >= hp > 0:
            score += 70.0  # 不用就要死
        elif ratio <= 0.35:
            score += 34.0
        elif ratio <= 0.5:
            score += 14.0
        if room in ("Elite", "Boss", "SecondBoss") and int(ctx.turn or 0) >= 2:
            score += 8.0
        ef = self._effect_of(action)
        if ef is not None:
            if ef.damage:
                best = 0
                for e in self._living(ctx):
                    try:
                        best = max(best, int(effective_hp(e) or 0))
                    except Exception:
                        continue
                if best and int(ef.damage) >= best:
                    score += 55.0
            if ef.heal and ratio <= 0.5:
                score += 12.0
            if ef.obtain_card or ef.obtain_relic:
                score += 4.0
        try:
            if len(ctx.potions or []) > 0 and not (ctx.open_potion_slots or ()):
                score += 3.0
        except Exception:
            pass
        return score

    def _score_end_turn(self, ctx: GameContext, observation: dict) -> float:
        best = 0.0
        for a in self._legal(observation):
            if a.get("kind") != "play_card":
                continue
            try:
                v = self._score_play_card(ctx, a)
            except Exception:
                continue
            if v > best:
                best = v
        return 0.5 if best > 1.0 else 12.0

    def decide_combat(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "战斗阶段无合法动作")

        scores: List[float] = []
        for a in actions:
            kind = a.get("kind")
            try:
                if kind == "play_card":
                    scores.append(self._score_play_card(ctx, a))
                elif kind == "use_potion":
                    scores.append(self._score_use_potion(ctx, a))
                elif kind == "drop_potion":
                    scores.append(-30.0)
                elif kind == "end_turn":
                    scores.append(self._score_end_turn(ctx, observation))
                else:
                    scores.append(-2.0)
            except Exception:
                scores.append(-2.0)

        pairs = self._ranked_pairs(actions, scores)
        best = pairs[0][0] if pairs else None
        if best is not None and best.get("kind") == "play_card":
            name = self._label(ctx, best)
            summary = "打出「%s」，按能量/星数节奏换取最大收益" % name
        elif best is not None and best.get("kind") == "use_potion":
            summary = "使用药水化解当前局面压力"
        else:
            summary = "本回合收益已榨干，结束回合保留状态"
        return self._finish(observation, pairs, summary)

    # ------------------------------------------------------------------ 卡牌奖励
    def _reward_key(self, ctx: GameContext) -> Tuple[int, int]:
        return (int(ctx.act_index or 0), int(ctx.total_floor or 0))

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "卡牌奖励阶段无合法动作")

        deck_size = len(ctx.master_deck or [])
        counts: Dict[str, int] = {}
        for c in ctx.master_deck or []:
            if not isinstance(c, dict):
                continue
            cid = str(c.get("id") or c.get("name") or "")
            if cid:
                counts[cid] = counts.get(cid, 0) + 1
        bloat = -6.0 if deck_size >= 22 else (0.0 if deck_size >= 14 else 2.0)

        scores: List[float] = []
        for a in actions:
            kind = a.get("kind")
            if kind == "card_take":
                try:
                    card = card_for_action(ctx, a)
                except Exception:
                    card = a.get("params") or {}
                v = self._card_value(card)
                if isinstance(card, dict):
                    cid = str(card.get("id") or card.get("name") or "")
                    if cid and counts.get(cid, 0) >= 3:
                        v -= 6.0
                scores.append(v + bloat)
            else:
                try:
                    cls = classify_card_alternative(a)
                except Exception:
                    cls = ""
                scores.append(0.0 if str(cls) == "skip" else 1.5)

        pairs = self._ranked_pairs(actions, scores)
        if not pairs:
            return safe_fallback_decision(observation, "卡牌奖励无可比选项")

        chosen = pairs[0][0]
        is_take = chosen.get("kind") == "card_take"
        if not is_take:
            # 记录已跳过的卡牌奖励，避免反复重开同一奖励
            self._skipped_card_rewards.add(self._reward_key(ctx))
            summary = "本组卡牌质量不足以稀释牌库，跳过奖励"
        else:
            summary = "选取「%s」强化牌组曲线" % self._label(ctx, chosen)
        return self._finish(observation, pairs, summary)

    # ------------------------------------------------------------------ 通用奖励
    def decide_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "奖励阶段无合法动作")

        key = self._reward_key(ctx)
        open_slots = 0
        try:
            open_slots = len(ctx.open_potion_slots or ())
        except Exception:
            open_slots = 0

        scores: List[float] = []
        for a in actions:
            p = a.get("params") or {}
            rtype = str(p.get("type") or "")
            low = rtype.lower()
            score = 0.0
            if "card" in low:
                if key in self._skipped_card_rewards:
                    score = -40.0
                else:
                    score = 16.0
            elif "relic" in low:
                score = 34.0
            elif "gold" in low:
                try:
                    score = 12.0 + 0.12 * float(p.get("gold") or 0)
                except (TypeError, ValueError):
                    score = 12.0
            elif "potion" in low:
                score = 11.0 if open_slots > 0 else 0.5
            elif (
                a.get("kind") == "reward_skip"
                or str(classify_reward_action(a)) == "skip"
            ):
                score = 0.4
            else:
                score = 6.0
            scores.append(score)

        pairs = self._ranked_pairs(actions, scores)
        if not pairs:
            return safe_fallback_decision(observation, "奖励无可选项")
        chosen = pairs[0][0]
        if chosen.get("kind") == "reward_skip":
            summary = "无有效收益，跳过本次奖励"
        else:
            summary = "收取「%s」补充资源" % self._label(ctx, chosen)
        return self._finish(observation, pairs, summary)

    # ------------------------------------------------------------------ 地图
    def _map_weights(self, ctx: GameContext) -> Dict[str, float]:
        hp_r = float(ctx.hp_ratio or 0.0)
        gold = int(ctx.gold or 0)
        weights: Dict[str, float] = {
            "Monster": 1.0,
            "Treasure": 3.0,
            "Unknown": 1.1,
            "Boss": 0.2,
            "SecondBoss": 0.2,
            "Shop": 2.4 if gold >= 150 else 0.7,
            "RestSite": 3.0 if hp_r < 0.55 else 1.4,
            "Elite": 2.4 if hp_r > 0.72 else (-0.8 if hp_r < 0.5 else 0.6),
        }
        relics = len(ctx.relics or [])
        if relics <= 3:
            weights["Treasure"] += 0.5
            weights["Elite"] += 0.3
        return weights

    def decide_map(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "地图阶段无合法动作")

        weights = self._map_weights(ctx)
        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        scores: List[float] = []
        for a in actions:
            p = a.get("params") or {}
            ntype = str(p.get("type") or "Monster")
            base = float(weights.get(ntype, 1.0))
            score = 2.0 * base
            col = p.get("col")
            row = p.get("row")
            if graph is not None and isinstance(col, int) and isinstance(row, int):
                try:
                    score += 1.0 * float(graph.best_path_score(col, row, weights))
                except Exception:
                    pass
                try:
                    directs = graph.reachable_type_counts(col, row) or {}
                    for t, c in directs.items():
                        w = float(weights.get(t, 1.0))
                        score += 0.25 * w * min(int(c), 3)
                except Exception:
                    pass
                if float(ctx.hp_ratio or 0.0) < 0.5:
                    try:
                        dist = graph.distance_to_next(col, row, "RestSite")
                    except Exception:
                        dist = None
                    if isinstance(dist, int) and dist >= 0:
                        score += max(0.0, 6.0 - 1.5 * dist)
            if ntype in ("Boss", "SecondBoss"):
                score += 1.0
            scores.append(score)

        pairs = self._ranked_pairs(actions, scores)
        if not pairs:
            return safe_fallback_decision(observation, "地图无可选节点")
        chosen = pairs[0][0]
        ntype = str((chosen.get("params") or {}).get("type") or "Monster")
        summary = "前往「%s」节点，兼顾血量与遗物收益" % ntype
        return self._finish(observation, pairs, summary)

    # ------------------------------------------------------------------ 商店
    def decide_shop(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "商店阶段无合法动作")

        key_base = self._reward_key(ctx)
        gold = int(ctx.gold or 0)
        open_slots = 0
        try:
            open_slots = len(ctx.open_potion_slots or ())
        except Exception:
            open_slots = 0
        deck_size = len(ctx.master_deck or [])

        scores: List[float] = []
        for a in actions:
            kind = a.get("kind")
            try:
                cls = str(classify_shop_action(a))
            except Exception:
                cls = ""
            if kind == "shop_leave" or cls == "leave":
                scores.append(0.6)
                continue

            p = a.get("params") or {}
            et = str(p.get("entryType") or cls or "other")
            sig = (
                key_base,
                et,
                str(p.get("id") or p.get("title") or p.get("name") or ""),
            )
            try:
                cost = int(p.get("cost") or 0)
            except (TypeError, ValueError):
                cost = 0

            if sig in self._tried_shop:
                scores.append(-50.0)
                continue
            if cost > gold:
                scores.append(-45.0)
                continue

            score = 0.0
            if et == "relic":
                score = 30.0 - 0.03 * cost
            elif et == "card":
                try:
                    card = card_for_action(ctx, a)
                except Exception:
                    card = p
                score = 1.6 * self._card_value(card) - 0.08 * cost - 4.0
            elif et == "potion":
                score = 9.0 - 0.05 * cost if open_slots > 0 else -20.0
            elif et == "card_removal":
                score = 26.0 if deck_size >= 16 else 8.0
                score -= 0.05 * cost
            else:
                score = 3.0 - 0.05 * cost

            # 留一点钱给后续商店/事件
            reserve = 25 if deck_size < 18 else 60
            if gold - cost < reserve:
                score -= 4.0
            scores.append(score)

        pairs = self._ranked_pairs(actions, scores)
        if not pairs:
            return safe_fallback_decision(observation, "商店无可选项")
        chosen = pairs[0][0]
        if chosen.get("kind") == "shop_leave":
            summary = "本轮无高性价比商品，直接离开商店"
        else:
            p = chosen.get("params") or {}
            sig = (
                key_base,
                str(p.get("entryType") or ""),
                str(p.get("id") or p.get("title") or p.get("name") or ""),
            )
            self._tried_shop.add(sig)
            summary = "购入「%s」，性价比高于保留金币" % self._label(ctx, chosen)
        return self._finish(observation, pairs, summary)

    # ------------------------------------------------------------------ 营地
    def decide_rest(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "营地阶段无合法动作")

        hp_r = float(ctx.hp_ratio or 0.0)
        scores: List[float] = []
        for a in actions:
            try:
                cls = str(classify_rest_action(a) or "").lower()
            except Exception:
                cls = ""
            text = self._text_of(a).lower()
            is_rest = (
                ("rest" in cls)
                or ("heal" in cls)
                or ("休息" in text)
                or ("回复" in text)
            )
            is_smith = (
                ("smith" in cls)
                or ("upgrade" in cls)
                or ("升级" in text)
                or ("锻造" in text)
            )
            if is_rest:
                scores.append(46.0 if hp_r < 0.6 else 9.0)
            elif is_smith:
                scores.append(32.0 if hp_r >= 0.55 else 7.0)
            else:
                scores.append(13.0)

        pairs = self._ranked_pairs(actions, scores)
        if not pairs:
            return safe_fallback_decision(observation, "营地无可选项")
        chosen = pairs[0][0]
        summary = "营地选择「%s」，按当前血量权衡恢复与强化" % self._label(ctx, chosen)
        return self._finish(observation, pairs, summary)

    # ------------------------------------------------------------------ 事件
    def decide_event(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "事件阶段无合法动作")

        key_base = self._reward_key(ctx)
        hp_r = float(ctx.hp_ratio or 0.0)
        gold = int(ctx.gold or 0)

        scores: List[float] = []
        for a in actions:
            p = a.get("params") or {}
            sig = (key_base, str(p.get("id") or p.get("title") or p.get("index") or ""))
            text = self._text_of(a).lower()
            ef = self._effect_of(a)

            score = 0.0
            if ef is not None:
                if ef.obtain_relic:
                    score += 30.0
                if ef.max_hp_gain:
                    score += 6.0 * float(ef.max_hp_gain)
                if ef.gold_gain:
                    score += 0.12 * float(ef.gold_gain)
                if ef.upgrade_card:
                    score += 10.0
                if ef.remove_card:
                    score += 9.0
                if ef.transform_card:
                    score += 5.0
                if ef.heal:
                    score += 1.5 * float(ef.heal)
                if ef.obtain_card:
                    score += 7.0
                if ef.obtain_potion:
                    score += 5.0 if (ctx.open_potion_slots or ()) else 1.0
                if ef.max_hp_loss:
                    score -= 9.0 * float(ef.max_hp_loss) * (2.0 if hp_r < 0.5 else 1.0)
                if ef.hp_loss:
                    score -= 11.0 * float(ef.hp_loss) * (2.2 if hp_r < 0.45 else 1.0)
                if ef.gold_loss:
                    score -= 0.14 * float(ef.gold_loss) if gold > 0 else 0.0
                if ef.curse_risk:
                    score -= 14.0 * float(ef.curse_risk)
            else:
                score += 4.0

            if any(w in text for w in _LEAVE_WORDS):
                score += 5.0
            if sig in self._tried_event:
                score -= 60.0
            scores.append(score)

        pairs = self._ranked_pairs(actions, scores)
        if not pairs:
            return safe_fallback_decision(observation, "事件无可选项")
        chosen = pairs[0][0]
        p = chosen.get("params") or {}
        self._tried_event.add(
            (key_base, str(p.get("id") or p.get("title") or p.get("index") or ""))
        )
        summary = "事件选择「%s」，优先规避最大生命与诅咒风险" % self._label(
            ctx, chosen
        )
        return self._finish(observation, pairs, summary)

    # ------------------------------------------------------------------ 宝箱 / 幕间
    def decide_treasure(self, observation: dict) -> AgentDecision:
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "宝箱阶段无合法动作")
        scores = [14.0 if a.get("kind") == "treasure_open" else 1.0 for a in actions]
        pairs = self._ranked_pairs(actions, scores)
        return self._finish(observation, pairs, "开启宝箱获取遗物与资源")

    def decide_act(self, observation: dict) -> AgentDecision:
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "幕间阶段无合法动作")
        scores = [14.0 if a.get("kind") == "act_proceed" else 1.0 for a in actions]
        pairs = self._ranked_pairs(actions, scores)
        return self._finish(observation, pairs, "推进到下一幕，准备后续路线规划")

    # ------------------------------------------------------------------ 选择界面
    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        scope = scope or observation.get("selectionScope") or {}
        candidates = [c for c in (scope.get("candidates") or []) if isinstance(c, dict)]
        if not candidates:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=bool(scope.get("cancelable")),
                summary="没有可选项，直接取消",
            )

        intent = ""
        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:
            intent = ""
        prompt = "%s %s" % (str(scope.get("prompt") or ""), intent)
        low = prompt.lower()

        discard_like = any(
            k in prompt for k in ("弃置", "丢弃", "消耗", "移除", "删除", "失去")
        ) or any(k in low for k in ("discard", "exhaust", "remove", "delete", "lose"))
        upgrade_like = any(k in prompt for k in ("升级", "强化", "锻造")) or any(
            k in low for k in ("upgrade", "smith", "forge")
        )

        ranked: List[Tuple[int, float]] = []
        for c in candidates:
            idx = c.get("index")
            if not isinstance(idx, int):
                continue
            v = self._card_value(c)
            if upgrade_like:
                if str(c.get("upgrade") or "").lower() in ("1", "true"):
                    v -= 25.0
                elif c.get("upgraded"):
                    v -= 25.0
                v += 0.4 * float(c.get("energyCost") or 0)
            ranked.append((idx, v))

        if not ranked:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=bool(scope.get("cancelable")),
                summary="候选索引异常，安全取消",
            )

        ranked.sort(key=lambda p: (p[1] if discard_like else -p[1], p[0]))
        indices = [i for i, _ in ranked]

        max_n = scope.get("max")
        min_n = scope.get("min")
        if isinstance(max_n, int) and max_n > 0:
            indices = indices[:max_n]
        if isinstance(min_n, int) and min_n > 0 and len(indices) < min_n:
            for c in candidates:
                idx = c.get("index")
                if isinstance(idx, int) and idx not in indices:
                    indices.append(idx)
                if len(indices) >= min_n:
                    break

        prefer_cancel = bool(scope.get("allowEmpty")) and not indices
        if discard_like:
            summary = "按牌面价值从低到高选择弃置/消耗目标"
        elif upgrade_like:
            summary = "优先强化收益最高的未升级卡牌"
        else:
            summary = "按卡牌综合价值从高到低选择"
        return make_selection_decision(
            scope,
            indices,
            prefer_cancel=prefer_cancel,
            prefer_min=True,
            summary=summary,
        )

    # ------------------------------------------------------------------ 兜底
    def decide_other(self, observation: dict) -> AgentDecision:
        scope = observation.get("selectionScope")
        if scope:
            return self.decide_selection(observation, scope)
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "无合法动作")

        defaults = {
            "play_card": 6.0,
            "end_turn": 5.0,
            "use_potion": 3.0,
            "drop_potion": -30.0,
            "card_take": 12.0,
            "card_alternative": 1.0,
            "reward_take": 12.0,
            "reward_skip": 0.5,
            "shop_buy": 6.0,
            "shop_leave": 0.6,
            "treasure_open": 14.0,
            "act_proceed": 14.0,
            "map_go": 5.0,
            "event_choose": 6.0,
            "rest_choose": 6.0,
        }
        scores = []
        for a in actions:
            kind = str(a.get("kind") or "")
            if kind == "play_card":
                try:
                    scores.append(self._score_play_card(ctx, a))
                except Exception:
                    scores.append(defaults.get(kind, 0.0))
            else:
                scores.append(defaults.get(kind, 0.0))
        pairs = self._ranked_pairs(actions, scores)
        return self._finish(observation, pairs, "通用阶段：选择当前收益最高的合法动作")


ALGORITHMS = {
    "regent_a0_claude_opus_5_5": (
        lambda params: RegentA0Bot(),
        {
            "display_name": "储君A0 · Claude-Opus-5.5",
            "family": "Regent-A0",
            "color": "#a78bfa",
            "version": "1.0.0",
            "description": "储君 A0：星位与能量分离管理，Divine Right 起手换节奏，Forge/Sovereign Blade 按战斗长度加权，稳健路线与资源取舍。",
        },
    ),
}
