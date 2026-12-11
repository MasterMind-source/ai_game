from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.hand_eval import (
    count_gens,
    estimate_shanten,
    has_missing_suit_tile,
    is_seven_pairs,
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
    strategy_id = "sichuan_ev_pro"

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

        action_types = {act.action_type for act in legal}

        if ActionType.SWAP_THREE in action_types:
            chosen = self._decide_swap_three(observation)
        elif ActionType.DING_QUE in action_types:
            chosen = self._decide_ding_que(observation)
        elif ActionType.HU in action_types:
            chosen = self._decide_hu(observation)
        elif action_types & {
            ActionType.GANG_MING,
            ActionType.GANG_AN,
            ActionType.GANG_BU,
            ActionType.PENG,
        }:
            chosen = self._decide_gang_or_peng(observation)
        elif ActionType.DISCARD in action_types:
            chosen = self._decide_discard(observation)
        else:
            chosen = legal[0]

        if chosen not in legal:
            chosen = legal[0]
        return DecisionResult(action=chosen, reasoning_summary=None)

    # ------------------------------------------------------------------ #
    # 1. 换三张
    # ------------------------------------------------------------------ #
    def _decide_swap_three(self, obs: PlayerObservation) -> Action:
        legal = obs.legal_actions
        hand = obs.hand
        hand_counts = Counter(hand)
        suit_counts = count_by_suit(hand)

        # 为每张牌计算“换出倾向分”（越高越想换出）
        def tile_discard_priority(t: str) -> float:
            s = tile_suit(t)
            r = tile_rank(t)
            cnt = hand_counts[t]
            sc = suit_counts[s]
            score = 0.0
            # 刚好3~4张的花色极适合换出以做两门/清一色
            if sc == 3:
                score += 60.0
            elif sc == 4:
                score += 42.0
            elif sc == 5:
                score += 18.0
            else:
                score -= sc * 3.5

            # 保护对子、刻子、根
            if cnt >= 2:
                score -= 22.0 * (cnt - 1)

            # 保护连张（±1, ±2）
            adj = 0
            for d in (-2, -1, 1, 2):
                nr = r + d
                if 1 <= nr <= 9 and hand_counts.get(f"{nr}{s}", 0) > 0:
                    adj += 2 if abs(d) == 1 else 1
            score -= adj * 4.5

            # 优先换出 1, 9, 2, 8 边张
            if r in (1, 9):
                score += 8.0
            elif r in (2, 8):
                score += 4.0
            return score

        # 按启发式粗排，只对前 18 个候选做精确模拟控耗时
        scored_acts: list[tuple[float, Action]] = []
        for act in legal:
            tiles = act.tiles
            p = sum(tile_discard_priority(t) for t in tiles)
            # 严厉惩罚将成套顺子或刻子整套送给对手
            if len(tiles) == 3:
                s0, s1, s2 = tile_suit(tiles[0]), tile_suit(tiles[1]), tile_suit(tiles[2])
                if s0 == s1 == s2:
                    ranks = sorted((tile_rank(tiles[0]), tile_rank(tiles[1]), tile_rank(tiles[2])))
                    if ranks[0] == ranks[1] == ranks[2]:
                        p -= 45.0
                    elif ranks[0] + 1 == ranks[1] and ranks[1] + 1 == ranks[2]:
                        p -= 28.0
            scored_acts.append((p, act))

        scored_acts.sort(key=lambda x: x[0], reverse=True)
        candidates = [x[1] for x in scored_acts[:18]]

        best_act = candidates[0]
        best_val = -1e9

        for act in candidates:
            rem = list(hand)
            for t in act.tiles:
                if t in rem:
                    rem.remove(t)
            rem_suits = count_by_suit(rem)
            rem_cnt = Counter(rem)

            # 评估换完后最优定缺花色的手牌质量
            best_after = -1e9
            for dq in SUIT_CODES:
                sh = estimate_shanten(rem, missing_suit=dq)
                dq_cnt = rem_suits[dq]
                non_dq_suits = [s for s in SUIT_CODES if s != dq]
                max_main = max(rem_suits[s] for s in non_dq_suits)
                pairs = sum(1 for k, v in rem_cnt.items() if tile_suit(k) != dq and v >= 2)
                trips = sum(1 for k, v in rem_cnt.items() if tile_suit(k) != dq and v >= 3)

                val = -sh * 120.0 - dq_cnt * 16.0 + pairs * 8.0 + trips * 14.0
                if max_main >= 7:
                    val += (max_main - 6) * 14.0
                if dq_cnt == 0:
                    val += 20.0
                if val > best_after:
                    best_after = val

            # 轻微惩罚送出中张连牌
            out_penalty = 0.0
            for t in act.tiles:
                r = tile_rank(t)
                if 3 <= r <= 7:
                    out_penalty += 2.5
            total_val = best_after - out_penalty

            if total_val > best_val:
                best_val = total_val
                best_act = act

        return best_act

    # ------------------------------------------------------------------ #
    # 2. 定缺
    # ------------------------------------------------------------------ #
    def _decide_ding_que(self, obs: PlayerObservation) -> Action:
        hand = obs.hand
        suit_counts = count_by_suit(hand)
        hand_counts = Counter(hand)

        best_act = obs.legal_actions[0]
        best_score = -1e9

        for act in obs.legal_actions:
            dq = act.metadata.get("suit")
            if dq not in SUIT_CODES:
                continue
            cnt_dq = suit_counts[dq]
            sh = estimate_shanten(hand, missing_suit=dq)

            non_dq_pairs = 0
            non_dq_trips = 0
            dq_pairs = 0
            dq_trips = 0
            for t, c in hand_counts.items():
                s = tile_suit(t)
                if s == dq:
                    if c >= 2:
                        dq_pairs += 1
                    if c >= 3:
                        dq_trips += 1
                else:
                    if c >= 2:
                        non_dq_pairs += 1
                    if c >= 3:
                        non_dq_trips += 1

            other_counts = [suit_counts[s] for s in SUIT_CODES if s != dq]
            max_other = max(other_counts)

            score = (
                -sh * 120.0
                - cnt_dq * 18.0
                + non_dq_pairs * 9.0
                + non_dq_trips * 16.0
                - dq_pairs * 10.0
                - dq_trips * 22.0
            )
            if cnt_dq == 0:
                score += 35.0
            if max_other >= 7:
                score += (max_other - 6) * 15.0

            if score > best_score:
                best_score = score
                best_act = act

        return best_act

    # ------------------------------------------------------------------ #
    # 3. 胡牌决策
    # ------------------------------------------------------------------ #
    def _decide_hu(self, obs: PlayerObservation) -> Action:
        hu_acts = [a for a in obs.legal_actions if a.action_type == ActionType.HU]
        hu_act = hu_acts[0]
        win_kind = hu_act.metadata.get("win_kind", "zimo")

        # 必胡情形：自摸、抢杠、海底、残局、杠上炮(呼叫转移)
        pending_gang = obs.rule_context.get("pending_gang_discard")
        is_zimo = win_kind == "zimo"
        rob_gang = win_kind == "rob_gang"
        haidi = obs.wall_remaining == 0
        gang_shang_pao = bool(
            not is_zimo
            and not rob_gang
            and pending_gang is not None
            and pending_gang.get("seat") != obs.seat
        )
        gang_shang_hua = bool(
            is_zimo
            and pending_gang is not None
            and pending_gang.get("seat") == obs.seat
        )

        if is_zimo or rob_gang or haidi or gang_shang_pao or obs.wall_remaining <= 16:
            return hu_act

        active_opps = get_active_opponents(obs)
        k = len(active_opps)
        if k <= 2:
            return hu_act

        my_melds = obs.melds.get(obs.seat, [])
        if hu_act.tiles:
            win_hand = list(obs.hand) + [hu_act.tiles[0]]
        else:
            win_hand = list(obs.hand)

        pts_info = estimate_sichuan_win_points(
            win_hand,
            my_melds,
            is_zimo=False,
            gang_shang_hua=gang_shang_hua,
            gang_shang_pao=gang_shang_pao,
            rob_gang=rob_gang,
            haidi=haidi,
        )

        # 有番（>=1番，即>=2分）直接落袋为安
        if pts_info["total_fan"] >= 1 or obs.wall_remaining < 32:
            return hu_act

        # 仅在早中巡、3家都在、0番平胡点炮时，检查自身是否超宽大番听牌
        missing_suit = obs.rule_context.get("ding_que", {}).get(obs.seat)
        if len(obs.hand) % 3 == 1:
            visible = count_visible_public_tiles(obs)
            tenpai = evaluate_tenpai_waits(obs.hand, my_melds, visible, missing_suit=missing_suit)
            # 若活张 >= 6 且期望自摸总收益显著高于当前 1 分
            if tenpai["total_live"] >= 6 and tenpai["expected_zimo_points"] * k >= 6.5:
                pass_acts = [a for a in obs.legal_actions if a.action_type == ActionType.PASS]
                if pass_acts:
                    return pass_acts[0]

        return hu_act

    # ------------------------------------------------------------------ #
    # 4. 碰 / 杠决策
    # ------------------------------------------------------------------ #
    def _decide_gang_or_peng(self, obs: PlayerObservation) -> Action:
        legal = obs.legal_actions
        my_melds = obs.melds.get(obs.seat, [])
        missing_suit = obs.rule_context.get("ding_que", {}).get(obs.seat)
        hand = obs.hand
        k = max(1, len(get_active_opponents(obs)))
        visible = count_visible_public_tiles(obs)
        hand_cnt = Counter(hand)
        refundable = obs.rule_context.get("my_refundable_gang_amount", 0)

        # 判断是否走暗七对路线（4对以上且无副露）
        pair_count = sum(1 for v in hand_cnt.values() if v >= 2)
        seven_pairs_route = len(my_melds) == 0 and pair_count >= 4

        # 基准向听数
        if len(hand) % 3 == 2:
            base_shanten = 99
            for t in set(hand):
                sim = list(hand)
                sim.remove(t)
                sh = estimate_shanten(sim, my_melds, missing_suit=missing_suit)
                if sh < base_shanten:
                    base_shanten = sh
        else:
            base_shanten = estimate_shanten(hand, my_melds, missing_suit=missing_suit)

        # 4.1 评估暗杠
        for act in legal:
            if act.action_type == ActionType.GANG_AN:
                tile = act.tiles[0]
                if missing_suit and tile_suit(tile) == missing_suit:
                    continue
                if seven_pairs_route and base_shanten <= 1:
                    continue
                sim_hand = list(hand)
                for _ in range(4):
                    if tile in sim_hand:
                        sim_hand.remove(tile)
                sim_melds = list(my_melds) + [{"type": "gang_an", "tiles": [tile] * 4}]
                new_sh = estimate_shanten(sim_hand, sim_melds, missing_suit=missing_suit)
                # 残局防退税：若杠后不听牌且残局则不开
                if obs.wall_remaining <= 10 and new_sh > 0:
                    continue
                if new_sh <= base_shanten and obs.wall_remaining >= 2:
                    return act

        # 4.2 评估补杠
        for act in legal:
            if act.action_type == ActionType.GANG_BU:
                tile = act.tiles[0]
                if missing_suit and tile_suit(tile) == missing_suit:
                    continue
                sim_hand = list(hand)
                if tile in sim_hand:
                    sim_hand.remove(tile)
                sim_melds = [dict(m) for m in my_melds]
                for m in sim_melds:
                    if m.get("type") == "peng" and m.get("tiles") and m["tiles"][0] == tile:
                        m["type"] = "gang_bu"
                        m["tiles"] = [tile] * 4
                        break
                new_sh = estimate_shanten(sim_hand, sim_melds, missing_suit=missing_suit)
                if obs.wall_remaining <= 10 and new_sh > 0:
                    continue
                danger = self._tile_danger(obs, tile, visible)
                # 抢杠风险不高且不损向听
                if new_sh <= base_shanten and danger < 2.2 and obs.wall_remaining >= 2:
                    return act

        # 4.3 评估明杠（点杠）
        for act in legal:
            if act.action_type == ActionType.GANG_MING:
                tile = act.tiles[0]
                if missing_suit and tile_suit(tile) == missing_suit:
                    continue
                if seven_pairs_route and base_shanten <= 1:
                    continue
                # 已经听牌时，通常不轻易点杠破坏稳定听口（除非4副露或极残局）
                if base_shanten == 0 and len(my_melds) < 3:
                    continue
                sim_hand = list(hand)
                for _ in range(3):
                    if tile in sim_hand:
                        sim_hand.remove(tile)
                sim_melds = list(my_melds) + [{"type": "gang_ming", "tiles": [tile] * 4}]
                # 点杠后手牌为 3n 张，再摸一张变 3n+1，故估计向听需减 1 近似
                raw_sh = estimate_shanten(sim_hand, sim_melds, missing_suit=missing_suit)
                approx_sh = max(0, raw_sh - 1)
                if obs.wall_remaining <= 10 and approx_sh > 0:
                    continue
                if approx_sh <= base_shanten and obs.wall_remaining >= 4:
                    return act

        # 4.4 评估碰
        peng_acts = [a for a in legal if a.action_type == ActionType.PENG]
        if peng_acts:
            act = peng_acts[0]
            tile = act.tiles[0]
            if not (missing_suit and tile_suit(tile) == missing_suit):
                sim_hand = list(hand)
                for _ in range(2):
                    if tile in sim_hand:
                        sim_hand.remove(tile)
                sim_melds = list(my_melds) + [{"type": "peng", "tiles": [tile] * 3}]

                # 寻找碰后最优出牌达到的最小向听
                best_peng_sh = 99
                best_live = -1
                for d in set(sim_hand):
                    after_d = list(sim_hand)
                    after_d.remove(d)
                    sh = estimate_shanten(after_d, sim_melds, missing_suit=missing_suit)
                    if sh < best_peng_sh:
                        best_peng_sh = sh
                        if sh == 0:
                            best_live = evaluate_tenpai_waits(
                                after_d, sim_melds, visible, missing_suit=missing_suit
                            )["total_live"]
                    elif sh == 0 and best_peng_sh == 0:
                        live = evaluate_tenpai_waits(
                            after_d, sim_melds, visible, missing_suit=missing_suit
                        )["total_live"]
                        if live > best_live:
                            best_live = live

                # 碰后直接听牌
                if best_peng_sh == 0:
                    if seven_pairs_route and base_shanten == 0:
                        pass
                    elif best_live >= 2 or base_shanten > 0 or obs.wall_remaining <= 16 or refundable > 0:
                        return act

                # 碰后向听严格推进（如 2->1, 3->2）
                elif best_peng_sh < base_shanten:
                    if not (seven_pairs_route and base_shanten <= 1):
                        # 若手里还有缺门牌，碰非缺门加速清缺极其有利
                        if has_missing_suit_tile(hand, my_melds, missing_suit):
                            return act
                        # 中后期或副露对对胡/清一色路线
                        if obs.wall_remaining <= 32 or len(my_melds) >= 1 or pair_count >= 3:
                            return act
                        # 早巡 2->1 通常也值得碰
                        if best_peng_sh == 1 and base_shanten >= 2:
                            return act

                # 向听不变但能显著做大番（清一色/对对胡）
                elif best_peng_sh == base_shanten and best_peng_sh <= 1:
                    if pair_count >= 4 and len(my_melds) >= 1:
                        return act

        # 放弃碰杠：优先选 PASS，否则进入出牌逻辑
        pass_acts = [a for a in legal if a.action_type == ActionType.PASS]
        if pass_acts:
            return pass_acts[0]
        if any(a.action_type == ActionType.DISCARD for a in legal):
            return self._decide_discard(obs)
        return legal[0]

    # ------------------------------------------------------------------ #
    # 5. 出牌决策
    # ------------------------------------------------------------------ #
    def _decide_discard(self, obs: PlayerObservation) -> Action:
        discard_acts = [a for a in obs.legal_actions if a.action_type == ActionType.DISCARD]
        if not discard_acts:
            return obs.legal_actions[0]
        if len(discard_acts) == 1:
            return discard_acts[0]

        hand = obs.hand
        my_melds = obs.melds.get(obs.seat, [])
        missing_suit = obs.rule_context.get("ding_que", {}).get(obs.seat)
        visible = count_visible_public_tiles(obs)
        k = max(1, len(get_active_opponents(obs)))

        # 5.1 若手中有缺门牌，强制优先打缺门，并在缺门中选择危险度最高的牌先打
        if missing_suit:
            dq_acts = [a for a in discard_acts if tile_suit(a.tiles[0]) == missing_suit]
            if dq_acts:
                best_dq = dq_acts[0]
                best_score = -1e9
                for act in dq_acts:
                    t = act.tiles[0]
                    # 缺门早晚要打，先打危险度高、生张、中张的牌，把安全牌留到后面
                    danger = self._tile_danger(obs, t, visible)
                    r = tile_rank(t)
                    mid_bonus = 0.3 if 3 <= r <= 7 else (0.15 if r in (2, 8) else 0.0)
                    score = danger + mid_bonus
                    if score > best_score:
                        best_score = score
                        best_dq = act
                return best_dq

        # 去重候选弃牌
        unique_acts: dict[str, Action] = {}
        for act in discard_acts:
            t = act.tiles[0]
            if t not in unique_acts:
                unique_acts[t] = act

        # 5.2 计算每张候选牌打出后的向听数
        cand_data: list[tuple[str, Action, list[str], int]] = []
        min_sh = 99
        for t, act in unique_acts.items():
            rem = list(hand)
            rem.remove(t)
            sh = estimate_shanten(rem, my_melds, missing_suit=missing_suit)
            if sh < min_sh:
                min_sh = sh
            cand_data.append((t, act, rem, sh))

        # 计算防守权重
        def_weight = self._defense_weight(obs, min_sh)

        # 只对 min_sh 和 min_sh + 1 的候选深入评估
        # 若已能活口听牌且防守权重不极高，主要在 min_sh == 0 中选
        filtered = [c for c in cand_data if c[3] <= min_sh + 1]
        if len(filtered) > 8 and min_sh >= 2:
            # 简单启发式排序截取前 8 个控耗时
            hand_cnt = Counter(hand)
            filtered.sort(
                key=lambda c: (
                    c[3],
                    hand_cnt[c[0]],
                    -abs(tile_rank(c[0]) - 5),
                )
            )
            filtered = filtered[:8]

        best_act = filtered[0][1]
        best_total = -1e9

        refundable = obs.rule_context.get("my_refundable_gang_amount", 0)
        endgame_urgency = 1.0
        if obs.wall_remaining <= 16:
            endgame_urgency = 1.6 if refundable > 0 else 1.25

        for t, act, rem, sh in filtered:
            danger = self._tile_danger(obs, t, visible)

            if sh == 0:
                tenpai = evaluate_tenpai_waits(rem, my_melds, visible, missing_suit=missing_suit)
                total_live = tenpai["total_live"]
                exp_zm = tenpai["expected_zimo_points"]
                exp_dp = tenpai["expected_dianpao_points"]
                # 血战到底自摸收益乘以活跃对手数 k
                ev = total_live * (0.36 * exp_zm * k + 0.64 * exp_dp)
                # 保底听牌分（免查大叫与退税）
                tenpai_base = 18.0 * endgame_urgency
                if total_live == 0:
                    tenpai_base = 6.0 * endgame_urgency
                attack_score = tenpai_base + ev * 2.2
            else:
                ukeire = self._estimate_ukeire(rem, my_melds, sh, missing_suit, visible)
                shape_bonus = self._shape_potential_bonus(rem, my_melds, missing_suit)
                attack_score = -sh * 45.0 + ukeire * 2.1 + shape_bonus

            total_score = attack_score - danger * def_weight
            if total_score > best_total:
                best_total = total_score
                best_act = act

        return best_act

    # ------------------------------------------------------------------ #
    # 辅助：进张计算与牌型潜质
    # ------------------------------------------------------------------ #
    def _estimate_ukeire(
        self,
        rem_hand: list[str],
        melds: list[dict[str, Any]],
        cur_shanten: int,
        missing_suit: str | None,
        visible: Counter[str],
    ) -> float:
        # 仅遍历手牌中存在的同花色 ±2 邻近牌，大幅提速
        candidates: set[str] = set()
        for t in rem_hand:
            s = tile_suit(t)
            if s == missing_suit:
                continue
            r = tile_rank(t)
            for d in (-2, -1, 0, 1, 2):
                nr = r + d
                if 1 <= nr <= 9:
                    candidates.add(f"{nr}{s}")

        total_live = 0.0
        for c in candidates:
            live = 4 - visible.get(c, 0)
            if live <= 0:
                continue
            test_hand = rem_hand + [c]
            if estimate_shanten(test_hand, melds, missing_suit=missing_suit) < cur_shanten:
                total_live += live
        return total_live

    def _shape_potential_bonus(
        self,
        rem_hand: list[str],
        melds: list[dict[str, Any]],
        missing_suit: str | None,
    ) -> float:
        bonus = 0.0
        cnt = Counter(rem_hand)
        suits = count_by_suit(rem_hand)
        for m in melds:
            for mt in m.get("tiles", []):
                if mt != "BACK":
                    suits[tile_suit(mt)] += 1

        total_tiles = sum(suits.values())
        if total_tiles > 0:
            max_suit_cnt = max(suits[s] for s in SUIT_CODES if s != missing_suit)
            # 清一色潜质
            if max_suit_cnt >= total_tiles - 1:
                bonus += 6.5
            elif max_suit_cnt >= total_tiles - 3:
                bonus += 2.0

        # 根与对子潜质
        gens = count_gens(rem_hand, melds)
        bonus += gens * 3.5

        pairs = sum(1 for v in cnt.values() if v >= 2)
        if not melds and pairs >= 4:
            bonus += (pairs - 3) * 3.0

        return bonus

    # ------------------------------------------------------------------ #
    # 辅助：多维读牌防守危险度
    # ------------------------------------------------------------------ #
    def _defense_weight(self, obs: PlayerObservation, min_sh: int) -> float:
        pending_gang = obs.rule_context.get("pending_gang_discard")
        if pending_gang is not None and pending_gang.get("seat") == obs.seat:
            # 杠后出牌，一旦点炮触发杠上炮+呼叫转移，极高防守
            return 14.0

        if obs.wall_remaining == 0:
            # 海底牌防海底炮
            return 11.0 if min_sh > 0 else 5.5

        # 评估场上对手听牌压力
        max_opp_pressure = 0.0
        ding_que_map = obs.rule_context.get("ding_que", {})
        seat_counts = obs.rule_context.get("seat_hand_counts", {})
        for opp in get_active_opponents(obs):
            p = 1.0
            opp_melds = obs.melds.get(opp, [])
            p += len(opp_melds) * 0.45
            if seat_counts.get(opp, 13) <= 4:
                p += 0.8
            # 检查最近是否连续摸切
            tsumo_streak = self._opponent_tsumogiri_streak(obs, opp, ding_que_map.get(opp))
            if tsumo_streak >= 2:
                p += 0.9
            if p > max_opp_pressure:
                max_opp_pressure = p

        base = 2.0
        if min_sh >= 2:
            base = 4.2
        elif min_sh == 1:
            base = 3.0
        elif min_sh == 0:
            base = 1.4

        if obs.wall_remaining <= 20:
            base *= 1.35

        return base * (0.7 + 0.35 * max_opp_pressure)

    def _opponent_tsumogiri_streak(
        self, obs: PlayerObservation, opp: int, opp_dq: str | None
    ) -> int:
        streak = 0
        for act in reversed(obs.recent_public_actions):
            if act.get("seat") != opp:
                continue
            if act.get("action_type") == "discard":
                tile = act.get("tile")
                if tile and tile != "BACK" and opp_dq and tile_suit(tile) == opp_dq:
                    break
                if act.get("tsumogiri"):
                    streak += 1
                else:
                    break
        return streak

    def _tile_danger(
        self, obs: PlayerObservation, tile: str, visible: Counter[str]
    ) -> float:
        suit = tile_suit(tile)
        rank = tile_rank(tile)
        ding_que_map = obs.rule_context.get("ding_que", {})
        seat_counts = obs.rule_context.get("seat_hand_counts", {})
        active_opps = get_active_opponents(obs)

        # 统计四家弃牌河中该牌出现次数
        discard_cnt = 0
        for dlist in obs.discards.values():
            discard_cnt += dlist.count(tile)

        # 自己手中准备打掉的这张也在 visible 中，外界可见为 visible[tile] - 1
        out_visible = max(0, visible.get(tile, 0) - 1)
        if out_visible >= 3:
            # 第4张绝张，仅防单吊/七对
            return 0.15

        total_danger = 0.0
        for opp in active_opps:
            opp_dq = ding_que_map.get(opp)
            # 对手缺门绝对安全
            if opp_dq == suit:
                continue

            opp_discards = obs.discards.get(opp, [])
            # 现物极安全
            if tile in opp_discards:
                total_danger += 0.03
                continue

            # 基础牌型危险度（中张 > 2/8 > 1/9）
            if 3 <= rank <= 7:
                base_d = 1.15
            elif rank in (2, 8):
                base_d = 0.85
            else:
                base_d = 0.55

            # 生张惩罚
            if discard_cnt == 0:
                base_d *= 1.35
            elif discard_cnt >= 2:
                base_d *= 0.65

            # 筋牌减危（仅针对非1张单吊）
            if seat_counts.get(opp, 13) > 1:
                suji_safe = False
                if rank == 1 and f"4{suit}" in opp_discards:
                    suji_safe = True
                elif rank == 2 and f"5{suit}" in opp_discards:
                    suji_safe = True
                elif rank == 3 and f"6{suit}" in opp_discards:
                    suji_safe = True
                elif rank == 4 and (f"1{suit}" in opp_discards or f"7{suit}" in opp_discards):
                    suji_safe = True
                elif rank == 5 and (f"2{suit}" in opp_discards or f"8{suit}" in opp_discards):
                    suji_safe = True
                elif rank == 6 and (f"3{suit}" in opp_discards or f"9{suit}" in opp_discards):
                    suji_safe = True
                elif rank == 7 and f"4{suit}" in opp_discards:
                    suji_safe = True
                elif rank == 8 and f"5{suit}" in opp_discards:
                    suji_safe = True
                elif rank == 9 and f"6{suit}" in opp_discards:
                    suji_safe = True
                if suji_safe:
                    base_d *= 0.55

            # 壁牌减危（某牌可见4张，切断顺子搭子）
            if rank <= 3 and visible.get(f"{rank + 1}{suit}", 0) >= 4:
                base_d *= 0.5
            elif rank >= 7 and visible.get(f"{rank - 1}{suit}", 0) >= 4:
                base_d *= 0.5

            # 对手清一色/副露威胁放大
            opp_melds = obs.melds.get(opp, [])
            threat = 1.0 + len(opp_melds) * 0.3
            if opp_melds:
                meld_suits = set()
                for m in opp_melds:
                    for mt in m.get("tiles", []):
                        if mt != "BACK":
                            meld_suits.add(tile_suit(mt))
                if len(meld_suits) == 1 and suit in meld_suits:
                    # 对手副露全为该花色，高度预警清一色
                    opp_suit_discards = sum(1 for dt in opp_discards if tile_suit(dt) == suit)
                    if opp_suit_discards <= 1:
                        threat *= 1.9

            if seat_counts.get(opp, 13) == 1:
                # 金钩钓单吊预警
                threat *= 1.6

            total_danger += base_d * threat

        return total_danger
