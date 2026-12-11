import json

import pytest
from fastapi.testclient import TestClient

from sl2_arena.agents import registry as catalog
from sl2_arena.agents.config import AgentConfig
from sl2_arena.agents.registry import AlgorithmRegistry, create_agent, list_algorithms
from sl2_arena.native_hud import NativeHud, build_map_plan, describe_action
from sl2_arena.server.app import create_app
from sl2_arena.server.manager import ArenaService


class CapturingClient:
    run_id = "run"

    def hud_push(self, payload, run_id=None):
        self.payload = payload
        return {"received": True}


def test_registry_discovery_and_internal_heuristic_fallback(tmp_path):
    algorithms = {item.id: item for item in list_algorithms()}
    assert "heuristic" not in algorithms
    assert algorithms["llm"].kind == "llm"
    assert type(AgentConfig().build()).__name__ == "HeuristicAgent"
    registry = AlgorithmRegistry()
    assert AgentConfig(type="algorithm").resolve_spec(registry).id == next(
        item.id for item in registry.list_algorithms() if item.kind != "llm"
    )
    (tmp_path / "phase_a_example.py").write_text(
        "from ..heuristic import HeuristicAgent\n"
        'def factory(params):\n    agent = HeuristicAgent()\n    agent.weight = params["weight"]\n    return agent\n'
        'ALGORITHMS = {"sample": (factory, {'
        '"display_name": "测试策略", "family": "Search", "color": "#ffffff",'
        '"version": "1", "description": "test", "default_params": {"weight": 2}})}',
        encoding="utf-8",
    )
    registry = AlgorithmRegistry(tmp_path)
    assert registry.get_algorithm("sample").source_path == "bots/phase_a_example.py"
    assert registry.create_agent("sample").weight == 2
    assert registry.create_agent("sample", {"weight": 4}).weight == 4


def combat_observation(character="IRONCLAD"):
    hand = [
        {
            "id": f"STRIKE_{character}",
            "cardInstanceId": "strike",
            "type": "Attack",
            "renderedDesc": "造成9点伤害。",
        },
        {
            "id": f"DEFEND_{character}",
            "cardInstanceId": "defend",
            "type": "Skill",
            "renderedDesc": "获得8点格挡。",
        },
    ]
    return {
        "runId": "run",
        "decisionSeq": 7,
        "observationVersion": 3,
        "awaiting": "none",
        "combat": {"inCombat": True},
        "totalFloor": 1,
        "player": {
            "character": character,
            "hand": hand,
            "hp": 50,
            "maxHp": 80,
            "block": 0,
        },
        "enemies": [
            {
                "enemyInstanceId": "enemy#1",
                "name": "绿史莱姆",
                "dead": False,
                "hp": 40,
                "block": 0,
                "intents": [{"totalDamage": 8}],
            }
        ],
        "legalActions": [
            {
                "actionId": 0,
                "kind": "play_card",
                "handle": "play_strike",
                "params": {"cardInstanceId": "strike", "targetHandle": "enemy#1"},
            },
            {
                "actionId": 1,
                "kind": "play_card",
                "handle": "play_defend",
                "params": {"cardInstanceId": "defend"},
            },
            {"actionId": 2, "kind": "end_turn", "handle": "end_turn:1", "params": {}},
        ],
    }


@pytest.mark.parametrize(
    ("algorithm_id", "preferred"),
    [
        (item.id, None)
        for item in list_algorithms()
        if item.kind == "algorithm" and item.available
    ],
)
def test_algorithms_repeat_legal_decisions_across_run_ids(algorithm_id, preferred):
    first = create_agent(algorithm_id)
    observation = combat_observation(getattr(first, "character", "IRONCLAD"))
    second = create_agent(algorithm_id)
    first.configure_run("FLOWTEST")
    second.configure_run("FLOWTEST")
    decision = first.decide(observation)
    assert decision == second.decide(
        observation | {"runId": "other", "observationVersion": 51}
    )
    assert decision.resolve(observation)["action"] in observation["legalActions"]
    assert decision.top_candidates[0]["action_id"] == decision.action_id
    assert len(decision.top_candidates) == 3
    if preferred is not None:
        assert decision.action_id == preferred
    assert isinstance(decision.summary, str)

    selection = observation | {
        "legalActions": [],
        "selectionScope": {
            "selectionId": "sel",
            "min": 0,
            "max": 2,
            "allowEmpty": False,
            "cancelable": True,
            "candidates": [{"index": 0}, {"index": 1}],
        },
    }
    decision = first.decide(selection)
    assert decision == second.decide(selection)
    assert decision.resolve(selection)["selection"]["selectionId"] == "sel"


def test_algorithms_endpoint_is_read_only(tmp_path):
    with TestClient(create_app(ArenaService(trace_dir=tmp_path))) as client:
        response = client.get("/api/algorithms")
        assert response.status_code == 200
        assert response.json() == [vars(spec) for spec in list_algorithms()]
        assert client.post("/api/algorithms", json={}).status_code == 405
        assert (
            client.post(
                "/api/runs",
                json={
                    "mode": "headless",
                    "agent_config": {"algorithm_id": "unknown"},
                },
            ).status_code
            == 422
        )


def test_server_rejects_spirenet_character_mismatch(tmp_path, monkeypatch):
    from sl2_arena.agents.spirenet import SpireNetAgent
    from sl2_arena.rpc.config import RunConfig

    service = ArenaService(trace_dir=tmp_path)
    monkeypatch.setattr(
        service,
        "_agent_and_config",
        lambda request, registry: (
            SpireNetAgent("SILENT"),
            RunConfig(character="IRONCLAD"),
        ),
    )
    with TestClient(create_app(service)) as client:
        response = client.post("/api/runs", json={"mode": "headless"})
    assert response.status_code == 422
    assert "角色不匹配" in response.json()["detail"]


def test_native_hud_translates_decisions():
    client = CapturingClient()
    hud = NativeHud(client, {"isLlm": False}, None)
    observation = combat_observation()
    algorithm_id = next(
        item.id for item in list_algorithms() if item.kind == "algorithm"
    )
    decision = create_agent(algorithm_id).decide(observation)
    call = {
        "decision_seq": 8,
        "action_seq": 6,
        "latency_ms": 4,
        "status": "ok",
        "action": {"handle": "play_strike"},
        "tokens": {"total_tokens": 31},
        "decision_summary": decision.decision_summary,
        "top_candidates": [
            {
                "handle": observation["legalActions"][candidate["action_id"]]["handle"],
                "score": candidate["score"],
            }
            for candidate in decision.top_candidates
        ],
    }
    hud.record_decision(call, observation, thinking="")
    hud.push(observation, paused=False, speed=1, force=True)
    assert client.payload["callLogs"] == [
        {
            "actionSeq": 6,
            "action": "打出【打击】→ 绿史莱姆",
            "latencyMs": 4,
            "isLlm": False,
            "status": "完成",
        }
    ]
    assert client.payload["summary"]["steps"] == 6
    assert client.payload["summary"]["topCandidates"]
    assert describe_action({"handle": "end_turn:1"}, observation) == "结束回合"
    for kind, params, label in [
        ("card_take", {"id": "DARK_EMBRACE"}, "选牌【黑暗之拥】"),
        ("reward_take", {"relic": "BURNING_BLOOD"}, "领取【燃烧之血】"),
        ("map_go", {"type": "Monster"}, "前进 第2层·战斗"),
    ]:
        assert (
            describe_action(
                {"handle": "a"},
                observation
                | {
                    "legalActions": [{"handle": "a", "kind": kind, "params": params}],
                },
            )
            == label
        )

    hud = NativeHud(client, {"isLlm": True}, None)
    hud.record_decision(call, observation, thinking="考虑当前血量")
    hud.push(observation, paused=False, speed=1, force=True)
    assert client.payload["callLogs"][0]["tokens"] == 31
    assert client.payload["thinking"] == "考虑当前血量"


def test_build_overview_groups_full_deck_and_highlights_new_relics():
    client = CapturingClient()
    hud = NativeHud(client, {}, None)
    hud.record_diff({"added_relics": ["BURNING_BLOOD"], "removed_relics": []})
    observation = {
        "runId": "run",
        "totalFloor": 2,
        "roomType": "Monster",
        "player": {
            "hp": 53,
            "gold": 44,
            "maxPotionCount": 3,
            "relics": [
                {
                    "id": "BURNING_BLOOD",
                    "renderedDesc": "恢复生命。",
                    "counter": 2,
                    "showCounter": True,
                }
            ],
            "potions": [
                {
                    "id": "FIRE_POTION",
                    "renderedDesc": "造成伤害。",
                    "usage": "CombatOnly",
                },
                {"id": None},
                {"id": None},
            ],
            "masterDeck": [
                {
                    "id": "STRIKE_IRONCLAD",
                    "type": "Attack",
                    "upgrade": 0,
                    "energyCost": 1,
                    "rarity": "Basic",
                    "renderedDesc": "造成6点伤害。",
                },
                {
                    "id": "STRIKE_IRONCLAD",
                    "type": "Attack",
                    "upgrade": 0,
                    "energyCost": 1,
                    "rarity": "Basic",
                    "renderedDesc": "造成6点伤害。",
                },
                {
                    "id": "STRIKE_IRONCLAD",
                    "type": "Attack",
                    "upgrade": 1,
                    "costsX": True,
                    "rarity": "Basic",
                    "renderedDesc": "造成9点伤害。",
                },
                {"id": "DARK_EMBRACE", "type": "Power", "upgrade": 0},
            ]
            + [
                {"name": f"测试牌{i}", "id": f"card{i}", "type": "Skill", "upgrade": 0}
                for i in range(25)
            ],
        },
    }
    hud.push(observation, paused=False, speed=1, force=True)
    build = client.payload["build"]
    assert build["deckCount"] == 29
    assert (build["attack"], build["skill"], build["power"], build["status_curse"]) == (
        3,
        25,
        1,
        0,
    )
    assert build["upgradedCount"] == 1
    assert build["relics"] == ["燃烧之血"]
    assert build["newRelicIndices"] == [0]
    assert build["potions"] == ["火焰药水"]
    assert build["relicDetails"] == [
        {
            "name": "燃烧之血",
            "desc": "恢复生命。",
            "counter": 2,
            "showCounter": True,
            "isNew": True,
        }
    ]
    assert build["potionDetails"] == [
        {"name": "火焰药水", "desc": "造成伤害。", "usage": "CombatOnly"}
    ]
    assert (build["potionCount"], build["potionSlots"], build["gold"]) == (1, 3, 44)
    assert build["deck"][:2] == [
        {
            "name": "打击",
            "type": "attack",
            "upgraded": False,
            "count": 2,
            "desc": "造成6点伤害。",
            "cost": 1,
            "rarity": "Basic",
        },
        {
            "name": "打击",
            "type": "attack",
            "upgraded": True,
            "count": 1,
            "desc": "造成9点伤害。",
            "cost": "X",
            "rarity": "Basic",
        },
    ]
    observation["player"]["masterDeck"][0]["renderedDesc"] = "详细描述" * 30000
    observation["player"]["potions"][0]["renderedDesc"] = "详细描述" * 30000
    observation["player"]["relics"][0]["renderedDesc"] = "详细描述" * 30000
    hud.push(observation, paused=False, speed=1, force=True)
    assert client.payload["build"]["detailsTruncated"]
    assert len(client.payload["build"]["deck"]) == len(build["deck"])
    assert sum(item["count"] for item in build["deck"]) == 29
    assert (
        len(json.dumps(client.payload, ensure_ascii=False).encode("utf-8")) < 63 * 1024
    )


def test_map_plan_has_scored_candidates_and_connected_preferred_route():
    observation = {
        "awaiting": "map",
        "map": {
            "actIndex": 1,
            "currentCoord": [0, 0],
            "nodes": [
                {"col": 0, "row": 0, "type": "Start", "children": [[1, 1], [2, 1]]},
                {"col": 1, "row": 1, "type": "RestSite", "children": [[1, 2]]},
                {"col": 2, "row": 1, "type": "Monster", "children": [[2, 2]]},
                {"col": 1, "row": 2, "type": "Shop", "children": [[3, 3]]},
                {"col": 2, "row": 2, "type": "Elite", "children": [[3, 3]]},
                {"col": 3, "row": 3, "type": "Boss", "children": []},
            ],
        },
        "legalActions": [
            {
                "kind": "map_go",
                "handle": "rest",
                "params": {"col": 1, "row": 1, "type": "RestSite"},
            },
            {
                "kind": "map_go",
                "handle": "elite",
                "params": {"col": 2, "row": 1, "type": "Monster"},
            },
        ],
    }
    plan = build_map_plan(
        observation,
        {"handle": "rest"},
        [{"handle": "rest", "score": 12.5}, {"handle": "elite", "score": 9}],
    )
    assert plan["actIndex"] == 1
    assert plan["chosen"] == {"col": 1, "row": 1, "type": "RestSite", "score": 12.5}
    assert plan["candidates"][1]["score"] == 9
    assert plan["path"] == [[0, 0], [1, 1], [1, 2], [3, 3]]


def test_same_seed_board_includes_current_algorithm_and_delta(tmp_path):
    service = ArenaService(trace_dir=tmp_path / "traces")
    service._records["old"] = {
        "run_id": "old",
        "seed": "BOARD",
        "mode": "headless",
        "agent": "internal-fallback",
        "status": "stopped",
        "terminal": {"totalFloor": 3, "bossesDefeated": 0, "hpBeforeKill": 18},
    }
    source = {
        "run_id": "tournament-source",
        "tournament_id": "cup",
        "name": "速攻选手",
        "algorithm_id": "ironclad_a0_deepseek_flash",
        "status": "stopped",
        "terminal": {"totalFloor": 5},
    }
    service.tournaments._records["cup"] = {
        "tournament_id": "cup",
        "seed": "BOARD",
        "standings": [
            source,
            {
                "run_id": "other",
                "name": "铁壁对手",
                "algorithm_id": "ironclad_a0_deepseek_flash",
                "status": "stopped",
                "terminal": {"totalFloor": 2, "bossesDefeated": 0},
            },
        ],
    }
    try:

        def board(floor, bosses):
            return service._leaderboard(
                "BOARD",
                "current",
                {
                    "totalFloor": floor,
                    "bossesDefeated": bosses,
                    "player": {"hp": 42},
                },
                7,
                source,
            )

        starting = board(1, 0)
        assert [row["agent"] for row in starting] == [
            "internal-fallback",
            "铁壁对手",
            "速攻选手",
        ]
        assert starting[0]["deltaFloor"] == 2
        advanced = board(4, 1)
        current = advanced[0]
        assert current["isCurrent"] is True
        assert current["algorithmName"] == "铁甲A0 · DeepSeek-Flash"
        assert (
            current["color"],
            current["status"],
            current["bosses"],
            current["hp"],
        ) == ("#38bdf8", "running", 1, 42)
        assert current["deltaFloor"] == 0
        assert advanced[1]["statusLabel"] == "-1 层"
    finally:
        service.shutdown()


def test_refresh_isolates_running_agents_and_rolls_back_failed_factory(
    tmp_path, monkeypatch
):
    plugin = tmp_path / "plugin.py"

    def write(value, factory="lambda params: Sample()"):
        plugin.write_text(
            f"""from ..base import Agent, AgentDecision
VALUE = {value}
class Sample(Agent):
    def _decide(self, observation):
        return AgentDecision(action_id=VALUE)
ALGORITHMS = {{"sample": ({factory}, {{
    "display_name": "Sample", "family": "Test", "color": "#000000",
    "version": "1", "description": "Snapshot test", "default_params": {{"weight": 2}},
}})}}
""",
            encoding="utf-8",
        )

    write(1)
    original = AlgorithmRegistry(tmp_path)
    monkeypatch.setattr(catalog, "BOT_DIR", tmp_path)
    monkeypatch.setattr(catalog, "_current_registry", original)
    config = AgentConfig(type="algorithm", algorithm_id="sample")
    running = config.build(original)
    with pytest.raises(ValueError, match="Unknown parameters"):
        original.create_agent("sample", {"typo": 1})
    with pytest.raises(ValueError, match="Invalid type"):
        original.create_agent("sample", {"weight": True})
    write(9, "lambda params: object()")
    with pytest.raises(ValueError, match="did not return an Agent"):
        catalog.refresh_algorithms()
    assert catalog.registry_snapshot() is original
    assert running.decide({}).action_id == 1

    write(2)
    catalog.refresh_algorithms()
    fresh = catalog.registry_snapshot()
    assert (
        fresh.get_algorithm("sample").implementation_sha256
        != original.get_algorithm("sample").implementation_sha256
    )
    assert (
        running.decide({}).action_id == config.build(original).decide({}).action_id == 1
    )
    assert config.build(fresh).decide({}).action_id == 2


def test_native_hud_keeps_core_frame_with_long_deck_and_settles_calls():
    client = CapturingClient()
    hud = NativeHud(
        client, {"isLlm": False}, lambda _obs, _steps: [{"isCurrent": True}]
    )
    observation = {
        "runId": client.run_id,
        "totalFloor": 57,
        "player": {
            "hp": 42,
            "maxHp": 80,
            "gold": 99,
            "masterDeck": [
                {"id": str(index), "name": f"{index} " + "长" * 180, "type": "Attack"}
                for index in range(260)
            ],
        },
    }
    hud.record_call(
        {"action_seq": 6, "decision_seq": 6, "status": "submitted"}, observation
    )
    hud.push(observation, paused=True, speed=1.5, force=True)
    assert client.payload["callLogs"][0]["status"] == "已提交"
    for status, label in (
        ("selection_opened", "待选"),
        ("canceled", "取消"),
        ("failed", "失败"),
        ("committed", "完成"),
    ):
        hud.settle_call(6, status)
        hud.push(
            {**observation, "player": None, "terminal": {"hpBeforeKill": 42}},
            paused=True,
            speed=1.5,
            force=True,
        )
        frame = client.payload
        assert frame["callLogs"][0]["status"] == label
        assert frame["summary"]["steps"] == 6
        assert frame["summary"]["hp"] == 42
        assert frame["runMeta"]["paused"] and frame["runMeta"]["speed"] == 1.5
        assert frame["leaderboard"][0]["isCurrent"]
        assert frame["build"]["deckCount"] == 260
        assert frame["build"]["detailsTruncated"]
        assert 0 < len(frame["build"]["deck"]) < 260
        assert len(json.dumps(frame, ensure_ascii=False).encode()) <= 63 * 1024

    assert (
        describe_action(
            {"handle": "alt"},
            {
                "legalActions": [
                    {
                        "handle": "alt",
                        "kind": "card_alternative",
                        "params": {"id": "REROLL", "title": "重新抽取"},
                    }
                ]
            },
        )
        == "奖励选项·重新抽取"
    )


def test_same_seed_board_pairs_character_and_ascension(tmp_path):
    arena = ArenaService(trace_dir=tmp_path, native_desktop=True)
    base = {
        "seed": "MATCH",
        "character": "IRONCLAD",
        "ascension": 3,
        "status": "stopped",
        "terminal": {"totalFloor": 7},
    }
    for run_id, changes in {
        "current": {"status": "running"},
        "paired": {},
        "different-character": {"character": "SILENT"},
        "different-ascension": {"ascension": 4},
        "timeout": {"status": "timeout", "floor": 100},
        "replay": {"mode": "replay"},
    }.items():
        arena._records[run_id] = {**base, **changes, "run_id": run_id, "name": run_id}
    try:
        board = arena._leaderboard("MATCH", "current", {"totalFloor": 3})
        assert [entry["agent"] for entry in board] == ["paired", "current"]
    finally:
        arena.shutdown()


def test_algorithm_categories_cover_catalog():
    registry = AlgorithmRegistry()
    groups = {}
    for spec in registry.list_algorithms():
        groups.setdefault(spec.category, []).append(spec)
    assert {key: len(group) for key, group in groups.items()} == {
        "llm_bot": 60,
        "spirenet": 6,
        "llm": 1,
    }
    assert {spec.model_family for spec in groups["llm_bot"]} == {
        "OpenAI",
        "Claude",
        "Gemini",
        "DeepSeek",
        "GLM",
        "Kimi",
    }
    for spec in groups["llm_bot"]:
        assert spec.character == spec.id.split("_")[0].upper()
        assert spec.vendor == spec.model_family
    for spec in groups["spirenet"]:
        assert spec.character == spec.id.split("_")[1].upper()
    assert groups["llm"][0].character is None
