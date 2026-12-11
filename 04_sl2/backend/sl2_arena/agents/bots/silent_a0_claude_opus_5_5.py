"""猎手 A0 · Claude-Opus-5.5 — SILENT / Ascension 0 算法代理。

角色定位：
    * 起始 70 HP，无先天战后回复；RING_OF_THE_SNAKE 首回合多抽两张。
    * 中和（Neutralize）0 费 + 虚弱，生存者（Survivor）格挡并触发弃牌选择。
    * 三线收益：毒层累积、小刀铺场、虚弱 + 敏捷的高效防守。

设计要点：
    * 战斗：斩杀优先 > 致命格挡 > 力量/敏捷/毒等成长 > 普通伤害 > 抽牌续航。
    * 路线：血量、金币、幕数动态调节精英/火堆/商店权重，并用 MapGraph 前瞻。
    * 反循环：按 (act, floor) 记录已跳过的卡牌奖励，商店/事件按 handle 记录尝试次数。
    * 每个动作决策都通过 choose_action(..., scored=[(action, score), ...]) 返回，
      至少三个合法动作时给出三个互不相同的候选，并按分数降序、首位为被选动作。
"""

from __future__ import annotations

import math

from sl2_arena.agents.base import AgentDecision
from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_selection_intent,
    classify_shop_action,
    deterministic_rng,
    effective_hp,
    enemy_incoming_damage,
    extract_context,
    group_actions,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)

# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------

_NEG = -1.0e6  # 不可选动作的兜底分（保持有限值）

_RARITY_BONUS = {
    "rare": 4.5,
    "uncommon": 2.0,
    "common": 0.0,
}


def _num(value, default=0.0) -> float:
    """把任意值安全转成有限浮点数。"""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(out):
        return default
    return out


def _text(*parts) -> str:
    """拼接若干字符串字段，忽略 None。"""
    out = []
    for part in parts:
        if part:
            out.append(str(part))
    return " ".join(out)


class SilentA0Bot(BaseArenaBot):
    """猎手 A0 的确定性决策代理。"""

    # -- 生命周期 ---------------------------------------------------------

    def on_run_start(self, seed: str) -> None:
        self._arena_state = {
            "seed": str(seed or ""),
            "skipped_card_rewards": set(),
            "screen_attempts": {},
        }

    def _state(self) -> dict:
        st = getattr(self, "_arena_state", None)
        if not isinstance(st, dict):
            st = {
                "seed": "",
                "skipped_card_rewards": set(),
                "screen_attempts": {},
            }
            self._arena_state = st
        return st

    def _seed(self) -> str:
        return str(self._state().get("seed") or "")

    def _attempt_count(self, key, handle) -> int:
        table = self._state()["screen_attempts"]
        return int(table.get((key, str(handle)), 0))

    def _note_attempt(self, key, handle) -> None:
        table = self._state()["screen_attempts"]
        slot = (key, str(handle))
        table[slot] = int(table.get(slot, 0)) + 1
        # 表过大时清理，避免长局内存膨胀
        if len(table) > 400:
            for old in list(table)[:200]:
                table.pop(old, None)

    # -- 决策入口 ---------------------------------------------------------

    def _decide(self, observation: dict) -> AgentDecision:
        """选择界面优先拦截，其余交给基类按阶段分发；全链路异常兜底。"""
        try:
            obs = observation if isinstance(observation, dict) else {}
            scope = obs.get("selectionScope")
            if isinstance(scope, dict) and scope:
                return self.decide_selection(obs, scope)
            if str(obs.get("awaiting") or "") == "select":
                return self.decide_selection(
                    obs, scope if isinstance(scope, dict) else {}
                )
            return super()._decide(obs)
        except Exception:  # noqa: BLE001 - 协议级兜底，绝不允许抛出
            try:
                return safe_fallback_decision(
                    observation or {}, "异常兜底：交给安全策略"
                )
            except Exception:  # noqa: BLE001
                return AgentDecision(
                    action_id=None,
                    indices=None,
                    cancel=True,
                    thinking="",
                    summary="异常兜底",
                    latency_ms=0,
                    tokens={},
                    fallback_used=True,
                    top_candidates=(),
                    decision_summary="异常兜底",
                )

    # -- 候选排序与输出 ---------------------------------------------------

    def _rank(self, legal, scored):
        """把 (action, score) 归一成降序候选，并补齐所有合法动作。"""
        best = {}
        order = []
        for pair in scored or ():
            try:
                act, raw = pair
            except (TypeError, ValueError):
                continue
            if not isinstance(act, dict):
                continue
            aid = act.get("actionId")
            if not isinstance(aid, int) or isinstance(aid, bool):
                continue
            score = _num(raw, 0.0)
            if aid in best:
                if score > best[aid][0]:
                    best[aid] = (score, act)
            else:
                order.append(aid)
                best[aid] = (score, act)

        for act in legal or ():
            if not isinstance(act, dict):
                continue
            aid = act.get("actionId")
            if not isinstance(aid, int) or isinstance(aid, bool) or aid in best:
                continue
            order.append(aid)
            best[aid] = (_NEG, act)

        ranked = [(best[aid][1], best[aid][0]) for aid in order]
        ranked.sort(key=lambda pair: -pair[1])
        return ranked

    def _finish(self, observation, ranked, summary, thinking=""):
        if not ranked:
            return safe_fallback_decision(observation or {}, "无可行动作")
        top = ranked[:3] if len(ranked) >= 3 else list(ranked)
        return choose_action(
            ranked[0][0],
            summary=summary,
            thinking=thinking,
            scored=top,
        )

    def _legal(self, observation):
        rows = (
            observation.get("legalActions") if isinstance(observation, dict) else None
        )
        if not isinstance(rows, list):
            return []
        return [row for row in rows if isinstance(row, dict)]

    # -- 卡牌估值 ---------------------------------------------------------

    @staticmethod
    def _rarity_bonus(rarity) -> float:
        raw = str(rarity if rarity is not None else "").strip().lower()
        if not raw:
            return 0.0
        if "rare" in raw:
            return _RARITY_BONUS["rare"]
        if "uncommon" in raw:
            return _RARITY_BONUS["uncommon"]
        if "common" in raw:
            return _RARITY_BONUS["common"]
        try:
            return {2: 4.5, 1: 2.0, 0: 0.0}.get(int(raw), 0.0)
        except (TypeError, ValueError):
            return 0.0

    def _card_value(self, feats) -> float:
        """脱战卡牌价值：用于卡牌奖励、商店与选择界面。"""
        if feats is None:
            return 0.0
        if getattr(feats, "is_curse_or_status", False) or getattr(
            feats, "unplayable", False
        ):
            return -80.0

        value = 0.0
        dmg = _num(getattr(feats, "total_damage", 0))
        if getattr(feats, "is_aoe", False):
            dmg *= 1.5
        value += dmg * 0.85
        value += _num(getattr(feats, "block", 0)) * 0.60
        value += _num(getattr(feats, "apply_poison", 0)) * 2.50
        value += _num(getattr(feats, "apply_vulnerable", 0)) * 3.00
        value += _num(getattr(feats, "apply_weak", 0)) * 3.20
        value += _num(getattr(feats, "gain_strength", 0)) * 5.50
        value += _num(getattr(feats, "gain_dexterity", 0)) * 4.50
        value += _num(getattr(feats, "gain_focus", 0)) * 1.20
        value += _num(getattr(feats, "draw", 0)) * 1.80
        value += _num(getattr(feats, "energy_gain", 0)) * 4.50
        value += _num(getattr(feats, "heal", 0)) * 1.30
        value += _num(getattr(feats, "star_gain", 0)) * 0.40

        cost = _num(getattr(feats, "energy_cost", 0))
        if cost > 0:
            value -= cost * 1.10
        if getattr(feats, "is_x_cost", False):
            value += 1.00
        if getattr(feats, "exhausts", False):
            value -= 0.80
        if getattr(feats, "ethereal", False):
            value -= 2.00
        if getattr(feats, "innate", False):
            value += 1.20
        if getattr(feats, "retains", False):
            value += 1.00
        if getattr(feats, "upgraded", False):
            value += 0.60
        value += self._rarity_bonus(getattr(feats, "rarity", None))
        return value

    def _deck_profile(self, ctx) -> dict:
        """统计当前卡组的攻防/成长/可移除结构，用于奖励与商店取舍。"""
        prof = {
            "total": 0,
            "attacks": 0,
            "blocks": 0,
            "powers": 0,
            "curses": 0,
            "basics": 0,
            "upgradable": 0,
            "cheap_removals": 0,
        }
        deck = list(getattr(ctx, "master_deck", None) or ())
        for card in deck[:80]:
            prof["total"] += 1
            try:
                feats = parse_card_features(card)
            except Exception:  # noqa: BLE001
                continue
            if feats is None:
                continue
            if getattr(feats, "is_curse_or_status", False):
                prof["curses"] += 1
                prof["cheap_removals"] += 1
            if _num(getattr(feats, "total_damage", 0)) > 0:
                prof["attacks"] += 1
            if _num(getattr(feats, "block", 0)) > 0:
                prof["blocks"] += 1
            if (
                _num(getattr(feats, "gain_strength", 0))
                or _num(getattr(feats, "gain_dexterity", 0))
                or _num(getattr(feats, "gain_focus", 0))
            ):
                prof["powers"] += 1
            ident = ""
            if isinstance(card, dict):
                ident = str(card.get("id") or card.get("name") or "").upper()
            else:
                ident = str(card or "").upper()
            if "STRIKE" in ident or "DEFEND" in ident:
                prof["basics"] += 1
                if not getattr(feats, "upgraded", False):
                    prof["cheap_removals"] += 1
            if not getattr(feats, "upgraded", False):
                prof["upgradable"] += 1
        return prof

    def _candidate_value(self, ctx, candidate: dict) -> float:
        """选择界面候选牌的价值（越高越该保留/选取）。"""
        value = 0.0
        try:
            value = self._card_value(parse_card_features(candidate))
        except Exception:  # noqa: BLE001
            value = 0.0

        ctype = str(candidate.get("type") or candidate.get("cardType") or "").lower()
        if "curse" in ctype or "status" in ctype:
            value -= 120.0
        ident = str(candidate.get("id") or candidate.get("name") or "").upper()
        if "STRIKE" in ident or "DEFEND" in ident:
            value -= 4.0
        if candidate.get("upgraded"):
            value += 1.0
        return value

    # -- 战斗 -------------------------------------------------------------

    def _score_play(self, ctx, action, feats, need, incoming) -> float:
        if feats is None:
            return -200.0
        if getattr(feats, "is_curse_or_status", False) or getattr(
            feats, "unplayable", False
        ):
            return -200.0

        hp = max(0.0, _num(getattr(ctx, "hp", 0)))
        energy = max(0.0, _num(getattr(ctx, "energy", 0)))
        cost = max(0.0, _num(getattr(feats, "energy_cost", 0)))
        living = list(getattr(ctx, "living_enemies", None) or ())
        score = 0.0

        # 1) 斩杀：直接减少敌方行动回合数
        kills = 0
        try:
            kills = sum(1 for enemy in living if feats.can_kill(enemy))
        except Exception:  # noqa: BLE001
            kills = 0
        if kills > 0:
            score += 260.0 * kills

        # 2) 伤害
        dmg = _num(getattr(feats, "total_damage", 0))
        if dmg > 0 and living:
            mult = 1.0
            if getattr(feats, "is_aoe", False) and len(living) > 1:
                mult = 1.0 + 0.50 * (min(len(living), 4) - 1)
            score += dmg * mult * 1.10
            if kills == 0:
                target = None
                try:
                    target = target_enemy_for_action(ctx, action)
                except Exception:  # noqa: BLE001
                    target = None
                if target is not None:
                    thp = max(1.0, _num(effective_hp(target), 1.0))
                    if dmg >= thp:
                        score += 110.0
                    elif thp <= dmg * 1.35:
                        score += 22.0
                    try:
                        score += 0.8 * min(20.0, _num(enemy_incoming_damage(target)))
                    except Exception:  # noqa: BLE001
                        pass

        # 3) 格挡：只在需要时高权重，溢出格挡价值极低
        block = _num(getattr(feats, "block", 0))
        if block > 0:
            effective = min(block, need)
            waste = block - effective
            if hp > 0 and need >= hp:
                weight = 3.20
            elif hp > 0 and need >= hp * 0.5:
                weight = 2.20
            else:
                weight = 1.50
            score += effective * weight + max(0.0, waste) * 0.22

        # 4) 毒：无视格挡的持续伤害
        poison = _num(getattr(feats, "apply_poison", 0))
        if poison > 0:
            value = poison * 2.80
            if getattr(feats, "is_aoe", False):
                value *= 1.40
            if living:
                hardest = max(_num(effective_hp(enemy), 1.0) for enemy in living)
                if hardest < 14.0:
                    value *= 0.35
            score += value

        # 5) 状态与成长
        weak = _num(getattr(feats, "apply_weak", 0))
        if weak > 0:
            score += weak * (6.50 if incoming > 0 else 2.00)
        vuln = _num(getattr(feats, "apply_vulnerable", 0))
        if vuln > 0:
            score += vuln * (5.50 if energy >= 1 else 2.50)
        strength = _num(getattr(feats, "gain_strength", 0))
        if strength:
            score += strength * (14.0 if _num(getattr(ctx, "turn", 0)) <= 4 else 9.0)
        dexterity = _num(getattr(feats, "gain_dexterity", 0))
        if dexterity:
            score += dexterity * (11.0 if _num(getattr(ctx, "turn", 0)) <= 4 else 7.5)
        focus = _num(getattr(feats, "gain_focus", 0))
        if focus:
            score += focus * (9.0 if getattr(ctx, "orbs", None) else 1.0)

        # 6) 资源循环
        score += _num(getattr(feats, "draw", 0)) * 3.60
        score += _num(getattr(feats, "energy_gain", 0)) * 9.00
        score += _num(getattr(feats, "heal", 0)) * 2.20
        score += _num(getattr(feats, "star_gain", 0)) * 1.20

        # 7) 费用与副作用
        score -= cost * 2.00
        if getattr(feats, "exhausts", False):
            score -= 0.60
        if getattr(feats, "ethereal", False):
            score -= 1.50
        if getattr(feats, "triggers_selection", False):
            score -= 0.40
        return score

    def _potion_for_action(self, ctx, action):
        params = action.get("params") or {}
        slot = params.get("slot")
        if slot is None:
            slot = params.get("index")
        if slot is None:
            slot = params.get("potionSlot")
        potions = list(getattr(ctx, "potions", None) or ())
        if slot is not None:
            for item in potions:
                if not isinstance(item, dict) or item.get("empty"):
                    continue
                if item.get("slot") == slot or item.get("index") == slot:
                    return item
            if (
                isinstance(slot, int)
                and not isinstance(slot, bool)
                and 0 <= slot < len(potions)
            ):
                item = potions[slot]
                if isinstance(item, dict) and not item.get("empty"):
                    return item
        for item in potions:
            if isinstance(item, dict) and not item.get("empty"):
                return item
        return None

    def _score_potion(self, ctx, action, need, danger) -> float:
        potion = self._potion_for_action(ctx, action)
        desc = ""
        if isinstance(potion, dict):
            desc = _text(
                potion.get("renderedDesc"),
                potion.get("description"),
                potion.get("name"),
            )
        try:
            eff = parse_effect_text(desc)
        except Exception:  # noqa: BLE001
            eff = None
        if eff is None:
            return -6.0

        score = 0.0
        dmg = _num(getattr(eff, "damage", 0))
        if dmg > 0:
            score += dmg * (2.20 if getattr(eff, "aoe", False) else 1.40)
            for enemy in list(getattr(ctx, "living_enemies", None) or ()):
                if dmg >= _num(effective_hp(enemy), 1.0):
                    score += 80.0
                    break
        block = _num(getattr(eff, "block", 0))
        if block > 0:
            score += min(block, need) * 1.60 + max(0.0, block - need) * 0.20
        score += _num(getattr(eff, "heal", 0)) * 2.00
        score += _num(getattr(eff, "draw", 0)) * 2.00
        score += _num(getattr(eff, "energy_gain", 0)) * 5.00
        score += _num(getattr(eff, "max_hp_gain", 0)) * 1.00
        score -= _num(getattr(eff, "hp_loss", 0)) * 1.50
        score -= 3.0 if danger else 18.0
        return score

    def decide_combat(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = self._legal(observation)
        groups = group_actions(legal)

        plays = groups.get("play_card", [])
        potion_actions = groups.get("use_potion", [])
        ends = groups.get("end_turn", [])
        drops = groups.get("drop_potion", [])

        if not plays and not potion_actions and not ends:
            return self.decide_other(observation)

        player = observation.get("player") if isinstance(observation, dict) else None
        enemies = list(getattr(ctx, "living_enemies", None) or ())
        try:
            incoming = _num(total_incoming_damage(enemies), 0.0)
        except Exception:  # noqa: BLE001
            incoming = 0.0
        try:
            need = _num(unblocked_damage(player or {}, enemies), 0.0)
        except Exception:  # noqa: BLE001
            need = max(0.0, incoming - _num(getattr(ctx, "block", 0)))
        need = max(0.0, need)

        hp = max(0.0, _num(getattr(ctx, "hp", 0)))
        hp_ratio = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
        danger = need >= 14.0 or hp_ratio <= 0.45 or hp <= 15.0

        rng = deterministic_rng(
            self._seed(), int(_num(observation.get("decisionSeq", 0))), "combat"
        )

        scored = []
        best_play = None
        best_play_score = _NEG
        for action in plays:
            try:
                card = card_for_action(ctx, action)
            except Exception:  # noqa: BLE001
                card = None
            if not card:
                continue
            try:
                feats = parse_card_features(card)
            except Exception:  # noqa: BLE001
                continue
            score = self._score_play(ctx, action, feats, need, incoming)
            score += rng.uniform(-0.02, 0.02)
            scored.append((action, score))
            if score > best_play_score:
                best_play_score = score
                best_play = (action, card, feats)

        for action in potion_actions:
            scored.append((action, self._score_potion(ctx, action, need, danger)))

        drop_score = -15.0
        for action in drops:
            scored.append((action, drop_score))

        for action in ends:
            scored.append((action, 0.0))

        ranked = self._rank(legal, scored)
        chosen = ranked[0][0] if ranked else None
        kind = str(chosen.get("kind") if chosen else "")

        if kind == "end_turn":
            summary = (
                f"结束回合：无更优解，保留 {int(_num(getattr(ctx, 'energy', 0)))} 能量"
            )
        elif kind == "use_potion":
            summary = f"药水应急：需挡 {int(need)} 点伤害，当前 HP {int(hp)}"
        elif kind == "drop_potion":
            summary = "弃置药水：为关键药水腾出空位"
        elif best_play is not None and chosen is best_play[0]:
            _, card, feats = best_play
            name = str(card.get("name") or card.get("id") or "卡牌")
            if _num(getattr(feats, "total_damage", 0)) > 0:
                kills = 0
                try:
                    kills = sum(
                        1
                        for enemy in enemies
                        if getattr(feats, "can_kill", None) and feats.can_kill(enemy)
                    )
                except Exception:  # noqa: BLE001
                    kills = 0
                if kills:
                    summary = f"斩杀：{name} 可直接击杀 {kills} 个目标"
                else:
                    summary = f"进攻：{name} 输出最高，需挡 {int(need)} 点"
            elif _num(getattr(feats, "block", 0)) > 0:
                summary = f"防守：{name} 抵挡即将到来的 {int(need)} 点伤害"
            else:
                summary = f"发育：{name} 收益最高，需挡 {int(need)} 点"
        else:
            summary = f"战斗：需挡 {int(need)} 点伤害，选择当前最优动作"

        return self._finish(observation, ranked, summary)

    # -- 奖励 -------------------------------------------------------------

    def decide_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = self._legal(observation)
        groups = group_actions(legal)
        skipped = self._state()["skipped_card_rewards"]
        floor_key = (
            int(_num(getattr(ctx, "act_index", 0))),
            int(_num(getattr(ctx, "total_floor", 0))),
        )

        scored = []
        for action in groups.get("reward_take", []):
            params = action.get("params") or {}
            rtype = str(params.get("type") or params.get("rewardType") or "")
            low = rtype.lower()
            if "card" in low:
                score = 22.0 if floor_key not in skipped else _NEG
            elif "gold" in low:
                score = 40.0 + min(20.0, _num(params.get("gold"), 0.0) * 0.30)
            elif "relic" in low:
                score = 70.0
            elif "potion" in low:
                score = 25.0 if getattr(ctx, "open_potion_slots", ()) else -2.0
            else:
                try:
                    eff = parse_effect_text(
                        _text(
                            params.get("title"),
                            params.get("renderedDesc"),
                            params.get("description"),
                        )
                    )
                except Exception:  # noqa: BLE001
                    eff = None
                score = 10.0
                if eff is not None:
                    score += _num(getattr(eff, "gold_gain", 0)) * 0.30
                    score += _num(getattr(eff, "obtain_relic", 0)) * 15.0
                    score += _num(getattr(eff, "heal", 0)) * 1.20
                    score += _num(getattr(eff, "obtain_card", 0)) * 4.0
                    score += _num(getattr(eff, "upgrade_card", 0)) * 5.0
                    score -= _num(getattr(eff, "hp_loss", 0)) * 1.50
                    score -= _num(getattr(eff, "curse_risk", 0)) * 6.0
            scored.append((action, score))

        for action in groups.get("reward_skip", []):
            scored.append((action, 1.0))

        ranked = self._rank(legal, scored)
        chosen = ranked[0][0] if ranked else None
        kind = str(chosen.get("kind") if chosen else "")
        params = (chosen.get("params") if chosen else None) or {}
        if kind == "reward_skip":
            summary = "跳过剩余奖励：避免重复打开已放弃的卡牌奖励"
        else:
            label = params.get("type") or params.get("rewardType") or kind
            summary = f"领取奖励：{label}"
        return self._finish(observation, ranked, summary)

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = self._legal(observation)
        groups = group_actions(legal)
        prof = self._deck_profile(ctx)

        scored = []
        for action in groups.get("card_take", []):
            try:
                card = card_for_action(ctx, action)
            except Exception:  # noqa: BLE001
                card = None
            if not card:
                card = action.get("params") or {}
            try:
                feats = parse_card_features(card)
            except Exception:  # noqa: BLE001
                continue
            value = self._card_value(feats)
            if _num(getattr(feats, "total_damage", 0)) > 0 and prof["attacks"] < 6:
                value *= 1.20
            if _num(getattr(feats, "block", 0)) > 0 and prof["blocks"] < 5:
                value *= 1.15
            if getattr(feats, "is_curse_or_status", False):
                value = _NEG
            scored.append((action, value))

        # 跳过阈值随卡组规模上调：卡组越厚越挑剔
        skip_score = 9.0 + 0.12 * float(prof["total"])
        for action in groups.get("card_alternative", []):
            params = action.get("params") or {}
            try:
                alt_kind = str(classify_card_alternative(action) or "").lower()
            except Exception:  # noqa: BLE001
                alt_kind = ""
            title = _text(
                params.get("title"), params.get("description"), params.get("name")
            )
            if "skip" in alt_kind or "跳过" in title or "skip" in title.lower():
                scored.append((action, skip_score))
            else:
                scored.append((action, -5.0))

        ranked = self._rank(legal, scored)
        if not ranked:
            return safe_fallback_decision(observation, "卡牌奖励无可选项")

        chosen = ranked[0][0]
        kind = str(chosen.get("kind") or "")
        if kind == "card_alternative":
            self._state()["skipped_card_rewards"].add(
                (
                    int(_num(getattr(ctx, "act_index", 0))),
                    int(_num(getattr(ctx, "total_floor", 0))),
                )
            )
            summary = "跳过卡牌奖励：当前三选一均不值得加入卡组"
        else:
            try:
                card = card_for_action(ctx, chosen) or {}
            except Exception:  # noqa: BLE001
                card = chosen.get("params") or {}
            name = card.get("name") or card.get("id") or "卡牌"
            summary = f"选取卡牌：{name}（卡组 {prof['total']} 张，攻击 {prof['attacks']} 张）"
        return self._finish(observation, ranked, summary)

    # -- 商店 -------------------------------------------------------------

    def _shop_value(self, ctx, action, prof) -> float:
        params = action.get("params") or {}
        entry = str(params.get("entryType") or "other").lower()
        cost = _num(params.get("cost"), 0.0)

        if entry == "card":
            try:
                card = card_for_action(ctx, action)
            except Exception:  # noqa: BLE001
                card = None
            if not card:
                card = params
            try:
                feats = parse_card_features(card)
            except Exception:  # noqa: BLE001
                return _NEG
            value = self._card_value(feats)
            if getattr(feats, "is_curse_or_status", False):
                return _NEG
            if _num(getattr(feats, "total_damage", 0)) > 0 and prof["attacks"] < 6:
                value *= 1.20
            return value * 0.85 - cost * 0.18

        if entry == "relic":
            return 22.0 - cost * 0.12

        if entry == "potion":
            return (
                14.0 if getattr(ctx, "open_potion_slots", ()) else -8.0
            ) - cost * 0.10

        if entry == "card_removal":
            base = 6.0 + 3.0 * float(min(6, prof["cheap_removals"]))
            if _num(getattr(ctx, "gold", 0)) - cost < 25.0:
                base -= 6.0
            return base - cost * 0.05

        return 1.0 - cost * 0.05

    def decide_shop(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = self._legal(observation)
        groups = group_actions(legal)
        prof = self._deck_profile(ctx)

        screen_key = (
            "shop",
            int(_num(getattr(ctx, "act_index", 0))),
            int(_num(getattr(ctx, "total_floor", 0))),
        )
        self._note_attempt(screen_key, "_total")
        stalled = self._attempt_count(screen_key, "_total") >= 16

        gold = _num(getattr(ctx, "gold", 0))
        scored = []
        for action in groups.get("shop_buy", []):
            params = action.get("params") or {}
            cost = _num(params.get("cost"), 0.0)
            handle = str(
                action.get("handle") or params.get("id") or action.get("actionId")
            )
            score = self._shop_value(ctx, action, prof)
            if cost > gold:
                score = _NEG
            if self._attempt_count(screen_key, handle) >= 2:
                score = _NEG
            if stalled:
                score = _NEG
            scored.append((action, score))

        for action in groups.get("shop_leave", []):
            try:
                is_leave = str(classify_shop_action(action) or "").lower() == "leave"
            except Exception:  # noqa: BLE001
                is_leave = str(action.get("kind") or "") == "shop_leave"
            scored.append((action, 6.0 if is_leave else 0.0))

        ranked = self._rank(legal, scored)
        if not ranked:
            return safe_fallback_decision(observation, "商店无可选项")

        chosen = ranked[0][0]
        handle = str(chosen.get("handle") or "")
        if handle:
            self._note_attempt(screen_key, handle)

        if str(chosen.get("kind") or "") == "shop_leave":
            summary = f"离开商店：保留 {int(gold)} 金币用于后续升级与移除"
        else:
            params = chosen.get("params") or {}
            label = (
                params.get("title") or params.get("name") or params.get("id") or "商品"
            )
            summary = (
                f"商店购买：{label}（花费 {int(_num(params.get('cost'), 0))} 金币）"
            )
        return self._finish(observation, ranked, summary)

    # -- 休息处 -----------------------------------------------------------

    def decide_rest(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = self._legal(observation)
        groups = group_actions(legal)
        prof = self._deck_profile(ctx)

        hp_ratio = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
        scored = []
        for action in groups.get("rest_choose", []):
            params = action.get("params") or {}
            try:
                key = str(classify_rest_action(action) or "").lower()
            except Exception:  # noqa: BLE001
                key = ""
            title = _text(
                params.get("title"), params.get("description"), params.get("name")
            )
            blob = key + " " + title.lower()

            if "heal" in blob or "rest" in blob or "休息" in title or "回复" in title:
                score = 6.0 + 30.0 * (1.0 - hp_ratio)
            elif (
                "smith" in blob
                or "upgrade" in blob
                or "锻造" in title
                or "升级" in title
            ):
                score = 8.0 + 16.0 * hp_ratio + (3.0 if prof["upgradable"] else -12.0)
            elif "dig" in blob or "toke" in blob or "lift" in blob or "recall" in blob:
                score = 4.0
            else:
                score = 2.0
            scored.append((action, score))

        ranked = self._rank(legal, scored)
        if not ranked:
            return safe_fallback_decision(observation, "休息处无可选项")

        chosen = ranked[0][0]
        params = chosen.get("params") or {}
        label = params.get("title") or params.get("name") or chosen.get("kind")
        if hp_ratio < 0.55:
            summary = f"休息处：优先回复生命（当前 {int(_num(getattr(ctx, 'hp', 0)))}），选择 {label}"
        else:
            summary = f"休息处：血量充足，选择 {label} 强化卡组"
        return self._finish(observation, ranked, summary)

    # -- 事件 -------------------------------------------------------------

    def _event_value(self, ctx, action) -> float:
        params = action.get("params") or {}
        blob = _text(
            params.get("title"),
            params.get("description"),
            params.get("renderedDesc"),
            params.get("text"),
        )
        try:
            eff = parse_effect_text(blob)
        except Exception:  # noqa: BLE001
            eff = None

        hp_ratio = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
        score = 0.0
        if eff is not None:
            score += _num(getattr(eff, "gold_gain", 0)) * 0.35
            score += _num(getattr(eff, "max_hp_gain", 0)) * 2.20
            score += _num(getattr(eff, "heal", 0)) * 1.60
            score += _num(getattr(eff, "draw", 0)) * 0.50
            score += _num(getattr(eff, "energy_gain", 0)) * 0.50
            score += _num(getattr(eff, "upgrade_card", 0)) * 6.00
            score += _num(getattr(eff, "remove_card", 0)) * 7.00
            score += _num(getattr(eff, "transform_card", 0)) * 3.00
            score += _num(getattr(eff, "obtain_relic", 0)) * 18.0
            score += _num(getattr(eff, "obtain_potion", 0)) * 4.00
            score += _num(getattr(eff, "obtain_card", 0)) * 5.00
            score -= _num(getattr(eff, "gold_loss", 0)) * 0.35
            score -= _num(getattr(eff, "hp_loss", 0)) * (
                2.40 if hp_ratio < 0.50 else 0.90
            )
            score -= _num(getattr(eff, "max_hp_loss", 0)) * (
                3.00 if hp_ratio < 0.60 else 1.20
            )
            score -= _num(getattr(eff, "curse_risk", 0)) * (
                9.00 if hp_ratio < 0.60 else 5.00
            )
        return score

    def decide_event(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = self._legal(observation)
        groups = group_actions(legal)

        event_key = (
            "event",
            str(getattr(ctx, "encounter_id", "") or ""),
            int(_num(getattr(ctx, "total_floor", 0))),
        )
        scored = []
        for position, action in enumerate(groups.get("event_choose", [])):
            params = action.get("params") or {}
            handle = str(action.get("handle") or params.get("id") or position)
            score = self._event_value(ctx, action) - 0.01 * float(position)
            if self._attempt_count(event_key, handle) >= 2:
                score = _NEG
            scored.append((action, score))

        ranked = self._rank(legal, scored)
        if not ranked:
            return safe_fallback_decision(observation, "事件无可选项")

        chosen = ranked[0][0]
        handle = str(chosen.get("handle") or "")
        if handle:
            self._note_attempt(event_key, handle)

        params = chosen.get("params") or {}
        label = params.get("title") or params.get("description") or "默认选项"
        summary = f"事件选择：{label}"
        return self._finish(observation, ranked, summary)

    # -- 地图 -------------------------------------------------------------

    def _map_weights(self, ctx) -> dict:
        hp_ratio = _num(getattr(ctx, "hp_ratio", 1.0), 1.0)
        gold = _num(getattr(ctx, "gold", 0))
        act_index = int(_num(getattr(ctx, "act_index", 0)))

        weights = {
            "Monster": 1.00,
            "Elite": 1.10,
            "RestSite": 0.95,
            "Shop": 0.90,
            "Treasure": 1.60,
            "Unknown": 0.85,
            "Boss": 0.60,
            "SecondBoss": 0.40,
        }
        if hp_ratio < 0.45:
            weights["RestSite"] = 2.60
            weights["Elite"] = 0.05
            weights["Unknown"] = 0.45
            weights["Shop"] = 1.20
            weights["Monster"] = 0.80
        elif hp_ratio < 0.65:
            weights["RestSite"] = 1.70
            weights["Elite"] = 0.50
            weights["Unknown"] = 0.70
        elif hp_ratio > 0.80 and act_index < 2:
            weights["Elite"] = 1.90

        if gold >= 170.0 and weights["Shop"] < 1.20:
            weights["Shop"] = 1.35
        if act_index >= 2 and hp_ratio > 0.70:
            weights["Elite"] = max(weights["Elite"], 1.40)
        return weights

    def decide_map(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = self._legal(observation)
        groups = group_actions(legal)
        goes = groups.get("map_go", [])

        weights = self._map_weights(ctx)
        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:  # noqa: BLE001
            graph = None

        scored = []
        for action in goes:
            params = action.get("params") or {}
            node_type = str(params.get("type") or "Monster")
            base = _num(weights.get(node_type, 0.70), 0.70)
            score = base * 10.0
            col = params.get("col")
            row = params.get("row")
            if graph is not None and isinstance(col, int) and isinstance(row, int):
                try:
                    look = _num(graph.best_path_score(col, row, weights), 0.0)
                    score += 1.5 * look
                except Exception:  # noqa: BLE001
                    pass
            scored.append((action, score))

        if not scored:
            return safe_fallback_decision(observation, "地图无可达节点")

        ranked = self._rank(legal, scored)
        chosen = ranked[0][0]
        params = chosen.get("params") or {}
        node_type = str(params.get("type") or "Monster")
        summary = (
            f"路线：前往 {node_type}，"
            f"HP {int(_num(getattr(ctx, 'hp', 0)))}/{int(_num(getattr(ctx, 'max_hp', 0)))}，"
            f"金币 {int(_num(getattr(ctx, 'gold', 0)))}"
        )
        return self._finish(observation, ranked, summary)

    # -- 宝箱 / 幕间 ------------------------------------------------------

    def decide_treasure(self, observation: dict) -> AgentDecision:
        legal = self._legal(observation)
        groups = group_actions(legal)
        scored = [(action, 100.0) for action in groups.get("treasure_open", [])]
        if not scored:
            return self.decide_other(observation)
        ranked = self._rank(legal, scored)
        return self._finish(observation, ranked, "宝箱：开启并收取遗物")

    def decide_act(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = self._legal(observation)
        groups = group_actions(legal)
        scored = [(action, 100.0) for action in groups.get("act_proceed", [])]
        if not scored:
            return self.decide_other(observation)
        ranked = self._rank(legal, scored)
        summary = (
            f"进入下一幕：整备卡组与药水，当前 HP {int(_num(getattr(ctx, 'hp', 0)))}"
        )
        return self._finish(observation, ranked, summary)

    # -- 通用兜底 ---------------------------------------------------------

    def decide_other(self, observation: dict) -> AgentDecision:
        legal = self._legal(observation)
        if not legal:
            return safe_fallback_decision(observation, "无合法动作")
        groups = group_actions(legal)
        if groups.get("play_card") or groups.get("end_turn"):
            return self.decide_combat(observation)

        defaults = {
            "treasure_open": 100.0,
            "act_proceed": 100.0,
            "reward_take": 50.0,
            "card_take": 40.0,
            "map_go": 30.0,
            "rest_choose": 20.0,
            "event_choose": 20.0,
            "shop_buy": 10.0,
            "shop_leave": 6.0,
            "card_alternative": 0.0,
            "reward_skip": 0.0,
            "end_turn": 0.0,
            "use_potion": -5.0,
            "drop_potion": -20.0,
        }
        scored = []
        for action in legal:
            kind = str(action.get("kind") or "")
            scored.append((action, _num(defaults.get(kind, 1.0), 1.0)))

        ranked = self._rank(legal, scored)
        chosen = ranked[0][0]
        summary = f"通用阶段：选择 {chosen.get('kind') or '合法动作'}"
        return self._finish(observation, ranked, summary)

    # -- 选择界面 ---------------------------------------------------------

    def decide_selection(self, observation: dict, scope: dict = None) -> AgentDecision:
        ctx = extract_context(observation)

        if not isinstance(scope, dict) or not scope:
            scope = (
                observation.get("selectionScope")
                if isinstance(observation, dict)
                else {}
            )
        if not isinstance(scope, dict):
            scope = {}

        candidates = scope.get("candidates")
        if not isinstance(candidates, list):
            candidates = []
        candidates = [c for c in candidates if isinstance(c, dict)]

        if not candidates:
            return make_selection_decision(
                scope, [], prefer_cancel=True, summary="选择界面：无候选，直接取消"
            )

        prompt = str(scope.get("prompt") or "")
        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:  # noqa: BLE001
            intent = ""
        blob = (prompt + " " + intent).lower()

        discard_like = any(
            key in prompt
            for key in ("弃置", "消耗", "移除", "丢弃", "变形", "变化", "失去")
        ) or any(
            key in blob for key in ("discard", "exhaust", "remove", "transform", "lose")
        )
        upgrade_like = ("升级" in prompt) or ("upgrade" in blob)

        ranked_pairs = []
        for candidate in candidates:
            index = candidate.get("index")
            if not isinstance(index, int) or isinstance(index, bool):
                continue
            ranked_pairs.append((index, self._candidate_value(ctx, candidate)))

        if not ranked_pairs:
            return make_selection_decision(
                scope, [], prefer_cancel=True, summary="选择界面：候选索引缺失，取消"
            )

        if discard_like and not upgrade_like:
            ranked_pairs.sort(key=lambda pair: (pair[1], pair[0]))
            summary = "选择界面：弃置/消耗最低价值卡牌（优先诅咒、状态与基础牌）"
            prefer_min = True
        else:
            ranked_pairs.sort(key=lambda pair: (-pair[1], pair[0]))
            summary = "选择界面：按收益排序选取最高价值卡牌"
            prefer_min = False

        indices = [index for index, _ in ranked_pairs]
        cancelable = bool(scope.get("cancelable"))
        prefer_cancel = cancelable and bool(scope.get("allowEmpty")) and not indices

        return make_selection_decision(
            scope,
            indices,
            prefer_cancel=prefer_cancel,
            prefer_min=prefer_min,
            summary=summary,
        )


ALGORITHMS = {
    "silent_a0_claude_opus_5_5": (
        lambda params: SilentA0Bot(),
        {
            "display_name": "猎手A0 · Claude-Opus-5.5",
            "family": "Silent-A0",
            "color": "#a78bfa",
            "version": "1.0.0",
            "description": (
                "猎手 A0 专用代理：斩杀优先、按需格挡，围绕毒层、小刀与虚弱构建成长曲线；"
                "路线随血量/金币动态调整精英与火堆权重，商店优先移除基础牌，"
                "并严格记录已跳过卡牌奖励与商店/事件尝试次数以避免循环。"
            ),
        },
    ),
}
