"""愚者 A0 · Claude-Opus-5.5 —— SL2 Arena 算法模块（FOOL / ascension 0）。

歌之弓起手的节奏型决策：先手牌序、格挡与斩杀优先、路线容错、
药水与删牌节奏均衡。所有动作决策统一走 choose_action 并附带
三个降序候选，便于 HUD 展示。
"""

from __future__ import annotations

import math

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_reward_action,
    classify_rest_action,
    classify_selection_intent,
    classify_shop_action,
    deterministic_rng,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)


# --------------------------------------------------------------------------
# 通用小工具
# --------------------------------------------------------------------------


def _num(value, default=0.0):
    """把任意字段安全转成有限浮点数。"""
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(out):
        return default
    return out


def _text_of(*chunks):
    parts = []
    for chunk in chunks:
        if chunk is None:
            continue
        if isinstance(chunk, dict):
            for key in ("title", "name", "id", "renderedDesc", "description", "prompt"):
                piece = chunk.get(key)
                if piece:
                    parts.append(str(piece))
        else:
            parts.append(str(chunk))
    return " ".join(parts)


class FoolA0Bot(BaseArenaBot):
    """愚者 A0 算法：低风险滚雪球，优先保命与斩杀，稳步扩张牌组质量。"""

    character = "FOOL"
    ascension = 0
    SCREEN_PHASES = (
        "shop",
        "event",
        "reward",
        "card",
        "rest",
        "map",
        "treasure",
        "act",
    )

    # ---------------- 运行期状态 ----------------

    def on_run_start(self, seed: str) -> None:
        self._run_seed = str(seed or "")
        self._skipped_card_rewards = set()
        self._screen_key = None
        self._screen_chosen = set()
        self._state_ready = True

    def _ensure_state(self):
        if getattr(self, "_state_ready", False):
            return
        self._run_seed = str(getattr(self, "_run_seed", "") or "")
        self._skipped_card_rewards = set()
        self._screen_key = None
        self._screen_chosen = set()
        self._state_ready = True

    def _rng(self, observation, salt):
        obs = observation if isinstance(observation, dict) else {}
        seq = obs.get("decisionSeq")
        seq = int(seq) if isinstance(seq, (int, float)) else 0
        seed = str(getattr(self, "_run_seed", "") or "")
        try:
            return deterministic_rng(seed, seq, salt)
        except Exception:
            try:
                return deterministic_rng(str(seq), 0, salt)
            except Exception:
                return deterministic_rng("sl2", 0, salt)

    # ---------------- 非推进动作的防循环 ----------------

    @staticmethod
    def _screen_key_for(observation):
        obs = observation if isinstance(observation, dict) else {}
        return (
            str(obs.get("awaiting") or ""),
            obs.get("actIndex"),
            obs.get("totalFloor"),
            str(obs.get("encounterId") or ""),
        )

    @staticmethod
    def _action_token(action):
        if not isinstance(action, dict):
            return ""
        handle = action.get("handle")
        if handle:
            return str(handle)
        return "%s#%s" % (action.get("kind"), action.get("actionId"))

    def _is_screen_phase(self, observation):
        obs = observation if isinstance(observation, dict) else {}
        phase = str(obs.get("awaiting") or "").lower()
        if not phase or phase == "none":
            phase = str(obs.get("roomType") or "").lower()
        return phase in self.SCREEN_PHASES

    def _note(self, observation, action):
        if not self._is_screen_phase(observation):
            return
        key = self._screen_key_for(observation)
        if key != self._screen_key:
            self._screen_key = key
            self._screen_chosen = set()
        token = self._action_token(action)
        if token:
            self._screen_chosen.add(token)

    # ---------------- 排名与输出 ----------------

    def _prepare(self, observation, scored, penalize=True):
        self._ensure_state()
        cleaned = []
        seen = set()
        for item in scored or ():
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                continue
            action, value = item
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if aid is None or aid in seen:
                continue
            seen.add(aid)
            cleaned.append((action, _num(value)))

        if penalize and self._is_screen_phase(observation):
            key = self._screen_key_for(observation)
            if key != self._screen_key:
                self._screen_key = key
                self._screen_chosen = set()
            adjusted = []
            for action, value in cleaned:
                token = self._action_token(action)
                if token and token in self._screen_chosen:
                    value -= 500.0
                adjusted.append((action, value))
            cleaned = adjusted

        cleaned.sort(key=lambda pair: (-pair[1], _num(pair[0].get("actionId"), 0.0)))
        return cleaned

    def _emit(self, observation, cleaned, prefix, reasons=None, thinking=""):
        if not cleaned:
            return safe_fallback_decision(observation, "无可用动作")
        top = cleaned[:3]
        chosen = top[0][0]
        self._note(observation, chosen)
        why = ""
        if reasons:
            why = str(reasons.get(chosen.get("actionId"), "") or "")
        summary = "%s：%s" % (prefix, why) if why else str(prefix)
        payload = tuple((action, round(_num(value), 3)) for action, value in top)
        return choose_action(chosen, summary=summary, thinking=thinking, scored=payload)

    def _rank_decide(
        self, observation, scored, prefix, reasons=None, penalize=True, thinking=""
    ):
        cleaned = self._prepare(observation, scored, penalize=penalize)
        return self._emit(
            observation, cleaned, prefix, reasons=reasons, thinking=thinking
        )

    @staticmethod
    def _is_skip_action(action):
        if not isinstance(action, dict):
            return False
        kind = action.get("kind")
        if kind == "reward_skip":
            return True
        if kind == "card_alternative":
            try:
                alt = str(classify_card_alternative(action) or "").lower()
            except Exception:
                return False
            return alt.startswith("skip")
        return False

    # ---------------- 卡牌价值模型 ----------------

    def _score_card_offer(self, ctx, card):
        """给一张候选卡牌打分，返回 (分数, 中文理由)。"""
        if not isinstance(card, dict):
            card = {}
        name = str(card.get("name") or card.get("id") or "卡牌")
        try:
            feats = parse_card_features(card)
        except Exception:
            return 0.0, "%s（无法解析）" % name

        if getattr(feats, "is_curse_or_status", False):
            return -28.0, "%s 是诅咒/状态牌" % name
        if getattr(feats, "unplayable", False):
            return -26.0, "%s 不可打出" % name

        damage = _num(getattr(feats, "total_damage", 0))
        block = _num(getattr(feats, "block", 0))
        draw = _num(getattr(feats, "draw", 0))
        energy_gain = _num(getattr(feats, "energy_gain", 0))
        star_gain = _num(getattr(feats, "star_gain", 0))
        vuln = _num(getattr(feats, "apply_vulnerable", 0))
        weak = _num(getattr(feats, "apply_weak", 0))
        poison = _num(getattr(feats, "apply_poison", 0))
        strength = _num(getattr(feats, "gain_strength", 0))
        dex = _num(getattr(feats, "gain_dexterity", 0))
        focus = _num(getattr(feats, "gain_focus", 0))
        heal = _num(getattr(feats, "heal", 0))
        cost = _num(getattr(feats, "energy_cost", 0))
        star_cost = _num(getattr(feats, "star_cost", 0))

        score = 0.0
        bits = []
        if damage > 0:
            score += min(damage * 0.42, 26.0)
            bits.append("伤害%d" % int(damage))
        if getattr(feats, "is_aoe", False) and damage > 0:
            score += 2.2
            bits.append("群体")
        if block > 0:
            score += min(block * 0.34, 20.0)
            bits.append("格挡%d" % int(block))
        if draw > 0:
            score += draw * 1.9
            bits.append("抽牌%d" % int(draw))
        if energy_gain > 0:
            score += energy_gain * 3.6
            bits.append("能量+%d" % int(energy_gain))
        if star_gain > 0:
            score += star_gain * 0.9
        debuff = vuln + weak + poison
        if debuff > 0:
            score += min(debuff * 1.7, 18.0)
            bits.append("减益")
        scaling = strength * 4.2 + dex * 3.4 + focus * 3.8
        if scaling > 0:
            score += min(scaling, 24.0)
            bits.append("成长")
        if heal > 0:
            score += heal * 0.6
            bits.append("治疗")

        score -= cost * 0.45
        score -= star_cost * 0.30
        if getattr(feats, "exhausts", False):
            score -= 1.2
        if getattr(feats, "ethereal", False):
            score -= 0.8

        rarity = str(card.get("rarity") or "").lower()
        if rarity == "rare":
            score += 3.0
        elif rarity == "uncommon":
            score += 1.4

        if card.get("upgrade") or getattr(feats, "upgraded", False):
            score += 0.8

        deck_size = len(ctx.master_deck or ())
        if deck_size < 10:
            score += 3.0
        elif deck_size > 26:
            score -= 1.5

        if not bits:
            bits.append("功能牌")
        return score, "%s（%s）" % (name, "/".join(bits))

    def _removal_value(self, ctx):
        deck = ctx.master_deck or ()
        value = 5.0
        curse_count = 0
        for card in deck:
            if not isinstance(card, dict):
                continue
            try:
                feats = parse_card_features(card)
            except Exception:
                continue
            if getattr(feats, "is_curse_or_status", False):
                curse_count += 1
        value += 14.0 * min(curse_count, 2)
        size = len(deck)
        if size > 22:
            value += 6.0
        elif size < 12:
            value -= 3.0
        return value

    # ---------------- 战斗 ----------------

    def _score_play(self, ctx, action, incoming, unblocked, hp):
        card = card_for_action(ctx, action)
        if not isinstance(card, dict):
            card = {}
        try:
            feats = parse_card_features(card)
        except Exception:
            feats = None
        name = str(card.get("name") or card.get("id") or "卡牌")
        if feats is None:
            return 0.0, "%s（无法解析）" % name
        if getattr(feats, "unplayable", False) or getattr(
            feats, "is_curse_or_status", False
        ):
            return -60.0, "%s 属于诅咒/状态牌，避免打出" % name

        damage = _num(getattr(feats, "total_damage", 0))
        block = _num(getattr(feats, "block", 0))
        draw = _num(getattr(feats, "draw", 0))
        energy_gain = _num(getattr(feats, "energy_gain", 0))
        star_gain = _num(getattr(feats, "star_gain", 0))
        vuln = _num(getattr(feats, "apply_vulnerable", 0))
        weak = _num(getattr(feats, "apply_weak", 0))
        poison = _num(getattr(feats, "apply_poison", 0))
        strength = _num(getattr(feats, "gain_strength", 0))
        dex = _num(getattr(feats, "gain_dexterity", 0))
        focus = _num(getattr(feats, "gain_focus", 0))
        heal = _num(getattr(feats, "heal", 0))
        cost = _num(getattr(feats, "energy_cost", 0))

        living = ctx.hittable_enemies or ctx.living_enemies or ()
        aoe_targets = max(1, len(living)) if living else 1

        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        score = 1.5
        reasons = []

        lethal = False
        if target is not None and damage > 0:
            try:
                lethal = bool(feats.can_kill(target))
            except Exception:
                lethal = False

        if lethal:
            score += 140.0
            reasons.append("可斩杀")
        elif damage > 0:
            scaled = damage
            if getattr(feats, "is_aoe", False):
                scaled = damage * aoe_targets
                reasons.append("群体伤害")
            score += min(scaled * 0.9, 90.0)
            if target is not None:
                thp = _num(target.get("hp"), 0.0)
                tmax = max(1.0, _num(target.get("maxHp"), 1.0))
                score += 2.0 * (1.0 - min(1.0, thp / tmax))
                reasons.append("单体伤害")

        if block > 0:
            if unblocked > 0:
                score += min(block, unblocked) * 1.15 + block * 0.15
                reasons.append("抵挡伤害")
            else:
                score += block * 0.30

        if heal > 0:
            score += heal * 1.1
            reasons.append("回复生命")
        if draw > 0:
            score += draw * 2.4
            reasons.append("补充手牌")
        if energy_gain > 0:
            score += energy_gain * 5.0
            reasons.append("额外能量")
        if star_gain > 0:
            score += star_gain * 1.2
        debuff = vuln + weak * 1.1 + poison * 0.9
        if debuff > 0:
            score += min(debuff * 2.2, 30.0)
            reasons.append("施加减益")
        scaling = strength * 5.5 + dex * 4.5 + focus * 5.0
        if scaling > 0:
            score += min(scaling, 45.0)
            reasons.append("堆叠成长")

        if getattr(feats, "exhausts", False):
            score -= 2.0
        if getattr(feats, "ethereal", False):
            score += 1.5
        if getattr(feats, "retains", False):
            score += 0.8
        score -= cost * 0.35

        if unblocked >= max(1.0, hp) and block <= 0 and not lethal:
            score -= 3.0

        rng = self._rng(ctx.observation, "play-%s" % action.get("actionId"))
        score += rng.random() * 0.05

        why = name
        if reasons:
            why = "%s（%s）" % (name, "/".join(reasons[:2]))
        return score, why

    def _score_potion_use(self, ctx, action, unblocked, hp):
        params = action.get("params") or {}
        text = _text_of(params)
        try:
            eff = parse_effect_text(text)
        except Exception:
            eff = None

        score = 6.0
        detail = "战术药水"
        if eff is not None:
            dmg = _num(getattr(eff, "damage", 0))
            blk = _num(getattr(eff, "block", 0))
            hl = _num(getattr(eff, "heal", 0))
            score += dmg * 0.55 + blk * 0.6 + hl * 1.0
            if dmg > 0:
                detail = "伤害药水"
            elif blk > 0:
                detail = "格挡药水"
            elif hl > 0:
                detail = "治疗药水"

        hp_ratio = _num(ctx.hp_ratio, 1.0)
        if hp_ratio < 0.35:
            score += 22.0
            detail += "·血量告急"
        if unblocked >= max(1.0, hp):
            score += 45.0
            detail += "·致命威胁"
        turn = _num(ctx.turn, 0)
        if turn <= 1:
            score -= 4.0
        return score, detail

    def decide_combat(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, "战斗阶段无合法动作")

        player = observation.get("player") or {}
        living = ctx.living_enemies or ()
        try:
            incoming = total_incoming_damage(living)
        except Exception:
            incoming = 0
        try:
            unblocked = unblocked_damage(player, living) if living else 0
        except Exception:
            unblocked = 0
        hp = max(1.0, _num(ctx.hp, 1.0))

        scored = []
        reasons = {}
        best_play = -999.0
        has_affordable_play = False

        for action in actions:
            kind = action.get("kind")
            aid = action.get("actionId")
            if kind == "play_card":
                value, why = self._score_play(ctx, action, incoming, unblocked, hp)
                if value > best_play:
                    best_play = value
                cost = 0.0
                card = card_for_action(ctx, action)
                if isinstance(card, dict):
                    cost = _num(card.get("cost", card.get("energyCost")), 0.0)
                if cost <= _num(ctx.energy, 0):
                    has_affordable_play = True
                scored.append((action, value))
                reasons[aid] = why
            elif kind == "use_potion":
                value, why = self._score_potion_use(ctx, action, unblocked, hp)
                scored.append((action, value))
                reasons[aid] = why
            elif kind == "end_turn":
                scored.append((action, 0.0))
                reasons[aid] = "结束回合"
            elif kind == "drop_potion":
                scored.append((action, -80.0))
                reasons[aid] = "丢弃药水（不划算）"
            else:
                scored.append((action, -12.0))
                reasons[aid] = "当前不可取"

        end_value = -2.0 if (has_affordable_play and best_play > 0.6) else 3.0
        if unblocked >= hp and best_play <= 0.6:
            end_value = 1.0
        adjusted = []
        for action, value in scored:
            if action.get("kind") == "end_turn":
                value = end_value
            adjusted.append((action, value))

        return self._rank_decide(
            observation,
            adjusted,
            "战斗决策",
            reasons=reasons,
            penalize=False,
            thinking="按斩杀 > 挡伤 > 效率排序",
        )

    # ---------------- 卡牌奖励 ----------------

    def decide_card_reward(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, "卡牌奖励阶段无合法动作")

        key = (ctx.act_index, ctx.total_floor)
        already_skipped = key in self._skipped_card_rewards

        scored = []
        reasons = {}
        best_card = -999.0

        for action in actions:
            aid = action.get("actionId")
            kind = action.get("kind")
            if kind == "card_take":
                card = card_for_action(ctx, action)
                if not isinstance(card, dict):
                    card = action.get("params") or {}
                value, why = self._score_card_offer(ctx, card)
                if value > best_card:
                    best_card = value
                scored.append((action, value))
                reasons[aid] = why
            elif kind == "card_alternative":
                try:
                    alt = str(classify_card_alternative(action) or "").lower()
                except Exception:
                    alt = ""
                if alt.startswith("skip"):
                    scored.append((action, -40.0 if already_skipped else 2.2))
                    reasons[aid] = "跳过这组卡牌"
                else:
                    scored.append((action, 0.5))
                    reasons[aid] = "其他选项"
            elif kind == "reward_skip":
                scored.append((action, 26.0 if already_skipped else 2.4))
                reasons[aid] = "结束奖励界面"
            else:
                scored.append((action, 0.0))
                reasons[aid] = "其他"

        if best_card < 1.6:
            boosted = []
            for action, value in scored:
                if self._is_skip_action(action):
                    value += 4.5
                boosted.append((action, value))
            scored = boosted

        cleaned = self._prepare(observation, scored)
        if cleaned and self._is_skip_action(cleaned[0][0]):
            self._skipped_card_rewards.add(key)
        return self._emit(observation, cleaned, "卡牌奖励", reasons=reasons)

    # ---------------- 通用奖励 ----------------

    def decide_reward(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, "奖励阶段无合法动作")

        open_slots = len(ctx.open_potion_slots or ())
        scored = []
        reasons = {}

        for action in actions:
            aid = action.get("actionId")
            params = action.get("params") or {}
            is_skip = False
            try:
                is_skip = str(classify_reward_action(action) or "").lower() == "skip"
            except Exception:
                is_skip = action.get("kind") == "reward_skip"

            if is_skip:
                scored.append((action, 0.8))
                reasons[aid] = "跳过奖励"
                continue

            rtype = str(params.get("type") or params.get("rewardType") or "").lower()
            if "gold" in rtype:
                value, why = 12.0, "领取金币"
            elif "relic" in rtype:
                value, why = 40.0, "领取遗物"
            elif "potion" in rtype:
                if open_slots > 0:
                    value, why = 14.0, "领取药水"
                else:
                    value, why = 3.0, "药水栏已满"
            elif "card" in rtype:
                value, why = 10.0, "挑选卡牌"
            elif "key" in rtype:
                value, why = 18.0, "领取钥匙"
            else:
                value, why = 6.0, "领取奖励"
            scored.append((action, value))
            reasons[aid] = why

        return self._rank_decide(observation, scored, "奖励选择", reasons=reasons)

    # ---------------- 商店 ----------------

    def decide_shop(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, "商店无合法动作")

        gold = _num(ctx.gold, 0.0)
        open_slots = len(ctx.open_potion_slots or ())
        scored = []
        reasons = {}

        for action in actions:
            aid = action.get("actionId")
            params = action.get("params") or {}
            try:
                cls = str(classify_shop_action(action) or "").lower()
            except Exception:
                cls = ""

            if cls == "leave" or action.get("kind") == "shop_leave":
                scored.append((action, 1.0))
                reasons[aid] = "离开商店"
                continue

            entry = str(params.get("entryType") or "other").lower()
            cost = _num(params.get("cost"), 0.0)

            if cost > gold:
                scored.append((action, -40.0))
                reasons[aid] = "金币不足"
                continue

            tail = gold - cost
            if entry == "card":
                card = card_for_action(ctx, action)
                if not isinstance(card, dict):
                    card = params
                base, why = self._score_card_offer(ctx, card)
                value = base * 0.9 + 4.0 - cost * 0.05
                reasons[aid] = "%s 花费%d" % (why, int(cost))
            elif entry == "relic":
                value = 26.0 - cost * 0.06
                reasons[aid] = "购买遗物 花费%d" % int(cost)
            elif entry == "potion":
                if open_slots > 0:
                    value = 12.0 - cost * 0.08
                    reasons[aid] = "补充药水 花费%d" % int(cost)
                else:
                    value = -20.0
                    reasons[aid] = "药水栏已满"
            elif entry == "card_removal":
                value = self._removal_value(ctx) - cost * 0.10
                reasons[aid] = "删牌服务 花费%d" % int(cost)
            else:
                value = 3.0 - cost * 0.05
                reasons[aid] = "购买商品 花费%d" % int(cost)

            if tail < 15.0:
                value -= 4.0
            scored.append((action, value))

        return self._rank_decide(observation, scored, "商店采购", reasons=reasons)

    # ---------------- 地图 ----------------

    def _route_weights(self, ctx):
        hp_ratio = _num(ctx.hp_ratio, 0.5)
        gold = _num(ctx.gold, 0.0)
        if hp_ratio > 0.62:
            elite = 2.6
        elif hp_ratio > 0.40:
            elite = 1.5
        else:
            elite = 0.2
        rest = 3.4 if hp_ratio < 0.55 else 1.2
        shop = 2.1 if gold >= 90 else 1.0
        weights = {
            "Monster": 1.0,
            "Elite": elite,
            "RestSite": rest,
            "Shop": shop,
            "Treasure": 2.5,
            "Unknown": 1.45,
            "Boss": 1.0,
            "SecondBoss": 1.0,
        }
        aliases = {
            "monster": 1.0,
            "combat": 1.0,
            "elite": elite,
            "rest": rest,
            "restsite": rest,
            "shop": shop,
            "treasure": 2.5,
            "unknown": 1.45,
            "event": 1.45,
            "boss": 1.0,
            "secondboss": 1.0,
        }
        for key, value in aliases.items():
            weights.setdefault(key, value)
        return weights

    @staticmethod
    def _node_weight(weights, node_type):
        if not node_type:
            return 1.0
        if node_type in weights:
            return weights[node_type]
        return weights.get(str(node_type).lower(), 1.0)

    def decide_map(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, "地图无合法节点")

        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        weights = self._route_weights(ctx)
        scored = []
        reasons = {}

        for action in actions:
            aid = action.get("actionId")
            params = action.get("params") or {}
            node_type = str(params.get("type") or "")
            base = self._node_weight(weights, node_type)

            lookahead = 0.0
            col = params.get("col")
            row = params.get("row")
            if graph is not None and col is not None and row is not None:
                try:
                    lookahead = _num(
                        graph.best_path_score(int(col), int(row), weights), 0.0
                    )
                except Exception:
                    lookahead = 0.0

            value = base * 10.0 + lookahead * 1.2
            rng = self._rng(ctx.observation, "map-%s-%s" % (col, row))
            value += rng.random() * 0.2

            label = node_type or "未知"
            reasons[aid] = "前往%s 路径分%.1f" % (label, lookahead)
            scored.append((action, value))

        return self._rank_decide(
            observation, scored, "路线规划", reasons=reasons, penalize=False
        )

    # ---------------- 休息处 ----------------

    def decide_rest(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, "休息处无合法选项")

        hp_ratio = _num(ctx.hp_ratio, 0.5)
        scored = []
        reasons = {}

        for action in actions:
            aid = action.get("actionId")
            params = action.get("params") or {}
            try:
                cls = str(classify_rest_action(action) or "").lower()
            except Exception:
                cls = ""
            text = _text_of(params).lower()

            heal_like = cls in ("rest", "heal") or any(
                token in text
                for token in ("rest", "heal", "恢复", "休息", "治疗", "回复")
            )
            upgrade_like = cls in ("smith", "upgrade") or any(
                token in text for token in ("smith", "upgrade", "锻造", "升级", "强化")
            )

            if heal_like:
                value = 8.0 + (1.0 - hp_ratio) * 70.0
                reasons[aid] = "休息恢复生命"
            elif upgrade_like:
                value = 26.0 if hp_ratio > 0.60 else 12.0
                reasons[aid] = "锻造升级卡牌"
            else:
                value = 6.0
                reasons[aid] = "其他休息选项"

            if hp_ratio < 0.32 and upgrade_like:
                value -= 18.0
            scored.append((action, value))

        return self._rank_decide(observation, scored, "休息处", reasons=reasons)

    # ---------------- 事件 ----------------

    def decide_event(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, "事件无合法选项")

        hp = max(1.0, _num(ctx.hp, 1.0))
        hp_ratio = _num(ctx.hp_ratio, 0.5)
        scored = []
        reasons = {}

        for action in actions:
            aid = action.get("actionId")
            params = action.get("params") or {}
            text = _text_of(params)

            try:
                eff = parse_effect_text(text)
            except Exception:
                eff = None

            if eff is None:
                value, why = 2.0, "普通选项"
            else:
                value = 5.0
                hp_loss = _num(getattr(eff, "hp_loss", 0)) + _num(
                    getattr(eff, "damage", 0)
                )
                max_hp_loss = _num(getattr(eff, "max_hp_loss", 0))
                gold_gain = _num(getattr(eff, "gold_gain", 0))
                max_hp_gain = _num(getattr(eff, "max_hp_gain", 0))
                heal = _num(getattr(eff, "heal", 0))
                curse_risk = _num(getattr(eff, "curse_risk", 0))
                relic = _num(getattr(eff, "obtain_relic", 0))
                potion = _num(getattr(eff, "obtain_potion", 0))
                upgrade_card = _num(getattr(eff, "upgrade_card", 0))
                remove_card = _num(getattr(eff, "remove_card", 0))

                value += gold_gain * 0.15
                value += max_hp_gain * 3.0
                value += heal * 0.45
                value += relic * 20.0
                value += potion * 6.0
                value += upgrade_card * 6.0
                value += remove_card * 8.0
                penalty = 0.55 if hp_ratio > 0.55 else 1.4
                value -= hp_loss * penalty
                value -= max_hp_loss * 2.2
                value -= curse_risk * 12.0

                if hp_loss >= hp:
                    value -= 200.0

                if relic > 0:
                    why = "换取遗物"
                elif max_hp_gain > 0:
                    why = "提升生命上限"
                elif remove_card > 0:
                    why = "精简牌组"
                elif gold_gain > 0:
                    why = "获取金币"
                elif hp_loss > 0:
                    why = "付出生命代价"
                else:
                    why = "事件选项"

            if str(params.get("id") or "").lower() in ("leave", "proceed", "continue"):
                value = max(value, 1.0)
                why = "离开事件"
            scored.append((action, value))
            reasons[aid] = why

        return self._rank_decide(observation, scored, "事件抉择", reasons=reasons)

    # ---------------- 宝箱 / 幕间 ----------------

    def decide_treasure(self, observation):
        self._ensure_state()
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, "宝箱无合法动作")
        scored = []
        reasons = {}
        for action in actions:
            aid = action.get("actionId")
            if action.get("kind") == "treasure_open":
                scored.append((action, 60.0))
                reasons[aid] = "开启宝箱"
            else:
                scored.append((action, 0.0))
                reasons[aid] = "其他"
        return self._rank_decide(
            observation, scored, "宝箱", reasons=reasons, penalize=False
        )

    def decide_act(self, observation):
        self._ensure_state()
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, "幕间无合法动作")
        scored = []
        reasons = {}
        for action in actions:
            aid = action.get("actionId")
            if action.get("kind") == "act_proceed":
                scored.append((action, 60.0))
                reasons[aid] = "推进下一幕"
            else:
                scored.append((action, 0.0))
                reasons[aid] = "其他"
        return self._rank_decide(
            observation, scored, "幕间推进", reasons=reasons, penalize=False
        )

    # ---------------- 其他 ----------------

    def decide_other(self, observation):
        self._ensure_state()
        scope = observation.get("selectionScope")
        if isinstance(scope, dict) and scope.get("candidates"):
            return self.decide_selection(observation, scope)

        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, "无合法动作")

        priority = {
            "act_proceed": 50.0,
            "treasure_open": 50.0,
            "map_go": 30.0,
            "reward_take": 20.0,
            "card_take": 20.0,
            "event_choose": 10.0,
            "rest_choose": 10.0,
            "shop_buy": 5.0,
            "play_card": 5.0,
            "use_potion": 4.0,
            "end_turn": 0.0,
            "reward_skip": -5.0,
            "card_alternative": -5.0,
            "shop_leave": -5.0,
            "drop_potion": -40.0,
        }
        scored = []
        reasons = {}
        for action in actions:
            kind = str(action.get("kind") or "")
            value = priority.get(kind, 0.0)
            scored.append((action, value))
            reasons[action.get("actionId")] = kind or "动作"
        return self._rank_decide(observation, scored, "常规动作", reasons=reasons)

    # ---------------- 选择界面 ----------------

    def _candidate_card(self, ctx, candidate):
        if not isinstance(candidate, dict):
            return {}
        inner = candidate.get("card")
        if isinstance(inner, dict) and (inner.get("id") or inner.get("name")):
            return inner

        handle = candidate.get("handle")
        if handle:
            try:
                hand_map = ctx.hand_by_id or {}
            except Exception:
                hand_map = {}
            if handle in hand_map and isinstance(hand_map[handle], dict):
                return hand_map[handle]
            for pile in (ctx.hand or (), ctx.master_deck or (), ctx.discard_pile or ()):
                for card in pile:
                    if not isinstance(card, dict):
                        continue
                    if (
                        card.get("cardInstanceId") == handle
                        or card.get("handle") == handle
                    ):
                        return card

        cid = candidate.get("id")
        if cid:
            for pile in (ctx.hand or (), ctx.master_deck or ()):
                for card in pile:
                    if isinstance(card, dict) and card.get("id") == cid:
                        return card
        return candidate

    @staticmethod
    def _selection_wants_high(intent, prompt):
        """返回 True 表示希望挑选"最优质"的卡牌，False 表示挑选最差的。"""
        blob = ("%s %s" % (intent or "", prompt or "")).lower()
        high_tokens = (
            "upgrade",
            "smith",
            "copy",
            "duplicate",
            "transform",
            "choose",
            "pick",
            "升级",
            "锻造",
            "复制",
            "获得",
            "选择",
            "保留",
            "强化",
            "转化",
        )
        low_tokens = (
            "discard",
            "exhaust",
            "remove",
            "lose",
            "sacrifice",
            "burn",
            "弃置",
            "消耗",
            "移除",
            "失去",
            "丢弃",
            "删除",
            "牺牲",
            "摧毁",
        )
        high_hit = any(token in blob for token in high_tokens)
        low_hit = any(token in blob for token in low_tokens)
        if low_hit and not high_hit:
            return False
        if high_hit and not low_hit:
            return True
        # 冲突时以"移除/弃置"为先，因为这类界面通常希望清掉废牌。
        return not low_hit

    def decide_selection(self, observation, scope=None):
        """选择界面：按提示语义决定择优还是择劣，返回候选 index。"""
        self._ensure_state()
        ctx = extract_context(observation)

        if not isinstance(scope, dict) or not scope:
            maybe = observation.get("selectionScope")
            scope = maybe if isinstance(maybe, dict) else {}
        candidates = scope.get("candidates") or []

        if not candidates:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=True,
                prefer_min=True,
                summary="无候选，直接取消",
            )

        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:
            intent = ""
        prompt = str(scope.get("prompt") or "")
        want_high = self._selection_wants_high(intent, prompt)

        ranked = []
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            index = candidate.get("index")
            if not isinstance(index, int):
                continue
            card = self._candidate_card(ctx, candidate)
            if isinstance(card, dict) and card:
                try:
                    feats = parse_card_features(card)
                except Exception:
                    feats = None
                if feats is not None and getattr(feats, "is_curse_or_status", False):
                    value = -26.0
                else:
                    value, _ = self._score_card_offer(ctx, card)
            else:
                value = 0.0
            ranked.append((index, value))

        if not ranked:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=True,
                prefer_min=True,
                summary="候选无效，取消选择",
            )

        if want_high:
            ranked.sort(key=lambda pair: (-pair[1], pair[0]))
            summary = "择优选择：优先高质量卡牌"
        else:
            ranked.sort(key=lambda pair: (pair[1], pair[0]))
            summary = "择优剔除：优先弃掉低价值/诅咒牌"

        indices = [index for index, _ in ranked]
        allow_empty = bool(scope.get("allowEmpty"))
        best_value = ranked[0][1]
        prefer_cancel = allow_empty and best_value <= 0.0

        return make_selection_decision(
            scope,
            indices,
            prefer_cancel=prefer_cancel,
            prefer_min=True,
            summary=summary,
        )


ALGORITHMS = {
    "fool_a0_claude_opus_5_5": (
        lambda params: FoolA0Bot(),
        {
            "display_name": "愚者A0 · Claude-Opus-5.5",
            "family": "Fool-A0",
            "color": "#a78bfa",
            "version": "1.0.0",
            "description": "愚者 A0 节奏型决策：歌之弓起手，先手牌序、格挡斩杀、路线容错与删牌节奏均衡。",
        },
    ),
}
