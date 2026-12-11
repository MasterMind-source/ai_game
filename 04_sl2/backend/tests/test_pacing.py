import pytest

from sl2_arena.agents.base import AgentDecision
from sl2_arena.agents.heuristic import HeuristicAgent
from sl2_arena.native_hud import NativeHud, decision_window
from sl2_arena.runner import (
    PACING_DELAYS,
    PreparedDecision,
    PreviewTimer,
    RunOrchestrator,
)


def test_preview_timer_freezes_manual_pause_and_recalculates_profile():
    now = 10.0
    timer = PreviewTimer("play", started_at=now)
    assert timer.remaining("human", now + 0.2) == pytest.approx(0.4)

    timer.pause(now + 0.2)
    assert timer.remaining("human", now + 5) == pytest.approx(0.4)

    timer.resume(now + 5)
    assert timer.remaining("human", now + 5) == pytest.approx(0.4)
    assert timer.remaining("brisk", now + 5) == pytest.approx(0.05)
    assert timer.remaining("instant", now + 5) == 0


def test_pacing_profiles_and_headless_instant_default():
    runner = RunOrchestrator(HeuristicAgent())
    assert runner.pacing == "instant"
    assert runner.set_pacing("slow") == "instant"
    assert set(PACING_DELAYS) == {"slow", "human", "brisk", "instant"}

    visible = RunOrchestrator(HeuristicAgent(), headless=False)
    assert visible.pacing == "human"
    assert visible.set_pacing("brisk") == "brisk"


def test_step_running_pauses_without_credit_then_paused_step_releases_one():
    now = [20.0]
    runner = RunOrchestrator(HeuristicAgent(), headless=False, clock=lambda: now[0])
    runner._hud = object()
    runner._preview_timer = PreviewTimer("play", started_at=20.0)

    assert runner.step_once()
    assert runner._paused
    assert runner._step_budget == 0
    assert runner._preview_timer.paused_at == 20.0

    assert runner.step_once()
    assert runner._step_budget == 1


def test_profile_change_recalculates_elapsed_deadline_immediately():
    now = [30.0]
    runner = RunOrchestrator(HeuristicAgent(), headless=False, clock=lambda: now[0])
    runner._preview_timer = PreviewTimer("play", started_at=30.0)
    now[0] = 30.2

    assert runner._preview_timer.remaining(runner.pacing, now[0]) == pytest.approx(0.4)
    runner.set_pacing("brisk")
    assert runner._preview_timer.remaining(runner.pacing, now[0]) == pytest.approx(0.05)


@pytest.mark.parametrize(
    "control", ["pause", "step", "takeover.enter", "abort", "set_pacing"]
)
def test_native_control_wins_at_preview_deadline(control):
    now = 10.0
    window = {
        "runId": "viewer",
        "hostPhase": "in_run",
        "controlMode": "ai",
        "decisionReady": True,
        "decisionSeq": 1,
        "observationVersion": 1,
        "ownershipEpoch": 0,
        "awaiting": "none",
        "legalActions": [{"kind": "end_turn", "handle": "end_turn:1"}],
    }
    action = window["legalActions"][0]
    prepared = PreparedDecision(
        AgentDecision(action_id=0),
        decision_window(window),
        {"action": action},
        {"handle": action["handle"]},
        [],
        0,
    )
    calls = 0

    def prepare(observation, speed):
        nonlocal calls
        calls += 1
        return prepared, observation, speed

    class Host:
        run_id = "viewer"
        observation = window
        preview = False
        acked = 0
        polls = 0

        def hud_push(self, payload, **_):
            self.preview |= "actionPreview" in payload

        def hud_ack(self, seq):
            self.acked = seq

        def takeover_enter(self):
            self.observation = window | {
                "controlMode": "human_takeover",
                "ownershipEpoch": 1,
                "decisionReady": False,
            }

        def observe(self, *, control_only=False, **_):
            nonlocal now
            if not control_only:
                return self.observation
            event = None
            if self.preview:
                self.polls += 1
                if self.polls == 1:
                    now = 10.75
                    event = {"action": control, "pacing": "slow"}
                elif self.polls == 3:
                    if control in {"pause", "step"}:
                        assert runner._paused and runner._step_budget == 0
                        assert runner._preview_timer.paused_at == 10.75
                        event = {"action": "toggle_choice_pause"}
                    elif control == "set_pacing":
                        assert runner.pacing == "slow"
                        now = 11.1
                    elif control == "takeover.enter":
                        self.observation = self.observation | {
                            "terminal": {"outcome": "defeat"}
                        }
                elif self.polls == 4 and control in {"pause", "step"}:
                    assert runner._paused
                    event = {"action": "step"}
                assert self.polls <= 5
            return self.observation | {
                "hudControlEvents": [event | {"runId": self.run_id, "seq": self.polls}]
                if event
                else [],
            }

    host = Host()
    runner = RunOrchestrator(HeuristicAgent(), headless=False, clock=lambda: now)
    runner._hud = NativeHud(host, {}, None)
    if control == "abort":
        with pytest.raises(InterruptedError):
            runner._decision_at_boundary(
                host, window, 1, prepare, finishing=lambda _: False
            )
    else:
        result, _, _ = runner._decision_at_boundary(
            host, window, 1, prepare, finishing=lambda _: False
        )
        assert result is (None if control == "takeover.enter" else prepared)
    assert calls == 1
    assert (
        runner._hud.acked_seq
        == host.acked
        == (4 if control in {"pause", "step"} else 1)
    )
    assert runner._claim_active == (control not in {"abort", "takeover.enter"})
    assert runner._claimed_step == (control in {"pause", "step"})
