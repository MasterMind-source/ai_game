"""Phase 5 unit & integration tests: Human + 3 AI gameplay, CheatVision, Omniscient Advisor, and fair isolation."""

import pytest
from fastapi.testclient import TestClient

from majiang.api.app import app, session_manager
from majiang.cheat.advisor import DecisionAdvisor
from majiang.core.state import TableState
from majiang.core.types import Action, ActionType


@pytest.mark.asyncio
async def test_advisor_omniscient_detects_exact_deal_in() -> None:
    advisor = DecisionAdvisor()
    state = TableState(
        round_id="adv_test",
        rule_id="sichuan_blood",
        seed=1,
        wall=["3W", "6W", "2T", "8T"],
        rule_state={"ding_que": {0: "B", 1: "B", 2: "W", 3: "T"}, "winners": []},
    )
    # Human Seat 0 can discard 5W or 9W
    state.hands[0] = [
        "1W", "2W", "3W", "4T", "5T", "6T",
        "7T", "8T", "9T", "2W", "2W", "5W", "9W", "9W",
    ]
    # Opponent Seat 1 is tenpai waiting on 5W!
    state.hands[1] = [
        "3W", "4W",
        "1T", "2T", "3T",
        "4T", "5T", "6T",
        "7T", "8T", "9T",
        "8W", "8W",
    ]
    state.hands[2] = ["1T"] * 13
    state.hands[3] = ["1B"] * 13

    legal = [
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("5W",)),
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("9W",)),
    ]

    # Fair advisor does not peek opponent hands -> empty danger_map
    fair_res = await advisor.advise(state, 0, legal, omniscient=False)
    assert fair_res["available"] is True
    assert fair_res["danger_map"] == {}

    # Omniscient advisor detects exact deal-in on 5W -> Seat 1, recommends 9W instead
    omni_res = await advisor.advise(state, 0, legal, omniscient=True)
    assert omni_res["danger_map"] == {"5W": [1]}
    assert legal[omni_res["recommended_action_index"]].tiles == ("9W",)


def test_human_vs_3ai_full_round_with_cheats_and_advisor() -> None:
    with TestClient(app) as client:
        create_res = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "pace_mode": "slow",
                "delay_seconds": 0.0,
                "start_paused": False,
                "allow_cheats": True,
                "seed": 2026,
                "save_replay": True,
                "seats": [
                    {"seat": 0, "name": "LocalHuman", "kind": "human"},
                    {
                        "seat": 1,
                        "name": "ChatLLM",
                        "kind": "realtime_llm",
                        "llm_profile": "mock_demo",
                        "chat_enabled": True,
                        "persona_id": "trash_talker",
                    },
                    {"seat": 2, "name": "Greedy", "kind": "scripted_ai", "strategy_id": "greedy_shanten"},
                    {"seat": 3, "name": "Balanced", "kind": "scripted_ai", "strategy_id": "balanced_defensive"},
                ],
            },
        )
        assert create_res.status_code == 200
        session_id = create_res.json()["session_id"]

        replay_filename = None
        verified_cheat_overlay = False
        human_actions_submitted = 0

        with client.websocket_connect(f"/ws/sessions/{session_id}") as ws:
            init_msg = ws.receive_json()
            assert init_msg["type"] == "init"
            assert init_msg["snapshot"]["perspective"] == "seat_0"
            assert init_msg["snapshot"]["human_seat"] == 0

            # Enable cheats: peek Seat 1 & 2 (not Seat 3), peek next 5 wall tiles, enable omniscient advisor
            ws.send_json(
                {
                    "type": "set_cheats",
                    "permissions": {
                        "enabled": True,
                        "peek_opponent_hands": True,
                        "peek_seats": [1, 2],
                        "peek_wall_count": 5,
                        "decision_advisor": True,
                        "advisor_omniscient": True,
                    },
                }
            )

            finished_snap = None
            for _ in range(1200):
                frame = ws.receive_json()
                snap = frame.get("snapshot")
                if not snap:
                    continue

                if snap.get("status") == "finished" and snap.get("settlement"):
                    finished_snap = snap
                    break

                # Verify cheat overlay accurately reflects backend state without leaking Seat 3
                overlay = snap.get("cheat_overlay")
                if (
                    not verified_cheat_overlay
                    and overlay
                    and overlay.get("enabled")
                    and "1" in overlay.get("opponent_hands", {})
                    and snap.get("state")
                ):
                    sess = session_manager.get(session_id)
                    assert sess is not None and sess.engine.state is not None
                    assert overlay["opponent_hands"]["1"] == sess.engine.state.hands[1]
                    assert overlay["opponent_hands"]["2"] == sess.engine.state.hands[2]
                    assert "3" not in overlay["opponent_hands"]
                    assert len(overlay["next_wall_tiles"]) == min(5, len(sess.engine.state.wall))
                    assert overlay["next_wall_tiles"] == sess.engine.state.wall[: len(overlay["next_wall_tiles"])]
                    # Fair hands view for seat_0 must still mask Seat 1..3 as BACK
                    assert all(t == "BACK" for t in snap["state"]["hands"]["1"])
                    verified_cheat_overlay = True

                # Whenever engine waits for Human Seat 0, follow advisor's recommended index
                pending = snap.get("pending_human_action")
                if pending and pending.get("legal_actions"):
                    adv = snap.get("advisor")
                    idx = (
                        adv["recommended_action_index"]
                        if adv and adv.get("available")
                        else 0
                    )
                    ws.send_json({"type": "human_action", "action_index": idx})
                    human_actions_submitted += 1

            assert verified_cheat_overlay is True
            assert human_actions_submitted >= 3  # swap_three + ding_que + at least 1 play action
            assert finished_snap is not None
            assert finished_snap["cheat_used"] is True
            assert finished_snap["settlement"]["cheated"] is True
            assert sum(finished_snap["settlement"]["score_deltas"].values()) == 0
            replay_filename = finished_snap["replay_filename"]

        assert replay_filename is not None
        bundle = client.get(f"/api/replays/{replay_filename}").json()
        assert any(e["event_type"] == "cheat_used" for e in bundle["events"])
        assert bundle["settlements"][0]["cheated"] is True

        client.delete(f"/api/sessions/{session_id}")


def test_human_fair_mode_blocks_cheats_and_god_view() -> None:
    with TestClient(app) as client:
        create_res = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "pace_mode": "slow",
                "delay_seconds": 0.0,
                "allow_cheats": False,
                "seed": 99,
                "save_replay": False,
                "seats": [
                    {"seat": 0, "name": "FairHuman", "kind": "human"},
                    {"seat": 1, "name": "B1", "kind": "scripted_ai", "strategy_id": "random_valid"},
                    {"seat": 2, "name": "B2", "kind": "scripted_ai", "strategy_id": "random_valid"},
                    {"seat": 3, "name": "B3", "kind": "scripted_ai", "strategy_id": "random_valid"},
                ],
            },
        )
        assert create_res.status_code == 200
        sid = create_res.json()["session_id"]

        # Cheat endpoints must be rejected
        assert client.post(f"/api/sessions/{sid}/cheats", json={"enabled": True}).status_code == 400
        assert client.get(f"/api/sessions/{sid}/advice").status_code == 403

        # Attempting to switch WS perspective to 'god' must remain locked to seat_0
        with client.websocket_connect(f"/ws/sessions/{sid}") as ws:
            ws.receive_json()
            ws.send_json({"type": "set_perspective", "perspective": "god"})
            msg = ws.receive_json()
            while msg["type"] != "snapshot":
                msg = ws.receive_json()
            assert msg["snapshot"]["perspective"] == "seat_0"
            assert msg["snapshot"]["cheat_overlay"] is None

        client.delete(f"/api/sessions/{sid}")
