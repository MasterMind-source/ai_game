import pytest

from balatro_arena.agents import Agent, AgentDecision
from balatro_arena.rpc import HostConfig
from balatro_arena.runner import RunOrchestrator
from balatro_arena.sim.hands import classify_hand
from balatro_arena.sim.scoring import estimate_score
from test_phase05_runtime import artifacts  # noqa: F401


def cards(ranks, suits=None):
    suits = suits or ("Spades", "Hearts", "Clubs", "Diamonds", "Hearts")
    return [{"uid": f"c{i}", "slot": i + 1, "rank": rank, "suit": suits[i]}
            for i, rank in enumerate(ranks)]


@pytest.mark.parametrize(("name", "ranks", "flush", "scoring"), [
    ("Flush Five", [12] * 5, True, (0, 1, 2, 3, 4)),
    ("Flush House", [11, 11, 10, 10, 10], True, (0, 1, 2, 3, 4)),
    ("Five of a Kind", [12] * 5, False, (0, 1, 2, 3, 4)),
    ("Straight Flush", [10, 11, 12, 13, 14], True, (0, 1, 2, 3, 4)),
    ("Four of a Kind", [12, 12, 12, 12, 14], False, (0, 1, 2, 3)),
    ("Full House", [11, 11, 10, 10, 10], False, (0, 1, 2, 3, 4)),
    ("Flush", [2, 5, 7, 10, 14], True, (0, 1, 2, 3, 4)),
    ("Straight", [14, 2, 3, 4, 5], False, (0, 1, 2, 3, 4)),
    ("Three of a Kind", [14, 3, 3, 3, 7], False, (1, 2, 3)),
    ("Two Pair", [14, 3, 3, 7, 7], False, (1, 2, 3, 4)),
    ("Pair", [14, 3, 3, 6, 7], False, (1, 2)),
    ("High Card", [14, 3, 4, 6, 7], False, (0,)),
])
def test_hand_types(name, ranks, flush, scoring):
    hand = cards(ranks, ["Spades"] * 5 if flush else None)
    result = classify_hand(hand)
    assert (result.hand_type, result.scoring_indices) == (name, scoring)
    estimate = estimate_score({"hand": hand})
    assert estimate.coverage == "exact"
    assert estimate.scoring_indices == scoring


def test_hand_modifiers_and_debuffs():
    hand = cards([2, 4, 6, 8], ["Spades", "Clubs", "Clubs", "Spades"])
    jokers = [{"key": f"j_{key}"} for key in ("four_fingers", "shortcut", "smeared")]
    assert classify_hand(hand, jokers).hand_type == "Straight Flush"
    jokers[2]["debuffed"] = True
    assert classify_hand(hand, jokers).hand_type == "Straight"
    jokers[1]["debuff"] = True
    assert classify_hand(hand, jokers).hand_type == "High Card"
    hand[0].update(enhancement="m_wild")
    hand[3].update(enhancement="m_wild")
    assert classify_hand(hand, jokers).hand_type == "Flush"
    hand[3]["debuffed"] = True
    assert classify_hand(hand, jokers).hand_type == "High Card"
    result = classify_hand(hand, jokers + [{"key": "j_splash"}])
    assert result.scoring_indices == (0, 1, 2, 3)


def test_enhancements_editions_and_seals():
    hand = cards([10, 10, 2, 13, 6])
    hand[0].update(enhancement="m_bonus", edition={"foil": True}, seal="Red", bonusChips=5)
    hand[1].update(enhancement="m_glass", edition={"polychrome": True})
    hand[2].update(enhancement="m_stone", edition={"holo": True})
    del hand[2]["rank"], hand[2]["suit"]
    hand[3].update(enhancement="m_steel", seal="Red")
    hand[4].update(enhancement="m_mult", debuffed=True)
    estimate = estimate_score({"hand": hand}, ("c0", "c1", "c2", "c4"))
    assert estimate.scoring_indices == (0, 1, 2)
    assert (estimate.chips, estimate.mult, estimate.total) == (260, 36, 9360)
    hand[1].update(enhancement="m_lucky")
    assert estimate_score({"hand": hand}, ("c0", "c1", "c2")).coverage == "partial"


def test_joker_order_copy_plasma_and_coverage():
    hand = cards([8, 8])
    plus = {"key": "j_joker", "ability": {"mult": 6}}
    times = {"key": "j_duo", "ability": {"x_mult": 2.5}}
    copy = {"key": "j_blueprint"}
    obs = {"hand": hand, "handLevels": {"Pair": {"chips": 25, "mult": 3}}}
    first = estimate_score(obs, jokers=[times, plus])
    second = estimate_score(obs, jokers=[plus, times])
    third = estimate_score(obs, jokers=[plus, copy, times])
    assert (first.mult, second.mult, third.mult) == (13.5, 22.5, 56.25)
    obs["roundInfo"] = {"deckKey": "b_plasma"}
    balanced = estimate_score(obs, jokers=[plus, times])
    assert (balanced.chips, balanced.mult, balanced.total) == (31, 31, 961)
    unknown = estimate_score(obs, jokers=[{"key": "j_unmodeled"}])
    assert unknown.coverage == "partial"
    assert any("j_unmodeled" in note for note in unknown.notes)


def test_face_down_scores_are_independent_of_hidden_attributes():
    hand = cards([14, 14])
    hand[1]["facing"] = "back"
    partial = estimate_score({"hand": hand})
    assert partial.hand_type == "High Card" and partial.coverage == "partial"
    hand[1].update(rank=2, suit="Hearts", enhancement="m_glass", seal="Red")
    assert estimate_score({"hand": hand}) == partial
    assert estimate_score({"hand": hand}, ("c1",)).coverage == "unsupported"
    assert estimate_score({"hand": hand}, ("c0",)).coverage == "partial"
    assert estimate_score({"hand": [{"uid": "c1"}]}).coverage == "unsupported"


@pytest.mark.parametrize("deck", ["b_red", "b_plasma"])
def test_live_basic_hand_score_deltas(artifacts, deck):  # noqa: F811
    class BasicHands(Agent):
        scores = []

        def decide(self, obs):
            if "play_hand" in obs["legalActions"]:
                hand = obs["hand"]
                pair = next(([first["uid"], second["uid"]]
                             for i, first in enumerate(hand) for second in hand[i+1:]
                             if first["rank"] == second["rank"]), None)
                uids = pair if self.scores and pair else [hand[0]["uid"]]
                estimate = estimate_score(obs, uids)
                assert estimate.coverage == "exact"
                self.before = obs["roundInfo"]["chips"]
                self.scores.append(estimate)
                return AgentDecision({"kind": "play_hand", "handUids": uids})
            return AgentDecision({"kind": "select_blind"})

        def on_committed(self, decision, settlement):
            if decision.action["kind"] == "play_hand":
                assert settlement["roundInfo"]["chips"] - self.before == self.scores[-1].total

    agent = BasicHands()
    RunOrchestrator(HostConfig(artifact=artifacts[0], no_sleep=True)).run(
        agent, seed="ARENA01", deck=deck, max_actions=3,
    )
    assert [score.hand_type for score in agent.scores] == ["High Card", "Pair"]
