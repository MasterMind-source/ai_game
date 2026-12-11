"""愚者 A0 · Claude-Sonnet-5.5

角色：FOOL（愚者），觉醒等级 0，起始遗物 Song Bow。
战斗内：先算斩杀与当回合来伤，再谈牌面性价比；低费/铺垫牌（抽牌、能量、
力量敏捷集中）先行，攻击牌跟在易伤、虚弱之后，贴合 Song Bow 的牌序节奏。
战斗外：先补牌组短板（格挡密度、抽牌、AOE、成长），再谈稀有度；
血量与金币决定路线胃口，药水在精英/首领与濒死时才交。
选择屏：按"移除/升级/挑选"三类意图分别排序，绝不动隐藏信息。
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
    effective_hp,
    enemy_intent_tags,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)

_CHARACTER = "FOOL"
_ASCENSION = 0
_BIG = 1_000_000.0

_COMBAT_KINDS = frozenset({"play_card", "end_turn", "use_potion", "drop_potion"})

_BASIC_NAMES = frozenset(
    {
        "strike",
        "defend",
        "打击",
        "防御",
        "strike_ironclad",
        "defend_ironclad",
        "strike_silent",
        "defend_silent",
    }
)


# --------------------------------------------------------------------------- 工具


def _num(value, default=0.0):
    """把任意输入安全转成有限浮点数。"""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(out):
        return default
    return out


def _f(features, name, default=0):
    """从 CardFeatures / EffectFeatures 中取值，缺失或异常时回退默认值。"""
    if features is None:
        return default
    try:
        value = getattr(features, name, default)
    except Exception:
        return default
    if value is None:
        return default
    return value


def _features(card):
    if not isinstance(card, dict) or not card:
        return None
    try:
        return parse_card_features(card)
    except Exception:
        return None


def _text(obj):
    """拼接卡牌 / 选项上的可读文案，用于通用效果解析。"""
    if not isinstance(obj, dict):
        return str(obj or "")
    parts = []
    for key in (
        "renderedDesc",
        "description",
        "title",
        "name",
        "prompt",
        "text",
        "label",
    ):
        value = obj.get(key)
        if isinstance(value, str) and value:
            parts.append(value)
    return " ".join(parts)


def _effect(text):
    if not text or not isinstance(text, str):
        return None
    try:
        return parse_effect_text(text)
    except Exception:
        return None


# --------------------------------------------------------------------------- 机器人


class FoolA0Bot(BaseArenaBot):
    """愚者（FOOL）觉醒 0 的确定性机器人。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._skipped_card_rewards = set()
        self._stall = {}

    # ------------------------------------------------------------------ 生命周期

    def _reset_run_state(self):
        self._skipped_card_rewards = set()
        self._stall = {}

    def on_run_start(self, seed: str) -> None:
        self._reset_run_state()
        try:
            super().on_run_start(seed)
        except Exception:
            pass

    # ------------------------------------------------------------------ 基础读取

    def _ctx(self, observation):
        try:
            return extract_context(observation)
        except Exception:
            return None

    def _legal(self, observation):
        actions = observation.get("legalActions") or []
        out = []
        for action in actions:
            if isinstance(action, dict) and isinstance(action.get("actionId"), int):
                out.append(action)
        return out

    def _signature(self, observation, actions):
        handles = tuple(sorted(str(a.get("handle", "")) for a in actions))
        return (
            observation.get("awaiting"),
            observation.get("actIndex"),
            observation.get("totalFloor"),
            observation.get("encounterId"),
            handles,
        )

    def _bump_stall(self, observation, actions):
        """连续两次以上看到同一屏同一批选项，说明当前选择没有推进，应当退出。"""
        sig = self._signature(observation, actions)
        count = self._stall.get(sig, 0) + 1
        if len(self._stall) > 256:
            self._stall = {k: v for k, v in self._stall.items() if v > 1}
        self._stall[sig] = count
        return count >= 3

    def _card(self, ctx, action):
        """按协议字段解析出完整卡牌对象。"""
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = None
        if isinstance(card, dict) and card:
            return card
        params = action.get("params") or {}
        if ctx is None:
            return {}
        cid = params.get("cardInstanceId")
        if cid:
            for card in ctx.hand or ():
                if isinstance(card, dict) and card.get("cardInstanceId") == cid:
                    return card
        index = params.get("handIndex")
        if isinstance(index, int) and 0 <= index < len(ctx.hand or ()):
            return ctx.hand[index]
        return {}

    # ------------------------------------------------------------------ 输出封装

    def _rank_rows(self, ranked, chosen, limit=3):
        """去重 + 降序 + 把实际选择顶到第一位，最多返回 limit 条。"""
        chosen_id = chosen.get("actionId")
        seen = set()
        ordered = []
        for action, score in ranked:
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if not isinstance(aid, int) or aid in seen:
                continue
            seen.add(aid)
            ordered.append((action, _num(score, -_BIG)))
        ordered.sort(key=lambda pair: (-pair[1], pair[0].get("actionId", 0)))

        natural = bool(ordered) and ordered[0][0].get("actionId") == chosen_id
        head = None
        rest = []
        for row in ordered:
            if head is None and row[0].get("actionId") == chosen_id:
                head = row
            else:
                rest.append(row)
        if head is None:
            head = (chosen, (ordered[0][1] + 1.0) if ordered else 1.0)
        elif not natural:
            head = (head[0], ordered[0][1] + 1.0)

        rows = [head]
        for row in rest:
            if len(rows) >= limit:
                break
            rows.append(row)

        stable = [rows[0]]
        for row in rows[1:]:
            if row[1] >= stable[-1][1]:
                row = (row[0], stable[-1][1] - 1.0)
            stable.append(row)
        return tuple(stable)

    def _emit(self, observation, chosen, ranked, summary, thinking=""):
        rows = self._rank_rows(ranked, chosen)
        try:
            return choose_action(
                chosen, summary=summary, thinking=thinking, scored=rows
            )
        except Exception:
            return safe_fallback_decision(observation, reason="决策兜底")

    def _summary_for(self, ctx, action):
        kind = action.get("kind")
        if kind == "end_turn":
            return "结束回合，保留手牌进入下一轮"
        if kind == "use_potion":
            return "交出药剂稳住当回合血线"
        if kind == "drop_potion":
            return "处置冗余药剂，给关键药水腾位"
        if kind == "reward_take":
            params = action.get("params") or {}
            return "领取收益：" + str(params.get("type") or "奖励")
        if kind == "reward_skip":
            return "放弃收益，避免污染牌组"
        if kind == "shop_leave":
            return "本次不采买，留下金币给后面的商店"
        if kind == "act_proceed":
            return "推进到下一幕"
        if kind == "treasure_open":
            return "开启宝箱"
        if kind == "map_go":
            params = action.get("params") or {}
            return "前往 " + str(params.get("type") or "下一个节点")
        return "按当前局面择优"

    def _decide_with(self, observation, scorer, summary_fn=None):
        ctx = self._ctx(observation)
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, reason="没有合法动作")
        ranked = []
        for action in actions:
            try:
                value = scorer(ctx, action)
            except Exception:
                value = -_BIG
            ranked.append((action, _num(value, -_BIG)))
        ranked.sort(key=lambda pair: (-pair[1], pair[0].get("actionId", 0)))
        best = ranked[0][0]
        try:
            summary = (
                summary_fn(ctx, best) if summary_fn else self._summary_for(ctx, best)
            )
        except Exception:
            summary = "按当前局面择优"
        return self._emit(observation, best, ranked, summary)

    # ------------------------------------------------------------------ 战斗

    def decide_combat(self, observation):
        try:
            actions = self._legal(observation)
            if not any(a.get("kind") in _COMBAT_KINDS for a in actions):
                return self.decide_other(observation)
            return self._decide_with(
                observation, self._score_combat, self._combat_summary
            )
        except Exception:
            return safe_fallback_decision(observation, reason="战斗兜底")

    def _score_combat(self, ctx, action):
        kind = action.get("kind")
        if kind == "play_card":
            return self._score_play(ctx, action)
        if kind == "use_potion":
            return self._score_potion(ctx, action)
        if kind == "end_turn":
            return self._score_end_turn(ctx)
        if kind == "drop_potion":
            return -400.0
        return -2.0

    def _score_play(self, ctx, action):
        if ctx is None:
            return 0.0
        card = self._card(ctx, action)
        if not card:
            return -50.0
        feats = _features(card)
        if feats is None:
            return 2.0
        if _f(feats, "unplayable", False):
            return -80.0
        if _f(feats, "is_curse_or_status", False):
            return -90.0

        player = ctx.observation.get("player") or {}
        living = ctx.living_enemies
        turn = int(_num(ctx.turn, 1) or 1)
        incoming = total_incoming_damage(living)
        try:
            unblocked = unblocked_damage(player, living)
        except Exception:
            unblocked = max(0.0, incoming - _num(ctx.block, 0))
        hp = max(0.0, _num(ctx.hp, 1.0))
        max_hp = max(1.0, _num(ctx.max_hp, 1.0))
        hp_ratio = hp / max_hp
        energy = max(0.0, _num(ctx.energy, 0.0))
        room = str(ctx.room_type or "")

        dmg = max(0.0, _num(_f(feats, "total_damage", 0)))
        is_aoe = bool(_f(feats, "is_aoe", False))
        block = max(0.0, _num(_f(feats, "block", 0)))
        heal = max(0.0, _num(_f(feats, "heal", 0)))
        draw = max(0.0, _num(_f(feats, "draw", 0)))
        e_gain = max(0.0, _num(_f(feats, "energy_gain", 0)))
        s_gain = max(0.0, _num(_f(feats, "star_gain", 0)))
        vuln = max(0.0, _num(_f(feats, "apply_vulnerable", 0)))
        weak = max(0.0, _num(_f(feats, "apply_weak", 0)))
        poison = max(0.0, _num(_f(feats, "apply_poison", 0)))
        strength = max(0.0, _num(_f(feats, "gain_strength", 0)))
        dex = max(0.0, _num(_f(feats, "gain_dexterity", 0)))
        focus = max(0.0, _num(_f(feats, "gain_focus", 0)))
        cost = max(0.0, _num(_f(feats, "energy_cost", card.get("energyCost")), 0.0))
        is_x = bool(_f(feats, "is_x_cost", False))
        ctype = str(
            _f(feats, "card_type", card.get("type") or card.get("cardType") or "")
        ).lower()

        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        score = 0.0

        # ---- 斩杀优先
        kill = False
        if target is not None and dmg > 0:
            ehp = _num(effective_hp(target), 0.0)
            kill = dmg >= ehp > 0
            if not kill:
                try:
                    kill = bool(feats.can_kill(target))
                except Exception:
                    kill = False

        # ---- 输出
        if dmg > 0:
            mult = 1.0 + 0.55 * max(0, len(living) - 1) if is_aoe else 1.0
            score += dmg * mult
            if kill:
                score += 55.0 + min(18.0, max(0.0, incoming) * 0.6)
            if target is not None:
                try:
                    tags = enemy_intent_tags(target)
                except Exception:
                    tags = ()
                if "attack" in tags and kill:
                    score += 6.0
        elif (
            not is_aoe
            and living
            and str(_f(feats, "card_type", "")).lower().find("attack") >= 0
        ):
            score -= 1.0

        # ---- 格挡
        if block > 0:
            need = max(0.0, unblocked)
            covered = min(block, need)
            surplus = max(0.0, block - need)
            score += covered * 1.35 + surplus * 0.35
            if unblocked >= hp > 0:
                score += covered * 1.1
            if incoming <= 0 and covered <= 0:
                score -= 1.0

        # ---- 治疗
        if heal > 0:
            missing = max(0.0, max_hp - hp)
            rate = 1.8 if hp_ratio < 0.45 else 0.9
            score += min(heal, missing) * rate

        # ---- 资源
        score += draw * 4.0
        score += e_gain * 5.5
        score += s_gain * 2.0

        # ---- 减益
        if vuln > 0:
            score += 5.0 + vuln * 2.5
            if turn <= 3:
                score += 2.0
        if weak > 0:
            score += (3.0 + weak * 3.0) if incoming > 0 else 1.0
        if poison > 0:
            score += poison * 2.2

        # ---- 成长
        if strength or dex or focus:
            gain = strength * 7.0 + dex * 5.0 + focus * 6.0
            if turn <= 2:
                gain *= 1.6
            elif turn <= 5:
                gain *= 1.0
            else:
                gain *= 0.55
            score += gain

        if "power" in ctype:
            score += 6.0 if turn <= 4 else 1.0

        # ---- 费用效率
        eff_cost = energy if is_x else cost
        if eff_cost <= 0:
            score += 2.0
        else:
            score -= eff_cost * 0.6

        # ---- 牌序：铺垫牌先行（Song Bow 节奏）
        if eff_cost <= 0 and (draw > 0 or e_gain > 0 or strength or dex or focus):
            score += 3.0
        if turn == 1 and _f(feats, "innate", False):
            score += 2.0
        if vuln > 0 and turn <= 4:
            score += 1.5

        # ---- 负面
        if _f(feats, "exhausts", False):
            score -= 1.2
        if _f(feats, "ethereal", False):
            score -= 2.5
        if (
            room in ("Boss", "SecondBoss")
            and _f(feats, "exhausts", False)
            and turn <= 2
        ):
            score -= 1.0

        return score

    def _score_potion(self, ctx, action):
        if ctx is None:
            return -2.0
        params = action.get("params") or {}
        eff = _effect(_text(params))
        player = ctx.observation.get("player") or {}
        hp = max(0.0, _num(ctx.hp, 1.0))
        max_hp = max(1.0, _num(ctx.max_hp, 1.0))
        ratio = hp / max_hp
        incoming = total_incoming_damage(ctx.living_enemies)
        try:
            unblocked = unblocked_damage(player, ctx.living_enemies)
        except Exception:
            unblocked = max(0.0, incoming - _num(ctx.block, 0))
        room = str(ctx.room_type or "")

        score = -2.0
        dmg = max(0.0, _num(_f(eff, "damage", 0)))
        block = max(0.0, _num(_f(eff, "block", 0)))
        heal = max(0.0, _num(_f(eff, "heal", 0)))

        score += dmg * 1.2
        if block > 0:
            score += block * (1.4 if unblocked > 0 else 0.4)
        if heal > 0:
            score += min(heal, max(0.0, max_hp - hp)) * (2.2 if ratio < 0.5 else 0.6)
        if _f(eff, "aoe", False):
            score += 6.0 * max(0, len(ctx.living_enemies) - 1)
        score += max(0.0, _num(_f(eff, "draw", 0))) * 4.0
        score += max(0.0, _num(_f(eff, "energy_gain", 0))) * 5.0

        if unblocked >= hp > 0:
            score += (block + heal) * 1.5
        if room in ("Elite", "Boss", "SecondBoss"):
            score += 4.0
        if ratio < 0.4:
            score += 2.0
        if incoming <= 0 and dmg <= 0:
            score -= 4.0
        return score

    def _score_end_turn(self, ctx):
        if ctx is None:
            return -1.0
        energy = max(0.0, _num(ctx.energy, 0.0))
        playable = 0
        for card in ctx.hand or ():
            feats = _features(card)
            if feats is None:
                continue
            if _f(feats, "unplayable", False) or _f(feats, "is_curse_or_status", False):
                continue
            cost = _num(_f(feats, "energy_cost", 0))
            if cost <= energy:
                playable += 1
        score = -1.0
        if playable <= 0:
            score += 2.5
        else:
            score -= 0.8 * min(playable, 4)
        return score

    def _combat_summary(self, ctx, action):
        kind = action.get("kind")
        if kind == "end_turn":
            return "手头没有赚头的牌，结束回合"
        if kind == "use_potion":
            return "交出药剂顶住这一波伤害"
        if kind == "drop_potion":
            return "腾出药水位"
        card = self._card(ctx, action) if ctx is not None else {}
        name = str(card.get("name") or card.get("id") or "手牌")
        feats = _features(card)
        dmg = _num(_f(feats, "total_damage", 0))
        block = _num(_f(feats, "block", 0))
        if dmg > 0:
            return "打出" + name + "，优先压低敌方血线"
        if block > 0:
            return "打出" + name + "，先垫格挡再看输出"
        return "打出" + name + "，推进牌序与成长"

    # ------------------------------------------------------------------ 牌组画像

    def _deck_profile(self, ctx):
        prof = {
            "size": 0,
            "attacks": 0,
            "skills": 0,
            "powers": 0,
            "block": 0.0,
            "damage": 0.0,
            "draw": 0.0,
            "aoe": 0,
            "scaling": 0.0,
            "curses": 0,
            "zero_cost": 0,
        }
        if ctx is None:
            return prof
        for card in ctx.master_deck or ():
            feats = _features(card)
            if feats is None:
                continue
            prof["size"] += 1
            ctype = str(_f(feats, "card_type", "")).lower()
            if "attack" in ctype:
                prof["attacks"] += 1
            elif "power" in ctype:
                prof["powers"] += 1
            else:
                prof["skills"] += 1
            prof["block"] += max(0.0, _num(_f(feats, "block", 0)))
            prof["damage"] += max(0.0, _num(_f(feats, "total_damage", 0)))
            prof["draw"] += max(0.0, _num(_f(feats, "draw", 0)))
            if _f(feats, "is_aoe", False):
                prof["aoe"] += 1
            prof["scaling"] += max(
                0.0,
                _num(_f(feats, "gain_strength", 0))
                + _num(_f(feats, "gain_dexterity", 0))
                + _num(_f(feats, "gain_focus", 0)),
            )
            if _f(feats, "is_curse_or_status", False):
                prof["curses"] += 1
            if _num(_f(feats, "energy_cost", 0)) <= 0:
                prof["zero_cost"] += 1
        return prof

    def _card_value(self, card, feats, prof, ctx):
        """牌组短板视角下的卡牌长期价值。"""
        if feats is None:
            return -6.0
        if _f(feats, "is_curse_or_status", False):
            return -40.0
        if _f(feats, "unplayable", False):
            return -30.0

        size = max(1, int(_num(prof.get("size", 12), 12)))
        score = 0.0
        ctype = str(_f(feats, "card_type", card.get("type") or "")).lower()
        rarity = str(_f(feats, "rarity", card.get("rarity") or "")).lower()

        dmg = max(0.0, _num(_f(feats, "total_damage", 0)))
        block = max(0.0, _num(_f(feats, "block", 0)))
        draw = max(0.0, _num(_f(feats, "draw", 0)))
        e_gain = max(0.0, _num(_f(feats, "energy_gain", 0)))
        scaling = max(
            0.0,
            _num(_f(feats, "gain_strength", 0))
            + _num(_f(feats, "gain_dexterity", 0))
            + _num(_f(feats, "gain_focus", 0)),
        )
        cost = max(0.0, _num(_f(feats, "energy_cost", card.get("energyCost")), 0.0))

        atk_share = _num(prof.get("attacks", 0)) / size
        block_per_card = _num(prof.get("block", 0)) / size

        dmg_mult = 1.35 if atk_share < 0.35 else 1.0
        block_mult = 1.45 if block_per_card < 2.5 else 0.9
        draw_mult = 1.5 if _num(prof.get("draw", 0)) < 2.0 else 1.0
        scale_mult = 1.5 if _num(prof.get("scaling", 0)) < 2.0 else 0.6
        power_mult = 1.35 if _num(prof.get("powers", 0)) == 0 and size > 10 else 1.0

        score += dmg * 0.55 * dmg_mult
        score += block * 0.5 * block_mult
        score += draw * 2.4 * draw_mult
        score += e_gain * 3.0
        score += scaling * 4.0 * scale_mult

        if _f(feats, "is_aoe", False):
            score += 3.0 if _num(prof.get("aoe", 0)) < 1 else 1.0

        if "power" in ctype:
            score += 3.0 * power_mult

        score += {"rare": 3.5, "uncommon": 1.8, "common": 0.0}.get(rarity, 0.6)

        if cost <= 0:
            score += 1.5
        elif cost >= 3:
            score -= 0.4 * (cost - 2.0)

        if size > 28:
            score = score * 0.85 - 1.5

        return score

    # ------------------------------------------------------------------ 卡牌奖励

    def decide_card_reward(self, observation):
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="没有卡牌可选")
            if not any(
                a.get("kind") in ("card_take", "card_alternative") for a in actions
            ):
                return self.decide_reward(observation)
            ctx = self._ctx(observation)
            prof = self._deck_profile(ctx)
            ranked = []
            for action in actions:
                try:
                    value = self._score_card_choice(ctx, action, prof)
                except Exception:
                    value = -_BIG
                ranked.append((action, _num(value, -_BIG)))
            ranked.sort(key=lambda pair: (-pair[1], pair[0].get("actionId", 0)))
            best = ranked[0][0]
            if self._is_card_skip(best) and ctx is not None:
                self._skipped_card_rewards.add(self._reward_key(ctx))
            summary = (
                "拿下补强牌组当前的短板"
                if not self._is_card_skip(best)
                else "跳过这张牌，保持牌组紧凑"
            )
            return self._emit(observation, best, ranked, summary)
        except Exception:
            return safe_fallback_decision(observation, reason="卡牌奖励兜底")

    def _reward_key(self, ctx):
        if ctx is None:
            return (-1, -1)
        return (_num(ctx.act_index, 0), _num(ctx.total_floor, 0))

    def _skipped_here(self, ctx):
        return self._reward_key(ctx) in self._skipped_card_rewards

    def _is_card_skip(self, action):
        if action.get("kind") != "card_alternative":
            return False
        try:
            tag = str(classify_card_alternative(action) or "").lower()
        except Exception:
            tag = ""
        if tag in ("skip", "none", "cancel"):
            return True
        params = action.get("params") or {}
        blob = " ".join(str(v) for v in params.values()).lower()
        return "skip" in blob or "跳过" in blob or "放弃" in blob

    def _score_card_choice(self, ctx, action, prof):
        if action.get("kind") == "card_alternative":
            size = max(1, int(_num(prof.get("size", 12), 12)))
            return 1.5 + min(4.0, max(0.0, (size - 22) * 0.35))
        card = self._card(ctx, action)
        if not card:
            params = action.get("params") or {}
            card = params if isinstance(params, dict) else {}
        feats = _features(card)
        if feats is None:
            return -6.0
        return self._card_value(card, feats, prof, ctx)

    # ------------------------------------------------------------------ 普通奖励

    def decide_reward(self, observation):
        try:
            ctx = self._ctx(observation)
            skipped = self._skipped_here(ctx)
            return self._decide_with(
                observation, lambda c, a: self._score_reward(c, a, skipped)
            )
        except Exception:
            return safe_fallback_decision(observation, reason="奖励兜底")

    def _score_reward(self, ctx, action, skipped):
        kind = action.get("kind")
        params = action.get("params") or {}
        if kind == "reward_skip":
            return 0.0
        if kind != "reward_take":
            return -3.0
        rtype = str(params.get("type") or params.get("rewardType") or "").lower()
        text = _text(params).lower()
        blob = rtype + " " + text

        if "card" in blob:
            if skipped:
                return -_BIG
            return 5.0
        if "gold" in blob:
            return 3.0 + min(2.0, max(0.0, _num(params.get("gold"), 0.0)) / 25.0)
        if "relic" in blob:
            return 9.0
        if "potion" in blob:
            open_slots = len(ctx.open_potion_slots) if ctx is not None else 0
            return 4.0 if open_slots > 0 else 0.5
        return 4.0

    # ------------------------------------------------------------------ 地图

    def decide_map(self, observation):
        try:
            ctx = self._ctx(observation)
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None
            weights = self._map_weights(ctx)
            return self._decide_with(
                observation,
                lambda c, a: self._score_map(c, graph, a, weights),
                lambda c, a: "按血量与金币权衡路线收益",
            )
        except Exception:
            return safe_fallback_decision(observation, reason="地图兜底")

    def _map_weights(self, ctx):
        hp_ratio = 1.0
        gold = 0.0
        curses = 0
        if ctx is not None:
            max_hp = max(1.0, _num(ctx.max_hp, 1.0))
            hp_ratio = max(0.0, min(1.0, _num(ctx.hp, max_hp) / max_hp))
            gold = _num(ctx.gold, 0.0)
            curses = int(_num(self._deck_profile(ctx).get("curses", 0), 0))
        return {
            "Monster": 1.0,
            "Elite": 0.5 + 2.4 * hp_ratio,
            "RestSite": 1.2 + 3.2 * (1.0 - hp_ratio),
            "Shop": 0.8
            + (1.6 if gold >= 180.0 else 0.0)
            + (1.2 if curses > 0 else 0.0),
            "Treasure": 3.0,
            "Unknown": 1.1,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }

    def _score_map(self, ctx, graph, action, weights):
        params = action.get("params") or {}
        ntype = str(params.get("type") or "")
        score = weights.get(ntype, 1.0)
        col = params.get("col")
        row = params.get("row")
        if graph is not None and isinstance(col, int) and isinstance(row, int):
            try:
                score += 0.6 * _num(graph.best_path_score(col, row, weights), 0.0)
            except Exception:
                pass
        hp_ratio = 1.0
        if ctx is not None:
            max_hp = max(1.0, _num(ctx.max_hp, 1.0))
            hp_ratio = max(0.0, min(1.0, _num(ctx.hp, max_hp) / max_hp))
        if ntype == "Elite" and hp_ratio < 0.5:
            score -= 2.2
        if ntype == "RestSite" and hp_ratio > 0.85:
            score -= 0.8
        return score

    # ------------------------------------------------------------------ 商店

    def decide_shop(self, observation):
        try:
            ctx = self._ctx(observation)
            actions = self._legal(observation)
            stalled = self._bump_stall(observation, actions)
            prof = self._deck_profile(ctx)

            def scorer(c, a):
                value = self._score_shop(c, a, prof)
                if stalled and a.get("kind") == "shop_leave":
                    value += 8.0
                return value

            return self._decide_with(
                observation,
                scorer,
                lambda c, a: (
                    "离开商店，留着金币"
                    if a.get("kind") == "shop_leave"
                    else "入手性价比最高的商品"
                ),
            )
        except Exception:
            return safe_fallback_decision(observation, reason="商店兜底")

    def _score_shop(self, ctx, action, prof):
        kind = action.get("kind")
        if kind == "shop_leave":
            return 0.5
        if kind != "shop_buy":
            return -3.0
        params = action.get("params") or {}
        entry = str(params.get("entryType") or "").lower()
        cost = max(0.0, _num(params.get("cost"), 0.0))
        gold = _num(ctx.gold, 0.0) if ctx is not None else 0.0
        if cost > gold:
            return -_BIG
        left = gold - cost

        if entry == "card_removal":
            score = 6.5
            if _num(prof.get("curses", 0)) > 0:
                score += 4.0
            elif _num(prof.get("size", 0)) > 14:
                score += 2.0
            return score - cost / 60.0
        if entry == "relic":
            return 8.0 - cost / 50.0 + (0.5 if left >= 60.0 else 0.0)
        if entry == "potion":
            open_slots = len(ctx.open_potion_slots) if ctx is not None else 0
            if open_slots <= 0:
                return -50.0
            return 4.0 - cost / 40.0
        if entry == "card":
            card = self._card(ctx, action)
            if not card:
                card = params
            feats = _features(card)
            base = (
                self._card_value(card, feats, prof, ctx) if feats is not None else 0.0
            )
            return base - cost / 40.0
        return 1.0 - cost / 40.0

    # ------------------------------------------------------------------ 休息处

    def decide_rest(self, observation):
        try:
            return self._decide_with(
                observation, self._score_rest, lambda c, a: self._rest_summary(c, a)
            )
        except Exception:
            return safe_fallback_decision(observation, reason="休息处兜底")

    def _score_rest(self, ctx, action):
        hp_ratio = 1.0
        max_hp = 1.0
        missing = 0.0
        if ctx is not None:
            max_hp = max(1.0, _num(ctx.max_hp, 1.0))
            hp = max(0.0, _num(ctx.hp, max_hp))
            hp_ratio = hp / max_hp
            missing = max(0.0, max_hp - hp)

        try:
            tag = str(classify_rest_action(action) or "").lower()
        except Exception:
            tag = ""
        text = _text(action.get("params") or {})
        blob = tag + " " + text.lower()

        heal_like = any(k in blob for k in ("heal", "rest", "休息", "治疗", "回复"))
        upgrade_like = any(k in blob for k in ("upgrade", "smith", "锻造", "升级"))

        if heal_like:
            score = min(missing, max_hp * 0.32) * 0.36
            if hp_ratio < 0.5:
                score += 6.0
            if hp_ratio < 0.3:
                score += 3.0
            return score
        if upgrade_like:
            score = 4.5 if hp_ratio > 0.6 else 1.5
            if hp_ratio < 0.3:
                score -= 3.0
            return score
        return 2.0

    def _rest_summary(self, ctx, action):
        text = _text(action.get("params") or {})
        if any(k in text for k in ("休息", "治疗", "回复", "heal", "rest")):
            return "血量吃紧，先休息回血"
        if any(k in text for k in ("锻造", "升级", "smith", "upgrade")):
            return "血线安全，升级关键牌"
        return "按当前状态选择休息处收益"

    # ------------------------------------------------------------------ 事件

    def decide_event(self, observation):
        try:
            actions = self._legal(observation)
            stalled = self._bump_stall(observation, actions)

            def scorer(c, a):
                value = self._score_event(c, a)
                if stalled and any(
                    k in _text(a.get("params") or {}).lower()
                    for k in ("leave", "离开", "proceed", "继续")
                ):
                    value += 9.0
                return value

            return self._decide_with(
                observation, scorer, lambda c, a: "按期望收益挑选事件选项"
            )
        except Exception:
            return safe_fallback_decision(observation, reason="事件兜底")

    def _score_event(self, ctx, action):
        if action.get("kind") != "event_choose":
            return 0.0
        params = action.get("params") or {}
        text = _text(params)
        eff = _effect(text)
        hp_ratio = 1.0
        if ctx is not None:
            max_hp = max(1.0, _num(ctx.max_hp, 1.0))
            hp_ratio = max(0.0, min(1.0, _num(ctx.hp, max_hp) / max_hp))

        score = 2.0
        if eff is not None:
            score += max(0.0, _num(_f(eff, "gold_gain", 0))) * 0.06
            score += max(0.0, _num(_f(eff, "heal", 0))) * 0.5
            score += max(0.0, _num(_f(eff, "max_hp_gain", 0))) * 1.2
            score += max(0.0, _num(_f(eff, "obtain_relic", 0))) * 4.0
            score += max(0.0, _num(_f(eff, "obtain_card", 0))) * 1.5
            score += max(0.0, _num(_f(eff, "obtain_potion", 0))) * 1.0
            score += max(0.0, _num(_f(eff, "upgrade_card", 0))) * 1.5
            if _f(eff, "remove_card", 0):
                score += 4.0
            if _f(eff, "transform_card", 0):
                score += 1.5
            score += max(0.0, _num(_f(eff, "draw", 0))) * 1.0
            score += max(0.0, _num(_f(eff, "energy_gain", 0))) * 1.5
            score -= max(0.0, _num(_f(eff, "gold_loss", 0))) * 0.08
            score -= max(0.0, _num(_f(eff, "hp_loss", 0))) * (
                0.45 if hp_ratio > 0.5 else 1.6
            )
            score -= max(0.0, _num(_f(eff, "max_hp_loss", 0))) * 0.9
            score -= max(0.0, _num(_f(eff, "curse_risk", 0))) * 5.0

        blob = text.lower()
        if any(k in blob for k in ("leave", "离开", "proceed", "继续", "拒绝")):
            score += 0.5
        if any(k in blob for k in ("curse", "诅咒")):
            score -= 3.0
        return score

    # ------------------------------------------------------------------ 宝箱 / 幕间

    def decide_treasure(self, observation):
        try:

            def scorer(c, a):
                return 10.0 if a.get("kind") == "treasure_open" else 0.0

            return self._decide_with(
                observation, scorer, lambda c, a: "开启宝箱拿走遗物"
            )
        except Exception:
            return safe_fallback_decision(observation, reason="宝箱兜底")

    def decide_act(self, observation):
        try:

            def scorer(c, a):
                return 10.0 if a.get("kind") == "act_proceed" else 0.0

            return self._decide_with(observation, scorer, lambda c, a: "推进到下一幕")
        except Exception:
            return safe_fallback_decision(observation, reason="幕间兜底")

    # ------------------------------------------------------------------ 选择屏

    def decide_selection(self, observation, scope=None):
        try:
            ctx = self._ctx(observation)
            if not isinstance(scope, dict) or not scope:
                scope = observation.get("selectionScope") or {}
            if not isinstance(scope, dict):
                scope = {}
            candidates = [
                c
                for c in (scope.get("candidates") or [])
                if isinstance(c, dict) and isinstance(c.get("index"), int)
            ]
            if not candidates:
                return make_selection_decision(
                    scope, (), prefer_cancel=True, summary="没有可选目标，直接取消"
                )

            try:
                intent = classify_selection_intent(scope)
            except Exception:
                intent = ""
            ranked = self._rank_selection(ctx, scope, intent, candidates)
            indices = [idx for idx, _ in ranked]

            hi = int(_num(scope.get("max"), 0))
            if hi <= 0:
                hi = len(indices)
            lo = int(_num(scope.get("min"), 1))
            count = min(hi, len(indices))
            if count < lo:
                count = min(max(lo, 0), len(indices))
            chosen = indices[: max(0, count)]

            top_score = ranked[0][1] if ranked else 0.0
            allow_empty = bool(scope.get("allowEmpty"))
            prefer_cancel = allow_empty and top_score <= 0.0
            return make_selection_decision(
                scope,
                chosen,
                prefer_cancel=prefer_cancel,
                prefer_min=allow_empty,
                summary="按牌组短板排序选择目标",
                thinking="",
            )
        except Exception:
            return safe_fallback_decision(observation, reason="选择兜底")

    def _rank_selection(self, ctx, scope, intent, candidates):
        prof = self._deck_profile(ctx)
        intent_l = str(intent or "").lower()
        prompt = str(scope.get("prompt") or "").lower()
        blob = intent_l + " " + prompt

        remove_like = any(
            k in blob
            for k in (
                "remove",
                "discard",
                "exhaust",
                "transform",
                "purge",
                "移除",
                "删除",
                "弃置",
                "消耗",
                "变化",
                "转化",
            )
        )
        upgrade_like = any(k in blob for k in ("upgrade", "smith", "升级", "锻造"))

        scored = []
        for cand in candidates:
            card = self._candidate_card(ctx, cand)
            feats = _features(card)
            index = cand["index"]
            if feats is None:
                scored.append((index, 0.0))
                continue
            value = self._card_value(card, feats, prof, ctx)
            name = (
                str((card or {}).get("name") or cand.get("name") or "").strip().lower()
            )
            if remove_like:
                score = -value
                if _f(feats, "is_curse_or_status", False):
                    score += 120.0
                if name in _BASIC_NAMES:
                    score += 20.0
                if _f(feats, "upgraded", False):
                    score -= 8.0
                if "power" in str(_f(feats, "card_type", "")).lower():
                    score -= 12.0
                scored.append((index, score))
            elif upgrade_like:
                score = value * 1.5
                if _f(feats, "upgraded", False):
                    score -= 60.0
                if _f(feats, "is_curse_or_status", False):
                    score -= 80.0
                scored.append((index, score))
            else:
                scored.append((index, value))

        scored.sort(key=lambda pair: (-pair[1], pair[0]))
        return scored

    def _candidate_card(self, ctx, cand):
        if ctx is None:
            return dict(cand) if isinstance(cand, dict) else {}
        handle = cand.get("handle")
        cid = cand.get("id")
        pools = (ctx.hand, ctx.master_deck, ctx.discard_pile)
        if handle:
            for pool in pools:
                for card in pool or ():
                    if isinstance(card, dict) and card.get("handle") == handle:
                        return card
        if cid:
            for pool in pools:
                for card in pool or ():
                    if not isinstance(card, dict):
                        continue
                    if card.get("id") == cid or card.get("cardInstanceId") == cid:
                        return card
        return dict(cand)

    # ------------------------------------------------------------------ 兜底

    def decide_other(self, observation):
        try:
            actions = self._legal(observation)
            if any(a.get("kind") in _COMBAT_KINDS for a in actions):
                return self.decide_combat(observation)
            priority = {
                "act_proceed": 10.0,
                "treasure_open": 10.0,
                "map_go": 6.0,
                "reward_take": 5.0,
                "event_choose": 3.0,
                "rest_choose": 3.0,
                "card_take": 3.0,
                "shop_leave": 1.0,
                "reward_skip": 0.0,
                "card_alternative": 0.0,
            }

            def scorer(c, a):
                return priority.get(a.get("kind"), 1.0)

            return self._decide_with(
                observation, scorer, lambda c, a: self._summary_for(c, a)
            )
        except Exception:
            return safe_fallback_decision(observation, reason="通用兜底")


ALGORITHMS = {
    "fool_a0_claude_sonnet_5_5": (
        lambda params: FoolA0Bot(),
        {
            "display_name": "愚者A0 · Claude-Sonnet-5.5",
            "family": "Fool-A0",
            "color": "#c084fc",
            "version": "1.0.0",
            "description": (
                "愚者 A0 稳健型机器人：以 Song Bow 起手，战斗内先算斩杀与来伤再谈牌序，"
                "战斗外按牌组短板补强，血量与金币决定路线胃口，药水只在精英与濒死时交。"
            ),
        },
    ),
}
