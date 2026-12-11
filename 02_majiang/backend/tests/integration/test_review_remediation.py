"""Comprehensive regression tests covering all Code Review P0/P1 remediation items."""

import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from majiang.api.app import app, session_manager
from majiang.cheat.vision import CheatPermissions, CheatVisionService
from majiang.core.engine import GameEngine
from majiang.core.hand_eval import can_win_hand, estimate_shanten, is_seven_pairs
from majiang.core.state import TableState
from majiang.core.types import Action, ActionType, ControllerKind, DecisionResult, PlayerObservation
from majiang.players.base import PlayerController, SeatConfig
from majiang.rules.assembler import RuleAssembler
from majiang.rules.components.sichuan import SichuanBloodScoring, SichuanMissingSuitValidator
from majiang.rules.options import get_sichuan_option_schema


def test_p0_1_no_circular_import_on_direct_core_state_import() -> None:
    proc = subprocess.run(
        [sys.executable, "-c", "import majiang.core.state; import majiang.analytics.recorder"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_p0_2_p1_4_p1_8_seven_pairs_strict_vs_dragon_and_shanten_with_missing_meld() -> None:
    triple_dragon = ["1W"] * 4 + ["2T"] * 4 + ["3T"] * 4 + ["5W", "5W"]
    # Sichuan dragon seven pairs allows 4-of-a-kind as 2 pairs
    assert is_seven_pairs(triple_dragon, allow_four_as_two_pairs=True)
    # Strict 7 pairs rejects hands with fewer than 7 distinct tile types
    assert not is_seven_pairs(triple_dragon, allow_four_as_two_pairs=False)
    assert not can_win_hand(
        triple_dragon,
        allow_seven_pairs=True,
        allow_dragon_seven_pairs=False,
    )

    # Distinct dragon names: 龙七对 / 双龙七对 / 三龙七对
    scoring = SichuanBloodScoring({"max_fan": 0})
    res3 = scoring.evaluate_hand_fan(triple_dragon, [])
    assert any(i["name"] == "三龙七对" for i in res3["items"])

    double_dragon = ["1W"] * 4 + ["2W"] * 4 + ["3T", "3T", "5T", "5T", "7T", "7T"]
    res2 = scoring.evaluate_hand_fan(double_dragon, [])
    assert any(i["name"] == "双龙七对" for i in res2["items"])

    # Shanten must heavily penalize missing-suit tiles inside open melds
    hand = ["1W", "2W", "3W", "4W", "5W", "6W", "7W", "8W", "9W", "2T", "2T"]
    bad_meld = [{"type": "peng", "tiles": ["5B", "5B", "5B"]}]
    assert estimate_shanten(hand, bad_meld, missing_suit="B") >= 10


def test_p0_3_concealed_gang_masked_for_opponents_and_fair_advisor() -> None:
    state = TableState(round_id="r_mask", rule_id="sichuan_blood", seed=1)
    state.hands[0] = ["1W"] * 13
    state.melds[1] = [{"type": "gang_an", "tiles": ["5W", "5W", "5W", "5W"], "from_seat": 1}]
    state.melds[0] = [{"type": "gang_an", "tiles": ["9T", "9T", "9T", "9T"], "from_seat": 0}]

    obs0 = state.build_fair_observation(0, [])
    # Own concealed gang remains visible
    assert obs0.melds[0][0]["tiles"] == ["9T", "9T", "9T", "9T"]
    # Opponent concealed gang must be masked as BACK
    assert obs0.melds[1][0]["tiles"] == ["BACK", "BACK", "BACK", "BACK"]
    # Deep copy check: mutating observation does not mutate internal state
    obs0.melds[0][0]["tiles"].append("1W")
    assert len(state.melds[0][0]["tiles"]) == 4


def test_p0_4_p0_5_p0_7_fair_mode_blocks_rest_ws_perspective_events_advice_and_active_replay() -> None:
    with TestClient(app) as client:
        create_res = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "pace_mode": "slow",
                "delay_seconds": 0.0,
                "allow_cheats": False,
                "seed": 1234,
                "save_replay": True,
                "seats": [
                    {"seat": 0, "name": "master", "kind": "human"},
                    {"seat": 1, "name": "AI-1", "kind": "scripted_ai"},
                    {"seat": 2, "name": "AI-2", "kind": "scripted_ai"},
                    {"seat": 3, "name": "AI-3", "kind": "scripted_ai"},
                ],
            },
        )
        assert create_res.status_code == 200
        body = create_res.json()
        sid = body["session_id"]
        replay_name = body["snapshot"]["replay_filename"]

        # REST perspective=god and perspective=seat_1 must be forced back to seat_0
        for bad_persp in ("god", "seat_1", "seat_2"):
            r = client.get(f"/api/sessions/{sid}?perspective={bad_persp}")
            assert r.status_code == 200
            snap = r.json()["snapshot"]
            assert snap["perspective"] == "seat_0"
            if snap["state"]:
                assert all(t == "BACK" for t in snap["state"]["hands"]["1"])

        # Active fair human replay cannot be downloaded mid-game
        assert client.get(f"/api/replays/{replay_name}").status_code == 403

        # WS trying to switch to seat_1 must stay locked to seat_0 and project events
        with client.websocket_connect(f"/ws/sessions/{sid}?perspective=seat_1") as ws:
            init_msg = ws.receive_json()
            assert init_msg["snapshot"]["perspective"] == "seat_0"
            ws.send_json({"type": "set_perspective", "perspective": "seat_2"})
            msg = ws.receive_json()
            while msg["type"] != "snapshot":
                msg = ws.receive_json()
            assert msg["snapshot"]["perspective"] == "seat_0"

        client.delete(f"/api/sessions/{sid}")

        # Now test P0-7: allow_cheats=True, but decision_advisor & advisor_omniscient still OFF
        c2 = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "allow_cheats": True,
                "delay_seconds": 0.0,
                "save_replay": False,
                "seats": [
                    {"seat": 0, "name": "master", "kind": "human"},
                    {"seat": 1, "name": "AI-1", "kind": "scripted_ai"},
                    {"seat": 2, "name": "AI-2", "kind": "scripted_ai"},
                    {"seat": 3, "name": "AI-3", "kind": "scripted_ai"},
                ],
            },
        )
        sid2 = c2.json()["session_id"]
        # Advisor disabled -> 403
        assert client.get(f"/api/sessions/{sid2}/advice?omniscient=true").status_code == 403
        # Enable fair advisor only, NOT omniscient -> requesting omniscient=true must still 403
        client.post(
            f"/api/sessions/{sid2}/cheats",
            json={"enabled": True, "decision_advisor": True, "advisor_omniscient": False},
        )
        assert client.get(f"/api/sessions/{sid2}/advice?omniscient=true").status_code == 403
        assert client.get(f"/api/sessions/{sid2}/advice?omniscient=false").status_code == 200
        client.delete(f"/api/sessions/{sid2}")


def test_p0_8_and_p1_17_validation_duplicate_seats_multi_human_and_path_traversal() -> None:
    with TestClient(app) as client:
        # Duplicate seat IDs -> 422
        dup = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "seats": [
                    {"seat": 0, "name": "A", "kind": "scripted_ai"},
                    {"seat": 0, "name": "B", "kind": "scripted_ai"},
                    {"seat": 2, "name": "C", "kind": "scripted_ai"},
                    {"seat": 3, "name": "D", "kind": "scripted_ai"},
                ],
            },
        )
        assert dup.status_code == 422

        # Multiple human seats -> 422
        multi_h = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "seats": [
                    {"seat": 0, "name": "H1", "kind": "human"},
                    {"seat": 1, "name": "H2", "kind": "human"},
                    {"seat": 2, "name": "AI-1", "kind": "scripted_ai"},
                    {"seat": 3, "name": "AI-2", "kind": "scripted_ai"},
                ],
            },
        )
        assert multi_h.status_code == 422

        # rule_id path traversal -> 400
        trav = client.post(
            "/api/sessions",
            json={
                "rule_id": "../../etc/passwd",
                "seats": [
                    {"seat": i, "name": f"AI-{i}", "kind": "scripted_ai"} for i in range(4)
                ],
            },
        )
        assert trav.status_code == 400

    assembler = RuleAssembler()
    with pytest.raises(ValueError, match="Invalid rule_id"):
        assembler.assemble_by_id("../ai_defaults")


def test_p1_2_p1_3_p1_5_p1_6_p1_7_p1_14_rule_accuracy_and_schema_alignment() -> None:
    # P1-2: assemble_from_dict consistently runs dynamic assembly even without enable_ding_que key
    assembler = RuleAssembler()
    rs = assembler.assemble_from_dict(
        {
            "rule_id": "sichuan_blood",
            "tile_set": "tiles_108_suits",
            "setup_phases": ["swap_three", "ding_que"],
            "action_rules": "sichuan_peng_gang_only",
            "win_validator": "sichuan_missing_suit_validator",
            "scoring": "sichuan_blood_scoring",
            "round_flow": "blood_battle_until_one_left",
            "options": {"enable_swap_three": False},
        }
    )
    assert [p.name for p in rs.setup_phases] == ["ding_que"]

    # P1-3: schema exposes fan values, initial_points, allow_dragon_seven_pairs, flower_pig_multiplier; no dead allow_chi
    all_keys = {f["key"] for g in get_sichuan_option_schema() for f in g["fields"]}
    assert "allow_chi" not in all_keys
    assert "initial_points" in all_keys
    assert "allow_dragon_seven_pairs" in all_keys
    assert "flower_pig_multiplier" in all_keys
    assert "fan_rules.qing_yi_se.fan" in all_keys

    # P1-5: gang_shang_hua_rule="as_dianpao" does NOT add zimo bonus
    scoring = SichuanBloodScoring(
        {"base_score": 1, "zimo_rule": "add_fan", "gang_shang_hua_rule": "as_dianpao"}
    )
    state = TableState(
        round_id="r_gsh_no_zimo",
        rule_id="sichuan_blood",
        seed=1,
        scores={0: 100, 1: 100, 2: 100, 3: 100},
        rule_state={"winners": [], "ding_que": {0: "B", 1: "B", 2: "B", 3: "B"}},
    )
    # Ping Hu (0 base fan) + 杠上开花 (1 fan) = 1 fan -> 2 pts (NOT 4 pts!)
    state.hands[3] = [
        "1W", "2W", "3W", "4W", "5W", "6W",
        "2T", "3T", "4T", "6T", "7T", "8T", "5W", "5W",
    ]
    res = scoring.score_win(
        state,
        winner_seat=3,
        win_tile="5W",
        win_kind="zimo",
        from_seat=None,
        extra_flags={
            "gang_shang_hua": True,
            "last_gang_type": "gang_ming",
            "last_gang_from_seat": 2,
        },
    )
    names = [i["name"] for i in res["items"]]
    assert "杠上开花" in names
    assert "自摸加番" not in names
    assert res["points"] == 2
    assert state.scores == {0: 100, 1: 100, 2: 98, 3: 102}

    # P1-6: 海底捞月 vs 海底炮 distinct naming
    haidi_z = scoring.evaluate_hand_fan(state.hands[3], [], {"zimo": True, "haidi_zimo": True})
    haidi_p = scoring.evaluate_hand_fan(state.hands[3], [], {"zimo": False, "haidi_pao": True})
    assert any(i["name"] == "海底捞月" for i in haidi_z["items"])
    assert any(i["name"] == "海底炮" for i in haidi_p["items"])

    # P1-7: explicit flower_pig_multiplier honored even when max_fan=0 (uncapped)
    s_pig = SichuanBloodScoring({"max_fan": 0, "flower_pig_multiplier": 32, "base_score": 1})
    st_pig = TableState(
        round_id="r_pig",
        rule_id="sichuan_blood",
        seed=1,
        scores={0: 100, 1: 100, 2: 100, 3: 100},
        rule_state={"winners": [2, 3], "ding_que": {0: "B", 1: "B"}},
    )
    st_pig.hands[0] = ["1W", "3W", "5W", "7W", "9W", "1T", "3T", "5T", "7T", "9T", "2W", "4T", "6W"]
    st_pig.hands[1] = ["1B", "3W", "5W", "7W", "9W", "1T", "3T", "5T", "7T", "9T", "2W", "4T", "6W"]
    info = s_pig.score_exhaustive_draw(st_pig, SichuanMissingSuitValidator(), ("1W",))
    assert any(t["reason"] == "cha_hua_zhu" and t["amount"] == 32 for t in info["transfers"])

    # P1-14: CheatVisionService exposes both front and back wall draw order
    st_wall = TableState(
        round_id="r_wall",
        rule_id="sichuan_blood",
        seed=1,
        wall=["1W", "2W", "3W", "8B", "9B"],
        rule_state={"next_draw_from_back": True},
    )
    vision = CheatVisionService(CheatPermissions(enabled=True, peek_wall_count=2))
    ov = vision.get_overlay(st_wall, human_seat=0)
    assert ov["next_wall_tiles"] == ["1W", "2W"]
    assert ov["back_wall_tiles"] == ["9B", "8B"]
    assert ov["next_draw_from_back"] is True


@pytest.mark.asyncio
async def test_p0_6_rob_gang_does_not_forge_discard_and_emits_rob_gang_event() -> None:
    """Verify rob_gang does NOT pollute discards[seat], emits rob_gang event, and preserves 108 tiles."""
    assembler = RuleAssembler()
    rs = assembler.assemble_by_id("sichuan_blood", overrides={"enable_swap_three": False})

    class _Wall:
        name = "fixed"
        candidate_tiles = rs.tile_set.candidate_tiles

        def __init__(self, wall: list[str]) -> None:
            self._wall = wall

        def build_wall(self, seed: int) -> list[str]:
            return list(self._wall)

    class _Ctrl(PlayerController):
        def __init__(self, seat: int, fn):
            super().__init__(SeatConfig(seat=seat, name=f"T-{seat}", kind=ControllerKind.SCRIPTED_AI))
            self._fn = fn

        async def decide(self, obs: PlayerObservation) -> DecisionResult:
            return DecisionResult(action=self._fn(obs))

    seat0 = ["2W", "2W", "9T", "8T", "1T", "1T", "3T", "3T", "5T", "5T", "7T", "7T", "4W", "5W"]
    seat1 = ["1W", "8W", "4T", "5T", "6T", "7T", "8T", "9T", "1T", "2T", "3T", "9W", "9W"]
    seat2 = ["1B", "2B", "3B", "4B", "5B", "6B", "7B", "8B", "9B", "1B", "2B", "3B", "4B"]
    seat3 = ["5B", "6B", "7B", "8B", "9B", "1B", "2B", "3B", "4B", "5B", "6B", "7B", "8B"]
    draws = ["8W", "2W", "3W", "7W", "6T", "2W"]
    full = [t for t in rs.tile_set.candidate_tiles for _ in range(4)]
    for t in seat0 + seat1 + seat2 + seat3 + draws:
        full.remove(t)
    rs.tile_set = _Wall(seat0 + seat1 + seat2 + seat3 + draws + full)

    def make_fn(seat: int, dq: str):
        def fn(obs: PlayerObservation) -> Action:
            legal = obs.legal_actions
            if legal[0].action_type == ActionType.DING_QUE:
                return next(a for a in legal if a.metadata.get("suit") == dq)
            for a in legal:
                if a.action_type == ActionType.HU:
                    return a
            if seat == 0:
                for a in legal:
                    if a.action_type in (ActionType.PENG, ActionType.GANG_BU):
                        return a
                for pref in ("9T", "8T"):
                    for a in legal:
                        if a.action_type == ActionType.DISCARD and a.tiles == (pref,):
                            return a
            if seat == 1:
                for a in legal:
                    if a.action_type == ActionType.DISCARD and a.tiles == ("8W",):
                        return a
            discards = [a for a in legal if a.action_type == ActionType.DISCARD]
            return discards[0] if discards else legal[0]

        return fn

    ctrls = {
        0: _Ctrl(0, make_fn(0, "B")),
        1: _Ctrl(1, make_fn(1, "B")),
        2: _Ctrl(2, make_fn(2, "W")),
        3: _Ctrl(3, make_fn(3, "T")),
    }
    engine = GameEngine(rule_set=rs, controllers=ctrls)
    settlement = await engine.run_round(seed=2, round_id="rob_gang_clean")

    assert engine.state is not None
    assert engine.state.total_tile_count() == 108
    assert sum(settlement.score_deltas.values()) == 0
    rob_events = [e for e in engine.events if e.event_type == "rob_gang"]
    assert len(rob_events) == 1
    assert rob_events[0].payload["tile"] == "2W"
    # Seat 0's discard river must NOT contain a forged "2W"
    assert "2W" not in engine.state.discards[0]


def test_p1_9_preset_merges_kind_and_chat_enabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    preset_file = tmp_path / "chat_preset.yaml"
    preset_file.write_text(
        """
preset_id: chat_preset
name: "Chat Preset"
kind: realtime_llm
chat_enabled: true
custom_utterances:
  - "预设合并成功！"
""",
        encoding="utf-8",
    )
    import majiang.api.session as sess_mod

    monkeypatch.setattr(sess_mod, "load_ai_presets", lambda: {"chat_preset": {
        "preset_id": "chat_preset",
        "name": "Chat Preset",
        "kind": "realtime_llm",
        "chat_enabled": True,
        "custom_utterances": ["预设合并成功！"],
    }})

    with TestClient(app) as client:
        res = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "delay_seconds": 0.0,
                "save_replay": False,
                "seats": [
                    # Omit kind and chat_enabled -> must inherit realtime_llm & chat_enabled=True from preset!
                    {"seat": 0, "name": "AI-1", "preset_id": "chat_preset"},
                    {"seat": 1, "name": "AI-2", "kind": "scripted_ai"},
                    {"seat": 2, "name": "AI-3", "kind": "scripted_ai"},
                    {"seat": 3, "name": "AI-4", "kind": "scripted_ai"},
                ],
            },
        )
        assert res.status_code == 200
        sid = res.json()["session_id"]
        sess = session_manager.get(sid)
        assert sess is not None
        assert sess.controllers[0].kind == ControllerKind.REALTIME_LLM
        assert sess.controllers[0].chat_enabled is True
        client.delete(f"/api/sessions/{sid}")
