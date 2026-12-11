"""Strict replay of semantic actions at canonical decision boundaries."""

import math
from dataclasses import replace
from pathlib import Path

from ..results import result_qualification
from .base import Agent, AgentDecision
from ..trace import TERMINAL_FIELDS, candidates, read_trace


class DriftError(RuntimeError):
    def __init__(self, decision_seq: int | None, diff: dict):
        self.decision_seq = decision_seq
        self.diff = diff
        super().__init__(f"Replay drift at decision {decision_seq}: {diff}")


class ReplayAgent(Agent):
    def __init__(self, trace: Path):
        events = read_trace(trace)
        if (
            len(events) < 2
            or events[0]["type"] != "trace_header"
            or events[-1]["type"] != "terminal"
        ):
            raise ValueError(
                "Replay requires a complete trace with a header and terminal event"
            )
        self.header, self.terminal = events[0], events[-1]
        qualification = result_qualification(
            {
                "terminal": self.terminal,
                "status": self.terminal["execution_status"],
                "trace_path": str(trace),
            }
        )
        if not qualification["strict"]:
            raise ValueError(
                "Trace contains human takeover and cannot be strictly replayed"
            )
        if not qualification["replayable"]:
            raise ValueError("Replay requires a completed recording")
        self.steps = []
        previous_action_seq = -1
        for index in range(1, len(events) - 1, 2):
            decision, settlement = events[index : index + 2]
            if (decision["type"], settlement["type"]) != ("decision", "settlement") or (
                decision["action_seq"] != settlement["action_seq"]
                or type(decision["action_seq"]) is not int
                or decision["action_seq"] <= previous_action_seq
            ):
                raise ValueError("Expected matching decision and settlement records")
            self.steps.append((decision, settlement))
            previous_action_seq = decision["action_seq"]
        self.position = 0
        self._verified_window = None

    @property
    def exhausted(self) -> bool:
        return self.position == len(self.steps)

    def _compare(self, seq: int | None, expected: dict, actual: dict) -> None:
        diff = {
            key: {"expected": value, "actual": actual.get(key)}
            for key, value in expected.items()
            if value != actual.get(key)
        }
        if diff:
            raise DriftError(seq, diff)

    def verify_before(self, observation: dict, pre_hash: str) -> None:
        self._verified_window = None
        seq = observation["decisionSeq"]
        if self.exhausted:
            raise DriftError(
                seq, {"decision": {"expected": "terminal", "actual": "extra decision"}}
            )
        expected = self.steps[self.position][0]
        handles, scope = candidates(observation)
        actual = {
            "awaiting": observation["awaiting"],
            "candidate_handles": handles,
            "selection_scope_summary": scope,
            "canonical_pre_hash": pre_hash,
        }
        self._compare(seq, {key: expected[key] for key in actual}, actual)
        self._verified_window = self._window(observation)

    @staticmethod
    def _window(observation: dict) -> tuple:
        return (
            observation.get("runId"),
            observation["decisionSeq"],
            observation["observationVersion"],
        )

    def _decide(self, observation: dict) -> AgentDecision:
        verified_window, self._verified_window = self._verified_window, None
        current_window = self._window(observation)
        if verified_window != current_window or self.exhausted:
            raise DriftError(
                observation["decisionSeq"],
                {
                    "decision_window": {
                        "expected": verified_window,
                        "actual": current_window,
                    },
                },
            )
        recorded = self.steps[self.position][0]
        stored = recorded["chosen_action"]
        try:
            if not isinstance(stored, dict):
                raise ValueError("Expected a recorded action object")
            fields = stored.keys()
            if fields == {"handle"}:
                matches = [
                    action
                    for action in observation["legalActions"]
                    if action["handle"] == stored["handle"]
                ]
                if len(matches) != 1:
                    raise ValueError(
                        "Expected one current action with the recorded handle"
                    )
                decision = AgentDecision(action_id=matches[0]["actionId"])
            elif fields == {"indices"} and isinstance(stored["indices"], list):
                decision = AgentDecision(indices=tuple(stored["indices"]))
            elif fields == {"mode"} and stored["mode"] == "cancel":
                decision = AgentDecision(cancel=True)
            else:
                raise ValueError("Invalid recorded action")
            decision.resolve(observation)
            by_handle = {
                action["handle"]: action["actionId"]
                for action in observation["legalActions"]
            }
            top_candidates = recorded.get("top_candidates")
            summary = recorded.get("decision_summary")
            return replace(
                decision,
                thinking=recorded["thinking"],
                summary=recorded["summary"],
                decision_summary=summary if isinstance(summary, str) else "",
                top_candidates=tuple(
                    {
                        "action_id": by_handle[candidate["handle"]],
                        "score": candidate["score"],
                    }
                    for candidate in (
                        top_candidates[:3] if isinstance(top_candidates, list) else []
                    )
                    if isinstance(candidate, dict)
                    and isinstance(candidate.get("handle"), str)
                    and candidate["handle"] in by_handle
                    and type(candidate.get("score")) in (int, float)
                    and math.isfinite(candidate["score"])
                ),
                tokens=recorded["tokens"],
                fallback_used=recorded["fallback_used"],
                latency_ms=recorded["latency_ms"],
            )
        except (ValueError, TypeError) as error:
            raise DriftError(
                observation["decisionSeq"],
                {"chosen_action": {"recorded": stored, "error": str(error)}},
            ) from error

    def verify_after(
        self,
        seq: int,
        status: str,
        post_hash: str,
        parent_settlement: dict | None = None,
        parent_settlements: list[dict] | None = None,
    ) -> None:
        expected = self.steps[self.position][1]
        actual = {"status": status, "canonical_post_hash": post_hash}
        if "parent_settlement" in expected:
            fields = ("action_seq", "status")
            self._compare(
                seq,
                {key: expected["parent_settlement"].get(key) for key in fields},
                parent_settlement or {},
            )
        if "parent_settlements" in expected:
            fields = ("action_seq", "status")
            self._compare(
                seq,
                [
                    {key: record.get(key) for key in fields}
                    for record in expected["parent_settlements"]
                ],
                [
                    {key: record.get(key) for key in fields}
                    for record in (parent_settlements or [])
                ],
            )
        self._compare(seq, {key: expected[key] for key in actual}, actual)
        self.position += 1

    def verify_terminal(self, terminal: dict) -> None:
        if not self.exhausted:
            raise DriftError(
                self.steps[self.position][0]["decision_seq"],
                {"terminal": {"expected": "another decision", "actual": terminal}},
            )
        fields = (*TERMINAL_FIELDS, "execution_status", "canonical_hash")
        if "parent_settlement" in self.terminal:
            parent_fields = ("action_seq", "status")
            self._compare(
                None,
                {
                    key: self.terminal["parent_settlement"].get(key)
                    for key in parent_fields
                },
                terminal.get("parent_settlement") or {},
            )
        if "parent_settlements" in self.terminal:
            parent_fields = ("action_seq", "status")
            self._compare(
                None,
                [
                    {key: record.get(key) for key in parent_fields}
                    for record in self.terminal["parent_settlements"]
                ],
                [
                    {key: record.get(key) for key in parent_fields}
                    for record in terminal.get("parent_settlements", [])
                ],
            )
        self._compare(
            None,
            {key: self.terminal[key] for key in fields if key in self.terminal},
            terminal,
        )
