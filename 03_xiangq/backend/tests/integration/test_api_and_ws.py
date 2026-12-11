from __future__ import annotations

import time

from fastapi.testclient import TestClient

from xiangqi.api.app import create_app


def test_api_meta_validate_and_chat_gate() -> None:
    app = create_app()
    client = TestClient(app)

    res_h = client.get("/api/health")
    assert res_h.status_code == 200
    assert res_h.json()["status"] == "ok"

    res_m = client.get("/api/meta")
    assert res_m.status_code == 200
    meta = res_m.json()
    assert len(meta["rules"]) >= 3
    assert len(meta["strategies"]) >= 3
    assert len(meta["openings"]) == 20
    assert len(meta["tactics"]) == 10

    res_v = client.post(
        "/api/rules/validate",
        json={"rule_id": "standard_xiangqi", "rule_overrides": {"natural_limit_plies": 100}},
    )
    assert res_v.status_code == 200
    assert res_v.json()["valid"] is True

    # scripted_ai with chat_enabled=True must be rejected
    res_bad = client.post(
        "/api/sessions",
        json={
            "rule_id": "standard_xiangqi",
            "mode": "ai_vs_ai",
            "red": {"side": "RED", "name": "R", "kind": "scripted_ai", "strategy_id": "baseline_random", "chat_enabled": True},
            "black": {"side": "BLACK", "name": "B", "kind": "scripted_ai", "strategy_id": "baseline_random", "chat_enabled": False},
        },
    )
    assert res_bad.status_code == 422


def test_human_vs_ai_ws_move_advisor_undo_resign_and_replay() -> None:
    app = create_app()
    client = TestClient(app)

    create_res = client.post(
        "/api/sessions",
        json={
            "rule_id": "standard_xiangqi",
            "mode": "human_vs_ai",
            "red": {"side": "RED", "name": "master", "kind": "human", "chat_enabled": False},
            "black": {
                "side": "BLACK",
                "name": "Greedy",
                "kind": "scripted_ai",
                "strategy_id": "baseline_greedy",
                "chat_enabled": False,
                "move_time_budget_ms": 50,
            },
            "pace": {"mode": "fast", "delay_ms": 0, "paused": False},
            "seed": 123,
            "allow_cheats": True,
        },
    )
    assert create_res.status_code == 200
    session_id = create_res.json()["session_id"]

    with client.websocket_connect(f"/ws/sessions/{session_id}") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot"
        assert snap["payload"]["side_to_move"] == "RED"

        # Request local algorithmic advisor
        adv_res = client.post(f"/api/sessions/{session_id}/advisor", json={"engine": "local_algo", "depth": 2})
        assert adv_res.status_code == 200
        assert adv_res.json()["best_ucci"]

        # Submit human move h2e2 with idempotency key
        mv_res = client.post(
            f"/api/sessions/{session_id}/move",
            json={"ucci": "h2e2", "client_action_id": "act-1"},
        )
        assert mv_res.status_code == 200

        # Poll briefly until AI replies (ply >= 2)
        snap_after = client.get(f"/api/sessions/{session_id}").json()
        for _ in range(40):
            if snap_after["ply"] >= 2:
                break
            time.sleep(0.05)
            snap_after = client.get(f"/api/sessions/{session_id}").json()
        assert snap_after["ply"] >= 2
        assert snap_after["cheated"] is True  # advisor audited!

        # Undo 2 plies back to initial state
        undo_res = client.post(f"/api/sessions/{session_id}/undo", json={"steps": 2})
        assert undo_res.status_code == 200
        assert undo_res.json()["snapshot"]["ply"] == 0

        # Resign and verify replay persisted
        resign_res = client.post(f"/api/sessions/{session_id}/resign", json={"side": "RED"})
        assert resign_res.status_code == 200
        settlement = resign_res.json()["snapshot"]["settlement"]
        assert settlement["winner"] == "BLACK"
        assert settlement["reason_code"] == "RESIGNATION"
        replay_id = settlement["replay_id"]
        assert replay_id

    replay_res = client.get(f"/api/replays/{replay_id}")
    assert replay_res.status_code == 200
    assert replay_res.json()["header"]["replay_id"] == replay_id
    assert "炮二平五" in replay_res.json()["pgn"]

    client.delete(f"/api/sessions/{session_id}")
