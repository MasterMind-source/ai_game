"""Headless Stage 2 wire, mapping, isolation and determinism gates."""

import base64
from dataclasses import replace
import runpy
import struct

import pytest

from sl2_arena.agents.base import public_view
from sl2_arena.agents.heuristic import HeuristicAgent
from sl2_arena.rpc.client import Protocol04Client, ProtocolError
from sl2_arena.rpc.config import PROJECT_ROOT, PlatformProfile, RunConfig
from sl2_arena.rpc.launcher import ProcessLauncher
from sl2_arena.rpc.sandbox import SandboxDirManager
from sl2_arena.runner import RunCallbacks, RunOrchestrator
from sl2_arena.trace import read_trace
from spire.proto import parse_frame
from spire.schema import H, HEADER_VOLATILE, Kind, ResetFlag, Verb


PROFILE = PlatformProfile()
CONFIG = RunConfig(seed="FLOWTEST", start_room_mode="Monster")
CONTRACT = dict(
    resetFlags=2843, tableCount=20, vocabHash=-2099757099, catalogHash=-1799481386
)


class PersistentSandbox(SandboxDirManager):
    def environment(self):
        return super().environment() | {"NINEFOLD_PERSISTENT_HOST": "1"}


@pytest.fixture(scope="module")
def qa():
    return runpy.run_path(str(PROJECT_ROOT / "ninefold/tools/qa/protocol_0_4.py"))


def stable_payload(wire):
    data = bytearray(base64.b64decode(wire["frameB64"]))
    parse_frame(data, verify_hashes=True)
    for word in HEADER_VOLATILE:
        struct.pack_into("<i", data, word * 4, 0)
    return data


def check_frame(observation, kind):
    wire = observation["spireFrame"]
    assert {key: wire[key] for key in CONTRACT} == CONTRACT
    assert wire["drawPatchCount"] == 15
    assert wire["resetFlags"] & ResetFlag.KNOWN_DRAW_POSITIONS
    frame = parse_frame(
        base64.b64decode(wire["frameB64"], validate=True), verify_hashes=True
    )
    assert frame.kind == kind
    assert (frame.table_count, frame.vocab_hash, frame.catalog_hash) == (
        wire["tableCount"],
        wire["vocabHash"],
        wire["catalogHash"],
    )
    assert frame.n_actions == wire["legalCount"]
    assert len(wire["actionMap"]) + wire["unmappedCount"] == frame.n_actions
    assert [row[:6] for row in frame.actions] == sorted(
        {row[:6] for row in frame.actions}
    )
    for entry in wire["actionMap"]:
        assert 0 <= entry["modelRow"] < frame.n_actions
        if "selection" not in entry:
            action = observation["legalActions"][entry["actionId"]]
            assert action["handle"] == entry["handle"]
    return frame


def test_persistent_bridge_uses_same_actions_rng_and_digest(tmp_path):
    with (
        PersistentSandbox(PROFILE, parent=tmp_path) as sandbox,
        ProcessLauncher(sandbox, CONFIG) as host,
    ):
        client = Protocol04Client(host.ready)
        assert "spire_bridge" in client.identity["capabilities"]

        def play(enabled):
            # The preceding reset can supply the next run's opt-in.
            fields = CONFIG.start_fields()
            if enabled:
                fields.pop("enableSpireBridge")
            client.start(**fields)
            client.wait_for_decision_ready()
            client.speed_set(2)
            audits = []
            stages = set()
            for sequence in range(1, 61):
                observation = client.wait_for_decision_ready(
                    include_audit=True, include_spire_frame=True
                )
                repeat = client.observe(include_audit=True, include_spire_frame=True)
                plain = client.observe(include_audit=True)
                assert repeat["audit"] == plain["audit"] == observation["audit"]
                audits.append(observation["audit"])
                stage = observation["awaiting"]
                if enabled:
                    kind = {
                        "none": Kind.COMBAT,
                        "reward": Kind.REWARD,
                        "card": Kind.CARD_REWARD,
                        "map": Kind.MAP,
                    }[stage]
                    check_frame(observation, kind)
                    assert observation["spireFrame"]["actionMap"]
                    assert observation["spireFrame"]["unmappedCount"] == 0
                    assert (
                        repeat.pop("spireFrame")["actionMap"]
                        == observation.pop("spireFrame")["actionMap"]
                    )
                    if sequence == 1:
                        with pytest.raises(
                            ProtocolError, match="ERR_SPIRE_INCOMPATIBLE.*catalogHash"
                        ):
                            client.observe(
                                include_spire_frame=True,
                                spire_frame_contract=CONTRACT | {"catalogHash": 0},
                            )
                assert "spireFrame" not in plain
                assert "spireFrame" not in observation
                assert repeat == plain
                stages.add(stage)
                if stage == "map":
                    assert stages == {"none", "reward", "card", "map"}
                    return audits
                client.submit(
                    observation,
                    sequence,
                    **HeuristicAgent().decide(observation).resolve(observation),
                )
                assert client.wait_for_settlement(sequence)["status"] in {
                    "committed",
                    "selection_opened",
                }
            pytest.fail("Combat did not reach the reward and map windows")

        try:
            baseline = play(False)
            client.run_reset(enable_spire_bridge=True)
            assert play(True) == baseline
            client.run_reset()
            assert play(False) == baseline
        finally:
            client.quit()


def test_cold_bootstrap_bridge_and_runner_payload_isolation(tmp_path):
    config = replace(CONFIG, enable_spire_bridge=True)
    snapshots = []
    stop_views = []
    private_frames = []
    runner = RunOrchestrator(
        HeuristicAgent(),
        config=config,
        trace_dir=tmp_path,
        launch_mode="bootstrap",
        callbacks=RunCallbacks(on_state_snapshot=snapshots.append),
    )

    def stop(observation):
        stop_views.append(public_view(observation))
        private_frames.append(runner._spire_frame)
        return True

    result = runner.run(stop_at=stop)
    assert snapshots and stop_views and private_frames[0]
    assert private_frames[0]["drawPatchCount"] == 15
    assert (
        parse_frame(base64.b64decode(private_frames[0]["frameB64"])).header[H.N_ACTIONS]
        > 0
    )
    assert all("spireFrame" not in view for view in snapshots + stop_views)
    assert all(
        "spireFrame" not in str(event) for event in read_trace(result.trace_path)
    )
    assert runner._spire_frame is None


def test_single_select_action_map_submits_native_candidate(tmp_path):
    config = replace(CONFIG, start_room_mode="RestSite", enable_spire_bridge=True)
    with (
        SandboxDirManager(PROFILE, parent=tmp_path) as sandbox,
        ProcessLauncher(sandbox, config) as host,
    ):
        client = Protocol04Client(host.ready)
        try:
            client.start(**config.start_fields())
            rest = client.wait_for_decision_ready(include_spire_frame=True)
            check_frame(rest, Kind.REST)
            smith = next(
                action
                for action in rest["legalActions"]
                if action["params"].get("id") == "SMITH"
            )
            client.submit(rest, 1, action=smith)
            assert client.wait_for_settlement(1)["status"] == "selection_opened"
            selection = client.wait_for_decision_ready(
                include_spire_frame=True, after_decision_seq=rest["decisionSeq"]
            )
            check_frame(selection, Kind.CARD_SELECT)
            assert (
                selection["selectionScope"]["min"]
                == selection["selectionScope"]["max"]
                == 1
            )
            mappings = [
                entry
                for entry in selection["spireFrame"]["actionMap"]
                if entry["selection"]["mode"] == "take"
            ]
            assert len(mappings) == len(selection["selectionScope"]["candidates"])
            last = mappings[-1]
            assert (
                last["handle"]
                == selection["selectionScope"]["candidates"][last["actionId"]]["handle"]
            )
            client.submit(selection, 2, selection=last["selection"])
            assert client.wait_for_settlement(2)["status"] == "committed"
            assert client.wait_for_settlement(1, final=True)["status"] == "committed"
        finally:
            client.quit()


def test_all_draw_signatures_and_unknown_order_are_public_only(tmp_path, qa):
    with qa["launch"](tmp_path, "unknown-draw", strict=False, probe=True) as host:
        disabled = host.checked("probe.spire_status")
        assert not disabled["enabled"] and not disabled["hasContext"]
        assert disabled["patchCount"] == 0 and disabled["patches"] == []
        host.start(startRoomMode="Monster", enableSpireBridge=True)
        status = host.checked("probe.spire_status")
        assert status["enabled"] and status["hasContext"]
        assert status["patchCount"] == len(set(status["patches"])) == 15
        assert any(name.endswith("Hook.AfterShuffle") for name in status["patches"])
        permutation = host.checked("probe.spire_unknown_draw")
        assert permutation["count"] >= 2
        assert permutation["rngBefore"] == permutation["rngAfter"]
        assert stable_payload(permutation["before"]) == stable_payload(
            permutation["after"]
        )


def test_pandoras_box_lazy_transform_preserves_rng_and_digest(tmp_path, qa):
    def play(enabled):
        with qa["launch"](
            tmp_path, f"pandora-{enabled}", strict=False, probe=True
        ) as host:
            original = host.start(startRoomMode="RestSite", enableSpireBridge=enabled)
            host.checked("probe.spire_pandora")
            qa["poll"](
                lambda: host.checked("probe.spire_status"),
                lambda status: status["pandoraDone"] is True,
            )
            transformed = host.observe(audit=True)
            before = [card["id"] for card in original["player"]["masterDeck"]]
            after = [card["id"] for card in transformed["player"]["masterDeck"]]
            assert after != before and len(after) == len(before)
            repeat = host.observe(audit=True)
            assert repeat["audit"] == transformed["audit"]
            return transformed["audit"], after

    assert play(False) == play(True)


def test_complex_selection_and_empty_single_are_explicitly_unmapped(tmp_path, qa):
    with qa["launch"](tmp_path, "multi-select", strict=False, probe=True) as host:
        host.start(startRoomMode="RestSite", enableSpireBridge=True)
        empty = host.checked("probe.spire_empty_single")
        assert empty["actionMap"] == [] and empty["unmappedCount"] == 1
        assert "effectiveMin=0:effectiveMax=0" in empty["unmapped"][0]["reason"]
        host.checked("probe.spire_selection")
        host.decision("select")
        observation = host.checked("observe", includeSpireFrame=True)
        frame = check_frame(observation, Kind.CARD_SELECT)
        assert observation["selectionScope"]["min"] == 2
        assert frame.n_actions > 0 and observation["spireFrame"]["actionMap"] == []
        assert all(
            "complex_selection:" in row["reason"] and "min=2:max=2" in row["reason"]
            for row in observation["spireFrame"]["unmapped"]
        )


@pytest.mark.parametrize(
    ("room", "kind"),
    [("Shop", Kind.SHOP), ("Unassigned", Kind.EVENT), ("Treasure", Kind.TREASURE)],
)
def test_room_action_maps_keep_upstream_semantics(tmp_path, qa, room, kind):
    with qa["launch"](tmp_path, room, strict=False, probe=True) as host:
        host.start(startRoomMode=room, enableSpireBridge=True)
        observation = host.checked("observe", includeSpireFrame=True)
        frame = check_frame(observation, kind)
        assert observation["spireFrame"]["actionMap"]
        assert observation["spireFrame"]["unmappedCount"] == 0
        if room == "Treasure":
            host.act(observation, "treasure_open")
            host.decision("reward")
            reward = host.checked("observe", includeSpireFrame=True)
            frame = check_frame(reward, Kind.TREASURE)
            skip = next(
                entry
                for entry in reward["spireFrame"]["actionMap"]
                if reward["legalActions"][entry["actionId"]]["kind"] == "reward_skip"
            )
            assert frame.actions[skip["modelRow"]][0] == Verb.SKIP
            host.submit(reward, reward["legalActions"][skip["actionId"]])
            host.decision("map")


@pytest.mark.parametrize(
    ("room", "kind"), [("Monster", Kind.COMBAT), ("RestSite", Kind.REST)]
)
def test_potion_rows_submit_use_and_drop_in_their_native_slots(
    tmp_path, qa, room, kind
):
    with qa["launch"](tmp_path, f"potions-{room}", strict=False, probe=True) as host:
        host.start(startRoomMode=room, enableSpireBridge=True)
        host.checked("potion.give", id="BLOOD_POTION")
        host.checked("potion.give", id="BLOOD_POTION")
        observation = qa["poll"](
            lambda: host.checked("observe", includeSpireFrame=True),
            lambda obs: (
                obs["decisionReady"]
                and sum(a["kind"] == "drop_potion" for a in obs["legalActions"]) == 2
            ),
        )
        frame = check_frame(observation, kind)
        for verb in (Verb.USE_POTION, Verb.DISCARD_POTION):
            assert sum(row[0] == verb for row in frame.actions) == 2
        for family, slot in (("use_potion", 0), ("drop_potion", 1)):
            mapping = next(
                entry
                for entry in observation["spireFrame"]["actionMap"]
                if observation["legalActions"][entry["actionId"]]["kind"] == family
                and observation["legalActions"][entry["actionId"]]["params"]["slot"]
                == slot
            )
            host.submit(observation, observation["legalActions"][mapping["actionId"]])
            host.decision()
            observation = host.checked("observe", includeSpireFrame=True)
            check_frame(observation, kind)
        assert all(potion["empty"] for potion in observation["player"]["potions"])
