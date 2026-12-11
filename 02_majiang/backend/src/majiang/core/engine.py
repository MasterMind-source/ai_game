"""Core Mahjong state machine supporting pluggable rules, blood battle, multi-hu, call transfer, and replay."""

from __future__ import annotations

import asyncio
import inspect
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from majiang.core.events import GameEvent
from majiang.core.pace import PaceController
from majiang.core.settlement import RoundSettlement
from majiang.core.state import TableState
from majiang.core.tiles import sort_tiles
from majiang.core.types import Action, ActionType, ControllerKind, DecisionResult
from majiang.rules.interfaces import AssembledRuleSet

EventListener = Callable[[GameEvent], Any]


@dataclass
class GameEngine:
    """Drives a Mahjong round using an assembled RuleSet and 4 PlayerControllers."""

    rule_set: AssembledRuleSet
    controllers: dict[int, Any]
    pace: PaceController = field(default_factory=PaceController)
    event_listeners: list[EventListener] = field(default_factory=list)
    events: list[GameEvent] = field(default_factory=list)
    state: TableState | None = None
    _seq: int = 0

    def _record_public_action(self, event_type: str, seat: int | None, payload: dict[str, Any]) -> None:
        """Append strictly public table actions to state.public_action_log (never leaks private tiles)."""
        assert self.state is not None
        if seat is None:
            return
        entry: dict[str, Any] | None = None
        if event_type == "discard":
            entry = {
                "turn": self.state.turn_index,
                "seat": seat,
                "action": "discard",
                "tile": payload.get("tile"),
                "tsumogiri": bool(payload.get("tsumogiri", False)),
            }
        elif event_type in ("peng", "gang_ming"):
            entry = {
                "turn": self.state.turn_index,
                "seat": seat,
                "action": event_type,
                "tile": payload.get("tile"),
                "from_seat": payload.get("from_seat"),
            }
        elif event_type == "chi":
            entry = {
                "turn": self.state.turn_index,
                "seat": seat,
                "action": "chi",
                "tiles": list(payload.get("tiles", [])),
                "from_seat": payload.get("from_seat"),
            }
        elif event_type == "gang_bu":
            entry = {"turn": self.state.turn_index, "seat": seat, "action": "gang_bu", "tile": payload.get("tile")}
        elif event_type == "gang_an":
            # Concealed gang tile is NEVER exposed in public_action_log (strict fair isolation)
            entry = {"turn": self.state.turn_index, "seat": seat, "action": "gang_an", "tile": "BACK"}
        elif event_type == "hu":
            entry = {
                "turn": self.state.turn_index,
                "seat": seat,
                "action": "hu",
                "win_kind": payload.get("win_kind"),
                "tile": payload.get("tile"),
                "from_seat": payload.get("from_seat"),
            }
        elif event_type == "ding_que":
            entry = {"turn": self.state.turn_index, "seat": seat, "action": "ding_que", "suit": payload.get("suit")}

        if entry is not None:
            self.state.public_action_log.append(entry)
            if len(self.state.public_action_log) > 64:
                self.state.public_action_log = self.state.public_action_log[-64:]

    def _emit(self, event_type: str, seat: int | None, payload: dict[str, Any]) -> GameEvent:
        assert self.state is not None
        self._record_public_action(event_type, seat, payload)
        self._seq += 1
        evt = GameEvent(
            seq=self._seq,
            event_type=event_type,
            round_id=self.state.round_id,
            seat=seat,
            payload=payload,
        )
        self.events.append(evt)
        for listener in self.event_listeners:
            listener(evt)
        return evt

    def _active_seats(self) -> list[int]:
        assert self.state is not None
        winners = set(self.state.rule_state.get("winners", []))
        return [s for s in range(4) if s not in winners]

    def _next_active_seat(self, after_seat: int) -> int | None:
        assert self.state is not None
        winners = set(self.state.rule_state.get("winners", []))
        for offset in range(1, 5):
            cand = (after_seat + offset) % 4
            if cand not in winners:
                return cand
        return None

    def _maybe_emit_chat(self, seat: int, decision: DecisionResult) -> None:
        assert self.state is not None
        if not decision.utterance:
            return
        ctrl = self.controllers[seat]
        if ctrl.kind != ControllerKind.REALTIME_LLM or not ctrl.chat_enabled:
            return
        msg = {
            "seat": seat,
            "name": ctrl.config.name,
            "turn": self.state.turn_index,
            "text": decision.utterance,
        }
        self.state.chat_history.append(msg)
        self._emit("chat", seat, msg)

    async def _ask_controller(
        self, seat: int, legal_actions: list[Action]
    ) -> DecisionResult:
        assert self.state is not None
        obs = self.state.build_fair_observation(seat, legal_actions)
        decision: DecisionResult = await self.controllers[seat].decide(obs)
        if decision.action not in legal_actions:
            decision = DecisionResult(
                action=legal_actions[0],
                utterance=decision.utterance,
                reasoning_summary=decision.reasoning_summary,
                used_fallback=True,
                latency_ms=decision.latency_ms,
            )
        self._maybe_emit_chat(seat, decision)
        return decision

    async def _run_discard_response_window(
        self,
        discard_seat: int,
        discard_tile: str,
        *,
        is_rob_gang: bool = False,
    ) -> list[Action]:
        assert self.state is not None
        other_active = [s for s in self._active_seats() if s != discard_seat]
        candidate_requests: list[tuple[int, list[Action]]] = []

        for seat in other_active:
            legal = self.rule_set.action_rules.get_discard_response_actions(
                self.state,
                seat,
                discard_seat,
                discard_tile,
                self.rule_set.win_validator,
                is_rob_gang=is_rob_gang,
            )
            if len(legal) > 1:
                candidate_requests.append((seat, legal))

        if not candidate_requests:
            return []

        decisions = await asyncio.gather(
            *(self._ask_controller(seat, legal) for seat, legal in candidate_requests)
        )
        proposals: list[Action] = []
        missed_win_seats: set[int] = self.state.rule_state.setdefault(
            "missed_win_seats", set()
        )
        missed_win_tiles: dict[int, set[str]] = self.state.rule_state.setdefault(
            "missed_win_tiles", {i: set() for i in range(4)}
        )

        for (seat, legal), dec in zip(candidate_requests, decisions):
            had_hu = any(a.action_type == ActionType.HU for a in legal)
            if had_hu and dec.action.action_type != ActionType.HU:
                missed_win_seats.add(seat)
                missed_win_tiles.setdefault(seat, set()).add(discard_tile)
            proposals.append(dec.action)

        return self.rule_set.action_rules.resolve_responses(proposals, discard_seat)

    def _call_score_gang(
        self,
        seat: int,
        gang_type: str,
        from_seat: int | None,
        tile: str,
        *,
        is_immediate: bool = True,
    ) -> dict[str, Any]:
        assert self.state is not None
        sig = inspect.signature(self.rule_set.scoring.score_gang)
        if "is_immediate" in sig.parameters:
            return self.rule_set.scoring.score_gang(
                self.state, seat, gang_type, from_seat, tile, is_immediate=is_immediate
            )
        return self.rule_set.scoring.score_gang(self.state, seat, gang_type, from_seat, tile)

    def _deal_initial_hands(self, dealer_seat: int) -> None:
        assert self.state is not None
        wall = self.state.wall
        for seat in range(4):
            count = 14 if seat == dealer_seat else 13
            self.state.hands[seat] = sort_tiles([wall.pop(0) for _ in range(count)])

        self._emit(
            "deal",
            dealer_seat,
            {
                "dealer_seat": dealer_seat,
                "hand_sizes": {str(s): len(self.state.hands[s]) for s in range(4)},
                "wall_remaining": len(self.state.wall),
            },
        )

    async def run_round(
        self,
        seed: int,
        round_id: str = "round_001",
        dealer_seat: int = 0,
        initial_scores: dict[int, int] | None = None,
    ) -> RoundSettlement:
        """Execute a complete round from deal to settlement and return RoundSettlement."""
        if set(self.controllers.keys()) != {0, 1, 2, 3}:
            raise ValueError("GameEngine requires exactly 4 controllers for seats 0..3.")

        self.events = []
        self._seq = 0
        default_init = int(self.rule_set.options.get("initial_points", 100))
        start_scores = (
            dict(initial_scores)
            if initial_scores is not None
            else {s: default_init for s in range(4)}
        )

        wall = self.rule_set.tile_set.build_wall(seed)
        initial_total_tiles = len(wall)

        # Deterministic 2d6 opening dice roll (separate RNG so wall shuffle stays seed-identical)
        dice_rng = random.Random(seed ^ 0x5D1CE)
        dice = [dice_rng.randint(1, 6), dice_rng.randint(1, 6)]
        dice_sum = dice[0] + dice[1]
        open_seat = (dealer_seat + (dice_sum - 1)) % 4
        open_stack = min(dice[0], dice[1])

        self.state = TableState(
            round_id=round_id,
            rule_id=self.rule_set.rule_id,
            seed=seed,
            dealer_seat=dealer_seat,
            current_seat=dealer_seat,
            turn_index=0,
            wall=wall,
            scores=dict(start_scores),
            rule_state={
                "winners": [],
                "win_records": [],
                "gang_records": [],
                "score_ledger": [],
                "missed_win_seats": set(),
                "missed_win_tiles": {i: set() for i in range(4)},
                "robbed_tiles": [],
                "next_draw_from_back": False,
                "dice": dice,
                "dice_sum": dice_sum,
                "open_seat": open_seat,
                "open_stack": open_stack,
                "last_drawn_seat": None,
                "last_drawn_tile": None,
                "pending_gang_discard": None,
            },
        )

        self._emit(
            "round_start",
            dealer_seat,
            {
                "rule_id": self.rule_set.rule_id,
                "display_name": self.rule_set.display_name,
                "seed": seed,
                "dealer_seat": dealer_seat,
                "options": self.rule_set.options,
                "initial_scores": {str(s): v for s, v in start_scores.items()},
            },
        )

        self._emit(
            "dice_roll",
            dealer_seat,
            {
                "dice": dice,
                "sum": dice_sum,
                "dealer_seat": dealer_seat,
                "open_seat": open_seat,
                "open_stack": open_stack,
            },
        )

        # 1. Deal initial hands (dealer 14, others 13)
        self._deal_initial_hands(dealer_seat)

        # 2. Run pluggable setup phases (e.g. swap_three -> ding_que)
        for phase in self.rule_set.setup_phases:
            await phase.run_setup(self.state, self.controllers, self._emit)
            await self.pace.wait_tick()

        # 3. Main turn state machine
        seat = dealer_seat
        need_draw = False
        after_peng = False
        after_gang = False
        last_gang_type: str | None = None
        last_gang_from_seat: int | None = None
        last_gang_record: dict[str, Any] | None = None
        drawn_tile: str | None = None
        is_opening_turn = True
        first_discard_done = False

        while not self.state.finished:
            if self.rule_set.round_flow.should_end_round(self.state):
                break

            self.state.current_seat = seat
            self.state.turn_index += 1
            self.state.rule_state["next_draw_from_back"] = bool(after_gang)

            # Draw phase
            if need_draw:
                if not self.state.wall:
                    break
                drawn_tile = self.state.wall.pop() if after_gang else self.state.wall.pop(0)
                self.state.hands[seat].append(drawn_tile)
                self.state.hands[seat] = sort_tiles(self.state.hands[seat])
                self.state.rule_state["last_drawn_seat"] = seat
                self.state.rule_state["last_drawn_tile"] = drawn_tile
                self.state.rule_state["missed_win_seats"].discard(seat)
                self.state.rule_state["missed_win_tiles"][seat].clear()
                self._emit(
                    "draw",
                    seat,
                    {
                        "tile": drawn_tile,
                        "from_back": after_gang,
                        "wall_remaining": len(self.state.wall),
                    },
                )
                await self.pace.wait_tick()
            else:
                self.state.rule_state["last_drawn_seat"] = None
                self.state.rule_state["last_drawn_tile"] = None
                self.state.rule_state["missed_win_seats"].discard(seat)
                self.state.rule_state["missed_win_tiles"][seat].clear()

            # Self-turn decision phase
            self.state.rule_state["pending_gang_discard"] = (
                {
                    "seat": seat,
                    "call_transfer_amount": int(last_gang_record.get("total_amount", 0)),
                }
                if after_gang and isinstance(last_gang_record, dict)
                else None
            )
            legal_self = self.rule_set.action_rules.get_self_turn_actions(
                self.state,
                seat,
                self.rule_set.win_validator,
                drawn_tile=drawn_tile,
                after_peng=after_peng,
            )
            decision = await self._ask_controller(seat, legal_self)
            self.state.rule_state["last_drawn_seat"] = None
            self.state.rule_state["last_drawn_tile"] = None
            action = decision.action

            # Handle self HU (Zimo)
            if action.action_type == ActionType.HU:
                self.state.rule_state["pending_gang_discard"] = None
                extra_flags: dict[str, Any] = {
                    "gang_shang_hua": after_gang,
                    "last_gang_type": last_gang_type,
                    "last_gang_from_seat": last_gang_from_seat,
                    "haidi_zimo": len(self.state.wall) == 0,
                    "tianhu": is_opening_turn and seat == dealer_seat,
                }
                win_tile = drawn_tile or self.state.hands[seat][-1]
                win_info = self.rule_set.scoring.score_win(
                    self.state,
                    winner_seat=seat,
                    win_tile=win_tile,
                    win_kind="zimo",
                    from_seat=None,
                    extra_flags=extra_flags,
                )
                self.state.rule_state["winners"].append(seat)
                self.state.rule_state["win_records"].append(win_info)
                self._emit("win", seat, win_info)
                await self.pace.wait_win_pause()

                is_opening_turn = False
                last_gang_type = None
                last_gang_from_seat = None
                last_gang_record = None
                if self.rule_set.round_flow.should_end_round(self.state):
                    break
                next_seat = self._next_active_seat(seat)
                if next_seat is None:
                    break
                seat = next_seat
                need_draw = True
                after_peng = False
                after_gang = False
                drawn_tile = None
                continue

            # Handle concealed gang (暗杠)
            if action.action_type == ActionType.GANG_AN:
                tile = action.tiles[0]
                for _ in range(4):
                    self.state.hands[seat].remove(tile)
                self.state.melds[seat].append(
                    {"type": "gang_an", "tiles": [tile] * 4, "from_seat": seat}
                )
                gang_info = self._call_score_gang(seat, "gang_an", None, tile, is_immediate=True)
                self._emit("gang_an", seat, gang_info)
                await self.pace.wait_tick()

                is_opening_turn = False
                need_draw = True
                after_peng = False
                after_gang = True
                last_gang_type = "gang_an"
                last_gang_from_seat = None
                last_gang_record = gang_info
                drawn_tile = None
                continue

            # Handle add-to-peng gang (补杠, subject to rob-gang HU)
            if action.action_type == ActionType.GANG_BU:
                self.state.rule_state["pending_gang_discard"] = None
                tile = action.tiles[0]
                is_immediate_bu = drawn_tile == tile
                self.state.hands[seat].remove(tile)
                rob_responses = await self._run_discard_response_window(
                    seat, tile, is_rob_gang=True
                )
                is_opening_turn = False

                if rob_responses:
                    # Rob-gang HU succeeded: do NOT forge a discard; track robbed tile explicitly
                    self.state.rule_state.setdefault("robbed_tiles", []).append(
                        {
                            "tile": tile,
                            "from_seat": seat,
                            "winners": [a.seat for a in rob_responses],
                        }
                    )
                    self._emit(
                        "rob_gang",
                        seat,
                        {
                            "tile": tile,
                            "from_seat": seat,
                            "winners": [a.seat for a in rob_responses],
                        },
                    )
                    last_winner = seat
                    for hu_act in rob_responses:
                        win_info = self.rule_set.scoring.score_win(
                            self.state,
                            winner_seat=hu_act.seat,
                            win_tile=tile,
                            win_kind="rob_gang",
                            from_seat=seat,
                            extra_flags={"rob_gang": True},
                        )
                        self.state.rule_state["winners"].append(hu_act.seat)
                        self.state.rule_state["win_records"].append(win_info)
                        self._emit("win", hu_act.seat, win_info)
                        last_winner = hu_act.seat
                    await self.pace.wait_win_pause()

                    last_gang_type = None
                    last_gang_from_seat = None
                    last_gang_record = None
                    if self.rule_set.round_flow.should_end_round(self.state):
                        break
                    next_seat = self._next_active_seat(last_winner)
                    if next_seat is None:
                        break
                    seat = next_seat
                    need_draw = True
                    after_peng = False
                    after_gang = False
                    drawn_tile = None
                    continue

                for meld in self.state.melds[seat]:
                    if meld["type"] == "peng" and meld["tiles"][0] == tile:
                        meld["type"] = "gang_bu"
                        meld["tiles"].append(tile)
                        break
                gang_info = self._call_score_gang(
                    seat, "gang_bu", None, tile, is_immediate=is_immediate_bu
                )
                self._emit("gang_bu", seat, gang_info)
                await self.pace.wait_tick()

                need_draw = True
                after_peng = False
                after_gang = True
                last_gang_type = "gang_bu"
                last_gang_from_seat = None
                last_gang_record = gang_info
                drawn_tile = None
                continue

            # Handle DISCARD
            assert action.action_type == ActionType.DISCARD
            discard_tile = action.tiles[0]
            is_tsumogiri = bool(drawn_tile is not None and discard_tile == drawn_tile)
            self.state.hands[seat].remove(discard_tile)
            self.state.discards[seat].append(discard_tile)
            self._emit(
                "discard",
                seat,
                {
                    "tile": discard_tile,
                    "after_gang": after_gang,
                    "tsumogiri": is_tsumogiri,
                    "reasoning": decision.reasoning_summary,
                },
            )
            await self.pace.wait_tick()

            was_dealer_first_discard = is_opening_turn and seat == dealer_seat and not first_discard_done
            first_discard_done = True
            is_opening_turn = False
            discard_was_after_gang = after_gang
            discard_gang_record = last_gang_record if after_gang else None
            self.state.rule_state["pending_gang_discard"] = (
                {
                    "seat": seat,
                    "call_transfer_amount": int(discard_gang_record.get("total_amount", 0)),
                }
                if discard_was_after_gang and isinstance(discard_gang_record, dict)
                else None
            )
            after_peng = False
            after_gang = False
            last_gang_type = None
            last_gang_from_seat = None
            last_gang_record = None
            drawn_tile = None

            # Open discard response window
            responses = await self._run_discard_response_window(
                seat, discard_tile, is_rob_gang=False
            )
            self.state.rule_state["pending_gang_discard"] = None

            if not responses:
                if self.rule_set.round_flow.should_end_round(self.state):
                    break
                next_seat = self._next_active_seat(seat)
                if next_seat is None:
                    break
                seat = next_seat
                need_draw = True
                continue

            first_resp = responses[0]

            # Case 1: One or multiple HU (一炮多响 / 截胡)
            if first_resp.action_type == ActionType.HU:
                last_winner = seat
                for hu_act in responses:
                    extra_flags = {
                        "gang_shang_pao": discard_was_after_gang,
                        "call_transfer_record": discard_gang_record,
                        "haidi_pao": len(self.state.wall) == 0,
                        "dihu": was_dealer_first_discard,
                    }
                    win_info = self.rule_set.scoring.score_win(
                        self.state,
                        winner_seat=hu_act.seat,
                        win_tile=discard_tile,
                        win_kind="dianpao",
                        from_seat=seat,
                        extra_flags=extra_flags,
                    )
                    self.state.rule_state["winners"].append(hu_act.seat)
                    self.state.rule_state["win_records"].append(win_info)
                    self._emit("win", hu_act.seat, win_info)
                    last_winner = hu_act.seat
                await self.pace.wait_win_pause()

                if self.rule_set.round_flow.should_end_round(self.state):
                    break
                next_seat = self._next_active_seat(last_winner)
                if next_seat is None:
                    break
                seat = next_seat
                need_draw = True
                continue

            # Case 2: Ming Gang (直杠)
            if first_resp.action_type == ActionType.GANG_MING:
                claimer = first_resp.seat
                claimed = self.state.discards[seat].pop()
                assert claimed == discard_tile
                for _ in range(3):
                    self.state.hands[claimer].remove(discard_tile)
                self.state.melds[claimer].append(
                    {
                        "type": "gang_ming",
                        "tiles": [discard_tile] * 4,
                        "from_seat": seat,
                    }
                )
                gang_info = self._call_score_gang(
                    claimer, "gang_ming", seat, discard_tile, is_immediate=True
                )
                self._emit("gang_ming", claimer, gang_info)
                await self.pace.wait_tick()

                seat = claimer
                need_draw = True
                after_gang = True
                after_peng = False
                last_gang_type = "gang_ming"
                last_gang_from_seat = gang_info.get("from_seat")
                last_gang_record = gang_info
                continue

            # Case 3: Peng (碰)
            if first_resp.action_type == ActionType.PENG:
                claimer = first_resp.seat
                claimed = self.state.discards[seat].pop()
                assert claimed == discard_tile
                for _ in range(2):
                    self.state.hands[claimer].remove(discard_tile)
                self.state.melds[claimer].append(
                    {
                        "type": "peng",
                        "tiles": [discard_tile] * 3,
                        "from_seat": seat,
                    }
                )
                self._emit("peng", claimer, {"tile": discard_tile, "from_seat": seat})
                await self.pace.wait_tick()

                seat = claimer
                need_draw = False
                after_peng = True
                after_gang = False
                continue

            # Case 4: Chi (吃)
            if first_resp.action_type == ActionType.CHI:
                claimer = first_resp.seat
                claimed = self.state.discards[seat].pop()
                assert claimed == discard_tile
                consume = list(first_resp.metadata.get("consume", []))
                if not consume:
                    temp = list(first_resp.tiles)
                    temp.remove(discard_tile)
                    consume = temp
                for t in consume:
                    self.state.hands[claimer].remove(t)
                meld_tiles = sort_tiles(first_resp.tiles)
                self.state.melds[claimer].append(
                    {
                        "type": "chi",
                        "tiles": meld_tiles,
                        "from_seat": seat,
                        "claimed_tile": discard_tile,
                    }
                )
                self._emit(
                    "chi",
                    claimer,
                    {"tiles": meld_tiles, "claimed_tile": discard_tile, "from_seat": seat},
                )
                await self.pace.wait_tick()

                seat = claimer
                need_draw = False
                after_peng = True
                after_gang = False
                continue

        # 4. End of round: exhaustive draw check
        exhaustive_info: dict[str, Any] | None = None
        is_exhaustive_draw = len(self.state.wall) == 0 and len(self._active_seats()) >= 2
        if is_exhaustive_draw:
            exhaustive_info = self.rule_set.scoring.score_exhaustive_draw(
                self.state,
                self.rule_set.win_validator,
                self.rule_set.tile_set.candidate_tiles,
            )
            self._emit("exhaustive_draw", None, exhaustive_info)

        self.state.finished = True

        assert self.state.total_tile_count() == initial_total_tiles, (
            f"Tile conservation violated: {self.state.total_tile_count()} != {initial_total_tiles}"
        )
        score_deltas = {s: self.state.scores[s] - start_scores[s] for s in range(4)}
        assert sum(score_deltas.values()) == 0, (
            f"Zero-sum score invariant violated: deltas={score_deltas}"
        )

        fan_breakdown: dict[int, list[dict[str, Any]]] = {}
        for rec in self.state.rule_state.get("win_records", []):
            fan_breakdown[rec["winner_seat"]] = rec.get("items", [])

        settlement = RoundSettlement(
            round_id=round_id,
            rule_id=self.rule_set.rule_id,
            seed=seed,
            winners=list(self.state.rule_state.get("winners", [])),
            score_deltas=score_deltas,
            final_scores=dict(self.state.scores),
            fan_breakdown=fan_breakdown,
            win_records=list(self.state.rule_state.get("win_records", [])),
            gang_records=list(self.state.rule_state.get("gang_records", [])),
            exhaustive_draw_info=exhaustive_info,
            total_turns=self.state.turn_index,
            is_draw=len(self.state.rule_state.get("winners", [])) == 0,
            cheated=False,
        )
        self._emit("round_end", None, settlement.to_dict())
        return settlement
