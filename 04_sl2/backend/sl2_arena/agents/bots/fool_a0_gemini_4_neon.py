"""FOOL A0 Arena Bot (Gemini-4-Neon).

Character & Ascension Specialization
------------------------------------
- Character: FOOL (愚者)
- Ascension: 0 (standard enemy scaling, full post-boss heal, favorable shop economy)
- Starting Relic: Song Bow (歌弓) — inspected dynamically from ``ctx.relics``
  (including localized ``renderedDesc`` and relic counters) to optimize turn
  card ordering, attack/skill/power triggers, and high-value proc consumption.
- Combat Economy: Jointly manages Energy (``ctx.energy``) and Stars (``ctx.stars``),
  plus orbs/allies when present. Prioritizes 0-cost/net-positive resource
  generation, draw before commitment, and proper sequencing of Vulnerable/Weak/
  Strength/Dexterity/Vigor before payoff cards.
- Scaling Plan:
  * Act 1: Front-loaded damage efficiency, 1-2 AoE tools, solid block/Weak, and
    Song Bow / star-energy tempo cards.
  * Act 2: AoE consistency, durable block scaling, draw/resource engines, and
    at least 1-2 scaling Powers for Elites and Bosses.
  * Act 3+: High selectivity—prioritize draw, energy/star acceleration,
    upgraded defensive/scaling gems, and skip mediocre commons to keep deck lean.
- Route Appetite: Moderately aggressive at A0—take early Act 1 hallway fights
  before the first Elite, then hunt Elites whenever HP >= 70% with RestSite
  safety nets, visit Shops at >= 200 gold, and pivot to RestSites/Unknowns when
  HP drops below 55%.
- Healing / Removal / Upgrade Priorities:
  * Rest Sites: Heal below ~52% HP (or <65% before Boss/Elite); otherwise Smith
    high-leverage Powers, AoE, draw/star engines, or high-impact uncommons/rares.
  * Removals: Curses/Afflictions first, then excess starter Strikes/Defends.
- Consumable Policy: Never drop potions casually. Hold impactful potions for
  Bosses, Elites, and lethal/heavy-damage turns; deploy medium potions more
  freely when potion slots are full (``not ctx.open_potion_slots``).
- Selection-Screen Intent: Adapts across all 5 screen families
  (``NPlayerHand``, ``NCardGridSelectionScreen``,
  ``NCombatPileCardSelectScreen``, ``NChooseACardSelectionScreen``,
  ``NChooseABundleSelectionScreen``) by combining ``classify_selection_intent``
  with bilingual prompt parsing and combat/deck context.

In-Combat vs Out-of-Combat Priorities
-------------------------------------
- In-Combat: (1) Immediate combat-ending lethal -> (2) Lethal-damage survival
  and emergency potions -> (3) Free setup, energy/star/draw catalysts, and
  Song Bow proc sequencing -> (4) Killing attacking/scaling threats vs efficient
  non-wasted block -> (5) High-value scaling Powers and AoE -> (6) Clean turn end
  without negative-EV plays.
- Out-of-Combat: (1) Guaranteed Relics/Gold before CardRewards (to benefit from
  Egg/card relics) -> (2) Disciplined deck building and strict anti-loop tracking
  on skipped rewards, shops, and events -> (3) Risk-calibrated MapGraph routing
  -> (4) High-ROI shop removals/relics and safe event EV maximization.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Iterable

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    CardFeatures,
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
# Precompiled bilingual patterns (hot-path friendly)
# ---------------------------------------------------------------------------

_RE_FIRST_TRIGGER = re.compile(r"first|首张|第一张|第一次|首次", re.IGNORECASE)
_RE_EVERY_N = re.compile(
    r"every\s+(\d+)|每打出\s*(\d+)|每使用\s*(\d+)|每\s*(\d+)\s*张",
    re.IGNORECASE,
)
_RE_ATTACK_WORD = re.compile(r"\battack\b|攻击", re.IGNORECASE)
_RE_SKILL_WORD = re.compile(r"\bskill\b|技能", re.IGNORECASE)
_RE_POWER_WORD = re.compile(r"\bpower\b|能力", re.IGNORECASE)
_RE_STAR_WORD = re.compile(r"\bstars?\b|星辉|星辰|星星|星能", re.IGNORECASE)
_RE_SONG_BOW = re.compile(r"song[\s_]*bow|歌弓|吟游弓|咏弓", re.IGNORECASE)
_RE_LEAVE_TEXT = re.compile(
    r"leave|ignore|walk away|continue|proceed|done|skip|离开|无视|继续|前进|跳过|放弃|结束",
    re.IGNORECASE,
)
_RE_ON_DISCARD_BENEFIT = re.compile(
    r"(when|if).{0,20}discard|被弃置时|弃置此牌时",
    re.IGNORECASE,
)
_RE_ON_EXHAUST_BENEFIT = re.compile(
    r"(when|if).{0,20}exhaust|被消耗时|消耗此牌时",
    re.IGNORECASE,
)
_RE_SCALING_TEXT = re.compile(
    r"strength|dexterity|focus|energy|star|draw|retain|double|twice|all enemies|力量|敏捷|集中|能量|星|抽|保留|两次|所有敌人|全体",
    re.IGNORECASE,
)
_RE_HARMFUL_SELF = re.compile(
    r"lose\s+\d+\s*hp|失去\s*\d+\s*点?生命|受到\s*\d+\s*点?伤害|curse|诅咒",
    re.IGNORECASE,
)
_RE_BOSS_OR_ELITE = re.compile(r"boss|elite|精英|首领", re.IGNORECASE)
_RE_POTION_HEAL = re.compile(
    r"heal|restore|regain|regen|max hp|回复|恢复|治疗|再生|最大生命",
    re.IGNORECASE,
)
_RE_POTION_BLOCK = re.compile(
    r"block|intangible|armor|metallicize|dexterity|格挡|无实体|多层护甲|金属化|敏捷",
    re.IGNORECASE,
)
_RE_POTION_DAMAGE = re.compile(
    r"deal|damage|poison|fire|explosive|造成|伤害|中毒|火焰|爆炸",
    re.IGNORECASE,
)
_RE_POTION_SCALE = re.compile(
    r"strength|energy|star|draw|power|vulnerable|weak|cultist|liquid|力量|能量|星|抽牌|能力|易伤|虚弱|仪式",
    re.IGNORECASE,
)
_RE_POTION_FAIRY = re.compile(r"fairy|die|death|瓶中精灵|死亡", re.IGNORECASE)
_RE_STARTER_STRIKE = re.compile(r"strike|打击", re.IGNORECASE)
_RE_STARTER_DEFEND = re.compile(r"defend|防御", re.IGNORECASE)
_RE_SELECTION_REMOVE = re.compile(r"remove|purge|移除|删除|删去", re.IGNORECASE)
_RE_SELECTION_UPGRADE = re.compile(r"upgrade|smith|升级|锻造", re.IGNORECASE)
_RE_SELECTION_TRANSFORM = re.compile(r"transform|变化|转化|变形", re.IGNORECASE)
_RE_SELECTION_DISCARD = re.compile(r"discard|弃置|丢弃", re.IGNORECASE)
_RE_SELECTION_EXHAUST = re.compile(r"exhaust|消耗", re.IGNORECASE)
_RE_SELECTION_DUPLICATE = re.compile(r"duplicate|copy|复制|拷贝", re.IGNORECASE)
_RE_SELECTION_RETAIN = re.compile(r"retain|keep|保留", re.IGNORECASE)
_RE_SELECTION_FETCH = re.compile(
    r"return|retrieve|hand|top of|draw pile|回到手牌|放入手牌|置顶|抽牌堆顶|选择.*打出|play",
    re.IGNORECASE,
)
_RE_SELECTION_ADD = re.compile(
    r"add|obtain|choose|bundle|reward|获得|加入|选择.*牌|卡包",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Lightweight data containers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DeckProfile:
    size: int
    attacks: int
    skills: int
    powers: int
    curses: int
    strikes: int
    defends: int
    aoe_count: int
    block_count: int
    draw_count: int
    energy_count: int
    star_gen_count: int
    star_spend_count: int
    scaling_count: int
    multi_hit_count: int
    debuff_count: int
    high_cost_count: int
    upgraded_count: int


@dataclass(frozen=True)
class RelicSignals:
    has_song_bow: bool
    song_bow_counter: int | None
    song_bow_desc: str
    first_attack_bonus: bool
    attack_proc_ready: bool
    skill_proc_ready: bool
    power_synergy: bool
    zero_cost_synergy: bool
    star_synergy: bool
    retain_block: bool


@dataclass(frozen=True)
class EnemyProfile:
    eff_hp: int
    incoming: int
    hits: int
    tags: tuple[str, ...]
    vulnerable: int
    weak: int
    artifact: int
    intangible: int
    thorns: int
    enrage: int
    scaling_threat: float
    is_minion: bool
    threat_score: float


# ---------------------------------------------------------------------------
# Safe utility helpers
# ---------------------------------------------------------------------------


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        num = float(value)
        if math.isfinite(num):
            return max(-1e6, min(1e6, num))
    except (TypeError, ValueError):
        pass
    return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _open_potion_slot_count(ctx: GameContext) -> int:
    slots = ctx.open_potion_slots
    if isinstance(slots, int):
        return max(0, slots)
    try:
        return len(slots)
    except TypeError:
        return 1 if slots else 0


def _card_display_name(card: dict[str, Any], fallback: str = "卡牌") -> str:
    if not isinstance(card, dict):
        return fallback
    return str(card.get("name") or card.get("id") or fallback)


def _action_text(action: dict[str, Any]) -> str:
    params = action.get("params") if isinstance(action, dict) else None
    if not isinstance(params, dict):
        return str(action.get("handle") or "")
    parts = [
        str(params.get("title") or ""),
        str(params.get("label") or ""),
        str(params.get("name") or ""),
        str(params.get("text") or ""),
        str(params.get("renderedDesc") or ""),
        str(params.get("description") or ""),
        str(params.get("id") or ""),
        str(params.get("type") or ""),
        str(params.get("entryType") or ""),
    ]
    return " ".join(p for p in parts if p)


def _is_starter_strike(card: dict[str, Any], feat: CardFeatures) -> bool:
    cid = str(card.get("id") or "").upper()
    name = str(card.get("name") or "")
    rarity = (feat.rarity or str(card.get("rarity") or "")).lower()
    if "basic" in rarity or "starter" in rarity or "STRIKE_" in cid or cid == "STRIKE":
        return bool(_RE_STARTER_STRIKE.search(cid) or _RE_STARTER_STRIKE.search(name))
    return cid in ("STRIKE", "STRIKE_FOOL", "FOOL_STRIKE") or (
        feat.card_type.lower() == "attack"
        and feat.energy_cost == 1
        and feat.total_damage <= 9
        and feat.draw == 0
        and feat.block == 0
        and feat.apply_vulnerable == 0
        and feat.apply_weak == 0
        and bool(_RE_STARTER_STRIKE.search(name))
    )


def _is_starter_defend(card: dict[str, Any], feat: CardFeatures) -> bool:
    cid = str(card.get("id") or "").upper()
    name = str(card.get("name") or "")
    rarity = (feat.rarity or str(card.get("rarity") or "")).lower()
    if "basic" in rarity or "starter" in rarity or "DEFEND_" in cid or cid == "DEFEND":
        return bool(_RE_STARTER_DEFEND.search(cid) or _RE_STARTER_DEFEND.search(name))
    return cid in ("DEFEND", "DEFEND_FOOL", "FOOL_DEFEND") or (
        feat.card_type.lower() == "skill"
        and feat.energy_cost == 1
        and feat.block <= 8
        and feat.draw == 0
        and feat.total_damage == 0
        and feat.apply_weak == 0
        and bool(_RE_STARTER_DEFEND.search(name))
    )


def _power_amount(entity: dict[str, Any] | None, keywords: tuple[str, ...]) -> int:
    if not isinstance(entity, dict):
        return 0
    powers = entity.get("powers")
    if not isinstance(powers, list):
        return 0
    total = 0
    for pw in powers:
        if not isinstance(pw, dict):
            continue
        ident = f"{pw.get('id', '')} {pw.get('name', '')}".lower()
        if any(kw in ident for kw in keywords):
            amt = pw.get("amount")
            if amt is None:
                amt = pw.get("stacks", pw.get("value", 1))
            total += _safe_int(amt, 1)
    return total


def _build_deck_profile(master_deck: Iterable[dict[str, Any]]) -> DeckProfile:
    size = attacks = skills = powers = curses = 0
    strikes = defends = aoe_count = block_count = draw_count = 0
    energy_count = star_gen_count = star_spend_count = scaling_count = 0
    multi_hit_count = debuff_count = high_cost_count = upgraded_count = 0

    for card in master_deck or ():
        if not isinstance(card, dict):
            continue
        size += 1
        feat = parse_card_features(card)
        ctype = feat.card_type.lower()
        if feat.is_curse_or_status or feat.has_affliction:
            curses += 1
        elif ctype == "attack":
            attacks += 1
        elif ctype == "skill":
            skills += 1
        elif ctype == "power":
            powers += 1

        if _is_starter_strike(card, feat):
            strikes += 1
        elif _is_starter_defend(card, feat):
            defends += 1

        if feat.is_aoe and feat.total_damage > 0:
            aoe_count += 1
        if feat.block >= 5:
            block_count += 1
        if feat.draw > 0:
            draw_count += 1
        if feat.energy_gain > 0:
            energy_count += 1
        if feat.star_gain > 0:
            star_gen_count += 1
        if feat.star_cost > 0:
            star_spend_count += 1
        if (
            ctype == "power"
            or feat.gain_strength > 0
            or feat.gain_dexterity > 0
            or feat.gain_focus > 0
            or feat.apply_poison >= 3
        ):
            scaling_count += 1
        if feat.hits >= 2:
            multi_hit_count += 1
        if feat.apply_vulnerable > 0 or feat.apply_weak > 0:
            debuff_count += 1
        if feat.energy_cost >= 2:
            high_cost_count += 1
        if feat.upgraded:
            upgraded_count += 1

    return DeckProfile(
        size=size,
        attacks=attacks,
        skills=skills,
        powers=powers,
        curses=curses,
        strikes=strikes,
        defends=defends,
        aoe_count=aoe_count,
        block_count=block_count,
        draw_count=draw_count,
        energy_count=energy_count,
        star_gen_count=star_gen_count,
        star_spend_count=star_spend_count,
        scaling_count=scaling_count,
        multi_hit_count=multi_hit_count,
        debuff_count=debuff_count,
        high_cost_count=high_cost_count,
        upgraded_count=upgraded_count,
    )


def _inspect_relics(
    relics: Iterable[dict[str, Any]],
    *,
    turn: int,
    turn_attacks_played: int,
    turn_skills_played: int,
) -> RelicSignals:
    del turn_skills_played  # reserved for future skill-cadence relic tracking
    has_song_bow = False
    song_bow_counter: int | None = None
    song_bow_desc = ""
    first_attack_bonus = False
    attack_proc_ready = False
    skill_proc_ready = False
    power_synergy = False
    zero_cost_synergy = False
    star_synergy = False
    retain_block = False

    for relic in relics or ():
        if not isinstance(relic, dict):
            continue
        ident = f"{relic.get('id', '')} {relic.get('name', '')}"
        desc = str(relic.get("renderedDesc") or relic.get("description") or "")
        full = f"{ident} {desc}"
        counter_raw = relic.get("counter")
        counter = _safe_int(counter_raw, -1) if counter_raw is not None else None

        if _RE_SONG_BOW.search(full):
            has_song_bow = True
            song_bow_desc = desc
            song_bow_counter = counter
            if _RE_FIRST_TRIGGER.search(desc) and _RE_ATTACK_WORD.search(desc):
                if turn_attacks_played == 0:
                    first_attack_bonus = True
                    attack_proc_ready = True
            m = _RE_EVERY_N.search(desc)
            if m and counter is not None and counter >= 0:
                n_str = next((g for g in m.groups() if g), None)
                n_val = _safe_int(n_str, 0)
                if n_val > 1 and (counter + 1) % n_val == 0:
                    if _RE_ATTACK_WORD.search(desc):
                        attack_proc_ready = True
                    if _RE_SKILL_WORD.search(desc):
                        skill_proc_ready = True
            if _RE_STAR_WORD.search(desc):
                star_synergy = True

        # General relic proc detection (Pen Nib, Akabeko, Letter Opener, Calipers, etc.)
        low = full.lower()
        if (
            "calipers" in low
            or "barricade" in low
            or "不再失去" in desc
            or ("retain" in low and "block" in low)
        ):
            retain_block = True
        if ("pen_nib" in low or "pen nib" in low or "钢笔尖" in desc) and counter == 9:
            attack_proc_ready = True
        if (
            ("akabeko" in low or "赤牛" in desc)
            and turn <= 1
            and turn_attacks_played == 0
        ):
            first_attack_bonus = True
            attack_proc_ready = True
        if _RE_POWER_WORD.search(desc) and (
            "draw" in low
            or "heal" in low
            or "block" in low
            or "抽" in desc
            or "格挡" in desc
        ):
            power_synergy = True
        if "0" in desc and ("cost" in low or "耗能" in desc or "费用" in desc):
            zero_cost_synergy = True
        if _RE_STAR_WORD.search(desc):
            star_synergy = True
        if counter is not None and counter >= 0:
            m = _RE_EVERY_N.search(desc)
            if m:
                n_str = next((g for g in m.groups() if g), None)
                n_val = _safe_int(n_str, 0)
                if n_val > 1 and (counter + 1) % n_val == 0:
                    if _RE_ATTACK_WORD.search(desc):
                        attack_proc_ready = True
                    elif _RE_SKILL_WORD.search(desc):
                        skill_proc_ready = True

    return RelicSignals(
        has_song_bow=has_song_bow,
        song_bow_counter=song_bow_counter,
        song_bow_desc=song_bow_desc,
        first_attack_bonus=first_attack_bonus,
        attack_proc_ready=attack_proc_ready,
        skill_proc_ready=skill_proc_ready,
        power_synergy=power_synergy,
        zero_cost_synergy=zero_cost_synergy,
        star_synergy=star_synergy,
        retain_block=retain_block,
    )


def _is_boss_or_elite_fight(ctx: GameContext) -> bool:
    room = str(ctx.room_type or "")
    enc = str(ctx.encounter_id or "")
    if _RE_BOSS_OR_ELITE.search(room) or _RE_BOSS_OR_ELITE.search(enc):
        return True
    for enemy in ctx.living_enemies:
        eid = f"{enemy.get('id', '')} {enemy.get('name', '')}"
        if _RE_BOSS_OR_ELITE.search(eid):
            return True
    return False


# ---------------------------------------------------------------------------
# Main Bot Implementation
# ---------------------------------------------------------------------------


class FoolA0Gemini4NeonBot(BaseArenaBot):
    """Deterministic tactical & strategic arena bot specialized for FOOL A0."""

    def __init__(self) -> None:
        super().__init__()
        self._reset_state("")

    def _reset_state(self, seed: str) -> None:
        self._seed: str = str(seed or "")
        # Anti-loop Rule 1: track skipped card rewards by (act_index, total_floor)
        self._skipped_card_reward_floors: set[tuple[int, int]] = set()
        self._skipped_card_reward_handles: set[tuple[int, int, str]] = set()
        self._last_opened_card_reward: tuple[int, int, str] | None = None
        # Anti-loop Rule 3: shop / event / reward / other non-advancing trackers
        self._shop_non_advancing: set[tuple[int, int, str]] = set()
        self._shop_action_counts: dict[tuple[int, int], int] = {}
        self._last_shop_action: tuple[int, int, str, int] | None = None
        self._event_choice_counts: dict[tuple[int, int, str, str], int] = {}
        self._event_floor_steps: dict[tuple[int, int], int] = {}
        self._reward_non_advancing: set[tuple[int, int, str]] = set()
        self._last_reward_action: tuple[int, int, str, int] | None = None
        self._other_attempts: dict[tuple[str, int, int, str], int] = {}
        # Per-turn combat sequencing & loop guard
        self._turn_key: tuple[int, int, int] | None = None
        self._turn_cards_played: int = 0
        self._turn_attacks_played: int = 0
        self._turn_skills_played: int = 0
        self._turn_last_card_type: str = ""
        self._last_combat_sig: tuple[int, int, int, int, int, int] | None = None
        self._combat_no_progress: int = 0

    def on_run_start(self, seed: str) -> None:
        self._reset_state(seed)

    # ------------------------------------------------------------------
    # Centralized scored action emitter (strictly enforces contract)
    # ------------------------------------------------------------------

    def _choose_scored(
        self,
        observation: dict[str, Any],
        scored_items: list[tuple[dict[str, Any], float]],
        summary: str,
        thinking: str = "",
    ) -> AgentDecision:
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(
                observation, reason="无合法动作，执行安全兜底"
            )

        legal_by_id: dict[int, dict[str, Any]] = {}
        for act in legal_actions:
            if isinstance(act, dict) and "actionId" in act:
                legal_by_id[_safe_int(act["actionId"])] = act

        best_by_id: dict[int, tuple[dict[str, Any], float]] = {}
        for act, raw_score in scored_items:
            if not isinstance(act, dict) or "actionId" not in act:
                continue
            aid = _safe_int(act["actionId"])
            canonical = legal_by_id.get(aid)
            if canonical is None:
                continue
            score = _safe_float(raw_score, -1e5)
            prev = best_by_id.get(aid)
            if prev is None or score > prev[1]:
                best_by_id[aid] = (canonical, score)

        # Ensure every legal action is represented so we always have 3 distinct
        # candidates when >= 3 actions are legal (or all candidates otherwise).
        if len(best_by_id) < len(legal_by_id):
            floor_score = min((v[1] for v in best_by_id.values()), default=0.0) - 25.0
            offset = 0
            for aid, act in legal_by_id.items():
                if aid not in best_by_id:
                    best_by_id[aid] = (act, _safe_float(floor_score - 0.01 * offset))
                    offset += 1

        if not best_by_id:
            return safe_fallback_decision(
                observation, reason="动作评分异常，执行安全兜底"
            )

        ranked = sorted(
            best_by_id.values(),
            key=lambda item: (-item[1], _safe_int(item[0].get("actionId"), 0)),
        )
        top_k = ranked[:3] if len(ranked) >= 3 else ranked
        normalized_top = [(act, round(_safe_float(sc), 4)) for act, sc in top_k]
        chosen_action = normalized_top[0][0]
        return choose_action(
            chosen_action,
            summary=summary or "按综合评分选择最优动作",
            thinking=thinking,
            scored=normalized_top,
        )

    # ------------------------------------------------------------------
    # Combat Decision Hook
    # ------------------------------------------------------------------

    def _sync_turn_state(self, ctx: GameContext) -> None:
        tkey = (ctx.act_index, ctx.total_floor, ctx.turn)
        if self._turn_key != tkey:
            self._turn_key = tkey
            self._turn_cards_played = 0
            self._turn_attacks_played = 0
            self._turn_skills_played = 0
            self._turn_last_card_type = ""
            self._last_combat_sig = None
            self._combat_no_progress = 0

        total_ehp = sum(effective_hp(e) for e in ctx.living_enemies)
        sig = (
            ctx.hp,
            ctx.block,
            total_ehp,
            ctx.energy,
            ctx.stars,
            len(ctx.hand),
        )
        if self._last_combat_sig == sig:
            self._combat_no_progress += 1
        else:
            self._last_combat_sig = sig
            self._combat_no_progress = 0

    def _profile_enemies(
        self,
        enemies: Iterable[dict[str, Any]],
        ctx: GameContext,
    ) -> dict[str, EnemyProfile]:
        profiles: dict[str, EnemyProfile] = {}
        for idx, enemy in enumerate(enemies):
            if not isinstance(enemy, dict):
                continue
            eid = str(
                enemy.get("handle")
                or enemy.get("enemyInstanceId")
                or enemy.get("instanceId")
                or enemy.get("id")
                or f"idx:{idx}"
            )
            ehp = max(1, effective_hp(enemy))
            inc = max(0, enemy_incoming_damage(enemy))
            hits = max(0, enemy_attack_hits(enemy))
            tags = enemy_intent_tags(enemy)
            vuln = _power_amount(enemy, ("vulnerable", "易伤"))
            weak = _power_amount(enemy, ("weak", "虚弱"))
            artifact = _power_amount(enemy, ("artifact", "人工制品"))
            intangible = _power_amount(enemy, ("intangible", "无实体"))
            thorns = _power_amount(enemy, ("thorns", "sharp", "荆棘", "尖刺"))
            enrage = _power_amount(enemy, ("enrage", "激怒"))
            minion = _power_amount(enemy, ("minion", "爪牙")) > 0

            scaling = 0.0
            if any(t in ("buff", "summon", "debuff", "strong_debuff") for t in tags):
                scaling += 6.0
            if (
                _power_amount(
                    enemy,
                    ("ritual", "仪式", "strength", "力量", "metallicize", "金属化"),
                )
                > 0
            ):
                scaling += 5.0
            if _power_amount(enemy, ("explosive", "爆炸")) > 0:
                scaling += 12.0

            threat = (
                inc * 1.45
                + scaling
                + (14.0 / (1.0 + ehp / 22.0))
                + (3.0 if vuln > 0 else 0.0)
                - (4.0 if minion and len(ctx.living_enemies) > 1 and inc == 0 else 0.0)
                - (8.0 if intangible > 0 else 0.0)
            )
            profiles[eid] = EnemyProfile(
                eff_hp=ehp,
                incoming=inc,
                hits=hits,
                tags=tags,
                vulnerable=vuln,
                weak=weak,
                artifact=artifact,
                intangible=intangible,
                thorns=thorns,
                enrage=enrage,
                scaling_threat=scaling,
                is_minion=minion,
                threat_score=threat,
            )
        return profiles

    def _enemy_key(self, enemy: dict[str, Any] | None) -> str:
        if not isinstance(enemy, dict):
            return ""
        return str(
            enemy.get("handle")
            or enemy.get("enemyInstanceId")
            or enemy.get("instanceId")
            or enemy.get("id")
            or ""
        )

    def _estimate_attack_damage(
        self,
        feat: CardFeatures,
        player_strength: int,
        player_vigor: int,
        player_weak: int,
        enemy_prof: EnemyProfile | None,
        ctx: GameContext,
    ) -> float:
        base_per_hit = float(feat.damage)
        hits = max(1, feat.hits)
        if feat.is_x_cost:
            x_mult = max(0, ctx.energy)
            if feat.damage > 0:
                hits = max(0, hits * x_mult) if hits > 1 else x_mult
            else:
                return 0.0
        if base_per_hit <= 0 or hits <= 0:
            return 0.0

        per_hit = max(0.0, base_per_hit + player_strength + player_vigor)
        if player_weak > 0:
            per_hit *= 0.75
        if enemy_prof is not None and enemy_prof.vulnerable > 0:
            per_hit *= 1.5
        if enemy_prof is not None and enemy_prof.intangible > 0:
            per_hit = min(1.0, per_hit)
        return math.floor(per_hit) * hits

    def _estimate_block(
        self,
        feat: CardFeatures,
        player_dex: int,
        player_frail: int,
        ctx: GameContext,
    ) -> float:
        base = float(feat.block)
        if base <= 0:
            return 0.0
        if feat.is_x_cost:
            mult = max(0, ctx.energy)
            if mult <= 0:
                return 0.0
            per = max(0.0, base + player_dex)
            if player_frail > 0:
                per *= 0.75
            return math.floor(per) * mult
        val = max(0.0, base + player_dex)
        if player_frail > 0:
            val *= 0.75
        return float(math.floor(val))

    def _find_potion_for_action(
        self,
        ctx: GameContext,
        action: dict[str, Any],
    ) -> dict[str, Any]:
        params = action.get("params") if isinstance(action, dict) else None
        params = params if isinstance(params, dict) else {}
        slot = params.get("slot", params.get("potionIndex", params.get("slotIndex")))
        pid = params.get("id") or params.get("potionId")
        handle = action.get("handle")
        for idx, pot in enumerate(ctx.potions):
            if not isinstance(pot, dict) or pot.get("empty"):
                continue
            pslot = pot.get("slot", idx)
            if slot is not None and _safe_int(pslot, -99) == _safe_int(slot, -98):
                return pot
            if pid and pot.get("id") == pid:
                return pot
            if handle and pot.get("handle") == handle:
                return pot
        return params

    def decide_combat(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            self._sync_turn_state(ctx)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="战斗中无合法动作")

            player_dict = observation.get("player") or {}
            living = ctx.living_enemies
            hittable = ctx.hittable_enemies or living
            incoming = total_incoming_damage(living)
            unblocked = unblocked_damage(player_dict, living)
            is_hard_fight = _is_boss_or_elite_fight(ctx)

            p_str = _power_amount(player_dict, ("strength", "力量"))
            p_dex = _power_amount(player_dict, ("dexterity", "敏捷"))
            p_weak = _power_amount(player_dict, ("weak", "虚弱"))
            p_frail = _power_amount(player_dict, ("frail", "脆弱"))
            p_vigor = _power_amount(player_dict, ("vigor", "活力"))
            p_double = _power_amount(
                player_dict,
                ("double", "burst", "amplify", "echo", "双发", "爆发", "回响"),
            )
            p_no_draw = _power_amount(player_dict, ("nodraw", "no_draw", "不能抽"))
            p_retain_blk = (
                _power_amount(player_dict, ("barricade", "blur", "壁垒", "残影")) > 0
            )

            relic_sig = _inspect_relics(
                ctx.relics,
                turn=ctx.turn,
                turn_attacks_played=self._turn_attacks_played,
                turn_skills_played=self._turn_skills_played,
            )
            retain_block = p_retain_blk or relic_sig.retain_block
            enemy_profiles = self._profile_enemies(living, ctx)

            hand_attack_pot = 0.0
            hand_block_pot = 0.0
            hand_star_spenders = 0
            hand_fodder = 0
            playable_cards_count = 0
            for act in legal_actions:
                if act.get("kind") != "play_card":
                    continue
                playable_cards_count += 1
                c = card_for_action(ctx, act)
                f = parse_card_features(c)
                if f.total_damage > 0:
                    hand_attack_pot += f.total_damage + max(0, p_str) * max(1, f.hits)
                if f.block > 0:
                    hand_block_pot += f.block + max(0, p_dex)
                if f.star_cost > 0:
                    hand_star_spenders += 1
                if (
                    f.is_curse_or_status
                    or _is_starter_strike(c, f)
                    or _is_starter_defend(c, f)
                ):
                    hand_fodder += 1

            hp = max(1, ctx.hp)
            lethal_incoming = unblocked >= hp
            def_weight = 1.15
            if lethal_incoming:
                def_weight = 3.2
            elif unblocked >= hp * 0.45 or ctx.hp_ratio < 0.45:
                def_weight = 2.05
            elif unblocked >= hp * 0.25 or ctx.hp_ratio < 0.70:
                def_weight = 1.55

            any_enrage = any(ep.enrage > 0 for ep in enemy_profiles.values())
            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for act in legal_actions:
                kind = str(act.get("kind") or "")
                aid = _safe_int(act.get("actionId"), -1)

                if kind == "end_turn":
                    end_score = 0.0
                    if self._combat_no_progress >= 6 or self._turn_cards_played >= 35:
                        end_score = 500.0
                    scored.append((act, end_score))
                    reasons[aid] = (
                        "本回合无更优操作，结束回合"
                        if end_score <= 0.0
                        else "避免无进展循环，结束回合"
                    )
                    continue

                if kind == "drop_potion":
                    scored.append((act, -600.0))
                    reasons[aid] = "保留药水，不主动丢弃"
                    continue

                if kind == "use_potion":
                    pot = self._find_potion_for_action(ctx, act)
                    target = target_enemy_for_action(ctx, act)
                    t_prof = enemy_profiles.get(self._enemy_key(target))
                    pscore, preason = self._score_combat_potion(
                        ctx=ctx,
                        potion=pot,
                        target=target,
                        t_prof=t_prof,
                        incoming=incoming,
                        unblocked=unblocked,
                        lethal_incoming=lethal_incoming,
                        hand_block_pot=hand_block_pot,
                        is_hard_fight=is_hard_fight,
                    )
                    scored.append((act, pscore))
                    reasons[aid] = preason
                    continue

                if kind == "play_card":
                    card = card_for_action(ctx, act)
                    feat = parse_card_features(card)
                    target = target_enemy_for_action(ctx, act)
                    t_prof = enemy_profiles.get(self._enemy_key(target))
                    cscore, creason = self._score_combat_card(
                        ctx=ctx,
                        card=card,
                        feat=feat,
                        target=target,
                        t_prof=t_prof,
                        hittable=hittable,
                        living=living,
                        enemy_profiles=enemy_profiles,
                        incoming=incoming,
                        unblocked=unblocked,
                        lethal_incoming=lethal_incoming,
                        def_weight=def_weight,
                        p_str=p_str,
                        p_dex=p_dex,
                        p_weak=p_weak,
                        p_frail=p_frail,
                        p_vigor=p_vigor,
                        p_double=p_double,
                        p_no_draw=p_no_draw,
                        retain_block=retain_block,
                        relic_sig=relic_sig,
                        any_enrage=any_enrage,
                        is_hard_fight=is_hard_fight,
                        hand_attack_pot=hand_attack_pot,
                        hand_star_spenders=hand_star_spenders,
                        hand_fodder=hand_fodder,
                        playable_cards_count=playable_cards_count,
                    )
                    scored.append((act, cscore))
                    reasons[aid] = creason
                    continue

                scored.append((act, -50.0))
                reasons[aid] = f"执行动作 {kind}"

            ranked = sorted(
                scored,
                key=lambda item: (
                    -_safe_float(item[1], -1e5),
                    _safe_int(item[0].get("actionId"), 0),
                ),
            )
            chosen_act = ranked[0][0]
            chosen_aid = _safe_int(chosen_act.get("actionId"), -1)

            if chosen_act.get("kind") == "play_card":
                chosen_card = card_for_action(ctx, chosen_act)
                chosen_feat = parse_card_features(chosen_card)
                self._turn_cards_played += 1
                ctype = chosen_feat.card_type.lower()
                if ctype == "attack":
                    self._turn_attacks_played += 1
                elif ctype == "skill":
                    self._turn_skills_played += 1
                self._turn_last_card_type = ctype

            summary = reasons.get(chosen_aid, "执行最优战斗动作")
            return self._choose_scored(
                observation,
                scored,
                summary=summary,
                thinking=f"T{ctx.turn} HP={ctx.hp}/{ctx.max_hp} E={ctx.energy} S={ctx.stars} 未挡={unblocked}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="战斗决策异常，执行安全兜底"
            )

    def _score_combat_card(
        self,
        *,
        ctx: GameContext,
        card: dict[str, Any],
        feat: CardFeatures,
        target: dict[str, Any] | None,
        t_prof: EnemyProfile | None,
        hittable: tuple[dict[str, Any], ...] | list[dict[str, Any]],
        living: tuple[dict[str, Any], ...] | list[dict[str, Any]],
        enemy_profiles: dict[str, EnemyProfile],
        incoming: int,
        unblocked: int,
        lethal_incoming: bool,
        def_weight: float,
        p_str: int,
        p_dex: int,
        p_weak: int,
        p_frail: int,
        p_vigor: int,
        p_double: int,
        p_no_draw: bool | int,
        retain_block: bool,
        relic_sig: RelicSignals,
        any_enrage: bool,
        is_hard_fight: bool,
        hand_attack_pot: float,
        hand_star_spenders: int,
        hand_fodder: int,
        playable_cards_count: int,
    ) -> tuple[float, str]:
        cname = _card_display_name(card)
        desc = str(card.get("renderedDesc") or card.get("description") or "")
        ctype = feat.card_type.lower()

        if feat.unplayable:
            return -500.0, f"跳过不可打出的「{cname}」"
        if feat.is_curse_or_status or feat.has_affliction:
            if (
                feat.exhausts
                and not feat.ethereal
                and unblocked == 0
                and ctx.energy >= feat.energy_cost
            ):
                if playable_cards_count <= 2 and not _RE_HARMFUL_SELF.search(desc):
                    return 2.5 - feat.energy_cost * 1.5, f"清理可消耗状态牌「{cname}」"
            return -35.0, f"避免打出负面牌「{cname}」"

        eff_cost = max(
            0.35,
            float(max(0, feat.energy_cost)) + 0.55 * float(max(0, feat.star_cost)),
        )
        rem_energy = max(0, ctx.energy - max(0, feat.energy_cost))
        score = 0.0
        tag_reason = ""

        # --- 1. Damage & Kill Evaluation ---
        kills_all = False
        kills_target = False
        total_dmg_val = 0.0
        thorns_dmg = 0

        if feat.total_damage > 0 or (feat.is_x_cost and feat.damage > 0):
            if feat.is_aoe:
                living_count = max(1, len(living))
                killed_cnt = 0
                for en in hittable:
                    ep = enemy_profiles.get(self._enemy_key(en))
                    dmg = self._estimate_attack_damage(
                        feat, p_str, p_vigor, p_weak, ep, ctx
                    )
                    ehp = ep.eff_hp if ep else max(1, effective_hp(en))
                    total_dmg_val += min(dmg, ehp) * 1.12
                    if dmg >= ehp or feat.can_kill(en):
                        killed_cnt += 1
                        if ep:
                            total_dmg_val += (
                                ep.incoming * def_weight + ep.scaling_threat + 18.0
                            )
                    if ep and ep.thorns > 0:
                        thorns_dmg += ep.thorns * max(1, feat.hits)
                if killed_cnt >= living_count and living_count > 0:
                    kills_all = True
            else:
                dmg = self._estimate_attack_damage(
                    feat, p_str, p_vigor, p_weak, t_prof, ctx
                )
                ehp = (
                    t_prof.eff_hp
                    if t_prof
                    else (effective_hp(target) if target else 20)
                )
                if target is not None and (dmg >= ehp or feat.can_kill(target)):
                    kills_target = True
                    if len(living) <= 1:
                        kills_all = True
                if kills_target:
                    inc_saved = t_prof.incoming if t_prof else 0
                    total_dmg_val += (
                        min(dmg, ehp) * 1.15 + inc_saved * def_weight + 24.0
                    )
                    if t_prof:
                        total_dmg_val += t_prof.scaling_threat
                else:
                    threat_mult = 1.0 + (t_prof.threat_score / 45.0 if t_prof else 0.0)
                    total_dmg_val += min(dmg, ehp) * 1.08 * min(1.75, threat_mult)
                if t_prof and t_prof.thorns > 0:
                    thorns_dmg += t_prof.thorns * max(1, feat.hits)
                if t_prof and t_prof.intangible > 0 and feat.total_damage >= 10:
                    total_dmg_val -= 14.0

        if kills_all and thorns_dmg < ctx.hp + ctx.block:
            return (
                1000.0 + total_dmg_val - feat.energy_cost * 2.0,
                f"斩杀终结战斗：打出「{cname}」",
            )

        if thorns_dmg > 0:
            thorns_unblocked = max(0, thorns_dmg - ctx.block)
            if thorns_unblocked >= ctx.hp:
                return -400.0, f"规避致命反伤：不打出「{cname}」"
            score -= thorns_unblocked * def_weight * 1.25

        score += total_dmg_val
        if kills_target:
            tag_reason = f"击杀目标：打出「{cname}」减少后续承伤"

        # --- 2. Block & Healing Evaluation ---
        blk = self._estimate_block(feat, p_dex, p_frail, ctx)
        if blk > 0:
            effective_blk = min(blk, float(unblocked))
            excess_blk = max(0.0, blk - effective_blk)
            blk_val = effective_blk * def_weight * 1.25
            if retain_block:
                blk_val += excess_blk * 0.75
            elif incoming > 0:
                blk_val += excess_blk * 0.05
            score += blk_val
            if effective_blk >= 6 and not tag_reason and unblocked > 0:
                tag_reason = f"防御减伤：面对{unblocked}点未挡伤害打出「{cname}」"

        if feat.heal > 0:
            missing_hp = max(0, ctx.max_hp - ctx.hp)
            score += min(feat.heal, missing_hp) * 2.4

        # --- 3. Resource Generation & Card Draw (early-turn sequencing) ---
        if feat.energy_gain > 0:
            net_e = feat.energy_gain - max(0, feat.energy_cost)
            score += feat.energy_gain * 11.0 + max(0, net_e) * 14.0
            if net_e >= 0 and not tag_reason:
                tag_reason = f"扩充费用：先打出「{cname}」获取能量"

        if feat.star_gain > 0:
            star_mult = (
                9.0 if (hand_star_spenders > 0 or relic_sig.star_synergy) else 5.5
            )
            score += feat.star_gain * star_mult
            if not tag_reason and feat.star_gain >= 2:
                tag_reason = f"积攒星辉：打出「{cname}」强化后续联动"

        if feat.draw > 0 and not p_no_draw:
            draw_mult = 8.5 if (rem_energy >= 1 or ctx.stars >= 1) else 3.2
            if ctx.draw_pile_count + len(ctx.discard_pile) == 0:
                draw_mult = 0.2
            score += feat.draw * draw_mult
            if not tag_reason and rem_energy >= 1 and feat.energy_cost <= 1:
                tag_reason = f"过牌找解：打出「{cname}」优化本回合手牌"

        # --- 4. Debuffs (Vulnerable / Weak / Poison) ---
        target_has_artifact = bool(t_prof and t_prof.artifact > 0)
        if feat.apply_vulnerable > 0:
            if feat.is_aoe:
                valid_targets = sum(
                    1 for ep in enemy_profiles.values() if ep.artifact == 0
                )
                score += valid_targets * (7.0 + min(22.0, hand_attack_pot * 0.35))
            elif not target_has_artifact:
                attack_boost = (
                    min(24.0, hand_attack_pot * 0.42) if rem_energy >= 1 else 4.0
                )
                if t_prof and t_prof.vulnerable == 0:
                    score += 8.0 + attack_boost
                else:
                    score += 3.5 + attack_boost * 0.3
                if not tag_reason and attack_boost >= 10.0:
                    tag_reason = "先手易伤：对目标施加易伤以放大后续输出"
            else:
                score += 2.5

        if feat.apply_weak > 0:
            if feat.is_aoe:
                weak_saved = sum(
                    ep.incoming * 0.25
                    for ep in enemy_profiles.values()
                    if ep.artifact == 0 and ep.weak == 0
                )
                score += weak_saved * def_weight * 1.45 + 4.0
            elif t_prof and t_prof.artifact == 0:
                if t_prof.incoming > 0 and t_prof.weak == 0:
                    saved = math.ceil(t_prof.incoming * 0.25)
                    score += saved * def_weight * 1.55 + 4.0
                    if not tag_reason and saved >= 4:
                        tag_reason = f"虚弱降伤：对攻击目标打出「{cname}」"
                else:
                    score += 3.5

        if feat.apply_poison > 0:
            poison_mult = 3.2 if is_hard_fight else 2.2
            if feat.is_aoe:
                score += feat.apply_poison * poison_mult * max(1, len(living))
            elif not target_has_artifact:
                score += feat.apply_poison * poison_mult

        # --- 5. Scaling Buffs & Powers ---
        scaling_horizon = 2.4 if is_hard_fight else (1.7 if len(living) >= 2 else 1.25)
        if ctx.turn >= 5:
            scaling_horizon *= 0.75

        if feat.gain_strength > 0:
            score += feat.gain_strength * (
                8.5 * scaling_horizon + min(14.0, hand_attack_pot * 0.2)
            )
        if feat.gain_dexterity > 0:
            score += feat.gain_dexterity * (
                8.0 * scaling_horizon + (6.0 if unblocked > 0 else 2.0)
            )
        if feat.gain_focus > 0:
            score += feat.gain_focus * (7.5 * scaling_horizon + len(ctx.orbs) * 3.0)

        if ctype == "power":
            power_base = 14.0 * scaling_horizon + (
                5.0 if relic_sig.power_synergy else 0.0
            )
            if lethal_incoming and blk <= 0:
                power_base -= 35.0
            elif unblocked >= ctx.hp * 0.35 and blk <= 0 and feat.energy_cost >= 2:
                power_base -= 14.0
            score += power_base
            if not tag_reason and power_base > 10.0:
                tag_reason = f"展开能力：打出「{cname}」建立长线成长"

        # --- 6. Song Bow & Relic / Turn-Sequencing Bonuses ---
        if ctype == "attack":
            if relic_sig.attack_proc_ready or p_vigor > 0:
                if feat.total_damage >= 10 or feat.hits >= 2 or feat.is_aoe:
                    score += 14.0
                    if not tag_reason and relic_sig.has_song_bow:
                        tag_reason = f"歌弓增幅：优先以高收益攻击「{cname}」触发遗物"
                elif _is_starter_strike(card, feat):
                    score -= 6.0
        elif ctype == "skill":
            if relic_sig.skill_proc_ready:
                score += 6.0
            if any_enrage and blk < unblocked and not lethal_incoming:
                score -= 11.0

        if p_double > 0 and feat.total_damage + blk >= 10:
            score += 12.0

        if (
            feat.energy_cost == 0
            and feat.star_cost == 0
            and relic_sig.zero_cost_synergy
        ):
            score += 4.5

        # --- 7. Card Traits & Side Effects ---
        if feat.is_x_cost and ctx.energy <= 0 and feat.star_cost <= 0:
            score -= 18.0
        if feat.ethereal and score > 0:
            score += 4.0
        if feat.retains and not kills_target and not lethal_incoming:
            score -= 2.5
        if feat.triggers_selection:
            if _RE_SELECTION_DISCARD.search(desc) or _RE_SELECTION_EXHAUST.search(desc):
                if hand_fodder > 0:
                    score += 3.0
                elif len(ctx.hand) <= 2:
                    score -= 6.0
            else:
                score += 4.5

        eff = parse_effect_text(desc)
        if eff.hp_loss > 0:
            if eff.hp_loss >= ctx.hp:
                return -350.0, f"避免自损致死：不打出「{cname}」"
            score -= eff.hp_loss * (2.6 if ctx.hp_ratio < 0.6 else 1.4)

        if (
            score <= 0.5
            and feat.draw == 0
            and feat.energy_gain == 0
            and feat.star_gain == 0
            and feat.total_damage == 0
            and ctype != "power"
            and feat.apply_vulnerable == 0
            and feat.apply_weak == 0
            and feat.apply_poison == 0
        ):
            score = -4.0 - feat.energy_cost

        if score > 0:
            efficiency_bonus = score / (eff_cost + 0.85)
            score = score * 0.72 + efficiency_bonus * 0.45
            if feat.energy_cost == 0 and feat.star_cost == 0:
                score += 5.0

        if not tag_reason:
            if feat.total_damage > 0 and blk > 0:
                tag_reason = f"攻防一体：打出「{cname}」兼顾输出与格挡"
            elif feat.total_damage > 0:
                tag_reason = f"稳定输出：打出「{cname}」压低敌人血量"
            elif blk > 0:
                tag_reason = f"稳健防御：打出「{cname}」获取格挡"
            else:
                tag_reason = f"节奏推进：打出「{cname}」优化局面"

        return score, tag_reason

    def _score_combat_potion(
        self,
        *,
        ctx: GameContext,
        potion: dict[str, Any],
        target: dict[str, Any] | None,
        t_prof: EnemyProfile | None,
        incoming: int,
        unblocked: int,
        lethal_incoming: bool,
        hand_block_pot: float,
        is_hard_fight: bool,
    ) -> tuple[float, str]:
        pname = str(potion.get("name") or potion.get("id") or "药水")
        desc = str(potion.get("renderedDesc") or potion.get("description") or "")
        full = f"{pname} {desc}"

        if _RE_POTION_FAIRY.search(full):
            return -200.0, f"保留保命药水「{pname}」"

        eff = parse_effect_text(desc)
        open_slots = _open_potion_slot_count(ctx)
        belt_full_bonus = 9.0 if open_slots == 0 else 0.0
        score = -22.0 + belt_full_bonus

        is_heal = bool(eff.heal > 0 or _RE_POTION_HEAL.search(full))
        is_block = bool(eff.block > 0 or _RE_POTION_BLOCK.search(full))
        is_dmg = bool(eff.damage > 0 or _RE_POTION_DAMAGE.search(full))
        is_scale = bool(
            eff.draw > 0 or eff.energy_gain > 0 or _RE_POTION_SCALE.search(full)
        )

        if is_heal:
            missing = max(0, ctx.max_hp - ctx.hp)
            if lethal_incoming or ctx.hp_ratio < 0.35:
                score = 95.0 + min(30.0, missing)
            elif ctx.hp_ratio < 0.55 and is_hard_fight:
                score = 40.0 + min(20.0, missing * 0.6)
            else:
                score = -35.0
            return score, f"危机续航：使用「{pname}」回复生命"

        if is_block:
            needed = max(0.0, unblocked - hand_block_pot)
            if lethal_incoming and hand_block_pot < unblocked:
                score = 180.0 + unblocked
            elif needed >= 18 or (needed >= 12 and ctx.hp_ratio < 0.55):
                score = 55.0 + needed * 1.6
            elif is_hard_fight and needed >= 10:
                score = 26.0 + needed
            else:
                score = -30.0 + belt_full_bonus * 0.5
            return score, f"应急减伤：使用「{pname}」抵挡高额伤害"

        if is_dmg:
            est_dmg = eff.damage if eff.damage > 0 else 20
            if target is not None and t_prof is not None:
                if (
                    est_dmg >= t_prof.eff_hp
                    and len(ctx.living_enemies) == 1
                    and lethal_incoming
                ):
                    return 650.0, f"药水斩杀：使用「{pname}」终结战斗"
                if est_dmg >= t_prof.eff_hp and (
                    t_prof.incoming >= 14 or is_hard_fight
                ):
                    score = 62.0 + t_prof.incoming * 1.5
                elif is_hard_fight and ctx.turn <= 3:
                    score = 22.0 + est_dmg * 0.8
                elif open_slots == 0 and t_prof.eff_hp >= est_dmg and incoming >= 12:
                    score = 16.0
                else:
                    score = -28.0
            elif (
                eff.aoe
                and len(ctx.living_enemies) >= 2
                and (is_hard_fight or incoming >= 18)
            ):
                score = 35.0 + len(ctx.living_enemies) * 10.0
            return score, f"爆发压血：使用「{pname}」打击威胁目标"

        if is_scale:
            if is_hard_fight and ctx.turn <= 3:
                score = 48.0 + belt_full_bonus
            elif lethal_incoming and (eff.draw > 0 or eff.energy_gain > 0):
                score = 90.0
            elif open_slots == 0 and ctx.turn <= 2 and incoming >= 14:
                score = 18.0
            else:
                score = -26.0
            return score, f"强敌启动：使用「{pname}」提升战力"

        if lethal_incoming:
            score = 45.0
        return score, f"战术使用药水「{pname}」"

    # ------------------------------------------------------------------
    # Deck-Aware Card Valuation (Rewards / Shop / Selections)
    # ------------------------------------------------------------------

    def _score_card_for_deck(
        self,
        card: dict[str, Any],
        ctx: GameContext,
        deck: DeckProfile,
    ) -> float:
        feat = parse_card_features(card)
        desc = str(card.get("renderedDesc") or card.get("description") or "")
        ctype = feat.card_type.lower()

        if feat.is_curse_or_status or feat.has_affliction or feat.unplayable:
            return -120.0

        eff_cost = max(
            0.5,
            float(max(0, feat.energy_cost)) + 0.5 * float(max(0, feat.star_cost)),
        )
        score = 0.0

        dmg = float(feat.total_damage)
        if dmg > 0:
            dmg_eff = dmg / eff_cost
            act_dmg_mult = (
                1.85 if ctx.act_index == 0 else (1.15 if ctx.act_index == 1 else 0.85)
            )
            score += dmg_eff * act_dmg_mult
            if feat.is_aoe:
                aoe_need = (
                    14.0
                    if deck.aoe_count == 0
                    else (7.0 if deck.aoe_count == 1 else 3.0)
                )
                score += aoe_need
            if feat.hits >= 2:
                score += 3.5 + min(8.0, deck.scaling_count * 1.8)

        if feat.block > 0:
            blk_eff = float(feat.block) / eff_cost
            blk_need = 1.65 if deck.block_count < 6 else 1.25
            if ctx.act_index >= 1:
                blk_need += 0.25
            score += blk_eff * blk_need

        if feat.draw > 0:
            draw_val = 9.5 if deck.draw_count < 4 else 6.5
            score += feat.draw * draw_val / max(0.75, eff_cost * 0.75)

        if feat.energy_gain > 0:
            score += feat.energy_gain * (12.0 if deck.high_cost_count >= 3 else 9.0)

        if feat.star_gain > 0:
            star_val = 9.5 if deck.star_spend_count > 0 else 5.5
            score += feat.star_gain * star_val

        if feat.star_cost > 0 and deck.star_gen_count == 0 and ctx.stars == 0:
            score -= 6.0

        if feat.apply_vulnerable > 0:
            score += (
                9.0 if deck.debuff_count < 3 else 5.0
            ) + feat.apply_vulnerable * 1.5
        if feat.apply_weak > 0:
            score += (8.5 if deck.debuff_count < 3 else 5.0) + feat.apply_weak * 1.5
        if feat.apply_poison > 0:
            score += feat.apply_poison * 1.8

        if feat.gain_strength > 0:
            score += feat.gain_strength * (8.5 + min(7.0, deck.multi_hit_count * 2.0))
        if feat.gain_dexterity > 0:
            score += feat.gain_dexterity * 8.5
        if feat.gain_focus > 0:
            score += feat.gain_focus * 7.0
        if feat.heal > 0:
            score += feat.heal * 2.2

        if ctype == "power":
            power_need = 11.0 if deck.scaling_count < 3 else 5.5
            if ctx.act_index >= 1:
                power_need += 4.0
            score += power_need

        rarity = (feat.rarity or str(card.get("rarity") or "")).lower()
        if "rare" in rarity or "稀有" in rarity:
            score += 6.0
        elif "uncommon" in rarity or "罕见" in rarity:
            score += 2.5

        if feat.upgraded:
            score += 6.5
        if feat.has_enchantment:
            score += 5.0
        if feat.energy_cost == 0 and feat.star_cost == 0:
            score += 5.5
        if feat.innate and (
            ctype == "power"
            or feat.draw > 0
            or feat.apply_weak > 0
            or feat.apply_vulnerable > 0
        ):
            score += 4.5
        if feat.retains:
            score += 3.5
        if (
            feat.exhausts
            and ctype != "power"
            and feat.heal == 0
            and feat.energy_gain == 0
        ):
            score -= 2.0

        if feat.energy_cost >= 2 and deck.energy_count == 0 and ctx.max_energy <= 3:
            score -= 3.5 * (feat.energy_cost - 1)

        if _is_starter_strike(card, feat) or _is_starter_defend(card, feat):
            score -= 18.0

        if _RE_SCALING_TEXT.search(desc):
            score += 2.5
        if _RE_STAR_WORD.search(desc):
            score += 2.0

        return score

    # ------------------------------------------------------------------
    # Card Reward Decision Hook (Anti-Loop Rule 1)
    # ------------------------------------------------------------------

    def decide_card_reward(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="选牌界面无合法动作")

            deck = _build_deck_profile(ctx.master_deck)
            skip_threshold = 11.5
            if ctx.act_index == 0 and deck.size <= 16:
                skip_threshold = 9.0
            elif ctx.act_index == 1:
                skip_threshold = 15.0
            elif ctx.act_index >= 2:
                skip_threshold = 18.5
            if deck.size >= 24:
                skip_threshold += (deck.size - 23) * 1.35

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for act in legal_actions:
                kind = str(act.get("kind") or "")
                aid = _safe_int(act.get("actionId"), -1)
                if kind == "card_take":
                    card = card_for_action(ctx, act)
                    cscore = self._score_card_for_deck(card, ctx, deck)
                    cname = _card_display_name(card)
                    scored.append((act, cscore))
                    reasons[aid] = f"选取卡牌「{cname}」补强牌组（评分{cscore:.1f}）"
                elif kind == "card_alternative":
                    alt = classify_card_alternative(act)
                    if alt == "skip":
                        scored.append((act, skip_threshold))
                        reasons[aid] = "跳过选牌：候选质量低于当前牌组门槛"
                    else:
                        eff = parse_effect_text(_action_text(act))
                        alt_score = skip_threshold + 1.5
                        alt_score += (
                            eff.max_hp_gain * 5.0
                            + eff.heal * 1.5
                            + eff.gold_gain * 0.25
                        )
                        scored.append((act, alt_score))
                        reasons[aid] = f"选择替代奖励（{alt}）优于普通跳过"
                else:
                    scored.append((act, -10.0))
                    reasons[aid] = f"执行动作 {kind}"

            ranked = sorted(
                scored,
                key=lambda item: (
                    -_safe_float(item[1], -1e5),
                    _safe_int(item[0].get("actionId"), 0),
                ),
            )
            chosen_act = ranked[0][0]
            chosen_aid = _safe_int(chosen_act.get("actionId"), -1)

            if chosen_act.get("kind") == "card_alternative":
                alt_type = classify_card_alternative(chosen_act)
                if alt_type == "skip":
                    self._skipped_card_reward_floors.add(
                        (ctx.act_index, ctx.total_floor)
                    )
                    if (
                        self._last_opened_card_reward is not None
                        and self._last_opened_card_reward[0] == ctx.act_index
                        and self._last_opened_card_reward[1] == ctx.total_floor
                    ):
                        self._skipped_card_reward_handles.add(
                            self._last_opened_card_reward
                        )

            return self._choose_scored(
                observation,
                scored,
                summary=reasons.get(chosen_aid, "完成卡牌奖励决策"),
                thinking=f"牌库={deck.size} 阈值={skip_threshold:.1f}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="卡牌奖励决策异常，安全兜底"
            )

    # ------------------------------------------------------------------
    # Reward Screen Decision Hook (Anti-Loop Rule 1)
    # ------------------------------------------------------------------

    def decide_reward(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="奖励界面无合法动作")

            floor_key = (ctx.act_index, ctx.total_floor)
            open_slots = _open_potion_slot_count(ctx)

            if self._last_reward_action is not None:
                la_act, la_floor, la_handle, la_len = self._last_reward_action
                if (
                    la_act == ctx.act_index
                    and la_floor == ctx.total_floor
                    and la_len == len(legal_actions)
                ):
                    still_present = any(
                        str(a.get("handle") or "") == la_handle for a in legal_actions
                    )
                    if still_present and la_handle:
                        self._reward_non_advancing.add((la_act, la_floor, la_handle))

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for act in legal_actions:
                aid = _safe_int(act.get("actionId"), -1)
                handle = str(act.get("handle") or f"id:{aid}")
                rtype = classify_reward_action(act)
                params = (
                    act.get("params") if isinstance(act.get("params"), dict) else {}
                )
                raw_type = str(params.get("type") or "").lower()

                if rtype == "skip" or act.get("kind") == "reward_skip":
                    scored.append((act, 5.0))
                    reasons[aid] = "结束当前奖励领取并继续前进"
                    continue

                if (
                    ctx.act_index,
                    ctx.total_floor,
                    handle,
                ) in self._reward_non_advancing:
                    scored.append((act, -450.0))
                    reasons[aid] = "跳过未推进状态的重复奖励项"
                    continue

                if rtype == "relic" or "relic" in raw_type:
                    scored.append((act, 140.0))
                    reasons[aid] = "优先领取遗物奖励"
                elif rtype == "gold" or "gold" in raw_type:
                    gold_amt = _safe_int(
                        params.get("gold", params.get("amount", 15)), 15
                    )
                    scored.append((act, 110.0 + min(25.0, gold_amt * 0.2)))
                    reasons[aid] = f"领取金币奖励（+{gold_amt}金）"
                elif rtype == "potion" or "potion" in raw_type:
                    if open_slots > 0:
                        scored.append((act, 85.0))
                        reasons[aid] = "药水栏有空位，领取药水奖励"
                    else:
                        scored.append((act, -250.0))
                        reasons[aid] = "药水栏已满，不强行领取药水"
                elif rtype == "card" or "card" in raw_type:
                    if (
                        floor_key in self._skipped_card_reward_floors
                        or (ctx.act_index, ctx.total_floor, handle)
                        in self._skipped_card_reward_handles
                    ):
                        scored.append((act, -400.0))
                        reasons[aid] = "本层卡牌奖励已跳过，不再重复打开"
                    else:
                        scored.append((act, 65.0))
                        reasons[aid] = "打开卡牌奖励挑选补强牌"
                else:
                    scored.append((act, 50.0))
                    reasons[aid] = f"领取战利品奖励（{rtype}）"

            ranked = sorted(
                scored,
                key=lambda item: (
                    -_safe_float(item[1], -1e5),
                    _safe_int(item[0].get("actionId"), 0),
                ),
            )
            chosen_act = ranked[0][0]
            chosen_aid = _safe_int(chosen_act.get("actionId"), -1)
            chosen_handle = str(chosen_act.get("handle") or f"id:{chosen_aid}")
            chosen_rtype = classify_reward_action(chosen_act)
            chosen_params = (
                chosen_act.get("params")
                if isinstance(chosen_act.get("params"), dict)
                else {}
            )

            if (
                chosen_rtype == "card"
                or "card" in str(chosen_params.get("type") or "").lower()
            ):
                self._last_opened_card_reward = (
                    ctx.act_index,
                    ctx.total_floor,
                    chosen_handle,
                )
                self._last_reward_action = None
            elif chosen_rtype == "skip" or chosen_act.get("kind") == "reward_skip":
                self._last_reward_action = None
            else:
                self._last_reward_action = (
                    ctx.act_index,
                    ctx.total_floor,
                    chosen_handle,
                    len(legal_actions),
                )

            return self._choose_scored(
                observation,
                scored,
                summary=reasons.get(chosen_aid, "领取战利品奖励"),
                thinking=f"空药水槽={open_slots} 已跳卡={floor_key in self._skipped_card_reward_floors}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="奖励界面决策异常，安全兜底"
            )

    # ------------------------------------------------------------------
    # Map Routing Hook
    # ------------------------------------------------------------------

    def decide_map(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="地图界面无合法动作")

            deck = _build_deck_profile(ctx.master_deck)
            hp_ratio = ctx.hp_ratio
            early_act1 = ctx.act_index == 0 and ctx.total_floor <= 4
            deck_ready = deck.size >= 13 and (
                deck.attacks >= 5 or deck.scaling_count >= 1
            )

            elite_weight = (
                22.0
                if (hp_ratio >= 0.72 and (not early_act1 or deck_ready))
                else (8.0 if hp_ratio >= 0.56 else -16.0)
            )
            rest_weight = (
                28.0 if hp_ratio < 0.52 else (16.0 if hp_ratio < 0.72 else 11.5)
            )
            shop_weight = (
                18.0 if ctx.gold >= 240 else (11.0 if ctx.gold >= 150 else 3.0)
            )
            if deck.curses > 0 and ctx.gold >= 75:
                shop_weight += 10.0
            monster_weight = (
                12.5 if early_act1 else (9.0 if ctx.act_index == 0 else 7.0)
            )
            unknown_weight = 11.5 if hp_ratio < 0.60 else 9.5

            weights: dict[str, float] = {
                "Monster": monster_weight,
                "Elite": elite_weight,
                "RestSite": rest_weight,
                "Shop": shop_weight,
                "Treasure": 18.0,
                "Unknown": unknown_weight,
                "Boss": 15.0,
                "SecondBoss": 15.0,
            }

            try:
                map_graph = MapGraph.from_observation(observation)
            except Exception:
                map_graph = None

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for act in legal_actions:
                aid = _safe_int(act.get("actionId"), -1)
                if act.get("kind") != "map_go":
                    scored.append((act, -20.0))
                    reasons[aid] = f"执行地图动作 {act.get('kind')}"
                    continue

                params = (
                    act.get("params") if isinstance(act.get("params"), dict) else {}
                )
                col = _safe_int(params.get("col"), 0)
                row = _safe_int(params.get("row"), 0)
                ntype = str(params.get("type") or "Unknown")

                imm = weights.get(ntype, 8.0)
                if ntype == "Elite" and hp_ratio < 0.48:
                    imm -= 22.0
                if ntype == "RestSite" and hp_ratio < 0.50:
                    imm += 16.0
                if ntype == "Shop" and ctx.gold < 90:
                    imm -= 6.0

                future = 0.0
                rest_bonus = 0.0
                if map_graph is not None and map_graph.nodes:
                    try:
                        future = map_graph.best_path_score(col, row, weights) * 0.45
                        if hp_ratio < 0.58:
                            d_rest = map_graph.distance_to_next(col, row, "RestSite")
                            if d_rest is not None:
                                rest_bonus = max(0.0, 14.0 - d_rest * 3.0)
                        counts = map_graph.reachable_type_counts(col, row)
                        if hp_ratio >= 0.72 and counts.get("Elite", 0) >= 1:
                            future += 3.5
                    except Exception:
                        pass

                total_score = imm + future + rest_bonus
                scored.append((act, total_score))
                reasons[aid] = f"前往({col},{row}) {ntype}：结合血量与后续路径收益最优"

            ranked = sorted(
                scored,
                key=lambda item: (
                    -_safe_float(item[1], -1e5),
                    _safe_int(item[0].get("actionId"), 0),
                ),
            )
            chosen_aid = _safe_int(ranked[0][0].get("actionId"), -1)
            return self._choose_scored(
                observation,
                scored,
                summary=reasons.get(chosen_aid, "选择最优前进路线"),
                thinking=f"HP={hp_ratio:.0%} 金币={ctx.gold} Act={ctx.act_index}",
            )
        except Exception:
            return safe_fallback_decision(observation, reason="地图规划异常，安全兜底")

    # ------------------------------------------------------------------
    # Shop Decision Hook (Anti-Loop Rule 3)
    # ------------------------------------------------------------------

    def decide_shop(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="商店界面无合法动作")

            floor_key = (ctx.act_index, ctx.total_floor)
            steps = self._shop_action_counts.get(floor_key, 0)

            if self._last_shop_action is not None:
                la_act, la_floor, la_key, la_gold = self._last_shop_action
                if (
                    la_act == ctx.act_index
                    and la_floor == ctx.total_floor
                    and la_gold == ctx.gold
                ):
                    if any(self._shop_item_key(a) == la_key for a in legal_actions):
                        self._shop_non_advancing.add((la_act, la_floor, la_key))

            deck = _build_deck_profile(ctx.master_deck)
            open_slots = _open_potion_slot_count(ctx)
            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for act in legal_actions:
                aid = _safe_int(act.get("actionId"), -1)
                stype = classify_shop_action(act)
                if stype == "leave" or act.get("kind") == "shop_leave":
                    scored.append((act, 0.0))
                    reasons[aid] = "保留金币，离开商店"
                    continue

                item_key = self._shop_item_key(act)
                params = (
                    act.get("params") if isinstance(act.get("params"), dict) else {}
                )
                cost = max(0, _safe_int(params.get("cost", params.get("price", 0)), 0))

                if (
                    ctx.act_index,
                    ctx.total_floor,
                    item_key,
                ) in self._shop_non_advancing or steps >= 12:
                    scored.append((act, -600.0))
                    reasons[aid] = "避免重复无效商店操作"
                    continue

                if cost > ctx.gold:
                    scored.append((act, -500.0))
                    reasons[aid] = "金币不足，无法购买"
                    continue

                entry_type = str(params.get("entryType") or stype or "").lower()

                if entry_type == "card_removal" or stype == "card_removal":
                    if deck.curses > 0:
                        rem_val = 65.0
                    elif deck.strikes + deck.defends >= 5:
                        rem_val = 42.0
                    elif deck.strikes + deck.defends >= 3:
                        rem_val = 28.0
                    else:
                        rem_val = 12.0
                    net = rem_val - cost * 0.22
                    scored.append((act, net))
                    reasons[aid] = f"商店删牌（{cost}金）：精简牌库提升抽牌质量"
                    continue

                if entry_type == "relic" or stype == "relic":
                    text = _action_text(act)
                    eff = parse_effect_text(text)
                    r_val = (
                        34.0
                        + eff.draw * 10.0
                        + eff.energy_gain * 18.0
                        + eff.heal * 2.0
                        + eff.max_hp_gain * 2.5
                    )
                    if _RE_SCALING_TEXT.search(text):
                        r_val += 8.0
                    net = r_val - cost * 0.17
                    rname = str(params.get("name") or params.get("id") or "遗物")
                    scored.append((act, net))
                    reasons[aid] = f"购买遗物「{rname}」（{cost}金）获取长期收益"
                    continue

                if entry_type == "card" or stype == "card":
                    card = card_for_action(ctx, act)
                    c_val = self._score_card_for_deck(card, ctx, deck)
                    net = (c_val - 14.0) * 1.4 - cost * 0.20
                    cname = _card_display_name(card)
                    scored.append((act, net))
                    reasons[aid] = f"购入强力卡牌「{cname}」（{cost}金）"
                    continue

                if entry_type == "potion" or stype == "potion":
                    if open_slots <= 0:
                        scored.append((act, -300.0))
                        reasons[aid] = "药水栏已满，不购买药水"
                    else:
                        text = _action_text(act)
                        p_val = (
                            16.0
                            if (ctx.hp_ratio < 0.65 or ctx.act_index >= 1)
                            else 10.0
                        )
                        if (
                            _RE_POTION_SCALE.search(text)
                            or _RE_POTION_BLOCK.search(text)
                            or _RE_POTION_HEAL.search(text)
                        ):
                            p_val += 6.0
                        net = p_val - cost * 0.25
                        pname = str(params.get("name") or params.get("id") or "药水")
                        scored.append((act, net))
                        reasons[aid] = f"购入药水「{pname}」（{cost}金）备战精英与首领"
                    continue

                eff = parse_effect_text(_action_text(act))
                other_val = (
                    eff.obtain_relic * 32.0
                    + eff.remove_card * 30.0
                    + eff.upgrade_card * 20.0
                    + eff.heal * 1.5
                )
                scored.append((act, other_val - cost * 0.22 - 4.0))
                reasons[aid] = f"购买商店项目（{cost}金）"

            ranked = sorted(
                scored,
                key=lambda item: (
                    -_safe_float(item[1], -1e5),
                    _safe_int(item[0].get("actionId"), 0),
                ),
            )
            chosen_act = ranked[0][0]
            chosen_aid = _safe_int(chosen_act.get("actionId"), -1)

            if (
                classify_shop_action(chosen_act) == "leave"
                or chosen_act.get("kind") == "shop_leave"
            ):
                self._last_shop_action = None
            else:
                self._shop_action_counts[floor_key] = steps + 1
                self._last_shop_action = (
                    ctx.act_index,
                    ctx.total_floor,
                    self._shop_item_key(chosen_act),
                    ctx.gold,
                )

            return self._choose_scored(
                observation,
                scored,
                summary=reasons.get(chosen_aid, "执行商店最优决策"),
                thinking=f"金币={ctx.gold} 牌库={deck.size} 空药水槽={open_slots}",
            )
        except Exception:
            return safe_fallback_decision(observation, reason="商店决策异常，安全兜底")

    def _shop_item_key(self, action: dict[str, Any]) -> str:
        params = action.get("params") if isinstance(action.get("params"), dict) else {}
        return f"{action.get('handle', '')}:{params.get('entryType', '')}:{params.get('id', '')}:{params.get('cost', '')}"

    # ------------------------------------------------------------------
    # Rest Site Decision Hook
    # ------------------------------------------------------------------

    def decide_rest(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="休息处无合法动作")

            deck = _build_deck_profile(ctx.master_deck)
            has_upgradable = deck.size > deck.upgraded_count + deck.curses
            hp_ratio = ctx.hp_ratio
            missing_hp = max(0, ctx.max_hp - ctx.hp)
            near_boss = (ctx.total_floor % 16) >= 12

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for act in legal_actions:
                aid = _safe_int(act.get("actionId"), -1)
                rtype = classify_rest_action(act)
                text = _action_text(act)
                eff = parse_effect_text(text)

                if rtype in ("heal", "rest"):
                    if hp_ratio < 0.48 or ctx.hp <= 22:
                        s = 95.0 + (1.0 - hp_ratio) * 40.0
                    elif hp_ratio < 0.62 and near_boss:
                        s = 72.0
                    elif hp_ratio < 0.65:
                        s = 50.0
                    elif hp_ratio >= 0.88:
                        s = -10.0
                    else:
                        s = 25.0 + missing_hp * 0.4
                    scored.append((act, s))
                    reasons[aid] = f"篝火休息回血（当前生命{ctx.hp}/{ctx.max_hp}）"
                elif rtype in ("smith", "upgrade"):
                    if not has_upgradable:
                        s = -5.0
                    elif hp_ratio >= 0.62:
                        s = 68.0
                    elif hp_ratio >= 0.50 and not near_boss:
                        s = 58.0
                    else:
                        s = 32.0
                    scored.append((act, s))
                    reasons[aid] = "血量安全，优先锻造升级关键牌"
                elif rtype == "dig":
                    s = 76.0 if hp_ratio >= 0.55 else 38.0
                    scored.append((act, s))
                    reasons[aid] = "挖掘遗物获取永久战力加成"
                elif rtype == "lift":
                    s = 74.0 if hp_ratio >= 0.55 else 36.0
                    scored.append((act, s))
                    reasons[aid] = "举重增加永久力量以放大输出"
                elif rtype in ("toke", "remove"):
                    s = (
                        72.0
                        if (deck.curses > 0 and hp_ratio >= 0.50)
                        else (62.0 if hp_ratio >= 0.58 else 28.0)
                    )
                    scored.append((act, s))
                    reasons[aid] = "精简牌库移除低效牌"
                elif rtype == "recall":
                    s = 40.0 if (ctx.act_index >= 2 and hp_ratio >= 0.70) else 10.0
                    scored.append((act, s))
                    reasons[aid] = "执行回忆动作"
                else:
                    s = (
                        20.0
                        + eff.obtain_relic * 40.0
                        + eff.upgrade_card * 30.0
                        + eff.remove_card * 28.0
                        + (min(eff.heal, missing_hp) * 1.6 if eff.heal > 0 else 0.0)
                        - eff.hp_loss * 2.0
                    )
                    scored.append((act, s))
                    reasons[aid] = f"选择休息处行动（{rtype}）"

            ranked = sorted(
                scored,
                key=lambda item: (
                    -_safe_float(item[1], -1e5),
                    _safe_int(item[0].get("actionId"), 0),
                ),
            )
            chosen_aid = _safe_int(ranked[0][0].get("actionId"), -1)
            return self._choose_scored(
                observation,
                scored,
                summary=reasons.get(chosen_aid, "执行休息处最优选择"),
                thinking=f"HP={hp_ratio:.0%} 可升级={has_upgradable}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="休息处决策异常，安全兜底"
            )

    # ------------------------------------------------------------------
    # Event Decision Hook (Anti-Loop Rule 3)
    # ------------------------------------------------------------------

    def decide_event(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="事件界面无合法动作")

            floor_key = (ctx.act_index, ctx.total_floor)
            floor_steps = self._event_floor_steps.get(floor_key, 0)
            ev_data = ctx.event_data if isinstance(ctx.event_data, dict) else {}
            ev_id = str(ev_data.get("id") or ev_data.get("title") or "event")
            ev_desc = str(
                ev_data.get("renderedDesc") or ev_data.get("description") or ""
            )[:64]
            handles_fp = "|".join(
                str(a.get("handle") or a.get("actionId")) for a in legal_actions[:8]
            )
            stage_fp = f"{ev_id}:{len(ev_desc)}:{ev_desc[:24]}:{handles_fp}"

            deck = _build_deck_profile(ctx.master_deck)
            open_slots = _open_potion_slot_count(ctx)
            missing_hp = max(0, ctx.max_hp - ctx.hp)

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for act in legal_actions:
                aid = _safe_int(act.get("actionId"), -1)
                ckey = f"{act.get('kind')}:{act.get('handle', aid)}"
                repeats = self._event_choice_counts.get(
                    (ctx.act_index, ctx.total_floor, stage_fp, ckey), 0
                )
                text = _action_text(act)
                eff = parse_effect_text(text)
                is_leave = bool(_RE_LEAVE_TEXT.search(text))

                val = 0.0
                if eff.obtain_relic:
                    val += 46.0
                if eff.remove_card:
                    val += 38.0 if deck.curses > 0 else 28.0
                if eff.upgrade_card:
                    val += 25.0
                if eff.transform_card:
                    val += 20.0 if (deck.strikes + deck.defends > 2) else 10.0
                if eff.heal > 0:
                    val += min(eff.heal, missing_hp) * (
                        2.3 if ctx.hp_ratio < 0.6 else 1.3
                    )
                if eff.max_hp_gain > 0:
                    val += eff.max_hp_gain * 3.8
                if eff.gold_gain > 0:
                    val += eff.gold_gain * 0.24
                if eff.obtain_potion and open_slots > 0:
                    val += 14.0
                if eff.obtain_card:
                    val += 9.0 if deck.size < 22 else 2.0

                if eff.hp_loss > 0:
                    if eff.hp_loss >= ctx.hp:
                        val -= 500.0
                    else:
                        hp_pain = (
                            3.2 if (ctx.hp - eff.hp_loss) < ctx.max_hp * 0.35 else 1.75
                        )
                        val -= eff.hp_loss * hp_pain
                if eff.max_hp_loss > 0:
                    val -= eff.max_hp_loss * 3.4
                if eff.gold_loss > 0:
                    if eff.gold_loss > ctx.gold:
                        val -= 120.0
                    else:
                        val -= eff.gold_loss * 0.20
                if eff.curse_risk:
                    val -= 36.0

                if is_leave:
                    val += 2.0
                    if floor_steps >= 6:
                        val += 60.0

                if repeats > 0:
                    val -= 4000.0 * repeats

                scored.append((act, val))
                if repeats > 0:
                    reasons[aid] = "跳过已尝试且未推进的事件选项"
                elif is_leave and val >= 0:
                    reasons[aid] = "稳妥离开或推进当前事件"
                elif eff.obtain_relic:
                    reasons[aid] = "事件高收益：优先获取遗物"
                elif eff.remove_card or eff.upgrade_card:
                    reasons[aid] = "事件优化牌组：优先删牌或升级"
                elif eff.heal > 0:
                    reasons[aid] = "事件回血：补充续航能力"
                else:
                    reasons[aid] = "权衡收益与风险后选择最优事件分支"

            ranked = sorted(
                scored,
                key=lambda item: (
                    -_safe_float(item[1], -1e5),
                    _safe_int(item[0].get("actionId"), 0),
                ),
            )
            chosen_act = ranked[0][0]
            chosen_aid = _safe_int(chosen_act.get("actionId"), -1)
            chosen_ckey = (
                f"{chosen_act.get('kind')}:{chosen_act.get('handle', chosen_aid)}"
            )
            rep_key = (ctx.act_index, ctx.total_floor, stage_fp, chosen_ckey)
            self._event_choice_counts[rep_key] = (
                self._event_choice_counts.get(rep_key, 0) + 1
            )
            self._event_floor_steps[floor_key] = floor_steps + 1

            return self._choose_scored(
                observation,
                scored,
                summary=reasons.get(chosen_aid, "执行事件最优选项"),
                thinking=f"事件={ev_id} HP={ctx.hp}/{ctx.max_hp}",
            )
        except Exception:
            return safe_fallback_decision(observation, reason="事件决策异常，安全兜底")

    # ------------------------------------------------------------------
    # Treasure, Act, and Other Hooks
    # ------------------------------------------------------------------

    def decide_treasure(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="宝箱界面无合法动作")
            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}
            for act in legal_actions:
                aid = _safe_int(act.get("actionId"), -1)
                kind = str(act.get("kind") or "")
                if kind == "treasure_open":
                    scored.append((act, 100.0))
                    reasons[aid] = "开启宝箱获取遗物"
                elif kind in ("reward_take", "act_proceed"):
                    scored.append((act, 60.0))
                    reasons[aid] = "领取宝箱后续奖励"
                else:
                    scored.append((act, 10.0))
                    reasons[aid] = f"执行宝箱界面动作 {kind}"
            ranked = sorted(
                scored,
                key=lambda item: (-item[1], _safe_int(item[0].get("actionId"), 0)),
            )
            chosen_aid = _safe_int(ranked[0][0].get("actionId"), -1)
            return self._choose_scored(
                observation, scored, summary=reasons.get(chosen_aid, "开启宝箱")
            )
        except Exception:
            return safe_fallback_decision(observation, reason="宝箱决策异常，安全兜底")

    def decide_act(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(
                    observation, reason="章节过渡界面无合法动作"
                )
            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}
            for act in legal_actions:
                aid = _safe_int(act.get("actionId"), -1)
                kind = str(act.get("kind") or "")
                if kind == "act_proceed":
                    scored.append((act, 100.0))
                    reasons[aid] = "推进进入下一章节"
                elif kind in ("reward_take", "treasure_open"):
                    scored.append((act, 80.0))
                    reasons[aid] = "先领取章节过渡奖励"
                else:
                    scored.append((act, 20.0))
                    reasons[aid] = f"执行章节动作 {kind}"
            ranked = sorted(
                scored,
                key=lambda item: (-item[1], _safe_int(item[0].get("actionId"), 0)),
            )
            chosen_aid = _safe_int(ranked[0][0].get("actionId"), -1)
            return self._choose_scored(
                observation, scored, summary=reasons.get(chosen_aid, "推进章节")
            )
        except Exception:
            return safe_fallback_decision(observation, reason="章节过渡异常，安全兜底")

    def decide_other(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="未知阶段无合法动作")

            grouped = group_actions(legal_actions)
            if "play_card" in grouped or "end_turn" in grouped:
                return self.decide_combat(observation)
            if "card_take" in grouped:
                return self.decide_card_reward(observation)
            if "map_go" in grouped:
                return self.decide_map(observation)
            if "shop_buy" in grouped or "shop_leave" in grouped:
                return self.decide_shop(observation)
            if "rest_choose" in grouped:
                return self.decide_rest(observation)
            if "event_choose" in grouped:
                return self.decide_event(observation)
            if "reward_take" in grouped or "reward_skip" in grouped:
                return self.decide_reward(observation)

            priority = {
                "treasure_open": 90.0,
                "act_proceed": 85.0,
                "reward_skip": 30.0,
                "shop_leave": 25.0,
            }
            scored: list[tuple[dict[str, Any], float]] = []
            for act in legal_actions:
                kind = str(act.get("kind") or "")
                hkey = (
                    ctx.awaiting,
                    ctx.act_index,
                    ctx.total_floor,
                    f"{kind}:{act.get('handle', '')}",
                )
                repeats = self._other_attempts.get(hkey, 0)
                score = priority.get(kind, 15.0) - repeats * 500.0
                scored.append((act, score))

            ranked = sorted(
                scored,
                key=lambda item: (-item[1], _safe_int(item[0].get("actionId"), 0)),
            )
            chosen = ranked[0][0]
            ckey = (
                ctx.awaiting,
                ctx.act_index,
                ctx.total_floor,
                f"{chosen.get('kind', '')}:{chosen.get('handle', '')}",
            )
            self._other_attempts[ckey] = self._other_attempts.get(ckey, 0) + 1
            return self._choose_scored(
                observation,
                scored,
                summary=f"执行阶段动作：{chosen.get('kind', 'other')}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="通用阶段决策异常，安全兜底"
            )

    # ------------------------------------------------------------------
    # Selection Screen Hook (all 5 screen families)
    # ------------------------------------------------------------------

    def _infer_selection_mode(self, scope: dict[str, Any]) -> str:
        intent = str(classify_selection_intent(scope) or "").lower()
        prompt = str(scope.get("prompt") or "")
        screen = str(scope.get("screen") or "")

        if intent in ("remove", "purge", "delete"):
            return "remove"
        if intent in ("upgrade", "smith"):
            return "upgrade"
        if intent in ("transform",):
            return "transform"
        if intent in ("discard",):
            return "discard"
        if intent in ("exhaust",):
            return "exhaust"
        if intent in ("duplicate", "copy"):
            return "duplicate"
        if intent in ("retain", "keep"):
            return "retain"
        if intent in ("fetch", "retrieve", "draw", "play", "put_on_top"):
            return "fetch"
        if intent in ("add", "choose", "bundle", "obtain"):
            return "add"

        if _RE_SELECTION_REMOVE.search(prompt):
            return "remove"
        if _RE_SELECTION_UPGRADE.search(prompt):
            return "upgrade"
        if _RE_SELECTION_TRANSFORM.search(prompt):
            return "transform"
        if _RE_SELECTION_DISCARD.search(prompt):
            return "discard"
        if _RE_SELECTION_EXHAUST.search(prompt):
            return "exhaust"
        if _RE_SELECTION_DUPLICATE.search(prompt):
            return "duplicate"
        if _RE_SELECTION_RETAIN.search(prompt):
            return "retain"
        if _RE_SELECTION_FETCH.search(prompt):
            return "fetch"
        if screen == "NChooseABundleSelectionScreen":
            return "bundle"
        if screen == "NChooseACardSelectionScreen" or _RE_SELECTION_ADD.search(prompt):
            return "add"
        return "choose"

    def _score_selection_candidate(
        self,
        cand: dict[str, Any],
        mode: str,
        ctx: GameContext,
        deck: DeckProfile,
        unblocked: int,
    ) -> float:
        bundle_cards = cand.get("cards") or cand.get("items")
        if isinstance(bundle_cards, list) and bundle_cards:
            total = 0.0
            for sub in bundle_cards:
                if isinstance(sub, dict):
                    total += self._score_card_for_deck(sub, ctx, deck)
            return total

        feat = parse_card_features(cand)
        desc = str(cand.get("renderedDesc") or cand.get("description") or "")
        base_deck_val = self._score_card_for_deck(cand, ctx, deck)

        if mode == "remove":
            if feat.is_curse_or_status or feat.has_affliction:
                return 200.0
            if _is_starter_strike(cand, feat):
                return (
                    125.0
                    + (8.0 if deck.strikes >= deck.defends else 0.0)
                    - (10.0 if feat.upgraded else 0.0)
                )
            if _is_starter_defend(cand, feat):
                return (
                    118.0
                    + (8.0 if deck.defends > deck.strikes else 0.0)
                    - (10.0 if feat.upgraded else 0.0)
                )
            return 60.0 - base_deck_val

        if mode == "transform":
            if feat.is_curse_or_status or feat.has_affliction:
                return 150.0
            if _is_starter_strike(cand, feat):
                return 120.0 - (12.0 if feat.upgraded else 0.0)
            if _is_starter_defend(cand, feat):
                return 114.0 - (12.0 if feat.upgraded else 0.0)
            return 50.0 - base_deck_val

        if mode == "upgrade":
            if feat.upgraded or feat.is_curse_or_status or feat.unplayable:
                return -100.0
            up_val = base_deck_val
            ctype = feat.card_type.lower()
            if ctype == "power":
                up_val += 16.0
            if (
                feat.is_aoe
                or feat.draw > 0
                or feat.energy_gain > 0
                or feat.star_gain > 0
            ):
                up_val += 10.0
            if feat.apply_vulnerable > 0 or feat.apply_weak > 0:
                up_val += 7.0
            if feat.energy_cost >= 2:
                up_val += 6.0
            if _is_starter_strike(cand, feat) or _is_starter_defend(cand, feat):
                up_val -= 25.0
            return up_val

        if mode == "discard":
            if _RE_ON_DISCARD_BENEFIT.search(desc):
                return 180.0
            if feat.is_curse_or_status or feat.unplayable:
                return 160.0
            if ctx.in_combat:
                unaffordable = (
                    28.0
                    if feat.energy_cost > ctx.energy or feat.star_cost > ctx.stars
                    else 0.0
                )
                if unblocked == 0 and feat.block > 0 and feat.total_damage == 0:
                    return 95.0 + unaffordable
                if (
                    unblocked >= ctx.hp * 0.4
                    and feat.block == 0
                    and feat.apply_weak == 0
                ):
                    return 75.0 + unaffordable - feat.total_damage * 0.5
                return 70.0 + unaffordable - base_deck_val * 0.8
            return 80.0 - base_deck_val

        if mode == "exhaust":
            if _RE_ON_EXHAUST_BENEFIT.search(desc):
                return 190.0
            if feat.is_curse_or_status or feat.unplayable or feat.has_affliction:
                return 175.0
            if _is_starter_strike(cand, feat):
                return 115.0
            if _is_starter_defend(cand, feat):
                return 108.0 if unblocked == 0 else 80.0
            return 60.0 - base_deck_val

        if mode == "retain":
            if feat.is_curse_or_status or feat.unplayable:
                return -100.0
            val = base_deck_val
            if feat.block >= 6:
                val += 14.0
            if feat.energy_cost > ctx.energy:
                val += 12.0
            return val

        if mode == "fetch":
            if feat.is_curse_or_status or feat.unplayable:
                return -100.0
            val = base_deck_val
            if ctx.in_combat:
                if feat.energy_cost <= ctx.energy and feat.star_cost <= ctx.stars:
                    val += 18.0
                if unblocked > 0 and feat.block > 0:
                    val += min(feat.block, unblocked) * 1.8
                if feat.total_damage > 0:
                    val += feat.total_damage * 0.9
                if feat.energy_gain > 0 or feat.draw > 0:
                    val += 10.0
            return val

        return base_deck_val

    def decide_selection(
        self, observation: dict[str, Any], scope: dict[str, Any]
    ) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            candidates = scope.get("candidates") or []
            if not candidates:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=bool(scope.get("cancelable")),
                    prefer_min=True,
                    summary="无可选候选，按规则结束选择",
                )

            mode = self._infer_selection_mode(scope)
            deck = _build_deck_profile(ctx.master_deck)
            player_dict = observation.get("player") or {}
            unblocked = (
                unblocked_damage(player_dict, ctx.living_enemies)
                if ctx.in_combat
                else 0
            )

            scored_cands: list[tuple[int, float]] = []
            for pos, cand in enumerate(candidates):
                if not isinstance(cand, dict):
                    continue
                c_idx = _safe_int(cand.get("index"), pos)
                val = _safe_float(
                    self._score_selection_candidate(cand, mode, ctx, deck, unblocked),
                    0.0,
                )
                scored_cands.append((c_idx, val))

            scored_cands.sort(key=lambda item: (-item[1], item[0]))
            ranked_indices = [idx for idx, _ in scored_cands]

            prefer_min = mode in ("discard", "exhaust")
            if mode == "discard" and scored_cands and scored_cands[0][1] >= 150.0:
                prefer_min = False
            if mode == "exhaust" and scored_cands and scored_cands[0][1] >= 150.0:
                prefer_min = False

            prefer_cancel = False
            if (
                bool(scope.get("cancelable"))
                and mode in ("add", "choose", "bundle")
                and (not scored_cands or scored_cands[0][1] < 0.0)
            ):
                prefer_cancel = True

            mode_labels = {
                "remove": "优先移除诅咒与基础低效牌",
                "transform": "优先转化基础低效牌提升上限",
                "upgrade": "优先升级高收益核心牌",
                "discard": "优先弃置负面牌或本回合冗余牌",
                "exhaust": "优先消耗状态牌与基础牌",
                "retain": "优先保留高价值防御或爆发牌",
                "fetch": "优先检索当前可立即生效的关键牌",
                "duplicate": "优先复制卡组核心强牌",
                "bundle": "选择综合收益最高的卡包组合",
                "add": "选择最契合愚者牌组的候选牌",
                "choose": "按综合价值排序选择最优候选",
            }
            summary = mode_labels.get(mode, "按战术评分完成界面选择")
            if prefer_cancel:
                summary = "所有候选收益为负，取消选择"

            return make_selection_decision(
                scope,
                ranked_indices,
                prefer_cancel=prefer_cancel,
                prefer_min=prefer_min,
                summary=summary,
                thinking=f"screen={scope.get('screen', '')} mode={mode}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="选择界面决策异常，安全兜底"
            )


# ---------------------------------------------------------------------------
# Required Registry Export
# ---------------------------------------------------------------------------

ALGORITHMS = {
    "fool_a0_gemini_4_neon": (
        lambda params: FoolA0Gemini4NeonBot(),
        {
            "display_name": "愚者A0 · Gemini-4-Neon",
            "family": "Fool-A0",
            "color": "#22d3ee",
            "version": "1.0.0",
            "description": "面向愚者A0与歌弓遗物的确定性战术决策机器人，兼顾星辉与能量节奏、歌弓出牌排序、动态牌库构筑、路线风险评估与防死循环状态机。",
        },
    ),
}
