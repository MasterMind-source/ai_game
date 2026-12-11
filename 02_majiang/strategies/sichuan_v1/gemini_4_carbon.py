from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.hand_eval import (
    count_gens,
    estimate_shanten,
    find_waiting_tiles,
)
from majiang.core.tiles import (
    SUIT_CODES,
    SUITED_TILE_TYPES,
    count_by_suit,
    tile_rank,
    tile_suit,
)
from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles,
    estimate_sichuan_win_points,
    evaluate_tenpai_waits,
    get_active_opponents,
)


class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_apex_v1"

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}

    def _reset_round_state(self, round_id: str) -> None:
        self._round_id = round_id
        self._state = {
            "opp_tsumogiri_streak": {0: 0, 1: 0, 2: 0, 3: 0},
            "opp_hand_changed_turn": {0: 0, 1: 0, 2: 0, 3: 0},
            "opp_cleared_que": {0: False, 1: False, 2: False, 3: False},
            "seen_action_sig": None,
            "planned_que": None,
        }

    def _update_tracking(self, obs: PlayerObservation) -> None:
        if obs.round_id != self._round_id:
            self._reset_round_state(obs.round_id)

        ding_que: dict[int, str] = obs.rule_context.get("ding_que") or {}
        discards = obs.discards
        for seat in range(4):
            if seat == obs.seat:
                continue
            q = ding_que.get(seat)
            if q and discards.get(seat):
                # Once an opponent discards a non-que tile, their que suit is completely cleared!
                for dt in discards[seat]:
                    if dt != "BACK" and tile_suit(dt) != q:
                        self._state["opp_cleared_que"][seat] = True
                        break

        recent = obs.recent_public_actions
        if recent:
            # Process recent public actions smoothly
            streak = {0: 0, 1: 0, 2: 0, 3: 0}
            for s in range(4):
                streak[s] = self._state["opp_tsumogiri_streak"].get(s, 0)

            # Reconstruct recent streaks from window directly (accurate & fast for <=16 items)
            window_seen = {0: False, 1: False, 2: False, 3: False}
            temp_streak = {0: 0, 1: 0, 2: 0, 3: 0}
            for act in recent:
                s = act.get("seat")
                if s is None or s == obs.seat:
                    continue
                atype = act.get("action_type") or act.get("type")
                if atype in ("discard", ActionType.DISCARD):
                    t = act.get("tile")
                    q = ding_que.get(s)
                    if t and t != "BACK" and q and tile_suit(t) == q:
                        continue
                    window_seen[s] = True
                    if act.get("tsumogiri"):
                        temp_streak[s] += 1
                    else:
                        temp_streak[s] = 0
                        self._state["opp_hand_changed_turn"][s] = obs.turn_index
                elif atype in (
                    "peng",
                    "gang_ming",
                    "gang_an",
                    "gang_bu",
                    ActionType.PENG,
                    ActionType.GANG_MING,
                    ActionType.GANG_AN,
                    ActionType.GANG_BU,
                ):
                    window_seen[s] = True
                    temp_streak[s] = 0
                    self._state["opp_hand_changed_turn"][s] = obs.turn_index
            for s in range(4):
                if window_seen[s]:
                    self._state["opp_tsumogiri_streak"][s] = temp_streak[s]

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        legal = observation.legal_actions
        if not legal:
            raise RuntimeError("No legal actions provided")

        self._update_tracking(observation)

        if len(legal) == 1:
            return DecisionResult(action=legal[0], reasoning_summary=None)

        first_type = legal[0].action_type
        if first_type == ActionType.SWAP_THREE:
            chosen = self._decide_swap_three(observation, legal)
            return DecisionResult(action=chosen, reasoning_summary=None)
        if first_type == ActionType.DING_QUE:
            chosen = self._decide_ding_que(observation, legal)
            return DecisionResult(action=chosen, reasoning_summary=None)

        # Reaction or turn actions (HU / GANG / PENG / DISCARD / PASS)
        hu_actions = [a for a in legal if a.action_type == ActionType.HU]
        if hu_actions:
            chosen = self._decide_hu(observation, hu_actions, legal)
            if chosen is not None:
                return DecisionResult(action=chosen, reasoning_summary=None)

        gang_actions = [
            a
            for a in legal
            if a.action_type in (ActionType.GANG_AN, ActionType.GANG_BU, ActionType.GANG_MING)
        ]
        if gang_actions:
            chosen = self._decide_gang(observation, gang_actions, legal)
            if chosen is not None:
                return DecisionResult(action=chosen, reasoning_summary=None)

        peng_actions = [a for a in legal if a.action_type == ActionType.PENG]
        if peng_actions:
            chosen = self._decide_peng(observation, peng_actions, legal)
            if chosen is not None:
                return DecisionResult(action=chosen, reasoning_summary=None)

        discard_actions = [a for a in legal if a.action_type == ActionType.DISCARD]
        if discard_actions:
            chosen = self._decide_discard(observation, discard_actions)
            return DecisionResult(action=chosen, reasoning_summary=None)

        pass_actions = [a for a in legal if a.action_type == ActionType.PASS]
        if pass_actions:
            return DecisionResult(action=pass_actions[0], reasoning_summary=None)

        return DecisionResult(action=legal[0], reasoning_summary=None)

    # -------------------------------------------------------------------------
    # Suit & Shape Evaluation Helpers
    # -------------------------------------------------------------------------
    def _suit_strength(self, suit_tiles: list[str]) -> float:
        n = len(suit_tiles)
        if n == 0:
            return 0.0
        cnt = Counter(suit_tiles)
        ranks = [0] * 10
        for t, c in cnt.items():
            ranks[tile_rank(t)] = c

        score = n * 10.0
        for r in range(1, 10):
            c = ranks[r]
            if c == 4:
                score += 36.0
            elif c == 3:
                score += 24.0
            elif c == 2:
                score += 11.0
            if c >= 1:
                if 3 <= r <= 7:
                    score += 2.2 * c
                elif r in (2, 8):
                    score += 1.2 * c
                if r <= 8 and ranks[r + 1] >= 1:
                    score += 5.5
                if r <= 7 and ranks[r + 2] >= 1:
                    score += 2.8
                if r <= 7 and ranks[r + 1] >= 1 and ranks[r + 2] >= 1:
                    score += 9.5
        return score

    def _tile_keep_value_in_suit(self, rank: int, ranks: list[int]) -> float:
        c = ranks[rank]
        val = 0.0
        if c >= 4:
            val += 30.0
        elif c == 3:
            val += 20.0
        elif c == 2:
            val += 11.0

        if 3 <= rank <= 7:
            val += 3.5
        elif rank in (2, 8):
            val += 1.8
        else:
            val += 0.4

        if rank > 1 and ranks[rank - 1] > 0:
            val += 4.5
        if rank < 9 and ranks[rank + 1] > 0:
            val += 4.5
        if rank > 2 and ranks[rank - 2] > 0:
            val += 2.0
        if rank < 8 and ranks[rank + 2] > 0:
            val += 2.0
        if (
            (rank >= 3 and ranks[rank - 2] > 0 and ranks[rank - 1] > 0)
            or (2 <= rank <= 8 and ranks[rank - 1] > 0 and ranks[rank + 1] > 0)
            or (rank <= 7 and ranks[rank + 1] > 0 and ranks[rank + 2] > 0)
        ):
            val += 7.0
        return val

    def _gift_danger_of_triple(self, triple: tuple[str, ...]) -> float:
        suits = {tile_suit(t) for t in triple}
        if len(suits) > 1:
            return 0.0
        rs = sorted(tile_rank(t) for t in triple)
        r0, r1, r2 = rs[0], rs[1], rs[2]
        penalty = 0.0
        # Complete triplet or sequence is huge gift to opponent
        if r0 == r1 == r2:
            penalty += 22.0
        elif r0 + 1 == r1 and r1 + 1 == r2:
            penalty += 19.0 + (3.0 if 2 <= r0 <= 5 else 0.0)
        else:
            # Pairs or ryanmen
            if r0 == r1 or r1 == r2:
                mr = r1
                penalty += 9.0 + (2.0 if 3 <= mr <= 7 else 0.0)
            if (r1 - r0 == 1 and 2 <= r0 <= 7) or (r2 - r1 == 1 and 2 <= r1 <= 7):
                penalty += 7.5
            elif r1 - r0 <= 2 or r2 - r1 <= 2:
                penalty += 3.0
        for r in rs:
            if 4 <= r <= 6:
                penalty += 2.4
            elif r in (3, 7):
                penalty += 1.4
            elif r in (2, 8):
                penalty += 0.5
        return penalty

    # -------------------------------------------------------------------------
    # 1. Swap Three Decision
    # -------------------------------------------------------------------------
    def _decide_swap_three(self, obs: PlayerObservation, legal: list[Action]) -> Action:
        hand = list(obs.hand)
        suit_tiles: dict[str, list[str]] = {"W": [], "T": [], "B": []}
        for t in hand:
            suit_tiles[tile_suit(t)].append(t)

        suit_scores = {s: self._suit_strength(suit_tiles[s]) for s in SUIT_CODES}

        # Group legal actions by suit to prune huge combinatorics safely
        by_suit: dict[str, list[Action]] = {}
        for act in legal:
            s = act.metadata.get("suit") or (
                tile_suit(act.tiles[0])
                if len({tile_suit(t) for t in act.tiles}) == 1
                else "MIX"
            )
            by_suit.setdefault(s, []).append(act)

        best_action = legal[0]
        best_val = -1e9

        for s, acts in by_suit.items():
            if s in SUIT_CODES:
                n_s = len(suit_tiles[s])
                other_suits = [os for os in SUIT_CODES if os != s]
                best_other_len = max(len(suit_tiles[os]) for os in other_suits)

                # Base desirability of shedding suit s
                suit_base = -suit_scores[s]
                if n_s == 3:
                    suit_base += 42.0  # Completely empties this suit!
                elif n_s == 4:
                    suit_base += 28.0
                elif n_s == 5:
                    suit_base += 14.0
                elif n_s >= 8:
                    suit_base -= 45.0

                # Flush potential in another suit
                if best_other_len >= 8:
                    suit_base += 25.0
                elif best_other_len == 7:
                    suit_base += 12.0

                # Pre-rank tiles inside suit s to pick top candidate triples fast
                ranks = [0] * 10
                for t in suit_tiles[s]:
                    ranks[tile_rank(t)] += 1
                tile_keep = {
                    t: self._tile_keep_value_in_suit(tile_rank(t), ranks)
                    for t in set(suit_tiles[s])
                }

                # Deduplicate identical tile-multiset actions
                seen_combos: set[tuple[str, ...]] = set()
                scored_acts: list[tuple[float, Action]] = []
                for act in acts:
                    key = tuple(sorted(act.tiles))
                    if key in seen_combos:
                        continue
                    seen_combos.add(key)
                    keep_loss = sum(tile_keep[t] for t in key)
                    gift_pen = self._gift_danger_of_triple(key)
                    quick_score = suit_base - keep_loss * 0.85 - gift_pen * 0.75
                    scored_acts.append((quick_score, act))

                scored_acts.sort(key=lambda x: x[0], reverse=True)
                # Evaluate shanten of remaining 10/11 tiles on top 6 candidates per suit
                for quick_score, act in scored_acts[:6]:
                    rem = list(hand)
                    for t in act.tiles:
                        rem.remove(t)
                    # Pad with a virtual safe meld to evaluate 10/11-tile structure via estimate_shanten
                    rem_counts = count_by_suit(rem)
                    # Planned missing suit after swap
                    cand_missing = min(SUIT_CODES, key=lambda cs: (rem_counts[cs], suit_scores[cs]))
                    sh = estimate_shanten(
                        rem,
                        melds=[{"type": "peng", "tiles": ["1W", "1W", "1W"]}]
                        if cand_missing != "W"
                        else [{"type": "peng", "tiles": ["1T", "1T", "1T"]}],
                        missing_suit=cand_missing,
                        allow_seven_pairs=False,
                    )
                    pairs_cnt = sum(1 for c in Counter(rem).values() if c >= 2)
                    pair_bonus = 18.0 if pairs_cnt >= 5 else (6.0 if pairs_cnt == 4 else 0.0)
                    total_val = quick_score - sh * 16.0 + pair_bonus
                    total_val += self._rng.uniform(-0.01, 0.01)
                    if total_val > best_val:
                        best_val = total_val
                        best_action = act
            else:
                # Mixed-suit swap (rare fallback mode)
                for act in acts[:12]:
                    gift_pen = self._gift_danger_of_triple(act.tiles)
                    val = -50.0 - gift_pen + self._rng.uniform(-0.01, 0.01)
                    if val > best_val:
                        best_val = val
                        best_action = act

        return best_action

    # -------------------------------------------------------------------------
    # 2. Ding Que Decision
    # -------------------------------------------------------------------------
    def _decide_ding_que(self, obs: PlayerObservation, legal: list[Action]) -> Action:
        hand = list(obs.hand)
        suit_tiles: dict[str, list[str]] = {"W": [], "T": [], "B": []}
        for t in hand:
            suit_tiles[tile_suit(t)].append(t)

        swap_info = obs.rule_context.get("my_swap_three")
        given_suits: Counter[str] = Counter()
        if swap_info and swap_info.get("given_tiles"):
            for t in swap_info["given_tiles"]:
                if t != "BACK":
                    given_suits[tile_suit(t)] += 1

        best_act = legal[0]
        best_score = -1e9

        for act in legal:
            q = act.metadata.get("suit")
            if q not in SUIT_CODES:
                continue
            q_tiles = suit_tiles[q]
            n_q = len(q_tiles)
            other_suits = [s for s in SUIT_CODES if s != q]
            max_other = max(len(suit_tiles[s]) for s in other_suits)

            sh = estimate_shanten(hand, None, missing_suit=q)
            q_strength = self._suit_strength(q_tiles)

            # Evaluate structure of non-que tiles directly
            non_q_strength = sum(self._suit_strength(suit_tiles[s]) for s in other_suits)
            gens_kept = sum(
                1 for t, c in Counter(hand).items() if tile_suit(t) != q and c == 4
            )
            trips_kept = sum(
                1 for t, c in Counter(hand).items() if tile_suit(t) != q and c == 3
            )
            pairs_kept = sum(
                1 for t, c in Counter(hand).items() if tile_suit(t) != q and c >= 2
            )

            score = -sh * 28.0 - n_q * 14.5 - q_strength * 0.95 + non_q_strength * 0.65
            score += gens_kept * 22.0 + trips_kept * 9.0
            if pairs_kept >= 5 and n_q <= 2:
                score += 18.0  # Strong seven-pairs potential
            if max_other >= 9 and n_q <= 3:
                score += 16.0  # Qingyise potential
            if n_q == 0:
                score += 18.0
            elif n_q == 1:
                score += 8.0
            elif n_q >= 5:
                score -= (n_q - 4) * 18.0

            # Slight bonus if we already gave opponent tiles of this suit (they may keep it, less clash)
            if given_suits[q] >= 3:
                score += 2.5

            score += self._rng.uniform(-0.01, 0.01)
            if score > best_score:
                best_score = score
                best_act = act

        self._state["planned_que"] = best_act.metadata.get("suit")
        return best_act

    # -------------------------------------------------------------------------
    # 3. Danger & Opponent Reading Engine
    # -------------------------------------------------------------------------
    def _compute_danger_map(
        self, obs: PlayerObservation, visible: Counter[str], active_opps: list[int]
    ) -> tuple[dict[str, float], float]:
        """Returns (tile -> expected danger points loss, total_table_threat)."""
        danger: dict[str, float] = {t: 0.0 for t in SUITED_TILE_TYPES}
        if not active_opps:
            return danger, 0.0

        ding_que: dict[int, str] = obs.rule_context.get("ding_que") or {}
        hand_counts: dict[int, int] = obs.rule_context.get("seat_hand_counts") or {}
        discards = obs.discards
        melds_map = obs.melds
        wall = obs.wall_remaining
        swap_info = obs.rule_context.get("my_swap_three")
        given_to = swap_info.get("given_to") if swap_info else None
        given_suit = None
        if swap_info and swap_info.get("given_tiles"):
            gs = [tile_suit(t) for t in swap_info["given_tiles"] if t != "BACK"]
            if len(gs) == 3 and len(set(gs)) == 1:
                given_suit = gs[0]

        # Track tiles discarded since each opponent's last hand change (genbutsu / same-turn safe)
        recent_safe_after_change: dict[int, set[str]] = {op: set() for op in active_opps}
        for op in active_opps:
            if discards.get(op):
                for dt in discards[op]:
                    if dt != "BACK":
                        recent_safe_after_change[op].add(dt)

        # Also check recent public actions: if an opponent just passed or discarded after someone else's discard
        recent = obs.recent_public_actions or []
        for idx in range(len(recent) - 1, -1, -1):
            ev = recent[idx]
            s = ev.get("seat")
            atype = ev.get("action_type") or ev.get("type")
            t = ev.get("tile")
            if atype in ("discard", ActionType.DISCARD) and t and t != "BACK":
                # Any opponent who acted after this without hu/change has some safety info,
                # at minimum their own discards are 100% genbutsu against them.
                if s in recent_safe_after_change:
                    recent_safe_after_change[s].add(t)

        total_threat = 0.0

        for op in active_opps:
            op_que = ding_que.get(op)
            op_discards = [t for t in (discards.get(op) or []) if t != "BACK"]
            op_melds = melds_map.get(op) or []
            n_melds = len(op_melds)
            h_cnt = hand_counts.get(op, 13 - 3 * n_melds)
            cleared_que = self._state["opp_cleared_que"].get(op, False)
            streak = self._state["opp_tsumogiri_streak"].get(op, 0)

            # Estimate tenpai probability
            if not cleared_que and len(op_discards) < 5 and n_melds == 0:
                p_tenpai = 0.04
            else:
                base_p = 0.12 + min(0.45, len(op_discards) * 0.042)
                if cleared_que:
                    base_p += 0.14
                if n_melds == 2:
                    base_p += 0.15
                elif n_melds == 3:
                    base_p += 0.30
                elif n_melds >= 4 or h_cnt == 1:
                    base_p = 0.92
                if streak >= 2 and cleared_que:
                    base_p += min(0.24, streak * 0.07)
                if wall <= 12:
                    base_p += 0.12
                if wall <= 4:
                    base_p += 0.10
                p_tenpai = min(0.95, base_p)

            # Detect opponent big hand archetype (Flush / Toitoi / Jingoudiao / SevenPairs)
            meld_suits: set[str] = set()
            opp_gang_cnt = 0
            for m in op_melds:
                mtype = m.get("type", "")
                if "gang" in mtype:
                    opp_gang_cnt += 1
                mtiles = m.get("tiles") or []
                for mt in mtiles:
                    if mt != "BACK":
                        meld_suits.add(tile_suit(mt))
                        break

            # Non-que discards by suit
            non_que_disc_suits: Counter[str] = Counter()
            for dt in op_discards:
                ds = tile_suit(dt)
                if ds != op_que:
                    non_que_disc_suits[ds] += 1

            # Flush suspicion
            flush_suit: str | None = None
            candidate_suits = [s for s in SUIT_CODES if s != op_que]
            if len(meld_suits) == 1:
                ms = next(iter(meld_suits))
                other_s = [s for s in candidate_suits if s != ms]
                other_disc = other_s[0] if other_s else None
                if n_melds >= 2 and non_que_disc_suits[ms] <= 2:
                    flush_suit = ms
                elif n_melds == 1 and other_disc and non_que_disc_suits[other_disc] >= 4 and non_que_disc_suits[ms] == 0:
                    flush_suit = ms
            elif n_melds == 0 and len(candidate_suits) == 2:
                s0, s1 = candidate_suits[0], candidate_suits[1]
                if non_que_disc_suits[s0] >= 5 and non_que_disc_suits[s1] == 0:
                    flush_suit = s1
                elif non_que_disc_suits[s1] >= 5 and non_que_disc_suits[s0] == 0:
                    flush_suit = s0

            # Expected fan if dealing in to this opponent
            est_fan = 0.4 + opp_gang_cnt * 0.95
            if flush_suit is not None:
                est_fan += 1.85
            if h_cnt == 1 or n_melds >= 4:
                est_fan += 1.8  # Jin gou diao + toitoi
            elif n_melds >= 2:
                est_fan += 0.75  # Likely toitoi
            elif n_melds == 0 and len(op_discards) >= 7:
                est_fan += 0.65  # Possible seven pairs / roots

            if wall == 0:
                est_fan += 1.0  # Haidi pao +1 fan!

            pending_gang = obs.rule_context.get("pending_gang_discard")
            call_transfer = 0.0
            if pending_gang and pending_gang.get("seat") == obs.seat:
                est_fan += 1.0  # Gang shang pao +1 fan!
                call_transfer = float(pending_gang.get("call_transfer_amount", 0))

            est_points = min(16.0, float(2.0 ** min(4.0, est_fan))) + call_transfer
            opp_threat = p_tenpai * est_points
            total_threat += opp_threat

            op_genbutsu = recent_safe_after_change[op]

            for t in SUITED_TILE_TYPES:
                if visible[t] >= 4:
                    continue
                s = tile_suit(t)
                if op_que and s == op_que:
                    continue  # 100% safe against this opponent!
                if t in op_genbutsu:
                    # Genbutsu is almost always safe (small residual risk if they changed hand later)
                    danger[t] += opp_threat * 0.008
                    continue

                r = tile_rank(t)
                # Base wait probability multiplier
                w_prob = 0.075

                # Suit bias
                if flush_suit is not None:
                    if s == flush_suit:
                        w_prob *= 2.35
                    else:
                        w_prob *= 0.22
                elif given_to == op and given_suit == s and non_que_disc_suits[s] <= 1:
                    w_prob *= 1.25

                if h_cnt == 1 or n_melds >= 4:
                    # Single tile wait (tanki): live count and honor/terminal preference
                    live_c = 4 - visible[t]
                    w_prob = 0.045 * live_c * (1.25 if r in (1, 2, 5, 8, 9) else 0.9)
                elif n_melds >= 2:
                    # Heavy melds -> shanpon / tanki + ryanmen mix
                    live_c = 4 - visible[t]
                    if live_c == 0:
                        w_prob = 0.0
                    elif live_c == 1:
                        w_prob *= 0.65
                    elif live_c >= 2:
                        w_prob *= 1.20
                        if r in (2, 5, 8):
                            w_prob *= 1.22  # Jiangdui bonus danger!
                else:
                    # Standard / seven-pairs waits: suji & kabe (wall) analysis
                    # Ryanmen centrality
                    if 4 <= r <= 6:
                        w_prob *= 1.38
                    elif r in (3, 7):
                        w_prob *= 1.22
                    elif r in (2, 8):
                        w_prob *= 0.92
                    else:
                        w_prob *= 0.62

                    # Suji check against opponent's own discards
                    left_suji_safe = r >= 4 and f"{r - 3}{s}" in op_genbutsu
                    right_suji_safe = r <= 6 and f"{r + 3}{s}" in op_genbutsu
                    if 4 <= r <= 6:
                        if left_suji_safe and right_suji_safe:
                            w_prob *= 0.42  # Naka-suji!
                        elif left_suji_safe or right_suji_safe:
                            w_prob *= 0.68  # Kata-suji
                    elif r in (1, 2, 3) and right_suji_safe:
                        w_prob *= 0.48
                    elif r in (7, 8, 9) and left_suji_safe:
                        w_prob *= 0.48

                    # Kabe (no-chance / one-chance wall)
                    def vcnt(rk: int) -> int:
                        return visible[f"{rk}{s}"]

                    if r == 1 and (vcnt(2) == 4 or vcnt(3) == 4):
                        w_prob *= 0.35
                    elif r == 2 and vcnt(3) == 4:
                        w_prob *= 0.40
                    elif r == 9 and (vcnt(8) == 4 or vcnt(7) == 4):
                        w_prob *= 0.35
                    elif r == 8 and vcnt(7) == 4:
                        w_prob *= 0.40
                    elif 3 <= r <= 7:
                        left_blocked = vcnt(r - 1) == 4 or vcnt(r - 2) == 4
                        right_blocked = vcnt(r + 1) == 4 or vcnt(r + 2) == 4
                        if left_blocked and right_blocked:
                            w_prob *= 0.38
                        elif left_blocked or right_blocked:
                            w_prob *= 0.68

                danger[t] += opp_threat * w_prob

        return danger, total_threat

    # -------------------------------------------------------------------------
    # 4. HU Decision (Expected Score Maximization & Strategic Pass-Hu)
    # -------------------------------------------------------------------------
    def _decide_hu(
        self, obs: PlayerObservation, hu_actions: list[Action], legal: list[Action]
    ) -> Action | None:
        my_melds = obs.melds.get(obs.seat) or []
        active_opps = get_active_opponents(obs)
        k_opps = max(1, len(active_opps))
        wall = obs.wall_remaining
        pending_gang = obs.rule_context.get("pending_gang_discard")

        best_hu = hu_actions[0]
        best_gain = -1e9
        best_win_kind = "dianpao"

        for act in hu_actions:
            win_kind = (act.metadata or {}).get("win_kind", "dianpao")
            is_zimo = win_kind == "zimo"
            rob_gang = win_kind == "rob_gang"

            if is_zimo:
                full_hand = list(obs.hand)
            else:
                full_hand = list(obs.hand)
                if act.tiles:
                    full_hand.append(act.tiles[0])

            gang_shang_hua = is_zimo and (
                pending_gang is not None and pending_gang.get("seat") == obs.seat
            )
            gang_shang_pao = (not is_zimo) and (not rob_gang) and (pending_gang is not None)
            haidi = wall == 0

            res = estimate_sichuan_win_points(
                full_hand,
                my_melds,
                is_zimo=is_zimo,
                gang_shang_hua=gang_shang_hua,
                gang_shang_pao=gang_shang_pao,
                rob_gang=rob_gang,
                haidi=haidi,
            )
            pts = float(res["points"])
            if is_zimo:
                gain = pts * k_opps
            else:
                gain = pts
                if gang_shang_pao and pending_gang:
                    gain += float(pending_gang.get("call_transfer_amount", 0))

            if gain > best_gain:
                best_gain = gain
                best_hu = act
                best_win_kind = win_kind

        # Zimo, rob_gang, gang_shang_pao, haidi, late game, or 1 opponent left -> ALWAYS HU!
        has_pass = any(a.action_type == ActionType.PASS for a in legal)
        if not has_pass:
            return best_hu

        if (
            best_win_kind in ("zimo", "rob_gang")
            or pending_gang is not None
            or wall <= 22
            or k_opps == 1
            or best_gain >= 4.0
        ):
            return best_hu

        # Strategic Pass-Hu check: ONLY when best_gain <= 2 (0-fan or 1-fan ron) AND early/mid game AND >=2 opponents
        ding_que = (obs.rule_context.get("ding_que") or {}).get(obs.seat)
        visible = count_visible_public_tiles(obs)
        # On ron reaction, obs.hand has 3n+1 tiles!
        if len(obs.hand) % 3 == 1:
            tenpai_info = evaluate_tenpai_waits(obs.hand, my_melds, visible, missing_suit=ding_que)
            total_live = tenpai_info["total_live"]
            exp_zimo_pts = tenpai_info["expected_zimo_points"]
            max_ron_pts = tenpai_info["max_dianpao_points"]

            # Estimate zimo total payout across k_opps active opponents
            zimo_total_payout = exp_zimo_pts * k_opps

            # Case A: Asymmetric high/low wait (e.g. 1-fan/0-fan ron vs 8/16-pt wait or massive zimo EV)
            # Passing locks hu for 1 round, so require huge live count & ample wall
            if (
                best_gain == 1.0
                and k_opps == 3
                and wall >= 32
                and total_live >= 6
                and zimo_total_payout >= 12.0
            ):
                # Also verify table isn't super dangerous
                _, total_threat = self._compute_danger_map(obs, visible, active_opps)
                if total_threat < 5.5:
                    return next(a for a in legal if a.action_type == ActionType.PASS)

            if (
                best_gain <= 2.0
                and k_opps >= 2
                and wall >= 28
                and total_live >= 5
                and max_ron_pts >= 8
                and zimo_total_payout >= best_gain * 5.5
            ):
                _, total_threat = self._compute_danger_map(obs, visible, active_opps)
                if total_threat < 4.5:
                    return next(a for a in legal if a.action_type == ActionType.PASS)

        return best_hu

    # -------------------------------------------------------------------------
    # 5. GANG Decision (AnGang / BuGang / MingGang)
    # -------------------------------------------------------------------------
    def _decide_gang(
        self, obs: PlayerObservation, gang_actions: list[Action], legal: list[Action]
    ) -> Action | None:
        ding_que = (obs.rule_context.get("ding_que") or {}).get(obs.seat)
        my_melds = obs.melds.get(obs.seat) or []
        active_opps = get_active_opponents(obs)
        k_opps = len(active_opps)
        wall = obs.wall_remaining
        pass_act = next((a for a in legal if a.action_type == ActionType.PASS), None)
        has_discard = any(a.action_type == ActionType.DISCARD for a in legal)

        if k_opps == 0 or wall == 0:
            # Cannot draw replacement tile if wall == 0 (engine usually blocks, safe guard)
            return pass_act

        visible = count_visible_public_tiles(obs)
        danger_map, total_threat = self._compute_danger_map(obs, visible, active_opps)

        # Still holding missing suit tiles? Clear missing suit first unless gang is completely free
        has_que_in_hand = bool(ding_que and any(tile_suit(t) == ding_que for t in obs.hand))

        best_gang: Action | None = None
        best_net_ev = 0.0

        for act in gang_actions:
            t = act.tiles[0]
            if ding_que and tile_suit(t) == ding_que:
                continue

            atype = act.action_type
            sim_hand = list(obs.hand)
            sim_melds = [dict(m) for m in my_melds]

            if atype == ActionType.GANG_AN:
                # Current hand is 3n+2
                sh_before = self._best_discard_shanten(sim_hand, sim_melds, ding_que)
                for _ in range(4):
                    sim_hand.remove(t)
                sim_melds.append({"type": "gang_an", "tiles": [t, t, t, t]})
                # After gang, sim_hand is 3n-1 (i.e. 3m+1 waiting for replacement draw!)
                sh_after = estimate_shanten(sim_hand, sim_melds, missing_suit=ding_que)

                imm_rain = 2.0 * k_opps
                # Refund risk if wall is low and we aren't tenpai!
                if wall <= 12 and sh_after >= 1:
                    imm_rain *= 0.25
                elif wall <= 6 and sh_after >= 1:
                    imm_rain = -2.0

                sh_delta = sh_after - sh_before
                # Note: keeping 4 in hand already counts 1 root (+1 fan), so AnGang mainly gives +2*k rain + extra draw + gang_shang_hua chance,
                # at the cost of locking 4 tiles and permanently losing 7-pairs/sequence flexibility!
                net_ev = imm_rain + 1.2 - sh_delta * 9.5
                if sh_before == 0 and sh_after > 0:
                    # Breaking tenpai late in the game is terrible (chajiao + tax refund!)
                    if wall <= 24:
                        net_ev -= 18.0
                    else:
                        net_ev -= 6.0
                if has_que_in_hand and sh_delta > 0:
                    net_ev -= 8.0

                if net_ev > best_net_ev:
                    best_net_ev = net_ev
                    best_gang = act

            elif atype == ActionType.GANG_BU:
                # Current hand is 3n+2
                sh_before = self._best_discard_shanten(sim_hand, sim_melds, ding_que)
                sim_hand.remove(t)
                replaced = False
                for m in sim_melds:
                    if m.get("type") == "peng" and m.get("tiles") and m["tiles"][0] == t:
                        m["type"] = "gang_bu"
                        m["tiles"] = [t, t, t, t]
                        replaced = True
                        break
                if not replaced:
                    sim_melds.append({"type": "gang_bu", "tiles": [t, t, t, t]})

                sh_after = estimate_shanten(sim_hand, sim_melds, missing_suit=ding_que)
                imm_wind = 1.0 * k_opps
                if wall <= 10 and sh_after >= 1:
                    imm_wind *= 0.2

                # Rob-gang risk! (In Sichuan, rob-gang gets +1 fan!)
                rob_risk = danger_map.get(t, 0.0) * 1.45
                sh_delta = sh_after - sh_before
                # BuGang ALSO adds +1 fan (root) which we didn't have when holding only 1 in hand + peng!
                fan_bonus = 2.8 if sh_after <= 1 else 1.2

                net_ev = imm_wind + fan_bonus - rob_risk - sh_delta * 9.0
                if sh_before == 0 and sh_after > 0 and wall <= 24:
                    net_ev -= 16.0

                if net_ev > best_net_ev:
                    best_net_ev = net_ev
                    best_gang = act

            elif atype == ActionType.GANG_MING:
                # Current hand is 3n+1 (reaction to opponent discard)
                sh_before = estimate_shanten(sim_hand, sim_melds, missing_suit=ding_que)
                for _ in range(3):
                    sim_hand.remove(t)
                sim_melds.append({"type": "gang_ming", "tiles": [t, t, t, t]})
                sh_after = estimate_shanten(sim_hand, sim_melds, missing_suit=ding_que)

                imm_pts = 2.0  # Direct +2 from discarder
                if wall <= 10 and sh_after >= 1:
                    imm_pts = 0.3

                sh_delta = sh_after - sh_before
                # MingGang adds +1 fan (from 3 tiles to 4 tiles = +1 root!) + free draw
                fan_bonus = 3.2 if sh_after <= 1 else 1.4
                # Danger penalty: if we gang, after drawing we might have to discard under pending_gang_discard (GangShangPao + Call Transfer!)
                gsp_risk = total_threat * 0.18 if sh_after >= 1 else total_threat * 0.08

                net_ev = imm_pts + fan_bonus - sh_delta * 10.5 - gsp_risk
                if sh_before == 0 and sh_after > 0:
                    net_ev -= 14.0
                if has_que_in_hand and wall <= 20:
                    net_ev -= 6.0

                if net_ev > best_net_ev:
                    best_net_ev = net_ev
                    best_gang = act

        if best_gang is not None and best_net_ev > 0.35:
            return best_gang

        if has_discard:
            return None  # Fall through to _decide_discard!
        return pass_act

    # -------------------------------------------------------------------------
    # 6. PENG Decision
    # -------------------------------------------------------------------------
    def _decide_peng(
        self, obs: PlayerObservation, peng_actions: list[Action], legal: list[Action]
    ) -> Action | None:
        pass_act = next((a for a in legal if a.action_type == ActionType.PASS), None)
        act = peng_actions[0]
        t = act.tiles[0]
        ding_que = (obs.rule_context.get("ding_que") or {}).get(obs.seat)
        if ding_que and tile_suit(t) == ding_que:
            return pass_act

        hand = list(obs.hand)  # 3n+1
        my_melds = obs.melds.get(obs.seat) or []
        wall = obs.wall_remaining
        active_opps = get_active_opponents(obs)
        visible = count_visible_public_tiles(obs)
        danger_map, total_threat = self._compute_danger_map(obs, visible, active_opps)

        cnt_in_hand = hand.count(t)
        # Never peng if we hold 3 copies in hand (destroys 1 root + an-gang/ming-gang potential!) unless desperate last tiles
        if cnt_in_hand >= 3 and wall > 10:
            return pass_act

        sh_before = estimate_shanten(hand, my_melds, missing_suit=ding_que)
        # Check if hand is strong seven-pairs candidate before opening melds
        if len(my_melds) == 0:
            sh_7p = estimate_shanten(
                hand, None, missing_suit=ding_que, allow_seven_pairs=True
            )
            pairs_n = sum(
                1 for tile_k, c in Counter(hand).items() if tile_suit(tile_k) != ding_que and c >= 2
            )
            if pairs_n >= 5 and sh_7p <= 1:
                return pass_act  # Protect 2-fan / 3-fan Seven Pairs!

        sim_hand = list(hand)
        sim_hand.remove(t)
        sim_hand.remove(t)
        sim_melds = [dict(m) for m in my_melds] + [{"type": "peng", "tiles": [t, t, t]}]

        # After PENG, sim_hand has 3n-1 (= 3m+2) tiles; we MUST discard 1 tile!
        # Mandatory missing-suit discard rule applies right after PENG too!
        que_discards = [x for x in set(sim_hand) if ding_que and tile_suit(x) == ding_que]
        cand_discards = que_discards if que_discards else sorted(set(sim_hand))

        best_after_sh = 99
        best_after_eval = -1e9

        # Detect our high-fan direction (Qingyise / Toitoi / JinGouDiao)
        non_que_tiles = [x for x in hand if tile_suit(x) != ding_que]
        suit_cnts = count_by_suit(non_que_tiles)
        for m in sim_melds:
            mt = (m.get("tiles") or ["BACK"])[0]
            if mt != "BACK":
                suit_cnts[tile_suit(mt)] += 3
        dominant_suit = max(SUIT_CODES, key=lambda s: suit_cnts[s])
        is_flush_push = (
            tile_suit(t) == dominant_suit
            and suit_cnts[dominant_suit] >= 10
            and all(
                (m.get("tiles") or ["BACK"])[0] == "BACK"
                or tile_suit(m["tiles"][0]) == dominant_suit
                for m in sim_melds
            )
        )
        pair_plus_melds = len(sim_melds) + sum(
            1 for tile_k, c in Counter(sim_hand).items() if tile_suit(tile_k) != ding_que and c >= 2
        )
        is_toitoi_push = pair_plus_melds >= 4

        for d in cand_discards:
            rem = list(sim_hand)
            rem.remove(d)
            sh = estimate_shanten(rem, sim_melds, missing_suit=ding_que)
            d_risk = danger_map.get(d, 0.0)
            val = -sh * 14.0 - d_risk * 0.9
            if sh == 0:
                tp = evaluate_tenpai_waits(rem, sim_melds, visible, missing_suit=ding_que)
                val += tp["total_live"] * 2.2 + tp["expected_zimo_points"] * len(active_opps) * 0.8
            else:
                acc_types, acc_live = self._fast_acceptance(rem, sim_melds, sh, ding_que, visible)
                val += acc_live * 0.55 + acc_types * 0.4
            if is_flush_push and tile_suit(d) != dominant_suit:
                val += 5.0
            if sh < best_after_sh or (sh == best_after_sh and val > best_after_eval):
                best_after_sh = sh
                best_after_eval = val

        # Baseline before peng
        before_val = -sh_before * 14.0
        if sh_before == 0:
            tp0 = evaluate_tenpai_waits(hand, my_melds, visible, missing_suit=ding_que)
            before_val += (
                tp0["total_live"] * 2.2 + tp0["expected_zimo_points"] * len(active_opps) * 0.8
            )
        else:
            acc_t0, acc_l0 = self._fast_acceptance(hand, my_melds, sh_before, ding_que, visible)
            before_val += acc_l0 * 0.55 + acc_t0 * 0.4

        # Additional strategic modifiers for PENG
        bonus = 0.0
        if is_flush_push:
            bonus += 6.5
        if is_toitoi_push:
            bonus += 5.5
            if tile_rank(t) in (2, 5, 8):
                bonus += 2.0
        if len(sim_melds) == 4 and best_after_sh == 0:
            bonus += 8.0  # Jin gou diao!

        # Urgent late-game tenpai / tax-protection push
        refund_amt = obs.rule_context.get("my_refundable_gang_amount", 0)
        if best_after_sh < sh_before:
            if best_after_sh == 0 and wall <= 24:
                bonus += 7.5 + refund_amt * 1.2
            elif wall <= 16 and refund_amt > 0:
                bonus += 5.0

        # Penalty for opening hand cheaply on middle tiles (breaks sequences & shrinks hand defense)
        if not is_flush_push and not is_toitoi_push and len(my_melds) == 0:
            bonus -= 3.2
            if 3 <= tile_rank(t) <= 7:
                bonus -= 1.8
        if total_threat > 10.0 and best_after_sh >= 1:
            bonus -= 3.5

        if best_after_sh <= sh_before and (best_after_eval + bonus > before_val + 1.8):
            return act

        # Special case: flush/toitoi same-shanten upgrade with huge fan leap
        if (is_flush_push or is_toitoi_push) and best_after_sh == sh_before and (
            best_after_eval + bonus > before_val + 4.0
        ):
            return act

        return pass_act

    # -------------------------------------------------------------------------
    # 7. DISCARD Decision (Speed x EV x Defense x Endgame)
    # -------------------------------------------------------------------------
    def _best_discard_shanten(
        self, hand_3n2: list[str], melds: list[dict[str, Any]], ding_que: str | None
    ) -> int:
        que_tiles = [t for t in set(hand_3n2) if ding_que and tile_suit(t) == ding_que]
        cands = que_tiles if que_tiles else list(set(hand_3n2))
        best = 99
        for d in cands:
            rem = list(hand_3n2)
            rem.remove(d)
            sh = estimate_shanten(rem, melds, missing_suit=ding_que)
            if sh < best:
                best = sh
        return best

    def _candidate_useful_tiles(
        self, hand_3n1: list[str], ding_que: str | None, visible: Counter[str]
    ) -> list[str]:
        """Fast neighborhood filter (±2 rank in non-missing suits with >0 live copies)."""
        cand_set: set[str] = set()
        for t in set(hand_3n1):
            s = tile_suit(t)
            if s == ding_que:
                continue
            r = tile_rank(t)
            for nr in range(max(1, r - 2), min(9, r + 2) + 1):
                nt = f"{nr}{s}"
                if visible[nt] < 4:
                    cand_set.add(nt)
        return sorted(cand_set)

    def _fast_acceptance(
        self,
        hand_3n1: list[str],
        melds: list[dict[str, Any]],
        cur_sh: int,
        ding_que: str | None,
        visible: Counter[str],
    ) -> tuple[int, int]:
        """Returns (num_improving_tile_types, total_live_improving_tiles) for 3n+1 hand."""
        if cur_sh <= 0:
            waits = find_waiting_tiles(hand_3n1, melds, missing_suit=ding_que)
            live = sum(max(0, 4 - visible[w]) for w in waits)
            return len(waits), live

        cands = self._candidate_useful_tiles(hand_3n1, ding_que, visible)
        types_cnt = 0
        live_cnt = 0
        # To check if drawing `nt` reduces shanten of 3n+1 hand:
        # estimate_shanten works on 3n+2 directly! If estimate_shanten(hand + [nt]) < cur_sh, it improves!
        for nt in cands:
            live = 4 - visible[nt]
            if live <= 0:
                continue
            test_h = hand_3n1 + [nt]
            if estimate_shanten(test_h, melds, missing_suit=ding_que) < cur_sh:
                types_cnt += 1
                live_cnt += live
        return types_cnt, live_cnt

    def _decide_discard(self, obs: PlayerObservation, discard_actions: list[Action]) -> Action:
        # Deduplicate discard actions by tile while preserving original Action reference
        tile_to_act: dict[str, Action] = {}
        for act in discard_actions:
            t = act.tiles[0]
            if t not in tile_to_act:
                tile_to_act[t] = act

        unique_tiles = list(tile_to_act.keys())
        if len(unique_tiles) == 1:
            return tile_to_act[unique_tiles[0]]

        ding_que = (obs.rule_context.get("ding_que") or {}).get(obs.seat)
        hand = list(obs.hand)
        my_melds = obs.melds.get(obs.seat) or []
        visible = count_visible_public_tiles(obs)
        active_opps = get_active_opponents(obs)
        k_opps = len(active_opps)
        wall = obs.wall_remaining
        danger_map, total_threat = self._compute_danger_map(obs, visible, active_opps)

        # Case 1: All legal discards are missing-suit tiles (mandatory que clearing phase)
        if ding_que and all(tile_suit(t) == ding_que for t in unique_tiles):
            # Discard the MOST dangerous que tile FIRST while opponents are less ready,
            # EXCEPT if an opponent is already dangerous right now, discard the SAFEST que tile!
            best_t = unique_tiles[0]
            best_sc = -1e9
            for t in unique_tiles:
                d_val = danger_map.get(t, 0.0)
                r = tile_rank(t)
                centerness = 5 - abs(5 - r)
                if total_threat >= 2.2 or wall <= 28:
                    sc = -d_val * 10.0 - centerness * 0.1
                else:
                    # Early turn (threat low): shed middle que tiles before opponents get tenpai
                    sc = -d_val * 2.5 + centerness * 0.35
                sc += self._rng.uniform(-0.005, 0.005)
                if sc > best_sc:
                    best_sc = sc
                    best_t = t
            return tile_to_act[best_t]

        # Normal discard phase (no missing suit tiles left, or rule allows any)
        pending_gang = obs.rule_context.get("pending_gang_discard")
        is_my_gang_discard = bool(pending_gang and pending_gang.get("seat") == obs.seat)
        refund_amt = obs.rule_context.get("my_refundable_gang_amount", 0)

        # Determine defense weight dynamically
        def_weight = 1.0
        if is_my_gang_discard:
            # Dealing in right after our own gang triggers GangShangPao (+1 fan) + Call Transfer!
            def_weight = 2.15
        elif wall == 0:
            # Haidi pao (+1 fan) vs Chajiao balance!
            def_weight = 1.85
        elif wall <= 8:
            def_weight = 1.40
        elif wall <= 18:
            def_weight = 1.18

        # Precompute high-fan potential of current hand
        suit_totals = count_by_suit(hand)
        meld_suits: set[str] = set()
        for m in my_melds:
            mt = (m.get("tiles") or ["BACK"])[0]
            if mt != "BACK":
                ms = tile_suit(mt)
                suit_totals[ms] += 3
                meld_suits.add(ms)
        valid_suits = [s for s in SUIT_CODES if s != ding_que]
        dom_suit = max(valid_suits, key=lambda s: suit_totals[s]) if valid_suits else "W"
        flush_possible = len(meld_suits) <= 1 and (not meld_suits or dom_suit in meld_suits)
        dom_count = suit_totals[dom_suit]

        # First pass: compute shanten & basic shape score for each candidate discard
        prelim: list[tuple[int, float, str, list[str]]] = []
        min_sh = 99

        for d in unique_tiles:
            rem = list(hand)
            rem.remove(d)
            sh = estimate_shanten(rem, my_melds, missing_suit=ding_que)
            if sh < min_sh:
                min_sh = sh

            # Shape & root preservation heuristics
            gens = count_gens(rem, my_melds)
            cnt_rem = Counter(rem)
            pairs = sum(1 for c in cnt_rem.values() if c >= 2)
            trips = sum(1 for c in cnt_rem.values() if c >= 3)

            shape_sc = gens * 5.2 + trips * 1.8 + pairs * 0.65
            # Central tile connectivity
            for tk, c in cnt_rem.items():
                rk = tile_rank(tk)
                sk = tile_suit(tk)
                if 3 <= rk <= 7:
                    shape_sc += 0.35 * c
                elif rk in (2, 8):
                    shape_sc += 0.15 * c
                if rk <= 8 and cnt_rem[f"{rk + 1}{sk}"] > 0:
                    shape_sc += 0.55
                if rk <= 7 and cnt_rem[f"{rk + 2}{sk}"] > 0:
                    shape_sc += 0.25

            # Qingyise bonus if discarding non-dominant suit when flush is close
            if flush_possible and dom_count >= 10:
                if tile_suit(d) != dom_suit:
                    shape_sc += (dom_count - 9) * 3.2
                else:
                    shape_sc -= 2.0

            d_risk = danger_map.get(d, 0.0)
            quick = -sh * 25.0 + shape_sc - d_risk * def_weight
            prelim.append((sh, quick, d, rem))

        prelim.sort(key=lambda x: (-x[0], x[1]), reverse=True)

        # Select candidates for deep EV evaluation:
        # Include all min_sh candidates, plus top few (min_sh + 1) candidates (for folding, gang-discard safety, or flush upgrade!)
        deep_cands: list[tuple[int, float, str, list[str]]] = []
        sh1_added = 0
        for item in prelim:
            sh = item[0]
            if sh == min_sh:
                deep_cands.append(item)
            elif sh == min_sh + 1 and sh1_added < 5:
                deep_cands.append(item)
                sh1_added += 1
            elif (total_threat >= 8.0 or is_my_gang_discard or wall <= 4) and len(deep_cands) < 8:
                # Also ensure the absolute safest tile in hand is evaluated when danger is extreme!
                deep_cands.append(item)

        # Always add the single safest tile in hand to deep_cands just in case extreme bailout is optimal
        safest_d = min(unique_tiles, key=lambda x: danger_map.get(x, 0.0))
        if all(item[2] != safest_d for item in deep_cands):
            rem_safe = list(hand)
            rem_safe.remove(safest_d)
            sh_safe = estimate_shanten(rem_safe, my_melds, missing_suit=ding_que)
            deep_cands.append((sh_safe, 0.0, safest_d, rem_safe))

        # Estimate Chajiao / Tax Refund penalty of NOT being tenpai at endgame
        not_tenpai_endgame_pen = 0.0
        if wall == 0:
            not_tenpai_endgame_pen = 6.5 * k_opps + float(refund_amt)
        elif wall <= 8:
            not_tenpai_endgame_pen = (3.8 * k_opps + float(refund_amt) * 0.85) * (
                (9 - wall) / 9.0
            )
        elif wall <= 16:
            not_tenpai_endgame_pen = (1.6 * k_opps + float(refund_amt) * 0.5) * (
                (17 - wall) / 17.0
            )

        best_tile = deep_cands[0][2]
        best_ev = -1e9

        # Draw horizon factor (how many draws each player roughly gets before round ends)
        est_my_draws = max(0.0, wall / max(1.0, float(k_opps + 1)))

        for sh, _, d, rem in deep_cands:
            d_risk = danger_map.get(d, 0.0) * def_weight
            gens = count_gens(rem, my_melds)

            if sh == 0:
                # Exact tenpai evaluation!
                tp = evaluate_tenpai_waits(rem, my_melds, visible, missing_suit=ding_que)
                total_live = tp["total_live"]
                exp_ron = tp["expected_dianpao_points"]
                exp_zimo = tp["expected_zimo_points"] * k_opps

                if wall == 0:
                    # Wall is 0: we cannot win anymore after our discard, ONLY avoid Haidi Pao AND keep Tenpai for Chajiao!
                    # Note: in Sichuan Chajiao, Karaten (0 live waits) still counts as structurally tenpai if waiting_tiles non-empty!
                    has_structural_wait = len(tp["waits"]) > 0
                    off_ev = (6.5 * k_opps + float(refund_amt)) if has_structural_wait else 0.0
                    # Plus potential Chajiao payout we collect from non-tenpai opponents!
                    if has_structural_wait:
                        off_ev += tp["max_dianpao_points"] * 0.35 * k_opps
                else:
                    # Probability of winning before round ends scales with total_live and remaining wall
                    win_rate = 1.0 - (max(0.0, 1.0 - total_live / max(18.0, wall + 14.0)) ** max(0.6, est_my_draws * 1.6))
                    # In Sichuan, ~45-55% of tenpai wins are Zimo (higher on wide waits, lower on 1-2 live tiles)
                    zimo_share = 0.52 if total_live >= 5 else 0.42
                    avg_payout = zimo_share * exp_zimo + (1.0 - zimo_share) * exp_ron
                    off_ev = win_rate * avg_payout + 6.5  # Base tenpai value + chajiao immunity
                    if wall <= 16:
                        off_ev += not_tenpai_endgame_pen + tp["max_dianpao_points"] * 0.22 * k_opps
                    if total_live == 0 and wall > 12:
                        # Karaten early/mid game is bad, prefer 1-shanten with real live outs if available
                        off_ev -= 7.5

                ev = off_ev - d_risk

            elif sh == 1:
                # 1-shanten evaluation: acceptance + fan potential + 2-step quality on top candidates
                acc_types, acc_live = self._fast_acceptance(rem, my_melds, 1, ding_que, visible)

                # Estimate hand fan multiplier when completed
                est_fan = float(gens)
                rem_suits = {tile_suit(x) for x in rem} | meld_suits
                if len(rem_suits) == 1:
                    est_fan += 2.0  # Pure Qingyise 1-shanten!
                cnt_r = Counter(rem)
                n_pairs = sum(1 for c in cnt_r.values() if c >= 2)
                n_trips = sum(1 for c in cnt_r.values() if c >= 3)
                if len(my_melds) == 0 and n_pairs >= 5:
                    est_fan += 2.0  # Seven pairs 1-shanten!
                elif len(my_melds) + n_trips >= 3 and n_pairs >= 4:
                    est_fan += 1.0  # Toitoi 1-shanten!

                base_pts = min(16.0, float(2.0 ** min(4.0, est_fan)))
                avg_win_val = 0.5 * (min(16.0, base_pts * 2.0) * k_opps) + 0.5 * base_pts

                reach_prob = min(0.85, (acc_live / 32.0) * min(1.3, est_my_draws / 3.2))
                off_ev = reach_prob * 0.48 * avg_win_val + acc_live * 0.28 + acc_types * 0.20

                if min_sh == 0 and wall <= 16:
                    # Breaking tenpai in endgame incurs chajiao/refund risk unless we re-tenpai quickly
                    off_ev -= not_tenpai_endgame_pen * (1.0 - reach_prob * 0.65)

                ev = off_ev - d_risk

            else:
                # 2+ shanten: prioritize fast shanten advance, flush/seven-pairs potential, roots, and safety
                acc_types, acc_live = self._fast_acceptance(rem, my_melds, sh, ding_que, visible)
                cnt_r = Counter(rem)
                shape_bonus = gens * 3.8
                for tk, c in cnt_r.items():
                    rk = tile_rank(tk)
                    sk = tile_suit(tk)
                    if c >= 2:
                        shape_bonus += 0.9
                    if 3 <= rk <= 7:
                        shape_bonus += 0.3 * c
                    if rk <= 8 and cnt_r[f"{rk + 1}{sk}"] > 0:
                        shape_bonus += 0.45

                if flush_possible and dom_count >= 10 and tile_suit(d) != dom_suit:
                    shape_bonus += (dom_count - 9) * 2.5

                if est_my_draws < sh * 1.4:
                    # Hopeless hand late in round -> pure defense!
                    off_ev = (acc_live * 0.08 + shape_bonus * 0.15) - sh * 2.5
                else:
                    off_ev = acc_live * 0.34 + acc_types * 0.22 + shape_bonus * 0.45 - (sh - min_sh) * 8.5

                ev = off_ev - d_risk

            ev += self._rng.uniform(-0.003, 0.003)
            if ev > best_ev:
                best_ev = ev
                best_tile = d

        return tile_to_act[best_tile]
