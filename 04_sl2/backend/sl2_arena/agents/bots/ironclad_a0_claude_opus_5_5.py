"""铁甲战士 (IRONCLAD) · 进阶 0 竞技场决策算法。

算法 ID : ironclad_a0_claude_opus_5_5
展示名   : 铁甲A0 · Claude-Opus-5.5
族系     : Ironclad-A0
主色     : #a78bfa

设计要点
--------
* 战斗：先算致命线（目标血量 + 格挡 vs 期望伤害），再按"未减免伤害"给护甲定价，
  最后才考虑过牌 / 充能 / 成长。受伤回合的护甲价值高于无伤回合。
* 运营：燃烧之血把战后回血视作既得收益，因此营火在血量健康时优先锻造。
* 路线：用 MapGraph 对可达路径整体打分，而不是只看下一格。
* 反循环：跳过卡牌奖励按 (actIndex, totalFloor) 记账；商店/事件按合法动作签名
  检测停滞并强制离开或换选项。
* 所有动作决策统一走 choose_action(action, summary=..., scored=[(action, score), ...])。
"""

from __future__ import annotations

import math
from typing import Any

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
    unblocked_damage,
)

# --------------------------------------------------------------------------- #
# 数值与解析工具
# --------------------------------------------------------------------------- #

_PAD_BASE = -1.0e6


def _num(value: Any, default: float = 0.0) -> float:
    """安全地把任意值转成有限浮点数。"""
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if math.isfinite(result):
        return result
    return default


class _BlankFeatures:
    """parse_card_features 失败时的零值替身。"""

    damage = 0
    hits = 0
    total_damage = 0
    is_aoe = False
    block = 0
    heal = 0
    draw = 0
    energy_gain = 0
    star_gain = 0
    apply_vulnerable = 0
    apply_weak = 0
    apply_poison = 0
    gain_strength = 0
    gain_dexterity = 0
    gain_focus = 0
    exhausts = False
    ethereal = False
    innate = False
    retains = False
    unplayable = False
    is_curse_or_status = False
    is_x_cost = False
    energy_cost = 0
    star_cost = 0
    card_type = ""
    rarity = ""
    upgraded = False
    has_enchantment = False
    has_affliction = False
    triggers_selection = False

    @staticmethod
    def can_kill(enemy: Any) -> bool:
        return False


class _BlankEffects:
    """parse_effect_text 失败时的零值替身。"""

    damage = 0
    block = 0
    heal = 0
    max_hp_gain = 0
    max_hp_loss = 0
    hp_loss = 0
    gold_gain = 0
    gold_loss = 0
    draw = 0
    energy_gain = 0
    upgrade_card = False
    remove_card = False
    transform_card = False
    curse_risk = False
    obtain_relic = False
    obtain_potion = False
    obtain_card = False
    aoe = False


def _features(card: Any) -> Any:
    try:
        return parse_card_features(card if isinstance(card, dict) else str(card or ""))
    except Exception:
        return _BlankFeatures()


def _effects(text: Any) -> Any:
    try:
        return parse_effect_text(str(text or ""))
    except Exception:
        return _BlankEffects()


def _has_power(enemy: Any, name: str) -> bool:
    """粗略判断敌人身上是否有某个能力（Vulnerable / Weak / Intangible ...）。"""
    if not isinstance(enemy, dict):
        return False
    want = name.upper()
    powers = enemy.get("powers")
    if not isinstance(powers, (list, tuple)):
        return False
    for power in powers:
        if not isinstance(power, dict):
            continue
        pid = str(power.get("id") or power.get("name") or "").upper()
        if not pid or want not in pid:
            continue
        amount = power.get("amount")
        if amount is None:
            return True
        if _num(amount) > 0:
            return True
    return False


def _enemy_threat(enemy: Any) -> float:
    """该敌人本回合能打出的总伤害（带 SDK 失败兜底）。"""
    if not isinstance(enemy, dict):
        return 0.0
    try:
        return max(0.0, _num(enemy_incoming_damage(enemy)))
    except Exception:
        pass
    total = 0.0
    intents = enemy.get("intents") or enemy.get("intent") or ()
    if not isinstance(intents, (list, tuple)):
        return 0.0
    for intent in intents:
        if not isinstance(intent, dict):
            continue
        repeats = max(1, int(_num(intent.get("repeats"), 1)))
        total_damage = _num(intent.get("totalDamage"))
        if total_damage <= 0:
            total_damage = _num(intent.get("damage")) * repeats
        total += max(0.0, total_damage)
    return total


def _enemy_hp(enemy: Any) -> float:
    if not isinstance(enemy, dict):
        return 0.0
    try:
        return max(0.0, _num(effective_hp(enemy)))
    except Exception:
        return max(0.0, _num(enemy.get("hp")) + _num(enemy.get("block")))


# --------------------------------------------------------------------------- #
# 主类
# --------------------------------------------------------------------------- #


class IroncladA0ClaudeOpus55Bot(BaseArenaBot):
    """铁甲战士 · 进阶 0。"""

    # 战斗评分权重
    _W_DAMAGE = 1.05
    _W_BLOCK_HIT = 1.15
    _W_BLOCK_WASTE = 0.30
    _W_BLOCK_IDLE = 0.22
    _W_KILL = 9000.0
    _END_TURN_SCORE = 1.0

    def __init__(self) -> None:
        try:
            super().__init__()
        except TypeError:
            pass
        self._seed: str = ""
        self._skipped_card_rewards: set = set()
        self._screen_state: dict = {}
        self._event_picks: dict = {}

    # -- 每局重置 ---------------------------------------------------------- #

    def on_run_start(self, seed: str) -> None:
        self._seed = str(seed or "")
        self._skipped_card_rewards = set()
        self._screen_state = {}
        self._event_picks = {}

    # ------------------------------------------------------------------ #
    # 统一输出出口
    # ------------------------------------------------------------------ #

    def _emit(self, observation: dict, ranked, summary: str, thinking: str = ""):
        """把所有候选规整成 (action_dict, score) 列表并交给 choose_action。"""
        legal = [
            a for a in (observation.get("legalActions") or ()) if isinstance(a, dict)
        ]
        by_id = {}
        for action in legal:
            aid = action.get("actionId")
            if isinstance(aid, int) and aid not in by_id:
                by_id[aid] = action
        if not by_id:
            return safe_fallback_decision(observation, "没有可用的合法动作")

        seen = set()
        pairs = []
        for item in ranked or ():
            if not isinstance(item, (tuple, list)) or len(item) < 2:
                continue
            action = item[0]
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if not isinstance(aid, int) or aid not in by_id or aid in seen:
                continue
            seen.add(aid)
            pairs.append((by_id[aid], _num(item[1], 0.0)))

        need = min(3, len(by_id))
        if len(pairs) < need:
            for aid in sorted(by_id):
                if aid in seen:
                    continue
                seen.add(aid)
                pairs.append((by_id[aid], _PAD_BASE - float(aid)))

        if not pairs:
            for aid in sorted(by_id):
                pairs.append((by_id[aid], -float(aid)))

        pairs.sort(key=lambda p: -p[1])
        return choose_action(
            pairs[0][0], summary=summary, thinking=thinking, scored=pairs
        )

    def _emergency(
        self, observation: dict, reason: str = "安全兜底：按合法动作顺序执行"
    ):
        try:
            legal = [
                a
                for a in (observation.get("legalActions") or ())
                if isinstance(a, dict)
            ]
            ranked = [(a, -float(a.get("actionId") or 0)) for a in legal]
            return self._emit(observation, ranked, reason)
        except Exception:
            return safe_fallback_decision(observation, reason)

    # ------------------------------------------------------------------ #
    # 通用度量
    # ------------------------------------------------------------------ #

    def _hp_ratio(self, ctx) -> float:
        raw = ctx.hp_ratio
        if raw is None:
            max_hp = _num(ctx.max_hp)
            if max_hp <= 0:
                return 1.0
            return max(0.0, min(1.0, _num(ctx.hp) / max_hp))
        return max(0.0, min(1.0, _num(raw, 1.0)))

    def _incoming(self, enemies) -> float:
        try:
            return max(0.0, _num(total_incoming_damage(enemies)))
        except Exception:
            return sum(_enemy_threat(e) for e in enemies)

    def _unblocked(self, player, enemies) -> float:
        try:
            return max(0.0, _num(unblocked_damage(player, enemies)))
        except Exception:
            block = _num((player or {}).get("block"))
            return max(0.0, self._incoming(enemies) - block)

    def _dangerous_room(self, ctx) -> bool:
        blob = "{} {}".format(ctx.room_type or "", ctx.encounter_id or "").lower()
        return "elite" in blob or "boss" in blob

    def _reward_key(self, ctx):
        return (int(_num(ctx.act_index)), int(_num(ctx.total_floor)))

    def _screen_key(self, ctx, tag: str):
        return (
            tag,
            int(_num(ctx.act_index)),
            int(_num(ctx.total_floor)),
            str(ctx.encounter_id or ""),
        )

    def _screen_tick(self, key, observation: dict) -> int:
        """返回同一屏同一组合法动作出现的重复次数。"""
        handles = []
        for action in observation.get("legalActions") or ():
            if not isinstance(action, dict):
                continue
            handles.append(str(action.get("handle") or action.get("actionId")))
        sig = tuple(sorted(handles))
        prev = self._screen_state.get(key)
        if prev is not None and prev[0] == sig:
            count = prev[1] + 1
        else:
            count = 0
        self._screen_state[key] = (sig, count)
        return count

    # ------------------------------------------------------------------ #
    # 卡牌估值
    # ------------------------------------------------------------------ #

    def _card_value(self, card: Any) -> float:
        if not isinstance(card, dict):
            return 0.0
        feat = _features(card)
        score = 0.0
        score += _num(feat.total_damage) * 0.85
        score += _num(feat.block) * 0.65
        score += _num(feat.draw) * 2.2
        score += _num(feat.energy_gain) * 3.5
        score += _num(feat.star_gain) * 1.2
        score += _num(feat.apply_vulnerable) * 1.6
        score += _num(feat.apply_weak) * 1.6
        score += _num(feat.apply_poison) * 1.2
        score += _num(feat.gain_strength) * 3.2
        score += _num(feat.gain_dexterity) * 2.6
        score += _num(feat.gain_focus) * 2.0
        score += _num(feat.heal) * 0.8
        if feat.is_aoe:
            score += 4.0
        if feat.exhausts:
            score -= 1.2
        if feat.ethereal:
            score -= 2.5
        if feat.unplayable or feat.is_curse_or_status:
            score -= 25.0
        rarity = str(feat.rarity or "").lower()
        if "rare" in rarity:
            score += 3.0
        elif "uncommon" in rarity:
            score += 1.4
        cost = _num(feat.energy_cost, 0.0)
        if cost < 0:
            cost = 0.0
        score -= max(0.0, cost - 1.0) * 0.9
        if cost == 0:
            score += 1.2
        if feat.upgraded:
            score += 0.6
        return score

    def _deck_needs(self, ctx) -> dict:
        deck = [c for c in (ctx.master_deck or ()) if isinstance(c, dict)]
        attacks = skills = powers = 0
        for card in deck:
            kind = str(card.get("type") or card.get("cardType") or "").lower()
            if "attack" in kind:
                attacks += 1
            elif "power" in kind:
                powers += 1
            elif "skill" in kind:
                skills += 1
        return {
            "size": len(deck),
            "attack": 1.0 if attacks < 6 else (0.45 if attacks < 10 else 0.1),
            "skill": 1.0 if skills < 5 else (0.45 if skills < 9 else 0.15),
            "power": 1.3 if powers < 3 else 0.3,
        }

    def _score_card_pick(self, ctx, card: dict, needs: dict) -> float:
        feat = _features(card)
        if feat.unplayable or feat.is_curse_or_status:
            return -40.0
        score = self._card_value(card)
        if _num(feat.total_damage) > 0:
            score += needs["attack"] * 3.5
        if _num(feat.block) > 0:
            score += needs["skill"] * 2.0
        if (
            _num(feat.gain_strength) > 0
            or _num(feat.gain_dexterity) > 0
            or _num(feat.gain_focus) > 0
        ):
            score += needs["power"] * 4.0

        blob = "{}|{}".format(card.get("id") or "", card.get("name") or "")
        duplicates = 0
        for other in ctx.master_deck or ():
            if not isinstance(other, dict):
                continue
            if "{}|{}".format(other.get("id") or "", other.get("name") or "") == blob:
                duplicates += 1
        if duplicates >= 2:
            score -= 3.0 * (duplicates - 1)
        if needs["size"] >= 22:
            score -= 4.0
        return score

    def _skip_score(self, ctx) -> float:
        size = len([c for c in (ctx.master_deck or ()) if isinstance(c, dict)])
        return 2.0 + min(11.0, 1.4 * max(0, size - 16))

    def _candidate_value(self, cand: dict) -> float:
        try:
            inner = cand.get("cards")
            if isinstance(inner, (list, tuple)) and inner:
                return sum(self._card_value(c) for c in inner if isinstance(c, dict))
            return self._card_value(cand)
        except Exception:
            return 0.0

    # ------------------------------------------------------------------ #
    # 战斗
    # ------------------------------------------------------------------ #

    def _expected_damage(self, feat, target) -> float:
        raw = _num(getattr(feat, "total_damage", 0))
        if raw <= 0:
            per_hit = _num(getattr(feat, "damage", 0))
            hits = max(1, int(_num(getattr(feat, "hits", 1), 1)))
            raw = per_hit * hits
        if not isinstance(target, dict) or raw <= 0:
            return max(0.0, raw)
        if _has_power(target, "INTANGIBLE"):
            return 1.0
        if _has_power(target, "VULNERABLE"):
            raw *= 1.5
        return max(0.0, raw)

    def _score_play(
        self,
        ctx,
        action: dict,
        enemies,
        incoming: float,
        unblocked: float,
        lethal_now: bool,
    ):
        card = {}
        try:
            card = card_for_action(ctx, action) or {}
        except Exception:
            card = action.get("params") or {}
        if not isinstance(card, dict):
            card = {}
        feat = _features(card)

        if feat.unplayable or feat.is_curse_or_status:
            return -60.0, "无法使用"

        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        score = 0.0
        raw = self._expected_damage(feat, target)
        target_block = _num(target.get("block")) if isinstance(target, dict) else 0.0
        net = max(0.0, raw - target_block)

        kills = False
        if isinstance(target, dict) and raw > 0:
            kills = raw + 1e-6 >= _enemy_hp(target)
            try:
                if feat.can_kill(target):
                    kills = True
            except Exception:
                pass

        if kills:
            score += self._W_KILL + 160.0 * _enemy_threat(target)
            if self._dangerous_room(ctx):
                score += 150.0
        elif net > 0:
            score += net * self._W_DAMAGE

        block_amount = _num(feat.block)
        if block_amount > 0:
            if unblocked > 0:
                score += min(block_amount, unblocked) * self._W_BLOCK_HIT
                score += max(0.0, block_amount - unblocked) * self._W_BLOCK_WASTE
            else:
                score += block_amount * self._W_BLOCK_IDLE

        if _num(feat.apply_vulnerable) > 0:
            score += 6.5 if net > 0 else 5.0
        if _num(feat.apply_weak) > 0 and incoming > 0:
            score += 4.0 + min(8.0, incoming * 0.35)
        if _num(feat.apply_poison) > 0:
            score += 3.5
        if _num(feat.draw) > 0:
            score += 3.0 * max(1.0, _num(feat.draw, 1.0))
        if _num(feat.energy_gain) > 0:
            score += 5.0 * max(1.0, _num(feat.energy_gain, 1.0))
        if _num(feat.star_gain) > 0:
            score += 2.0 * max(1.0, _num(feat.star_gain, 1.0))
        if _num(feat.heal) > 0:
            score += 2.5 * max(1.0, _num(feat.heal, 1.0))

        turn = _num(ctx.turn, 1.0)
        early = 1.0 if turn <= 3.0 else 0.55
        if _num(feat.gain_strength) > 0:
            score += 8.5 * early * max(1.0, _num(feat.gain_strength, 1.0))
        if _num(feat.gain_dexterity) > 0:
            score += 6.5 * early * max(1.0, _num(feat.gain_dexterity, 1.0))
        if _num(feat.gain_focus) > 0:
            score += 4.0

        if feat.is_aoe:
            score += 2.0 + 1.5 * max(0, len(enemies or ()) - 1)

        cost = _num(feat.energy_cost, 0.0)
        if cost < 0:
            cost = 0.0
        score -= 0.15 * cost

        if feat.exhausts and net <= 0 and block_amount <= 0:
            score -= 1.5
        if feat.ethereal:
            score -= 1.5
        if lethal_now and block_amount <= 0 and net <= 0:
            score -= 3.0
        if abs(score) < 0.45 and not feat.triggers_selection:
            score = 0.3

        label = str(card.get("name") or "卡牌")
        return score, label

    def _score_potion(
        self,
        ctx,
        action: dict,
        enemies,
        incoming: float,
        unblocked: float,
        lethal_now: bool,
    ) -> float:
        params = action.get("params") or {}
        text = params.get("renderedDesc") or params.get("description") or ""
        eff = _effects(text)
        damage = _num(eff.damage)
        block = _num(eff.block)
        score = 3.0
        if lethal_now:
            score += 34.0 + min(block, unblocked) * 1.5 + damage * 1.2
        elif self._hp_ratio(ctx) <= 0.4 and incoming > 0:
            score += 9.0 + min(block, unblocked) * 1.3 + damage * 0.8
        else:
            score += damage * 0.55 + min(block, max(0.0, unblocked)) * 0.7
        if _num(eff.energy_gain) > 0:
            score += 4.0
        if _num(eff.draw) > 0:
            score += 2.0 * max(1.0, _num(eff.draw, 1.0))
        if self._dangerous_room(ctx):
            score += 1.5
        return score

    def _combat_summary(self, ctx, ranked, incoming: float, unblocked: float) -> str:
        if not ranked:
            return "本回合没有可用动作，直接结束回合"
        action = ranked[0][0]
        kind = str(action.get("kind") or "")
        if kind == "play_card":
            card = {}
            try:
                card = card_for_action(ctx, action) or {}
            except Exception:
                card = action.get("params") or {}
            feat = _features(card if isinstance(card, dict) else {})
            name = str((card or {}).get("name") or "卡牌")
            if _num(feat.total_damage) > 0 and _num(feat.block) > 0:
                return "打出「{}」：输出同时补甲，压住本轮 {} 点来袭伤害".format(
                    name, int(incoming)
                )
            if _num(feat.total_damage) > 0:
                return "打出「{}」：按威胁排序优先削减敌人生命".format(name)
            if _num(feat.block) > 0:
                return "打出「{}」：尚有 {} 点未减免伤害，先补护甲".format(
                    name, int(unblocked)
                )
            if _num(feat.gain_strength) > 0 or _num(feat.gain_dexterity) > 0:
                return "打出「{}」：先手叠成长，为后续回合滚雪球".format(name)
            return "打出「{}」：当前手牌中收益最高的一手".format(name)
        if kind == "use_potion":
            return "使用药水：当前局面风险过高，保命优先"
        if kind == "end_turn":
            return "结束回合：本回合已无更高收益的可出牌"
        return "按当前局面选择最优合法动作"

    def decide_combat(self, observation: dict):
        try:
            ctx = extract_context(observation)
            player = observation.get("player") or {}
            enemies = list(ctx.living_enemies or ())
            incoming = self._incoming(enemies)
            unblocked = self._unblocked(player, enemies)
            hp = _num(ctx.hp)
            lethal_now = hp > 0 and unblocked >= hp

            ranked = []
            for action in observation.get("legalActions") or ():
                if not isinstance(action, dict):
                    continue
                kind = action.get("kind")
                if kind == "play_card":
                    score, _label = self._score_play(
                        ctx, action, enemies, incoming, unblocked, lethal_now
                    )
                    ranked.append((action, score))
                elif kind == "end_turn":
                    ranked.append((action, self._END_TURN_SCORE))
                elif kind == "use_potion":
                    ranked.append(
                        (
                            action,
                            self._score_potion(
                                ctx, action, enemies, incoming, unblocked, lethal_now
                            ),
                        )
                    )
                elif kind == "drop_potion":
                    ranked.append((action, -2.0))
                else:
                    ranked.append((action, 0.5))

            ranked.sort(key=lambda p: -p[1])
            summary = self._combat_summary(ctx, ranked, incoming, unblocked)
            return self._emit(observation, ranked, summary)
        except Exception:
            return self._emergency(observation)

    # ------------------------------------------------------------------ #
    # 卡牌奖励
    # ------------------------------------------------------------------ #

    def _classify_alt(self, action: dict) -> str:
        if (
            not isinstance(action, dict)
            or str(action.get("kind")) != "card_alternative"
        ):
            return ""
        try:
            value = classify_card_alternative(action)
            if value:
                return str(value).lower()
        except Exception:
            pass
        params = action.get("params") or {}
        return str(params.get("type") or params.get("id") or "").lower()

    def decide_card_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            key = self._reward_key(ctx)
            needs = self._deck_needs(ctx)
            ranked = []
            for action in observation.get("legalActions") or ():
                if not isinstance(action, dict):
                    continue
                kind = action.get("kind")
                if kind == "card_take":
                    card = {}
                    try:
                        card = card_for_action(ctx, action) or {}
                    except Exception:
                        card = action.get("params") or {}
                    if not isinstance(card, dict):
                        card = {}
                    ranked.append((action, self._score_card_pick(ctx, card, needs)))
                elif kind == "card_alternative":
                    alt = self._classify_alt(action)
                    if alt in ("skip", "leave", "cancel", "no", "none", "refuse"):
                        ranked.append((action, self._skip_score(ctx)))
                    else:
                        ranked.append((action, 0.5))
                else:
                    ranked.append((action, 0.0))

            ranked.sort(key=lambda p: -p[1])
            if ranked:
                top = ranked[0][0]
                if str(top.get("kind")) == "card_alternative" and self._classify_alt(
                    top
                ) in ("skip", "leave", "cancel", "no", "none", "refuse"):
                    self._skipped_card_rewards.add(key)

            return self._emit(
                observation,
                ranked,
                "卡牌奖励：按卡组缺口与单卡质量取舍，必要时跳过",
            )
        except Exception:
            return self._emergency(observation)

    # ------------------------------------------------------------------ #
    # 通用奖励
    # ------------------------------------------------------------------ #

    def _score_reward_take(self, ctx, params: dict, reward_type: str) -> float:
        if "gold" in reward_type:
            return 9.0 + min(6.0, _num(params.get("gold")) * 0.1)
        if "relic" in reward_type:
            return 32.0
        if "potion" in reward_type:
            return 12.0 if len(ctx.open_potion_slots) > 0 else 1.5
        if "card" in reward_type:
            return 11.0
        return 6.0

    def decide_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            key = self._reward_key(ctx)
            skipped = key in self._skipped_card_rewards
            ranked = []
            for action in observation.get("legalActions") or ():
                if not isinstance(action, dict):
                    continue
                kind = action.get("kind")
                if kind == "reward_take":
                    params = action.get("params") or {}
                    reward_type = str(params.get("type") or "").lower()
                    if "card" in reward_type and skipped:
                        ranked.append((action, -80.0))
                        continue
                    ranked.append(
                        (action, self._score_reward_take(ctx, params, reward_type))
                    )
                elif kind == "reward_skip":
                    ranked.append((action, 4.0 if skipped else 1.0))
                else:
                    ranked.append((action, 0.0))

            ranked.sort(key=lambda p: -p[1])
            return self._emit(
                observation,
                ranked,
                "奖励结算：优先拿资源，已放弃的卡牌奖励不再重复打开",
            )
        except Exception:
            return self._emergency(observation)

    # ------------------------------------------------------------------ #
    # 地图
    # ------------------------------------------------------------------ #

    def _map_weights(self, ctx) -> dict:
        ratio = self._hp_ratio(ctx)
        gold = _num(ctx.gold)
        if ratio > 0.72:
            elite = 2.3
        elif ratio > 0.5:
            elite = 0.7
        else:
            elite = -1.6
        return {
            "Monster": 1.0,
            "Elite": elite,
            "RestSite": 1.6 + max(0.0, 0.7 - ratio) * 4.5,
            "Shop": 1.5 if gold >= 120 else 0.5,
            "Treasure": 2.7,
            "Unknown": 1.15,
            "Boss": 6.0,
            "SecondBoss": 6.0,
        }

    def _node_bonus(self, node_type: str, ctx) -> float:
        kind = str(node_type or "").lower()
        ratio = self._hp_ratio(ctx)
        if "rest" in kind:
            return 4.0 if ratio < 0.55 else 0.5
        if "elite" in kind:
            return 3.0 if ratio > 0.75 else -6.0
        if "treasure" in kind:
            return 5.0
        if "shop" in kind:
            return 2.5 if _num(ctx.gold) >= 100 else -1.0
        if "boss" in kind:
            return 3.0
        if "unknown" in kind:
            return 1.5
        return 1.0

    def decide_map(self, observation: dict):
        try:
            ctx = extract_context(observation)
            graph = None
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None
            weights = self._map_weights(ctx)

            ranked = []
            for action in observation.get("legalActions") or ():
                if not isinstance(action, dict):
                    continue
                if action.get("kind") != "map_go":
                    ranked.append((action, 0.0))
                    continue
                params = action.get("params") or {}
                col = params.get("col")
                row = params.get("row")
                node_type = str(params.get("type") or "")
                score = 0.0
                if graph is not None and isinstance(col, int) and isinstance(row, int):
                    try:
                        score = _num(graph.best_path_score(col, row, weights))
                    except Exception:
                        score = 0.0
                score += self._node_bonus(node_type, ctx)
                ranked.append((action, score))

            ranked.sort(key=lambda p: -p[1])
            return self._emit(
                observation,
                ranked,
                "路径规划：按整条可达路径的收益与当前血量权衡精英、营火与商店",
            )
        except Exception:
            return self._emergency(observation)

    # ------------------------------------------------------------------ #
    # 商店
    # ------------------------------------------------------------------ #

    def decide_shop(self, observation: dict):
        try:
            ctx = extract_context(observation)
            key = self._screen_key(ctx, "shop")
            repeats = self._screen_tick(key, observation)

            if repeats >= 1:
                ranked = []
                for action in observation.get("legalActions") or ():
                    if not isinstance(action, dict):
                        continue
                    kind = action.get("kind")
                    if kind == "shop_leave":
                        ranked.append((action, 8.0))
                    elif kind == "shop_buy":
                        ranked.append((action, 0.0))
                    else:
                        ranked.append((action, 3.0))
                return self._emit(
                    observation, ranked, "商店无进展：为避免循环，直接离开"
                )

            gold = _num(ctx.gold)
            deck = [c for c in (ctx.master_deck or ()) if isinstance(c, dict)]
            needs = self._deck_needs(ctx)
            curses = sum(1 for c in deck if _features(c).is_curse_or_status)

            removal_base = 0.0
            if curses > 0 or len(deck) >= 15 or needs["skill"] <= 0.2:
                removal_base = 24.0 + 4.0 * curses

            ranked = []
            for action in observation.get("legalActions") or ():
                if not isinstance(action, dict):
                    continue
                kind = action.get("kind")
                if kind == "shop_leave":
                    ranked.append((action, 2.0))
                    continue
                if kind != "shop_buy":
                    ranked.append((action, 1.0))
                    continue

                params = action.get("params") or {}
                try:
                    entry = str(classify_shop_action(action) or "").lower()
                except Exception:
                    entry = str(params.get("entryType") or "").lower()

                cost = _num(params.get("cost"))
                if cost > gold:
                    ranked.append((action, -40.0))
                    continue

                if "removal" in entry or "remove" in entry:
                    score = removal_base
                elif "relic" in entry:
                    score = 30.0
                elif "potion" in entry:
                    score = 11.0 if len(ctx.open_potion_slots) > 0 else -6.0
                elif "card" in entry:
                    card = {}
                    try:
                        card = card_for_action(ctx, action) or {}
                    except Exception:
                        card = {}
                    if not isinstance(card, dict) or not card:
                        card = params
                    score = self._score_card_pick(ctx, card, needs)
                else:
                    score = 5.0

                score -= cost * 0.09
                ranked.append((action, score))

            ranked.sort(key=lambda p: -p[1])
            return self._emit(
                observation,
                ranked,
                "商店：先补卡组缺口与移除诅咒，金不够就离开攒下个商店",
            )
        except Exception:
            return self._emergency(observation)

    # ------------------------------------------------------------------ #
    # 营火
    # ------------------------------------------------------------------ #

    def decide_rest(self, observation: dict):
        try:
            ctx = extract_context(observation)
            ratio = self._hp_ratio(ctx)
            missing = max(0.0, _num(ctx.max_hp) - _num(ctx.hp))
            ranked = []
            for action in observation.get("legalActions") or ():
                if not isinstance(action, dict):
                    continue
                try:
                    kind = str(classify_rest_action(action) or "").lower()
                except Exception:
                    kind = ""
                params = action.get("params") or {}
                if not kind:
                    kind = str(
                        params.get("kind")
                        or params.get("type")
                        or params.get("id")
                        or ""
                    ).lower()

                if "heal" in kind or "rest" in kind or "sleep" in kind:
                    score = 18.0 + 108.0 * (1.0 - ratio) + min(12.0, missing * 0.35)
                elif "smith" in kind or "upgrade" in kind or "forge" in kind:
                    score = 20.0 + 16.0 * ratio
                elif "remove" in kind or "toil" in kind:
                    score = 16.0
                elif "leave" in kind or "proceed" in kind or "skip" in kind:
                    score = 1.0
                else:
                    score = 6.0

                ranked.append((action, score))

            ranked.sort(key=lambda p: -p[1])
            return self._emit(
                observation,
                ranked,
                "营火：燃烧之血已覆盖战后回血，血量健康时优先锻造升级",
            )
        except Exception:
            return self._emergency(observation)

    # ------------------------------------------------------------------ #
    # 事件
    # ------------------------------------------------------------------ #

    def decide_event(self, observation: dict):
        try:
            ctx = extract_context(observation)
            key = self._screen_key(ctx, "event")
            repeats = self._screen_tick(key, observation)
            picked = self._event_picks.setdefault(key, set())
            ratio = self._hp_ratio(ctx)
            hp = _num(ctx.hp)

            ranked = []
            for action in observation.get("legalActions") or ():
                if not isinstance(action, dict):
                    continue
                kind = str(action.get("kind") or "")
                params = action.get("params") or {}

                if kind == "event_choose":
                    text = (
                        params.get("description")
                        or params.get("renderedDesc")
                        or params.get("title")
                        or ""
                    )
                    eff = _effects(text)
                    score = 10.0
                    score += _num(eff.heal) * 0.8
                    score += _num(eff.max_hp_gain) * 3.2
                    score += _num(eff.gold_gain) * 0.16
                    if eff.obtain_relic:
                        score += 13.0
                    if eff.obtain_potion:
                        score += 6.0 if len(ctx.open_potion_slots) > 0 else 1.0
                    if eff.obtain_card:
                        score += 4.0
                    if eff.remove_card:
                        score += 3.5
                    if eff.upgrade_card:
                        score += 2.5
                    if eff.transform_card:
                        score += 1.5
                    score -= _num(eff.hp_loss) * 1.3
                    score -= _num(eff.max_hp_loss) * 2.6
                    score -= _num(eff.gold_loss) * 0.12
                    if eff.curse_risk:
                        score -= 11.0
                    if ratio < 0.45:
                        score -= _num(eff.hp_loss) * 2.2
                    if hp > 0 and _num(eff.hp_loss) >= hp:
                        score -= 260.0

                    handle = str(
                        action.get("handle") or params.get("id") or params.get("index")
                    )
                    if repeats >= 1 and handle in picked:
                        score -= 30.0
                    ranked.append((action, score))
                elif (
                    "leave" in kind
                    or "proceed" in kind
                    or "skip" in kind
                    or "end" in kind
                ):
                    ranked.append((action, 2.0))
                else:
                    ranked.append((action, 1.0))

            ranked.sort(key=lambda p: -p[1])
            if ranked:
                top = ranked[0][0]
                if str(top.get("kind")) == "event_choose":
                    top_params = top.get("params") or {}
                    handle = str(
                        top.get("handle")
                        or top_params.get("id")
                        or top_params.get("index")
                    )
                    picked.add(handle)

            return self._emit(
                observation,
                ranked,
                "事件：偏好高收益低风险选项，血量偏低时回避生命代价",
            )
        except Exception:
            return self._emergency(observation)

    # ------------------------------------------------------------------ #
    # 宝箱 / 幕间
    # ------------------------------------------------------------------ #

    def decide_treasure(self, observation: dict):
        try:
            ranked = []
            for action in observation.get("legalActions") or ():
                if not isinstance(action, dict):
                    continue
                kind = str(action.get("kind") or "")
                if "open" in kind or "take" in kind:
                    ranked.append((action, 50.0))
                elif "leave" in kind or "skip" in kind:
                    ranked.append((action, 0.5))
                else:
                    ranked.append((action, 6.0))
            ranked.sort(key=lambda p: -p[1])
            return self._emit(
                observation, ranked, "宝箱：直接开启，白拿资源没有理由放弃"
            )
        except Exception:
            return self._emergency(observation)

    def decide_act(self, observation: dict):
        try:
            ranked = []
            for action in observation.get("legalActions") or ():
                if not isinstance(action, dict):
                    continue
                kind = str(action.get("kind") or "")
                if "proceed" in kind or "act" in kind:
                    ranked.append((action, 50.0))
                else:
                    ranked.append((action, 5.0))
            ranked.sort(key=lambda p: -p[1])
            return self._emit(observation, ranked, "幕间推进：收下奖励并进入下一幕")
        except Exception:
            return self._emergency(observation)

    # ------------------------------------------------------------------ #
    # 其他房间的兜底路由
    # ------------------------------------------------------------------ #

    def decide_other(self, observation: dict):
        try:
            priority = {
                "card_take": 20.0,
                "reward_take": 20.0,
                "treasure_open": 20.0,
                "act_proceed": 20.0,
                "map_go": 18.0,
                "event_choose": 15.0,
                "rest_choose": 15.0,
                "play_card": 10.0,
                "shop_buy": 8.0,
                "use_potion": 6.0,
                "end_turn": 2.0,
                "shop_leave": 1.0,
                "reward_skip": 1.0,
                "card_alternative": 0.0,
                "drop_potion": -3.0,
            }
            ranked = []
            for action in observation.get("legalActions") or ():
                if not isinstance(action, dict):
                    continue
                ranked.append(
                    (
                        action,
                        priority.get(str(action.get("kind") or ""), 3.0),
                    )
                )
            ranked.sort(key=lambda p: -p[1])
            return self._emit(
                observation, ranked, "通用决策：按动作类别优先级推进当前房间"
            )
        except Exception:
            return self._emergency(observation)

    # ------------------------------------------------------------------ #
    # 选择界面
    # ------------------------------------------------------------------ #

    def _selection_intent(self, scope: dict) -> str:
        raw = ""
        try:
            raw = str(classify_selection_intent(scope) or "").lower()
        except Exception:
            raw = ""
        prompt = str(scope.get("prompt") or "").lower()
        screen = str(scope.get("screen") or "").lower()
        text = "{} {} {}".format(raw, prompt, screen)

        if any(k in text for k in ("升级", "upgrade", "smith", "forge")):
            return "upgrade"
        if any(k in text for k in ("变换", "transform")):
            return "transform"
        if any(k in text for k in ("移除", "remove", "delete", "purge")):
            return "remove"
        if any(k in text for k in ("消耗", "exhaust")):
            return "exhaust"
        if any(k in text for k in ("弃置", "丢弃", "discard")):
            return "discard"
        if any(k in text for k in ("复制", "copy", "duplicate")):
            return "duplicate"
        if any(k in text for k in ("放回", "return", "put back")):
            return "return"
        if any(k in text for k in ("捆绑", "bundle")):
            return "bundle"
        return "choose"

    def _selection_summary(self, intent: str, count: int) -> str:
        table = {
            "upgrade": "优先升级收益最高的卡牌",
            "remove": "移除卡组里价值最低的牌",
            "transform": "变换掉价值最低的牌",
            "discard": "弃置对当前计划影响最小的牌",
            "exhaust": "消耗掉价值最低的牌",
            "return": "放回价值最低的牌",
            "duplicate": "复制价值最高的牌",
            "bundle": "选择总价值最高的组合",
        }
        base = table.get(intent, "选择综合价值最高的选项")
        return "{}（共 {} 项）".format(base, count)

    def decide_selection(self, observation: dict, scope: dict):
        try:
            scope = scope or observation.get("selectionScope") or {}
            candidates = [
                c for c in (scope.get("candidates") or ()) if isinstance(c, dict)
            ]
            if not candidates:
                return safe_fallback_decision(observation, "选择界面没有候选项")

            min_count = int(_num(scope.get("min"), 0))
            max_raw = scope.get("max")
            max_count = (
                int(_num(max_raw, min_count)) if max_raw is not None else min_count
            )
            allow_empty = bool(scope.get("allowEmpty"))
            cancelable = bool(scope.get("cancelable"))
            intent = self._selection_intent(scope)

            values = []
            for cand in candidates:
                index = cand.get("index")
                if isinstance(index, int):
                    values.append((index, self._candidate_value(cand)))
            if not values:
                return safe_fallback_decision(observation, "选择界面候选索引异常")

            removal = intent in ("remove", "transform", "discard", "exhaust", "return")
            if removal:
                values.sort(key=lambda p: (p[1], p[0]))
            else:
                values.sort(key=lambda p: (-p[1], p[0]))

            if max_count <= 0:
                max_count = min_count if min_count > 0 else len(values)
            max_count = max(0, min(max_count, len(values)))

            if min_count > 0:
                count = min_count
            elif allow_empty or cancelable:
                count = 0
            else:
                count = min(1, max_count)

            if intent == "upgrade" and max_count > count:
                count = max_count

            count = max(0, min(count, max_count, len(values)))
            indices = [index for index, _value in values[:count]]
            prefer_cancel = bool(cancelable and count <= 0)

            return make_selection_decision(
                scope,
                indices,
                prefer_cancel=prefer_cancel,
                prefer_min=(count <= min_count or min_count <= 0),
                summary=self._selection_summary(intent, count),
                thinking="",
            )
        except Exception:
            return safe_fallback_decision(observation, "选择界面安全兜底")


# --------------------------------------------------------------------------- #
# 注册
# --------------------------------------------------------------------------- #

ALGORITHMS = {
    "ironclad_a0_claude_opus_5_5": (
        lambda params: IroncladA0ClaudeOpus55Bot(),
        {
            "display_name": "铁甲A0 · Claude-Opus-5.5",
            "family": "Ironclad-A0",
            "color": "#a78bfa",
            "version": "1.0.0",
            "description": (
                "铁甲战士 A0 决策器：致命线优先、意图感知的攻防换算、"
                "MapGraph 全路径评估、燃烧之血导向的营火取舍，"
                "以及奖励/商店/事件三处反循环状态机。"
            ),
        },
    ),
}
