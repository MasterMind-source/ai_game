"""Integration tests for Phase 4 FastAPI REST + WebSocket live spectate, pace control, and replay API."""

from fastapi.testclient import TestClient

from majiang.api.app import app


def test_meta_and_chat_gate_validation() -> None:
    client = TestClient(app)

    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}

    meta = client.get("/api/meta").json()
    assert meta["default_rule_id"] == "sichuan_blood"
    assert meta["rules"][0]["rule_id"] == "sichuan_blood"
    assert "greedy_shanten" in meta["strategies"]
    assert any(p["profile_id"] == "mock_demo" for p in meta["llm_profiles"])

    # Reject scripted_ai with chat_enabled=True
    bad_payload = {
        "rule_id": "sichuan_blood",
        "pace_mode": "slow",
        "delay_seconds": 0.1,
        "seats": [
            {
                "seat": 0,
                "name": "BadBot",
                "kind": "scripted_ai",
                "strategy_id": "greedy_shanten",
                "chat_enabled": True,
            },
            {"seat": 1, "name": "B1", "kind": "scripted_ai", "strategy_id": "random_valid"},
            {"seat": 2, "name": "B2", "kind": "scripted_ai", "strategy_id": "random_valid"},
            {"seat": 3, "name": "B3", "kind": "scripted_ai", "strategy_id": "random_valid"},
        ],
    }
    bad_res = client.post("/api/sessions", json=bad_payload)
    assert bad_res.status_code == 422


def test_websocket_slow_spectate_perspective_step_resume_and_replay() -> None:
    with TestClient(app) as client:
        create_res = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "pace_mode": "slow",
                "delay_seconds": 0.2,
                "start_paused": True,
                "seed": 321,
                "save_replay": True,
                "seats": [
                    {
                        "seat": 0,
                        "name": "LLM-Chat",
                        "kind": "realtime_llm",
                        "llm_profile": "mock_demo",
                        "chat_enabled": True,
                        "persona_id": "friendly_casual",
                    },
                    {"seat": 1, "name": "Greedy", "kind": "scripted_ai", "strategy_id": "greedy_shanten"},
                    {"seat": 2, "name": "Balanced", "kind": "scripted_ai", "strategy_id": "balanced_defensive"},
                    {"seat": 3, "name": "Random", "kind": "scripted_ai", "strategy_id": "random_valid"},
                ],
            },
        )
        assert create_res.status_code == 200
        session_id = create_res.json()["session_id"]

        replay_filename = None
        with client.websocket_connect(f"/ws/sessions/{session_id}?perspective=god") as ws:
            init_msg = ws.receive_json()
            assert init_msg["type"] == "init"
            assert init_msg["snapshot"]["pace"]["paused"] is True

            # Switch to Seat 0 fair perspective -> opponents must be masked as BACK
            ws.send_json({"type": "set_perspective", "perspective": "seat_0"})
            snap_msg = ws.receive_json()
            while snap_msg["type"] != "snapshot":
                snap_msg = ws.receive_json()
            st = snap_msg["snapshot"]["state"]
            if st is not None and not st["finished"]:
                assert all(t != "BACK" for t in st["hands"]["0"])
                assert all(t == "BACK" for t in st["hands"]["1"])

            # Step once, then speed up to 0.0s and resume until round completes
            ws.send_json({"type": "step"})
            ws.send_json({"type": "set_delay", "delay_seconds": 0.0})
            ws.send_json({"type": "resume"})

            finished_snapshot = None
            for _ in range(800):
                frame = ws.receive_json()
                snap = frame.get("snapshot")
                if snap and snap.get("status") == "finished" and snap.get("settlement"):
                    finished_snapshot = snap
                    break

            assert finished_snapshot is not None
            assert sum(finished_snapshot["settlement"]["score_deltas"].values()) == 0
            replay_filename = finished_snapshot["replay_filename"]

        assert replay_filename is not None
        # Verify replay is listed and loadable via REST
        replays_res = client.get("/api/replays")
        assert replays_res.status_code == 200
        assert any(r["filename"] == replay_filename for r in replays_res.json()["replays"])

        bundle_res = client.get(f"/api/replays/{replay_filename}")
        assert bundle_res.status_code == 200
        bundle = bundle_res.json()
        assert len(bundle["events"]) > 10
        assert len(bundle["settlements"]) == 1

        # Clean up test session
        del_res = client.delete(f"/api/sessions/{session_id}")
        assert del_res.status_code == 200


def test_batch_api_endpoint() -> None:
    client = TestClient(app)
    res = client.post(
        "/api/batch",
        json={
            "rule_id": "sichuan_blood",
            "seat_strategies": [
                "greedy_shanten",
                "balanced_defensive",
                "random_valid",
                "random_valid",
            ],
            "num_rounds": 8,
            "base_seed": 42,
            "rotate_seats": True,
            "export_report": False,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["report"]["num_rounds"] == 8
    assert sum(m["net_score"] for m in body["report"]["by_seat"].values()) == 0
