import json
import stat
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import Mock

import pytest

from sl2_arena.agents.base import AgentDecision, public_view
from sl2_arena.agents.config import AgentConfig
from sl2_arena.agents.registry import registry_snapshot
from sl2_arena.agents.heuristic import HeuristicAgent
from sl2_arena.agents.llm import LLMAgent, LLMResponse, LLMTimeout, serialize_prompt
from sl2_arena.agents.replay import DriftError, ReplayAgent
from sl2_arena.agents.spirenet import SpireDecision, SpireNetAgent
from sl2_arena.l10n import Localization, render_template
from sl2_arena.rpc.client import ProtocolError
from sl2_arena.rpc.config import PlatformProfile, RunConfig
from sl2_arena.rpc.sandbox import SandboxDirManager
from sl2_arena.runner import RunCallbacks, RunOrchestrator
from sl2_arena.trace import SCHEMA_VERSION, TERMINAL_FIELDS, TraceRecorder, read_trace


@pytest.mark.parametrize(
    "platform,binary", [("linux", "ninefold"), ("win32", "ninefold.exe")]
)
def test_sandbox_environment_and_paths(tmp_path, platform, binary):
    profile = PlatformProfile(root=tmp_path, platform=platform)
    profile.template.mkdir(parents=True)
    original = profile.template / "设置.save"
    original.write_text("基准", encoding="utf-8")
    original.chmod(stat.S_IRUSR)
    assert profile.binary == tmp_path / "ninefold" / "dist" / "ninefold" / binary
    args = profile.args(headless=True, launch_mode="bootstrap")
    assert args[1:] == [
        "--force-steam",
        "off",
        "--main-pack",
        str(profile.binary.with_name("ninefold.npk")),
        "--headless",
        "--bootstrap",
    ]
    assert RunConfig().start_fields()["startRoomMode"] == "unassigned"
    assert "--bootstrap" not in profile.args(headless=False, launch_mode="rpc")
    try:
        with (
            SandboxDirManager(profile, parent=tmp_path) as first,
            SandboxDirManager(profile, parent=tmp_path) as second,
        ):
            assert first.path != second.path
            env = first.environment(
                {"NINEFOLD_AUTOSTART": "1", "Ninefold_Port": "8770", "OTHER": "keep"}
            )
            paths = (
                {"APPDATA": first.data_dir, "LOCALAPPDATA": first.cache_dir}
                if platform == "win32"
                else {
                    "XDG_DATA_HOME": first.data_dir,
                    "XDG_CACHE_HOME": first.cache_dir,
                    "XDG_CONFIG_HOME": first.config_dir,
                }
            )
            assert env == {
                "OTHER": "keep",
                **{key: str(value) for key, value in paths.items()},
            }
            (first.data_dir / original.name).write_text("修改", encoding="utf-8")
            assert (second.data_dir / original.name).read_text(
                encoding="utf-8"
            ) == "基准"
        assert not first.path.exists() and not second.path.exists()
        assert original.read_text(encoding="utf-8") == "基准"
        assert original.stat().st_mode & stat.S_IWUSR == 0
    finally:
        original.chmod(stat.S_IRUSR | stat.S_IWUSR)


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_arena_scene_is_explicit_and_gui_only(tmp_path, platform):
    profile = PlatformProfile(root=tmp_path, platform=platform, arena_embed=True)
    legacy = PlatformProfile(root=tmp_path, platform=platform)
    headless = {"headless": True, "launch_mode": "bootstrap"}
    gui = {"headless": False, "launch_mode": "rpc"}

    assert profile.args(**headless) == legacy.args(**headless)
    with pytest.raises(FileNotFoundError, match="Missing Arena shell"):
        profile.args(**gui)
    profile.arena_scene.parent.mkdir(parents=True)
    profile.arena_scene.touch()
    assert profile.args(**gui) == legacy.args(**gui) + [
        "--scene",
        str(profile.arena_scene),
        "--resolution",
        "1920x1080",
        "--max-fps",
        "60",
        "--fullscreen",
    ]
    windowed = PlatformProfile(
        root=tmp_path, platform=platform, arena_embed=True, fullscreen_embed=False
    )
    assert windowed.args(**gui) == profile.args(**gui)[:-1]


def test_localization_nested_fallback():
    text = (
        "前{IfUpgraded:show:造成{Damage:diff()}|获得{Block}}后{Missing:choose:{A}|{B}}"
    )
    assert (
        render_template(text, {"IfUpgraded": True, "Damage": 9})
        == "前造成9后{Missing:choose:{A}|{B}}"
    )
    assert (
        render_template(text, {"IfUpgraded": False})
        == "前获得{Block}后{Missing:choose:{A}|{B}}"
    )
    assert render_template(text, {"Damage": 9}) == text
    assert render_template("前{Malformed:{x}", {"x": 1}) == "前{Malformed:{x}"
    localization = Localization()
    assert localization.title("cards", "STRIKE_IRONCLAD") == "打击"
    assert "{Damage:diff()}" in localization.description(
        "cards", {"id": "STRIKE_IRONCLAD"}
    )
    assert (
        localization.description(
            "cards", {"id": "STRIKE_IRONCLAD", "renderedDesc": "引擎文本"}
        )
        == "引擎文本"
    )


@pytest.fixture
def combat():
    return {
        "decisionSeq": 1,
        "observationVersion": 9,
        "awaiting": "none",
        "totalFloor": 2,
        "effectiveConfig": {"rawSeed": "PRIVATE", "character": "IRONCLAD"},
        "audit": {"rng": ["PRIVATE"], "canonicalDigest": "PRIVATE"},
        "combat": {"turn": 1},
        "enemies": [],
        "allies": [],
        "player": {
            "hp": 50,
            "maxHp": 80,
            "energy": 3,
            "block": 0,
            "masterDeck": [],
            "drawPile": {"count": 1, "composition": [], "ordered": ["PRIVATE"]},
            "hand": [
                {
                    "id": "STRIKE_IRONCLAD",
                    "cardInstanceId": "card#1",
                    "energyCost": 1,
                    "renderedDesc": "造成6点伤害。",
                }
            ],
        },
        "legalActions": [
            {
                "actionId": 0,
                "kind": "play_card",
                "handle": "play_card:card#1",
                "params": {"handIndex": 0, "cardInstanceId": "card#1"},
            },
            {"actionId": 1, "kind": "end_turn", "handle": "end_turn:1", "params": {}},
        ],
    }


@pytest.mark.parametrize(
    ("attempts", "error_type", "spire"),
    [
        pytest.param("SSSSSASSSSSA", None, False, id="retry-and-reset"),
        pytest.param("SSSSSS", ProtocolError, False, id="retry-limit"),
        pytest.param("S", DriftError, False, id="strict-replay"),
        pytest.param("SSSSSASSSSSA", None, True, id="spirenet-retry"),
        pytest.param("SSSSSS", ProtocolError, True, id="spirenet-retry-limit"),
    ],
)
def test_runner_stale_submit(combat, tmp_path, attempts, error_type, spire):
    initial = combat | {
        "hostPhase": "in_run",
        "decisionReady": True,
        "ownershipEpoch": 0,
        "terminal": None,
        "audit": {"rng": [], "canonicalDigest": "combat"},
    }
    snapshots = []
    agent = Mock(
        spec=SpireNetAgent
        if spire
        else ReplayAgent
        if error_type is DriftError
        else HeuristicAgent
    )
    agent.exhausted = False
    if error_type is DriftError:
        agent.header = {"effective_config": {"character": "IRONCLAD"}}
    agent.decide.return_value = AgentDecision(action_id=0)
    if spire:
        agent.spire_frame_contract = SpireNetAgent.spire_frame_contract
        agent.decide_spire.side_effect = lambda *_: SpireDecision(action_id=0)
    runner = RunOrchestrator(
        agent,
        config=RunConfig(seed="FLOWTEST"),
        trace_dir=tmp_path,
        callbacks=RunCallbacks(on_state_snapshot=snapshots.append),
    )
    client, trace = Mock(), Mock()
    current = initial
    submissions = []
    committed = []
    stale = ProtocolError({"code": "ERR_STALE_OBSERVATION", "message": "stale"})

    def submit(observation, sequence, *, action):
        assert observation is current
        assert sequence == len(committed) + 1
        assert action == current["legalActions"][0]
        attempt = attempts[len(submissions)]
        submissions.append((observation["observationVersion"], sequence))
        if attempt == "S":
            raise stale
        committed.append(sequence)

    def advance(*, include_audit, **kwargs):
        nonlocal current
        assert include_audit
        version = current["observationVersion"] + 1
        current = current | {"observationVersion": version}
        if "after_decision_seq" in kwargs:
            current["decisionSeq"] += 1
            if len(submissions) == len(attempts):
                current["terminal"] = {"outcome": "win"}
        return current

    client.submit.side_effect = submit
    client.observe.side_effect = advance
    client.wait_for_decision_ready.side_effect = advance
    client.wait_for_settlement.return_value = {"status": "committed"}
    client.info.return_value = {"timeScale": 1.0}

    if error_type is None:
        result = runner._drive(client, tmp_path, trace, initial, None, None)
        assert result.decisions == 2
        assert result.terminal["execution_status"] == "completed"
    else:
        with pytest.raises(error_type) as raised:
            runner._drive(client, tmp_path, trace, initial, None, None)
        if error_type is DriftError:
            assert raised.value.diff == {"submit": stale.reply}
            client.observe.assert_not_called()
        else:
            assert raised.value is stale

    versions = list(
        range(
            initial["observationVersion"], initial["observationVersion"] + len(attempts)
        )
    )
    assert [version for version, _ in submissions] == versions
    decide = agent.decide_spire if spire else agent.decide
    assert [
        call.args[0]["observationVersion"] for call in decide.call_args_list
    ] == versions
    if spire:
        assert [call.args[0] for call in agent.settle_spire.call_args_list] == committed
    assert [
        snapshot["observationVersion"] for snapshot in snapshots[: len(attempts)]
    ] == versions
    assert [
        call.kwargs["action_seq"]
        for call in trace.write.call_args_list
        if call.args == ("decision",)
    ] == committed


@pytest.mark.parametrize("boundary", ["nested", "takeover", "abort"])
def test_spirenet_runner_commits_only_settled_ai_actions(combat, tmp_path, boundary):
    initial = combat | {
        "hostPhase": "in_run",
        "decisionReady": True,
        "ownershipEpoch": 0,
        "terminal": None,
        "audit": {"rng": [], "canonicalDigest": "before"},
        "spireFrame": {"private": True},
    }
    child = initial | {
        "decisionSeq": 2,
        "observationVersion": 10,
        "awaiting": "select",
        "pendingParentActionSeq": 1,
        "selectionScope": {
            "selectionId": "sel",
            "min": 1,
            "max": 1,
            "candidates": [{"index": 0, "id": "STRIKE_IRONCLAD", "handle": "card:0"}],
        },
    }
    terminal = initial | {
        "decisionSeq": 3,
        "observationVersion": 11,
        "terminal": {"outcome": "defeat"},
        "ownershipEpoch": int(boundary == "takeover"),
    }
    agent = Mock(spec=SpireNetAgent)
    agent.spire_frame_contract = SpireNetAgent.spire_frame_contract
    agent.decide_spire.side_effect = [
        SpireDecision(action_id=0),
        SpireDecision(indices=(0,)),
    ]
    runner = RunOrchestrator(agent, trace_dir=tmp_path)
    client, trace = Mock(), Mock()
    client.info.return_value = {"timeScale": 1.0}
    client.wait_for_decision_ready.side_effect = [child, terminal]

    def settle(sequence, *, final=False, on_poll, **kwargs):
        agent.settle_spire.assert_not_called()
        if final:
            assert sequence == 1
            return {"status": "committed"}
        if sequence == 1:
            return {"status": "selection_opened"}
        if boundary == "abort":
            runner.abort()
            on_poll()
        return {"status": "committed"}

    client.wait_for_settlement.side_effect = settle
    result = runner._drive(
        client, tmp_path, trace, runner._extract_spire_frame(initial), None, None
    )
    assert result.decisions == 2
    assert all(
        "spireFrame" not in call.args[0] for call in agent.decide_spire.call_args_list
    )
    assert all(
        call.args[1] == {"private": True} for call in agent.decide_spire.call_args_list
    )
    assert client.submit.call_args.kwargs["selection"]["indices"] == [0]
    committed = [call.args[0] for call in agent.settle_spire.call_args_list]
    assert committed == ([1, 2] if boundary == "nested" else [])
    assert agent.interrupt_spire.call_count == int(boundary == "takeover")
    assert result.terminal["execution_status"] == (
        "aborted" if boundary == "abort" else "completed"
    )


def test_public_view_and_compact_prompt(combat):
    public = public_view(combat)
    assert "PRIVATE" not in json.dumps(public)
    assert public["player"]["drawPile"] == {"count": 1, "composition": []}
    public["player"]["hp"] = 0
    assert combat["player"]["hp"] == 50
    combat["player"]["masterDeck"] = [{"id": "PRIVATE_DECK"}] * 1000
    combat["player"]["hand"] += combat["player"]["hand"] * 200
    prompt = serialize_prompt(combat, Localization())
    assert len(prompt.encode("utf-8")) <= 8000
    assert "造成6点伤害" in prompt and "打击" in prompt and "end_turn" in prompt
    assert "PRIVATE" not in prompt and "主牌组" not in prompt


def test_llm_retries_and_token_accounting(combat):
    requests = []
    responses = iter(
        (
            "nonsense",
            '{"action_id":99,"thinking":"","summary":""}',
            '{"action_id":0,"thinking":"攻击","summary":"打击"}',
        )
    )

    def transport(request, attempt):
        requests.append(request)
        attempt.connected()
        attempt.first_token()
        return LLMResponse(next(responses), {"total_tokens": 7})

    agent = LLMAgent(
        "mock", transport=transport, persona="commentator", system_prompt="用短句汇报"
    )
    assert (agent.connect_timeout, agent.first_token_timeout, agent.step_timeout) == (
        10,
        45,
        90,
    )
    decision = agent.decide(combat)
    for request in requests:
        system, user = request["messages"]
        assert system["role"] == "system" and user["role"] == "user"
        assert all(
            text in system["content"]
            for text in ("整活解说员", "用短句汇报", "JSON", "不得编造")
        )

    assert (
        decision.action_id == 0
        and decision.thinking == "攻击"
        and not decision.fallback_used
    )
    assert decision.tokens == {"total_tokens": 21}
    assert (
        len(requests) == 3
        and "上一条回复无效" in requests[-1]["messages"][1]["content"]
    )


def test_llm_fallback(combat):
    calls = []

    def bad_output(request, attempt):
        calls.append(request)
        return LLMResponse('{"action_id":true,"thinking":"","summary":""}')

    decision = LLMAgent("mock", transport=bad_output, fallback=HeuristicAgent()).decide(
        combat
    )
    assert decision.fallback_used and decision.action_id == 0 and len(calls) == 3


@pytest.mark.parametrize("phase", ["connect", "first_token", "total_step"])
def test_llm_timeouts(combat, phase):
    attempts = []

    def stalled(request, attempt):
        attempts.append(attempt)
        if phase != "connect":
            attempt.connected()
        if phase == "total_step":
            attempt.first_token()
        attempt.canceled.wait(2)
        return LLMResponse("")

    agent = LLMAgent(
        "mock",
        transport=stalled,
        step_timeout=0.35 if phase == "total_step" else 1,
        connect_timeout=0.05,
        first_token_timeout=0.05,
    )
    started = time.monotonic()
    with pytest.raises(LLMTimeout) as raised:
        agent.decide(combat)
    assert raised.value.phase == phase
    assert time.monotonic() - started < 0.9
    assert len(attempts) == (1 if phase == "total_step" else 3)
    assert all(attempt.canceled.is_set() for attempt in attempts)


def test_openai_stream_transport_on_loopback(combat):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(
                (
                    self.path,
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            content = '{"action_id":1,"thinking":"结束","summary":"过牌"}'
            for event in (
                {"choices": [{"delta": {"role": "assistant"}}]},
                {"choices": [{"delta": {"reasoning_content": "分析"}}]},
                {"choices": [{"delta": {"content": content}}]},
                {"choices": [], "usage": {"completion_tokens": 12}},
            ):
                self.wfile.write(
                    f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode("utf-8")
                )
            self.wfile.write(b"data: [DONE]\n\n")

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 3
        worker = Thread(target=server.handle_request, daemon=True)
        worker.start()
        try:
            agent = LLMAgent(
                "mock", base_url=f"http://127.0.0.1:{server.server_port}/v1"
            )
            decision = agent.decide(combat)
        finally:
            worker.join(timeout=4)
    assert decision.action_id == 1 and decision.tokens == {"completion_tokens": 12}
    assert requests[0][0] == "/v1/chat/completions" and requests[0][1]["stream"] is True


def test_selection_validation_and_heuristic(combat):
    combat["selectionScope"] = {
        "selectionId": "sel-1",
        "min": 2,
        "max": 2,
        "cancelable": True,
        "candidates": [{"index": i} for i in range(3)],
    }
    assert HeuristicAgent().decide(combat).indices == (0, 1)
    for invalid in ((0,), (0, 0), (0, 3), (0, True)):
        with pytest.raises(ValueError):
            AgentDecision(indices=invalid).resolve(combat)
    assert AgentDecision(cancel=True).resolve(combat)["selection"]["mode"] == "cancel"


@pytest.mark.parametrize(
    "tamper",
    [
        "candidate_handles",
        "canonical_pre_hash",
        "chosen_action",
        "decision_window",
        "canonical_post_hash",
    ],
)
def test_replay_hard_stop(tmp_path: Path, combat, tamper):
    fields = dict(
        decision_seq=1,
        observation_version=9,
        action_seq=1,
        awaiting="none",
        candidate_handles=["end_turn:1", "play_card:card#1"],
        selection_scope_summary=None,
        canonical_pre_hash="pre",
        chosen_action={"handle": "play_card:card#1"},
        thinking="",
        summary="",
        latency_ms=0,
        tokens={},
        fallback_used=False,
        top_candidates=[
            {"handle": "missing", "score": 5},
            {"handle": [], "score": 4},
            {"handle": "end_turn:1", "score": -1},
        ],
    )
    bad = {
        "candidate_handles": ["different"],
        "canonical_pre_hash": "wrong",
        "chosen_action": {"handle": "play_card:stale"},
    }
    if tamper in bad:
        fields[tamper] = bad[tamper]
    with TraceRecorder("trace", tmp_path) as recorder:
        recorder.write(
            "trace_header",
            schema_version=SCHEMA_VERSION,
            run_id="trace",
            effective_config={},
            platform="linux",
            template_hashes={},
            mod_version="0.4.4",
            fast_mode="fast",
        )
        recorder.write("decision", **fields)
        recorder.write(
            "settlement",
            action_seq=1,
            status="committed",
            canonical_post_hash="post",
            rng_counters={},
            time_scale=1,
        )
        recorder.write(
            "terminal", **dict.fromkeys(TERMINAL_FIELDS), execution_status="stopped"
        )
    assert len(read_trace(recorder.path)) == 4
    replay = ReplayAgent(recorder.path)
    with pytest.raises(DriftError) as raised:
        replay.verify_before(combat, "pre")
        current = (
            combat | {"observationVersion": 10}
            if tamper == "decision_window"
            else combat
        )
        decision = replay.decide(current)
        assert decision.action_id == 0
        assert decision.top_candidates == ({"action_id": 1, "score": -1},)
        replay.verify_after(1, "committed", "different")
    assert raised.value.decision_seq == 1 and tamper in raised.value.diff
    assert replay.position == 0


def test_direct_runner_rejects_explicit_replay_character_mismatch(tmp_path):
    replay = Mock(spec=ReplayAgent)
    replay.header = {"effective_config": {"character": "SILENT"}}
    with pytest.raises(
        ValueError, match="Replay requires character SILENT, got DEFECT"
    ):
        RunOrchestrator(
            replay, config=RunConfig(character="DEFECT"), trace_dir=tmp_path
        )
    replay.configure_run.assert_not_called()


def test_llm_config_overrides(monkeypatch):
    values = {
        "BASE_URL": "http://localhost:1234/v1",
        "MODEL": "mock",
        "CONNECT_TIMEOUT": "12",
        "FIRST_TOKEN_TIMEOUT": "50",
        "STEP_TIMEOUT": "95",
        "PERSONA": "defensive",
        "SYSTEM_PROMPT": "先清点格挡",
    }
    for field, value in values.items():
        monkeypatch.setenv(f"SL2_ARENA_LLM_{field}", value)

    registry = registry_snapshot()
    env_agent = AgentConfig(type="llm").build(registry)
    assert (
        env_agent.connect_timeout,
        env_agent.first_token_timeout,
        env_agent.step_timeout,
    ) == (12, 50, 95)
    assert (
        "稳健盾卫" in env_agent.system_prompt
        and "先清点格挡" in env_agent.system_prompt
    )
    agent = AgentConfig(
        type="llm",
        connect_timeout=3,
        first_token_timeout=5.5,
        step_timeout=8,
        persona="aggressive",
        system_prompt="报告斩杀线",
    ).build(registry)
    assert (agent.connect_timeout, agent.first_token_timeout, agent.step_timeout) == (
        3,
        5.5,
        8,
    )
    assert "激进输出手" in agent.system_prompt and "报告斩杀线" in agent.system_prompt
    assert registry.create_agent("llm", {"step_timeout": 13}).step_timeout == 13
    with pytest.raises(ValueError, match="Unknown LLM persona"):
        AgentConfig(type="llm", persona="missing").build(registry)


def test_prompt_combat_fields_and_required_candidates(combat):
    combat["effectiveConfig"].update(ascension=0, acts=["OVERGROWTH"])
    combat["actIndex"] = 0
    combat["enemies"] = [
        {
            "enemyInstanceId": "enemy#1",
            "hp": 8,
            "powers": [{"id": "VULNERABLE_POWER", "amount": 2}],
        },
        {"enemyInstanceId": "enemy#2", "hp": 12},
    ]
    card = combat["player"]["hand"][0]
    card.update(type="Attack", upgrade=1)
    combat["player"]["discardPile"] = [card, card]
    combat["player"]["exhaustPile"] = []
    combat["selectionScope"] = {
        "min": 1,
        "max": 2,
        "ordered": False,
        "cancelable": True,
        "candidates": [card | {"index": index} for index in (7, 9)],
    }
    prompt = serialize_prompt(combat, Localization())
    state = json.loads(prompt.splitlines()[1])
    assert (state["character"], state["ascension"], state["幕"], state["层"]) == (
        "IRONCLAD",
        0,
        "OVERGROWTH",
        2,
    )
    assert state["己方Buff/Debuff"] == state["敌人"][1][-1] == "无"
    assert state["敌人"][0][-1][0][::2] == ["VULNERABLE_POWER", 2]
    assert state["手牌列"][0] == "handIndex"
    assert '手牌 [0,"打击",1,null,"Attack",1,"引擎","造成6点伤害。"]' in prompt
    assert '弃牌堆 ["打击",1,2]' in prompt and "消耗堆数量 0" in prompt

    cropped = serialize_prompt(combat, Localization(), token_budget=1)
    assert len(cropped.splitlines()) == 2
    required = json.loads(cropped.splitlines()[1])
    assert [row[0] for row in required["动作"]] == [0, 1]
    assert required["可选下标"] == [7, 9]
