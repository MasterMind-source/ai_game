"""Stage 3 coverage for the private frame, native settlement, and optional model."""

import base64
from concurrent.futures import ThreadPoolExecutor
import runpy
import subprocess
import sys
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from sl2_arena.agents import spirenet
from sl2_arena.agents.base import AgentDecision
from sl2_arena.agents.heuristic import HeuristicAgent
from sl2_arena.agents.registry import AlgorithmRegistry
from sl2_arena.rpc.config import PROJECT_ROOT
from sl2_arena.runner import RunOrchestrator


@pytest.mark.parametrize("missing", ["torch", "checkpoint"])
def test_registry_degrades_without_optional_model(monkeypatch, tmp_path, missing):
    if missing == "torch":
        find_spec = spirenet.find_spec
        monkeypatch.setattr(
            spirenet,
            "find_spec",
            lambda name: None if name == "torch" else find_spec(name),
        )
    else:
        monkeypatch.setattr(spirenet, "find_spec", lambda _: object())
        monkeypatch.setitem(
            spirenet.SPECS,
            "IRONCLAD",
            replace(spirenet.SPECS["IRONCLAD"], checkpoint=tmp_path / "missing.pt"),
        )
    registry = AlgorithmRegistry()
    spec = registry.get_algorithm(spirenet.ALGORITHM_ID)
    assert not spec.available
    assert ("torch" if missing == "torch" else "missing.pt") in spec.unavailable_reason
    assert spec.unavailable_reason in spec.description
    with pytest.raises(ValueError, match=spec.unavailable_reason.split()[0]):
        registry.create_agent(spec.id)
    assert registry.create_agent("ironclad_a0_gpt62sol")
    if missing == "checkpoint":
        assert (
            registry.get_algorithm("spirenet_silent").unavailable_reason
            != spec.unavailable_reason
        )


def test_no_torch_isolation():
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
sys.modules["torch"] = None
from sl2_arena.agents.registry import AlgorithmRegistry
from sl2_arena.agents.verify_bot import verify
registry = AlgorithmRegistry()
assert all(not s.available for s in registry.list_algorithms() if s.id.startswith("spirenet_"))
assert verify("ironclad_a0_gpt62sol", registry=registry)["synthetic_cases"] > 0
""",
        ],
        cwd=PROJECT_ROOT / "backend",
        check=True,
    )


def test_spirenet_rejects_wrong_run_and_public_frame_character():
    from sl2_arena.rpc.config import RunConfig

    agent = spirenet.SpireNetAgent("SILENT")
    with pytest.raises(ValueError, match="角色不匹配"):
        RunOrchestrator(agent, config=RunConfig(character="IRONCLAD"))
    with pytest.raises(ValueError, match="角色不匹配"):
        agent.decide_spire({"player": {"character": "IRONCLAD"}}, {}, Event())


def test_settlement_is_idempotent_and_ignores_failed_or_interrupted_decisions():
    agent = spirenet.SpireNetAgent()
    states = []

    class Transaction:
        def apply(self, state):
            states.append(state)
            return object()

    decision = spirenet.SpireDecision(action_id=0, commit=Transaction())
    for status, reason in [
        ("selection_opened", None),
        ("failed", None),
        ("rejected", None),
        ("canceled", None),
        ("committed", "abort"),
    ]:
        agent.settle_spire(1, decision, status, reason)
    assert not states and agent._state is None
    agent.settle_spire(1, decision, "committed")
    first = agent._state
    agent.settle_spire(1, decision, "committed")
    assert states == [None] and agent._state is first

    fallback = AgentDecision(action_id=0, fallback_used=True)
    agent.settle_spire(2, fallback, "rejected")
    assert agent._state is first
    agent.settle_spire(2, fallback, "committed")
    assert agent._state is None
    agent.settle_spire(
        3, spirenet.SpireDecision(cancel=True, commit=Transaction()), "canceled"
    )
    assert states == [None, None]
    agent.interrupt_spire()
    assert agent._state is None


def test_registry_keeps_ux_guard_optional_and_per_agent():
    registry = AlgorithmRegistry()
    spec = registry.get_algorithm(spirenet.ALGORITHM_ID)
    assert spec.default_params == {"ux_guard": True}
    # Registration still constructs both variants without importing Torch.
    enabled = registry._build_agent(spec.id, None)
    disabled = registry._build_agent(spec.id, {"ux_guard": False})
    assert enabled.ux_guard is True and disabled.ux_guard is False
    assert enabled._state is disabled._state is None
    with pytest.raises(ValueError, match="Invalid type"):
        registry._build_agent(spec.id, {"ux_guard": 0})


def test_bridge_is_automatically_enabled_only_for_spirenet(tmp_path):
    spire_agent = spirenet.SpireNetAgent()
    for agent in (spire_agent, HeuristicAgent()):
        runner = RunOrchestrator(agent, trace_dir=tmp_path)
        enabled = agent is spire_agent
        assert runner.config.enable_spire_bridge is enabled
        client = Mock()
        client.observe.return_value = {"ownershipEpoch": 0}
        runner._observe(client, include_audit=True)
        expected = {"include_audit": True}
        if enabled:
            expected.update(
                include_spire_frame=True, spire_frame_contract=spirenet.CONTRACT
            )
        client.observe.assert_called_once_with(**expected)


@pytest.mark.parametrize("with_cycle", [True, False])
def test_nested_child_cannot_restore_history_reset_by_fallback(with_cycle):
    pytest.importorskip("torch")
    np = pytest.importorskip("numpy")
    from sl2_arena.agents.spirenet.engine import TrackerCommit, TrackerState

    class Tracker:
        def __init__(self, events=("old-path",)):
            self.events = list(events)

        def fork(self):
            return Tracker(self.events)

        def clear(self):
            self.events.clear()

        clear_all = clear

        def observe(self, *args):
            self.events.append("observe")

        def record(self, *args, **kwargs):
            self.events.append("record")

        def observe_action(self, *args):
            self.events.append("action")

    baseline = TrackerState(Tracker(), Tracker() if with_cycle else None, Tracker())
    evaluated = baseline.fork()
    transaction = TrackerCommit(
        baseline, evaluated, object(), SimpleNamespace(history=np.zeros(1)), 0
    )
    # None represents the confirmed fallback parent resetting the tracked path.
    committed = transaction.apply(None)
    assert committed.history.events == ["observe", "record"]
    if with_cycle:
        assert committed.cycle.events == ["observe", "record"]
    else:
        assert committed.cycle is None
    assert committed.guard.events == ["action"]
    assert evaluated.history.events == baseline.history.events == ["old-path"]


@pytest.fixture(scope="module")
def qa():
    return runpy.run_path(str(PROJECT_ROOT / "ninefold/tools/qa/protocol_0_4.py"))


def observe_spire(host, contract=spirenet.CONTRACT):
    observation = host.checked(
        "observe", includeSpireFrame=True, spireFrameContract=contract
    )
    return observation, observation.pop("spireFrame")


def test_native_event_handler_settles_after_its_page_is_ready(tmp_path, qa):
    with qa["launch"](tmp_path, "event-handler", strict=False, probe=True) as host:
        host.start(startRoomMode="Event", enableSpireBridge=True)
        host.checked("probe.spire_event")
        offered = host.decision("event")
        action = next(a for a in offered["legalActions"] if a["kind"] == "event_choose")
        request = host.payload(offered, action)
        assert host.send(request)[0]["status"] == "accepted"
        # Multiple real process frames must not settle a suspended event handler.
        for _ in range(5):
            assert (
                host.checked("action.status", runId=host.run_id, actionSeq=1)["status"]
                == "accepted"
            )
            assert host.observe()["decisionReady"] is False
        host.checked("probe.spire_event", release=True)
        host.settle(1, "committed")
        settled = host.decision("event", audit=True)
        assert (
            len([a for a in settled["legalActions"] if a["kind"] == "event_choose"])
            == 2
        )
        repeated = host.observe(audit=True)
        assert repeated["audit"] == settled["audit"]


def test_pending_native_relic_counter_blocks_decision_frame(tmp_path, qa):
    with qa["launch"](tmp_path, "relic-counter", strict=False, probe=True) as host:
        host.start(startRoomMode="Monster", enableSpireBridge=True)
        host.decision("none")
        for selection in (False, True):
            if selection:
                host.checked("probe.spire_selection", scenario="multi")
                host.decision("select")
            pending = host.checked("probe.spire_relic")
            assert pending["probeDisplayAmount"] == 4
            assert pending["combat"]["busy"] is True
            assert pending["decisionReady"] is False
            assert pending["legalActions"] == [] and "spireFrame" not in pending
            host.decision("select" if selection else "none")
            settled, frame = observe_spire(host)
            assert settled["decisionReady"] and frame["actionMap"]


def test_pending_native_recalculation_blocks_decision_frame(tmp_path, qa):
    with qa["launch"](tmp_path, "deferred-refresh", strict=False, probe=True) as host:
        host.start(startRoomMode="Monster", enableSpireBridge=True)
        host.decision("none")
        pending = host.checked("probe.spire_refresh")
        assert pending["combat"]["busy"] is True
        assert pending["decisionReady"] is False
        assert pending["legalActions"] == [] and "spireFrame" not in pending
        host.decision("none")
        settled, frame = observe_spire(host)
        assert settled["decisionReady"] and frame["actionMap"]
        host.checked("probe.spire_selection", scenario="multi")
        host.decision("select")
        pending = host.checked("probe.spire_refresh")
        assert pending["decisionReady"] is False
        assert pending["legalActions"] == [] and "spireFrame" not in pending
        host.decision("select")


@pytest.mark.parametrize(
    ("scenario", "expected", "count"),
    [
        ("multi", "committed", 2),
        ("short", "committed", 1),
        ("optional", "committed", 0),
        ("cancel", "canceled", 0),
        ("bundle", "committed", 1),
    ],
)
@pytest.mark.parametrize("character", ["IRONCLAD", "SILENT"])
def test_virtual_selection_submits_once(
    tmp_path, qa, scenario, expected, count, character
):
    pytest.importorskip("numpy")
    from sl2_arena.agents.spirenet.selection import VirtualSelection
    from sl2_arena.agents.spirenet.spire.proto import parse_frame
    from sl2_arena.agents.spirenet.spire.schema import CardCol, G, Table, Verb

    with qa["launch"](tmp_path, scenario, strict=False, probe=True) as host:
        host.start(
            startRoomMode="RestSite", enableSpireBridge=True, character=character
        )
        host.checked(
            "probe.spire_selection",
            scenario="optional" if scenario == "cancel" else scenario,
        )
        host.decision("select")
        contract = spirenet.SPECS[character].contract
        observation, wire = observe_spire(host, contract)
        assert wire["tableCount"] == contract["tableCount"]
        frame = parse_frame(base64.b64decode(wire["frameB64"]), verify_hashes=True)
        scope = observation["selectionScope"]
        virtual = VirtualSelection(
            frame, {entry["modelRow"]: entry for entry in wire["actionMap"]}, scope
        )
        if scenario == "bundle":
            entry = next(
                entry
                for entry in virtual.bundle_rows().values()
                if entry["selection"]["mode"] == "take"
            )
            decision = spirenet.SpireDecision(
                indices=tuple(entry["selection"]["indices"])
            )
        else:
            if scenario == "short":
                assert scope["min"] == scope["max"] == len(scope["candidates"]) == 1
                assert host.checked("select.list")["min"] == 3
            picked_row = None
            for step in range(count):
                rescored, mapped = virtual.frame_and_rows()
                parse_frame(rescored.payload, verify_hashes=True)
                assert rescored.gvals[G.SEL_COUNT] == step
                assert not any(
                    entry["verb"] == Verb.CONFIRM_SELECTION for entry in mapped.values()
                )
                if scenario == "multi":
                    entry = next(
                        entry
                        for entry in mapped.values()
                        if len(entry.get("candidateIndices", [])) >= 2
                    )
                    if step:
                        assert entry["source"] == picked_row
                        assert (
                            rescored.table(Table.CARDS)[picked_row, CardCol.SEL_COUNT]
                            == 1
                        )
                else:
                    entry = next(
                        entry
                        for entry in mapped.values()
                        if entry["verb"] == Verb.SELECT_CARD
                    )
                picked_row = entry["source"]
                assert virtual.choose(entry) is None
            rescored, mapped = virtual.frame_and_rows()
            parse_frame(rescored.payload, verify_hashes=True)
            assert rescored.gvals[G.SEL_COUNT] == count
            terminal = Verb.CANCEL if scenario == "cancel" else Verb.CONFIRM_SELECTION
            decision = virtual.choose(
                next(entry for entry in mapped.values() if entry["verb"] == terminal)
            )
            assert decision is not None

        if decision.indices is not None:
            assert len(set(decision.indices)) == len(decision.indices) == count
        if scenario == "multi":
            names = [scope["candidates"][index]["id"] for index in decision.indices]
            assert names[0] == names[1]
        sequence, settlement = host.submit(observation, **decision.resolve(observation))
        assert sequence == 1
        assert settlement["status"] == expected, settlement


def test_model_inference_and_hud_wait_for_nested_settlement(tmp_path, qa, monkeypatch):
    pytest.importorskip("torch")
    pytest.importorskip("numpy")
    if reason := spirenet.unavailable_reason():
        pytest.skip(reason)
    from sl2_arena.native_hud import NativeHud

    with qa["launch"](tmp_path, "nested") as host:
        host.start(startRoomMode="RestSite", enableSpireBridge=True)
        agent = spirenet.SpireNetAgent()
        rest, _ = observe_spire(host)
        parent = host.act(
            rest,
            "rest_choose",
            lambda params: params["id"] == "SMITH",
            status="selection_opened",
        )
        host.decision("select")
        observation, wire = observe_spire(host)
        assert observation["pendingParentActionSeq"] == parent
        first = agent.decide_spire(observation, wire, Event())
        second = agent.decide_spire(observation, wire, Event())
        assert first == second and not first.fallback_used
        assert first.indices is not None and len(first.indices) == 1
        assert agent._state is None
        seq, child = host.submit(observation, **first.resolve(observation))
        assert child["status"] == "committed"
        assert host.settle(parent, "committed")["status"] == "committed"
        agent.settle_spire(seq, first, child["status"])
        state = agent._state
        assert state.history.room is not None and state.cycle.observed is None
        agent.settle_spire(seq, second, child["status"])
        assert agent._state is state

    with qa["launch"](tmp_path, "combat-hud") as host:
        host.start(startRoomMode="Monster", enableSpireBridge=True)
        observation, wire = observe_spire(host)
        from sl2_arena.agents.spirenet.engine import SpireInferencePool

        engine = SpireInferencePool._engine()
        original_infer = engine.infer
        guard_modes = []

        def infer(**kwargs):
            result = original_infer(**kwargs)
            guard_modes.append(result["ux_guard_enabled"])
            return result

        monkeypatch.setattr(engine, "infer", infer)
        unguarded = spirenet.SpireNetAgent(ux_guard=False).decide_spire(
            observation, wire, Event()
        )
        assert not unguarded.fallback_used
        decision = spirenet.SpireNetAgent().decide_spire(observation, wire, Event())
        assert guard_modes == [False, True] and engine.ux_guard_enabled is True
        action = decision.resolve(observation)["action"]
        assert not decision.fallback_used
        assert "P(Win)" in decision.thinking and "战后 HP" in decision.thinking
        assert 1 <= len(decision.top_candidates) <= 3

        class Client:
            def hud_push(self, payload, **_):
                self.payload = payload

        client = Client()
        hud = NativeHud(client, {}, None)
        hud.preview(observation, decision, {"handle": action["handle"]}, [])
        hud.push(observation, paused=True, speed=1, force=True)
        evaluation = client.payload["evaluation"]
        assert set(evaluation) == {
            "winProb",
            "value",
            "postCombatHpRatio",
            "postCombatHp",
        }
        assert evaluation["postCombatHp"] == round(
            evaluation["postCombatHpRatio"] * observation["player"]["maxHp"]
        )


def test_silent_private_character_and_poison_lethal(tmp_path, qa):
    pytest.importorskip("torch")
    np = pytest.importorskip("numpy")
    from sl2_arena.agents.spirenet.engine import SpireInferencePool
    from sl2_arena.agents.spirenet.spire import schema as S
    from sl2_arena.agents.spirenet.spire.proto import parse_frame

    with qa["launch"](tmp_path, "silent-poison") as host:
        host.start(startRoomMode="Monster", enableSpireBridge=True, character="SILENT")
        agent = spirenet.SpireNetAgent("SILENT")
        obs, wire = observe_spire(host, agent.spire_frame_contract)
        defect = spirenet.SpireNetAgent("DEFECT")
        wrong_public = obs | {
            "player": obs["player"] | {"character": "DEFECT"},
            "effectiveConfig": obs["effectiveConfig"] | {"character": "DEFECT"},
        }
        from sl2_arena.rpc.config import RunConfig

        runner = RunOrchestrator(
            defect, config=RunConfig(character="DEFECT"), trace_dir=tmp_path
        )
        runner._extract_spire_frame(wrong_public | {"ownershipEpoch": 0})
        defect._state = object()
        runner._extract_spire_frame(
            wrong_public | {"ownershipEpoch": 1, "controlMode": "human_takeover"}
        )
        assert defect._state is None
        resumed = runner._extract_spire_frame(
            wrong_public
            | {"ownershipEpoch": 2, "controlMode": "ai", "spireFrame": wire}
        )
        with pytest.raises(ValueError, match="私有帧角色不匹配"):
            runner._decide(Mock(), resumed, 1)

        frame = parse_frame(base64.b64decode(wire["frameB64"]))
        tables = list(frame.tables)
        creatures = frame.table(S.Table.CREATURES).copy()
        tables[S.Table.CREATURES] = creatures
        combat = SimpleNamespace(
            tables=tables, gvals=frame.gvals, episode_id=frame.episode_id
        )
        actions = frame.table(S.Table.ACTIONS)
        end_turn = int(
            np.flatnonzero(actions[:, S.ActionCol.VERB] == S.Verb.END_TURN)[0]
        )
        play = int(np.flatnonzero(actions[:, S.ActionCol.VERB] == S.Verb.PLAY_CARD)[0])
        enemies = (creatures[:, S.CreatureCol.SEAT] < 0) & (
            creatures[:, S.CreatureCol.ALIVE] != 0
        )
        assert enemies.any()
        creatures[enemies, S.CreatureCol.POISON_NEXT_TURN] = creatures[
            enemies, S.CreatureCol.HP
        ]
        guard = SpireInferencePool._engine("SILENT").ux_guard.fork()
        logits = np.zeros(len(actions))
        logits[play] = 1
        result = guard.evaluate("silent", combat, logits.copy(), peek=True)
        assert (result.chosen, result.event) == (end_turn, "poison_lethal")
        creatures[enemies, S.CreatureCol.POISON_NEXT_TURN] -= 1
        result = guard.evaluate("silent", combat, logits.copy(), peek=True)
        assert result.chosen == play and result.event is None


def test_pool_checks_checkpoint_metadata_and_evicts_before_loading(monkeypatch):
    pytest.importorskip("torch")
    from collections import OrderedDict

    from sl2_arena.agents.spirenet import engine

    class Pool(engine.SpireInferencePool):
        _cache = OrderedDict()

    monkeypatch.setattr(
        engine,
        "checkpoint_sha256",
        lambda character: spirenet.SPECS[character].checkpoint_sha256,
    )
    loads = []

    def load(path, **kwargs):
        assert kwargs["weights"] == "ema"
        assert len(Pool._cache) < 2
        spec = next(s for s in spirenet.SPECS.values() if s.checkpoint == path)
        loads.append(spec.character)
        return SimpleNamespace(
            model=SimpleNamespace(
                checkpoint_character="IRONCLAD"
                if spec.character == "FOOL"
                else spec.character,
                reset_flags=spec.reset_flags,
                expected_n_tables=spec.table_count,
                vocab=SimpleNamespace(hash=spec.contract["vocabHash"]),
                catalog=SimpleNamespace(hash=spec.contract["catalogHash"]),
            )
        )

    monkeypatch.setattr(engine, "AdvisorEngine", load)
    ironclad = Pool._engine("IRONCLAD")
    Pool._engine("SILENT")
    assert Pool._engine("IRONCLAD") is ironclad
    Pool._engine("DEFECT")
    assert [e.model.checkpoint_character for e in Pool._cache.values()] == [
        "IRONCLAD",
        "DEFECT",
    ]
    with pytest.raises(ValueError, match="checkpoint 角色不匹配"):
        Pool._engine("FOOL")
    assert loads == ["IRONCLAD", "SILENT", "DEFECT", "FOOL"]
    assert [e.model.checkpoint_character for e in Pool._cache.values()] == ["DEFECT"]
    monkeypatch.setitem(
        spirenet.SPECS,
        "FOOL",
        replace(spirenet.SPECS["DEFECT"], character="FOOL"),
    )
    with pytest.raises(ValueError, match="checkpoint 角色不匹配"):
        Pool._engine("FOOL")
    assert loads == ["IRONCLAD", "SILENT", "DEFECT", "FOOL"]


def test_virtual_selection_silent_survivor_discard(tmp_path, qa):
    pytest.importorskip("numpy")
    from sl2_arena.agents.spirenet.selection import VirtualSelection
    from sl2_arena.agents.spirenet.spire.proto import parse_frame
    from sl2_arena.agents.spirenet.spire.schema import Verb

    with qa["launch"](tmp_path, "silent-survivor") as host:
        host.start(startRoomMode="Monster", enableSpireBridge=True, character="SILENT")
        for _ in range(3):
            combat = host.decision("none")
            if any(
                a["params"].get("cardId") == "SURVIVOR" for a in combat["legalActions"]
            ):
                break
            host.act(combat, "end_turn")
        parent = host.act(
            combat,
            "play_card",
            lambda params: params.get("cardId") == "SURVIVOR",
            status="selection_opened",
        )
        host.decision("select")
        obs, wire = observe_spire(host, spirenet.SPECS["SILENT"].contract)
        scope = obs["selectionScope"]
        assert (wire["tableCount"], scope["screen"], scope["min"], scope["max"]) == (
            32,
            "NPlayerHand",
            1,
            1,
        )
        frame = parse_frame(base64.b64decode(wire["frameB64"]), verify_hashes=True)
        virtual = VirtualSelection(
            frame, {a["modelRow"]: a for a in wire["actionMap"]}, scope
        )
        _, rows = virtual.frame_and_rows()
        pick = next(a for a in rows.values() if a["verb"] == Verb.SELECT_CARD)
        assert virtual.choose(pick) is None
        chosen_frame, rows = virtual.frame_and_rows()
        parse_frame(chosen_frame.payload, verify_hashes=True)
        decision = virtual.choose(
            next(a for a in rows.values() if a["verb"] == Verb.CONFIRM_SELECTION)
        )
        assert len(decision.indices) == 1
        _, settlement = host.submit(obs, **decision.resolve(obs))
        assert settlement["status"] == "committed"
        assert host.settle(parent, "committed")["status"] == "committed"


@pytest.mark.parametrize("cancel_waiter", [False, True])
def test_pool_queues_four_callers_and_cancels_while_waiting(monkeypatch, cancel_waiter):
    pytest.importorskip("torch")
    from sl2_arena.agents.spirenet.engine import SpireInferencePool

    pool = SpireInferencePool
    entered = Event()
    release = Event()
    calls = []

    def infer(engine, wire, observation, *args, **kwargs):
        calls.append(wire)
        if wire == 0:
            entered.set()
            assert release.wait(5)
        return AgentDecision(action_id=wire)

    monkeypatch.setattr(pool, "_engine", lambda character: None)
    monkeypatch.setattr(pool, "_infer", infer)
    events = [Event() for _ in range(4)]
    with ThreadPoolExecutor(max_workers=4) as executor:
        try:
            futures = [executor.submit(pool.run, None, {}, 0, events[0], None)]
            assert entered.wait(5)
            for index in range(1, 4):
                futures.append(
                    executor.submit(pool.run, None, {}, index, events[index], None)
                )
                with pool._condition:
                    assert pool._condition.wait_for(
                        lambda: len(pool._queue) == index,
                        timeout=5,
                    )
            if cancel_waiter:
                events[1].set()
                with pytest.raises(InterruptedError, match="已取消"):
                    futures[1].result(timeout=2)
            assert calls == [0]
        finally:
            release.set()
        expected = [0, 2, 3] if cancel_waiter else [0, 1, 2, 3]
        assert [futures[i].result(timeout=5).action_id for i in expected] == expected
    assert calls == expected
    assert pool._pending == 0


def test_wrapper_color_and_defaults_affect_spirenet_fingerprint(tmp_path):
    wrapper = tmp_path / "spirenet_silent.py"
    source = (
        PROJECT_ROOT / "backend/sl2_arena/agents/bots/spirenet_silent.py"
    ).read_text()
    wrapper.write_text(source)
    original = AlgorithmRegistry(tmp_path).get_algorithm("spirenet_silent")
    wrapper.write_text(source.replace('"ux_guard": True', '"ux_guard": False'))
    changed = AlgorithmRegistry(tmp_path).get_algorithm("spirenet_silent")
    assert original.color == "#2ebd5e"
    assert changed.default_params["ux_guard"] is False
    assert changed.implementation_sha256 != original.implementation_sha256


def test_pool_auto_recovers_from_cuda_initialization_and_cpu_is_explicit(monkeypatch):
    torch = pytest.importorskip("torch")
    from collections import OrderedDict
    from sl2_arena.agents.spirenet import engine

    class Pool(engine.SpireInferencePool):
        _cache = OrderedDict()
        _cuda_failed = False

    spec = spirenet.SPECS["IRONCLAD"]
    monkeypatch.setattr(engine, "checkpoint_sha256", lambda _: spec.checkpoint_sha256)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)

    def fail():
        raise RuntimeError("CUDA startup error")

    monkeypatch.setattr(torch.cuda, "init", fail)
    load = Mock(
        return_value=SimpleNamespace(
            model=SimpleNamespace(
                checkpoint_character=spec.character,
                reset_flags=spec.reset_flags,
                expected_n_tables=spec.table_count,
                vocab=SimpleNamespace(hash=spec.contract["vocabHash"]),
                catalog=SimpleNamespace(hash=spec.contract["catalogHash"]),
            ),
        )
    )
    monkeypatch.setattr(engine, "AdvisorEngine", load)
    monkeypatch.setenv("SL2_ARENA_SPIRENET_DEVICE", "auto")
    cpu = Pool._engine()
    assert load.call_args.kwargs["device"] == "cpu"
    monkeypatch.setenv("SL2_ARENA_SPIRENET_DEVICE", "cpu")
    assert Pool._engine() is cpu
    assert load.call_count == 1
    monkeypatch.setenv("SL2_ARENA_SPIRENET_DEVICE", "cuda")
    with pytest.raises(RuntimeError, match="CUDA startup error"):
        Pool._engine()
