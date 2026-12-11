"""Stage 1 HUD payload boundaries and preview lifetime."""

import json
from dataclasses import dataclass, field

import pytest

from sl2_arena.agents.base import AgentDecision
from sl2_arena.native_hud import NativeHud
from sl2_arena.rpc.client import Protocol04Client
from sl2_arena.rpc.launcher import Ready


class CapturingClient(Protocol04Client):
    def __init__(self):
        self.ready = Ready(1, 1, "test-launch", "0.4")
        self.run_id = "test-run"
        self.requests = []

    def _exchange(self, request, timeout):
        self.requests.append(request)
        return {"ok": True, "received": True}

    @property
    def payload(self):
        return json.loads(self.requests[-1])["payload"]


@dataclass(frozen=True)
class EvaluatedDecision(AgentDecision):
    metadata: dict = field(default_factory=dict)


@pytest.fixture
def observation():
    return {
        "runId": "test-run",
        "decisionSeq": 4,
        "observationVersion": 5,
        "ownershipEpoch": 2,
        "hostPhase": "in_run",
        "decisionReady": True,
        "combat": {"inCombat": True},
        "player": {"hp": 22, "maxHp": 60, "masterDeck": []},
        "legalActions": [
            {
                "kind": "play_card",
                "handle": "play_card:card#1->enemy#2",
                "params": {
                    "cardInstanceId": "card#1",
                    "targetHandle": "enemy#2",
                    "handIndex": 0,
                    "renderedDesc": "与定位无关" * 20_000,
                },
            }
        ],
    }


def test_action_preview_evaluation_and_full_rpc_size(observation):
    client = CapturingClient()
    hud = NativeHud(client, {}, None)
    observation["player"]["masterDeck"] = [
        {
            "name": f"{i} " + "牌" * 100,
            "renderedDesc": "能力" * 1_000,
            "type": "Attack",
        }
        for i in range(240)
    ]
    chosen = {"handle": observation["legalActions"][0]["handle"]}
    decision = EvaluatedDecision(
        thinking="战斗预测",
        metadata={
            "thinking_source": "spirenet",
            "win_prob": 0.75,
            "value": 0.4,
            "post_combat_hp_ratio": 0.57,
        },
    )
    hud.preview(observation, decision, chosen, [])
    hud.push(observation, paused=False, speed=1, pacing="brisk", force=True)
    frame = client.payload
    assert len(json.dumps(frame, ensure_ascii=False).encode()) < 63 * 1024
    assert len(client.requests[-1]) <= 64 * 1024
    assert frame["build"]["deckCount"] == 240 and frame["build"]["detailsTruncated"]
    assert frame["runMeta"]["pacing"] == "brisk"
    assert frame["thinking"] == "战斗预测"
    assert frame["previewWindow"] == {
        "decisionSeq": 4,
        "observationVersion": 5,
        "ownershipEpoch": 2,
    }
    assert frame["actionPreview"] == {
        **chosen,
        "kind": "play_card",
        "params": {"cardInstanceId": "card#1", "targetHandle": "enemy#2"},
    }
    assert frame["evaluation"] == {
        "winProb": 0.75,
        "value": 0.4,
        "postCombatHpRatio": 0.57,
        "postCombatHp": 34,
    }
    hud.record_decision(
        {
            "decision_seq": 4,
            "action_seq": 1,
            "status": "submitted",
            "action": chosen,
            "decision_summary": "",
            "top_candidates": [],
        },
        observation,
        thinking=decision.thinking,
        thinking_source="spirenet",
    )
    hud.push(observation, paused=False, speed=1, force=True)
    assert client.payload["thinking"] == decision.thinking
    assert client.payload["plannedAction"] is None
    assert not {"actionPreview", "evaluation", "previewWindow"} & client.payload.keys()


@pytest.mark.parametrize(
    "change",
    [
        {"runId": "next-run"},
        {"decisionSeq": 7},
        {"observationVersion": 6},
        {"ownershipEpoch": 3},
        {"controlMode": "human_takeover"},
        {"decisionReady": False},
        {"terminal": {"outcome": "defeat"}},
    ],
)
def test_action_preview_is_omitted_after_window_changes(observation, change):
    client = CapturingClient()
    hud = NativeHud(client, {}, None)
    hud.preview(
        observation,
        EvaluatedDecision(metadata={"win_prob": 0.3}),
        {"handle": observation["legalActions"][0]["handle"]},
        [],
    )
    hud.push(observation, paused=True, speed=1, force=True)
    assert "actionPreview" in client.payload
    assert "evaluation" in client.payload

    hud.push(observation | change, paused=True, speed=1, force=True)
    assert not {"actionPreview", "evaluation", "previewWindow"} & client.payload.keys()


@pytest.mark.parametrize("count", [None, 0, 16, 17])
def test_selection_preview_limit_and_combat_exit(observation, count):
    client = CapturingClient()
    hud = NativeHud(client, {}, None)
    observation["selectionScope"] = {"selectionId": "sel-3"}
    chosen = {"mode": "cancel"} if count is None else {"indices": list(range(count))}
    hud.preview(
        observation,
        EvaluatedDecision(
            metadata={
                "win_prob": float("nan"),
                "value": float("inf"),
                "post_combat_hp_ratio": 0.5,
            }
        ),
        chosen,
        [],
    )
    hud.push(observation, paused=True, speed=1, force=True)
    assert client.payload["evaluation"] == {
        "postCombatHpRatio": 0.5,
        "postCombatHp": 30,
    }
    if count == 17:
        assert "actionPreview" not in client.payload
    else:
        assert client.payload["actionPreview"] == {
            "kind": "select",
            "selectionId": "sel-3",
            "mode": "cancel" if count is None else "take",
            **chosen,
        }
    hud.push(
        observation | {"combat": {"inCombat": False}},
        paused=True,
        speed=1,
        force=True,
    )
    assert "evaluation" not in client.payload
