from __future__ import annotations
import random
from collections import Counter
from typing import Any

from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy

from majiang.core.tiles import (
    SUIT_CODES, SUITED_TILE_TYPES, tile_suit, tile_rank,
    is_terminal_or_honor, sort_tiles, count_by_suit,
)
from majiang.core.hand_eval import (
    estimate_shanten, find_waiting_tiles, can_win_hand, is_seven_pairs,
    is_standard_win, enumerate_standard_decompositions, has_missing_suit_tile,
    count_gens,
)
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles, get_active_opponents,
    estimate_sichuan_win_points, evaluate_tenpai_waits,
)


class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_custom"

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}

    # ================= main dispatcher =================

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        try:
            return self._decide(observation)
        except Exception:
            acts = observation.legal_actions
            if not acts:
                raise
            return DecisionResult(action=acts[0], reasoning_summary=None)

    def _decide(self, obs: PlayerObservation) -> DecisionResult:
        if obs.round_id != self._round_id:
            self._round_id = obs.round_id
            self._state = {}

        acts = list(obs.legal_actions)
        if not acts:
            raise RuntimeError("no legal_actions")
        if len(acts) == 1:
            return DecisionResult(action=acts[0], reasoning_summary=None)

        types = {a.action_type for a in acts}

        if ActionType.SWAP_THREE in types:
            return self._decide_swap_three(obs, acts)
        if ActionType.DING_QUE in types:
            return self._decide_ding_que(obs, acts)
        if ActionType.HU in types:
            res = self._decide_hu(obs, acts)
            if res is not None:
                return res

        has_gang = (ActionType.GANG_AN in types or
                    ActionType.GANG_MING in types or
                    ActionType.GANG_BU in types)
        if has_gang:
            res = self._decide_gang(obs, acts)
            if res is not None:
                return res
        if ActionType.PENG in types:
            res = self._decide_peng(obs, acts)
            if res is not None:
                return res
        if ActionType.DISCARD in types:
            return self._decide_discard(obs, acts)

        pass_act = next((a for a in acts if a.action_type == ActionType.PASS), None)
        if pass_act is not None:
            return DecisionResult(action=pass_act, reasoning_summary=None)
        return DecisionResult(action=acts[0], reasoning_summary=None)

    # ================= helpers =================

    def _tile_keep_value(self, tile: str, counter: Counter) -> float:
        try:
            suit = tile_suit(tile)
            rank = tile_rank(tile)
        except ValueError:
            return 0.0
        c = int(counter.get(tile, 0))
        v = 0.0
        if c >= 4:
            v += 10.0
        elif c == 3:
            v += 7.0
        elif c == 2:
            v += 3.5

        def has(r: int) -> bool:
            if 1 <= r <= 9:
                return counter.get(f"{r}{suit}", 0) > 0
            return False

        h_l = has(rank - 1)
        h_r = has(rank + 1)
        if h_l and h_r:
            v += 4.5
        elif h_l and has(rank - 2):
            v += 3.0
        elif h_r and has(rank + 2):
            v += 3.0
        elif h_l or h_r:
            v += 1.5
        elif has(rank - 2) or has(rank + 2):
            v += 0.8
        if rank in (1, 9):
            v -= 0.3
        return v

    def _shape_score(self, hand) -> float:
        counter = Counter(hand)
        score = 0.0
        for t, c in counter.items():
            if c >= 2:
                score += 0.3 * min(c, 3)
        for t in list(counter.keys()):
            try:
                s = tile_suit(t)
                r = tile_rank(t)
            except ValueError:
                continue
            for dr in (1, 2):
                nr = r + dr
                if 1 <= nr <= 9 and f"{nr}{s}" in counter:
                    score += 0.2
        return score

    def _best_current_shanten(self, hand, melds, missing_suit) -> int:
        try:
            if len(hand) % 3 == 2:
                best = 99
                seen = set(hand)
                for t in seen:
                    h = list(hand)
                    try:
                        h.remove(t)
                    except ValueError:
                        continue
                    s = estimate_shanten(h, melds, missing_suit=missing_suit)
                    if s < best:
                        best = s
                if best < 99:
                    return best
                return estimate_shanten(hand, melds, missing_suit=missing_suit)
            return estimate_shanten(hand, melds, missing_suit=missing_suit)
        except Exception:
            return 99

    def _tsumogiri_streak(self, obs: PlayerObservation, p: int) -> int:
        streak = 0
        try:
            recent = list(obs.recent_public_actions[-16:])
        except Exception:
            return 0
        for a in reversed(recent):
            if not isinstance(a, dict):
                return streak
            if a.get("seat") != p:
                break
            typ = a.get("action") or a.get("action_type") or a.get("type") or ""
            typ = str(typ)
            if "discard" in typ:
                if a.get("tsumogiri", False):
                    streak += 1
                else:
                    break
            else:
                break
        return streak

    # ----------- tile danger vs active opponents -----------

    def _tile_danger(self, tile: str, obs: PlayerObservation, visible: Counter) -> float:
        try:
            suit = tile_suit(tile)
            rank = tile_rank(tile)
        except ValueError:
            return 0.0

        active = get_active_opponents(obs)
        active = [p for p in active if p != obs.seat]
        if not active:
            return 0.0

        rem = 4 - int(visible.get(tile, 0))
        if rem <= 0:
            base = 0.3
        elif rem == 1:
            base = 1.5
        else:
            base = 3.0

        rule = obs.rule_context or {}
        ding_que = rule.get("ding_que", {}) or {}
        seat_hand = rule.get("seat_hand_counts", {}) or {}
        wall = int(obs.wall_remaining)

        total = 0.0
        for p in active:
            if ding_que.get(p) == suit:
                continue
            d = base
            pdisc = obs.discards.get(p, []) or []
            if tile in pdisc:
                d *= 0.06
            else:
                for r in (rank - 3, rank + 3):
                    if 1 <= r <= 9 and f"{r}{suit}" in pdisc:
                        d *= 0.65
                        break
                if visible.get(tile, 0) >= 3:
                    d *= 0.5

            threat = 0.0
            pm = obs.melds.get(p, []) or []
            if len(pm) >= 2:
                threat += 0.9
            if len(pm) >= 3:
                threat += 0.5
            hc = int(seat_hand.get(p, 13))
            if hc <= 4:
                threat += 0.8
            if hc <= 2:
                threat += 0.6
            if self._tsumogiri_streak(obs, p) >= 2:
                threat += 0.7
            if wall <= 16:
                threat += 0.7
            if wall == 0:
                threat += 1.2
            total += d + threat
        return total

    # ================= SWAP THREE =================

    def _decide_swap_three(self, obs: PlayerObservation, acts) -> DecisionResult:
        hand = list(obs.hand)
        counter = Counter(hand)
        suit_cnt = {s: 0 for s in SUIT_CODES}
        suit_keep = {s: 0.0 for s in SUIT_CODES}
        for t in hand:
            try:
                s = tile_suit(t)
            except ValueError:
                continue
            suit_cnt[s] += 1
            suit_keep[s] += max(0.1, self._tile_keep_value(t, counter))
        suit_score = {s: suit_cnt[s] * 0.6 + suit_keep[s] for s in SUIT_CODES}
        target = min(SUIT_CODES, key=lambda s: suit_score[s])

        best_act = None
        best_score = None
        limit = 0
        for a in acts:
            if a.action_type != ActionType.SWAP_THREE:
                continue
            ts = list(a.tiles)
            if len(ts) != 3:
                continue
            try:
                total_keep = sum(self._tile_keep_value(t, counter) for t in ts)
                tc = Counter(ts)
                penalty = 0.0
                for t, k in tc.items():
                    if k >= 2:
                        try:
                            if tile_suit(t) != target and counter.get(t, 0) >= k:
                                penalty += 6.0 * (k - 1)
                        except ValueError:
                            pass
                all_target = True
                for t in ts:
                    try:
                        if tile_suit(t) != target:
                            all_target = False
                            break
                    except ValueError:
                        all_target = False
                        break
                bonus = 3.0 if all_target else 0.0
                score = -total_keep + penalty + bonus
            except Exception:
                continue
            if best_score is None or score > best_score:
                best_score = score
                best_act = a
            limit += 1
            if limit >= 600:
                break
        if best_act is None:
            best_act = acts[0]
        return DecisionResult(action=best_act, reasoning_summary=None)

    # ================= DING QUE =================

    def _decide_ding_que(self, obs: PlayerObservation, acts) -> DecisionResult:
        hand = list(obs.hand)
        counter = Counter(hand)
        best_act = None
        best_score = None
        for a in acts:
            if a.action_type != ActionType.DING_QUE:
                continue
            suit = (a.metadata or {}).get("suit")
            if suit not in SUIT_CODES:
                continue
            cnt = 0
            keep = 0.0
            for t in hand:
                try:
                    ts = tile_suit(t)
                except ValueError:
                    continue
                if ts == suit:
                    cnt += 1
                    keep += max(0.1, self._tile_keep_value(t, counter))
            score = cnt * 0.8 + keep
            if best_score is None or score < best_score:
                best_score = score
                best_act = a
        if best_act is None:
            best_act = acts[0]
        return DecisionResult(action=best_act, reasoning_summary=None)

    # ================= HU =================

    def _decide_hu(self, obs: PlayerObservation, acts):
        hu_acts = [a for a in acts if a.action_type == ActionType.HU]
        if not hu_acts:
            return None
        best = hu_acts[0]
        if self._should_take_hu(obs, best):
            return DecisionResult(action=best, reasoning_summary=None)
        pass_act = next((a for a in acts if a.action_type == ActionType.PASS), None)
        if pass_act is not None:
            return DecisionResult(action=pass_act, reasoning_summary=None)
        return DecisionResult(action=best, reasoning_summary=None)

    def _should_take_hu(self, obs: PlayerObservation, act: Action) -> bool:
        meta = act.metadata or {}
        kind = meta.get("win_kind", "dianpao")
        if kind != "dianpao":
            return True
        if meta.get("gang_shang_pao") or meta.get("haidi"):
            return True
        if int(obs.wall_remaining) <= 40:
            return True
        if int(obs.turn_index) > 20:
            return True
        active = get_active_opponents(obs)
        k = sum(1 for p in active if p != obs.seat)
        if k <= 2:
            return True
        points = self._estimate_hu_points(obs, act)
        if points >= 2:
            return True
        if k >= 3 and self._can_afford_pass(obs):
            return False
        return True

    def _estimate_hu_points(self, obs: PlayerObservation, act: Action) -> int:
        try:
            meta = act.metadata or {}
            kind = meta.get("win_kind", "dianpao")
            hand = list(obs.hand)
            if kind in ("dianpao", "rob_gang"):
                if act.tiles:
                    hand = hand + [act.tiles[0]]
            melds = obs.melds.get(obs.seat, []) or []
            info = estimate_sichuan_win_points(
                hand, melds,
                is_zimo=(kind == "zimo"),
                gang_shang_hua=bool(meta.get("gang_shang_hua", False)),
                gang_shang_pao=bool(meta.get("gang_shang_pao", False)),
                rob_gang=(kind == "rob_gang"),
                haidi=(int(obs.wall_remaining) == 0),
                tianhu=bool(meta.get("tianhu", False)),
                dihu=bool(meta.get("dihu", False)),
            )
            return int(info.get("points", 1))
        except Exception:
            return 1

    def _can_afford_pass(self, obs: PlayerObservation) -> bool:
        hand = list(obs.hand)
        if len(hand) % 3 != 1:
            return False
        melds = obs.melds.get(obs.seat, []) or []
        missing_suit = (obs.rule_context or {}).get("ding_que", {}).get(obs.seat)
        try:
            sh = estimate_shanten(hand, melds, missing_suit=missing_suit)
        except Exception:
            return False
        if sh != 0:
            return False
        counter = Counter(hand)
        pairs = sum(1 for c in counter.values() if c >= 2)
        suit_counts = count_by_suit(hand)
        max_suit = max(suit_counts.values()) if suit_counts else 0
        if pairs < 6 and max_suit < 12:
            return False
        try:
            visible = count_visible_public_tiles(obs)
            info = evaluate_tenpai_waits(hand, melds, visible, missing_suit)
            if int(info.get("total_live", 0)) < 4:
                return False
        except Exception:
            return False
        return True

    # ================= GANG =================

    def _decide_gang(self, obs: PlayerObservation, acts):
        hand = list(obs.hand)
        melds = list(obs.melds.get(obs.seat, []) or [])
        missing_suit = (obs.rule_context or {}).get("ding_que", {}).get(obs.seat)
        counter = Counter(hand)
        pairs = sum(1 for c in counter.values() if c >= 2)
        chase_qidui = pairs >= 5
        before_sh = self._best_current_shanten(hand, melds, missing_suit)

        best_act = None
        best_after = None

        for a in acts:
            if a.action_type not in (ActionType.GANG_AN,
                                     ActionType.GANG_MING,
                                     ActionType.GANG_BU):
                continue
            if not a.tiles:
                continue
            t = a.tiles[0]
            try:
                s = tile_suit(t)
            except ValueError:
                continue
            if missing_suit and s == missing_suit:
                continue

            if a.action_type == ActionType.GANG_AN:
                if chase_qidui:
                    continue
                need = 4
                mtype = "gang_an"
            elif a.action_type == ActionType.GANG_MING:
                need = 3
                mtype = "gang_ming"
            else:
                need = 1
                mtype = "gang_bu"

            nh = list(hand)
            removed = 0
            for i in range(len(nh) - 1, -1, -1):
                if nh[i] == t:
                    nh.pop(i)
                    removed += 1
                    if removed >= need:
                        break
            if removed < need:
                continue

            if a.action_type == ActionType.GANG_BU:
                new_melds = []
                found = False
                for m in melds:
                    mt = list(m.get("tiles", []) or [])
                    if (not found and m.get("type") == "peng"
                            and mt and mt[0] == t):
                        new_melds.append({"type": "gang_bu", "tiles": [t, t, t, t]})
                        found = True
                    else:
                        new_melds.append(m)
                if not found:
                    new_melds.append({"type": "gang_bu", "tiles": [t, t, t, t]})
            else:
                new_melds = list(melds) + [{"type": mtype, "tiles": [t, t, t, t]}]

            try:
                after_sh = estimate_shanten(nh, new_melds, missing_suit=missing_suit)
            except Exception:
                continue

            if after_sh > before_sh:
                continue
            if a.action_type == ActionType.GANG_BU and int(obs.wall_remaining) <= 8:
                if after_sh <= 0:
                    continue
            if best_after is None or after_sh < best_after:
                best_after = after_sh
                best_act = a

        if best_act is None:
            return None
        return DecisionResult(action=best_act, reasoning_summary=None)

    # ================= PENG =================

    def _decide_peng(self, obs: PlayerObservation, acts):
        hand = list(obs.hand)
        melds = list(obs.melds.get(obs.seat, []) or [])
        missing_suit = (obs.rule_context or {}).get("ding_que", {}).get(obs.seat)
        counter = Counter(hand)
        pairs = sum(1 for c in counter.values() if c >= 2)
        chase_qidui = pairs >= 5
        before_sh = self._best_current_shanten(hand, melds, missing_suit)

        best_act = None
        best_after = None

        for a in acts:
            if a.action_type != ActionType.PENG:
                continue
            if not a.tiles:
                continue
            t = a.tiles[0]
            try:
                s = tile_suit(t)
            except ValueError:
                continue
            if missing_suit and s == missing_suit:
                continue
            if counter.get(t, 0) < 2:
                continue

            nh = list(hand)
            removed = 0
            for i in range(len(nh) - 1, -1, -1):
                if nh[i] == t:
                    nh.pop(i)
                    removed += 1
                    if removed >= 2:
                        break
            if removed < 2:
                continue

            new_melds = list(melds) + [{"type": "peng", "tiles": [t, t, t]}]
            after_sh = self._best_current_shanten(nh, new_melds, missing_suit)

            if chase_qidui and after_sh > 0:
                continue
            if after_sh <= before_sh:
                if best_after is None or after_sh < best_after:
                    best_after = after_sh
                    best_act = a

        if best_act is None:
            return None
        return DecisionResult(action=best_act, reasoning_summary=None)

    # ================= DISCARD =================

    def _decide_discard(self, obs: PlayerObservation, acts) -> DecisionResult:
        hand = list(obs.hand)
        melds = list(obs.melds.get(obs.seat, []) or [])
        missing_suit = (obs.rule_context or {}).get("ding_que", {}).get(obs.seat)
        wall = int(obs.wall_remaining)

        tile_to_act: dict[str, Action] = {}
        for a in acts:
            if a.action_type != ActionType.DISCARD:
                continue
            if not a.tiles:
                continue
            t = a.tiles[0]
            if t not in tile_to_act:
                tile_to_act[t] = a
        if not tile_to_act:
            return DecisionResult(action=acts[0], reasoning_summary=None)

        counter = Counter(hand)

        # 1) force missing suit discard
        if missing_suit:
            missing_cands = []
            for t, a in tile_to_act.items():
                try:
                    if tile_suit(t) == missing_suit:
                        missing_cands.append((t, a))
                except ValueError:
                    continue
            if missing_cands:
                best_t, best_a = min(
                    missing_cands,
                    key=lambda x: (self._tile_keep_value(x[0], counter), -tile_rank(x[0]))
                )
                return DecisionResult(action=best_a, reasoning_summary=None)

        # 2) shanten for each candidate
        results = []
        for t, a in tile_to_act.items():
            h = list(hand)
            try:
                h.remove(t)
            except ValueError:
                continue
            try:
                sh = estimate_shanten(h, melds, missing_suit=missing_suit)
            except Exception:
                sh = 99
            results.append((sh, t, a, h))
        if not results:
            return DecisionResult(action=acts[0], reasoning_summary=None)

        min_sh = min(r[0] for r in results)
        top = [r for r in results if r[0] == min_sh]

        # narrow candidates
        if len(top) > 6:
            top.sort(key=lambda r: self._tile_keep_value(r[1], counter))
            last_drawn = (obs.rule_context or {}).get("last_drawn_tile")
            head = top[:5]
            if last_drawn and all(r[1] != last_drawn for r in head):
                for r in top:
                    if r[1] == last_drawn:
                        head.append(r)
                        break
            top = head

        try:
            visible = count_visible_public_tiles(obs)
        except Exception:
            visible = Counter()

        # 3) rare safe mode: no tenpai reachable and wall nearly exhausted
        if wall <= 6 and min_sh > 0:
            best_a = None
            best_danger = None
            for sh, t, a, h in top:
                d = self._tile_danger(t, obs, visible)
                if best_danger is None or d < best_danger:
                    best_danger = d
                    best_a = a
            if best_a is not None:
                return DecisionResult(action=best_a, reasoning_summary=None)

        risk_factor = 1.0
        if wall <= 16:
            risk_factor = 1.8
        if wall <= 8:
            risk_factor = 2.6
        if wall == 0:
            risk_factor = 3.5
        pg = (obs.rule_context or {}).get("pending_gang_discard")
        if pg and pg.get("seat") == obs.seat:
            risk_factor *= 1.5

        # tenpai wait info (only when reaching tenpai)
        wait_cache: dict[str, Any] = {}
        if min_sh == 0:
            for r in top:
                try:
                    info = evaluate_tenpai_waits(r[3], melds, visible, missing_suit)
                except Exception:
                    info = None
                wait_cache[r[1]] = info

        best_a = None
        best_score = None
        for sh, t, a, h in top:
            danger = self._tile_danger(t, obs, visible)
            if min_sh == 0:
                info = wait_cache.get(t)
                if info:
                    live = float(info.get("total_live", 0))
                    zimo = float(info.get("expected_zimo_points", 0.0))
                    dian = float(info.get("expected_dianpao_points", 0.0))
                    wait_value = live * 0.3 + zimo * 1.2 + dian * 0.4
                else:
                    wait_value = 0.0
            else:
                wait_value = self._shape_score(h) * 0.15
            try:
                if tile_rank(t) in (1, 9):
                    wait_value += 0.1
            except ValueError:
                pass
            score = wait_value - danger * risk_factor
            if best_score is None or score > best_score:
                best_score = score
                best_a = a

        if best_a is None:
            best_a = acts[0]
        return DecisionResult(action=best_a, reasoning_summary=None)
