"""SL2 Arena bot for NECROBINDER at Ascension 0 (Gemini-4-Neon).

Specialization Profile
----------------------
- Character / Ascension: NECROBINDER, Ascension 0 (base enemy HP/damage, 3 potion
  slots, full HP restore after Act bosses).
- Starting Relic: Bound Phylactery (summons Osty at combat start / sustains Osty).
- Combat Economy:
  - Leverage Osty as both a persistent HP shield and an offensive enabler.
  - Sequence 0-cost Souls / free draw / energy gain before spending energy.
  - Sequence Summon effects before Osty-dependent or Osty-HP-scaling attacks, and
    sequence Vulnerable/Weak before multi-hit attacks.
  - Track enemy Doom stacks against current HP: cross Doom-lethal thresholds
    efficiently (using either Doom or direct HP chip damage) and avoid wasting
    extra Doom or non-lethal attacks on enemies already doomed to die at end of
    turn unless killing them immediately prevents significant unblocked damage.
- Scaling Plan:
  - Hybrid Osty/Summon + Doom + Soul/Draw engine. Early Act 1 prioritizes
    frontloaded damage, Summon consistency, Doom finishers, and at least one AoE
    tool; Act 2–3 emphasize block efficiency, AoE, energy/draw/Souls, and scaling
    Powers while avoiding deck bloat.
- Route Appetite:
  - Proactive Elite hunting on A0 when HP and deck damage/Osty/Doom are healthy,
    paired with nearby RestSites for upgrades and Shops when gold >= 180.
  - Defensive pivot toward RestSites and Unknown/Shop nodes when HP drops below
    safe thresholds.
- Healing / Removal / Upgrade Priorities:
  - RestSites: Prefer Smith (upgrading Summon, Doom, AoE, Power, and Osty payoff
    cards) above ~60% HP; heal below ~58% HP or before dangerous Boss/Elite fights.
  - Removals: High shop/event priority on Curses first, then starter Strikes,
    then excess starter Defends to cycle Summon/Doom/Soul payoffs faster.
- Consumable Policy:
  - Always check `bool(ctx.open_potion_slots)` before taking or buying potions.
  - Save high-impact potions for Elites, Bosses, lethal prevention, or saving
    >= 12–15 HP; spend weaker potions earlier when potion slots are full.
- Selection-Screen Intent:
  - In-combat (`NPlayerHand`, `NCombatPileCardSelectScreen`, `NChooseACardSelectionScreen`):
    discard/exhaust unplayable Curses/Statuses and unplayable/low-impact cards
    first; fetch/retain/create Summon (if Osty is down), needed Block, Doom
    finishers, or affordable lethal damage.
  - Out-of-combat (`NCardGridSelectionScreen`, `NChooseABundleSelectionScreen`):
    remove/transform Curses and starter Strikes first; upgrade/duplicate core
    Summon, Doom, Osty-payoff, AoE, and Power cards.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from sl2_arena.agents.sdk import (
    AgentDecision,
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
    deterministic_rng,
    effective_hp,
    enemy_attack_hits,
    enemy_incoming_damage,
    enemy_intent_tags,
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
# Precompiled Necrobinder domain patterns (English + Chinese localization)
# ---------------------------------------------------------------------------

_RE_DOOM_NUM = re.compile(
    r"(?:apply|inflict|deal|gain|add|give|施加|造成|赋予)?\s*(\d+)\s*(?:stacks?\s*of\s*)?(?:层)?\s*(?:doom|厄运|末日)"
    r"|(?:doom|厄运|末日)\s*(?:\+)?\s*(\d+)",
    re.IGNORECASE,
)
_RE_DOOM_DOUBLE = re.compile(
    r"(?:double|triple|multiply).{0,24}doom|(?:厄运|末日).{0,16}(?:翻倍|加倍|乘)",
    re.IGNORECASE,
)
_RE_DOOM_TRIGGER = re.compile(
    r"(?:trigger|activate|detonate).{0,20}doom|(?:立即)?(?:触发|引爆).{0,12}(?:厄运|末日)",
    re.IGNORECASE,
)
_RE_SUMMON_NUM = re.compile(
    r"(?:summon|召唤)\s*(\d+)|(?:osty|奥斯提).{0,18}(?:gain|heal|获得|恢复|增加)\s*(\d+)\s*(?:hp|生命)",
    re.IGNORECASE,
)
_RE_OSTY_REF = re.compile(r"\bosty\b|奥斯提", re.IGNORECASE)
_RE_OSTY_ATTACK = re.compile(
    r"(?:osty|奥斯提).{0,28}(?:deal|attack|hit|damage|造成|攻击|伤害)"
    r"|(?:deal|造成).{0,24}(?:osty|奥斯提)",
    re.IGNORECASE,
)
_RE_OSTY_HP_SCALE = re.compile(
    r"osty'?s?\s*(?:current\s*|max\s*)?hp|奥斯提的(?:当前|最大)?生命",
    re.IGNORECASE,
)
_RE_OSTY_SACRIFICE = re.compile(
    r"(?:kill|sacrifice|destroy|lose|loses).{0,16}osty|osty.{0,16}(?:die|dies|loses|takes)"
    r"|(?:献祭|牺牲|杀死|摧毁).{0,10}奥斯提|奥斯提.{0,10}(?:死亡|失去)",
    re.IGNORECASE,
)
_RE_SOUL_REF = re.compile(r"\bsouls?\b|灵魂", re.IGNORECASE)
_RE_EXHAUST_SYNERGY = re.compile(
    r"exhaust\s*pile|whenever.{0,20}exhaust|消耗堆|每当.{0,12}消耗",
    re.IGNORECASE,
)
_RE_GRAVE_FETCH = re.compile(
    r"(?:from|in)\s*(?:your\s*)?(?:discard|exhaust)\s*pile|return.{0,20}(?:hand|play)"
    r"|(?:弃牌堆|消耗堆).{0,16}(?:手牌|打出|返回)",
    re.IGNORECASE,
)
_RE_LEAVE_TEXT = re.compile(
    r"\b(?:leave|skip|ignore|walk away|continue|proceed|done|exit|cancel|decline|pass|refuse)\b"
    r"|离开|跳过|无视|继续|前进|完成|取消|拒绝|放弃",
    re.IGNORECASE,
)
_RE_RELIC_ENERGY = re.compile(
    r"gain\s*(?:\[e\]|1\s*energy|an?\s*extra\s*energy)|start\s*of\s*each\s*turn.{0,24}energy"
    r"|每回合开始.{0,16}能量|获得\s*1\s*点?能量",
    re.IGNORECASE,
)
_RE_POTION_DEFENSE = re.compile(
    r"block|intangible|heal|regen|weak|dexterity|summon|格挡|无实体|恢复|生命|虚弱|敏捷|召唤",
    re.IGNORECASE,
)
_RE_POTION_OFFENSE = re.compile(
    r"damage|doom|strength|vulnerable|attack|伤害|厄运|末日|力量|易伤|攻击",
    re.IGNORECASE,
)
_RE_POTION_UTILITY = re.compile(
    r"energy|draw|card|power|potion|duplicate|能量|抽|牌|能力|复制",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _NecroCardExtras:
    doom: int = 0
    doubles_doom: bool = False
    triggers_doom_now: bool = False
    summon: int = 0
    mentions_osty: bool = False
    uses_osty_attack: bool = False
    scales_with_osty_hp: bool = False
    sacrifices_osty: bool = False
    creates_soul: bool = False
    is_soul: bool = False
    exhaust_synergy: bool = False
    grave_fetch: bool = False
    is_starter_strike: bool = False
    is_starter_defend: bool = False
    is_bodyguard: bool = False
    is_unleash: bool = False


@dataclass(frozen=True)
class _OstyState:
    alive: bool = False
    hp: int = 0
    max_hp: int = 0
    block: int = 0


@dataclass(frozen=True)
class _DeckProfile:
    size: int
    strikes: int
    defends: int
    curses: int
    attacks: int
    skills: int
    powers: int
    aoe_count: int
    block_count: int
    summon_count: int
    osty_attack_count: int
    doom_count: int
    soul_count: int
    draw_count: int
    energy_count: int
    upgraded_count: int
    avg_cost: float
    doom_affinity: float
    osty_affinity: float
    soul_affinity: float


# ---------------------------------------------------------------------------
# Defensive field helpers
# ---------------------------------------------------------------------------


def _int_field(obj: Any, *keys: str, default: int = 0) -> int:
    if not isinstance(obj, dict):
        return default
    for k in keys:
        val = obj.get(k)
        if isinstance(val, bool):
            continue
        if isinstance(val, (int, float)) and math.isfinite(val):
            return int(val)
        if isinstance(val, str):
            try:
                return int(float(val))
            except ValueError:
                continue
    return default


def _str_field(obj: Any, *keys: str, default: str = "") -> str:
    if not isinstance(obj, dict):
        return default
    for k in keys:
        val = obj.get(k)
        if isinstance(val, str) and val:
            return val
    return default


def _first_match_int(pattern: re.Pattern[str], text: str) -> int:
    best = 0
    for m in pattern.finditer(text):
        for grp in m.groups():
            if grp and grp.isdigit():
                val = int(grp)
                if val > best:
                    best = val
    return best


def _entity_power_amount(entity: dict | None, keywords: tuple[str, ...]) -> int:
    if not isinstance(entity, dict):
        return 0
    powers = entity.get("powers")
    if not isinstance(powers, (list, tuple)):
        return 0
    total = 0
    for p in powers:
        if not isinstance(p, dict):
            continue
        ident = _str_field(p, "id", "powerId", "name", "title").lower()
        if any(kw in ident for kw in keywords):
            amt = _int_field(p, "amount", "stacks", "count", "value", default=1)
            total += amt
    return total


def _enemy_hp(enemy: dict) -> int:
    return max(0, _int_field(enemy, "hp", "currentHp", "current_hp", default=0))


def _enemy_max_hp(enemy: dict) -> int:
    return max(1, _int_field(enemy, "maxHp", "max_hp", "hp", "currentHp", default=1))


def _enemy_block(enemy: dict) -> int:
    return max(0, _int_field(enemy, "block", "shield", default=0))


def _enemy_doom(enemy: dict) -> int:
    return max(0, _entity_power_amount(enemy, ("doom", "厄运", "末日")))


def _get_osty_state(ctx: GameContext) -> _OstyState:
    allies = ctx.allies or ()
    fallback: dict | None = None
    chosen: dict | None = None
    for ally in allies:
        if not isinstance(ally, dict):
            continue
        ident = _str_field(ally, "id", "modelId", "name", "handle").lower()
        if "osty" in ident or "奥斯提" in ident:
            chosen = ally
            break
        if fallback is None:
            fallback = ally
    target = chosen or fallback
    if target is None:
        return _OstyState(alive=False, hp=0, max_hp=0, block=0)
    hp = _enemy_hp(target)
    max_hp = max(hp, _int_field(target, "maxHp", "max_hp", default=hp))
    block = _enemy_block(target)
    dead_flag = bool(target.get("dead") or target.get("isDead"))
    alive = (not dead_flag) and hp > 0
    return _OstyState(alive=alive, hp=hp if alive else 0, max_hp=max_hp, block=block)


def _card_text_blob(card: dict) -> str:
    if not isinstance(card, dict):
        return ""
    parts = [
        _str_field(card, "id", "cardId"),
        _str_field(card, "name", "title"),
        _str_field(card, "renderedDesc", "description", "desc"),
    ]
    return " ".join(p for p in parts if p)


def _parse_necro_extras(card: dict, cf: CardFeatures) -> _NecroCardExtras:
    cid = _str_field(card, "id", "cardId").upper()
    name = _str_field(card, "name", "title")
    desc = _str_field(card, "renderedDesc", "description", "desc")
    blob = f"{cid} {name} {desc}"

    doom = _first_match_int(_RE_DOOM_NUM, desc)
    if doom == 0 and ("doom" in desc.lower() or "厄运" in desc or "末日" in desc):
        if not _RE_DOOM_DOUBLE.search(desc) and not _RE_DOOM_TRIGGER.search(desc):
            doom = 5

    doubles_doom = bool(_RE_DOOM_DOUBLE.search(desc))
    triggers_doom_now = bool(_RE_DOOM_TRIGGER.search(desc))

    summon = _first_match_int(_RE_SUMMON_NUM, desc)
    if summon == 0 and ("summon" in desc.lower() or "召唤" in desc):
        summon = 4

    mentions_osty = bool(_RE_OSTY_REF.search(blob))
    uses_osty_attack = bool(_RE_OSTY_ATTACK.search(desc)) or ("UNLEASH" in cid)
    scales_with_osty_hp = bool(_RE_OSTY_HP_SCALE.search(desc)) or ("UNLEASH" in cid)
    sacrifices_osty = bool(_RE_OSTY_SACRIFICE.search(desc))

    is_soul = (
        cid in {"SOUL", "SOULS"}
        or cid.endswith("_SOUL")
        or name.strip().lower() in {"soul", "灵魂"}
    )
    creates_soul = (not is_soul) and bool(_RE_SOUL_REF.search(desc))
    exhaust_synergy = bool(_RE_EXHAUST_SYNERGY.search(desc))
    grave_fetch = bool(_RE_GRAVE_FETCH.search(desc))

    rarity = (cf.rarity or _str_field(card, "rarity")).lower()
    is_basic = rarity in {"basic", "starter", ""}
    is_starter_strike = ("STRIKE" in cid and ("NECRO" in cid or is_basic)) or (
        is_basic and name.strip().lower() in {"strike", "strike+", "打击", "打击+"}
    )
    is_starter_defend = ("DEFEND" in cid and ("NECRO" in cid or is_basic)) or (
        is_basic and name.strip().lower() in {"defend", "defend+", "防御", "防御+"}
    )
    is_bodyguard = "BODYGUARD" in cid
    is_unleash = "UNLEASH" in cid

    return _NecroCardExtras(
        doom=doom,
        doubles_doom=doubles_doom,
        triggers_doom_now=triggers_doom_now,
        summon=summon,
        mentions_osty=mentions_osty,
        uses_osty_attack=uses_osty_attack,
        scales_with_osty_hp=scales_with_osty_hp,
        sacrifices_osty=sacrifices_osty,
        creates_soul=creates_soul,
        is_soul=is_soul,
        exhaust_synergy=exhaust_synergy,
        grave_fetch=grave_fetch,
        is_starter_strike=is_starter_strike,
        is_starter_defend=is_starter_defend,
        is_bodyguard=is_bodyguard,
        is_unleash=is_unleash,
    )


def _is_boss_fight(ctx: GameContext) -> bool:
    rt = (ctx.room_type or "").lower()
    enc = (ctx.encounter_id or "").lower()
    return "boss" in rt or "boss" in enc


def _is_elite_fight(ctx: GameContext) -> bool:
    rt = (ctx.room_type or "").lower()
    enc = (ctx.encounter_id or "").lower()
    return "elite" in rt or "elite" in enc


def _has_relic(ctx: GameContext, *keywords: str) -> bool:
    for r in ctx.relics or ():
        if not isinstance(r, dict):
            continue
        ident = (
            _str_field(r, "id", "relicId", "name", "title").lower()
            + " "
            + _str_field(r, "renderedDesc", "description").lower()
        )
        if any(kw in ident for kw in keywords):
            return True
    return False


# ---------------------------------------------------------------------------
# Main Necrobinder A0 Bot
# ---------------------------------------------------------------------------


class NecrobinderA0Bot(BaseArenaBot):
    """Deterministic, fast tactical bot specialized for NECROBINDER A0."""

    def __init__(self) -> None:
        super().__init__()
        self._reset_run_state("")

    def _reset_run_state(self, seed: str) -> None:
        self._seed: str = seed or ""
        # Mandatory Anti-Loop Rule 1: track skipped CardReward floors by (act_index, total_floor)
        self._skipped_card_reward_floors: set[tuple[int, int]] = set()
        # Mandatory Anti-Loop Rule 3: track non-advancing shop/event/screen choices
        self._shop_last_state: tuple[Any, ...] | None = None
        self._shop_last_handle: str | None = None
        self._shop_blocked_handles: dict[tuple[int, int], set[str]] = {}
        self._shop_action_counts: dict[tuple[int, int], int] = {}

        self._event_tried_handles: dict[tuple[Any, ...], set[str]] = {}
        self._event_floor_steps: dict[tuple[int, int], int] = {}

        self._generic_last_sig: tuple[Any, ...] | None = None
        self._generic_last_handle: str | None = None
        self._generic_blocked: dict[tuple[Any, ...], set[str]] = {}

        self._combat_turn_key: tuple[int, int, int] | None = None
        self._combat_turn_actions: int = 0
        self._combat_last_state: tuple[Any, ...] | None = None
        self._combat_last_handle: str | None = None
        self._combat_stalled_handles: set[str] = set()

    def on_run_start(self, seed: str) -> None:
        self._reset_run_state(seed)

    # ------------------------------------------------------------------
    # Unified action finalizer: guarantees 3 distinct candidates (or all)
    # ranked descending with chosen action first via choose_action(...)
    # ------------------------------------------------------------------

    def _finalize_action(
        self,
        observation: dict,
        scored_map: dict[int, tuple[dict, float, str]],
        *,
        phase: str,
        thinking: str = "",
        default_summary: str = "执行最优操作",
    ) -> AgentDecision:
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(observation, reason="无合法动作可安全执行")

        decision_seq = _int_field(observation, "decisionSeq", default=0)
        rng = deterministic_rng(self._seed, decision_seq, salt=f"tie_{phase}")

        dedup: dict[int, tuple[dict, float, str, float]] = {}
        for idx, act in enumerate(legal_actions):
            if not isinstance(act, dict):
                continue
            aid = act.get("actionId")
            if not isinstance(aid, int):
                continue
            entry = scored_map.get(aid)
            if entry is not None:
                _, raw_score, summary = entry
                score = (
                    float(raw_score)
                    if isinstance(raw_score, (int, float)) and math.isfinite(raw_score)
                    else -9000.0 - idx * 0.01
                )
            else:
                score = -10000.0 - idx * 0.01
                summary = default_summary
            tie = rng.random() * 1e-5
            prev = dedup.get(aid)
            if prev is None or score > prev[1]:
                dedup[aid] = (act, score, summary or default_summary, tie)

        if not dedup:
            return safe_fallback_decision(observation, reason="合法动作格式异常")

        ranked = sorted(
            dedup.values(),
            key=lambda item: (item[1] + item[3], -int(item[0].get("actionId", 0))),
            reverse=True,
        )
        top_k = ranked[: min(3, len(ranked))]

        # Ensure scores are finite floats and non-increasing in top_k
        scored_pairs: list[tuple[dict, float]] = []
        last_val: float | None = None
        for act, sc, _, _ in top_k:
            clean = round(float(sc), 4)
            if not math.isfinite(clean):
                clean = -9999.0
            if last_val is not None and clean > last_val:
                clean = last_val
            scored_pairs.append((act, clean))
            last_val = clean

        best_act = scored_pairs[0][0]
        best_summary = top_k[0][2] or default_summary
        return choose_action(
            best_act,
            summary=best_summary,
            thinking=thinking,
            scored=scored_pairs,
        )

    # ------------------------------------------------------------------
    # Deck analysis & card valuation (Necrobinder A0)
    # ------------------------------------------------------------------

    def _analyze_deck(self, ctx: GameContext) -> _DeckProfile:
        deck = ctx.master_deck or ()
        size = len(deck)
        strikes = defends = curses = 0
        attacks = skills = powers = 0
        aoe_count = block_count = summon_count = osty_attack_count = 0
        doom_count = soul_count = draw_count = energy_count = upgraded_count = 0
        cost_sum = 0.0
        cost_cnt = 0

        for card in deck:
            if not isinstance(card, dict):
                continue
            cf = parse_card_features(card)
            nx = _parse_necro_extras(card, cf)
            if cf.is_curse_or_status or cf.card_type in {"Curse", "Status"}:
                curses += 1
            if nx.is_starter_strike:
                strikes += 1
            if nx.is_starter_defend:
                defends += 1
            if cf.card_type == "Attack":
                attacks += 1
            elif cf.card_type == "Skill":
                skills += 1
            elif cf.card_type == "Power":
                powers += 1
            if cf.is_aoe and (cf.total_damage > 0 or nx.doom > 0):
                aoe_count += 1
            if cf.block > 0 or nx.summon > 0:
                block_count += 1
            if nx.summon > 0:
                summon_count += 1
            if nx.uses_osty_attack:
                osty_attack_count += 1
            if nx.doom > 0 or nx.doubles_doom or nx.triggers_doom_now:
                doom_count += 1
            if nx.creates_soul or nx.is_soul or nx.exhaust_synergy:
                soul_count += 1
            if cf.draw > 0:
                draw_count += 1
            if cf.energy_gain > 0:
                energy_count += 1
            if cf.upgraded:
                upgraded_count += 1
            if not cf.unplayable and cf.energy_cost >= 0:
                cost_sum += float(cf.energy_cost)
                cost_cnt += 1

        avg_cost = (cost_sum / cost_cnt) if cost_cnt > 0 else 1.0
        # Bound Phylactery ensures Necrobinder always has baseline Osty synergy
        osty_affinity = min(2.0, 0.7 + 0.28 * summon_count + 0.25 * osty_attack_count)
        doom_affinity = min(2.2, 0.35 + 0.42 * doom_count)
        soul_affinity = min(2.0, 0.25 + 0.35 * soul_count)

        return _DeckProfile(
            size=size,
            strikes=strikes,
            defends=defends,
            curses=curses,
            attacks=attacks,
            skills=skills,
            powers=powers,
            aoe_count=aoe_count,
            block_count=block_count,
            summon_count=summon_count,
            osty_attack_count=osty_attack_count,
            doom_count=doom_count,
            soul_count=soul_count,
            draw_count=draw_count,
            energy_count=energy_count,
            upgraded_count=upgraded_count,
            avg_cost=avg_cost,
            doom_affinity=doom_affinity,
            osty_affinity=osty_affinity,
            soul_affinity=soul_affinity,
        )

    def _evaluate_card_for_deck(
        self,
        card: dict,
        ctx: GameContext,
        deck: _DeckProfile,
        *,
        context_mode: str = "reward",
    ) -> float:
        if not isinstance(card, dict) or not card:
            return -20.0
        cf = parse_card_features(card)
        nx = _parse_necro_extras(card, cf)

        if cf.is_curse_or_status or cf.card_type in {"Curse", "Status"}:
            return -120.0
        if cf.unplayable and not cf.exhausts and cf.draw == 0 and cf.energy_gain == 0:
            return -75.0
        if cf.has_affliction:
            return -45.0

        act = max(0, ctx.act_index)
        floor = max(1, ctx.total_floor)
        cost = 2 if cf.is_x_cost else max(0, cf.energy_cost)
        cost_factor = 1.0 if cost <= 1 else (0.78 if cost == 2 else 0.58)

        score = 6.0

        # Frontloaded damage
        if cf.total_damage > 0:
            dmg_eff = cf.total_damage / max(0.75, float(cost))
            early_mult = (
                1.35 if (act == 0 and floor <= 9) else (1.0 if act == 1 else 0.85)
            )
            score += min(28.0, dmg_eff * 1.45 * early_mult)
            if cf.hits >= 2:
                score += 4.5 * min(4, cf.hits - 1)
            if cf.is_aoe:
                aoe_need = (
                    16.0
                    if deck.aoe_count == 0
                    else (9.0 if deck.aoe_count == 1 else 4.0)
                )
                score += aoe_need

        # Block & survivability
        if cf.block > 0:
            blk_eff = cf.block / max(0.75, float(cost))
            need_blk = 1.3 if (act >= 1 or deck.block_count < 6) else 0.95
            score += min(26.0, blk_eff * 1.4 * need_blk)

        # Necrobinder core: Summon & Osty
        if nx.summon > 0:
            summon_eff = nx.summon / max(0.75, float(cost))
            sat = (
                1.0
                if deck.summon_count < 4
                else (0.72 if deck.summon_count < 7 else 0.45)
            )
            score += min(30.0, (10.0 + summon_eff * 2.1) * deck.osty_affinity * sat)
        if nx.uses_osty_attack:
            osty_bonus = 11.0 if deck.summon_count >= 2 else 6.0
            if nx.scales_with_osty_hp:
                osty_bonus += 9.0 * deck.osty_affinity
            score += osty_bonus
        if nx.sacrifices_osty:
            score += 4.0 if deck.summon_count >= 3 else -6.0

        # Necrobinder core: Doom
        if nx.doom > 0:
            doom_eff = nx.doom / max(0.75, float(cost))
            score += min(32.0, (8.0 + doom_eff * 1.6) * deck.doom_affinity)
            if cf.is_aoe:
                score += 13.0
        if nx.doubles_doom:
            score += (
                24.0
                if deck.doom_count >= 2
                else (11.0 if deck.doom_count == 1 else -4.0)
            )
        if nx.triggers_doom_now:
            score += (
                22.0
                if deck.doom_count >= 2
                else (9.0 if deck.doom_count == 1 else -5.0)
            )

        # Souls, draw, energy, exhaust/graveyard economy
        if nx.is_soul or nx.creates_soul:
            score += 13.0 * deck.soul_affinity
        if nx.exhaust_synergy:
            score += 10.0 if (deck.soul_count >= 2 or deck.size >= 16) else 4.0
        if nx.grave_fetch:
            score += 11.0 if deck.size >= 14 else 6.0
        if cf.draw > 0:
            draw_need = 1.25 if deck.size >= 16 else 1.0
            score += min(22.0, cf.draw * 7.5 * draw_need * cost_factor)
        if cf.energy_gain > 0:
            net_e = cf.energy_gain - cost
            score += 14.0 + max(0, net_e) * 7.0
        if cf.star_gain > 0:
            score += 5.0 * cf.star_gain

        # Debuffs & scaling stats
        if cf.apply_vulnerable > 0:
            score += 7.5 + min(4, cf.apply_vulnerable) * 1.5
        if cf.apply_weak > 0:
            score += 8.5 + min(4, cf.apply_weak) * 1.6
        if cf.apply_poison > 0:
            score += 5.0 + cf.apply_poison * 0.9
        if cf.gain_strength > 0:
            score += 10.0 + cf.gain_strength * 3.5
        if cf.gain_dexterity > 0:
            score += 11.0 + cf.gain_dexterity * 3.5
        if cf.gain_focus > 0:
            score += 5.0 + cf.gain_focus * 2.0
        if cf.heal > 0:
            score += min(18.0, cf.heal * 2.2)

        # Card type & keywords
        if cf.card_type == "Power":
            power_need = 1.25 if deck.powers < 4 else 0.85
            score += 12.0 * power_need
        if cf.retains:
            score += 5.0
        if cf.innate and (cf.card_type == "Power" or nx.summon > 0 or cf.draw > 0):
            score += 5.5
        if cf.ethereal and cf.card_type != "Power" and not nx.is_soul:
            score -= 2.5
        if (
            cf.exhausts
            and cf.card_type != "Power"
            and cf.heal == 0
            and cf.energy_gain == 0
            and not nx.is_soul
        ):
            score -= 1.5

        # Rarity & upgrade bonuses
        rarity = (cf.rarity or _str_field(card, "rarity")).lower()
        if rarity == "rare":
            score += 7.5
        elif rarity == "uncommon":
            score += 3.5
        if cf.upgraded:
            score += 9.5
        if cf.has_enchantment:
            score += 6.0

        # High-cost clunkiness guard
        if (
            cost >= 2
            and deck.avg_cost > 1.35
            and deck.energy_count == 0
            and ctx.max_energy <= 3
        ):
            score -= 6.0 * (cost - 1)
        if cost == 0 and not nx.is_starter_strike and not nx.is_starter_defend:
            score += 6.0

        # Starter cards should never be drafted/bought
        if nx.is_starter_strike or nx.is_starter_defend:
            score -= 25.0

        if context_mode == "upgrade":
            if cf.upgraded:
                return -100.0
            if cf.card_type == "Power":
                score += 10.0
            if nx.summon > 0 or nx.doom > 0 or nx.doubles_doom or cf.is_aoe:
                score += 9.0
            if cost >= 2:
                score += 5.0

        return score

    def _removal_priority(self, card: dict, deck: _DeckProfile) -> float:
        """Higher score = stronger candidate to REMOVE / PURGE from master deck."""
        if not isinstance(card, dict) or not card:
            return -50.0
        cf = parse_card_features(card)
        nx = _parse_necro_extras(card, cf)

        if cf.is_curse_or_status or cf.card_type in {"Curse", "Status"}:
            return 140.0
        if cf.has_affliction:
            return 125.0
        if cf.unplayable and not cf.exhausts:
            return 115.0
        if nx.is_starter_strike:
            return (
                92.0
                - (10.0 if cf.upgraded else 0.0)
                + (4.0 if deck.strikes >= 4 else 0.0)
            )
        if nx.is_starter_defend:
            base = 76.0 if deck.block_count >= 7 else 66.0
            return base - (10.0 if cf.upgraded else 0.0)
        if nx.is_bodyguard or nx.is_unleash:
            return 15.0 - (10.0 if cf.upgraded else 0.0)
        if (
            cf.card_type == "Power"
            or nx.summon > 0
            or nx.doom > 0
            or nx.doubles_doom
            or nx.creates_soul
        ):
            return -20.0 - (10.0 if cf.upgraded else 0.0)
        return 30.0 - (12.0 if cf.upgraded else 0.0) - (8.0 if cf.is_aoe else 0.0)

    # ------------------------------------------------------------------
    # Phase Hook: Combat
    # ------------------------------------------------------------------

    def decide_combat(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="战斗无合法动作")

            # Turn progress & stall/loop protection
            turn_key = (ctx.act_index, ctx.total_floor, ctx.turn)
            if self._combat_turn_key != turn_key:
                self._combat_turn_key = turn_key
                self._combat_turn_actions = 0
                self._combat_last_state = None
                self._combat_last_handle = None
                self._combat_stalled_handles.clear()

            osty = _get_osty_state(ctx)
            living = ctx.living_enemies
            hittable = ctx.hittable_enemies or living
            enemy_sig = tuple(
                (
                    _str_field(e, "handle", "id"),
                    _enemy_hp(e),
                    _enemy_block(e),
                    _enemy_doom(e),
                )
                for e in living
            )
            cur_combat_state = (
                ctx.energy,
                ctx.block,
                ctx.hp,
                osty.hp,
                len(ctx.hand),
                len(legal_actions),
                enemy_sig,
            )
            if self._combat_last_state == cur_combat_state and self._combat_last_handle:
                self._combat_stalled_handles.add(self._combat_last_handle)

            player = observation.get("player") or {}
            player_str = _entity_power_amount(player, ("strength", "力量"))
            player_dex = _entity_power_amount(player, ("dexterity", "敏捷"))
            player_weak = _entity_power_amount(player, ("weak", "虚弱")) > 0
            player_frail = _entity_power_amount(player, ("frail", "脆弱")) > 0
            player_intangible = (
                _entity_power_amount(player, ("intangible", "无实体")) > 0
            )

            raw_incoming = total_incoming_damage(living)
            unblocked = (
                0
                if player_intangible and raw_incoming <= len(living)
                else unblocked_damage(player, living)
            )
            if player_intangible and raw_incoming > 0:
                total_hits = sum(
                    max(1, enemy_attack_hits(e))
                    for e in living
                    if enemy_incoming_damage(e) > 0
                )
                unblocked = max(0, total_hits - ctx.block)

            osty_cushion = min(osty.hp, unblocked) if osty.alive else 0
            direct_player_unblocked = max(0, unblocked - osty_cushion)
            player_lethal_risk = direct_player_unblocked >= ctx.hp
            osty_lethal_risk = osty.alive and raw_incoming >= osty.hp

            is_boss = _is_boss_fight(ctx)
            is_elite = _is_elite_fight(ctx)
            total_enemy_eff_hp = sum(effective_hp(e) for e in living)

            # Inspect playable cards in hand for sequencing synergies
            grouped = group_actions(legal_actions)
            play_actions = grouped.get("play_card", [])
            has_playable_summon = False
            has_playable_osty_attack = False
            has_playable_attack_after_1e = False
            hand_non_junk = 0
            hand_junk = 0
            for pa in play_actions:
                c = card_for_action(ctx, pa)
                cf = parse_card_features(c)
                nx = _parse_necro_extras(c, cf)
                if nx.summon > 0 and not cf.unplayable:
                    has_playable_summon = True
                if nx.uses_osty_attack and not cf.unplayable:
                    has_playable_osty_attack = True
                if cf.card_type == "Attack" and cf.energy_cost <= max(
                    0, ctx.energy - 1
                ):
                    has_playable_attack_after_1e = True

            for hc in ctx.hand or ():
                if not isinstance(hc, dict):
                    continue
                hcf = parse_card_features(hc)
                hnx = _parse_necro_extras(hc, hcf)
                if hcf.is_curse_or_status or hcf.unplayable or hnx.is_starter_strike:
                    hand_junk += 1
                else:
                    hand_non_junk += 1

            # Enemy threat table
            enemy_info: dict[str, dict[str, Any]] = {}
            for e in living:
                eh = _str_field(e, "handle", "id")
                ehp = _enemy_hp(e)
                eblk = _enemy_block(e)
                edoom = _enemy_doom(e)
                einc = enemy_incoming_damage(e)
                ehits = max(1, enemy_attack_hits(e)) if einc > 0 else 0
                etags = enemy_intent_tags(e)
                evuln = _entity_power_amount(e, ("vulnerable", "易伤")) > 0
                eweak = _entity_power_amount(e, ("weak", "虚弱")) > 0
                eart = _entity_power_amount(e, ("artifact", "人工制品"))
                eintang = _entity_power_amount(e, ("intangible", "无实体")) > 0
                already_doomed = ehp > 0 and edoom >= ehp
                doom_gap = max(0, ehp - edoom)
                threat = 1.0 + einc * 0.08
                if any(t in ("buff", "summon", "debuff") for t in etags):
                    threat += 0.35
                if ehp <= 22:
                    threat += 0.25
                enemy_info[eh] = {
                    "hp": ehp,
                    "block": eblk,
                    "eff_hp": effective_hp(e),
                    "doom": edoom,
                    "incoming": einc,
                    "hits": ehits,
                    "tags": etags,
                    "vuln": evuln,
                    "weak": eweak,
                    "artifact": eart,
                    "intangible": eintang,
                    "already_doomed": already_doomed,
                    "doom_gap": doom_gap,
                    "threat": threat,
                }

            scored_map: dict[int, tuple[dict, float, str]] = {}
            force_end_turn = self._combat_turn_actions >= 35

            for act in legal_actions:
                aid = act.get("actionId")
                if not isinstance(aid, int):
                    continue
                kind = act.get("kind", "")
                handle = _str_field(act, "handle")

                if kind == "end_turn":
                    end_score = 500.0 if force_end_turn else 0.0
                    end_summary = (
                        "本回合无更优出牌，结束回合"
                        if not force_end_turn
                        else "防止回合内循环，结束回合"
                    )
                    scored_map[aid] = (act, end_score, end_summary)
                    continue

                if handle and handle in self._combat_stalled_handles:
                    scored_map[aid] = (act, -400.0, "跳过无进展动作")
                    continue

                if kind == "play_card":
                    sc, summ = self._score_play_card(
                        ctx=ctx,
                        action=act,
                        osty=osty,
                        living=living,
                        hittable=hittable,
                        enemy_info=enemy_info,
                        player_str=player_str,
                        player_dex=player_dex,
                        player_weak=player_weak,
                        player_frail=player_frail,
                        raw_incoming=raw_incoming,
                        unblocked=unblocked,
                        direct_player_unblocked=direct_player_unblocked,
                        player_lethal_risk=player_lethal_risk,
                        osty_lethal_risk=osty_lethal_risk,
                        is_boss=is_boss,
                        is_elite=is_elite,
                        total_enemy_eff_hp=total_enemy_eff_hp,
                        has_playable_summon=has_playable_summon,
                        has_playable_osty_attack=has_playable_osty_attack,
                        has_playable_attack_after_1e=has_playable_attack_after_1e,
                        hand_junk=hand_junk,
                        hand_non_junk=hand_non_junk,
                    )
                    scored_map[aid] = (act, sc, summ)
                elif kind == "use_potion":
                    sc, summ = self._score_use_potion(
                        ctx=ctx,
                        action=act,
                        osty=osty,
                        living=living,
                        enemy_info=enemy_info,
                        unblocked=unblocked,
                        direct_player_unblocked=direct_player_unblocked,
                        player_lethal_risk=player_lethal_risk,
                        is_boss=is_boss,
                        is_elite=is_elite,
                    )
                    scored_map[aid] = (act, sc, summ)
                elif kind == "drop_potion":
                    scored_map[aid] = (act, -500.0, "战斗中保留药水")
                else:
                    scored_map[aid] = (act, -20.0, f"战斗动作：{kind}")

            decision = self._finalize_action(
                observation,
                scored_map,
                phase="combat",
                default_summary="执行最优战斗策略",
            )
            chosen_aid = decision.action_id
            chosen_act = next(
                (a for a in legal_actions if a.get("actionId") == chosen_aid), None
            )
            if chosen_act is not None:
                if chosen_act.get("kind") == "end_turn":
                    self._combat_last_state = None
                    self._combat_last_handle = None
                else:
                    self._combat_turn_actions += 1
                    self._combat_last_state = cur_combat_state
                    self._combat_last_handle = _str_field(chosen_act, "handle")
            return decision
        except Exception:
            return self._finalize_action(
                observation, {}, phase="combat_err", default_summary="战斗异常兜底"
            )

    def _estimate_attack_damage(
        self,
        base_damage: int,
        hits: int,
        player_str: int,
        player_weak: bool,
        target_info: dict[str, Any],
    ) -> int:
        if base_damage <= 0:
            return 0
        per_hit = max(0.0, float(base_damage + player_str))
        if player_weak:
            per_hit *= 0.75
        if target_info.get("vuln"):
            per_hit *= 1.5
        hit_dmg = int(math.floor(per_hit))
        if target_info.get("intangible"):
            hit_dmg = min(1, hit_dmg)
        return max(0, hit_dmg) * max(1, hits)

    def _score_play_card(
        self,
        *,
        ctx: GameContext,
        action: dict,
        osty: _OstyState,
        living: tuple[dict, ...] | list[dict],
        hittable: tuple[dict, ...] | list[dict],
        enemy_info: dict[str, dict[str, Any]],
        player_str: int,
        player_dex: int,
        player_weak: bool,
        player_frail: bool,
        raw_incoming: int,
        unblocked: int,
        direct_player_unblocked: int,
        player_lethal_risk: bool,
        osty_lethal_risk: bool,
        is_boss: bool,
        is_elite: bool,
        total_enemy_eff_hp: int,
        has_playable_summon: bool,
        has_playable_osty_attack: bool,
        has_playable_attack_after_1e: bool,
        hand_junk: int,
        hand_non_junk: int,
    ) -> tuple[float, str]:
        card = card_for_action(ctx, action)
        target = target_enemy_for_action(ctx, action)
        cf = parse_card_features(card)
        nx = _parse_necro_extras(card, cf)
        cname = _str_field(card, "name", "id", default="卡牌")

        if cf.unplayable:
            return -120.0, f"跳过不可打出的{cname}"
        if cf.is_curse_or_status:
            if cf.exhausts and ctx.energy >= 2 and unblocked == 0 and len(living) > 0:
                return 1.5, f"消耗状态牌{cname}清理牌库"
            return -35.0, f"避免浪费能量打出{cname}"

        eff_cost = ctx.energy if cf.is_x_cost else max(0, cf.energy_cost)
        if cf.is_x_cost and ctx.energy <= 0 and cf.draw == 0 and cf.energy_gain == 0:
            return -25.0, f"当前无能量，暂不打出X费牌{cname}"

        x_mult = max(1, ctx.energy) if cf.is_x_cost else 1
        score = 0.0
        reasons: list[str] = []

        # 1) 0-cost Souls / free draw / net-positive energy
        if nx.is_soul and eff_cost == 0:
            hand_pen = -12.0 if len(ctx.hand) >= 9 else 0.0
            score += 74.0 + hand_pen
            reasons.append("零费灵魂过牌")
        elif cf.energy_gain > eff_cost:
            net_e = cf.energy_gain - eff_cost
            score += 68.0 + 22.0 * net_e
            reasons.append("优先产费")
        elif cf.draw > 0 and eff_cost == 0:
            hand_pen = -10.0 if len(ctx.hand) >= 9 else 0.0
            score += 56.0 + 10.0 * cf.draw + hand_pen
            reasons.append("零费过牌")
        elif cf.draw > 0:
            draw_val = 14.0 * cf.draw if len(ctx.hand) <= 7 else 5.0 * cf.draw
            if ctx.energy - eff_cost >= 1:
                draw_val += 8.0
            score += draw_val
            reasons.append("过牌找关键牌")

        # 2) Summon & Osty management (Bound Phylactery core)
        if nx.summon > 0:
            summon_amt = nx.summon * x_mult
            summon_score = 0.0
            if not osty.alive:
                summon_score += 42.0 + summon_amt * 2.4
                if has_playable_osty_attack:
                    summon_score += 28.0
                    reasons.append("先召唤奥斯提再发动协同攻击")
                else:
                    reasons.append("召唤奥斯提承伤与铺垫")
            else:
                absorbed = (
                    min(summon_amt, max(0, unblocked - osty.hp))
                    if raw_incoming > 0
                    else 0
                )
                summon_score += 12.0 + summon_amt * 1.45 + absorbed * 1.8
                if osty_lethal_risk:
                    summon_score += 16.0
                if has_playable_osty_attack:
                    summon_score += 18.0
                    reasons.append("先强化奥斯提生命再协同进攻")
                else:
                    reasons.append("召唤强化奥斯提")
            score += summon_score

        # 3) Direct Attack Damage + Kill + Doom-Lethal threshold synergy
        affected_enemies: list[dict] = []
        if cf.is_aoe:
            affected_enemies = list(hittable)
        elif target is not None:
            affected_enemies = [target]
        elif len(hittable) == 1:
            affected_enemies = [hittable[0]]

        base_dmg = cf.damage * x_mult if cf.is_x_cost else cf.damage
        hits = max(1, cf.hits)
        if nx.scales_with_osty_hp and osty.alive:
            base_dmg = max(base_dmg, osty.hp)
        if nx.uses_osty_attack and not osty.alive:
            if has_playable_summon:
                score -= 75.0
                reasons.append("等待先召唤奥斯提")
            else:
                base_dmg = int(base_dmg * 0.2)
                score -= 25.0

        if base_dmg > 0 and affected_enemies:
            dmg_score = 0.0
            kills_now = 0
            doom_lethals_now = 0
            wasted_on_doomed = True

            for e in affected_enemies:
                eh = _str_field(e, "handle", "id")
                info = enemy_info.get(eh)
                if info is None:
                    continue
                est_dmg = self._estimate_attack_damage(
                    base_dmg, hits, player_str, player_weak, info
                )
                eff_enemy_hp = info["eff_hp"]
                hp_dmg = max(0, est_dmg - info["block"])
                kills_target = (est_dmg >= eff_enemy_hp) or (
                    not cf.is_aoe and cf.can_kill(e)
                )

                if kills_target:
                    kills_now += 1
                    wasted_on_doomed = False
                    kill_bonus = 92.0 + info["incoming"] * 4.2
                    if info["already_doomed"] and info["incoming"] == 0:
                        kill_bonus = -18.0
                    dmg_score += kill_bonus
                else:
                    if info["already_doomed"]:
                        dmg_score -= 16.0 if not cf.is_aoe else 0.0
                    else:
                        wasted_on_doomed = False
                        if info["doom"] > 0 and hp_dmg >= info["doom_gap"]:
                            doom_lethals_now += 1
                            dmg_score += 56.0 + info["threat"] * 8.0
                        else:
                            blk_chip = min(est_dmg, info["block"])
                            dmg_score += (hp_dmg * 1.95 + blk_chip * 0.75) * info[
                                "threat"
                            ]

            if kills_now >= len(living) and len(living) > 0:
                dmg_score += 240.0
                reasons.append("直接斩杀清场")
            elif kills_now > 0:
                reasons.append(f"击杀{kills_now}名敌人减伤")
            elif doom_lethals_now > 0:
                reasons.append("补伤压血触发厄运斩杀线")
            elif wasted_on_doomed and not cf.is_aoe:
                dmg_score -= 30.0
                reasons.append("目标已在厄运斩杀线内，避免溢出")
            else:
                reasons.append("压低敌方血线")

            score += dmg_score

        # 4) Doom Application & Doom Multipliers
        if (
            nx.doom > 0 or nx.doubles_doom or nx.triggers_doom_now
        ) and affected_enemies:
            doom_score = 0.0
            doom_kills = 0
            all_already_doomed = True

            for e in affected_enemies:
                eh = _str_field(e, "handle", "id")
                info = enemy_info.get(eh)
                if info is None:
                    continue
                if info["already_doomed"]:
                    if not cf.is_aoe:
                        doom_score -= 42.0
                    continue
                all_already_doomed = False

                added_doom = nx.doom * x_mult
                if nx.doubles_doom:
                    added_doom += info["doom"]

                if info["artifact"] > 0 and not nx.triggers_doom_now and added_doom > 0:
                    doom_score += 6.0
                    continue

                if nx.triggers_doom_now and info["doom"] >= info["hp"]:
                    doom_score += 120.0 + info["incoming"] * 4.0
                    doom_kills += 1
                    continue

                new_doom = info["doom"] + added_doom
                if added_doom > 0:
                    if new_doom >= info["hp"]:
                        doom_kills += 1
                        blk_bypass = info["block"] * 0.9
                        doom_score += 82.0 + min(45.0, info["hp"] * 1.15) + blk_bypass
                    else:
                        fight_mult = (
                            1.35 if (is_boss or is_elite or info["hp"] >= 45) else 1.0
                        )
                        blk_bypass = 1.25 if info["block"] >= 8 else 1.0
                        doom_score += added_doom * 1.75 * fight_mult * blk_bypass

            if doom_kills > 0:
                reasons.append("叠加厄运达到斩杀线")
            elif all_already_doomed and not cf.is_aoe:
                reasons.append("目标已处于厄运致死状态")
            elif doom_score > 0:
                reasons.append("叠加厄运推进斩杀")
            score += doom_score

        # 5) Block & Defensive evaluation (accounting for Osty HP cushion)
        if cf.block > 0:
            raw_blk = (cf.block * x_mult) + player_dex
            if player_frail:
                raw_blk = int(math.floor(raw_blk * 0.75))
            eff_blk = max(0, raw_blk)

            if unblocked > 0 and eff_blk > 0:
                hp_saved_direct = min(eff_blk, direct_player_unblocked)
                rem_blk = max(0, eff_blk - hp_saved_direct)
                osty_saved = min(rem_blk, max(0, unblocked - direct_player_unblocked))

                urgency = (
                    2.6 if ctx.hp_ratio > 0.65 else (3.6 if ctx.hp_ratio > 0.4 else 4.8)
                )
                if player_lethal_risk:
                    urgency = 7.5
                blk_score = hp_saved_direct * urgency + osty_saved * (
                    1.55 if osty_lethal_risk else 1.05
                )
                score += blk_score
                reasons.append("格挡减伤保血线")
            elif unblocked == 0:
                if (
                    base_dmg == 0
                    and nx.doom == 0
                    and nx.summon == 0
                    and cf.draw == 0
                    and cf.card_type != "Power"
                ):
                    score -= 8.0

        # 6) Debuffs (Vulnerable / Weak / Poison)
        if cf.apply_vulnerable > 0 and affected_enemies:
            for e in affected_enemies:
                info = enemy_info.get(_str_field(e, "handle", "id"))
                if not info or info["already_doomed"]:
                    continue
                if info["artifact"] > 0:
                    score += 5.0
                elif not info["vuln"]:
                    seq_bonus = 24.0 if has_playable_attack_after_1e else 10.0
                    score += seq_bonus + min(4, cf.apply_vulnerable) * 2.5
                    reasons.append("先挂易伤放大输出")

        if cf.apply_weak > 0 and affected_enemies:
            for e in affected_enemies:
                info = enemy_info.get(_str_field(e, "handle", "id"))
                if not info or info["already_doomed"]:
                    continue
                if info["artifact"] > 0:
                    score += 4.0
                elif not info["weak"] and info["incoming"] > 0:
                    prevented = int(math.ceil(info["incoming"] * 0.25))
                    mult = 3.2 if player_lethal_risk else 2.4
                    score += prevented * mult + 6.0
                    reasons.append("虚弱削减敌方伤害")

        if cf.apply_poison > 0 and affected_enemies:
            for e in affected_enemies:
                info = enemy_info.get(_str_field(e, "handle", "id"))
                if info and not info["already_doomed"]:
                    score += cf.apply_poison * 2.2

        # 7) Powers & Buffs (Strength / Dexterity / Focus / Heal / Souls)
        if cf.card_type == "Power":
            early_turn = 1.35 if ctx.turn <= 2 else (1.05 if ctx.turn <= 4 else 0.7)
            fight_scale = (
                1.45 if (is_boss or is_elite or total_enemy_eff_hp >= 55) else 0.9
            )
            p_score = 34.0 * early_turn * fight_scale
            if player_lethal_risk and cf.block == 0 and nx.summon == 0:
                p_score -= 55.0
            elif total_enemy_eff_hp <= 14 and not is_boss:
                p_score -= 22.0
            score += p_score
            reasons.append("尽早启动能力卡成长")

        if cf.gain_strength > 0:
            score += (18.0 + cf.gain_strength * 7.0) * (1.2 if ctx.turn <= 3 else 0.85)
        if cf.gain_dexterity > 0:
            score += (18.0 + cf.gain_dexterity * 7.0) * (1.2 if ctx.turn <= 3 else 0.85)
        if cf.gain_focus > 0:
            score += 10.0 + cf.gain_focus * 5.0
        if cf.heal > 0:
            missing = max(0, ctx.max_hp - ctx.hp)
            score += min(cf.heal, missing) * (3.2 if ctx.hp_ratio < 0.65 else 1.8)
            reasons.append("回复生命稳住血线")
        if nx.creates_soul:
            score += 14.0 if len(ctx.hand) <= 8 else 6.0
            reasons.append("生成灵魂牌加速过牌")
        if nx.grave_fetch:
            pile_bonus = (
                14.0
                if (len(ctx.discard_pile) >= 3 or len(ctx.exhaust_pile) >= 2)
                else 3.0
            )
            score += pile_bonus

        # 8) Osty sacrifice caution
        if nx.sacrifices_osty:
            if not osty.alive:
                score -= 55.0
            elif direct_player_unblocked + osty.hp >= ctx.hp and unblocked > 0:
                score -= 40.0
            elif osty.hp >= 18 and unblocked >= 14:
                score -= 18.0

        # 9) Selection-triggering cards (e.g., discard/exhaust from hand)
        if cf.triggers_selection:
            if hand_junk > 0:
                score += 4.0
            elif hand_non_junk <= 1 and len(ctx.hand) <= 2:
                score -= 10.0

        # 10) Ethereal urgency & mild energy-efficiency normalization
        if cf.ethereal and score > 0:
            score += 6.0
        if eff_cost > 0 and score > 0:
            score = score / (1.0 + 0.14 * (eff_cost - 1))

        reason_str = reasons[0] if reasons else "提升本回合收益"
        summary = f"打出{cname}（{reason_str}）"
        return score, summary

    def _find_potion_for_action(self, ctx: GameContext, action: dict) -> dict:
        params = action.get("params") or {}
        slot = params.get("slot")
        if slot is None:
            slot = params.get("potionIndex", params.get("index"))
        potions = ctx.potions or ()
        matched: dict = {}
        if isinstance(slot, int):
            for idx, p in enumerate(potions):
                if not isinstance(p, dict):
                    continue
                p_slot = p.get("slot", idx)
                if p_slot == slot or idx == slot:
                    matched = p
                    break
        if not matched:
            pid = _str_field(params, "id", "potionId")
            for p in potions:
                if (
                    isinstance(p, dict)
                    and pid
                    and _str_field(p, "id", "potionId") == pid
                ):
                    matched = p
                    break
        merged = dict(matched)
        merged.update(params)
        return merged

    def _score_use_potion(
        self,
        *,
        ctx: GameContext,
        action: dict,
        osty: _OstyState,
        living: tuple[dict, ...] | list[dict],
        enemy_info: dict[str, dict[str, Any]],
        unblocked: int,
        direct_player_unblocked: int,
        player_lethal_risk: bool,
        is_boss: bool,
        is_elite: bool,
    ) -> tuple[float, str]:
        pot = self._find_potion_for_action(ctx, action)
        pname = _str_field(pot, "name", "title", "id", default="药水")
        desc = _str_field(pot, "renderedDesc", "description", "desc")
        eff = parse_effect_text(desc)
        target = target_enemy_for_action(ctx, action)

        slots_full = not bool(ctx.open_potion_slots)
        is_defense = (
            bool(_RE_POTION_DEFENSE.search(desc)) or eff.block > 0 or eff.heal > 0
        )
        is_offense = bool(_RE_POTION_OFFENSE.search(desc)) or eff.damage > 0
        is_utility = (
            bool(_RE_POTION_UTILITY.search(desc)) or eff.energy_gain > 0 or eff.draw > 0
        )

        score = -35.0
        reason = "保留药水应对精英或Boss"

        if player_lethal_risk:
            if is_defense or eff.block > 0 or eff.heal > 0:
                score = 260.0 + eff.block * 2.0 + eff.heal * 3.0
                reason = "危急保命防止被斩杀"
            elif is_offense and target is not None:
                info = enemy_info.get(_str_field(target, "handle", "id"))
                if info and eff.damage >= info["eff_hp"]:
                    score = 270.0
                    reason = "用药水斩杀关键攻击手保命"
                else:
                    score = 65.0
                    reason = "危急局面使用输出药水"
            elif is_utility:
                score = 95.0
                reason = "危急局面补充资源寻求解法"
            return score, f"使用{pname}（{reason}）"

        if is_boss:
            if ctx.turn <= 2 and (
                is_utility
                or "strength" in desc.lower()
                or "dexterity" in desc.lower()
                or "power" in desc.lower()
                or "力量" in desc
                or "敏捷" in desc
                or "能力" in desc
            ):
                score = 92.0
                reason = "Boss战早期启动增益药水"
            elif direct_player_unblocked >= 14 and is_defense:
                score = 88.0
                reason = "Boss战挡下高额伤害"
            elif is_offense and target is not None:
                info = enemy_info.get(_str_field(target, "handle", "id"))
                if info and not info["already_doomed"]:
                    score = 72.0 if eff.damage >= info["eff_hp"] else 42.0
                    reason = "Boss战补充爆发输出"
        elif is_elite:
            if direct_player_unblocked >= 14 and is_defense:
                score = 80.0
                reason = "精英战减少血量损耗"
            elif ctx.turn <= 2 and (is_utility or slots_full):
                score = 52.0 if slots_full else 38.0
                reason = "精英战抢占前期节奏"
            elif is_offense and target is not None:
                info = enemy_info.get(_str_field(target, "handle", "id"))
                if (
                    info
                    and not info["already_doomed"]
                    and (eff.damage >= info["eff_hp"] and info["incoming"] >= 10)
                ):
                    score = 84.0
                    reason = "精英战斩杀敌人免伤"
        else:
            if direct_player_unblocked >= 16 and is_defense:
                score = 62.0
                reason = "普通战避免重伤"
            elif slots_full and direct_player_unblocked >= 10 and is_defense:
                score = 32.0
                reason = "药水栏已满，消耗药水省血"
            elif slots_full and is_offense and target is not None:
                info = enemy_info.get(_str_field(target, "handle", "id"))
                if (
                    info
                    and not info["already_doomed"]
                    and eff.damage >= info["eff_hp"]
                    and info["incoming"] >= 10
                ):
                    score = 38.0
                    reason = "药水栏已满，斩杀免伤腾出空位"

        if eff.heal > 0 and eff.block == 0 and eff.damage == 0 and ctx.hp_ratio >= 0.85:
            score = min(score, -45.0)
            reason = "血量健康保留回复药水"

        return score, f"使用{pname}（{reason}）"

    # ------------------------------------------------------------------
    # Phase Hook: Card Reward (Anti-Loop Rule 1)
    # ------------------------------------------------------------------

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="选牌界面无合法动作")

            deck = self._analyze_deck(ctx)
            if deck.size <= 14:
                skip_threshold = 14.0
            elif deck.size <= 22:
                skip_threshold = 20.0 + (deck.size - 14) * 1.4
            else:
                skip_threshold = 31.0 + (deck.size - 22) * 2.0

            scored_map: dict[int, tuple[dict, float, str]] = {}
            for act in legal_actions:
                aid = act.get("actionId")
                if not isinstance(aid, int):
                    continue
                kind = act.get("kind", "")
                if kind == "card_take":
                    card = card_for_action(ctx, act)
                    cname = _str_field(card, "name", "id", default="卡牌")
                    val = self._evaluate_card_for_deck(
                        card, ctx, deck, context_mode="reward"
                    )
                    scored_map[aid] = (act, val, f"拿取{cname}补强亡灵牌组")
                elif kind == "card_alternative":
                    alt_kind = classify_card_alternative(act)
                    params = act.get("params") or {}
                    text = " ".join(
                        filter(
                            None,
                            [
                                _str_field(
                                    params,
                                    "title",
                                    "name",
                                    "label",
                                    "renderedDesc",
                                    "description",
                                ),
                                _str_field(act, "handle"),
                            ],
                        )
                    )
                    if alt_kind == "skip" or _RE_LEAVE_TEXT.search(text):
                        scored_map[aid] = (act, skip_threshold, "跳过选牌控制牌组厚度")
                    else:
                        eff = parse_effect_text(text)
                        alt_score = skip_threshold + 4.0
                        if (
                            eff.max_hp_gain > 0
                            or "max hp" in text.lower()
                            or "最大生命" in text
                        ):
                            alt_score = skip_threshold + 11.0 + eff.max_hp_gain * 2.0
                        elif eff.gold_gain > 0:
                            alt_score = skip_threshold + eff.gold_gain * 0.25
                        elif eff.heal > 0:
                            alt_score = (
                                skip_threshold
                                + min(eff.heal, max(0, ctx.max_hp - ctx.hp)) * 1.8
                            )
                        scored_map[aid] = (
                            act,
                            alt_score,
                            f"选择选牌替代项（{alt_kind}）",
                        )
                else:
                    scored_map[aid] = (act, -50.0, f"其他选牌动作：{kind}")

            decision = self._finalize_action(
                observation,
                scored_map,
                phase="card_reward",
                default_summary="完成战后选牌决策",
            )

            chosen = next(
                (a for a in legal_actions if a.get("actionId") == decision.action_id),
                None,
            )
            if chosen is not None and chosen.get("kind") == "card_alternative":
                alt_kind = classify_card_alternative(chosen)
                params = chosen.get("params") or {}
                txt = (
                    _str_field(params, "title", "name", "label")
                    + " "
                    + _str_field(chosen, "handle")
                )
                if alt_kind == "skip" or _RE_LEAVE_TEXT.search(txt):
                    self._skipped_card_reward_floors.add(
                        (ctx.act_index, ctx.total_floor)
                    )

            return decision
        except Exception:
            return self._finalize_action(
                observation, {}, phase="card_reward_err", default_summary="选牌异常兜底"
            )

    # ------------------------------------------------------------------
    # Phase Hook: Reward Screen (Anti-Loop Rule 1 + open_potion_slots)
    # ------------------------------------------------------------------

    def decide_reward(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="奖励界面无合法动作")

            floor_key = (ctx.act_index, ctx.total_floor)
            card_already_skipped = floor_key in self._skipped_card_reward_floors
            has_potion_slot = bool(ctx.open_potion_slots)

            sig = (
                "reward",
                ctx.act_index,
                ctx.total_floor,
                ctx.gold,
                len(ctx.relics),
                len(ctx.open_potion_slots),
                len(legal_actions),
            )
            if self._generic_last_sig == sig and self._generic_last_handle:
                self._generic_blocked.setdefault(sig, set()).add(
                    self._generic_last_handle
                )
            blocked = self._generic_blocked.get(sig, set())

            scored_map: dict[int, tuple[dict, float, str]] = {}
            for act in legal_actions:
                aid = act.get("actionId")
                if not isinstance(aid, int):
                    continue
                kind = act.get("kind", "")
                handle = _str_field(act, "handle")
                params = act.get("params") or {}
                r_cls = classify_reward_action(act)
                r_type = _str_field(params, "type", "rewardType", "name").lower()

                if kind == "reward_skip" or r_cls == "skip":
                    scored_map[aid] = (act, 0.0, "奖励领取完毕，继续前进")
                    continue

                if handle and handle in blocked:
                    scored_map[aid] = (act, -450.0, "跳过无进展奖励项")
                    continue

                if r_cls == "relic" or "relic" in r_type:
                    scored_map[aid] = (act, 105.0, "优先领取遗物奖励")
                elif (
                    r_cls == "gold"
                    or "gold" in r_type
                    or _int_field(params, "gold", "amount") > 0
                ):
                    scored_map[aid] = (act, 98.0, "领取金币奖励")
                elif r_cls == "potion" or "potion" in r_type:
                    if has_potion_slot:
                        scored_map[aid] = (act, 86.0, "药水栏有空位，领取药水")
                    else:
                        scored_map[aid] = (act, -60.0, "药水栏已满，跳过药水奖励")
                elif r_cls in {"card", "card_reward"} or "card" in r_type:
                    if card_already_skipped:
                        scored_map[aid] = (act, -180.0, "本层已跳过选牌，避免重复打开")
                    else:
                        scored_map[aid] = (act, 74.0, "打开卡牌奖励挑选强化卡牌")
                else:
                    scored_map[aid] = (act, 45.0, f"领取其他奖励（{r_cls}）")

            decision = self._finalize_action(
                observation,
                scored_map,
                phase="reward",
                default_summary="处理战利品奖励",
            )
            chosen = next(
                (a for a in legal_actions if a.get("actionId") == decision.action_id),
                None,
            )
            if chosen is not None and chosen.get("kind") != "reward_skip":
                self._generic_last_sig = sig
                self._generic_last_handle = _str_field(chosen, "handle")
            else:
                self._generic_last_sig = None
                self._generic_last_handle = None
            return decision
        except Exception:
            return self._finalize_action(
                observation, {}, phase="reward_err", default_summary="奖励异常兜底"
            )

    # ------------------------------------------------------------------
    # Phase Hook: Map Navigation
    # ------------------------------------------------------------------

    def decide_map(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="地图无合法路径")

            deck = self._analyze_deck(ctx)
            hp_ratio = ctx.hp_ratio
            act = max(0, ctx.act_index)

            ready_for_elites = hp_ratio >= 0.66 and (
                (act == 0 and (deck.attacks + deck.doom_count + deck.summon_count >= 5))
                or (
                    act == 1
                    and (deck.aoe_count >= 1 or deck.block_count >= 7)
                    and (deck.doom_count + deck.summon_count >= 3)
                )
                or (act >= 2 and hp_ratio >= 0.72 and deck.upgraded_count >= 3)
            )

            elite_w = 24.0 if ready_for_elites else (6.0 if hp_ratio >= 0.58 else -18.0)
            if act == 1 and deck.aoe_count == 0:
                elite_w -= 8.0

            rest_w = 42.0 if hp_ratio < 0.52 else (26.0 if hp_ratio < 0.68 else 19.0)
            shop_w = (
                32.0
                if ctx.gold >= 260
                else (22.0 if ctx.gold >= 165 else (8.0 if ctx.gold >= 95 else -4.0))
            )
            if deck.curses > 0 and ctx.gold >= 75:
                shop_w += 18.0
            monster_w = (
                13.0
                if (act == 0 and ctx.total_floor <= 6)
                else (6.0 if hp_ratio >= 0.65 else 2.0)
            )
            unknown_w = 14.0 if hp_ratio >= 0.55 else 11.0

            weights = {
                "Monster": monster_w,
                "Elite": elite_w,
                "RestSite": rest_w,
                "Shop": shop_w,
                "Treasure": 26.0,
                "Unknown": unknown_w,
                "Boss": 12.0,
                "SecondBoss": 12.0,
            }

            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None

            scored_map: dict[int, tuple[dict, float, str]] = {}
            for act_item in legal_actions:
                aid = act_item.get("actionId")
                if not isinstance(aid, int):
                    continue
                params = act_item.get("params") or {}
                col = _int_field(params, "col", "x", default=-1)
                row = _int_field(params, "row", "y", default=-1)
                ntype = _str_field(params, "type", "nodeType", default="Unknown")

                base_w = weights.get(ntype, 8.0)
                score = base_w

                if ntype == "Elite" and hp_ratio < 0.52:
                    score -= 36.0
                if ntype == "Shop" and ctx.gold < 75:
                    score -= 10.0

                if graph is not None and col >= 0 and row >= 0:
                    try:
                        future = graph.best_path_score(col, row, weights)
                        score += 0.68 * future

                        if hp_ratio < 0.52:
                            dist_rest = graph.distance_to_next(col, row, "RestSite")
                            if dist_rest is not None:
                                score += max(0.0, 22.0 - dist_rest * 6.0)
                            else:
                                score -= 12.0
                        if ctx.gold >= 200 or (deck.curses > 0 and ctx.gold >= 75):
                            dist_shop = graph.distance_to_next(col, row, "Shop")
                            if dist_shop is not None and dist_shop <= 3:
                                score += 12.0 - dist_shop * 2.5

                        counts = graph.reachable_type_counts(col, row)
                        elites_ahead = counts.get("Elite", 0)
                        rests_ahead = counts.get("RestSite", 0)
                        if ready_for_elites and elites_ahead >= 1 and rests_ahead >= 1:
                            score += 8.0
                    except Exception:
                        pass

                label_map = {
                    "Elite": "精英",
                    "RestSite": "营火",
                    "Shop": "商店",
                    "Treasure": "宝箱",
                    "Unknown": "未知事件",
                    "Monster": "普通战斗",
                    "Boss": "Boss",
                    "SecondBoss": "第二Boss",
                }
                cn = label_map.get(ntype, ntype)
                scored_map[aid] = (
                    act_item,
                    score,
                    f"规划路线前往{cn}（({col},{row})）",
                )

            return self._finalize_action(
                observation,
                scored_map,
                phase="map",
                default_summary="选择最优地图路径",
            )
        except Exception:
            return self._finalize_action(
                observation, {}, phase="map_err", default_summary="地图异常兜底"
            )

    # ------------------------------------------------------------------
    # Phase Hook: Shop (Anti-Loop Rule 3 + open_potion_slots)
    # ------------------------------------------------------------------

    def decide_shop(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="商店无合法动作")

            floor_key = (ctx.act_index, ctx.total_floor)
            shop_state = (
                ctx.act_index,
                ctx.total_floor,
                ctx.gold,
                len(ctx.master_deck),
                len(ctx.relics),
                len(ctx.open_potion_slots),
                len(legal_actions),
            )
            if self._shop_last_state == shop_state and self._shop_last_handle:
                self._shop_blocked_handles.setdefault(floor_key, set()).add(
                    self._shop_last_handle
                )

            blocked = self._shop_blocked_handles.get(floor_key, set())
            shop_buys_done = self._shop_action_counts.get(floor_key, 0)
            force_leave = shop_buys_done >= 8

            deck = self._analyze_deck(ctx)
            has_potion_slot = bool(ctx.open_potion_slots)

            scored_map: dict[int, tuple[dict, float, str]] = {}
            for act in legal_actions:
                aid = act.get("actionId")
                if not isinstance(aid, int):
                    continue
                handle = _str_field(act, "handle")
                s_cls = classify_shop_action(act)
                params = act.get("params") or {}

                if s_cls == "leave" or act.get("kind") == "shop_leave":
                    leave_sc = 500.0 if force_leave else 0.0
                    scored_map[aid] = (act, leave_sc, "商店采购完成，离开商店")
                    continue

                if force_leave or (handle and handle in blocked):
                    scored_map[aid] = (act, -350.0, "跳过不可重复或无进展商品")
                    continue

                cost = max(0, _int_field(params, "cost", "price", default=0))
                if cost > ctx.gold:
                    scored_map[aid] = (act, -250.0, "金币不足跳过该商品")
                    continue

                entry_type = _str_field(
                    params, "entryType", "itemType", default=s_cls
                ).lower()
                title = _str_field(params, "name", "title", "id", default="商品")
                desc = _str_field(params, "renderedDesc", "description", "desc")

                if (
                    entry_type == "card_removal"
                    or s_cls == "card_removal"
                    or "remov" in entry_type
                ):
                    if deck.curses > 0:
                        rem_val = 78.0 - cost * 0.12
                        scored_map[aid] = (act, rem_val, "商店删牌清除诅咒")
                    elif deck.strikes > 1 and cost <= 135:
                        rem_val = 48.0 - cost * 0.16
                        scored_map[aid] = (act, rem_val, "商店删牌精简基础打击")
                    elif deck.defends > 2 and cost <= 105:
                        rem_val = 30.0 - cost * 0.16
                        scored_map[aid] = (act, rem_val, "商店删牌压缩基础防御")
                    else:
                        scored_map[aid] = (act, -12.0, "删牌性价比偏低，保留金币")

                elif entry_type == "relic" or s_cls == "relic":
                    eff = parse_effect_text(desc)
                    r_val = 34.0
                    if _RE_RELIC_ENERGY.search(desc):
                        r_val += 35.0
                    if _RE_OSTY_REF.search(desc) or _RE_SUMMON_NUM.search(desc):
                        r_val += 24.0
                    if "doom" in desc.lower() or "厄运" in desc or "末日" in desc:
                        r_val += 22.0
                    r_val += (
                        eff.draw * 12.0
                        + eff.heal * 2.0
                        + eff.max_hp_gain * 3.0
                        + eff.block * 2.5
                    )
                    net = r_val - cost * 0.15
                    scored_map[aid] = (act, net, f"购买遗物{title}增强持续战力")

                elif entry_type == "card" or s_cls == "card":
                    card = card_for_action(ctx, act)
                    cname = _str_field(card, "name", "id", default=title)
                    card_val = self._evaluate_card_for_deck(
                        card, ctx, deck, context_mode="shop"
                    )
                    net = (card_val - 18.0) - cost * 0.21
                    scored_map[aid] = (act, net, f"购买核心卡牌{cname}")

                elif entry_type == "potion" or s_cls == "potion":
                    if not has_potion_slot:
                        scored_map[aid] = (act, -150.0, "药水栏已满跳过购买药水")
                    else:
                        p_val = (
                            22.0
                            if (ctx.hp_ratio < 0.65 or ctx.act_index >= 1)
                            else 13.0
                        )
                        if _RE_POTION_DEFENSE.search(desc) or _RE_POTION_OFFENSE.search(
                            desc
                        ):
                            p_val += 7.0
                        net = p_val - cost * 0.22
                        scored_map[aid] = (act, net, f"购买药水{title}备战高压战斗")
                else:
                    eff = parse_effect_text(desc)
                    o_val = (
                        14.0
                        + eff.obtain_relic * 25.0
                        + eff.remove_card * 25.0
                        + eff.upgrade_card * 20.0
                    )
                    scored_map[aid] = (act, o_val - cost * 0.18, f"购买商店项目{title}")

            decision = self._finalize_action(
                observation,
                scored_map,
                phase="shop",
                default_summary="执行商店最优采购",
            )

            chosen = next(
                (a for a in legal_actions if a.get("actionId") == decision.action_id),
                None,
            )
            if (
                chosen is not None
                and classify_shop_action(chosen) != "leave"
                and chosen.get("kind") != "shop_leave"
            ):
                self._shop_last_state = shop_state
                self._shop_last_handle = _str_field(chosen, "handle")
                self._shop_action_counts[floor_key] = shop_buys_done + 1
            else:
                self._shop_last_state = None
                self._shop_last_handle = None
            return decision
        except Exception:
            return self._finalize_action(
                observation, {}, phase="shop_err", default_summary="商店异常兜底"
            )

    # ------------------------------------------------------------------
    # Phase Hook: Rest Site
    # ------------------------------------------------------------------

    def decide_rest(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="营火无合法动作")

            deck = self._analyze_deck(ctx)
            hp_ratio = ctx.hp_ratio
            has_good_upgrade = any(
                isinstance(c, dict)
                and not parse_card_features(c).upgraded
                and self._evaluate_card_for_deck(c, ctx, deck, context_mode="upgrade")
                >= 22.0
                for c in (ctx.master_deck or ())
            )
            near_boss = (ctx.total_floor % 17) >= 13

            sig = ("rest", ctx.act_index, ctx.total_floor, ctx.hp, len(legal_actions))
            if self._generic_last_sig == sig and self._generic_last_handle:
                self._generic_blocked.setdefault(sig, set()).add(
                    self._generic_last_handle
                )
            blocked = self._generic_blocked.get(sig, set())

            scored_map: dict[int, tuple[dict, float, str]] = {}
            for act in legal_actions:
                aid = act.get("actionId")
                if not isinstance(aid, int):
                    continue
                handle = _str_field(act, "handle")
                if handle and handle in blocked:
                    scored_map[aid] = (act, -300.0, "跳过无进展营火选项")
                    continue

                r_cls = classify_rest_action(act)
                params = act.get("params") or {}
                text = " ".join(
                    filter(
                        None,
                        [
                            _str_field(
                                params,
                                "id",
                                "name",
                                "title",
                                "renderedDesc",
                                "description",
                            ),
                            handle,
                        ],
                    )
                ).lower()

                if (
                    r_cls in {"rest", "heal"}
                    or "heal" in text
                    or "rest" in text
                    or "休息" in text
                    or "回复" in text
                ):
                    if hp_ratio < 0.45:
                        sc = 95.0
                    elif hp_ratio < 0.58:
                        sc = 72.0
                    elif hp_ratio < 0.68 and near_boss:
                        sc = 64.0
                    elif hp_ratio < 0.78:
                        sc = 30.0
                    else:
                        sc = 6.0
                    scored_map[aid] = (act, sc, "营火休息回复生命保障续航")
                elif (
                    r_cls in {"smith", "upgrade"}
                    or "smith" in text
                    or "upgrade" in text
                    or "锻造" in text
                    or "升级" in text
                ):
                    sc = 60.0 if has_good_upgrade else 38.0
                    if hp_ratio >= 0.62:
                        sc += 12.0
                    scored_map[aid] = (act, sc, "营火锻造升级核心卡牌")
                elif (
                    r_cls == "toke"
                    or "toke" in text
                    or "remove" in text
                    or "移除" in text
                ):
                    sc = 64.0 if (deck.curses > 0 or deck.strikes >= 3) else 34.0
                    scored_map[aid] = (act, sc, "营火删牌优化牌组结构")
                elif r_cls == "dig" or "dig" in text or "挖掘" in text:
                    sc = 56.0 if hp_ratio >= 0.62 else 28.0
                    scored_map[aid] = (act, sc, "营火挖掘获取遗物")
                elif r_cls == "lift" or "lift" in text or "举重" in text:
                    sc = 58.0 if hp_ratio >= 0.60 else 28.0
                    scored_map[aid] = (act, sc, "营火举重永久增加力量")
                elif r_cls == "recall" or "recall" in text or "回忆" in text:
                    sc = 22.0 if ctx.act_index >= 2 and hp_ratio >= 0.72 else 10.0
                    scored_map[aid] = (act, sc, "营火回忆获取钥匙")
                else:
                    eff = parse_effect_text(text)
                    sc = (
                        25.0
                        + eff.obtain_relic * 30.0
                        + eff.upgrade_card * 25.0
                        + eff.heal * 1.5
                    )
                    scored_map[aid] = (act, sc, f"执行营火动作（{r_cls}）")

            decision = self._finalize_action(
                observation,
                scored_map,
                phase="rest",
                default_summary="执行营火策略",
            )
            chosen = next(
                (a for a in legal_actions if a.get("actionId") == decision.action_id),
                None,
            )
            if chosen is not None:
                self._generic_last_sig = sig
                self._generic_last_handle = _str_field(chosen, "handle")
            return decision
        except Exception:
            return self._finalize_action(
                observation, {}, phase="rest_err", default_summary="营火异常兜底"
            )

    # ------------------------------------------------------------------
    # Phase Hook: Event (Anti-Loop Rule 3)
    # ------------------------------------------------------------------

    def decide_event(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="事件无合法选项")

            event_data = ctx.event_data or {}
            ev_id = _str_field(event_data, "id", "eventId")
            ev_title = _str_field(event_data, "title", "name")
            ev_desc = _str_field(event_data, "description", "renderedDesc")[:120]
            ev_finished = bool(
                event_data.get("finished") or event_data.get("isFinished")
            )
            handles_tuple = tuple(_str_field(a, "handle") for a in legal_actions)

            event_sig = (
                ctx.act_index,
                ctx.total_floor,
                ev_id,
                ev_title,
                ev_desc,
                ev_finished,
                handles_tuple,
            )
            tried = self._event_tried_handles.get(event_sig, set())
            floor_key = (ctx.act_index, ctx.total_floor)
            steps_here = self._event_floor_steps.get(floor_key, 0)

            deck = self._analyze_deck(ctx)
            has_potion_slot = bool(ctx.open_potion_slots)

            scored_map: dict[int, tuple[dict, float, str]] = {}
            for act in legal_actions:
                aid = act.get("actionId")
                if not isinstance(aid, int):
                    continue
                handle = _str_field(act, "handle")
                params = act.get("params") or {}
                title = _str_field(params, "title", "name", "label", default="选项")
                desc = _str_field(params, "renderedDesc", "description", "desc")
                full_text = f"{title} {desc}".strip()
                eff: EffectFeatures = parse_effect_text(full_text)

                is_leave = bool(_RE_LEAVE_TEXT.search(full_text)) or act.get(
                    "kind"
                ) in {
                    "act_proceed",
                    "reward_skip",
                    "shop_leave",
                }

                if handle and handle in tried:
                    scored_map[aid] = (act, -450.0, f"跳过未推进事件的重复选项{title}")
                    continue

                if ev_finished and is_leave:
                    scored_map[aid] = (act, 120.0, f"事件已完成，选择{title}离开")
                    continue

                score = 4.0 if is_leave else 2.0
                if steps_here >= 10 and is_leave:
                    score += 180.0

                if eff.obtain_relic:
                    score += 46.0
                if eff.remove_card:
                    score += (
                        48.0
                        if deck.curses > 0
                        else (34.0 if deck.strikes >= 2 else 18.0)
                    )
                if eff.upgrade_card:
                    score += 32.0
                if eff.transform_card:
                    score += 24.0 if (deck.curses > 0 or deck.strikes >= 2) else 10.0
                if eff.max_hp_gain > 0:
                    score += eff.max_hp_gain * 3.4
                if eff.heal > 0:
                    missing = max(0, ctx.max_hp - ctx.hp)
                    score += min(eff.heal, missing) * (
                        2.6 if ctx.hp_ratio < 0.6 else 1.1
                    )
                if eff.gold_gain > 0:
                    score += eff.gold_gain * 0.22
                if eff.obtain_potion:
                    score += 18.0 if has_potion_slot else 1.0
                if eff.obtain_card:
                    score += 9.0 if deck.size <= 18 else 3.0

                if eff.hp_loss > 0:
                    if eff.hp_loss >= ctx.hp:
                        score -= 600.0
                    else:
                        hp_mult = (
                            3.4
                            if ctx.hp_ratio < 0.52
                            else (2.0 if ctx.hp_ratio < 0.72 else 1.25)
                        )
                        score -= eff.hp_loss * hp_mult
                if eff.max_hp_loss > 0:
                    score -= eff.max_hp_loss * 4.2
                if eff.gold_loss > 0:
                    if eff.gold_loss > ctx.gold:
                        score -= 150.0
                    else:
                        score -= eff.gold_loss * 0.18
                if eff.curse_risk:
                    score -= 44.0

                scored_map[aid] = (act, score, f"事件选择：{title}")

            decision = self._finalize_action(
                observation,
                scored_map,
                phase="event",
                default_summary="完成事件抉择",
            )
            chosen = next(
                (a for a in legal_actions if a.get("actionId") == decision.action_id),
                None,
            )
            if chosen is not None:
                ch = _str_field(chosen, "handle")
                if ch:
                    self._event_tried_handles.setdefault(event_sig, set()).add(ch)
                self._event_floor_steps[floor_key] = steps_here + 1
            return decision
        except Exception:
            return self._finalize_action(
                observation, {}, phase="event_err", default_summary="事件异常兜底"
            )

    # ------------------------------------------------------------------
    # Phase Hook: Treasure / Act / Other
    # ------------------------------------------------------------------

    def decide_treasure(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="宝箱房无合法动作")

            sig = (
                "treasure",
                ctx.act_index,
                ctx.total_floor,
                len(ctx.relics),
                len(legal_actions),
            )
            if self._generic_last_sig == sig and self._generic_last_handle:
                self._generic_blocked.setdefault(sig, set()).add(
                    self._generic_last_handle
                )
            blocked = self._generic_blocked.get(sig, set())

            scored_map: dict[int, tuple[dict, float, str]] = {}
            for act in legal_actions:
                aid = act.get("actionId")
                if not isinstance(aid, int):
                    continue
                kind = act.get("kind", "")
                handle = _str_field(act, "handle")
                if handle and handle in blocked:
                    scored_map[aid] = (act, -300.0, "跳过无进展宝箱动作")
                elif kind == "treasure_open":
                    scored_map[aid] = (act, 100.0, "开启宝箱获取遗物")
                elif kind == "reward_take":
                    scored_map[aid] = (act, 85.0, "领取宝箱奖励")
                elif kind in {"act_proceed", "reward_skip"}:
                    scored_map[aid] = (act, 10.0, "离开宝箱房间")
                else:
                    scored_map[aid] = (act, 20.0, f"执行宝箱房动作：{kind}")

            decision = self._finalize_action(
                observation,
                scored_map,
                phase="treasure",
                default_summary="处理宝箱房间",
            )
            chosen = next(
                (a for a in legal_actions if a.get("actionId") == decision.action_id),
                None,
            )
            if chosen is not None:
                self._generic_last_sig = sig
                self._generic_last_handle = _str_field(chosen, "handle")
            return decision
        except Exception:
            return self._finalize_action(
                observation, {}, phase="treasure_err", default_summary="宝箱异常兜底"
            )

    def decide_act(self, observation: dict) -> AgentDecision:
        try:
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="幕间无合法动作")

            scored_map: dict[int, tuple[dict, float, str]] = {}
            for act in legal_actions:
                aid = act.get("actionId")
                if not isinstance(aid, int):
                    continue
                kind = act.get("kind", "")
                params = act.get("params") or {}
                title = _str_field(params, "name", "title", "id", default=kind)
                desc = _str_field(params, "renderedDesc", "description", "desc")
                if kind == "act_proceed":
                    scored_map[aid] = (act, 100.0, "推进进入下一幕")
                else:
                    eff = parse_effect_text(desc)
                    sc = (
                        50.0
                        + eff.obtain_relic * 25.0
                        + eff.energy_gain * 20.0
                        + eff.draw * 12.0
                        + eff.max_hp_gain * 2.5
                    )
                    if _RE_RELIC_ENERGY.search(desc):
                        sc += 35.0
                    if _RE_OSTY_REF.search(desc) or _RE_SUMMON_NUM.search(desc):
                        sc += 20.0
                    scored_map[aid] = (act, sc, f"幕间选择：{title}")

            return self._finalize_action(
                observation,
                scored_map,
                phase="act",
                default_summary="推进幕间流程",
            )
        except Exception:
            return self._finalize_action(
                observation, {}, phase="act_err", default_summary="幕间异常兜底"
            )

    def decide_other(self, observation: dict) -> AgentDecision:
        try:
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="其他阶段无合法动作")

            kinds = {a.get("kind") for a in legal_actions if isinstance(a, dict)}
            if "play_card" in kinds or "end_turn" in kinds:
                return self.decide_combat(observation)
            if "map_go" in kinds:
                return self.decide_map(observation)
            if "shop_buy" in kinds or "shop_leave" in kinds:
                return self.decide_shop(observation)
            if "card_take" in kinds:
                return self.decide_card_reward(observation)
            if "reward_take" in kinds or "reward_skip" in kinds:
                return self.decide_reward(observation)
            if "rest_choose" in kinds:
                return self.decide_rest(observation)
            if "event_choose" in kinds:
                return self.decide_event(observation)
            if "treasure_open" in kinds:
                return self.decide_treasure(observation)
            if "act_proceed" in kinds:
                return self.decide_act(observation)

            scored_map: dict[int, tuple[dict, float, str]] = {}
            for idx, act in enumerate(legal_actions):
                aid = act.get("actionId")
                if isinstance(aid, int):
                    scored_map[aid] = (
                        act,
                        10.0 - idx * 0.1,
                        f"执行常规动作：{act.get('kind', 'other')}",
                    )
            return self._finalize_action(
                observation,
                scored_map,
                phase="other",
                default_summary="执行默认合法动作",
            )
        except Exception:
            return self._finalize_action(
                observation, {}, phase="other_err", default_summary="其他阶段异常兜底"
            )

    # ------------------------------------------------------------------
    # Phase Hook: Selection Screens (all 5 screen families)
    # ------------------------------------------------------------------

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            candidates = scope.get("candidates") or []
            if not candidates:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=bool(scope.get("cancelable")),
                    prefer_min=True,
                    summary="无可选候选，按规则完成选择",
                )

            screen = _str_field(scope, "screen")
            prompt = _str_field(scope, "prompt").lower()
            intent = (classify_selection_intent(scope) or "").lower()
            min_sel = max(0, _int_field(scope, "min", default=1))
            max_sel = max(min_sel, _int_field(scope, "max", default=1))
            cancelable = bool(scope.get("cancelable"))
            allow_empty = bool(scope.get("allowEmpty"))

            deck = self._analyze_deck(ctx)
            in_combat = bool(ctx.in_combat) or screen in {
                "NPlayerHand",
                "NCombatPileCardSelectScreen",
            }

            is_remove_like = intent in {"remove", "purge", "delete"} or any(
                k in prompt for k in ("remove", "purge", "移除", "删除")
            )
            is_transform = intent == "transform" or any(
                k in prompt for k in ("transform", "变化", "转化")
            )
            is_discard_or_exhaust = intent in {
                "discard",
                "exhaust",
                "burn",
                "scry",
            } or any(
                k in prompt for k in ("discard", "exhaust", "弃置", "丢弃", "消耗")
            )
            is_upgrade = intent in {"upgrade", "smith"} or any(
                k in prompt for k in ("upgrade", "smith", "升级", "锻造")
            )
            is_duplicate_or_bottle = intent in {
                "duplicate",
                "copy",
                "bottle",
                "enchant",
            } or any(
                k in prompt
                for k in (
                    "duplicate",
                    "copy",
                    "bottle",
                    "enchant",
                    "复制",
                    "装瓶",
                    "附魔",
                )
            )
            is_retain = intent == "retain" or any(
                k in prompt for k in ("retain", "保留")
            )
            is_bundle = screen == "NChooseABundleSelectionScreen"

            osty = _get_osty_state(ctx) if in_combat else _OstyState()
            unblocked = (
                unblocked_damage(observation.get("player") or {}, ctx.living_enemies)
                if in_combat
                else 0
            )

            scored_candidates: list[tuple[int, float]] = []
            for cand in candidates:
                if not isinstance(cand, dict):
                    continue
                c_idx = cand.get("index")
                if not isinstance(c_idx, int):
                    continue

                if is_bundle:
                    sc = self._score_bundle_candidate(cand, ctx, deck)
                elif is_remove_like or is_transform:
                    sc = self._removal_priority(cand, deck)
                    if is_transform:
                        cf = parse_card_features(cand)
                        if cf.is_curse_or_status:
                            sc += 10.0
                elif is_discard_or_exhaust and in_combat:
                    sc = self._score_combat_discard_exhaust(cand, ctx, osty, unblocked)
                elif is_upgrade:
                    sc = self._evaluate_card_for_deck(
                        cand, ctx, deck, context_mode="upgrade"
                    )
                elif is_duplicate_or_bottle:
                    sc = self._evaluate_card_for_deck(
                        cand, ctx, deck, context_mode="reward"
                    )
                elif in_combat and (
                    is_retain or screen == "NCombatPileCardSelectScreen"
                ):
                    sc = self._score_combat_fetch_or_retain(
                        cand, ctx, osty, unblocked, is_retain=is_retain
                    )
                else:
                    sc = self._evaluate_card_for_deck(
                        cand, ctx, deck, context_mode="reward"
                    )

                if not math.isfinite(sc):
                    sc = 0.0
                scored_candidates.append((c_idx, sc))

            scored_candidates.sort(key=lambda item: (-item[1], item[0]))
            ranked_indices = [idx for idx, _ in scored_candidates]

            prefer_cancel = False
            prefer_min = True

            if is_remove_like or is_transform:
                summary = "选择优先移除/转化诅咒或基础打击牌"
                prefer_min = True
            elif is_discard_or_exhaust:
                summary = "选择弃置/消耗低价值或不可打出的手牌"
                prefer_min = True
                if (
                    cancelable
                    and allow_empty
                    and scored_candidates
                    and scored_candidates[0][1] < 5.0
                ):
                    prefer_cancel = True
            elif is_upgrade:
                summary = "选择升级高收益亡灵核心卡牌"
                prefer_min = (
                    False
                    if all(sc > 10.0 for _, sc in scored_candidates[:max_sel])
                    else True
                )
            elif is_duplicate_or_bottle:
                summary = "选择复制/强化最核心亡灵卡牌"
                prefer_min = True
            elif is_retain:
                summary = "选择保留下回合高价值关键牌"
                good_cnt = sum(1 for _, sc in scored_candidates if sc > 12.0)
                prefer_min = good_cnt < max_sel
            elif screen == "NCombatPileCardSelectScreen":
                summary = "从牌堆检索最契合当前战局的卡牌"
                good_cnt = sum(1 for _, sc in scored_candidates if sc > 12.0)
                prefer_min = good_cnt < max_sel
            elif is_bundle:
                summary = "选择综合收益最高的卡牌组合包"
                prefer_min = True
            else:
                summary = "选择最契合亡灵体系的候选卡牌"
                if cancelable and scored_candidates and scored_candidates[0][1] < 0.0:
                    prefer_cancel = True
                prefer_min = True

            return make_selection_decision(
                scope,
                ranked_indices,
                prefer_cancel=prefer_cancel,
                prefer_min=prefer_min,
                summary=summary,
            )
        except Exception:
            return safe_fallback_decision(observation, reason="选择界面异常兜底")

    def _score_bundle_candidate(
        self, cand: dict, ctx: GameContext, deck: _DeckProfile
    ) -> float:
        sub_cards = cand.get("cards") or cand.get("bundle") or cand.get("items")
        if isinstance(sub_cards, (list, tuple)) and sub_cards:
            total = 0.0
            for c in sub_cards:
                if isinstance(c, dict):
                    total += self._evaluate_card_for_deck(
                        c, ctx, deck, context_mode="reward"
                    )
            return total / max(1, len(sub_cards)) + min(12.0, total * 0.15)
        text = _card_text_blob(cand)
        eff = parse_effect_text(text)
        base = self._evaluate_card_for_deck(cand, ctx, deck, context_mode="reward")
        return base + eff.obtain_relic * 25.0 + eff.gold_gain * 0.2 + eff.heal * 1.5

    def _score_combat_discard_exhaust(
        self,
        cand: dict,
        ctx: GameContext,
        osty: _OstyState,
        unblocked: int,
    ) -> float:
        """Higher score = better target to discard or exhaust from hand in combat."""
        cf = parse_card_features(cand)
        nx = _parse_necro_extras(cand, cf)
        if cf.is_curse_or_status or cf.unplayable:
            return 140.0
        if cf.has_affliction:
            return 120.0

        score = 20.0
        if nx.is_starter_strike:
            score += 48.0
        if nx.is_starter_defend:
            score += 56.0 if unblocked == 0 else 18.0
        if (
            cf.block > 0
            and cf.total_damage == 0
            and nx.summon == 0
            and nx.doom == 0
            and unblocked == 0
        ):
            score += 36.0
        if cf.energy_cost > ctx.energy and not cf.is_x_cost:
            score += 24.0

        if nx.is_soul or (cf.energy_cost == 0 and (cf.draw > 0 or cf.energy_gain > 0)):
            score -= 55.0
        if nx.summon > 0 and not osty.alive:
            score -= 60.0
        if cf.block > 0 and unblocked > 0:
            score -= 35.0
        if nx.doom > 0 or nx.doubles_doom or cf.card_type == "Power":
            score -= 30.0
        if cf.total_damage >= 12 or cf.is_aoe:
            score -= 25.0
        return score

    def _score_combat_fetch_or_retain(
        self,
        cand: dict,
        ctx: GameContext,
        osty: _OstyState,
        unblocked: int,
        *,
        is_retain: bool,
    ) -> float:
        """Higher score = better card to fetch from pile or retain for next turn."""
        cf = parse_card_features(cand)
        nx = _parse_necro_extras(cand, cf)
        if cf.is_curse_or_status or cf.unplayable:
            return -100.0

        score = 10.0
        if nx.is_soul:
            score += 42.0 if not is_retain else 20.0
        if nx.summon > 0:
            score += 52.0 if not osty.alive else 28.0
        if nx.doom > 0 or nx.doubles_doom or nx.triggers_doom_now:
            score += 32.0 + nx.doom * 1.4
        if cf.block > 0:
            score += cf.block * 2.4 if (unblocked > 0 or is_retain) else cf.block * 0.6
        if cf.total_damage > 0:
            score += cf.total_damage * 1.6 + (
                14.0 if cf.is_aoe and len(ctx.living_enemies) >= 2 else 0.0
            )
        if cf.card_type == "Power":
            score += 34.0 if ctx.turn <= 3 else 12.0
        if cf.energy_gain > 0:
            score += 30.0
        if cf.draw > 0:
            score += cf.draw * 12.0
        if cf.upgraded:
            score += 6.0

        if not is_retain:
            if cf.energy_cost <= ctx.energy:
                score += 18.0
            else:
                score -= 16.0
        else:
            if cf.energy_cost >= 2:
                score += 10.0
            if nx.is_starter_strike or nx.is_starter_defend:
                score -= 22.0

        return score


ALGORITHMS = {
    "necrobinder_a0_gemini_4_neon": (
        lambda params: NecrobinderA0Bot(),
        {
            "display_name": "亡灵A0 · Gemini-4-Neon",
            "family": "Necrobinder-A0",
            "color": "#22d3ee",
            "version": "1.0.0",
            "description": "面向亡灵编织者A0的奥斯提召唤、厄运斩杀线与灵魂过牌协同策略机器人",
        },
    ),
}
