from __future__ import annotations
import random
from collections import Counter
from typing import Any
from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy
from majiang.core.tiles import (
    SUIT_CODES, SUITED_TILE_TYPES, tile_suit, tile_rank,
    is_terminal_or_honor, sort_tiles, count_by_suit
)
from majiang.core.hand_eval import (
    estimate_shanten, find_waiting_tiles, can_win_hand,
    is_seven_pairs, enumerate_standard_decompositions,
    has_missing_suit_tile, count_gens
)
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles, get_active_opponents,
    estimate_sichuan_win_points, evaluate_tenpai_waits
)


class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_custom"

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        if observation.round_id != self._round_id:
            self._round_id = observation.round_id
            self._state = {}

        legal = observation.legal_actions
        if len(legal) == 1:
            return DecisionResult(action=legal[0], reasoning_summary=None)

        type_map: dict[ActionType, list[Action]] = {}
        for a in legal:
            type_map.setdefault(a.action_type, []).append(a)

        if ActionType.HU in type_map:
            chosen = self._decide_hu(observation, type_map[ActionType.HU])
            if chosen is not None:
                return DecisionResult(action=chosen, reasoning_summary=None)
            pass_act = self._get_pass(legal)
            if pass_act:
                return DecisionResult(action=pass_act, reasoning_summary=None)

        if ActionType.GANG_AN in type_map:
            chosen = self._decide_gang(observation, type_map[ActionType.GANG_AN], "an")
            if chosen is not None:
                return DecisionResult(action=chosen, reasoning_summary=None)

        if ActionType.GANG_MING in type_map:
            chosen = self._decide_gang(observation, type_map[ActionType.GANG_MING], "ming")
            if chosen is not None:
                return DecisionResult(action=chosen, reasoning_summary=None)

        if ActionType.GANG_BU in type_map:
            chosen = self._decide_gang(observation, type_map[ActionType.GANG_BU], "bu")
            if chosen is not None:
                return DecisionResult(action=chosen, reasoning_summary=None)

        if ActionType.PENG in type_map:
            chosen = self._decide_peng(observation, type_map[ActionType.PENG])
            if chosen is not None:
                return DecisionResult(action=chosen, reasoning_summary=None)

        if ActionType.DING_QUE in type_map:
            chosen = self._decide_ding_que(observation, type_map[ActionType.DING_QUE])
            return DecisionResult(action=chosen, reasoning_summary=None)

        if ActionType.SWAP_THREE in type_map:
            chosen = self._decide_swap_three(observation, type_map[ActionType.SWAP_THREE])
            return DecisionResult(action=chosen, reasoning_summary=None)

        if ActionType.DISCARD in type_map:
            chosen = self._decide_discard(observation, type_map[ActionType.DISCARD])
            return DecisionResult(action=chosen, reasoning_summary=None)

        return DecisionResult(action=self._get_pass(legal) or legal[0], reasoning_summary=None)

    def _get_pass(self, legal: list[Action]) -> Action | None:
        for a in legal:
            if a.action_type == ActionType.PASS:
                return a
        return None

    # ─── SWAP THREE ───────────────────────────────────────────────────────

    def _decide_swap_three(self, obs: PlayerObservation, actions: list[Action]) -> Action:
        hand = list(obs.hand)
        suit_counts = count_by_suit(hand)

        best_action = actions[0]
        best_score = -9999

        for act in actions:
            tiles = list(act.tiles)
            suit_of_tiles = tile_suit(tiles[0])

            remaining = [t for t in hand if t not in tiles]
            rem_counts = count_by_suit(remaining)

            score = 0.0
            # Prefer to remove tiles from the suit we plan to ding-que (fewest tiles)
            score -= rem_counts.get(suit_of_tiles, 0) * 10

            # Check isolation of swapped tiles
            for t in tiles:
                r = tile_rank(t)
                same_suit_remaining = [x for x in remaining if tile_suit(x) == suit_of_tiles]
                has_neighbor = any(abs(tile_rank(x) - r) <= 1 for x in same_suit_remaining)
                if not has_neighbor:
                    score += 3  # isolated tile is good to swap out
                else:
                    score -= 2  # breaking a shape is bad

            # Terminal tiles are generally safe to swap
            for t in tiles:
                if is_terminal_or_honor(t):
                    score += 2

            # After swap, evaluate the new hand's shanten for the two remaining suits
            remaining_copy = [t for t in remaining]
            try:
                sh = estimate_shanten(remaining_copy, allow_seven_pairs=False)
                score -= sh * 5
            except Exception:
                pass

            # Prefer same-suit swap (mode constraint already in actions)
            if act.metadata.get("mode") == "same_suit":
                score += 1

            if score > best_score:
                best_score = score
                best_action = act

        return best_action

    # ─── DING QUE ─────────────────────────────────────────────────────────

    def _decide_ding_que(self, obs: PlayerObservation, actions: list[Action]) -> Action:
        hand = list(obs.hand)
        suit_counts = count_by_suit(hand)

        best_action = actions[0]
        best_score = -9999

        for act in actions:
            suit = act.metadata["suit"]
            score = 0.0

            # Fewer tiles in this suit = better to ding que
            score -= suit_counts.get(suit, 0) * 20

            # Count pairs in this suit (losing pairs is more painful)
            same_suit_tiles = [t for t in hand if tile_suit(t) == suit]
            cnt = Counter(same_suit_tiles)
            pairs_in_suit = sum(1 for v in cnt.values() if v >= 2)
            score -= pairs_in_suit * 5

            # Isolated tiles in other suits (fewer neighbors) reduce that suit's quality
            other_suits = [s for s in SUIT_CODES if s != suit]
            for os_suit in other_suits:
                os_tiles = [t for t in hand if tile_suit(t) == os_suit]
                os_cnt = Counter(os_tiles)
                # Count sequences potential
                seq_potential = 0
                for t in os_tiles:
                    r = tile_rank(t)
                    neighbors = [x for x in os_tiles if x != t and abs(tile_rank(x) - r) == 1]
                    if neighbors:
                        seq_potential += 1
                score += seq_potential * 0.5

            # If we can clear a suit (0 tiles after swap), bonus for qing yi se potential
            if suit_counts.get(suit, 0) == 0:
                score += 30  # Already clear!

            # Check if remaining two suits have good structure
            try:
                # Simulate: evaluate hand quality if we ding this suit
                filtered = [t for t in hand if tile_suit(t) != suit]
                sh = estimate_shanten(filtered, allow_seven_pairs=True)
                score -= sh * 8
                if sh <= 1 and len(filtered) >= 13:
                    score += 10
            except Exception:
                pass

            if score > best_score:
                best_score = score
                best_action = act

        return best_action

    # ─── HU DECISION ──────────────────────────────────────────────────────

    def _decide_hu(self, obs: PlayerObservation, hu_actions: list[Action]) -> Action | None:
        # In blood battle, always take hu unless extremely specific reasons
        # Only consider passing if: very early, 0-fan ping hu, lots of wall remaining,
        # and we're at good shanten with big fan potential
        if len(hu_actions) >= 2:
            # One-炮-multiple-hu: take the best value
            best = None
            best_pts = -1
            for act in hu_actions:
                hand = list(obs.hand)
                win_kind = act.metadata.get("win_kind", "dianpao")
                if win_kind != "zimo":
                    hand.append(act.tiles[0])
                try:
                    pts_info = estimate_sichuan_win_points(
                        hand, obs.melds.get(obs.seat, []),
                        is_zimo=(win_kind == "zimo"),
                        gang_shang_hua=False,
                        gang_shang_pao=(obs.rule_context.get("pending_gang_discard") is not None),
                        rob_gang=(win_kind == "rob_gang"),
                        haidi=(obs.wall_remaining == 0),
                    )
                    pts = pts_info.get("points", 0)
                    if pts > best_pts:
                        best_pts = pts
                        best = act
                except Exception:
                    if best is None:
                        best = act
            return best if best is not None else hu_actions[0]

        act = hu_actions[0]
        win_kind = act.metadata.get("win_kind", "dianpao")

        # Early game pass evaluation: only for dianpao, very early, low value, good hand potential
        if win_kind == "dianpao" and obs.turn_index <= 6 and obs.wall_remaining > 40:
            hand = list(obs.hand) + [act.tiles[0]]
            try:
                pts_info = estimate_sichuan_win_points(
                    hand, obs.melds.get(obs.seat, []),
                    is_zimo=False,
                )
                total_fan = pts_info.get("total_fan", 0)
                points = pts_info.get("points", 0)

                # Only consider passing if it's 0-fan ping hu with very low points
                if total_fan <= 0 and points <= 1:
                    # Check our own hand potential
                    shanten = estimate_shanten(
                        list(obs.hand), obs.melds.get(obs.seat, []),
                        missing_suit=obs.rule_context.get("ding_que", {}).get(obs.seat)
                    )
                    if shanten <= 1:
                        # We're close to tenpai ourselves, consider passing for better hu
                        # But only if we have qing yi se / seven pairs potential
                        suits = count_by_suit(list(obs.hand))
                        missing = obs.rule_context.get("ding_que", {}).get(obs.seat)
                        active_suits = [s for s in SUIT_CODES if s != missing]
                        max_suit_count = max(suits.get(s, 0) for s in active_suits) if active_suits else 0
                        if max_suit_count >= len(obs.hand) - 1:
                            return None  # pass, go for qing yi se
            except Exception:
                pass

        return act

    # ─── GANG DECISION ────────────────────────────────────────────────────

    def _decide_gang(self, obs: PlayerObservation, actions: list[Action], gang_type: str) -> Action | None:
        if gang_type == "bu":
            return self._decide_gang_bu(obs, actions)

        hand = list(obs.hand)
        my_melds = list(obs.melds.get(obs.seat, []))
        missing_suit = obs.rule_context.get("ding_que", {}).get(obs.seat)
        opponents = get_active_opponents(obs)

        best_action = None
        best_score = -9999

        for act in actions:
            tile = act.tiles[0] if act.tiles else None
            if tile == "BACK":
                tile = None

            if gang_type == "an":
                # Remove 4 from hand
                if tile is None:
                    # Find which tile to gang from hand
                    cnt = Counter(hand)
                    candidates = [t for t in cnt if cnt[t] >= 4 and (missing_suit is None or tile_suit(t) != missing_suit)]
                    if not candidates:
                        continue
                    # Evaluate each candidate
                    for c in candidates:
                        new_hand = [t for t in hand if t != c]
                        new_melds = my_melds + [{"type": "gang_an", "tiles": [c, c, c, c]}]
                        sh_before = estimate_shanten(hand, my_melds, missing_suit=missing_suit, allow_seven_pairs=True)
                        sh_after = estimate_shanten(new_hand, new_melds, missing_suit=missing_suit, allow_seven_pairs=False)
                        score = (sh_before - sh_after) * 100
                        # Immediate gain: 2k points
                        score += len(opponents) * 2
                        # Penalty: lose seven pairs potential
                        if sh_before <= 1 and is_seven_pairs(hand, my_melds):
                            score -= 50
                        if score > best_score:
                            best_score = score
                            best_action = act
                else:
                    new_hand = [t for t in hand if t != tile]
                    if len(new_hand) != len(hand) - 4:
                        new_hand = list(hand)
                        for _ in range(4):
                            if tile in new_hand:
                                new_hand.remove(tile)
                    new_melds = my_melds + [{"type": "gang_an", "tiles": [tile, tile, tile, tile]}]
                    sh_before = estimate_shanten(hand, my_melds, missing_suit=missing_suit, allow_seven_pairs=True)
                    sh_after = estimate_shanten(new_hand, new_melds, missing_suit=missing_suit, allow_seven_pairs=False)
                    score = (sh_before - sh_after) * 100
                    score += len(opponents) * 2
                    if sh_before <= 1 and is_seven_pairs(hand, my_melds):
                        score -= 50
                    if score > 0:
                        return act
                    return None

            elif gang_type == "ming":
                # Someone discarded, we have 3 in hand
                if tile is None:
                    continue
                new_hand = list(hand)
                for _ in range(3):
                    if tile in new_hand:
                        new_hand.remove(tile)
                new_melds = my_melds + [{"type": "gang_ming", "tiles": [tile, tile, tile, tile]}]
                sh_before = estimate_shanten(hand, my_melds, missing_suit=missing_suit, allow_seven_pairs=True)
                sh_after = estimate_shanten(new_hand, new_melds, missing_suit=missing_suit, allow_seven_pairs=False)
                score = (sh_before - sh_after) * 100
                score += len(opponents) * 2
                if score > 0:
                    return act
                # If shanten worsens, only gang if immediate gain is high enough
                if sh_after > sh_before and score > sh_after * 50:
                    return act
                return None

        if best_score > 0 and best_action:
            return best_action
        return None

    def _decide_gang_bu(self, obs: PlayerObservation, actions: list[Action]) -> Action | None:
        # Bu gang: add to existing peng meld
        # Immediate gain: k points, but risk of rob gang (hu by opponent on the added tile)
        opponents = get_active_opponents(obs)
        hand = list(obs.hand)
        my_melds = list(obs.melds.get(obs.seat, []))
        missing_suit = obs.rule_context.get("ding_que", {}).get(obs.seat)

        for act in actions:
            tile = act.tiles[0] if act.tiles else None
            if tile is None or tile == "BACK":
                return None

            # Check rob gang risk: can any opponent hu on this tile?
            # Simple check: is tile dangerous based on opponents' melds
            danger = self._tile_danger(tile, obs, count_visible_public_tiles(obs))
            immediate_gain = len(opponents) * 1  # 1 point per active opponent

            # If danger is very high (close to certain hu), skip
            if danger > 0.7:
                return None

            sh_before = estimate_shanten(hand, my_melds, missing_suit=missing_suit)
            if sh_before > 0 and immediate_gain < sh_before * 3:
                return None

            return act
        return None

    # ─── PENG DECISION ────────────────────────────────────────────────────

    def _decide_peng(self, obs: PlayerObservation, actions: list[Action]) -> Action | None:
        hand = list(obs.hand)
        my_melds = list(obs.melds.get(obs.seat, []))
        missing_suit = obs.rule_context.get("ding_que", {}).get(obs.seat)
        opponents = get_active_opponents(obs)

        sh_current = estimate_shanten(hand, my_melds, missing_suit=missing_suit, allow_seven_pairs=True)

        best_action = None
        best_score = -9999

        for act in actions:
            tile = act.tiles[0]
            if tile == "BACK":
                continue
            if missing_suit and tile_suit(tile) == missing_suit:
                continue

            new_hand = list(hand)
            for _ in range(2):
                if tile in new_hand:
                    new_hand.remove(tile)
            new_melds = my_melds + [{"type": "peng", "tiles": [tile, tile, tile]}]

            sh_after = estimate_shanten(new_hand, new_melds, missing_suit=missing_suit, allow_seven_pairs=False)

            score = (sh_current - sh_after) * 200

            # Dui dui hu (all pungs) potential
            cnt_new = Counter(new_hand)
            pairs_new = sum(1 for v in cnt_new.values() if v >= 2)
            triplets_new = sum(1 for v in cnt_new.values() if v >= 3)
            meld_triplets = len([m for m in new_melds if m.get("type") in ("peng", "gang_ming", "gang_an", "gang_bu")])
            pung_count = triplets_new + pairs_new + meld_triplets
            total_melds_needed = 4 - len(new_melds)  # how many more melds needed
            if pung_count >= total_melds_needed + 1:
                score += 30  # Good dui dui hu trajectory

            # Seven pairs penalty: peng breaks a pair, reducing seven pairs count
            if sh_current <= 2:
                pairs_before = sum(1 for v in Counter(hand).values() if v >= 2)
                if pairs_before >= 5:  # Close to seven pairs
                    score -= 40

            # Don't peng if it makes us more exposed (fewer concealed tiles)
            if len(new_melds) >= 3 and sh_after > 0:
                score -= 20  # Kinkou chuu (hook draw) risk / vulnerability

            if score > best_score:
                best_score = score
                best_action = act

        if best_score > 0 and best_action:
            return best_action
        return None

    # ─── DISCARD DECISION ─────────────────────────────────────────────────

    def _decide_discard(self, obs: PlayerObservation, actions: list[Action]) -> Action:
        hand = list(obs.hand)
        my_melds = list(obs.melds.get(obs.seat, []))
        missing_suit = obs.rule_context.get("ding_que", {}).get(obs.seat)
        opponents = get_active_opponents(obs)
        visible = count_visible_public_tiles(obs)

        # Separate into missing-suit tiles (must discard if any) and free tiles
        missing_tiles: list[Action] = []
        free_tiles: list[Action] = []

        for act in actions:
            tile = act.tiles[0] if act.tiles else None
            if tile and missing_suit and tile_suit(tile) == missing_suit:
                missing_tiles.append(act)
            else:
                free_tiles.append(act)

        # If we have missing suit tiles, we MUST discard one
        if missing_tiles:
            return self._choose_missing_discard(missing_tiles, obs, visible)

        # Free discard: evaluate all candidates
        if not free_tiles:
            return actions[0]

        current_shanten = estimate_shanten(hand, my_melds, missing_suit=missing_suit, allow_seven_pairs=True)

        # Determine defense weight based on game state
        defense_weight = self._defense_weight(obs, opponents)
        offense_weight = 1.0 - defense_weight * 0.4

        scored: list[tuple[float, Action]] = []

        for act in free_tiles:
            tile = act.tiles[0] if act.tiles else None
            if tile is None or tile == "BACK":
                scored.append((-9999, act))
                continue

            # Simulate removal
            new_hand = list(hand)
            new_hand.remove(tile)

            # Offense: shanten after discard
            sh_after = estimate_shanten(new_hand, my_melds, missing_suit=missing_suit, allow_seven_pairs=True)
            offense_score = (current_shanten - sh_after) * 500

            if sh_after == 0:
                # Tenpai! Evaluate wait quality
                try:
                    wait_info = evaluate_tenpai_waits(new_hand, my_melds, visible, missing_suit)
                    total_live = wait_info.get("total_live", 0)
                    exp_zimo = wait_info.get("expected_zimo_points", 0)
                    exp_dianpao = wait_info.get("expected_dianpao_points", 0)
                    wait_score = total_live * 30 + exp_zimo * 10 + exp_dianpao * 15
                    offense_score += wait_score
                except Exception:
                    offense_score += 100  # Still good to be tenpai

            elif sh_after == current_shanten:
                # Same shanten, evaluate which keeps more useful tiles
                offense_score += self._tile_usefulness(tile, new_hand, my_melds, missing_suit) * 10
            elif sh_after > current_shanten:
                offense_score -= (sh_after - current_shanten) * 800

            # Fan potential evaluation
            fan_bonus = self._fan_potential(new_hand, my_melds, missing_suit, tile)
            offense_score += fan_bonus * 15

            # Defense: danger of this tile
            danger = self._tile_danger(tile, obs, visible)
            defense_score = (1.0 - danger) * 300

            # Combined score
            final_score = offense_score * offense_weight + defense_score * defense_weight

            scored.append((final_score, act))

        # Pick best
        scored.sort(key=lambda x: -x[0])
        if scored:
            return scored[0][1]
        return actions[0]

    def _choose_missing_discard(self, missing_actions: list[Action], obs: PlayerObservation, visible: Counter) -> Action:
        # Among forced missing-suit discards, prefer the most dangerous tile
        # (get rid of it early while opponents might have already cleared it)
        # Actually prefer SAFEST to discard early? No - we want to discard dangerous ones
        # when fewer opponents can call them. But in Sichuan you can't hu with missing suit
        # tiles yourself, and opponents CAN still peng/gang them.
        # Best strategy: discard in order of decreasing danger (get dangerous ones out first
        # while the field is still early enough for them to be less useful to opponents)
        best = missing_actions[0]
        best_danger = -1
        for act in missing_actions:
            tile = act.tiles[0] if act.tiles else None
            if tile and tile != "BACK":
                d = self._tile_danger(tile, obs, visible)
                if d > best_danger:
                    best_danger = d
                    best = act
        return best

    # ─── DANGER ESTIMATION ────────────────────────────────────────────────

    def _tile_danger(self, tile: str, obs: PlayerObservation, visible: Counter) -> float:
        if tile == "BACK" or tile is None:
            return 0.5

        danger = 0.0
        opponents = get_active_opponents(obs)
        if not opponents:
            return 0.0

        ding_que = obs.rule_context.get("ding_que", {})
        melds = obs.melds
        discards = obs.discards

        for opp_seat in opponents:
            opp_ding = ding_que.get(opp_seat)
            if opp_ding and tile_suit(tile) == opp_ding:
                continue  # Tile in opponent's missing suit: completely safe

            opp_melds = melds.get(opp_seat, [])
            opp_discard_list = discards.get(opp_seat, [])

            # Base danger from meld count (more melds = closer to tenpai)
            meld_count = len(opp_melds)
            if meld_count >= 3:
                base_d = 0.6
            elif meld_count == 2:
                base_d = 0.4
            elif meld_count == 1:
                base_d = 0.2
            else:
                base_d = 0.05

            # Check if tile was already discarded by this opponent (genbutsu = safe)
            if tile in opp_discard_list:
                d = base_d * 0.1  # Very safe
            else:
                # Adjacency danger: if opponent discarded neighboring tiles,
                # they might be waiting on this tile (sujipa)
                rank = tile_rank(tile)
                adj_discarded = 0
                for d_tile in opp_discard_list:
                    if tile_suit(d_tile) == tile_suit(tile):
                        if abs(tile_rank(d_tile) - rank) == 1:
                            adj_discarded += 1
                        elif abs(tile_rank(d_tile) - rank) == 2:
                            adj_discarded += 0.5

                d = base_d * (1.0 - adj_discarded * 0.15)
                if d < 0.02:
                    d = 0.02

            # Wall proximity danger (more tiles remaining = more likely someone has it)
            remaining = max(0, 4 - visible.get(tile, 0))
            if remaining == 0:
                d = 0.0  # Tile is gone, cannot be in anyone's hand

            # Tsumogiri pattern: if opponent recently discarded drawn tiles,
            # they might be in tenpai (danger increases)
            if len(opp_discard_list) >= 2:
                recent = opp_discard_list[-3:]
                if len(recent) >= 2 and all(
                    any(
                        a.get("seat") == opp_seat and a.get("action_type") == "discard" and a.get("tsumogiri")
                        for a in obs.recent_public_actions
                    )
                    for _ in [1]  # simplified check
                ):
                    d *= 1.3

            danger = max(danger, d)

        return min(danger, 1.0)

    # ─── DEFENSE WEIGHT ───────────────────────────────────────────────────

    def _defense_weight(self, obs: PlayerObservation, opponents: list[int]) -> float:
        if not opponents:
            return 0.0

        wall = obs.wall_remaining
        melds = obs.melds
        ding_que = obs.rule_context.get("ding_que", {})

        # Max threat: how many opponents have 3+ melds
        max_threat = 0
        threat_count = 0
        for opp in opponents:
            m = melds.get(opp, [])
            if len(m) >= 3:
                max_threat = max(max_threat, 0.9)
                threat_count += 1
            elif len(m) >= 2:
                max_threat = max(max_threat, 0.5)
                threat_count += 1

        # Late game increases defense
        if wall <= 10:
            base = 0.8
        elif wall <= 20:
            base = 0.55
        elif wall <= 35:
            base = 0.3
        else:
            base = 0.15

        # If we're already tenpai, be more aggressive
        hand = list(obs.hand)
        my_missing = ding_que.get(obs.seat)
        try:
            my_sh = estimate_shanten(hand, melds.get(obs.seat, []), missing_suit=my_missing)
            if my_sh == 0:
                base *= 0.6  # We're winning, less defensive
        except Exception:
            pass

        # Pending gang discard = our own gang after discard window, be VERY careful
        if obs.rule_context.get("pending_gang_discard") is not None:
            if obs.rule_context["pending_gang_discard"].get("seat") == obs.seat:
                base *= 1.5

        return min(base + threat_count * 0.1, 0.95)

    # ─── TILE USEFULNESS ──────────────────────────────────────────────────

    def _tile_usefulness(self, tile: str, new_hand: list[str], melds: list[dict], missing_suit: str | None) -> float:
        """Score how useful it is to KEEP this tile (higher = keep, lower = discard)."""
        if missing_suit and tile_suit(tile) == missing_suit:
            return -5  # Missing suit: useless

        score = 0.0
        rank = tile_rank(tile)
        suit = tile_suit(tile)

        same_suit = [t for t in new_hand if tile_suit(t) == suit]
        cnt = Counter(same_suit)

        # Pairs are valuable
        if cnt.get(tile, 0) >= 2:
            score += 3
        elif cnt.get(tile, 0) >= 1:
            score += 1

        # Connected to other tiles (can form sequences)
        neighbors = sum(1 for t in same_suit if t != tile and abs(tile_rank(t) - rank) <= 2)
        score += neighbors * 0.8

        # Terminal tiles are less flexible
        if rank in (1, 9):
            score -= 1.5

        # Middle tiles (3-7) are more useful for sequences
        if 3 <= rank <= 7:
            score += 0.5

        return score

    # ─── FAN POTENTIAL ────────────────────────────────────────────────────

    def _fan_potential(self, hand: list[str], melds: list[dict], missing_suit: str | None, discard_tile: str) -> float:
        """Estimate fan potential boost/loss from discarding this tile."""
        bonus = 0.0
        suit_counts = count_by_suit(hand)

        # Clear one suit = qing yi se potential
        non_missing = [s for s in SUIT_CODES if s != missing_suit]
        for s in non_missing:
            if suit_counts.get(s, 0) == 0:
                bonus += 20  # Already clear that suit!
            elif suit_counts.get(s, 0) <= 2:
                bonus += 5  # Close to clearing

        # Seven pairs potential
        cnt = Counter(hand)
        pairs = sum(1 for v in cnt.values() if v >= 2)
        meld_count = len(melds)
        if meld_count == 0 and pairs >= 4:
            bonus += 15
        elif meld_count == 0 and pairs >= 3:
            bonus += 5

        # Pairs for dui dui hu
        meld_pungs = sum(1 for m in melds if m.get("type") in ("peng", "gang_ming", "gang_an", "gang_bu"))
        triplets = sum(1 for v in cnt.values() if v >= 3)
        if (meld_pungs + triplets + pairs) >= 4:
            bonus += 10

        # Root count (4 of same tile = +1 fan each)
        roots = sum(1 for v in cnt.values() if v >= 4)
        bonus += roots * 8

        return bonus

    # ─── STATE TRACKING ───────────────────────────────────────────────────

    def _track_state(self, obs: PlayerObservation) -> None:
        """Lightweight state tracking across turns."""
        key = obs.turn_index
        if obs.rule_context.get("last_drawn_tile"):
            self._state.setdefault("draws", []).append(obs.rule_context["last_drawn_tile"])
        # Keep only recent history
        if len(self._state.get("draws", [])) > 20:
            self._state["draws"] = self._state["draws"][-20:]
