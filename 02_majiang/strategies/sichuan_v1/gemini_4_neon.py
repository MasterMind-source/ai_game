from __future__ import annotations

import math
import random
from collections import Counter
from typing import Any

from majiang.core.hand_eval import (
    count_gens,
    estimate_shanten,
    find_waiting_tiles,
    has_missing_suit_tile,
)
from majiang.core.tiles import (
    SUITED_TILE_TYPES,
    SUIT_CODES,
    count_by_suit,
    is_terminal_or_honor,
    sort_tiles,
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

_SUIT_TILES: dict[str, tuple[str, ...]] = {
    s: tuple(f"{r}{s}" for r in range(1, 10)) for s in SUIT_CODES
}

_NEIGHBORS_2: dict[str, tuple[str, ...]] = {}
for _s in SUIT_CODES:
    for _r in range(1, 10):
        _NEIGHBORS_2[f"{_r}{_s}"] = tuple(
            f"{nr}{_s}" for nr in range(max(1, _r - 2), min(9, _r + 2) + 1)
        )

_RANK_BASE_DANGER: tuple[float, ...] = (
    0.0,
    0.72,  # 1
    0.86,  # 2
    1.05,  # 3
    1.16,  # 4
    1.18,  # 5
    1.16,  # 6
    1.05,  # 7
    0.86,  # 8
    0.72,  # 9
)

_JIANG_RANKS: frozenset[int] = frozenset((2, 5, 8))


class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_custom"

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        legal = observation.legal_actions
        if len(legal) == 1:
            return DecisionResult(action=legal[0], reasoning_summary=None)

        if observation.round_id != self._round_id:
            self._round_id = observation.round_id
            self._state = {
                "last_turn_seen": -1,
                "tsumogiri_streak": {0: 0, 1: 0, 2: 0, 3: 0},
                "que_cleared_discards": {0: 0, 1: 0, 2: 0, 3: 0},
            }

        self._update_tracking(observation)

        first_type = legal[0].action_type
        if first_type == ActionType.SWAP_THREE:
            chosen = self._decide_swap_three(observation, legal)
            return DecisionResult(action=chosen, reasoning_summary=None)

        if first_type == ActionType.DING_QUE:
            chosen = self._decide_ding_que(observation, legal)
            return DecisionResult(action=chosen, reasoning_summary=None)

        by_type: dict[ActionType, list[Action]] = {}
        for act in legal:
            by_type.setdefault(act.action_type, []).append(act)

        if ActionType.HU in by_type:
            chosen = self._decide_hu(observation, by_type[ActionType.HU], by_type)
            if chosen is not None:
                return DecisionResult(action=chosen, reasoning_summary=None)

        if ActionType.DISCARD in by_type:
            chosen = self._decide_turn_action(observation, by_type)
            return DecisionResult(action=chosen, reasoning_summary=None)

        if ActionType.GANG_MING in by_type or ActionType.PENG in by_type:
            chosen = self._decide_call_response(observation, by_type)
            return DecisionResult(action=chosen, reasoning_summary=None)

        if ActionType.PASS in by_type:
            return DecisionResult(action=by_type[ActionType.PASS][0], reasoning_summary=None)

        return DecisionResult(action=legal[0], reasoning_summary=None)

    def _update_tracking(self, obs: PlayerObservation) -> None:
        ding_que: dict[int, str] = obs.rule_context.get("ding_que") or {}
        if not ding_que:
            return

        last_seen = self._state.get("last_turn_seen", -1)
        streaks: dict[int, int] = self._state["tsumogiri_streak"]
        cleared: dict[int, int] = self._state["que_cleared_discards"]

        for ev in obs.recent_public_actions:
            t_idx = ev.get("turn_index")
            if isinstance(t_idx, int):
                if t_idx <= last_seen:
                    continue
                last_seen = t_idx
            ev_seat = ev.get("seat")
            if not isinstance(ev_seat, int) or ev_seat == obs.seat:
                continue
            ev_type = ev.get("action_type") or ev.get("type")
            if ev_type in ("discard", "DISCARD", ActionType.DISCARD):
                tile = ev.get("tile")
                if not isinstance(tile, str) or tile == "BACK":
                    continue
                opp_que = ding_que.get(ev_seat)
                if opp_que and tile_suit(tile) == opp_que:
                    cleared[ev_seat] = 0
                    streaks[ev_seat] = 0
                else:
                    cleared[ev_seat] = cleared.get(ev_seat, 0) + 1
                    if ev.get("tsumogiri"):
                        streaks[ev_seat] = streaks.get(ev_seat, 0) + 1
                    else:
                        streaks[ev_seat] = 0
            elif ev_type in ("peng", "PENG", "gang_ming", "GANG_MING", "gang_an", "GANG_AN", "gang_bu", "GANG_BU"):
                streaks[ev_seat] = 0

        self._state["last_turn_seen"] = last_seen

    # ------------------------------------------------------------------
    # 1. 换三张
    # ------------------------------------------------------------------
    def _decide_swap_three(self, obs: PlayerObservation, legal: list[Action]) -> Action:
        hand = list(obs.hand)
        suit_counts = count_by_suit(hand)
        hand_cnt = Counter(hand)

        # 去重相同三张组合
        unique_acts: list[tuple[tuple[str, ...], Action]] = []
        seen_keys: set[tuple[str, ...]] = set()
        for act in legal:
            key = tuple(sorted(act.tiles))
            if key not in seen_keys:
                seen_keys.add(key)
                unique_acts.append((key, act))

        # 若候选过多，先用轻量启发式预筛
        if len(unique_acts) > 36:
            scored_pre: list[tuple[float, tuple[str, ...], Action]] = []
            for key, act in unique_acts:
                s_val = self._quick_swap_pre_score(key, suit_counts, hand_cnt)
                scored_pre.append((s_val, key, act))
            scored_pre.sort(key=lambda x: x[0], reverse=True)
            candidates = [(k, a) for _, k, a in scored_pre[:28]]
        else:
            candidates = unique_acts

        best_score = -1e18
        best_act = legal[0]

        for key, act in candidates:
            rem = list(hand)
            for t in key:
                rem.remove(t)
            score = self._evaluate_swap_candidate(rem, key)
            score += self._rng.random() * 1e-6
            if score > best_score:
                best_score = score
                best_act = act

        return best_act

    def _quick_swap_pre_score(
        self,
        removed: tuple[str, ...],
        suit_counts: dict[str, int],
        hand_cnt: Counter[str],
    ) -> float:
        suits_in_rem = {tile_suit(t) for t in removed}
        score = 0.0
        if len(suits_in_rem) == 1:
            s = next(iter(suits_in_rem))
            cnt = suit_counts[s]
            if cnt == 3:
                score += 45.0
            elif cnt == 4:
                score += 32.0
            elif cnt == 5:
                score += 12.0
            else:
                score -= (cnt - 5) * 6.0

        # 优先换孤张、边张，避免拆刻/拆对
        rem_cnt = Counter(removed)
        for t, c in rem_cnt.items():
            r = tile_rank(t)
            if r in (1, 9):
                score += 4.5 * c
            elif r in (2, 8):
                score += 2.2 * c
            else:
                score -= 1.5 * c
            if hand_cnt[t] >= 3:
                score -= 10.0 * c
            elif hand_cnt[t] == 2 and c == 1:
                score -= 5.0
            elif hand_cnt[t] == 2 and c == 2:
                score -= 8.0
        return score

    def _evaluate_swap_candidate(self, rem: list[str], removed: tuple[str, ...]) -> float:
        rem_by_suit = count_by_suit(rem)
        suit_vals = {s: self._suit_structure_value(rem, s) for s in SUIT_CODES}

        # 枚举换完后最可能定缺的花色，取最优期望
        best_after_que = -1e18
        for q in SUIT_CODES:
            q_cnt = rem_by_suit[q]
            other_suits = [s for s in SUIT_CODES if s != q]
            keep_val = suit_vals[other_suits[0]] + suit_vals[other_suits[1]]
            # 缺门张数越少越好，0张最佳
            que_penalty = q_cnt * 13.5 + (6.0 if q_cnt >= 2 else 0.0)
            if q_cnt == 0:
                que_penalty -= 10.0

            # 清一色潜质
            max_other = max(rem_by_suit[other_suits[0]], rem_by_suit[other_suits[1]])
            flush_bonus = 0.0
            if max_other >= 8:
                flush_bonus = 18.0 + (max_other - 8) * 9.0
            elif max_other == 7:
                flush_bonus = 8.0

            # 暗七对潜质
            rem_cnt = Counter(t for t in rem if tile_suit(t) != q)
            pairs = sum(v // 2 for v in rem_cnt.values())
            gens = sum(1 for v in rem_cnt.values() if v == 4)
            seven_bonus = 0.0
            if pairs >= 4:
                seven_bonus = (pairs - 3) * 8.0 + gens * 6.0

            val = keep_val - que_penalty + flush_bonus + seven_bonus
            if val > best_after_que:
                best_after_que = val

        # 喂牌惩罚：尽量不送整套连张/对子/刻子给对手
        feed_penalty = 0.0
        rem_c = Counter(removed)
        if len(rem_c) == 1:
            feed_penalty += 14.0  # 送刻子
        elif len(rem_c) == 2:
            feed_penalty += 5.5   # 送对子
        else:
            suits = [tile_suit(t) for t in removed]
            if suits[0] == suits[1] == suits[2]:
                ranks = sorted(tile_rank(t) for t in removed)
                if ranks[1] == ranks[0] + 1 and ranks[2] == ranks[1] + 1:
                    feed_penalty += 12.0  # 送顺子
                    if ranks[0] >= 3 and ranks[2] <= 7:
                        feed_penalty += 5.0
                elif ranks[1] - ranks[0] <= 2 and ranks[2] - ranks[1] <= 2:
                    feed_penalty += 4.5
            for t in removed:
                r = tile_rank(t)
                if 4 <= r <= 6:
                    feed_penalty += 2.2
                elif r in (3, 7):
                    feed_penalty += 1.2

        return best_after_que - feed_penalty

    def _suit_structure_value(self, tiles: list[str], suit: str) -> float:
        counts = [0] * 10
        total = 0
        for t in tiles:
            if tile_suit(t) == suit:
                counts[tile_rank(t)] += 1
                total += 1
        if total == 0:
            return 0.0

        val = total * 2.5
        # 统计根/刻子/对子
        for r in range(1, 10):
            c = counts[r]
            if c == 4:
                val += 24.0
            elif c == 3:
                val += 15.0
            elif c == 2:
                val += 7.5 if 2 <= r <= 8 else 6.0
            if c >= 1:
                if 3 <= r <= 7:
                    val += 1.6 * c
                elif r in (2, 8):
                    val += 0.7 * c

        # 统计顺子与搭子联系
        for r in range(1, 8):
            seq = min(counts[r], counts[r + 1], counts[r + 2])
            if seq > 0:
                val += 11.5 * seq
        for r in range(1, 9):
            if counts[r] > 0 and counts[r + 1] > 0:
                val += 4.2 if (2 <= r <= 7) else 2.2
        for r in range(1, 8):
            if counts[r] > 0 and counts[r + 2] > 0:
                val += 2.0

        return val

    # ------------------------------------------------------------------
    # 2. 定缺
    # ------------------------------------------------------------------
    def _decide_ding_que(self, obs: PlayerObservation, legal: list[Action]) -> Action:
        hand = list(obs.hand)
        suit_counts = count_by_suit(hand)
        suit_vals = {s: self._suit_structure_value(hand, s) for s in SUIT_CODES}

        best_score = -1e18
        best_act = legal[0]

        for act in legal:
            q = act.metadata.get("suit")
            if q not in SUIT_CODES:
                continue

            sh = estimate_shanten(hand, None, missing_suit=q)
            q_cnt = suit_counts[q]
            other = [s for s in SUIT_CODES if s != q]
            keep_val = suit_vals[other[0]] + suit_vals[other[1]]

            # 向听是最核心指标
            score = -sh * 28.0 + keep_val * 0.9 - q_cnt * 12.0 - suit_vals[q] * 0.55

            # 清一色潜质加分
            max_other = max(suit_counts[other[0]], suit_counts[other[1]])
            if max_other >= 9:
                score += 24.0 + (max_other - 9) * 10.0
            elif max_other == 8:
                score += 12.0

            # 保留根与暗七对潜质
            non_q_cnt = Counter(t for t in hand if tile_suit(t) != q)
            gens = sum(1 for v in non_q_cnt.values() if v == 4)
            pairs = sum(v // 2 for v in non_q_cnt.values())
            score += gens * 10.0
            if pairs >= 5:
                score += (pairs - 4) * 9.0

            # 换三张若刚换出某门且现在张数最少，略微偏好
            score += self._rng.random() * 1e-6
            if score > best_score:
                best_score = score
                best_act = act

        return best_act

    # ------------------------------------------------------------------
    # 3. 胡牌决策
    # ------------------------------------------------------------------
    def _decide_hu(
        self,
        obs: PlayerObservation,
        hu_actions: list[Action],
        by_type: dict[ActionType, list[Action]],
    ) -> Action | None:
        hu_act = hu_actions[0]
        win_kind = hu_act.metadata.get("win_kind", "zimo")

        # 自摸与抢杠直接胡
        if win_kind in ("zimo", "rob_gang"):
            return hu_act

        # 若没有 PASS 选项，必须胡
        if ActionType.PASS not in by_type:
            return hu_act

        my_melds = list(obs.melds.get(obs.seat, []))
        full_hand = list(obs.hand) + list(hu_act.tiles)
        pending_gang = obs.rule_context.get("pending_gang_discard")
        gang_shang_pao = pending_gang is not None
        haidi = obs.wall_remaining == 0

        # 杠上炮或海底炮直接胡（额外加番 + 呼叫转移）
        if gang_shang_pao or haidi:
            return hu_act

        win_info = estimate_sichuan_win_points(
            full_hand,
            my_melds,
            is_zimo=False,
            gang_shang_pao=False,
            haidi=False,
        )
        pts = int(win_info.get("points", 1))

        active_opps = get_active_opponents(obs)
        k = len(active_opps)
        wall = obs.wall_remaining

        # 仅在早中巡、多活跃对手、极低分点炮时审慎考虑过胡
        if pts >= 2 or k <= 1 or wall < 22:
            return hu_act

        # 此时 pts == 1 (0番平胡点炮), k >= 2, wall >= 22
        if len(obs.hand) % 3 != 1:
            return hu_act

        my_que = (obs.rule_context.get("ding_que") or {}).get(obs.seat)
        visible = count_visible_public_tiles(obs)
        waits_info = evaluate_tenpai_waits(list(obs.hand), my_melds, visible, my_que)
        total_live = int(waits_info.get("total_live", 0))
        exp_zimo = float(waits_info.get("expected_zimo_points", 2.0))
        max_dp = int(waits_info.get("max_dianpao_points", 1))

        # 评估对手威胁：若有对手明显高威胁（已听大牌），不冒风险直接胡
        opp_threats, _ = self._assess_opponents(obs, visible)
        max_threat = max(opp_threats.values()) if opp_threats else 0.0
        if max_threat >= 0.85:
            return hu_act

        # 过胡门槛：宽口且自摸/高番期望显著超越 1 分点炮
        if k == 3 and wall >= 28 and total_live >= 5 and exp_zimo * k >= 6.0:
            return None
        if k >= 2 and wall >= 24 and total_live >= 6 and (max_dp >= 4 or exp_zimo * k >= 7.5):
            return None

        return hu_act

    # ------------------------------------------------------------------
    # 4. 对手威胁与单牌危险度模型
    # ------------------------------------------------------------------
    def _assess_opponents(
        self,
        obs: PlayerObservation,
        visible: Counter[str],
    ) -> tuple[dict[int, float], dict[int, dict[str, Any]]]:
        active_opps = get_active_opponents(obs)
        ding_que: dict[int, str] = obs.rule_context.get("ding_que") or {}
        seat_hand_counts: dict[int, int] = obs.rule_context.get("seat_hand_counts") or {}
        wall = obs.wall_remaining
        streaks: dict[int, int] = self._state.get("tsumogiri_streak", {})
        cleared: dict[int, int] = self._state.get("que_cleared_discards", {})
        swap_info = obs.rule_context.get("my_swap_three")

        threats: dict[int, float] = {}
        profiles: dict[int, dict[str, Any]] = {}

        # 基础巡目系数
        wall_factor = max(0.0, min(1.0, (52 - wall) / 48.0))

        for opp in active_opps:
            opp_melds = obs.melds.get(opp, [])
            opp_discards = obs.discards.get(opp, [])
            opp_que = ding_que.get(opp)
            n_melds = len(opp_melds)
            h_cnt = seat_hand_counts.get(opp, 13 - 3 * n_melds)

            # 1) 听牌概率 / 威胁度
            threat = 0.12 + 0.38 * wall_factor
            if n_melds == 1:
                threat += 0.12
            elif n_melds == 2:
                threat += 0.30
            elif n_melds == 3:
                threat += 0.55
            elif n_melds >= 4 or h_cnt <= 1:
                threat += 1.05

            # 清缺判断
            que_still_discarded_recently = False
            if opp_que and opp_discards:
                recent_tail = opp_discards[-3:]
                if any(tile_suit(t) == opp_que for t in recent_tail):
                    que_still_discarded_recently = True

            if que_still_discarded_recently:
                threat *= 0.55
            else:
                c_num = cleared.get(opp, 0)
                if c_num >= 4:
                    threat += 0.15
                st = streaks.get(opp, 0)
                if st >= 2:
                    threat += 0.25 + min(0.30, (st - 2) * 0.12)

            threat = min(1.65, threat)

            # 2) 潜在番型特征（清一色 / 对对胡 / 杠数）
            meld_suits: list[str] = []
            gang_count = 0
            peng_count = 0
            for m in opp_melds:
                m_type = m.get("type", "")
                if "gang" in m_type:
                    gang_count += 1
                elif m_type == "peng":
                    peng_count += 1
                for mt in m.get("tiles", ()):
                    if isinstance(mt, str) and mt != "BACK":
                        meld_suits.append(tile_suit(mt))
                        break

            # 检测染手（清一色）
            flush_suit: str | None = None
            non_que_discards = [t for t in opp_discards if not opp_que or tile_suit(t) != opp_que]
            disc_suit_cnt = count_by_suit(non_que_discards)
            candidate_suits = [s for s in SUIT_CODES if s != opp_que]

            if len(candidate_suits) == 2:
                s1, s2 = candidate_suits[0], candidate_suits[1]
                # 如果所有公开副露都是同一门，且另一门弃牌显著多
                if meld_suits and all(ms == meld_suits[0] for ms in meld_suits):
                    ms = meld_suits[0]
                    other_s = s2 if ms == s1 else s1
                    if (len(meld_suits) >= 2 and disc_suit_cnt[other_s] >= 2) or (
                        disc_suit_cnt[other_s] >= 4 and disc_suit_cnt[ms] <= 1
                    ):
                        flush_suit = ms
                elif len(non_que_discards) >= 5:
                    if disc_suit_cnt[s1] >= 4 and disc_suit_cnt[s2] == 0:
                        flush_suit = s2
                    elif disc_suit_cnt[s2] >= 4 and disc_suit_cnt[s1] == 0:
                        flush_suit = s1

            # 番型倍率
            fan_mult = 1.0 + 0.45 * gang_count
            if n_melds >= 3 or (peng_count + gang_count >= 2):
                fan_mult += 0.40
            if h_cnt <= 1:
                fan_mult += 0.55
            if wall == 0:
                fan_mult *= 1.55

            # 换三张给对方的花色
            given_suit: str | None = None
            if swap_info and swap_info.get("given_to") == opp:
                gt = swap_info.get("given_tiles") or ()
                if gt and isinstance(gt[0], str) and gt[0] != "BACK":
                    gs = tile_suit(gt[0])
                    if gs != opp_que:
                        given_suit = gs

            # 弃牌集合与筋牌信息
            disc_set = set(opp_discards)

            threats[opp] = threat
            profiles[opp] = {
                "que": opp_que,
                "flush_suit": flush_suit,
                "fan_mult": fan_mult,
                "disc_set": disc_set,
                "n_melds": n_melds,
                "h_cnt": h_cnt,
                "given_suit": given_suit,
            }

        return threats, profiles

    def _compute_tile_danger_map(
        self,
        obs: PlayerObservation,
        tiles_to_eval: set[str],
        visible: Counter[str],
        threats: dict[int, float],
        profiles: dict[int, dict[str, Any]],
    ) -> dict[str, float]:
        # 公共可见牌（不含己方暗手）用于判断生张
        my_hand_cnt = Counter(obs.hand)
        danger_map: dict[str, float] = {}

        for t in tiles_to_eval:
            s = tile_suit(t)
            r = tile_rank(t)
            vis_t = visible[t]
            pub_vis_t = vis_t - my_hand_cnt[t]

            # 壁牌检测（只查同花色相邻关键张是否见4）
            wall_discount = 1.0
            if r == 1:
                if visible[f"2{s}"] >= 4:
                    wall_discount = 0.48
                elif visible[f"3{s}"] >= 4:
                    wall_discount = 0.65
            elif r == 2:
                if visible[f"3{s}"] >= 4:
                    wall_discount = 0.60
                elif visible[f"4{s}"] >= 4 and visible[f"1{s}"] >= 4:
                    wall_discount = 0.65
            elif r == 9:
                if visible[f"8{s}"] >= 4:
                    wall_discount = 0.48
                elif visible[f"7{s}"] >= 4:
                    wall_discount = 0.65
            elif r == 8:
                if visible[f"7{s}"] >= 4:
                    wall_discount = 0.60
                elif visible[f"6{s}"] >= 4 and visible[f"9{s}"] >= 4:
                    wall_discount = 0.65
            elif r == 3 and visible[f"4{s}"] >= 4:
                wall_discount = 0.78
            elif r == 7 and visible[f"6{s}"] >= 4:
                wall_discount = 0.78

            total_d = 0.0
            for opp, threat in threats.items():
                prof = profiles[opp]
                if s == prof["que"]:
                    continue  # 缺门绝对安全

                disc_set: set[str] = prof["disc_set"]
                if t in disc_set:
                    # 现物极安全
                    total_d += threat * prof["fan_mult"] * 0.03
                    continue

                base = _RANK_BASE_DANGER[r] * wall_discount

                # 筋牌折扣
                suji_mult = 1.0
                if r == 1 and f"4{s}" in disc_set:
                    suji_mult = 0.68
                elif r == 2 and f"5{s}" in disc_set:
                    suji_mult = 0.70
                elif r == 3 and f"6{s}" in disc_set:
                    suji_mult = 0.72
                elif r == 4:
                    if f"1{s}" in disc_set and f"7{s}" in disc_set:
                        suji_mult = 0.65
                    elif f"1{s}" in disc_set or f"7{s}" in disc_set:
                        suji_mult = 0.85
                elif r == 5:
                    if f"2{s}" in disc_set and f"8{s}" in disc_set:
                        suji_mult = 0.65
                    elif f"2{s}" in disc_set or f"8{s}" in disc_set:
                        suji_mult = 0.85
                elif r == 6:
                    if f"3{s}" in disc_set and f"9{s}" in disc_set:
                        suji_mult = 0.65
                    elif f"3{s}" in disc_set or f"9{s}" in disc_set:
                        suji_mult = 0.85
                elif r == 7 and f"4{s}" in disc_set:
                    suji_mult = 0.72
                elif r == 8 and f"5{s}" in disc_set:
                    suji_mult = 0.70
                elif r == 9 and f"6{s}" in disc_set:
                    suji_mult = 0.68

                # 对对胡/金钩钓特征下，筋牌与边张折扣减弱，生张风险大增
                if prof["n_melds"] >= 2 or prof["h_cnt"] <= 4:
                    suji_mult = 0.5 + 0.5 * suji_mult
                    if pub_vis_t == 0:
                        base *= 1.40
                    elif vis_t >= 3:
                        base *= 0.62
                else:
                    if pub_vis_t == 0 and obs.wall_remaining <= 34:
                        base *= 1.22
                    elif vis_t >= 3:
                        base *= 0.72

                # 染手（清一色）加权
                flush_suit = prof["flush_suit"]
                flush_mult = 1.0
                if flush_suit is not None:
                    if s == flush_suit:
                        flush_mult = 2.35
                    else:
                        flush_mult = 0.25

                if prof["given_suit"] == s:
                    base *= 1.12

                total_d += threat * prof["fan_mult"] * base * suji_mult * flush_mult

            danger_map[t] = total_d

        return danger_map

    # ------------------------------------------------------------------
    # 5. 回合内决策（暗杠 / 补杠 / 出牌）
    # ------------------------------------------------------------------
    def _decide_turn_action(
        self,
        obs: PlayerObservation,
        by_type: dict[ActionType, list[Action]],
    ) -> Action:
        discard_actions = by_type[ActionType.DISCARD]
        gang_actions = by_type.get(ActionType.GANG_AN, []) + by_type.get(ActionType.GANG_BU, [])

        visible = count_visible_public_tiles(obs)
        threats, profiles = self._assess_opponents(obs, visible)

        best_discard_act, best_discard_meta = self._decide_discard(
            obs, discard_actions, visible, threats, profiles
        )

        if not gang_actions:
            return best_discard_act

        chosen_gang = self._decide_self_gang(
            obs, gang_actions, best_discard_meta, visible, threats, profiles
        )
        if chosen_gang is not None:
            return chosen_gang

        return best_discard_act

    def _decide_self_gang(
        self,
        obs: PlayerObservation,
        gang_actions: list[Action],
        best_discard_meta: dict[str, Any],
        visible: Counter[str],
        threats: dict[int, float],
        profiles: dict[int, dict[str, Any]],
    ) -> Action | None:
        hand = list(obs.hand)
        my_melds = list(obs.melds.get(obs.seat, []))
        my_que = (obs.rule_context.get("ding_que") or {}).get(obs.seat)
        k = len(get_active_opponents(obs))
        wall = obs.wall_remaining
        base_sh: int = best_discard_meta["min_sh"]
        base_live: int = best_discard_meta.get("best_live", 0)

        # 如果手牌还有缺门牌且非常残局，优先清缺防花猪
        if wall <= 6 and has_missing_suit_tile(hand, my_melds, my_que):
            return None

        # 判断是否正在走暗七对/龙七对
        hand_cnt = Counter(hand)
        seven_pair_strong = False
        if not my_melds:
            pairs = sum(v // 2 for v in hand_cnt.values())
            if pairs >= 5:
                seven_pair_strong = True

        gang_tiles = {a.tiles[0] for a in gang_actions if a.tiles}
        danger_map = self._compute_tile_danger_map(obs, gang_tiles, visible, threats, profiles)

        best_gang: Action | None = None
        best_gang_score = 0.0  # 必须严格 > 0 才开杠

        for act in gang_actions:
            if not act.tiles:
                continue
            tile = act.tiles[0]
            if act.action_type == ActionType.GANG_AN:
                # 暗杠会永久破坏暗七对/龙七对
                if seven_pair_strong and base_sh <= 1:
                    continue

                rem = list(hand)
                for _ in range(4):
                    rem.remove(tile)
                new_melds = my_melds + [{"type": "gang_an", "tiles": [tile, tile, tile, tile]}]
                new_sh = estimate_shanten(rem, new_melds, missing_suit=my_que)

                if new_sh > base_sh:
                    continue

                # 即时杠钱收益
                immediate_ev = 2.0 * k
                score = immediate_ev * 1.4

                if base_sh == 0:
                    if len(rem) % 3 == 1:
                        w_info = evaluate_tenpai_waits(rem, new_melds, visible, my_que)
                        new_live = int(w_info.get("total_live", 0))
                        # 暗杠后若把好听口拆成 0 活张，谨慎放弃
                        if new_live == 0 and base_live >= 2:
                            continue
                        score += (new_live - base_live) * 0.6 + 2.5
                else:
                    # 残局未听牌时，暗杠会增加退税风险
                    if wall <= 12:
                        score -= immediate_ev * 0.85
                    elif wall <= 20:
                        score -= immediate_ev * 0.35

                if score > best_gang_score:
                    best_gang_score = score
                    best_gang = act

            elif act.action_type == ActionType.GANG_BU:
                rem = list(hand)
                rem.remove(tile)
                new_melds = []
                upgraded = False
                for m in my_melds:
                    if (
                        not upgraded
                        and m.get("type") == "peng"
                        and m.get("tiles")
                        and m["tiles"][0] == tile
                    ):
                        new_melds.append({"type": "gang_bu", "tiles": [tile, tile, tile, tile]})
                        upgraded = True
                    else:
                        new_melds.append(m)
                if not upgraded:
                    new_melds.append({"type": "gang_bu", "tiles": [tile, tile, tile, tile]})

                new_sh = estimate_shanten(rem, new_melds, missing_suit=my_que)
                if new_sh > base_sh:
                    continue

                # 补杠：即时 +k 分 + 1 根(+1番) + 杠上开花，但有抢杠胡风险
                rob_danger = danger_map.get(tile, 0.0)
                rob_penalty = rob_danger * (4.5 if wall <= 24 else 2.8)
                immediate_ev = 1.0 * k
                score = immediate_ev * 1.3 + 2.2 - rob_penalty

                if base_sh == 0 and len(rem) % 3 == 1:
                    w_info = evaluate_tenpai_waits(rem, new_melds, visible, my_que)
                    new_live = int(w_info.get("total_live", 0))
                    if new_live == 0 and base_live >= 2:
                        continue
                    score += (new_live - base_live) * 0.5 + 1.5
                elif wall <= 12:
                    score -= immediate_ev * 0.8

                if score > best_gang_score:
                    best_gang_score = score
                    best_gang = act

        return best_gang

    # ------------------------------------------------------------------
    # 6. 响应窗口（明杠 / 碰 / 过）
    # ------------------------------------------------------------------
    def _decide_call_response(
        self,
        obs: PlayerObservation,
        by_type: dict[ActionType, list[Action]],
    ) -> Action:
        pass_act = by_type.get(ActionType.PASS, [None])[0]
        hand = list(obs.hand)
        my_melds = list(obs.melds.get(obs.seat, []))
        my_que = (obs.rule_context.get("ding_que") or {}).get(obs.seat)
        wall = obs.wall_remaining
        k = len(get_active_opponents(obs))
        refundable_gang = int(obs.rule_context.get("my_refundable_gang_amount", 0))

        visible = count_visible_public_tiles(obs)
        threats, profiles = self._assess_opponents(obs, visible)
        base_sh = estimate_shanten(hand, my_melds, missing_suit=my_que)

        base_tenpai_ev = 0.0
        base_live = 0
        if base_sh == 0 and len(hand) % 3 == 1:
            w_info = evaluate_tenpai_waits(hand, my_melds, visible, my_que)
            base_live = int(w_info.get("total_live", 0))
            base_tenpai_ev = self._tenpai_ev_score(w_info, k, wall, refundable_gang)

        # 判断暗七对/龙七对潜质
        hand_cnt = Counter(hand)
        seven_pair_strong = False
        if not my_melds:
            pairs = sum(v // 2 for v in hand_cnt.values())
            if pairs >= 5:
                seven_pair_strong = True

        best_action: Action | None = pass_act
        best_gain = 0.0  # 相对 PASS 的净增益，> 0 才鸣牌

        # 6.1 评估明杠
        for act in by_type.get(ActionType.GANG_MING, []):
            if not act.tiles:
                continue
            if seven_pair_strong and base_sh <= 1:
                continue
            tile = act.tiles[0]
            rem = list(hand)
            for _ in range(3):
                rem.remove(tile)
            new_melds = my_melds + [{"type": "gang_ming", "tiles": [tile, tile, tile, tile]}]
            new_sh = estimate_shanten(rem, new_melds, missing_suit=my_que)

            if new_sh > base_sh:
                continue

            gain = 3.6  # 点杠 +2 分 + 1 根 + 杠上开花
            if base_sh == 0 and len(rem) % 3 == 1:
                w_info = evaluate_tenpai_waits(rem, new_melds, visible, my_que)
                new_live = int(w_info.get("total_live", 0))
                new_ev = self._tenpai_ev_score(w_info, k, wall, refundable_gang + 2)
                if new_live == 0 and base_live >= 2:
                    continue
                gain += (new_ev - base_tenpai_ev) * 0.55
            else:
                if wall <= 12:
                    gain -= 2.5
                elif wall <= 22:
                    gain -= 0.8

            if gain > best_gain:
                best_gain = gain
                best_action = act

        # 6.2 评估碰牌
        for act in by_type.get(ActionType.PENG, []):
            if not act.tiles:
                continue
            if seven_pair_strong and base_sh <= 1:
                continue

            tile = act.tiles[0]
            rem = list(hand)
            rem.remove(tile)
            rem.remove(tile)
            new_melds = my_melds + [{"type": "peng", "tiles": [tile, tile, tile]}]

            # 碰后必须打出一张：若含缺门牌只能打缺门牌
            if my_que and any(tile_suit(t) == my_que for t in rem):
                cand_discards = sorted({t for t in rem if tile_suit(t) == my_que})
            else:
                cand_discards = sorted(set(rem))

            danger_map = self._compute_tile_danger_map(
                obs, set(cand_discards), visible, threats, profiles
            )

            best_peng_net = -1e9
            for d in cand_discards:
                after = list(rem)
                after.remove(d)
                new_sh = estimate_shanten(after, new_melds, missing_suit=my_que)

                if new_sh > base_sh:
                    continue

                d_danger = danger_map.get(d, 0.0)
                def_pen = d_danger * (2.6 if wall <= 24 else 1.4)

                # 计算牌型与番型增量
                old_shape = self._hand_fan_potential(hand, my_melds, my_que, wall)
                new_shape = self._hand_fan_potential(after, new_melds, my_que, wall)
                shape_delta = new_shape - old_shape

                if new_sh == 0 and len(after) % 3 == 1:
                    w_info = evaluate_tenpai_waits(after, new_melds, visible, my_que)
                    new_live = int(w_info.get("total_live", 0))
                    new_ev = self._tenpai_ev_score(w_info, k, wall, refundable_gang)
                    if base_sh >= 1:
                        # 碰牌直接听牌！
                        if new_live == 0 and wall > 12:
                            net = -5.0
                        else:
                            urg = 5.5 if (wall <= 16 and refundable_gang > 0) else 0.0
                            net = new_ev * 0.65 + 3.0 + urg - def_pen
                    else:
                        # 本来就听牌，只有显著升级才碰
                        net = (new_ev - base_tenpai_ev) - 1.8 - def_pen
                elif new_sh < base_sh:
                    # 推进向听（2->1 或 3->2）
                    speed_bonus = 2.8 if new_sh == 1 else 1.6
                    if wall <= 28:
                        speed_bonus += 1.6
                    if wall <= 16 and refundable_gang > 0:
                        speed_bonus += 3.0
                    # 早巡平胡裸碰代价（手牌变少、防守力下降）
                    meld_cost = 2.2 if (wall >= 34 and len(my_melds) == 0) else 1.1
                    if len(my_melds) >= 2:
                        meld_cost = 0.5  # 已经多副露，继续加速/做对对胡/金钩钓
                    net = speed_bonus + shape_delta * 0.55 - meld_cost - def_pen
                else:
                    # new_sh == base_sh（未推进向听）：仅当大幅提升大番（清一色/对对胡）才碰
                    net = shape_delta * 0.6 - 3.8 - def_pen

                if net > best_peng_net:
                    best_peng_net = net

            if best_peng_net > best_gain:
                best_gain = best_peng_net
                best_action = act

        if best_action is not None:
            return best_action
        return by_type.get(ActionType.PASS, obs.legal_actions)[0]

    # ------------------------------------------------------------------
    # 7. 核心出牌决策
    # ------------------------------------------------------------------
    def _decide_discard(
        self,
        obs: PlayerObservation,
        discard_actions: list[Action],
        visible: Counter[str],
        threats: dict[int, float],
        profiles: dict[int, dict[str, Any]],
    ) -> tuple[Action, dict[str, Any]]:
        hand = list(obs.hand)
        my_melds = list(obs.melds.get(obs.seat, []))
        my_que = (obs.rule_context.get("ding_que") or {}).get(obs.seat)
        wall = obs.wall_remaining
        k = len(get_active_opponents(obs))
        refundable_gang = int(obs.rule_context.get("my_refundable_gang_amount", 0))
        pending_gang = obs.rule_context.get("pending_gang_discard")
        is_my_gang_discard = bool(
            pending_gang is not None and pending_gang.get("seat") == obs.seat
        )
        call_transfer_amt = int(pending_gang.get("call_transfer_amount", 0)) if is_my_gang_discard else 0

        # 按牌面去重映射到原 Action
        tile_to_action: dict[str, Action] = {}
        for act in discard_actions:
            t = act.tiles[0]
            if t not in tile_to_action:
                tile_to_action[t] = act

        unique_tiles = list(tile_to_action.keys())
        if len(unique_tiles) == 1:
            t0 = unique_tiles[0]
            rem0 = list(hand)
            rem0.remove(t0)
            sh0 = estimate_shanten(rem0, my_melds, missing_suit=my_que)
            return tile_to_action[t0], {"min_sh": sh0, "best_live": 0}

        danger_map = self._compute_tile_danger_map(obs, set(unique_tiles), visible, threats, profiles)

        # 若所有候选均为缺门牌（强制清缺阶段），直接按攻防顺序出缺门牌
        if my_que and all(tile_suit(t) == my_que for t in unique_tiles):
            max_threat = max(threats.values()) if threats else 0.0
            if wall <= 28 or max_threat >= 0.55 or is_my_gang_discard:
                # 中后期或有威胁：先打最安全的缺门牌
                chosen_t = min(unique_tiles, key=lambda t: (danger_map[t], -_RANK_BASE_DANGER[tile_rank(t)]))
            else:
                # 极早巡安全期：先打中张缺门牌，留边张/现物防后续
                chosen_t = max(unique_tiles, key=lambda t: (_RANK_BASE_DANGER[tile_rank(t)], -danger_map[t]))
            rem_c = list(hand)
            rem_c.remove(chosen_t)
            sh_c = estimate_shanten(rem_c, my_melds, missing_suit=my_que)
            return tile_to_action[chosen_t], {"min_sh": sh_c, "best_live": 0}

        # 计算所有候选弃牌后的向听数
        cand_data: list[tuple[str, list[str], int]] = []
        min_sh = 99
        for t in unique_tiles:
            rem = list(hand)
            rem.remove(t)
            sh = estimate_shanten(rem, my_melds, missing_suit=my_que)
            if sh < min_sh:
                min_sh = sh
            cand_data.append((t, rem, sh))

        # 海底（wall == 0）特殊处理
        if wall == 0:
            if min_sh >= 1:
                # 无法听牌，唯一目标是绝不点海底炮
                chosen_t = min(unique_tiles, key=lambda t: danger_map[t])
                return tile_to_action[chosen_t], {"min_sh": min_sh, "best_live": 0}
            else:
                # 可保听：优先在 sh == 0 中选最安全且查大叫分高的牌；除非听牌张危险极高且无退税
                best_t = unique_tiles[0]
                best_s = -1e18
                for t, rem, sh in cand_data:
                    if sh == 0 and len(rem) % 3 == 1:
                        w_info = evaluate_tenpai_waits(rem, my_melds, visible, my_que)
                        max_dp = float(w_info.get("max_dianpao_points", 1))
                        # 保听避免查大叫 + 退税
                        val = 8.0 + refundable_gang * 1.2 + max_dp * 0.8 - danger_map[t] * 7.5
                    else:
                        # 弃听：面临查大叫 + 退税惩罚
                        val = -refundable_gang * 1.2 - 6.0 - danger_map[t] * 7.5
                    if val > best_s:
                        best_s = val
                        best_t = t
                return tile_to_action[best_t], {"min_sh": min_sh, "best_live": 0}

        # 动态防守权重
        max_threat = max(threats.values()) if threats else 0.0
        avg_threat = (sum(threats.values()) / len(threats)) if threats else 0.0

        if min_sh == 0:
            def_weight = 1.1 + 1.2 * max_threat
        elif min_sh == 1:
            def_weight = 1.6 + 2.2 * max_threat + (1.2 if wall <= 18 else 0.0)
        else:
            def_weight = 2.4 + 3.4 * max_threat + (2.5 if wall <= 22 else 0.0)

        if is_my_gang_discard:
            def_weight += 3.5 + 0.65 * call_transfer_amt

        # 残局背负退税压力时，降低防守权重、全力抢听
        if wall <= 16 and refundable_gang > 0 and min_sh <= 1:
            def_weight *= 0.65

        # 筛选需要做精细进张/听牌评估的候选
        # 优先评估 sh == min_sh，以及有大番潜质或低危险的 sh == min_sh + 1
        opt_cands = [c for c in cand_data if c[2] == min_sh]
        sub_cands = [c for c in cand_data if c[2] == min_sh + 1]

        # 控制算力：当 min_sh >= 1 时，限制进张评估上限
        if min_sh == 1 and len(opt_cands) > 8:
            opt_cands.sort(
                key=lambda x: (
                    self._hand_fan_potential(x[1], my_melds, my_que, wall)
                    - danger_map[x[0]] * def_weight * 0.5
                ),
                reverse=True,
            )
            opt_cands = opt_cands[:8]
        elif min_sh >= 2 and len(opt_cands) > 6:
            opt_cands.sort(
                key=lambda x: (
                    self._fast_hand_score(x[1], my_melds, my_que, wall)
                    - danger_map[x[0]] * def_weight * 0.5
                ),
                reverse=True,
            )
            opt_cands = opt_cands[:6]

        # 从 sub_cands 中挑出最多 3 个最值得考虑的（大番跃迁或极安全弃和）
        eval_sub: list[tuple[str, list[str], int]] = []
        if sub_cands:
            # 最安全的 2 张（用于防守弃和）
            safe_sub = sorted(sub_cands, key=lambda x: danger_map[x[0]])[:2]
            eval_sub.extend(safe_sub)
            # 番型潜质最高的 2 张（用于清一色/七对跃迁）
            if wall >= 20:
                fan_sub = sorted(
                    sub_cands,
                    key=lambda x: self._hand_fan_potential(x[1], my_melds, my_que, wall),
                    reverse=True,
                )[:2]
                for item in fan_sub:
                    if item not in eval_sub:
                        eval_sub.append(item)

        best_tile = opt_cands[0][0]
        best_total = -1e18
        best_live = 0

        # 评估最优向听候选
        for t, rem, sh in opt_cands:
            atk, live = self._eval_attack_value(
                rem, sh, my_melds, my_que, visible, k, wall, refundable_gang, do_ukeire=(sh <= 2)
            )
            total = atk - danger_map[t] * def_weight + self._rng.random() * 1e-6
            if total > best_total:
                best_total = total
                best_tile = t
                best_live = live

        # 评估退一向听候选（大番跃迁 / 防守弃和）
        for t, rem, sh in eval_sub:
            atk, live = self._eval_attack_value(
                rem, sh, my_melds, my_que, visible, k, wall, refundable_gang, do_ukeire=(sh == 1)
            )
            # 退向听额外节奏代价
            step_back_pen = 5.5 if wall <= 24 else 3.2
            if min_sh == 0 and wall <= 16:
                step_back_pen += 6.0 + refundable_gang * 0.8
            total = atk - step_back_pen - danger_map[t] * def_weight + self._rng.random() * 1e-6
            if total > best_total:
                best_total = total
                best_tile = t
                best_live = live

        # 极高危弃和检查：如果自己 >= 2 向听且中后期对手高度危险，检查是否有极安全牌（即使 sh >= min_sh + 2）
        if (min_sh >= 2 and avg_threat >= 0.55 and wall <= 28) or (is_my_gang_discard and min_sh >= 1):
            safest_t = min(unique_tiles, key=lambda x: danger_map[x])
            if safest_t != best_tile and danger_map[safest_t] < danger_map[best_tile] * 0.35:
                rem_s = list(hand)
                rem_s.remove(safest_t)
                sh_s = estimate_shanten(rem_s, my_melds, missing_suit=my_que)
                atk_s = self._fast_hand_score(rem_s, my_melds, my_que, wall) - sh_s * 12.0
                total_s = atk_s - danger_map[safest_t] * def_weight
                if total_s > best_total:
                    best_tile = safest_t

        return tile_to_action[best_tile], {"min_sh": min_sh, "best_live": best_live}

    def _tenpai_ev_score(
        self,
        w_info: dict[str, Any],
        k: int,
        wall: int,
        refundable_gang: int,
    ) -> float:
        total_live = int(w_info.get("total_live", 0))
        exp_dp = float(w_info.get("expected_dianpao_points", 1.0))
        exp_zm = float(w_info.get("expected_zimo_points", 2.0))
        max_dp = float(w_info.get("max_dianpao_points", 1.0))

        # 残局保听基准分（避免查大叫和退税）
        tenpai_base = 22.0
        if wall <= 16:
            tenpai_base += 4.0 + refundable_gang * 0.55 + max_dp * 0.35

        if total_live <= 0:
            # 空听：早中巡重罚，极残局保留一定防查大叫价值
            return tenpai_base - (14.0 if wall > 12 else 5.0)

        # 和牌概率近似（随活张数和剩余牌山增长）
        rem_factor = max(0.25, min(1.35, wall / 28.0))
        p_win = 1.0 - math.exp(-0.22 * total_live * rem_factor)

        # 自摸与点炮加权期望（活跃对手越多，自摸总分越高）
        zimo_total = exp_zm * max(1, k)
        win_val = 0.38 * zimo_total + 0.62 * exp_dp

        return tenpai_base + p_win * (4.5 + win_val * 2.15) + min(total_live, 12) * 0.45

    def _eval_attack_value(
        self,
        rem: list[str],
        sh: int,
        my_melds: list[dict[str, Any]],
        my_que: str | None,
        visible: Counter[str],
        k: int,
        wall: int,
        refundable_gang: int,
        *,
        do_ukeire: bool,
    ) -> tuple[float, int]:
        if sh == 0 and len(rem) % 3 == 1:
            w_info = evaluate_tenpai_waits(rem, my_melds, visible, my_que)
            ev = self._tenpai_ev_score(w_info, k, wall, refundable_gang)
            return ev, int(w_info.get("total_live", 0))

        fan_pot = self._hand_fan_potential(rem, my_melds, my_que, wall)

        if not do_ukeire:
            fast = self._fast_hand_score(rem, my_melds, my_que, wall)
            return fast - sh * 14.0, 0

        # 进张计算（仅遍历非缺门且在手牌 ±2 邻近的活张）
        cands: set[str] = set()
        for t in rem:
            if my_que and tile_suit(t) == my_que:
                continue
            for nb in _NEIGHBORS_2[t]:
                if visible[nb] < 4:
                    cands.add(nb)

        ukeire_live = 0
        ukeire_types = 0
        for ct in cands:
            test_hand = rem + [ct]
            nsh = estimate_shanten(test_hand, my_melds, missing_suit=my_que)
            if nsh < sh:
                ukeire_live += 4 - visible[ct]
                ukeire_types += 1

        if sh == 1:
            # 一向听：进张活张数 + 番型潜质 + 活跃对手缩放
            speed_w = 0.68 if wall > 20 else 0.92
            if wall <= 16 and refundable_gang > 0:
                speed_w += 0.35
            val = 10.0 + ukeire_live * speed_w + ukeire_types * 0.35 + fan_pot * (0.75 + 0.12 * k)
            return val, ukeire_live

        # sh == 2
        val = -4.0 + ukeire_live * 0.35 + fan_pot * 0.85
        return val, ukeire_live

    def _hand_fan_potential(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        my_que: str | None,
        wall: int,
    ) -> float:
        # 巡目衰减：残局降低大番贪念权重
        early_w = max(0.35, min(1.15, wall / 34.0))

        score = 0.0
        # 1) 根数（每根 +1 番）
        gens = count_gens(hand, melds)
        score += gens * 4.2

        # 2) 清一色潜质
        suit_cnt = count_by_suit(hand)
        meld_suits: list[str] = []
        for m in melds:
            for mt in m.get("tiles", ()):
                if isinstance(mt, str) and mt != "BACK":
                    ms = tile_suit(mt)
                    meld_suits.append(ms)
                    suit_cnt[ms] += 3
                    break

        if not meld_suits or all(ms == meld_suits[0] for ms in meld_suits):
            valid_suits = [s for s in SUIT_CODES if s != my_que]
            if valid_suits:
                dom_s = max(valid_suits, key=lambda s: suit_cnt[s])
                dom_cnt = suit_cnt[dom_s]
                total_tiles = len(hand) + 3 * len(melds)
                off_cnt = total_tiles - dom_cnt
                if off_cnt == 0:
                    score += 11.5
                elif off_cnt == 1:
                    score += 7.5 * early_w
                elif off_cnt == 2:
                    score += 4.2 * early_w
                elif off_cnt == 3 and wall >= 28:
                    score += 1.8 * early_w

        # 3) 暗七对 / 龙七对潜质
        hand_cnt = Counter(hand)
        if not melds:
            pairs = sum(v // 2 for v in hand_cnt.values())
            if pairs >= 5:
                score += (pairs - 4) * 5.2 + gens * 2.5
            elif pairs == 4 and wall >= 26:
                score += 2.2 * early_w

        # 4) 对对胡 / 将对潜质
        triplets = sum(1 for v in hand_cnt.values() if v >= 3) + len(melds)
        pairs_only = sum(1 for v in hand_cnt.values() if v == 2)
        if triplets + pairs_only >= 4 and triplets >= 2:
            score += 3.2 + (triplets - 2) * 2.2

        # 将对（全 2/5/8）
        if triplets + pairs_only >= 4:
            all_258 = True
            for t in hand:
                if tile_rank(t) not in _JIANG_RANKS:
                    all_258 = False
                    break
            if all_258:
                for m in melds:
                    for mt in m.get("tiles", ()):
                        if isinstance(mt, str) and mt != "BACK" and tile_rank(mt) not in _JIANG_RANKS:
                            all_258 = False
                            break
            if all_258:
                score += 6.5

        return score

    def _fast_hand_score(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        my_que: str | None,
        wall: int,
    ) -> float:
        score = self._hand_fan_potential(hand, melds, my_que, wall)
        for s in SUIT_CODES:
            if s == my_que:
                continue
            score += self._suit_structure_value(hand, s) * 0.25
        return score
