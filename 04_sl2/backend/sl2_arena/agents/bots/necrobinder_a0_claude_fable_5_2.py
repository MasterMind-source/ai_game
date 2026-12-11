"""亡灵（Necrobinder）A0 机器人 —— Claude-Fable-5.2。

角色定位：
- 初始遗物：缚魂瓶（Bound Phylactery），召唤 Osty 协同作战，Osty 承伤是本角色的核心防御资源。
- 战斗经济：以 Osty 挡伤 + 自身格挡的双线防御换取铺场时间，星星（Stars）留给高价值的消耗与召唤。
- 成长曲线：前期优先 Powers / 召唤 / 力量敏捷，中期补 AOE 与斩杀，后期靠厄运（Doom）叠层收尾。
- 路线偏好：休息点 > 宝箱 > 精英（血量健康时）> 商店 > 未知 > 普通战斗。
- 治疗/删牌：血量低于 60% 优先休息，卡组膨胀或有诅咒时优先删牌。
- 药水：仅在致命威胁或血量危机时使用，否则保留。
- 选牌画面：按提示词区分「弃置/消耗/移除」（选最差牌）与「升级/获得/复制」（选最好牌）。

所有动作决策均返回 choose_action(action, summary=..., scored=[...])，
scored 为按分数降序、含最多三个互不相同候选（不足三个时给出全部合法动作）的 (action_dict, score)。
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
    enemy_incoming_damage,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)

ALGORITHM_ID = "necrobinder_a0_claude_fable_5_2"

_MAP_WEIGHTS = {
    "Monster": 1.0,
    "Elite": 2.3,
    "RestSite": 2.7,
    "Shop": 1.9,
    "Treasure": 2.9,
    "Unknown": 1.4,
    "Boss": 0.0,
    "SecondBoss": 0.0,
}

_NEGATIVE_HINTS = (
    "discard",
    "discarding",
    "exhaust",
    "remove",
    "destroy",
    "transform",
    "lose",
    "弃",
    "消耗",
    "移除",
    "失去",
    "销毁",
)

_POSITIVE_HINTS = (
    "upgrade",
    "add",
    "copy",
    "duplicate",
    "gain",
    "retain",
    "choose a card to add",
    "升级",
    "获得",
    "复制",
    "保留",
    "添加",
)


# ---------------------------------------------------------------------------
# 纯函数工具
# ---------------------------------------------------------------------------


def _num(value, default=0.0):
    """把任意值安全地转成有限浮点数。"""
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(out):
        return default
    return out


def _text(*parts):
    chunks = []
    for part in parts:
        if isinstance(part, str) and part:
            chunks.append(part)
    return " ".join(chunks)


def _card_text(card):
    if not isinstance(card, dict):
        return ""
    return _text(
        card.get("renderedDesc"),
        card.get("description"),
        card.get("text"),
        card.get("name"),
    )


def _card_name(card):
    if not isinstance(card, dict):
        return "未知卡牌"
    return str(card.get("name") or card.get("id") or "未知卡牌")


def _legal(observation):
    """提取当前合法动作（保持协议顺序，保证确定性）。"""
    raw = observation.get("legalActions") if isinstance(observation, dict) else None
    out = []
    for action in raw or []:
        if isinstance(action, dict) and action.get("actionId") is not None:
            out.append(action)
    return out


def _pick(pairs):
    """返回分数最高的动作与其分数。"""
    best = None
    best_score = -math.inf
    for action, score in pairs:
        value = _num(score, 0.0)
        if best is None or value > best_score:
            best = action
            best_score = value
    return best, best_score


def _ranked(pairs, summary, thinking=""):
    """构造 choose_action 决策：降序、首位即选中、最多三个互不相同候选。"""
    cleaned = []
    seen = set()
    for action, score in pairs:
        if not isinstance(action, dict):
            continue
        action_id = action.get("actionId")
        if action_id is None or action_id in seen:
            continue
        seen.add(action_id)
        cleaned.append((action, _num(score, 0.0)))
    if not cleaned:
        return None
    cleaned.sort(key=lambda item: item[1], reverse=True)
    top = cleaned[:3]
    try:
        return choose_action(
            top[0][0],
            summary=summary,
            thinking=thinking,
            scored=tuple(top),
        )
    except Exception:
        return None


def _threat(ctx):
    """返回 (扣除格挡后的净威胁, 原始总攻击伤害)。"""
    enemies = list(ctx.living_enemies or [])
    total = 0.0
    try:
        total = max(_num(total_incoming_damage(enemies), 0.0), 0.0)
    except Exception:
        total = 0.0
        for enemy in enemies:
            try:
                total += max(_num(enemy_incoming_damage(enemy), 0.0), 0.0)
            except Exception:
                continue
    block = max(_num(getattr(ctx, "block", 0), 0.0), 0.0)
    return max(total - block, 0.0), total


def _open_slots(ctx):
    slots = getattr(ctx, "open_potion_slots", ()) or ()
    try:
        return len(slots)
    except TypeError:
        return 0


def _features(card):
    try:
        return parse_card_features(card)
    except Exception:
        return None


def _effects(text):
    try:
        return parse_effect_text(text or "")
    except Exception:
        return None


def _canonical_node_type(value):
    raw = str(value or "").strip().lower().replace("_", "").replace(" ", "")
    mapping = {
        "monster": "Monster",
        "combat": "Monster",
        "battle": "Monster",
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
    return mapping.get(raw, str(value or "Unknown"))


# ---------------------------------------------------------------------------
# 机器人
# ---------------------------------------------------------------------------


class NecrobinderA0Bot(BaseArenaBot):
    """亡灵 A0 决策机器人。"""

    def __init__(self):
        init = getattr(super(), "__init__", None)
        if callable(init):
            try:
                init()
            except Exception:
                pass
        self._seed = ""
        self._skipped_card_rewards = set()
        self._screen_state = {}
        self._screen_choice = {}
        self._reset_state()

    # -- 生命周期 ---------------------------------------------------------

    def _reset_state(self):
        self._skipped_card_rewards = set()
        self._screen_state = {}
        self._screen_choice = {}

    def on_run_start(self, seed):
        self._seed = str(seed or "")
        self._reset_state()

    # -- 通用辅助 ---------------------------------------------------------

    def _screen_repeats(self, tag, actions, extra=""):
        """记录同屏签名，返回重复次数（用于防死循环）。"""
        handles = tuple(str(a.get("handle") or a.get("actionId")) for a in actions)
        signature = (extra, handles)
        previous = self._screen_state.get(tag)
        if previous is not None and previous[0] == signature:
            repeats = previous[1] + 1
        else:
            repeats = 0
        self._screen_state[tag] = (signature, repeats)
        return repeats

    def _card_cost(self, feats, energy):
        if bool(getattr(feats, "is_x_cost", False)):
            return max(energy, 0.0)
        cost = _num(getattr(feats, "energy_cost", 0.0), 0.0)
        if cost < 0:
            return max(energy, 0.0)
        return cost

    def _deck_stats(self, ctx):
        attacks = skills = powers = curses = 0
        for card in ctx.master_deck or []:
            if not isinstance(card, dict):
                continue
            ctype = str(card.get("type") or card.get("cardType") or "").lower()
            if ctype.startswith("attack"):
                attacks += 1
            elif ctype.startswith("skill"):
                skills += 1
            elif ctype.startswith("power"):
                powers += 1
            if ctype.startswith("curse") or ctype.startswith("status"):
                curses += 1
        return {
            "attack": attacks,
            "skill": skills,
            "power": powers,
            "curse": curses,
            "total": attacks + skills + powers + curses,
        }

    def _deck_upgradeable(self, ctx):
        for card in ctx.master_deck or []:
            if not isinstance(card, dict):
                continue
            ctype = str(card.get("type") or card.get("cardType") or "").lower()
            if ctype.startswith("curse") or ctype.startswith("status"):
                continue
            level = card.get("upgrade")
            if level is None:
                level = card.get("upgraded")
            if level in (0, False, None):
                return True
        return False

    def _card_power(self, feats, card=None):
        """卡牌长期价值（用于奖励、商店与选择界面）。"""
        if feats is None:
            return 0.0
        damage = _num(getattr(feats, "total_damage", 0.0))
        if damage <= 0:
            damage = _num(getattr(feats, "damage", 0.0))
        score = 0.0
        score += min(damage, 30.0) * 0.28
        score += min(max(_num(getattr(feats, "block", 0.0)), 0.0), 20.0) * 0.22
        score += 1.8 * max(_num(getattr(feats, "draw", 0.0)), 0.0)
        score += 2.6 * max(_num(getattr(feats, "energy_gain", 0.0)), 0.0)
        score += 1.4 * max(_num(getattr(feats, "star_gain", 0.0)), 0.0)
        score += 2.4 * max(_num(getattr(feats, "gain_strength", 0.0)), 0.0)
        score += 2.0 * max(_num(getattr(feats, "gain_dexterity", 0.0)), 0.0)
        score += 2.0 * max(_num(getattr(feats, "gain_focus", 0.0)), 0.0)
        score += 1.4 * max(_num(getattr(feats, "apply_vulnerable", 0.0)), 0.0)
        score += 1.2 * max(_num(getattr(feats, "apply_weak", 0.0)), 0.0)
        score += 1.0 * max(_num(getattr(feats, "apply_poison", 0.0)), 0.0)
        score += 0.8 * max(_num(getattr(feats, "heal", 0.0)), 0.0)
        if bool(getattr(feats, "is_aoe", False)):
            score += 1.5
        rarity = str(getattr(feats, "rarity", "") or "").lower()
        if "rare" in rarity:
            score += 2.2
        elif "uncommon" in rarity:
            score += 1.0
        if "power" in str(getattr(feats, "card_type", "") or "").lower():
            score += 1.8
        score -= max(_num(getattr(feats, "energy_cost", 0.0), 0.0), 0.0) * 0.35
        if bool(getattr(feats, "is_curse_or_status", False)) or bool(
            getattr(feats, "unplayable", False)
        ):
            score -= 12.0
        low = _card_text(card).lower() if isinstance(card, dict) else ""
        if any(key in low for key in ("doom", "厄运", "末日")):
            score += 1.6
        if any(key in low for key in ("summon", "召唤", "osty", "缚魂")):
            score += 1.5
        return score

    def _reward_card_value(self, card, feats, deck_stats):
        score = self._card_power(feats, card)
        total = max(deck_stats.get("total", 0), 1)
        ctype = str(
            (card or {}).get("type") or (card or {}).get("cardType") or ""
        ).lower()
        if ctype.startswith("attack"):
            if deck_stats.get("attack", 0) > max(deck_stats.get("skill", 0), 1) * 2:
                score -= 0.8
        elif ctype.startswith("skill"):
            if deck_stats.get("skill", 0) * 3 < total:
                score += 0.6
        elif ctype.startswith("power"):
            score += 0.8
        if deck_stats.get("total", 0) >= 32:
            score -= 0.6
        return score

    # -- 战斗 -------------------------------------------------------------

    def _play_score(self, ctx, action, card, feats, threat, incoming):
        hp = max(_num(ctx.hp), 0.0)
        max_hp = max(_num(ctx.max_hp, 1.0), 1.0)
        hp_ratio = hp / max_hp
        energy = max(_num(ctx.energy), 0.0)
        living = list(ctx.living_enemies or [])

        if bool(getattr(feats, "is_curse_or_status", False)) or bool(
            getattr(feats, "unplayable", False)
        ):
            return -60.0

        cost = self._card_cost(feats, energy)
        star_cost = max(_num(getattr(feats, "star_cost", 0.0)), 0.0)

        damage = _num(getattr(feats, "total_damage", 0.0))
        if damage <= 0:
            hits = max(_num(getattr(feats, "hits", 1.0), 1.0), 1.0)
            damage = _num(getattr(feats, "damage", 0.0)) * hits
        block = max(_num(getattr(feats, "block", 0.0)), 0.0)
        heal = max(_num(getattr(feats, "heal", 0.0)), 0.0)
        draw = max(_num(getattr(feats, "draw", 0.0)), 0.0)
        energy_gain = max(_num(getattr(feats, "energy_gain", 0.0)), 0.0)
        star_gain = max(_num(getattr(feats, "star_gain", 0.0)), 0.0)
        strength = max(_num(getattr(feats, "gain_strength", 0.0)), 0.0)
        dexterity = max(_num(getattr(feats, "gain_dexterity", 0.0)), 0.0)
        focus = max(_num(getattr(feats, "gain_focus", 0.0)), 0.0)
        vulnerable = max(_num(getattr(feats, "apply_vulnerable", 0.0)), 0.0)
        weak = max(_num(getattr(feats, "apply_weak", 0.0)), 0.0)
        poison = max(_num(getattr(feats, "apply_poison", 0.0)), 0.0)

        score = 0.0

        if damage > 0:
            score += min(damage, 45.0) * 0.55
            if bool(getattr(feats, "is_aoe", False)) and len(living) > 1:
                score += 2.6 * min(len(living) - 1, 4)
            target = None
            try:
                target = target_enemy_for_action(ctx, action)
            except Exception:
                target = None
            if isinstance(target, dict) and target and not target.get("dead"):
                try:
                    if feats.can_kill(target):
                        score += 26.0
                        if len(living) <= 1:
                            score += 32.0
                    elif _num(effective_hp(target), 99.0) <= 12.0:
                        score += 1.6
                except Exception:
                    pass

        if block > 0:
            if threat > 0:
                score += min(block, threat) * 0.62 + 2.6
            else:
                score += min(block, 6.0) * 0.18

        if heal > 0:
            score += heal * (0.85 if hp_ratio < 0.55 else 0.28)

        if hp > 0 and threat >= hp:
            score += 9.0 * min(1.0, block / hp)
            score += 7.0 * min(1.0, heal / hp)

        score += 1.9 * draw
        score += 3.8 * energy_gain
        score += 1.5 * star_gain
        score += 2.9 * strength
        score += 2.5 * dexterity
        score += 2.5 * focus
        score += 2.3 * vulnerable
        score += 2.0 * weak
        score += 1.4 * poison

        ctype = str(getattr(feats, "card_type", "") or "").lower()
        if "power" in ctype:
            score += 3.6 + 3.0 * (1.0 - hp_ratio)

        low = _card_text(card).lower()
        if any(key in low for key in ("doom", "厄运", "末日")):
            score += 2.4
        if any(key in low for key in ("summon", "召唤", "osty", "缚魂")):
            score += 2.0
        if any(key in low for key in ("soul", "灵魂", "star", "星")):
            score += 0.8

        score -= cost * 1.5
        score -= star_cost * 0.30
        if bool(getattr(feats, "exhausts", False)):
            score -= 0.35
        if bool(getattr(feats, "ethereal", False)):
            score += 0.5

        has_signal = any(
            value > 0
            for value in (
                damage,
                block,
                heal,
                draw,
                energy_gain,
                star_gain,
                strength,
                dexterity,
                focus,
                vulnerable,
                weak,
                poison,
            )
        )
        if not has_signal:
            score += 1.2

        return score

    def _potion_score(self, ctx, action, threat, incoming):
        params = action.get("params") or {}
        text = _text(params.get("renderedDesc"), params.get("description"))
        eff = _effects(text)
        hp = max(_num(ctx.hp), 0.0)
        max_hp = max(_num(ctx.max_hp, 1.0), 1.0)
        hp_ratio = hp / max_hp
        score = 0.2
        if eff is not None:
            score += _num(getattr(eff, "damage", 0.0)) * 0.7
            score += _num(getattr(eff, "block", 0.0)) * (0.6 if threat > 0 else 0.1)
            score += _num(getattr(eff, "heal", 0.0)) * (
                1.1 if hp_ratio < 0.45 else 0.15
            )
            score += 2.0 * _num(getattr(eff, "obtain_relic", 0.0))
        if hp > 0 and threat >= hp:
            score += 10.0
        if score < 1.0 and hp_ratio > 0.6 and threat <= 0:
            score = -1.0
        return score

    def _combat_score(self, ctx, action, threat, incoming):
        kind = str(action.get("kind") or "")
        energy = max(_num(ctx.energy), 0.0)
        if kind == "play_card":
            try:
                card = card_for_action(ctx, action) or {}
            except Exception:
                card = {}
            feats = _features(card)
            if feats is None:
                return 0.0
            return self._play_score(ctx, action, card, feats, threat, incoming)
        if kind == "end_turn":
            return 0.7 + (2.6 if energy <= 0 else 0.0)
        if kind == "use_potion":
            return self._potion_score(ctx, action, threat, incoming)
        if kind == "drop_potion":
            return -30.0
        return 0.0

    def _combat_summary(self, ctx, best, threat, incoming):
        kind = str((best or {}).get("kind") or "")
        turn = int(_num(ctx.turn, 0))
        energy = int(_num(ctx.energy, 0))
        if kind == "play_card":
            card = {}
            try:
                card = card_for_action(ctx, best) or {}
            except Exception:
                card = {}
            return (
                f"第{turn}回合：打出「{_card_name(card)}」，净威胁 {int(threat)}，"
                f"能量 {energy}"
            )
        if kind == "end_turn":
            return f"第{turn}回合：结束回合，保留能量 {energy}，预计承伤 {int(threat)}"
        if kind == "use_potion":
            params = best.get("params") or {}
            label = _text(params.get("name"), params.get("title")) or "药水"
            return f"第{turn}回合：使用「{label}」应对威胁 {int(threat)}"
        return f"第{turn}回合：稳固节奏，净威胁 {int(threat)}，能量 {energy}"

    def decide_combat(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="战斗中无合法动作")
            threat, incoming = _threat(ctx)
            scored = []
            for action in actions:
                try:
                    value = self._combat_score(ctx, action, threat, incoming)
                except Exception:
                    value = 0.0
                scored.append((action, value))
            best, _ = _pick(scored)
            summary = self._combat_summary(ctx, best, threat, incoming)
            decision = _ranked(scored, summary)
            if decision is not None:
                return decision
        except Exception:
            pass
        return safe_fallback_decision(observation, reason="战斗决策安全兜底")

    # -- 选牌 / 奖励 -------------------------------------------------------

    def decide_card_reward(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="选牌阶段无合法动作")

            key = (ctx.act_index, ctx.total_floor)
            has_alternative = any(
                str(a.get("kind")) == "card_alternative" for a in actions
            )
            blocked = key in self._skipped_card_rewards and has_alternative
            deck_stats = self._deck_stats(ctx)

            scored = []
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind == "card_take":
                    try:
                        card = card_for_action(ctx, action) or {}
                    except Exception:
                        card = {}
                    feats = _features(card)
                    value = self._reward_card_value(card, feats, deck_stats)
                    if blocked:
                        value = -40.0
                elif kind == "card_alternative":
                    try:
                        alternative = str(
                            classify_card_alternative(action) or ""
                        ).lower()
                    except Exception:
                        alternative = ""
                    value = (
                        1.4 if alternative in ("skip", "cancel", "leave", "") else 0.5
                    )
                else:
                    value = -1.0
                scored.append((action, value))

            best, best_score = _pick(scored)
            if best is None:
                return safe_fallback_decision(observation, reason="选牌阶段无候选")

            best_kind = str(best.get("kind") or "")
            if best_kind == "card_take" and best_score > 1.4 and not blocked:
                try:
                    card = card_for_action(ctx, best) or {}
                except Exception:
                    card = {}
                summary = f"第{int(_num(ctx.total_floor, 0))}层：抓取「{_card_name(card)}」强化卡组"
            else:
                if has_alternative:
                    self._skipped_card_rewards.add(key)
                summary = f"第{int(_num(ctx.total_floor, 0))}层：跳过本次卡牌奖励，保持卡组精简"

            decision = _ranked(scored, summary)
            if decision is not None:
                return decision
        except Exception:
            pass
        return safe_fallback_decision(observation, reason="选牌决策安全兜底")

    def decide_reward(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="奖励阶段无合法动作")

            key = (ctx.act_index, ctx.total_floor)
            blocked = key in self._skipped_card_rewards
            slots = _open_slots(ctx)

            scored = []
            taken_label = ""
            for action in actions:
                kind = str(action.get("kind") or "")
                value = 0.0
                if kind == "reward_take":
                    params = action.get("params") or {}
                    rtype = str(
                        params.get("type") or params.get("rewardType") or ""
                    ).lower()
                    if "gold" in rtype:
                        value = 5.0
                    elif "relic" in rtype:
                        value = 9.0
                    elif "potion" in rtype:
                        value = 3.2 if slots > 0 else 0.1
                    elif "card" in rtype:
                        value = 0.2 if blocked else 4.2
                    else:
                        value = 2.0
                elif kind == "reward_skip":
                    value = 0.8
                scored.append((action, value))

            best, _ = _pick(scored)
            if best is not None and str(best.get("kind")) == "reward_take":
                params = best.get("params") or {}
                rtype = str(params.get("type") or params.get("rewardType") or "奖励")
                taken_label = rtype
                summary = f"第{int(_num(ctx.total_floor, 0))}层：领取奖励（{rtype}）"
            else:
                summary = f"第{int(_num(ctx.total_floor, 0))}层：结束奖励界面，继续推进"

            decision = _ranked(scored, summary)
            if decision is not None:
                return decision
            if taken_label:
                pass
        except Exception:
            pass
        return safe_fallback_decision(observation, reason="奖励决策安全兜底")

    # -- 地图 -------------------------------------------------------------

    def decide_map(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="地图阶段无合法动作")

            hp = max(_num(ctx.hp), 0.0)
            max_hp = max(_num(ctx.max_hp, 1.0), 1.0)
            hp_ratio = hp / max_hp
            gold = _num(ctx.gold, 0.0)

            weights = dict(_MAP_WEIGHTS)
            if hp_ratio < 0.45:
                weights["RestSite"] = 6.0
                weights["Elite"] = 0.5
                weights["Unknown"] = 0.8
                weights["Shop"] = 2.6
            elif hp_ratio < 0.7:
                weights["RestSite"] = 3.8
                weights["Elite"] = 1.6
            elif hp_ratio > 0.85:
                weights["Elite"] = 2.9
            if gold < 60:
                weights["Shop"] = 0.8

            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None

            scored = []
            best_label = "继续前进"
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind != "map_go":
                    scored.append((action, 0.0))
                    continue
                params = action.get("params") or {}
                col = int(_num(params.get("col"), 0))
                row = int(_num(params.get("row"), 0))
                node_type = _canonical_node_type(params.get("type"))
                path = 0.0
                if graph is not None:
                    try:
                        path = _num(graph.best_path_score(col, row, weights), 0.0)
                    except Exception:
                        path = 0.0
                bonus = 0.0
                if node_type == "RestSite":
                    bonus += 3.2 if hp_ratio < 0.7 else 0.5
                elif node_type == "Elite":
                    bonus += 1.6 if hp_ratio > 0.7 else -1.6
                elif node_type == "Shop":
                    bonus += 1.5 if gold >= 120 else -1.0
                elif node_type == "Treasure":
                    bonus += 2.0
                elif node_type == "Unknown":
                    bonus += 0.6
                value = path * 2.0 + bonus
                scored.append((action, value))

            best, _ = _pick(scored)
            if best is not None:
                params = best.get("params") or {}
                best_label = _canonical_node_type(params.get("type"))
            summary = f"选路：前往「{best_label}」，当前血量 {int(hp)}/{int(max_hp)}"
            decision = _ranked(scored, summary)
            if decision is not None:
                return decision
        except Exception:
            pass
        return safe_fallback_decision(observation, reason="地图决策安全兜底")

    # -- 商店 -------------------------------------------------------------

    def decide_shop(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="商店无合法动作")

            key = f"{int(_num(ctx.act_index, 0))}:{int(_num(ctx.total_floor, 0))}"
            repeats = self._screen_repeats("shop", actions, key)
            stalled = repeats >= 2

            gold = _num(ctx.gold, 0.0)
            slots = _open_slots(ctx)
            deck_stats = self._deck_stats(ctx)

            scored = []
            for action in actions:
                kind = str(action.get("kind") or "")
                value = 0.0
                if kind == "shop_leave":
                    value = 0.6
                    if gold < 40:
                        value += 1.5
                    if stalled:
                        value += 4.0
                elif kind == "shop_buy":
                    params = action.get("params") or {}
                    entry = str(params.get("entryType") or "").lower()
                    if not entry:
                        try:
                            entry = str(classify_shop_action(action) or "").lower()
                        except Exception:
                            entry = "other"
                    cost = _num(params.get("cost"), 0.0)
                    if cost > gold:
                        value = -50.0
                    elif entry == "card_removal":
                        value = 7.0 + (3.0 if deck_stats.get("curse", 0) > 0 else 0.0)
                        if deck_stats.get("total", 0) <= 12:
                            value -= 3.5
                    elif entry == "relic":
                        value = 6.5
                    elif entry == "card":
                        try:
                            card = card_for_action(ctx, action) or {}
                        except Exception:
                            card = {}
                        feats = _features(card)
                        value = 1.2 + 0.55 * self._reward_card_value(
                            card, feats, deck_stats
                        )
                    elif entry == "potion":
                        value = 2.6 if slots > 0 else -3.0
                    else:
                        value = 1.0
                    value -= cost * 0.012
                    if stalled:
                        value -= 8.0
                scored.append((action, value))

            best, best_score = _pick(scored)
            if (
                best is not None
                and str(best.get("kind")) == "shop_buy"
                and best_score > 0.6
            ):
                params = best.get("params") or {}
                label = _text(params.get("title"), params.get("name"), params.get("id"))
                summary = f"商店购买：{label or '商品'}，剩余金币 {int(gold)}"
            else:
                summary = f"商店离开：保留金币 {int(gold)}，等待后续关键购买"
            decision = _ranked(scored, summary)
            if decision is not None:
                return decision
        except Exception:
            pass
        return safe_fallback_decision(observation, reason="商店决策安全兜底")

    # -- 休息处 -----------------------------------------------------------

    def decide_rest(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="休息处无合法动作")

            hp = max(_num(ctx.hp), 0.0)
            max_hp = max(_num(ctx.max_hp, 1.0), 1.0)
            hp_ratio = hp / max_hp
            missing = max(max_hp - hp, 0.0)

            scored = []
            best_label = "休息"
            for action in actions:
                kind = str(action.get("kind") or "")
                value = 0.0
                if kind == "rest_choose":
                    try:
                        choice = str(classify_rest_action(action) or "").lower()
                    except Exception:
                        choice = ""
                    params = action.get("params") or {}
                    label = _text(params.get("title"), params.get("id")).lower()
                    if "rest" in choice or "heal" in choice or "休息" in label:
                        value = 3.0 + min(missing, max_hp * 0.35) * 0.25
                        if hp_ratio < 0.6:
                            value += 3.0
                        best_label = "休息"
                    elif "smith" in choice or "upgrade" in choice or "锻造" in label:
                        value = 4.0 if hp_ratio >= 0.6 else 1.2
                        value += 1.0 if self._deck_upgradeable(ctx) else -4.0
                        best_label = "锻造"
                    else:
                        value = 1.5
                        best_label = "特殊选项"
                scored.append((action, value))

            summary = f"休息处选择「{best_label}」，血量 {int(hp)}/{int(max_hp)}"
            decision = _ranked(scored, summary)
            if decision is not None:
                return decision
        except Exception:
            pass
        return safe_fallback_decision(observation, reason="休息处决策安全兜底")

    # -- 事件 -------------------------------------------------------------

    def decide_event(self, observation):
        try:
            ctx = extract_context(observation)
            actions = _legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="事件无合法动作")

            key = f"{int(_num(ctx.act_index, 0))}:{int(_num(ctx.total_floor, 0))}"
            repeats = self._screen_repeats("event", actions, key)
            previous = self._screen_choice.get("event")

            hp = max(_num(ctx.hp), 0.0)
            max_hp = max(_num(ctx.max_hp, 1.0), 1.0)
            hp_ratio = hp / max_hp

            scored = []
            best_label = "稳妥选项"
            for action in actions:
                kind = str(action.get("kind") or "")
                value = 0.0
                if kind == "event_choose":
                    params = action.get("params") or {}
                    text = _text(
                        params.get("renderedDesc"),
                        params.get("description"),
                        params.get("title"),
                    )
                    eff = _effects(text)
                    value = 1.0
                    if eff is not None:
                        value += 4.0 * _num(getattr(eff, "max_hp_gain", 0.0))
                        value -= 5.0 * _num(getattr(eff, "max_hp_loss", 0.0))
                        value -= _num(getattr(eff, "hp_loss", 0.0)) * (
                            1.2 if hp_ratio < 0.6 else 0.5
                        )
                        value += 0.15 * _num(getattr(eff, "gold_gain", 0.0))
                        value -= 0.06 * _num(getattr(eff, "gold_loss", 0.0))
                        value += 6.0 * _num(getattr(eff, "obtain_relic", 0.0))
                        value += 2.0 * _num(getattr(eff, "obtain_card", 0.0))
                        value += 1.6 * _num(getattr(eff, "remove_card", 0.0))
                        value += 1.4 * _num(getattr(eff, "upgrade_card", 0.0))
                        value -= 7.0 * _num(getattr(eff, "curse_risk", 0.0))
                    low = text.lower()
                    if any(
                        token in low for token in ("离开", "leave", "拒绝", "decline")
                    ):
                        value += 0.2
                    best_label = (
                        _text(params.get("title"), params.get("id")) or "事件选项"
                    )
                scored.append((action, value))

            if repeats >= 1 and previous is not None:
                scored = [
                    (a, value - 15.0) if a.get("actionId") == previous else (a, value)
                    for a, value in scored
                ]
            if repeats >= 3 and scored:
                last_id = scored[-1][0].get("actionId")
                scored = [
                    (a, value + 50.0) if a.get("actionId") == last_id else (a, value)
                    for a, value in scored
                ]

            best, _ = _pick(scored)
            if best is not None:
                self._screen_choice["event"] = best.get("actionId")
                params = best.get("params") or {}
                best_label = _text(params.get("title"), params.get("id")) or best_label

            summary = f"事件选择「{best_label}」，血量 {int(hp)}/{int(max_hp)}"
            decision = _ranked(scored, summary)
            if decision is not None:
                return decision
        except Exception:
            pass
        return safe_fallback_decision(observation, reason="事件决策安全兜底")

    # -- 宝箱 / 章节推进 ---------------------------------------------------

    def decide_treasure(self, observation):
        try:
            actions = _legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="宝箱无合法动作")
            scored = []
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind == "treasure_open":
                    value = 6.0
                elif kind in ("treasure_leave", "reward_skip", "shop_leave"):
                    value = 0.5
                else:
                    value = 1.0
                scored.append((action, value))
            decision = _ranked(scored, "宝箱：开启获取遗物与金币")
            if decision is not None:
                return decision
        except Exception:
            pass
        return safe_fallback_decision(observation, reason="宝箱决策安全兜底")

    def decide_act(self, observation):
        try:
            actions = _legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="章节推进无合法动作")
            scored = []
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind == "act_proceed":
                    value = 6.0
                elif kind in ("reward_skip", "shop_leave"):
                    value = 0.5
                else:
                    value = 1.0
                scored.append((action, value))
            decision = _ranked(scored, "章节推进：进入下一幕")
            if decision is not None:
                return decision
        except Exception:
            pass
        return safe_fallback_decision(observation, reason="章节推进安全兜底")

    # -- 选择界面 ---------------------------------------------------------

    def decide_selection(self, observation, scope):
        try:
            scope = scope or {}
            candidates = [
                c for c in (scope.get("candidates") or []) if isinstance(c, dict)
            ]
            if not candidates:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=bool(scope.get("cancelable")),
                    summary="无候选，取消选择",
                )

            try:
                intent = str(classify_selection_intent(scope) or "").lower()
            except Exception:
                intent = ""
            prompt = _text(scope.get("prompt")).lower()
            screen = str(scope.get("screen") or "")
            blob = intent + " " + prompt

            negative = any(token in blob for token in _NEGATIVE_HINTS)
            if not negative:
                positive = any(token in blob for token in _POSITIVE_HINTS)
                if not positive:
                    positive = "NChooseABundleSelectionScreen" in screen
                if not positive:
                    positive = True
            else:
                positive = False

            values = [self._selection_value(card) for card in candidates]
            indexed = list(range(len(candidates)))
            if positive:
                indexed.sort(key=lambda i: (-values[i], i))
            else:
                indexed.sort(key=lambda i: (values[i], i))

            order = []
            for position in indexed:
                candidate = candidates[position]
                raw_index = candidate.get("index")
                order.append(int(_num(raw_index, position)))

            min_pick = max(int(_num(scope.get("min"), 0)), 0)
            max_pick = int(_num(scope.get("max"), 0))
            if max_pick <= 0:
                max_pick = max(min_pick, 1)
            take = min(max(max_pick, min_pick), len(order))
            take = max(take, min_pick)
            take = min(take, len(order))

            if take <= 0:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=bool(scope.get("cancelable")),
                    summary="无需选择，跳过",
                )

            chosen = order[:take]
            mode = "挑选最优卡牌" if positive else "剔除最差卡牌"
            summary = f"{mode}：共 {len(order)} 个候选，选择 {take} 个"
            return make_selection_decision(
                scope,
                chosen,
                prefer_cancel=False,
                prefer_min=(min_pick == 0 and not positive),
                summary=summary,
            )
        except Exception:
            return safe_fallback_decision(observation, reason="选择界面安全兜底")

    def _selection_value(self, card):
        feats = _features(card)
        value = self._card_power(feats, card)
        ctype = str(card.get("type") or card.get("cardType") or "").lower()
        if "curse" in ctype or "status" in ctype:
            value -= 8.0
        elif "power" in ctype:
            value += 1.5
        rarity = str(card.get("rarity") or "").lower()
        if "rare" in rarity:
            value += 1.5
        elif "uncommon" in rarity:
            value += 0.6
        if _num(card.get("upgrade"), 0.0) > 0:
            value += 0.4
        return value

    # -- 其它 / 兜底路由 ---------------------------------------------------

    def decide_other(self, observation):
        try:
            if isinstance(observation, dict) and observation.get("selectionScope"):
                return self.decide_selection(
                    observation, observation.get("selectionScope")
                )

            actions = _legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="无可判定动作")

            kinds = {str(a.get("kind") or "") for a in actions}
            if "play_card" in kinds or "end_turn" in kinds or "use_potion" in kinds:
                return self.decide_combat(observation)
            if "card_take" in kinds or "card_alternative" in kinds:
                return self.decide_card_reward(observation)
            if "reward_take" in kinds or "reward_skip" in kinds:
                return self.decide_reward(observation)
            if "map_go" in kinds:
                return self.decide_map(observation)
            if "shop_buy" in kinds or "shop_leave" in kinds:
                return self.decide_shop(observation)
            if "rest_choose" in kinds:
                return self.decide_rest(observation)
            if "event_choose" in kinds:
                return self.decide_event(observation)
            if "treasure_open" in kinds:
                return self.decide_treasure(observation)
            if "act_proceed" in kinds:
                return self.decide_act(observation)

            scored = []
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind.endswith("_skip") or kind.endswith("_leave"):
                    value = 0.5
                else:
                    value = 1.0
                scored.append((action, value))
            decision = _ranked(scored, "常规动作：按默认优先级推进")
            if decision is not None:
                return decision
        except Exception:
            pass
        return safe_fallback_decision(observation, reason="通用决策安全兜底")


ALGORITHMS = {
    ALGORITHM_ID: (
        lambda params=None: NecrobinderA0Bot(),
        {
            "display_name": "亡灵A0 · Claude-Fable-5.2",
            "family": "Necrobinder-A0",
            "color": "#e879f9",
            "version": "1.0.0",
            "description": (
                "亡灵（Necrobinder）A0 机器人：以缚魂瓶召唤 Osty 与厄运叠层为核心，"
                "稳健选路、精简卡组、危机才用药水，所有决策给出三名排序候选。"
            ),
        },
    ),
}
