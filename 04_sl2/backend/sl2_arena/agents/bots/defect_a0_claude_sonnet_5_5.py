"""故障 A0 机器人 · Claude-Sonnet-5.5

角色：Defect（故障机器人）  难度：Ascension 0

初始遗物 / 开局状态
    Cracked Core：战斗开始时自动生成 1 颗闪电球，因此第一回合无需额外
    充能就已有电球节奏，起手优先考虑「保命 + 电球增伤」而非硬堆攻击。

战斗经济（combat economy）
    3 能量 / 回合，3 个球槽。能量优先花在：可击杀的伤害 > 抵挡本回合实际
    受击的护甲 > 集中/球槽等长期增益 > 抽牌与充能。0 能量时不打纯抽牌，
    有更好的选择就结束回合，绝不空转。

成长曲线（scaling plan）
    前期靠闪电球与打击过渡，中期用集中（Focus）、冰霜球与能力牌把每回合
    被动收益滚起来；黑暗球留作单体爆发，等离子球换取额外能量。升级优先给
    集中、球槽、充能与核心能力牌。

路线偏好（route appetite）
    A0 容错较高：生命健康时主动吃精英（遗物收益），生命偏低时把休整点权重
    拉高并回避精英，金币充裕时提高商店权重，宝箱优先。

治疗与删牌（healing / removal）
    休息点生命低于 65% 优先回复，否则优先锻造升级；商店与事件优先删除诅咒、
    状态牌与多余的打击/防御，其次删牌为精简牌组服务。

消耗品策略（consumable policy）
    药水只在血量低于 50%、本回合受击威胁超过 45% 生命，或精英/首领战第 4
    回合之后使用；其余时间囤积，避免浪费。

选牌意图（selection-screen intent）
    按提示词判定「取优」还是「取劣」：升级/复制/获得类选最高价值牌，
    弃置/移除/消耗/转变类选最低价值牌，严格服从 min/max/ordered 约束。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from sl2_arena.agents.base import AgentDecision
from sl2_arena.agents.sdk import (
    BaseArenaBot,
    GameContext,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_reward_action,
    classify_rest_action,
    classify_selection_intent,
    classify_shop_action,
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

__all__ = ["DefectA0Bot", "ALGORITHMS"]

_FLOOR_SCORE = -9999.0


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _num(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(out):
        return default
    return out


def _norm_key(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().replace(" ", "").replace("_", "").replace("-", "").lower()


def _text_of(obj: Any) -> str:
    if isinstance(obj, str):
        return obj.lower()
    if not isinstance(obj, Mapping):
        return ""
    bits: list[str] = []
    for key in ("renderedDesc", "description", "desc", "text", "title", "name", "id"):
        raw = obj.get(key)
        if isinstance(raw, str) and raw:
            bits.append(raw)
    return " ".join(bits).lower()


def _card_label(card: Any) -> str:
    if isinstance(card, Mapping):
        for key in ("name", "title", "id"):
            raw = card.get(key)
            if isinstance(raw, str) and raw:
                return raw
    return "卡片"


def _safe_card(ctx: GameContext, action: Mapping) -> dict:
    try:
        card = card_for_action(ctx, dict(action))
    except Exception:
        card = None
    if isinstance(card, Mapping) and card:
        return dict(card)
    params = action.get("params") if isinstance(action, Mapping) else None
    if isinstance(params, Mapping):
        inner = params.get("card")
        if isinstance(inner, Mapping) and inner:
            return dict(inner)
        return dict(params)
    return {}


def _safe_feats(card: Any):
    if not card:
        return None
    try:
        return parse_card_features(card)
    except Exception:
        return None


def _safe_target(ctx: GameContext, action: Mapping):
    try:
        target = target_enemy_for_action(ctx, dict(action))
    except Exception:
        return None
    return target if isinstance(target, Mapping) else None


def _safe_effect(text: str):
    try:
        return parse_effect_text(text or "")
    except Exception:
        return None


def _alt_kind(action: Mapping) -> str:
    try:
        kind = classify_card_alternative(dict(action))
    except Exception:
        kind = ""
    raw = _norm_key(kind) if isinstance(kind, str) else ""
    if raw:
        if "skip" in raw or "跳过" in raw or raw in ("leave", "cancel", "none", "no"):
            return "skip"
        return raw
    text = _text_of(action.get("params") or {})
    if "跳过" in text or "skip" in text:
        return "skip"
    return "other"


def _reward_kind(action: Mapping) -> str:
    try:
        kind = classify_reward_action(dict(action))
    except Exception:
        kind = ""
    params = action.get("params") if isinstance(action, Mapping) else None
    params = params if isinstance(params, Mapping) else {}
    parts = [
        kind,
        params.get("type"),
        params.get("rewardType"),
        params.get("kind"),
        params.get("id"),
    ]
    blob = " ".join(str(p) for p in parts if p).lower()
    if "removal" in blob or "remove" in blob or "purge" in blob:
        return "remove"
    if "upgrade" in blob or "smith" in blob:
        return "upgrade"
    if "card" in blob or "卡牌" in blob:
        return "card"
    if "gold" in blob or "金币" in blob:
        return "gold"
    if "relic" in blob or "遗物" in blob:
        return "relic"
    if "potion" in blob or "药水" in blob:
        return "potion"
    return "other"


def _is_bad_card(card: Any) -> bool:
    if not isinstance(card, Mapping):
        return False
    feats = _safe_feats(card)
    if feats is not None and getattr(feats, "is_curse_or_status", False):
        return True
    name = str(card.get("name") or card.get("id") or "").lower()
    return any(tok in name for tok in ("strike", "defend", "打击", "防御"))


# ---------------------------------------------------------------------------
# 机器人
# ---------------------------------------------------------------------------
class DefectA0Bot(BaseArenaBot):
    """Defect / Ascension 0 的确定性启发式机器人。"""

    CHARACTER = "Defect"
    ASCENSION = 0

    def __init__(self) -> None:
        super().__init__()
        self._seed = ""
        self._skipped_card_floors: set[tuple[int, int]] = set()
        self._screen_counts: dict[tuple, int] = {}
        self._event_picks: dict[tuple[int, int], list[int]] = {}

    # ----------------------------------------------------------------- run
    def on_run_start(self, seed: str) -> None:
        try:
            super().on_run_start(seed)
        except Exception:
            pass
        self._seed = str(seed or "")
        self._skipped_card_floors = set()
        self._screen_counts = {}
        self._event_picks = {}

    # ------------------------------------------------------------- 基础管线
    def _legal(self, ctx: GameContext | None) -> list[dict]:
        if ctx is None:
            return []
        obs = ctx.observation or {}
        return [a for a in (obs.get("legalActions") or ()) if isinstance(a, Mapping)]

    def _track(self, ctx: GameContext, kind: str) -> int:
        """统计同一界面签名出现的次数，用于打破不推进的死循环。"""
        handles = []
        for act in self._legal(ctx):
            handles.append(str(act.get("handle") or act.get("actionId")))
        key = (
            kind,
            int(_num(ctx.act_index)),
            int(_num(ctx.total_floor)),
            str(ctx.encounter_id),
            "|".join(sorted(handles)),
        )
        count = self._screen_counts.get(key, 0) + 1
        if len(self._screen_counts) > 512:
            self._screen_counts.clear()
        self._screen_counts[key] = count
        return count

    def _pick(
        self,
        ctx: GameContext | None,
        ranked: list[tuple[dict, float]] | None,
        summary: str,
        thinking: str = "",
    ) -> AgentDecision:
        legal = self._legal(ctx)
        by_id: dict[int, dict] = {}
        order: list[int] = []
        for act in legal:
            aid = act.get("actionId")
            if isinstance(aid, bool) or not isinstance(aid, int):
                continue
            if aid not in by_id:
                by_id[aid] = act
                order.append(aid)
        if not order:
            obs = (ctx.observation if ctx is not None else {}) or {}
            return self._fallback(obs, "无可执行动作")

        seen: set[int] = set()
        rows: list[tuple[dict, float]] = []
        for item in ranked or ():
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                continue
            act, score = item
            if not isinstance(act, Mapping):
                continue
            aid = act.get("actionId")
            if isinstance(aid, bool) or not isinstance(aid, int):
                continue
            if aid not in by_id or aid in seen:
                continue
            seen.add(aid)
            rows.append((dict(by_id[aid]), _num(score)))

        for aid in order:
            if aid not in seen:
                seen.add(aid)
                rows.append((dict(by_id[aid]), _FLOOR_SCORE))

        rows.sort(key=lambda pair: pair[1], reverse=True)
        limit = 3 if len(order) >= 3 else len(order)
        rows = rows[: max(1, limit)]
        chosen = rows[0][0]
        scored = [(act, float(score)) for act, score in rows]
        return choose_action(chosen, summary=summary, thinking=thinking, scored=scored)

    def _fallback(self, observation: dict, reason: str = "安全兜底") -> AgentDecision:
        try:
            return safe_fallback_decision(observation, reason)
        except Exception:
            pass
        try:
            acts = [
                a
                for a in (observation.get("legalActions") or ())
                if isinstance(a, Mapping)
            ]
            if acts:
                return choose_action(
                    dict(acts[0]),
                    summary=reason,
                    scored=[(dict(a), -1.0 - i) for i, a in enumerate(acts[:3])],
                )
        except Exception:
            pass
        try:
            return AgentDecision(
                action_id=None, cancel=True, thinking="", summary=reason
            )
        except Exception:
            return AgentDecision()  # type: ignore[call-arg]

    # ----------------------------------------------------------------- 路由
    def _route(
        self, ctx: GameContext, groups: Mapping[str, list[dict]]
    ) -> AgentDecision:
        if "map_go" in groups:
            return self._map(ctx)
        if "shop_buy" in groups or "shop_leave" in groups:
            return self._shop(ctx)
        if "rest_choose" in groups:
            return self._rest(ctx)
        if "event_choose" in groups:
            return self._event(ctx)
        if "treasure_open" in groups:
            return self._treasure(ctx)
        if "act_proceed" in groups:
            return self._act(ctx)
        if "card_take" in groups or "card_alternative" in groups:
            return self._card_reward(ctx)
        if "reward_take" in groups or "reward_skip" in groups:
            return self._reward(ctx)
        return self._other(ctx)

    # ------------------------------------------------------------- 钩子入口
    def decide_combat(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
        except Exception:
            return self._fallback(observation, "战斗上下文解析失败")
        try:
            return self._combat(ctx)
        except Exception:
            return self._fallback(observation, "战斗决策异常")

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            return self._card_reward(ctx)
        except Exception:
            return self._fallback(observation, "选牌奖励异常")

    def decide_reward(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            return self._reward(ctx)
        except Exception:
            return self._fallback(observation, "奖励领取异常")

    def decide_map(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            return self._map(ctx)
        except Exception:
            return self._fallback(observation, "路线选择异常")

    def decide_shop(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            return self._shop(ctx)
        except Exception:
            return self._fallback(observation, "商店决策异常")

    def decide_rest(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            return self._rest(ctx)
        except Exception:
            return self._fallback(observation, "休整决策异常")

    def decide_event(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            return self._event(ctx)
        except Exception:
            return self._fallback(observation, "事件决策异常")

    def decide_treasure(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            return self._treasure(ctx)
        except Exception:
            return self._fallback(observation, "宝箱决策异常")

    def decide_act(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            return self._act(ctx)
        except Exception:
            return self._fallback(observation, "幕间决策异常")

    def decide_other(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            return self._other(ctx)
        except Exception:
            return self._fallback(observation, "通用决策异常")

    def decide_selection(
        self, observation: dict, scope: dict | None = None
    ) -> AgentDecision:
        sc = (
            scope
            if isinstance(scope, Mapping)
            else (observation.get("selectionScope") or {})
        )
        ctx = None
        try:
            ctx = extract_context(observation)
        except Exception:
            ctx = None
        try:
            return self._selection(ctx, dict(sc) if isinstance(sc, Mapping) else {})
        except Exception:
            try:
                return make_selection_decision(
                    dict(sc) if isinstance(sc, Mapping) else {},
                    [],
                    prefer_cancel=bool((sc or {}).get("cancelable")),
                    summary="选牌兜底",
                )
            except Exception:
                return self._fallback(observation, "选牌兜底")

    # ----------------------------------------------------------------- 战斗
    def _combat(self, ctx: GameContext) -> AgentDecision:
        groups = group_actions(self._legal(ctx))
        if not any(k in groups for k in ("play_card", "end_turn", "use_potion")):
            return self._route(ctx, groups)

        obs = ctx.observation or {}
        player = obs.get("player") or {}
        alive = tuple(ctx.living_enemies or ())
        incoming = _num(total_incoming_damage(alive))
        unblocked = _num(unblocked_damage(player, alive))
        hp = max(1.0, _num(ctx.hp, 1.0))
        hp_ratio = _num(ctx.hp_ratio, hp / max(1.0, _num(ctx.max_hp, hp)))
        threat = min(2.0, unblocked / hp)
        n_alive = len(alive)
        energy = _num(ctx.energy)

        ranked: list[tuple[dict, float]] = []
        best_play = 0.0
        best_label = "结束回合"

        for action in groups.get("play_card", ()):
            card = _safe_card(ctx, action)
            feats = _safe_feats(card)
            if feats is None:
                continue
            if getattr(feats, "unplayable", False) or getattr(
                feats, "is_curse_or_status", False
            ):
                continue
            cost = _num(getattr(feats, "energy_cost", 0))
            if cost > energy and not getattr(feats, "is_x_cost", False):
                continue
            target = _safe_target(ctx, action)
            score = self._play_score(
                ctx, feats, card, target, incoming, threat, hp_ratio, n_alive, energy
            )
            if score <= 0.0:
                continue
            ranked.append((action, score))
            if score > best_play:
                best_play = score
                best_label = _card_label(card)

        for action in groups.get("use_potion", ()):
            ranked.append(
                (action, self._potion_value(ctx, action, incoming, hp_ratio, threat))
            )
        for action in groups.get("drop_potion", ()):
            ranked.append((action, -500.0))

        for action in groups.get("end_turn", ()):
            ranked.append((action, 0.0 if best_play >= 3.0 else 120.0))

        if best_play >= 3.0:
            summary = f"出牌：{best_label}｜受击 {int(incoming)}｜余能量 {int(energy)}"
        else:
            summary = f"结束回合｜受击 {int(incoming)}｜护甲 {int(_num(ctx.block))}"
        return self._pick(ctx, ranked, summary)

    def _play_score(
        self,
        ctx: GameContext,
        feats: Any,
        card: dict,
        target: Mapping | None,
        incoming: float,
        threat: float,
        hp_ratio: float,
        n_alive: int,
        energy: float,
    ) -> float:
        score = 0.0
        text = _text_of(card)

        dmg = _num(getattr(feats, "total_damage", 0))
        vuln = _num(getattr(feats, "apply_vulnerable", 0))
        weak = _num(getattr(feats, "apply_weak", 0))
        poison = _num(getattr(feats, "apply_poison", 0))
        block = _num(getattr(feats, "block", 0))
        heal = _num(getattr(feats, "heal", 0))
        draw = _num(getattr(feats, "draw", 0))
        egain = _num(getattr(feats, "energy_gain", 0))
        focus = _num(getattr(feats, "gain_focus", 0))
        strength = _num(getattr(feats, "gain_strength", 0))
        dex = _num(getattr(feats, "gain_dexterity", 0))
        cost = _num(getattr(feats, "energy_cost", 0))
        is_aoe = bool(getattr(feats, "is_aoe", False))
        x_cost = bool(getattr(feats, "is_x_cost", False))
        card_type = str(getattr(feats, "card_type", "") or "")

        # 伤害与击杀判定
        if dmg > 0.0:
            mult = 1.0 + 0.55 * vuln
            if is_aoe and n_alive > 1:
                score += min(dmg * mult * min(n_alive, 4), 95.0) * 0.95
            else:
                score += min(dmg * mult, 48.0) * 1.05
            targets = (
                list(ctx.living_enemies or ())
                if is_aoe
                else ([target] if target else [])
            )
            for enemy in targets:
                if dmg * mult >= _num(effective_hp(enemy)) - 0.5:
                    score += 36.0
                    break
            if not is_aoe and target is not None:
                ehp = max(1.0, _num(effective_hp(target), 1.0))
                if dmg * mult >= ehp * 0.55:
                    score += 3.0
                score += 0.35 * min(_num(enemy_incoming_damage(target)), 40.0)

        # 防御：只按真正会吃到的伤害计价
        if block > 0.0:
            soak = min(block, max(0.0, incoming))
            score += soak * (0.85 + 1.35 * min(1.0, threat))
            if block > incoming:
                score += (block - incoming) * 0.18
            if threat >= 0.35:
                score += 3.0

        if heal > 0.0:
            score += heal * (1.9 if hp_ratio < 0.45 else 0.9)
        if draw > 0.0:
            score += draw * (1.9 if (energy > 0.0 or x_cost) else 0.7)
        if egain > 0.0:
            score += egain * 6.5
        stars = _num(getattr(feats, "star_gain", 0))
        if stars > 0.0:
            score += stars * 0.25

        # 长期增益
        if focus > 0.0:
            score += focus * 13.0 + 4.0
        if strength > 0.0:
            score += strength * 3.5
        if dex > 0.0:
            score += dex * 3.2
        if vuln > 0.0:
            score += vuln * 3.0 * (1.0 + min(1.0, threat))
        if weak > 0.0:
            score += weak * 3.4
        if poison > 0.0:
            score += poison * 1.9

        low_type = card_type.lower()
        if "power" in low_type or "能力" in low_type:
            score += 3.5 if _num(ctx.turn) <= 5.0 else 0.8

        score += self._orb_text_bonus(text, ctx, threat, focus)

        if getattr(feats, "exhausts", False):
            score -= 1.0
        if getattr(feats, "retains", False):
            score += 0.3
        if getattr(feats, "ethereal", False):
            score += 0.8

        if x_cost:
            score += energy * 1.2
        else:
            score -= max(0.0, cost) * 0.55

        return score

    def _orb_text_bonus(
        self, text: str, ctx: GameContext, threat: float, focus: float
    ) -> float:
        if not text:
            return 0.0
        bonus = 0.0
        orbs = ctx.orbs or ()
        if (
            "channel" in text
            or "引导" in text
            or "充能" in text
            or ("orb" in text and "生成" in text)
        ):
            bonus += 5.0
        if "lightning" in text or "闪电" in text:
            bonus += 3.0
        if "frost" in text or "冰霜" in text:
            bonus += 2.5 + 3.0 * min(1.0, threat)
        if "dark" in text or "黑暗" in text:
            bonus += 4.0
        if "plasma" in text or "等离子" in text:
            bonus += 5.0
        if "evoke" in text or "激发" in text or "释放" in text:
            bonus += 3.0 + 0.8 * len(orbs)
        if "orb slot" in text or "球槽" in text:
            bonus += 6.0
        if focus <= 0.0 and ("focus" in text or "集中" in text or "专注" in text):
            bonus += 6.0
        return bonus

    def _resolve_potion(self, ctx: GameContext, action: Mapping) -> dict:
        params = action.get("params") if isinstance(action, Mapping) else None
        params = dict(params) if isinstance(params, Mapping) else {}
        potions = list(ctx.potions or ())
        slot = None
        for key in ("slot", "slotIndex", "index", "potionSlot", "handIndex"):
            raw = params.get(key)
            if isinstance(raw, int) and not isinstance(raw, bool):
                slot = raw
                break
        if slot is not None and 0 <= slot < len(potions):
            potion = potions[slot]
            if isinstance(potion, Mapping) and not potion.get("empty"):
                return dict(potion)
        pid = params.get("potionId") or params.get("id")
        if pid:
            for potion in potions:
                if isinstance(potion, Mapping) and potion.get("id") in (pid,):
                    return dict(potion)
        return params

    def _potion_value(
        self,
        ctx: GameContext,
        action: Mapping,
        incoming: float,
        hp_ratio: float,
        threat: float,
    ) -> float:
        potion = self._resolve_potion(ctx, action)
        text = _text_of(potion) or _text_of(action.get("params") or {})
        eff = _safe_effect(text)
        dmg = _num(getattr(eff, "damage", 0))
        blk = _num(getattr(eff, "block", 0))
        heal = _num(getattr(eff, "heal", 0))
        maxhp = _num(getattr(eff, "max_hp_gain", 0))
        util = dmg * 1.15 + blk * 1.0 + heal * 1.5 + maxhp * 6.0
        if util <= 0.0:
            util = 6.0
        room = _norm_key(ctx.room_type)
        hard = room in ("boss", "secondboss", "elite")
        urgent = (
            hp_ratio <= 0.5
            or threat >= 0.45
            or _num(incoming) >= max(1.0, _num(ctx.hp, 1.0)) * 0.5
        )
        if urgent:
            return min(util * 1.7, 80.0)
        if hard and _num(ctx.turn) >= 4.0:
            return min(util * 1.1, 60.0)
        return -2.0

    # ------------------------------------------------------------- 卡牌价值
    def _card_value(self, ctx: GameContext | None, card: Any) -> float:
        if isinstance(card, str):
            card = {"id": card}
        if not isinstance(card, Mapping):
            return 0.0
        feats = _safe_feats(card)
        if feats is None:
            return 0.0
        if getattr(feats, "is_curse_or_status", False):
            return -14.0
        if getattr(feats, "unplayable", False):
            return -10.0

        score = 0.0
        score += min(_num(getattr(feats, "total_damage", 0)), 26.0) * 0.50
        score += min(_num(getattr(feats, "block", 0)), 26.0) * 0.42
        focus = _num(getattr(feats, "gain_focus", 0))
        score += focus * 6.5
        score += _num(getattr(feats, "draw", 0)) * 1.5
        score += _num(getattr(feats, "energy_gain", 0)) * 5.0
        score += _num(getattr(feats, "apply_vulnerable", 0)) * 2.0
        score += _num(getattr(feats, "apply_weak", 0)) * 1.8
        score += _num(getattr(feats, "apply_poison", 0)) * 1.1
        score += _num(getattr(feats, "heal", 0)) * 0.7
        score += _num(getattr(feats, "gain_strength", 0)) * 2.8
        score += _num(getattr(feats, "gain_dexterity", 0)) * 2.6
        if getattr(feats, "is_aoe", False):
            score += 2.2

        ctype = str(getattr(feats, "card_type", "") or "").lower()
        if "power" in ctype or "能力" in ctype:
            score += 3.2

        rarity = str(getattr(feats, "rarity", "") or card.get("rarity") or "").lower()
        if "rare" in rarity or "稀有" in rarity:
            score += 2.4
        elif "uncommon" in rarity or "罕见" in rarity:
            score += 1.1

        cost = _num(getattr(feats, "energy_cost", 0))
        if cost > 2.0:
            score -= (cost - 2.0) * 0.8
        if getattr(feats, "exhausts", False):
            score -= 0.6
        if getattr(feats, "is_x_cost", False):
            score += 1.5

        text = _text_of(card)
        if text:
            if "lightning" in text or "闪电" in text:
                score += 2.0
            if "frost" in text or "冰霜" in text:
                score += 2.0
            if "dark" in text or "黑暗" in text:
                score += 2.4
            if "plasma" in text or "等离子" in text:
                score += 2.6
            if "orb slot" in text or "球槽" in text:
                score += 4.5
            if focus <= 0.0 and ("focus" in text or "集中" in text or "专注" in text):
                score += 4.0
            if "evoke" in text or "激发" in text or "释放" in text:
                score += 1.5
            if "ethereal" in text or "虚无" in text:
                score -= 1.2
        return score

    # ------------------------------------------------------------- 选牌奖励
    def _card_reward(self, ctx: GameContext) -> AgentDecision:
        groups = group_actions(self._legal(ctx))
        key = (int(_num(ctx.act_index)), int(_num(ctx.total_floor)))
        takes = groups.get("card_take", [])
        alts = groups.get("card_alternative", [])
        reward_skips = groups.get("reward_skip", [])

        if key in self._skipped_card_floors:
            ranked: list[tuple[dict, float]] = []
            ranked += [(a, 400.0) for a in alts if _alt_kind(a) == "skip"]
            ranked += [(a, 390.0) for a in reward_skips]
            ranked += [(a, 0.0) for a in alts if _alt_kind(a) != "skip"]
            ranked += [(a, -120.0) for a in takes]
            if ranked:
                return self._pick(ctx, ranked, "本层卡牌奖励已跳过，直接离开")

        deck_size = len(ctx.master_deck or ())
        threshold = 2.6 + max(0.0, deck_size - 22.0) * 0.12
        ranked = []
        best_score = _FLOOR_SCORE
        best_card: dict = {}
        for action in takes:
            card = _safe_card(ctx, action)
            value = self._card_value(ctx, card)
            ranked.append((action, value))
            if value > best_score:
                best_score = value
                best_card = card

        skip_actions = [a for a in alts if _alt_kind(a) == "skip"] + list(reward_skips)

        if best_card and best_score >= threshold:
            return self._pick(
                ctx,
                ranked,
                f"选牌：{_card_label(best_card)}｜评分 {best_score:.1f}（阈值 {threshold:.1f}）",
            )

        if skip_actions:
            self._skipped_card_floors.add(key)
            ranked = [(a, 400.0) for a in skip_actions]
            ranked += [(a, 0.0) for a in alts if a not in skip_actions]
            ranked += [(a, -60.0) for a in takes]
            return self._pick(ctx, ranked, "跳过本次卡牌奖励（提升不足，保留牌组精简）")

        if ranked:
            return self._pick(
                ctx, ranked, f"选牌：{_card_label(best_card)}｜评分 {best_score:.1f}"
            )
        return self._fallback(ctx.observation or {}, "无卡牌选择项")

    # --------------------------------------------------------------- 奖励界面
    def _reward(self, ctx: GameContext) -> AgentDecision:
        groups = group_actions(self._legal(ctx))
        key = (int(_num(ctx.act_index)), int(_num(ctx.total_floor)))
        repeats = self._track(ctx, "reward")
        ranked: list[tuple[dict, float]] = []

        for action in groups.get("reward_take", []):
            kind = _reward_kind(action)
            params = (
                action.get("params")
                if isinstance(action.get("params"), Mapping)
                else {}
            )
            if kind == "card" and key in self._skipped_card_floors:
                ranked.append((action, -80.0))
                continue
            if kind == "gold":
                score = (
                    6.0
                    + min(_num(params.get("gold") or params.get("amount")), 100.0)
                    * 0.02
                )
            elif kind == "relic":
                score = 12.0
            elif kind == "potion":
                score = 7.0 if ctx.open_potion_slots else -6.0
            elif kind == "card":
                score = 8.0
            elif kind in ("remove", "upgrade"):
                score = 9.0
            else:
                score = 5.0
            ranked.append((action, score))

        leave_score = -20.0
        if repeats >= 3:
            leave_score = 600.0
        for action in groups.get("reward_skip", []):
            ranked.append((action, leave_score))

        if not ranked:
            return self._fallback(ctx.observation or {}, "奖励界面无选项")
        summary = "领取奖励" if leave_score < 0 else "奖励界面反复出现，直接跳过"
        return self._pick(ctx, ranked, summary)

    # ----------------------------------------------------------------- 地图
    def _map_weights(self, hp_ratio: float, gold: float, act: int) -> dict[str, float]:
        base = {
            "Monster": 1.0,
            "Elite": 0.6,
            "RestSite": 1.2,
            "Shop": 0.8,
            "Treasure": 1.6,
            "Unknown": 0.9,
            "Boss": 0.2,
            "SecondBoss": 0.2,
        }
        if hp_ratio < 0.45:
            base["RestSite"] += 1.8
            base["Elite"] -= 1.6
            base["Unknown"] -= 0.5
        elif hp_ratio > 0.80:
            base["Elite"] += 0.9
            base["Unknown"] += 0.4
        if gold >= 160.0:
            base["Shop"] += 1.0
        elif gold < 50.0:
            base["Shop"] -= 0.6
        if act <= 0:
            base["Elite"] -= 0.3

        weights: dict[str, float] = {}
        for key, value in base.items():
            weights[key] = value
            weights[key.lower()] = value
        weights["rest"] = base["RestSite"]
        weights["event"] = base["Unknown"]
        weights["combat"] = base["Monster"]
        return weights

    def _map(self, ctx: GameContext) -> AgentDecision:
        groups = group_actions(self._legal(ctx))
        actions = groups.get("map_go", [])
        if not actions:
            return self._route(ctx, groups)

        hp_ratio = _num(ctx.hp_ratio, 1.0)
        gold = _num(ctx.gold)
        act = int(_num(ctx.act_index))
        weights = self._map_weights(hp_ratio, gold, act)

        graph = None
        try:
            graph = MapGraph.from_observation(ctx.observation or {})
        except Exception:
            graph = None

        ranked: list[tuple[dict, float]] = []
        best_score = _FLOOR_SCORE
        best_label = "前进"
        for action in actions:
            params = (
                action.get("params")
                if isinstance(action.get("params"), Mapping)
                else {}
            )
            node_type = _norm_key(params.get("type"))
            score = weights.get(node_type, 1.0)
            if graph is not None:
                try:
                    col = int(_num(params.get("col")))
                    row = int(_num(params.get("row")))
                    score += 0.25 * _num(graph.best_path_score(col, row, weights))
                    counts = graph.reachable_type_counts(col, row) or {}
                    lower = {str(k).lower(): _num(v) for k, v in counts.items()}
                    if hp_ratio < 0.45 and (lower.get("restsite") or lower.get("rest")):
                        score += 0.5
                    if gold >= 150.0 and lower.get("shop"):
                        score += 0.4
                    if (lower.get("elite") or 0.0) > 2.0 and hp_ratio < 0.60:
                        score -= 0.4
                except Exception:
                    pass
            ranked.append((action, score))
            if score > best_score:
                best_score = score
                best_label = str(params.get("type") or "前进")

        return self._pick(
            ctx, ranked, f"路线：{best_label}（生命 {int(hp_ratio * 100)}%）"
        )

    # ----------------------------------------------------------------- 商店
    def _shop_item_value(
        self, ctx: GameContext, action: Mapping, gold: float
    ) -> tuple[float, str]:
        params = (
            action.get("params") if isinstance(action.get("params"), Mapping) else {}
        )
        try:
            kind = classify_shop_action(dict(action))
        except Exception:
            kind = ""
        entry = _norm_key(params.get("entryType") or kind)
        if "leave" in entry or "leave" in _norm_key(kind):
            return _FLOOR_SCORE, "离开"
        cost = _num(params.get("cost"), 999.0)
        text = _text_of(params)
        if gold < cost:
            return -50.0, "金币不足"
        if "removal" in entry or "remove" in entry or "删除" in text or "移除" in text:
            value = 9.0
            if any(_is_bad_card(card) for card in (ctx.master_deck or ())):
                value += 6.0
            return value - cost * 0.045, "删牌"
        if entry == "relic" or "relic" in entry:
            return 12.0 - cost * 0.045, "遗物"
        if entry == "potion" or "potion" in entry:
            if not ctx.open_potion_slots:
                return -10.0, "药水栏已满"
            return 5.0 - cost * 0.05, "药水"

        card = _safe_card(ctx, action) or params
        value = self._card_value(ctx, card)
        return value - cost * 0.06, f"卡牌 {_card_label(card)}"

    def _shop(self, ctx: GameContext) -> AgentDecision:
        groups = group_actions(self._legal(ctx))
        gold = _num(ctx.gold)
        repeats = self._track(ctx, "shop")
        ranked: list[tuple[dict, float]] = []
        best_score = _FLOOR_SCORE
        best_label = "离开"

        for action in groups.get("shop_buy", []):
            value, label = self._shop_item_value(ctx, action, gold)
            ranked.append((action, value))
            if value > best_score:
                best_score = value
                best_label = label

        leave_score = 0.0
        if repeats >= 3:
            leave_score = 900.0
        for action in groups.get("shop_leave", []):
            ranked.append((action, leave_score))

        if not ranked:
            return self._fallback(ctx.observation or {}, "商店无选项")
        if best_score <= leave_score + 1.0:
            return self._pick(ctx, ranked, "离开商店：没有值得购买的商品")
        return self._pick(ctx, ranked, f"购买：{best_label}｜余金币 {int(gold)}")

    # ----------------------------------------------------------------- 休整
    def _rest(self, ctx: GameContext) -> AgentDecision:
        groups = group_actions(self._legal(ctx))
        actions = groups.get("rest_choose", [])
        if not actions:
            return self._route(ctx, groups)

        hp_ratio = _num(ctx.hp_ratio, 1.0)
        repeats = self._track(ctx, "rest")
        ranked: list[tuple[dict, float]] = []
        best_score = _FLOOR_SCORE
        best_label = "休整"

        for action in actions:
            params = (
                action.get("params")
                if isinstance(action.get("params"), Mapping)
                else {}
            )
            try:
                kind = classify_rest_action(dict(action))
            except Exception:
                kind = ""
            blob = (_text_of(params) + " " + str(kind or "")).lower()
            if any(tok in blob for tok in ("smith", "upgrade", "锻造", "升级", "强化")):
                score = 6.0 + (5.0 if hp_ratio > 0.65 else -1.0)
            elif any(
                tok in blob for tok in ("rest", "heal", "sleep", "休息", "回复", "治疗")
            ):
                score = 4.0 + 8.0 * (1.0 - min(1.0, hp_ratio))
            elif any(
                tok in blob for tok in ("dig", "lift", "toke", "挖掘", "举起", "回忆")
            ):
                score = 5.0
            else:
                score = 2.0
            ranked.append((action, score))
            if score > best_score:
                best_score = score
                best_label = str(
                    params.get("title") or params.get("id") or kind or "休整"
                )

        if repeats >= 3:
            ranked = [(action, 800.0 - i) for i, (action, _) in enumerate(ranked)]
        return self._pick(
            ctx, ranked, f"休整：{best_label}｜生命 {int(hp_ratio * 100)}%"
        )

    # ----------------------------------------------------------------- 事件
    def _event(self, ctx: GameContext) -> AgentDecision:
        groups = group_actions(self._legal(ctx))
        actions = groups.get("event_choose", [])
        if not actions:
            return self._route(ctx, groups)

        hp_ratio = _num(ctx.hp_ratio, 1.0)
        hp = max(1.0, _num(ctx.hp, 1.0))
        repeats = self._track(ctx, "event")
        ranked: list[tuple[dict, float]] = []
        best_score = _FLOOR_SCORE
        best_label = "选项"

        for action in actions:
            params = (
                action.get("params")
                if isinstance(action.get("params"), Mapping)
                else {}
            )
            text = _text_of(params)
            eff = _safe_effect(text)
            score = 0.0
            score += _num(getattr(eff, "damage", 0)) * 0.9
            score += _num(getattr(eff, "block", 0)) * 0.8
            score += _num(getattr(eff, "heal", 0)) * 1.0
            score += _num(getattr(eff, "max_hp_gain", 0)) * 4.0
            score -= _num(getattr(eff, "max_hp_loss", 0)) * 6.0
            hp_loss = _num(getattr(eff, "hp_loss", 0))
            score -= hp_loss * 1.6
            score += _num(getattr(eff, "gold_gain", 0)) * 0.05
            score -= _num(getattr(eff, "gold_loss", 0)) * 0.04
            if _num(getattr(eff, "obtain_relic", 0)):
                score += 6.0
            if _num(getattr(eff, "obtain_potion", 0)):
                score += 2.0
            if _num(getattr(eff, "obtain_card", 0)):
                score += 2.0
            if _num(getattr(eff, "remove_card", 0)):
                score += 5.0
            if _num(getattr(eff, "upgrade_card", 0)):
                score += 4.0
            if _num(getattr(eff, "curse_risk", 0)):
                score -= 8.0
            if hp_loss >= hp * 0.5:
                score -= 10.0
            if any(tok in text for tok in ("离开", "leave", "继续", "proceed", "结束")):
                score = max(score, -1.0)
            ranked.append((action, score))
            if score > best_score:
                best_score = score
                best_label = str(params.get("title") or params.get("id") or "选项")

        if repeats >= 3:
            picked = self._event_picks.setdefault(
                (int(_num(ctx.act_index)), int(_num(ctx.total_floor))), []
            )
            reranked: list[tuple[dict, float]] = []
            for i, (action, _) in enumerate(ranked):
                aid = action.get("actionId")
                reranked.append((action, -100.0 - i if aid in picked else 600.0 - i))
            if all(action.get("actionId") in picked for action, _ in ranked):
                reranked = [(action, 500.0 - i) for i, (action, _) in enumerate(ranked)]
            if reranked:
                chosen_id = reranked[0][0].get("actionId")
                if chooser_id_ok(chosen_id):
                    picked.append(chosen_id)
            return self._pick(ctx, reranked, "事件反复出现，切换选项")

        return self._pick(
            ctx, ranked, f"事件：{best_label}｜生命 {int(hp_ratio * 100)}%"
        )

    # ----------------------------------------------------------------- 宝箱
    def _treasure(self, ctx: GameContext) -> AgentDecision:
        groups = group_actions(self._legal(ctx))
        ranked = [(action, 10.0) for action in groups.get("treasure_open", [])]
        if not ranked:
            return self._route(ctx, groups)
        return self._pick(ctx, ranked, "开启宝箱")

    # ----------------------------------------------------------------- 幕间
    def _act(self, ctx: GameContext) -> AgentDecision:
        groups = group_actions(self._legal(ctx))
        ranked = [(action, 10.0) for action in groups.get("act_proceed", [])]
        if not ranked:
            return self._route(ctx, groups)
        return self._pick(ctx, ranked, "进入下一幕")

    # ----------------------------------------------------------------- 通用
    def _other(self, ctx: GameContext) -> AgentDecision:
        ranked: list[tuple[dict, float]] = []
        for action in self._legal(ctx):
            kind = str(action.get("kind") or "")
            score = 1.0
            if kind in ("end_turn", "act_proceed", "shop_leave", "reward_skip"):
                score = 0.5
            ranked.append((action, score))
        return self._pick(ctx, ranked, "通用行动")

    # ----------------------------------------------------------------- 选牌
    def _selection(self, ctx: GameContext | None, scope: dict) -> AgentDecision:
        candidates = [
            cand
            for cand in (scope.get("candidates") or ())
            if isinstance(cand, Mapping) and isinstance(cand.get("index"), int)
        ]
        minimum = int(_num(scope.get("min"), 1))
        maximum = int(_num(scope.get("max"), 1))
        cancelable = bool(scope.get("cancelable"))
        if not candidates:
            return make_selection_decision(
                scope, [], prefer_cancel=cancelable, summary="无可选目标"
            )

        blob = " ".join(
            str(scope.get(key) or "") for key in ("prompt", "screen", "selectionId")
        ).lower()
        try:
            intent = str(classify_selection_intent(scope) or "").lower()
        except Exception:
            intent = ""
        blob = blob + " " + intent

        low_tokens = (
            "discard",
            "弃置",
            "弃牌",
            "remove",
            "删除",
            "移除",
            "exhaust",
            "消耗",
            "transform",
            "转变",
            "lose",
            "失去",
            "sacrifice",
            "献祭",
            "destroy",
            "摧毁",
        )
        mode = "low" if any(tok in blob for tok in low_tokens) else "high"

        scored: list[tuple[float, int]] = []
        for cand in candidates:
            inner = cand.get("card")
            card: Any = inner if isinstance(inner, Mapping) else cand
            value = self._card_value(ctx, card) if ctx is not None else 0.0
            scored.append((value, int(cand["index"])))
        scored.sort(key=lambda pair: pair[0], reverse=(mode == "high"))

        if mode == "high":
            want = maximum if maximum > 0 else len(scored)
        else:
            want = minimum if minimum > 0 else 1
        want = max(1, min(want, len(scored)))
        if maximum > 0:
            want = min(want, maximum)
        if minimum > 0:
            want = max(want, min(minimum, len(scored)))

        indices = [index for _, index in scored[:want]]
        summary = f"选择 {len(indices)} 张（{'取优' if mode == 'high' else '取劣'}）"
        return make_selection_decision(
            scope,
            indices,
            prefer_cancel=False,
            prefer_min=(want == minimum and minimum > 0),
            summary=summary,
            thinking="",
        )


def chooser_id_ok(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


ALGORITHMS = {
    "defect_a0_claude_sonnet_5_5": (
        lambda params=None: DefectA0Bot(),
        {
            "display_name": "故障A0 · Claude-Sonnet-5.5",
            "family": "Defect-A0",
            "color": "#c084fc",
            "version": "1.0.0",
            "description": "Defect A0：闪电球前期输出、冰霜球减伤，集中与球槽滚雪球；稳健路线，升级与精简优先。",
        },
    ),
}
