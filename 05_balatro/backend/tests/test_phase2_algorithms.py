import json

import pytest

from balatro_arena.agents import public_view
from balatro_arena.agents.extensions import ModelSlotSpec, NullEventSubscriber
from balatro_arena.agents.registry import AlgorithmRegistry, AlgorithmSpec
from balatro_arena.agents.replay import ReplayAgent, is_legal
from balatro_arena.agents.sdk import (
    evaluate_discards, interest_cost, recommend_joker_order, search_best_plays, value_actions,
)
from balatro_arena.rpc import HostConfig
from balatro_arena.runner import RunOrchestrator
from test_phase05_runtime import artifacts  # noqa: F401
from test_phase2_scoring import cards

BOTS = ("archetype_planner", "ev_baseline", "greedy_score")


def test_registry_fingerprint_and_lazy_slots(tmp_path):
    registry = AlgorithmRegistry()
    assert tuple(spec.id for spec in registry.list_algorithms()) == BOTS
    assert all(len(bytes.fromhex(spec.implementation_sha256)) == 32
               for spec in registry.list_algorithms())
    assert registry.list_algorithms() == AlgorithmRegistry().list_algorithms()
    registry.register_model_slot(ModelSlotSpec("future_model", "未来模型", requires_private_features=True),
                                 factory="nonexistent.model:build", unavailable_reason="No weights")
    registry.register(AlgorithmSpec("future_llm", "未来语言模型", kind="llm",
                                    available=False, unavailable_reason="No provider"),
                      "nonexistent.llm:build")
    assert registry.get_algorithm("future_model").requires_private_features
    for name, reason in (("future_model", "No weights"), ("future_llm", "No provider")):
        assert not registry.get_algorithm(name).available
        with pytest.raises(ValueError, match=reason):
            registry.create_agent(name)
    registry.register(AlgorithmSpec("lazy", "Lazy"), "nonexistent.factory:build")
    with pytest.raises(ModuleNotFoundError):
        registry.create_agent("lazy")

    helper = tmp_path / "_helper.py"
    helper.write_text("display_name = 'first'\n")
    (tmp_path / "bot.py").write_text(
        "from ._helper import display_name\n"
        "def build(params):\n    from ._helper import display_name\n"
        "    raise RuntimeError(display_name)\n"
        "ALGORITHMS = {'test': (build, {'display_name': display_name})}\n"
    )
    first = AlgorithmRegistry(tmp_path).get_algorithm("test")
    helper.write_text("display_name = 'other'\n")
    second_registry = AlgorithmRegistry(tmp_path)
    second = second_registry.get_algorithm("test")
    assert second.display_name == "other" and first.implementation_sha256 != second.implementation_sha256
    with pytest.raises(RuntimeError, match="other"):
        second_registry.create_agent("test")


def hand_observation():
    hand = cards([2, 3, 10, 10, 14])
    scope = {"uids": [c["uid"] for c in hand], "forcedHandUids": ["c4"], "minCards": 1,
             "maxCards": 5}
    return {"phase": "SELECTING_HAND", "hand": hand,
            "roundInfo": {"blindKey": "bl_psychic", "handsLeft": 3, "blindChips": 300},
            "deckPublic": {"count": 30, "ranks": {"10": 2, "14": 3}, "suits": {"Spades": 7}},
            "legalActions": ["play_hand", "discard_hand"],
            "actionScopes": {"play_hand": scope, "discard_hand": scope}}


def test_public_view_and_discard_ev_are_independent_of_hidden_data():
    obs = hand_observation()
    obs.update(privateFeatures={"name": "secret"}, audit={"canonicalDigest": "private"})
    obs["hand"][0].update(facing="back", ability={"extra": {"mult": 99}}, edition={"holo": True})
    obs["jokers"] = [{"uid": "j", "slot": 1, "key": "j_joker",
                     "ability": {"mult": 4, "extra": {"mult": 4, "deckOrder": ["secret"]}}}]
    first = public_view(obs)
    assert first["hand"][0] == {"uid": "c0", "slot": 1}
    assert first["jokers"][0]["ability"] == {"mult": 4, "extra": {"mult": 4}}
    assert "private" not in json.dumps(first) and "secret" not in json.dumps(first)
    obs["hand"][0].update(rank=14, suit="Diamonds", enhancement="m_stone")
    assert public_view(obs) == first
    assert evaluate_discards(obs) == evaluate_discards(first)
    assert all(is_legal(candidate.action, obs) for candidate in evaluate_discards(first))


def test_forced_play_blind_ordering_and_interest():
    obs = hand_observation()
    plays = search_best_plays(obs)
    assert len(plays[0].hand_uids) == 5 and plays[0].estimate.total > 0
    assert all(is_legal(play.action, obs) for play in plays)
    obs["roundInfo"]["blindKey"] = "bl_eye"
    obs["handLevels"] = {"Pair": {"playedThisRound": 1}}
    assert search_best_plays(obs, limit=1)[0].estimate.hand_type == "High Card"
    obs["roundInfo"]["blindDisabled"] = True
    obs["jokers"] = [{"uid": "x", "key": "j_duo"}, {"uid": "+", "key": "j_joker"}]
    assert recommend_joker_order(obs) == ("+", "x")
    obs["jokers"].append({"uid": "copy", "key": "j_blueprint"})
    assert recommend_joker_order(obs) == ("+", "copy", "x")
    obs["roundInfo"] = {"dollars": 27, "interestCap": 25, "bankruptAt": 5}
    obs["shop"] = {"cards": [{"uid": "j", "set": "Joker", "key": "j_joker", "cost": 23}]}
    obs["actionScopes"]["buy_card"] = {"cards": [{"uid": "j"}]}
    obs["legalActions"].append("buy_card")
    assert interest_cost(obs, 2) == 0 and interest_cost(obs, 3) == 1
    assert value_actions(obs) == []


@pytest.mark.parametrize("name", BOTS)
def test_bots_native_events_and_replay(artifacts, tmp_path, name):  # noqa: F811
    events = []
    private_reads = []

    class Subscriber:
        def on_event(self, event):
            events.append(event)

    class Provider:
        def features_for(self, observation):
            assert "audit" not in observation and "privateFeatures" not in observation
            private_reads.append(observation["decisionSeq"])
            return {"privateFeatures": "test-side-channel"}

    agent = AlgorithmRegistry().create_agent(name)
    is_ev = name == "ev_baseline"
    decisions = []
    features = []
    decide = agent.decide

    def audited_decision(obs):
        assert "audit" not in obs and "privateFeatures" not in obs
        decision = decide(obs)
        assert is_legal(decision.action, obs)
        decisions.append(decision)
        return decision

    agent.decide = audited_decision
    agent.private_features = features.append
    trace = tmp_path / "run.jsonl"
    config = HostConfig(artifact=artifacts[0], no_sleep=True)
    runner = RunOrchestrator(config, subscribers=(Subscriber(), NullEventSubscriber()))
    terminal = runner.run(agent, seed="ARENA01", speed=4, max_actions=14, trace_path=trace,
                          private_feature_provider=Provider() if is_ev else None)
    assert events[0]["event"] == "run_start" and "seed" not in events[0]
    assert events[-1]["event"] == "run_finished"
    committed = [e for e in events if e["event"] == "decision_committed"]
    assert len(committed) >= 8 and len(committed) == len(decisions)
    assert {e["action"]["kind"] for e in committed} >= {"select_blind", "play_hand", "cash_out"}
    assert all(e["observation"]["lastActionResult"]["status"] == "committed" for e in committed)
    assert not any("audit" in e.get("observation", {}) for e in events)
    if is_ev:
        assert len(private_reads) == len(features) == len(committed)
        assert "test-side-channel" not in trace.read_text()
        assert "test-side-channel" not in json.dumps(events)
        assert any(d.thinking and d.summary and d.top_candidates and
                   set(d.metadata["evaluation"]) == {"projectedScore", "targetScore", "coverage"}
                   for d in decisions)
        replay = ReplayAgent(trace)
        replayed = RunOrchestrator(config).run(replay, **replay.header["run"])
        assert replay.index == len(committed) and replayed["outcome"] == terminal["outcome"]
    else:
        assert not features
