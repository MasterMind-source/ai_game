"""Sichuan Blood Battle (四川血战到底) atomic, fully configurable rule components."""

from __future__ import annotations

import asyncio
import random
from collections import Counter
from itertools import combinations
from typing import Any

from majiang.core.hand_eval import (
    can_win_hand,
    count_gens,
    enumerate_standard_decompositions,
    find_waiting_tiles,
    has_missing_suit_tile,
    is_seven_pairs,
)
from majiang.core.state import TableState
from majiang.core.tiles import (
    SUIT_CODES,
    SUITED_TILE_TYPES,
    count_all_visible_tiles,
    count_by_suit,
    is_terminal_or_honor,
    sort_tiles,
    tile_rank,
    tile_suit,
)
from majiang.core.types import Action, ActionType, ControllerKind, DecisionResult
from majiang.rules.interfaces import EmitEventFn, WinValidatorComponent
from majiang.rules.options import SichuanRuleOptions


def _maybe_emit_setup_chat(
    state: TableState,
    controller: Any,
    seat: int,
    decision: DecisionResult,
    emit_event: EmitEventFn,
) -> None:
    if not decision.utterance:
        return
    if controller.kind != ControllerKind.REALTIME_LLM or not controller.chat_enabled:
        return
    msg = {
        "seat": seat,
        "name": controller.config.name,
        "turn": state.turn_index,
        "text": decision.utterance,
    }
    state.chat_history.append(msg)
    emit_event("chat", seat, msg)


class Tiles108Suits:
    """108 suited tiles (W, T, B x 1..9 x 4 copies)."""

    name = "tiles_108_suits"
    candidate_tiles = SUITED_TILE_TYPES

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options = options or {}

    def build_wall(self, seed: int) -> list[str]:
        wall = [tile for tile in SUITED_TILE_TYPES for _ in range(4)]
        rng = random.Random(seed)
        rng.shuffle(wall)
        return wall


class SwapThreeSetupPhase:
    """四川换三张：支持同色/任意三张与随机/顺/逆/对家方向配置。"""

    name = "swap_three"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        opts = SichuanRuleOptions.model_validate(options or {})
        self.mode = opts.swap_three_mode
        self.direction_setting = opts.swap_three_direction

    def _build_swap_actions(self, seat: int, hand: list[str]) -> list[Action]:
        sorted_hand = sort_tiles(hand)
        seen: set[tuple[str, ...]] = set()
        actions: list[Action] = []

        if self.mode == "any_suit":
            for comb in combinations(sorted_hand, 3):
                key = tuple(comb)
                if key not in seen:
                    seen.add(key)
                    suits = {tile_suit(t) for t in key}
                    suit_meta = next(iter(suits)) if len(suits) == 1 else "MIX"
                    actions.append(
                        Action(
                            seat=seat,
                            action_type=ActionType.SWAP_THREE,
                            tiles=key,
                            metadata={"suit": suit_meta, "mode": "any_suit"},
                        )
                    )
            return actions

        by_suit: dict[str, list[str]] = {s: [] for s in SUIT_CODES}
        for tile in sorted_hand:
            by_suit[tile_suit(tile)].append(tile)

        for suit in SUIT_CODES:
            tiles = by_suit[suit]
            if len(tiles) < 3:
                continue
            for comb in combinations(tiles, 3):
                key = tuple(comb)
                if key not in seen:
                    seen.add(key)
                    actions.append(
                        Action(
                            seat=seat,
                            action_type=ActionType.SWAP_THREE,
                            tiles=key,
                            metadata={"suit": suit, "mode": "same_suit"},
                        )
                    )

        # Defensive fallback for exotic/custom short hands with no suit >= 3 tiles
        if not actions and len(sorted_hand) >= 3:
            for comb in combinations(sorted_hand, 3):
                key = tuple(comb)
                if key not in seen:
                    seen.add(key)
                    actions.append(
                        Action(
                            seat=seat,
                            action_type=ActionType.SWAP_THREE,
                            tiles=key,
                            metadata={"suit": "MIX", "mode": "fallback_any_suit"},
                        )
                    )
        return actions

    async def run_setup(
        self,
        state: TableState,
        controllers: dict[int, Any],
        emit_event: EmitEventFn,
    ) -> None:
        async def _ask_seat(seat: int) -> tuple[int, Action]:
            legal = self._build_swap_actions(seat, state.hands[seat])
            obs = state.build_fair_observation(seat, legal)
            decision = await controllers[seat].decide(obs)
            _maybe_emit_setup_chat(state, controllers[seat], seat, decision, emit_event)
            chosen = decision.action
            if chosen not in legal:
                chosen = legal[0]
            return seat, chosen

        results = await asyncio.gather(*(_ask_seat(s) for s in range(4)))
        chosen_map: dict[int, tuple[str, ...]] = {seat: act.tiles for seat, act in results}

        if self.direction_setting == "random":
            rng = random.Random(state.seed ^ 0x5A3C)
            direction = rng.choice(["clockwise", "counterclockwise", "opposite"])
        else:
            direction = self.direction_setting

        shift = {"clockwise": 1, "counterclockwise": 3, "opposite": 2}[direction]

        for seat in range(4):
            for t in chosen_map[seat]:
                state.hands[seat].remove(t)

        received_map: dict[int, list[str]] = {}
        for seat in range(4):
            target = (seat + shift) % 4
            incoming = list(chosen_map[seat])
            state.hands[target].extend(incoming)
            state.hands[target] = sort_tiles(state.hands[target])
            received_map[target] = incoming

        state.rule_state["swap_three"] = {
            "mode": self.mode,
            "direction": direction,
            "given": {s: list(tiles) for s, tiles in chosen_map.items()},
            "received": received_map,
        }
        emit_event(
            "swap_three",
            None,
            {
                "mode": self.mode,
                "direction": direction,
                "given": {str(s): list(tiles) for s, tiles in chosen_map.items()},
                "received": {str(s): tiles for s, tiles in received_map.items()},
            },
        )


class DingQueSetupPhase:
    """四川定缺：每家在万/条/筒中选定一门缺花色。"""

    name = "ding_que"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options = options or {}

    async def run_setup(
        self,
        state: TableState,
        controllers: dict[int, Any],
        emit_event: EmitEventFn,
    ) -> None:
        async def _ask_seat(seat: int) -> tuple[int, str]:
            legal = [
                Action(seat=seat, action_type=ActionType.DING_QUE, metadata={"suit": s})
                for s in SUIT_CODES
            ]
            obs = state.build_fair_observation(seat, legal)
            decision = await controllers[seat].decide(obs)
            _maybe_emit_setup_chat(state, controllers[seat], seat, decision, emit_event)
            suit = decision.action.metadata.get("suit")
            if suit not in SUIT_CODES:
                counts = count_by_suit(state.hands[seat])
                suit = min(SUIT_CODES, key=lambda s: counts[s])
            return seat, suit

        results = await asyncio.gather(*(_ask_seat(s) for s in range(4)))
        ding_que = {seat: suit for seat, suit in results}
        state.rule_state["ding_que"] = ding_que
        emit_event("ding_que", None, {"ding_que": {str(s): v for s, v in ding_que.items()}})


class SichuanMissingSuitValidator:
    """胡牌校验：可配置缺门约束、七对与龙七对开关。"""

    name = "sichuan_missing_suit_validator"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        opts = SichuanRuleOptions.model_validate(options or {})
        self.enable_ding_que = opts.enable_ding_que
        self.allow_seven_pairs = opts.fan_rules.seven_pairs.enabled
        self.allow_dragon_seven_pairs = opts.allow_dragon_seven_pairs

    def can_win(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        context: dict[str, Any],
    ) -> bool:
        missing_suit = context.get("missing_suit") if self.enable_ding_que else None
        return can_win_hand(
            hand,
            melds,
            missing_suit=missing_suit,
            allow_seven_pairs=self.allow_seven_pairs,
            allow_dragon_seven_pairs=self.allow_dragon_seven_pairs,
        )


class SichuanPengGangOnlyRules:
    """川麻动作规则：支持配置缺门强打、缺门禁杠、抢杠胡开关、一炮多响/截胡、过胡锁作用域。"""

    name = "sichuan_peng_gang_only"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        opts = SichuanRuleOptions.model_validate(options or {})
        self.opts = opts
        self.allow_multi_hu = opts.allow_multi_hu

    def get_self_turn_actions(
        self,
        state: TableState,
        seat: int,
        win_validator: WinValidatorComponent,
        *,
        drawn_tile: str | None = None,
        after_peng: bool = False,
    ) -> list[Action]:
        hand = state.hands[seat]
        melds = state.melds[seat]
        missing_suit = (
            state.rule_state.get("ding_que", {}).get(seat)
            if self.opts.enable_ding_que
            else None
        )
        actions: list[Action] = []

        # 1. Zimo win
        if not after_peng and win_validator.can_win(
            hand, melds, {"missing_suit": missing_suit}
        ):
            actions.append(
                Action(
                    seat=seat,
                    action_type=ActionType.HU,
                    tiles=(drawn_tile,) if drawn_tile else (),
                    metadata={"win_kind": "zimo"},
                )
            )

        # 2. Concealed Gang & Add-to-Peng Gang (requires wall remaining)
        if len(state.wall) > 0:
            counts = Counter(hand)
            if not after_peng:
                for tile in sort_tiles(counts.keys()):
                    blocked_missing = (
                        self.opts.gang_requires_non_missing
                        and missing_suit is not None
                        and tile_suit(tile) == missing_suit
                    )
                    if counts[tile] == 4 and not blocked_missing:
                        actions.append(
                            Action(
                                seat=seat,
                                action_type=ActionType.GANG_AN,
                                tiles=(tile, tile, tile, tile),
                            )
                        )

            for meld in melds:
                if meld.get("type") == "peng":
                    peng_tile = meld["tiles"][0]
                    blocked_missing = (
                        self.opts.gang_requires_non_missing
                        and missing_suit is not None
                        and tile_suit(peng_tile) == missing_suit
                    )
                    if counts[peng_tile] >= 1 and not blocked_missing:
                        actions.append(
                            Action(
                                seat=seat,
                                action_type=ActionType.GANG_BU,
                                tiles=(peng_tile,),
                            )
                        )

        # 3. Discard actions
        if self.opts.must_discard_missing_first and missing_suit:
            missing_tiles = [t for t in hand if tile_suit(t) == missing_suit]
            discard_candidates = sort_tiles(set(missing_tiles if missing_tiles else hand))
        else:
            discard_candidates = sort_tiles(set(hand))

        for tile in discard_candidates:
            actions.append(
                Action(
                    seat=seat,
                    action_type=ActionType.DISCARD,
                    tiles=(tile,),
                )
            )

        return actions

    def _is_hu_locked(self, state: TableState, seat: int, discard_tile: str) -> bool:
        if not self.opts.enable_pass_hu_lock:
            return False
        if self.opts.pass_hu_lock_scope == "same_tile":
            locked_tiles: set[str] = state.rule_state.get("missed_win_tiles", {}).get(seat, set())
            return discard_tile in locked_tiles
        missed_seats: set[int] = state.rule_state.get("missed_win_seats", set())
        return seat in missed_seats

    def get_discard_response_actions(
        self,
        state: TableState,
        seat: int,
        discard_seat: int,
        discard_tile: str,
        win_validator: WinValidatorComponent,
        *,
        is_rob_gang: bool = False,
    ) -> list[Action]:
        hand = state.hands[seat]
        melds = state.melds[seat]
        missing_suit = (
            state.rule_state.get("ding_que", {}).get(seat)
            if self.opts.enable_ding_que
            else None
        )

        actions: list[Action] = [Action(seat=seat, action_type=ActionType.PASS)]

        if is_rob_gang and not self.opts.allow_rob_gang:
            return actions

        # 1. Dianpao / Rob-gang Hu
        if not self._is_hu_locked(state, seat, discard_tile):
            test_hand = [*hand, discard_tile]
            if win_validator.can_win(test_hand, melds, {"missing_suit": missing_suit}):
                actions.append(
                    Action(
                        seat=seat,
                        action_type=ActionType.HU,
                        tiles=(discard_tile,),
                        target_seat=discard_seat,
                        metadata={"win_kind": "rob_gang" if is_rob_gang else "dianpao"},
                    )
                )

        if is_rob_gang:
            return actions

        if (
            self.opts.gang_requires_non_missing
            and missing_suit
            and tile_suit(discard_tile) == missing_suit
        ):
            return actions

        cnt = hand.count(discard_tile)
        if cnt >= 3 and len(state.wall) > 0:
            actions.append(
                Action(
                    seat=seat,
                    action_type=ActionType.GANG_MING,
                    tiles=(discard_tile, discard_tile, discard_tile, discard_tile),
                    target_seat=discard_seat,
                )
            )

        if cnt >= 2:
            actions.append(
                Action(
                    seat=seat,
                    action_type=ActionType.PENG,
                    tiles=(discard_tile, discard_tile, discard_tile),
                    target_seat=discard_seat,
                )
            )

        return actions

    def resolve_responses(
        self, proposals: list[Action], discard_seat: int
    ) -> list[Action]:
        active = [a for a in proposals if a.action_type != ActionType.PASS]
        if not active:
            return []

        def _seat_order(act: Action) -> int:
            return (act.seat - discard_seat) % 4

        hus = sorted(
            (a for a in active if a.action_type == ActionType.HU), key=_seat_order
        )
        if hus:
            return hus if self.allow_multi_hu else [hus[0]]

        gangs = sorted(
            (a for a in active if a.action_type == ActionType.GANG_MING),
            key=_seat_order,
        )
        if gangs:
            return [gangs[0]]

        pengs = sorted(
            (a for a in active if a.action_type == ActionType.PENG), key=_seat_order
        )
        if pengs:
            return [pengs[0]]

        return []


class SichuanBloodScoring:
    """四川血战到底全可装配算番与计分引擎：
    - 刮风下雨（点杠/刮风/下雨倍数、总开关、即时刮风）
    - 全项番型独立开关（含门清、中张变体、自摸加番/加底/不加、封顶/不封顶）
    - 呼叫转移、杠上开花包赔
    - 流局查花猪、查大叫、未听牌退税（跳过已呼叫转移杠钱）
    """

    name = "sichuan_blood_scoring"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.opts = SichuanRuleOptions.model_validate(options or {})
        self.base_score: int = self.opts.base_score
        self.max_multiplier: int = self.opts.max_fan  # 0 = uncapped

    def _active_seats(self, state: TableState) -> list[int]:
        winners = set(state.rule_state.get("winners", []))
        return [s for s in range(4) if s not in winners]

    def _transfer(
        self,
        state: TableState,
        from_seat: int,
        to_seat: int,
        amount: int,
        reason: str,
    ) -> dict[str, Any]:
        state.scores[from_seat] -= amount
        state.scores[to_seat] += amount
        rec = {
            "from_seat": from_seat,
            "to_seat": to_seat,
            "amount": amount,
            "reason": reason,
        }
        state.rule_state.setdefault("score_ledger", []).append(rec)
        return rec

    def score_gang(
        self,
        state: TableState,
        seat: int,
        gang_type: str,
        from_seat: int | None,
        tile: str,
        *,
        is_immediate: bool = True,
    ) -> dict[str, Any]:
        """刮风下雨即时杠钱结算（受 enable_gang_scoring 及各项倍数/即时规则控制）。"""
        transfers: list[dict[str, Any]] = []
        active_others = [s for s in self._active_seats(state) if s != seat]

        if self.opts.enable_gang_scoring:
            if gang_type == "gang_ming" and from_seat is not None and self.opts.dian_gang_points > 0:
                amt = self.opts.dian_gang_points * self.base_score
                transfers.append(self._transfer(state, from_seat, seat, amt, "dian_gang"))
            elif gang_type == "gang_bu" and self.opts.gua_feng_points > 0:
                if not self.opts.gua_feng_immediate_only or is_immediate:
                    amt = self.opts.gua_feng_points * self.base_score
                    for other in active_others:
                        transfers.append(self._transfer(state, other, seat, amt, "gua_feng"))
            elif gang_type == "gang_an" and self.opts.xia_yu_points > 0:
                amt = self.opts.xia_yu_points * self.base_score
                for other in active_others:
                    transfers.append(self._transfer(state, other, seat, amt, "xia_yu"))

        total_collected = sum(t["amount"] for t in transfers)
        gang_record = {
            "seat": seat,
            "gang_type": gang_type,
            "from_seat": from_seat,
            "tile": tile,
            "is_immediate": is_immediate,
            "total_amount": total_collected,
            "transferred": False,
            "transfers": transfers,
        }
        state.rule_state.setdefault("gang_records", []).append(gang_record)
        return gang_record

    def evaluate_hand_fan(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        extra_flags: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Calculate highest-scoring Sichuan fan breakdown honoring all fan_rules toggles."""
        extra_flags = extra_flags or {}
        fr = self.opts.fan_rules
        all_tiles = list(count_all_visible_tiles(hand, melds).elements())
        suits = {tile_suit(t) for t in all_tiles}
        is_qingyise = len(suits) == 1
        gens = count_gens(hand, melds)
        is_menqing = all(m.get("type") == "gang_an" for m in melds)
        is_zhongzhang = all(2 <= tile_rank(t) <= 8 for t in all_tiles)

        candidates: list[tuple[int, list[dict[str, Any]]]] = []

        # Case A: Seven pairs (distinguishes 暗七对 / 龙七对 / 双龙七对 / 三龙七对)
        if fr.seven_pairs.enabled and is_seven_pairs(
            hand, melds, allow_four_as_two_pairs=self.opts.allow_dragon_seven_pairs
        ):
            fans: list[dict[str, Any]] = []
            if fr.gen.enabled and gens > 0:
                dragon_names = {1: "龙七对", 2: "双龙七对", 3: "三龙七对"}
                dragon_name = dragon_names.get(gens, f"{gens}龙七对")
                fans.append(
                    {"name": dragon_name, "fan": fr.seven_pairs.fan + gens * fr.gen.fan}
                )
            else:
                fans.append({"name": "暗七对", "fan": fr.seven_pairs.fan})
            if fr.qing_yi_se.enabled and is_qingyise:
                fans.append({"name": "清一色", "fan": fr.qing_yi_se.fan})
            if fr.zhong_zhang.enabled and is_zhongzhang:
                fans.append({"name": "中张", "fan": fr.zhong_zhang.fan})
            total_fan = sum(item["fan"] for item in fans)
            candidates.append((total_fan, fans))

        # Case B: Standard 3n+2 decompositions
        decomps = enumerate_standard_decompositions(hand)
        for decomp in decomps:
            fans = []
            open_triplets_only = all(
                m.get("type") in ("peng", "gang_ming", "gang_an", "gang_bu")
                for m in melds
            )
            concealed_triplets_only = all(u.kind == "triplet" for u in decomp.melds)
            is_duiduihu = open_triplets_only and concealed_triplets_only

            all_groups_have_terminal = is_terminal_or_honor(decomp.pair) and all(
                any(is_terminal_or_honor(t) for t in u.tiles) for u in decomp.melds
            ) and all(
                any(is_terminal_or_honor(t) for t in m.get("tiles", ())) for m in melds
            )
            is_jiangdui = is_duiduihu and all(tile_rank(t) in (2, 5, 8) for t in all_tiles)

            if fr.jiang_dui.enabled and is_jiangdui:
                fans.append({"name": "将对", "fan": fr.jiang_dui.fan})
            elif fr.dui_dui_hu.enabled and is_duiduihu:
                fans.append({"name": "对对胡", "fan": fr.dui_dui_hu.fan})

            if fr.qing_yi_se.enabled and is_qingyise:
                fans.append({"name": "清一色", "fan": fr.qing_yi_se.fan})

            if fr.dai_yao_jiu.enabled and all_groups_have_terminal:
                fans.append({"name": "带幺九", "fan": fr.dai_yao_jiu.fan})

            if fr.jin_gou_diao.enabled and len(melds) == 4 and len(hand) == 2:
                fans.append({"name": "金钩钓", "fan": fr.jin_gou_diao.fan})

            if fr.men_qing.enabled and is_menqing:
                fans.append({"name": "门前清", "fan": fr.men_qing.fan})

            if fr.zhong_zhang.enabled and is_zhongzhang:
                fans.append({"name": "中张", "fan": fr.zhong_zhang.fan})

            if fr.gen.enabled and gens > 0:
                fans.append({"name": f"根x{gens}", "fan": gens * fr.gen.fan})

            if not fans:
                fans.append({"name": "平胡", "fan": 0})

            total_fan = sum(item["fan"] for item in fans)
            candidates.append((total_fan, fans))

        if not candidates:
            fan_items = [{"name": "平胡", "fan": 0}]
        else:
            _base_fan, fan_items = max(candidates, key=lambda x: x[0])

        fan_items = list(fan_items)
        # Situational bonus fans
        is_zimo = bool(extra_flags.get("zimo"))
        if is_zimo and self.opts.zimo_rule == "add_fan":
            fan_items.append({"name": "自摸加番", "fan": 1})
        elif is_zimo and self.opts.zimo_rule == "add_base":
            fan_items.append({"name": "自摸加底", "fan": 0})

        if extra_flags.get("gang_shang_hua"):
            fan_items.append({"name": "杠上开花", "fan": 1})
        if extra_flags.get("gang_shang_pao"):
            fan_items.append({"name": "杠上炮", "fan": 1})
        if extra_flags.get("rob_gang"):
            fan_items.append({"name": "抢杠胡", "fan": 1})
        if fr.haidi.enabled:
            if extra_flags.get("haidi_zimo") or (extra_flags.get("haidi") and is_zimo):
                fan_items.append({"name": "海底捞月", "fan": fr.haidi.fan})
            elif extra_flags.get("haidi_pao") or (extra_flags.get("haidi") and not is_zimo):
                fan_items.append({"name": "海底炮", "fan": fr.haidi.fan})
        if fr.tian_di_hu.enabled and extra_flags.get("tianhu"):
            fan_items.append({"name": "天胡", "fan": fr.tian_di_hu.fan})
        if fr.tian_di_hu.enabled and extra_flags.get("dihu"):
            fan_items.append({"name": "地胡", "fan": fr.tian_di_hu.fan})

        total_fan = sum(item["fan"] for item in fan_items)
        raw_multiplier = 2**total_fan
        multiplier = (
            min(raw_multiplier, self.max_multiplier)
            if self.max_multiplier > 0
            else raw_multiplier
        )
        points = multiplier * self.base_score
        if is_zimo and self.opts.zimo_rule == "add_base":
            points += self.base_score

        return {
            "total_fan": total_fan,
            "multiplier": multiplier,
            "points": points,
            "items": fan_items,
        }

    def score_win(
        self,
        state: TableState,
        winner_seat: int,
        win_tile: str,
        win_kind: str,
        from_seat: int | None,
        extra_flags: dict[str, Any],
    ) -> dict[str, Any]:
        hand = list(state.hands[winner_seat])
        if win_kind in ("dianpao", "rob_gang"):
            hand = [*hand, win_tile]

        # Determine if point-gang flower is settled as dianpao (no zimo bonus!)
        gang_hua_payer = extra_flags.get("last_gang_from_seat")
        is_point_gang_flower_bao = (
            win_kind == "zimo"
            and bool(extra_flags.get("gang_shang_hua"))
            and extra_flags.get("last_gang_type") == "gang_ming"
            and gang_hua_payer is not None
            and self.opts.gang_shang_hua_rule == "as_dianpao"
        )

        flags = dict(extra_flags)
        if win_kind == "zimo" and not is_point_gang_flower_bao:
            flags["zimo"] = True
        elif win_kind == "rob_gang":
            flags["rob_gang"] = True

        eval_res = self.evaluate_hand_fan(hand, state.melds[winner_seat], flags)
        points = eval_res["points"]
        transfers: list[dict[str, Any]] = []
        effective_from_seat = from_seat

        if is_point_gang_flower_bao:
            effective_from_seat = int(gang_hua_payer)
            transfers.append(
                self._transfer(
                    state,
                    effective_from_seat,
                    winner_seat,
                    points,
                    "win_gang_shang_hua_dianpao",
                )
            )
        elif win_kind == "zimo":
            payers = [s for s in self._active_seats(state) if s != winner_seat]
            for payer in payers:
                transfers.append(
                    self._transfer(state, payer, winner_seat, points, "win_zimo")
                )
        elif from_seat is not None:
            transfers.append(
                self._transfer(
                    state, from_seat, winner_seat, points, f"win_{win_kind}"
                )
            )

        # Call Transfer (呼叫转移): gang_shang_pao transfers the preceding gang earnings to winner
        call_transfer_amount = 0
        if (
            self.opts.call_transfer
            and win_kind == "dianpao"
            and bool(extra_flags.get("gang_shang_pao"))
            and from_seat is not None
        ):
            gang_rec = extra_flags.get("call_transfer_record")
            if (
                isinstance(gang_rec, dict)
                and not gang_rec.get("transferred")
                and gang_rec.get("seat") == from_seat
                and int(gang_rec.get("total_amount", 0)) > 0
            ):
                call_transfer_amount = int(gang_rec["total_amount"])
                gang_rec["transferred"] = True
                transfers.append(
                    self._transfer(
                        state,
                        from_seat,
                        winner_seat,
                        call_transfer_amount,
                        "call_transfer",
                    )
                )

        return {
            "winner_seat": winner_seat,
            "win_tile": win_tile,
            "win_kind": win_kind,
            "from_seat": effective_from_seat,
            "call_transfer_amount": call_transfer_amount,
            **eval_res,
            "transfers": transfers,
        }

    def score_exhaustive_draw(
        self,
        state: TableState,
        win_validator: WinValidatorComponent,
        candidate_tiles: tuple[str, ...],
    ) -> dict[str, Any]:
        """流局结算：按配置执行查花猪 -> 查大叫 -> 未听牌退税。"""
        remaining = self._active_seats(state)
        if len(remaining) <= 1:
            return {"flower_pigs": [], "ting_map": {}, "transfers": []}

        ding_que = state.rule_state.get("ding_que", {}) if self.opts.enable_ding_que else {}
        flower_pigs: list[int] = []
        ting_best_points: dict[int, int] = {}
        ting_tiles_map: dict[int, list[str]] = {}

        for seat in remaining:
            ms = ding_que.get(seat)
            if (
                self.opts.enable_ding_que
                and self.opts.check_flower_pig
                and has_missing_suit_tile(state.hands[seat], state.melds[seat], ms)
            ):
                flower_pigs.append(seat)
                ting_tiles_map[seat] = []
                continue

            waits = find_waiting_tiles(
                state.hands[seat],
                state.melds[seat],
                candidate_tiles=candidate_tiles,
                missing_suit=ms,
                allow_seven_pairs=self.opts.fan_rules.seven_pairs.enabled,
                allow_dragon_seven_pairs=self.opts.allow_dragon_seven_pairs,
            )
            ting_tiles_map[seat] = waits
            if waits:
                best_pts = max(
                    self.evaluate_hand_fan(
                        [*state.hands[seat], w], state.melds[seat], {}
                    )["points"]
                    for w in waits
                )
                ting_best_points[seat] = best_pts

        transfers: list[dict[str, Any]] = []

        # 1. 查花猪 (uses explicit flower_pig_multiplier if set, otherwise max_fan, fallback 16 when uncapped)
        non_pigs = [s for s in remaining if s not in flower_pigs]
        if self.opts.flower_pig_multiplier > 0:
            pig_mult = self.opts.flower_pig_multiplier
        else:
            pig_mult = self.max_multiplier if self.max_multiplier > 0 else 16
        max_pts = pig_mult * self.base_score
        for pig in flower_pigs:
            for other in non_pigs:
                transfers.append(
                    self._transfer(state, pig, other, max_pts, "cha_hua_zhu")
                )

        # 2. 查大叫
        if self.opts.check_ting:
            not_ting = [s for s in non_pigs if s not in ting_best_points]
            for loser in not_ting:
                for winner, pts in ting_best_points.items():
                    transfers.append(
                        self._transfer(state, loser, winner, pts, "cha_da_jiao")
                    )

        # 3. 退税（跳过已被呼叫转移的杠记录，避免重复退还）
        if self.opts.enable_gang_scoring and self.opts.enable_tui_shui:
            unqualified = {s for s in remaining if s not in ting_best_points}
            for rec in state.rule_state.get("gang_records", []):
                if rec.get("transferred"):
                    continue
                gang_seat = rec["seat"]
                if gang_seat in unqualified:
                    for tr in rec["transfers"]:
                        transfers.append(
                            self._transfer(
                                state,
                                gang_seat,
                                tr["from_seat"],
                                tr["amount"],
                                "tui_shui",
                            )
                        )

        return {
            "flower_pigs": flower_pigs,
            "ting_map": {str(s): tiles for s, tiles in ting_tiles_map.items()},
            "ting_best_points": {str(s): pts for s, pts in ting_best_points.items()},
            "transfers": transfers,
        }


class BloodBattleUntilOneLeft:
    """血战到底结束条件：已胡 3 人（仅剩 1 名活跃玩家）或牌山耗尽。"""

    name = "blood_battle_until_one_left"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options = options or {}

    def should_end_round(self, state: TableState) -> bool:
        winners = state.rule_state.get("winners", [])
        return len(winners) >= 3 or len(state.wall) == 0
