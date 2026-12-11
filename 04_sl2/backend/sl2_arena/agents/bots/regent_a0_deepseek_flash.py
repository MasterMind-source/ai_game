"""储君（REGENT）A0 机器人 · DeepSeek-Flash

角色：REGENT（储君），难度：A0。
起始遗物「神圣权利」在战斗开始时提供星辰，因此本机器人把星辰视为第二种资源：
- 战斗内：优先用低费/零费牌铺场，星辰与能量分别计数；锻造（Forge）与君权之刃
  （Sovereign Blade）属于长线成长，战斗越久越值钱，因此前期给成长牌较高权重，
  但斩杀线始终优先。
- 战斗外：路线偏好保守（低血先营地、精英只在血线健康时打），金币优先买删牌与
  遗物，药水只在有空格且收益明确时携带。
- 防死循环：记录已跳过的卡牌奖励 (act, floor)、商店/事件已尝试选项，
  一旦不推进立刻转向 leave / skip。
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
)

_CHARACTER = "REGENT"
_ASCENSION = 0

# 商店 / 奖励的稀有度权重
_RARITY_BONUS = {
    "basic": -0.8,
    "common": 0.0,
    "uncommon": 1.4,
    "rare": 3.2,
    "special": 0.5,
    "curse": -6.0,
    "status": -6.0,
}
_RARITY_ORDER = ["basic", "common", "uncommon", "rare", "special", "curse", "status"]


class RegentA0Bot(BaseArenaBot):
    """储君 A0 通用策略机器人。"""

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def on_run_start(self, seed: str) -> None:
        try:
            super().on_run_start(seed)
        except Exception:
            pass
        self._sl2_state = {
            "skipped": set(),  # 已跳过的卡牌奖励 (act, floor)
            "shop": {},  # (act, floor) -> 已尝试的 handle 集合
            "event": {},  # (act, floor) -> 已尝试的 handle 集合
        }

    def _st(self) -> dict:
        st = getattr(self, "_sl2_state", None)
        if not isinstance(st, dict):
            st = {"skipped": set(), "shop": {}, "event": {}}
            self._sl2_state = st
        if not isinstance(st.get("skipped"), set):
            st["skipped"] = set()
        if not isinstance(st.get("shop"), dict):
            st["shop"] = {}
        if not isinstance(st.get("event"), dict):
            st["event"] = {}
        return st

    # ------------------------------------------------------------------
    # 通用工具
    # ------------------------------------------------------------------
    @staticmethod
    def _legal(observation: dict) -> list:
        rows = observation.get("legalActions") or []
        out = []
        if isinstance(rows, list):
            for a in rows:
                if isinstance(a, dict) and isinstance(a.get("actionId"), int):
                    out.append(a)
        return out

    def _rank_actions(self, actions, score_fn):
        rows = []
        seen = set()
        for a in actions:
            aid = a.get("actionId")
            if not isinstance(aid, int) or aid in seen:
                continue
            seen.add(aid)
            try:
                s = float(score_fn(a))
            except Exception:
                s = -1e6
            if not math.isfinite(s):
                s = -1e6
            rows.append((a, max(-1e9, min(1e9, s))))
        rows.sort(key=lambda r: (-r[1], r[0].get("actionId", 0)))
        return rows

    def _choose_best(self, observation, actions, score_fn, summary, thinking=""):
        ranked = self._rank_actions(actions, score_fn)
        if not ranked:
            return safe_fallback_decision(observation, "无合法动作，安全兜底")
        top = ranked[:3]
        scored = [(a, s) for a, s in top]
        return choose_action(
            top[0][0], summary=summary, thinking=thinking, scored=scored
        )

    def _rarity_bonus(self, card) -> float:
        if not isinstance(card, dict):
            return 0.0
        r = card.get("rarity")
        if isinstance(r, bool):
            r = None
        if isinstance(r, (int, float)) and not isinstance(r, bool):
            idx = int(r)
            name = _RARITY_ORDER[idx] if 0 <= idx < len(_RARITY_ORDER) else ""
        else:
            name = str(r or "").strip().lower()
        return _RARITY_BONUS.get(name, 0.0)

    def _card_quality(self, card) -> float:
        """卡牌泛用质量分（越大越好）。"""
        if not isinstance(card, dict):
            return 0.0
        try:
            f = parse_card_features(card)
        except Exception:
            f = None

        if f is not None and f.is_curse_or_status:
            return -50.0

        s = 0.0
        if f is not None:
            s += min(f.total_damage or 0, 30) * 0.22
            s += min(f.block or 0, 25) * 0.18
            s += (f.draw or 0) * 1.6
            s += (f.energy_gain or 0) * 4.0
            s += (f.star_gain or 0) * 2.4
            s += (f.gain_strength or 0) * 2.6
            s += (f.gain_dexterity or 0) * 2.2
            s += (f.gain_focus or 0) * 2.2
            s += (f.apply_vulnerable or 0) * 1.4
            s += (f.apply_weak or 0) * 1.2
            s += (f.apply_poison or 0) * 0.9
            s += (f.heal or 0) * 0.6
            if f.is_aoe:
                s += 1.5
            if f.is_x_cost:
                s += 2.5
            if f.innate:
                s += 0.8
            if f.retains:
                s += 0.5
            if f.exhausts:
                s -= 0.6
            if f.ethereal:
                s -= 0.9
            s -= max(0, int(f.energy_cost or 0) - 1) * 0.55
            if f.upgraded:
                s += 0.6

        # 兜底：当结构化字段不足时用描述文本估算
        if abs(s) < 1e-9:
            desc = str(card.get("renderedDesc") or card.get("description") or "")
            if desc:
                try:
                    eff = parse_effect_text(desc)
                except Exception:
                    eff = None
                if eff is not None:
                    s += (eff.damage or 0) * 0.25
                    s += (eff.block or 0) * 0.2
                    s += (eff.heal or 0) * 0.6
                    s += (eff.draw or 0) * 1.5
                    s += (eff.energy_gain or 0) * 4.0
                    s += (eff.obtain_relic or 0) * 8.0
                    s += (eff.obtain_card or 0) * 3.0
                    s += (eff.remove_card or 0) * 4.0
                    s += (eff.upgrade_card or 0) * 3.0
                    s += (eff.transform_card or 0) * 2.0
                    s += (eff.max_hp_gain or 0) * 4.0
                    s += (eff.gold_gain or 0) * 0.05
                    s -= (eff.hp_loss or 0) * 1.5
                    s -= (eff.curse_risk or 0) * 6.0

        s += self._rarity_bonus(card)
        return s

    def _candidate_quality(self, cand) -> float:
        if (
            isinstance(cand, dict)
            and isinstance(cand.get("cards"), list)
            and cand["cards"]
        ):
            total = 0.0
            for c in cand["cards"]:
                if isinstance(c, dict):
                    total += self._card_quality(c)
            return total
        return self._card_quality(cand)

    def _deck_removal_priority(self, ctx) -> float:
        bad = 0
        for c in ctx.master_deck or []:
            if not isinstance(c, dict):
                continue
            t = str(c.get("type") or c.get("cardType") or "").lower()
            cid = str(c.get("id") or c.get("name") or "").lower()
            if t in ("curse", "status"):
                bad += 3
            elif "strike" in cid or "defend" in cid:
                bad += 1
        return min(bad, 8) * 0.5

    def _can_kill(self, f, enemy) -> bool:
        if not isinstance(enemy, dict):
            return False
        try:
            if f.can_kill(enemy):
                return True
        except Exception:
            pass
        try:
            hp = int(enemy.get("hp") or 0)
            blk = int(enemy.get("block") or 0)
        except Exception:
            return False
        dmg = int(getattr(f, "total_damage", 0) or 0)
        if dmg <= 0 or hp <= 0:
            return False
        return dmg >= hp + blk

    # ------------------------------------------------------------------
    # 战斗
    # ------------------------------------------------------------------
    def decide_combat(self, observation: dict):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "战斗阶段无合法动作")

        living = list(ctx.living_enemies or [])
        try:
            incoming = int(total_incoming_damage(living) or 0)
        except Exception:
            incoming = 0
        incoming = max(0, incoming)
        needed_block = max(0, incoming - int(ctx.block or 0))

        card_scores = {}
        for a in actions:
            if a.get("kind") == "play_card":
                card_scores[a["actionId"]] = self._score_combat_card(
                    ctx, a, living, needed_block
                )
        best_card = max(card_scores.values()) if card_scores else -1e9

        def score(a):
            kind = a.get("kind")
            if kind == "play_card":
                return card_scores.get(a.get("actionId"), -1e6)
            if kind == "end_turn":
                if not living:
                    return 200.0
                if best_card <= 1.2:
                    return 5.0
                return 0.15
            if kind == "use_potion":
                return self._score_potion(ctx, a, living, incoming, needed_block)
            if kind == "drop_potion":
                return -80.0
            return -1e6

        summary = f"战斗第{int(ctx.turn or 0)}回合，预计承伤{incoming}点，星辰{int(ctx.stars or 0)}"
        return self._choose_best(observation, actions, score, summary)

    def _score_combat_card(self, ctx, action, living, needed_block) -> float:
        card = card_for_action(ctx, action)
        if not isinstance(card, dict):
            return -1e6
        try:
            f = parse_card_features(card)
        except Exception:
            return 0.2
        if f.unplayable or f.is_curse_or_status:
            return -5.0

        target = target_enemy_for_action(ctx, action)
        energy = int(ctx.energy or 0)
        score = 0.35

        dmg = int(f.total_damage or 0)
        if f.is_x_cost:
            dmg = max(dmg, energy * max(1, int(f.damage or 1)))
        if dmg > 0:
            if target is not None and self._can_kill(f, target):
                score += 150.0
            else:
                score += min(dmg, 40) * 1.0
                if f.is_aoe and living:
                    extra = 0
                    for e in living:
                        if e is target:
                            continue
                        try:
                            extra += min(dmg, int(effective_hp(e) or 0))
                        except Exception:
                            extra += min(dmg, 10)
                    score += extra * 0.85

        blk = int(f.block or 0)
        if blk > 0:
            score += min(blk, needed_block) * 0.9
            score += max(0, blk - needed_block) * 0.2

        score += (f.heal or 0) * 1.4
        score += (f.draw or 0) * 1.7
        score += (f.energy_gain or 0) * 4.0
        score += (f.star_gain or 0) * 3.2
        score += (f.gain_strength or 0) * 4.5
        score += (f.gain_dexterity or 0) * 3.6
        score += (f.gain_focus or 0) * 3.6
        score += (f.apply_vulnerable or 0) * 1.6
        score += (f.apply_weak or 0) * 1.4
        score += (f.apply_poison or 0) * 1.0
        if f.is_aoe:
            score += 0.8
        score -= min(3, int(f.energy_cost or 0)) * 0.3
        if f.exhausts:
            score -= 0.4

        hp_ratio = float(ctx.hp_ratio or 1.0)
        if hp_ratio < 0.35:
            if blk > 0:
                score += 1.5
            if (f.heal or 0) > 0:
                score += 1.5
        return score

    def _score_potion(self, ctx, action, living, incoming, needed_block) -> float:
        p = action.get("params") or {}
        desc = str(p.get("renderedDesc") or p.get("description") or p.get("text") or "")
        try:
            eff = parse_effect_text(desc)
        except Exception:
            eff = None

        score = -2.5  # 消耗品的机会成本
        if eff is None:
            return score

        dmg = int(eff.damage or 0)
        if dmg > 0:
            kill = False
            for e in living:
                try:
                    if dmg >= int(effective_hp(e) or 0):
                        kill = True
                        break
                except Exception:
                    continue
            if kill:
                score += 80.0
            score += min(dmg, 45) * 1.0

        blk = int(eff.block or 0)
        heal = int(eff.heal or 0)
        if blk > 0:
            score += min(blk, needed_block) * 0.9
            score += max(0, blk - needed_block) * 0.2
        if heal > 0:
            score += heal * 1.0
            if float(ctx.hp_ratio or 1.0) < 0.4:
                score += 6.0
        if incoming >= int(ctx.hp or 0) and (blk or heal):
            score += 15.0
        if eff.energy_gain:
            score += eff.energy_gain * 3.0
        if eff.draw:
            score += eff.draw * 1.2
        if eff.obtain_relic:
            score += 2.0
        return score

    # ------------------------------------------------------------------
    # 卡牌奖励
    # ------------------------------------------------------------------
    def decide_card_reward(self, observation: dict):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "卡牌奖励无合法动作")

        threshold = 3.0
        best_take_q = -1e9
        for a in actions:
            if a.get("kind") == "card_take":
                q = self._card_quality(card_for_action(ctx, a))
                if q > best_take_q:
                    best_take_q = q

        def score(a):
            k = a.get("kind")
            if k == "card_take":
                return self._card_quality(card_for_action(ctx, a))
            if k == "card_alternative":
                try:
                    cls = str(classify_card_alternative(a) or "").lower()
                except Exception:
                    cls = ""
                if cls == "skip":
                    if best_take_q >= threshold:
                        return threshold - 0.5
                    return best_take_q + 0.5
                return 0.0
            return -1e6

        ranked = self._rank_actions(actions, score)
        if not ranked:
            return safe_fallback_decision(observation, "卡牌奖励无有效候选")

        best = ranked[0][0]
        if best.get("kind") == "card_alternative":
            try:
                is_skip = str(classify_card_alternative(best) or "").lower() == "skip"
            except Exception:
                is_skip = False
            if is_skip:
                key = (int(ctx.act_index or 0), int(ctx.total_floor or 0))
                self._st()["skipped"].add(key)

        top = ranked[:3]
        summary = f"卡牌奖励：最优评分{best_take_q:.1f}，阈值{threshold:.1f}"
        return choose_action(best, summary=summary, scored=[(a, s) for a, s in top])

    # ------------------------------------------------------------------
    # 通用奖励
    # ------------------------------------------------------------------
    def decide_reward(self, observation: dict):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        st = self._st()
        key = (int(ctx.act_index or 0), int(ctx.total_floor or 0))
        skipped = key in st["skipped"]
        slots = len(ctx.open_potion_slots or ())

        def score(a):
            k = a.get("kind")
            p = a.get("params") or {}
            if k == "reward_take":
                t = str(p.get("type") or "")
                tl = t.lower()
                if "card" in tl:
                    return -1e6 if skipped else 10.0
                if "gold" in tl:
                    try:
                        g = int(p.get("gold") or 0)
                    except Exception:
                        g = 0
                    return 12.0 + min(g, 120) * 0.02
                if "relic" in tl:
                    return 18.0
                if "potion" in tl:
                    return 8.0 if slots > 0 else 2.0
                return 6.0
            if k == "reward_skip":
                return 25.0 if skipped else 0.5
            return -1e6

        summary = (
            "奖励结算：优先遗物与金币，跳过已放弃的卡牌奖励"
            if skipped
            else "奖励结算：全取"
        )
        return self._choose_best(observation, actions, score, summary)

    # ------------------------------------------------------------------
    # 地图
    # ------------------------------------------------------------------
    def decide_map(self, observation: dict):
        ctx = extract_context(observation)
        actions = [a for a in self._legal(observation) if a.get("kind") == "map_go"]
        if not actions:
            return self._choose_best(
                observation,
                self._legal(observation),
                lambda a: 0.0,
                "地图阶段无可行节点",
            )
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        hp = float(ctx.hp_ratio or 1.0)
        gold = int(ctx.gold or 0)
        weights = {
            "Monster": 1.0,
            "Elite": 2.2 if hp > 0.65 else 0.4,
            "RestSite": 2.6 if hp < 0.6 else 1.2,
            "Shop": 1.6 if gold >= 120 else 0.5,
            "Treasure": 3.0,
            "Unknown": 1.7,
            "Boss": 4.0,
            "SecondBoss": 4.0,
        }

        def score(a):
            p = a.get("params") or {}
            col = p.get("col")
            row = p.get("row")
            nt = str(p.get("type") or "").lower()
            base = 0.0
            if graph is not None and isinstance(col, int) and isinstance(row, int):
                try:
                    base = float(graph.best_path_score(col, row, weights) or 0.0)
                except Exception:
                    base = 0.0
            s = base
            if "boss" in nt:
                s += 2.5
            if "elite" in nt:
                s += 1.4 if hp > 0.65 else -2.0
            if "rest" in nt:
                s += 2.2 if hp < 0.6 else 0.4
            if "treasure" in nt:
                s += 1.2
            if "shop" in nt:
                s += 0.9 if gold >= 120 else 0.0
            if "monster" in nt:
                s += 0.2
            return s

        summary = f"路线规划：血量{int(hp * 100)}%，金币{gold}"
        return self._choose_best(observation, actions, score, summary)

    # ------------------------------------------------------------------
    # 商店
    # ------------------------------------------------------------------
    def decide_shop(self, observation: dict):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "商店无合法动作")

        st = self._st()
        key = (int(ctx.act_index or 0), int(ctx.total_floor or 0))
        attempted = st["shop"].setdefault(key, set())

        gold = int(ctx.gold or 0)
        removal_bonus = self._deck_removal_priority(ctx)
        slots = len(ctx.open_potion_slots or ())

        buy_scores = {}
        for a in actions:
            if a.get("kind") == "shop_buy":
                buy_scores[a["actionId"]] = self._score_shop_buy(
                    ctx, a, gold, removal_bonus, slots, attempted
                )
        best_buy = max(buy_scores.values()) if buy_scores else -1e9
        leaving = best_buy <= 1.0 or len(attempted) >= 8

        def score(a):
            k = a.get("kind")
            if k == "shop_buy":
                return buy_scores.get(a.get("actionId"), -1e6)
            if k == "shop_leave":
                return 6.0 if leaving else 0.4
            return -1e6

        ranked = self._rank_actions(actions, score)
        if not ranked:
            return safe_fallback_decision(observation, "商店无有效选项")

        best = ranked[0][0]
        if best.get("kind") == "shop_buy":
            h = best.get("handle")
            if h is not None:
                attempted.add(h)

        top = ranked[:3]
        summary = (
            f"商店：金币{gold}，倾向删牌与遗物"
            if not leaving
            else f"商店：金币{gold}，无高价值商品，离店"
        )
        return choose_action(best, summary=summary, scored=[(a, s) for a, s in top])

    def _score_shop_buy(
        self, ctx, action, gold, removal_bonus, slots, attempted
    ) -> float:
        p = action.get("params") or {}
        handle = action.get("handle")
        if handle is not None and handle in attempted:
            return -50.0  # 上次买过仍未推进

        try:
            cost = int(p.get("cost") or 0)
        except Exception:
            cost = 0
        if cost > gold:
            return -1e6

        entry = str(p.get("entryType") or "").lower()
        if not entry:
            try:
                entry = str(classify_shop_action(action) or "").lower()
            except Exception:
                entry = ""

        if entry == "card_removal":
            s = 8.0 + removal_bonus
        elif entry == "relic":
            s = 9.0
        elif entry == "potion":
            s = 3.5 if slots > 0 else -2.0
        elif entry == "card":
            q = self._card_quality(card_for_action(ctx, action))
            s = q * 0.75
            if q < 3.0:
                s -= 3.0
        else:
            s = 1.0

        s -= cost / 150.0
        if gold - cost < 30:
            s -= 0.5
        return s

    # ------------------------------------------------------------------
    # 营地
    # ------------------------------------------------------------------
    def decide_rest(self, observation: dict):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        hp = float(ctx.hp_ratio or 1.0)

        def score(a):
            if a.get("kind") != "rest_choose":
                return -1e6
            p = a.get("params") or {}
            try:
                cls = str(classify_rest_action(a) or "").lower()
            except Exception:
                cls = ""
            text = " ".join(
                str(p.get(k) or "")
                for k in ("id", "title", "name", "description", "renderedDesc")
            ).lower()
            combined = cls + " " + text
            is_rest = any(
                k in combined for k in ("rest", "sleep", "heal", "休息", "回复", "治疗")
            )
            is_smith = any(
                k in combined for k in ("smith", "upgrade", "锻造", "升级", "强化")
            )
            if is_smith and not is_rest:
                return 7.0 + hp * 5.0
            if is_rest and not is_smith:
                return 6.0 + (1.0 - hp) * 14.0
            if is_smith and is_rest:
                return 8.0
            return 4.0

        summary = f"营地：血量{int(hp * 100)}%，低血休息，否则锻造升级"
        return self._choose_best(observation, actions, score, summary)

    # ------------------------------------------------------------------
    # 事件
    # ------------------------------------------------------------------
    def decide_event(self, observation: dict):
        ctx = extract_context(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "事件无合法动作")

        st = self._st()
        key = (int(ctx.act_index or 0), int(ctx.total_floor or 0))
        attempted = st["event"].setdefault(key, set())
        hp = float(ctx.hp_ratio or 1.0)

        def score(a):
            k = a.get("kind")
            if k != "event_choose":
                return 0.5
            p = a.get("params") or {}
            handle = a.get("handle")
            if handle is not None and handle in attempted:
                return -40.0
            desc = " ".join(
                str(p.get(x) or "")
                for x in ("title", "description", "renderedDesc", "text")
            )
            try:
                eff = parse_effect_text(desc)
            except Exception:
                return 0.0
            s = 0.0
            s += (eff.max_hp_gain or 0) * 6.0
            s += (eff.obtain_relic or 0) * 9.0
            s += (eff.obtain_card or 0) * 3.0
            s += (eff.obtain_potion or 0) * 2.0
            s += (eff.upgrade_card or 0) * 3.0
            s += (eff.remove_card or 0) * 4.5
            s += (eff.transform_card or 0) * 2.0
            s += (eff.draw or 0) * 0.5
            s += (eff.energy_gain or 0) * 1.0
            s += (eff.gold_gain or 0) * 0.06
            s -= (eff.gold_loss or 0) * 0.08
            s -= (eff.hp_loss or 0) * (3.0 if hp < 0.4 else 1.4)
            s -= (eff.damage or 0) * 1.5
            s -= (eff.max_hp_loss or 0) * 8.0
            s -= (eff.curse_risk or 0) * 7.0
            return s

        ranked = self._rank_actions(actions, score)
        if not ranked:
            return safe_fallback_decision(observation, "事件无有效选项")

        best = ranked[0][0]
        if best.get("kind") == "event_choose":
            h = best.get("handle")
            if h is not None:
                attempted.add(h)

        top = ranked[:3]
        summary = "事件：综合收益与代价选择最优分支"
        return choose_action(best, summary=summary, scored=[(a, s) for a, s in top])

    # ------------------------------------------------------------------
    # 幕 / 宝箱
    # ------------------------------------------------------------------
    def decide_act(self, observation: dict):
        actions = self._legal(observation)

        def score(a):
            return 10.0 if a.get("kind") == "act_proceed" else 0.0

        return self._choose_best(observation, actions, score, "推进至下一幕")

    def decide_treasure(self, observation: dict):
        actions = self._legal(observation)

        def score(a):
            return 10.0 if a.get("kind") == "treasure_open" else 0.0

        return self._choose_best(observation, actions, score, "开启宝箱获取遗物")

    # ------------------------------------------------------------------
    # 选择界面
    # ------------------------------------------------------------------
    def decide_selection(self, observation: dict, scope: dict | None = None):
        # SDK 以 decide_selection(observation, scope) 调用，这里同时兼容两种传参。
        if not isinstance(scope, dict):
            scope = observation.get("selectionScope") or {}
        if not isinstance(scope, dict):
            scope = {}

        candidates = scope.get("candidates") or []
        if not isinstance(candidates, list):
            candidates = []

        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:
            intent = ""
        screen = str(scope.get("screen") or "")
        prompt = str(scope.get("prompt") or "")
        text = (intent + " " + screen + " " + prompt).lower()

        negative = any(
            k in text
            for k in (
                "discard",
                "exhaust",
                "remove",
                "lose",
                "sacrifice",
                "弃",
                "消耗",
                "移除",
                "失去",
                "删除",
            )
        )

        scored = []
        for c in candidates:
            if not isinstance(c, dict):
                continue
            idx = c.get("index")
            if not isinstance(idx, int) or isinstance(idx, bool):
                continue
            scored.append((idx, self._candidate_quality(c)))

        cancelable = bool(scope.get("cancelable"))
        allow_empty = bool(scope.get("allowEmpty"))

        if not scored:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=cancelable,
                prefer_min=True,
                summary="选择界面：无有效候选，安全取消",
            )

        if negative:
            scored.sort(key=lambda r: (r[1], r[0]))
        else:
            scored.sort(key=lambda r: (-r[1], r[0]))

        try:
            mn = int(scope.get("min") or 0)
        except Exception:
            mn = 0
        try:
            mx = int(scope.get("max") or len(scored))
        except Exception:
            mx = len(scored)
        mn = max(0, min(mn, len(scored)))
        mx = max(mn, min(mx, len(scored)))

        if negative:
            chosen = [i for i, q in scored if q < 4.0][:mx]
        else:
            chosen = [i for i, _ in scored][:mx]

        if len(chosen) < mn:
            for i, _ in scored:
                if len(chosen) >= mn:
                    break
                if i not in chosen:
                    chosen.append(i)
        chosen = chosen[:mx]

        prefer_cancel = bool(cancelable and allow_empty and not chosen)
        prefer_min = not chosen

        if negative:
            summary = "选择界面：优先交出质量最低的牌"
        else:
            summary = "选择界面：优先保留/选取质量最高的牌"

        return make_selection_decision(
            scope,
            chosen,
            prefer_cancel=prefer_cancel,
            prefer_min=prefer_min,
            summary=summary,
        )

    # ------------------------------------------------------------------
    # 兜底
    # ------------------------------------------------------------------
    def decide_other(self, observation: dict):
        actions = self._legal(observation)
        priority = {
            "act_proceed": 9.0,
            "treasure_open": 9.0,
            "map_go": 8.0,
            "event_choose": 6.0,
            "rest_choose": 6.0,
            "shop_leave": 5.0,
            "reward_skip": 4.0,
            "card_alternative": 3.0,
            "end_turn": 2.0,
            "use_potion": 1.5,
            "shop_buy": 1.0,
            "card_take": 1.0,
            "reward_take": 1.0,
        }

        def score(a):
            return priority.get(a.get("kind"), 0.5)

        return self._choose_best(
            observation, actions, score, "通用决策：选择推进性动作"
        )


ALGORITHMS = {
    "regent_a0_deepseek_flash": (
        lambda params: RegentA0Bot(),
        {
            "display_name": "储君A0 · DeepSeek-Flash",
            "family": "Regent-A0",
            "color": "#38bdf8",
            "version": "1.0.0",
            "description": (
                "储君A0策略：以神圣权利的初始星辰为节奏核心，能量与星辰分开计价；"
                "战斗内优先斩杀与低费铺场，长线以锻造/君权之刃滚雪球；"
                "战斗外低血先营地、精英看血线，金币优先删牌与遗物，"
                "并带卡牌奖励/商店/事件防死循环状态机。"
            ),
        },
    ),
}
