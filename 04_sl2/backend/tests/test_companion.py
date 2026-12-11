import io
import json
import wave
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from sl2_arena import voice
from sl2_arena.agents.heuristic import HeuristicAgent
from sl2_arena.agents.llm import LLMAgent, LLMDecision
from sl2_arena.native_hud import NativeHud
from sl2_arena.rpc.client import Protocol04Client
from sl2_arena.runner import RunOrchestrator
from sl2_arena.voice import gpu
from sl2_arena.voice.providers import WhaleVoice, pcm_wav


def wav():
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setparams((1, 2, 24000, 0, "NONE", ""))
        writer.writeframes(bytes(480))
    return output.getvalue()


def test_optional_fields_do_not_invalidate_action():
    payload = dict(action_id=1, summary="", thinking="")
    for extra in ({}, {"emotion": [], "speech": {"invalid": True}}):
        decision = LLMAgent._parse(json.dumps(payload | extra))
        assert replace(decision, latency_ms=1).action_id == 1
        assert decision.emotion is decision.speech is None
    speech = "先把这层格挡叠上再出手。"
    decision = LLMAgent._parse(
        json.dumps(payload | dict(speech=speech, emotion="proud"))
    )
    assert replace(decision, latency_ms=1).speech == speech


def test_streaming_wav_and_cache_symlinks(monkeypatch, tmp_path):
    raw = bytearray(wav())
    raw[4:8] = raw[40:44] = bytes.fromhex("ffffffff")
    assert pcm_wav(raw) == wav()
    cache = tmp_path / "cache"
    monkeypatch.setattr(voice, "CACHE", cache)
    monkeypatch.setattr(voice, "doubao", lambda *_: wav())
    ident = voice.synthesize("doubao_tts", "这层格挡还是有点薄呀。", "curious")
    target = cache / (ident + ".wav")
    assert target.read_bytes() == wav()
    target.unlink()
    target.symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError):
        voice.synthesize("doubao_tts", "这层格挡还是有点薄呀。", "curious")
    with pytest.raises(ValidationError):
        voice.CompanionConfig(pack_id="../outside")


def test_single_flight_keeps_latest():
    service = voice.VoiceService()
    entered, unblock, done = Event(), Event(), Event()
    calls = []

    def first():
        entered.set()
        unblock.wait(2)

    service.submit(first)
    assert entered.wait(2)
    service.submit(lambda: calls.append(2))
    service.submit(done.set)
    unblock.set()
    assert done.wait(2) and not calls


def test_generation_invalidates_pending_voice(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "CACHE", tmp_path)
    (tmp_path / ("a" * 64 + ".wav")).write_bytes(wav())
    config = voice.CompanionConfig(enabled=True, voice_provider="doubao_tts")
    companion = voice.Companion(config)
    jobs = []
    monkeypatch.setattr(voice.SERVICE, "submit", jobs.append)
    monkeypatch.setattr(voice, "synthesize", lambda *_: "a" * 64)
    decision = LLMDecision(speech="先把这层格挡叠上再出手。", emotion="proud")
    companion.commit(decision, {})
    companion.suspend(True)
    jobs.pop()()
    assert "audio" not in companion.snapshot()
    assert (
        RunOrchestrator(
            HeuristicAgent(), headless=True, companion_config=config
        ).companion
        is None
    )
    companion.suspend(False)
    companion.config.voice_mode = "every"
    companion.commit(decision, {})
    jobs.pop()()
    frame = companion.snapshot()
    assert (
        frame == companion.snapshot()
        and frame["audio"]["generation"] == companion.generation
    )
    companion.mute(True)
    assert "audio" not in companion.snapshot()


def test_daemon_protocol_and_gpu_lease(monkeypatch):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requests.append((self.path, None))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ready":true}')

        def do_POST(self):
            requests.append(
                (
                    self.path,
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            self.send_response(200)
            self.end_headers()
            self.wfile.write(wav() if self.path == "/tts" else b'{"warmed":1}')

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            client = WhaleVoice()
            client.base = f"http://127.0.0.1:{server.server_port}"
            monkeypatch.setattr(gpu, "daemon_resident", False)
            assert client.warm(["开战啦"])["warmed"] == 1
            assert client.synthesize("这层格挡还是有点薄呀。", "proud") == wav()
            assert gpu.daemon_resident and requests[-1][1]["emo"] == "proud"
            assert [x[0] for x in requests] == ["/health", "/warm", "/health", "/tts"]
        finally:
            server.shutdown()
            thread.join()


def test_companion_wire_budget():
    frames = []
    client = Protocol04Client.__new__(Protocol04Client)
    client.ready = SimpleNamespace(launch_id="b" * 32)

    def exchange(payload, timeout):
        frames.append(payload)
        return {"ok": True}

    client._exchange = exchange
    hud = NativeHud(client, {}, None)
    hud.companion = voice.Companion(voice.CompanionConfig(enabled=True))
    hud.companion.audio = dict(generation=0, seq=1, format="wav", cacheId="a" * 64)
    hud.calls.extend({"summary": "鲸" * 400} for _ in range(80))
    hud.push({"runId": "run"}, paused=False, speed=1, force=True)
    frame = json.loads(frames[0])["payload"]
    assert "audio" not in frame["companion"]
    assert len(json.dumps(frame, ensure_ascii=False).encode()) < 63 * 1024
    assert len(frames[0]) < 64 * 1024


def test_stage_on_godot_headless(tmp_path):
    import os
    import shutil
    import subprocess
    from pathlib import Path
    from sl2_arena.rpc.config import PROJECT_ROOT

    dotnet = (
        shutil.which("dotnet")
        or Path(
            os.environ.get(
                "DOTNET_ROOT", "/home/master/data/workspace/infra/toolchains/dotnet/9.0"
            )
        )
        / "dotnet"
    )
    godot = shutil.which("godot")
    if not Path(dotnet).exists() or not godot:
        pytest.skip("Godot .NET tools are required for the native companion check")
    project = tmp_path / "project"
    shutil.copytree(PROJECT_ROOT / "ninefold/tests/companion", project)
    shutil.copy(
        PROJECT_ROOT / "ninefold/src/mods/ninefold.sim/SimCompanionStage.cs", project
    )
    cache = tmp_path / "data/voice_cache"
    cache.mkdir(parents=True)
    (cache / ("a" * 64 + ".wav")).write_bytes(wav())
    shutil.copytree(
        PROJECT_ROOT / "data/companions/whale_musume",
        tmp_path / "data/companions/whale_musume",
    )
    env = os.environ.copy()
    env["PATH"] = str(Path(dotnet).parent) + os.pathsep + env["PATH"]
    packages = Path(os.environ.get("NUGET_PACKAGES", Path.home() / ".nuget/packages"))
    built = subprocess.run(
        [
            str(dotnet),
            "build",
            str(project),
            "-p:NuGetAudit=false",
            f"-p:RestoreSources={packages}",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert built.returncode == 0, built.stdout + built.stderr
    checked = subprocess.run(
        [godot, "--headless", "--path", str(project), "--", str(tmp_path / "data")],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert checked.returncode == 0 and "cleanup passed" in checked.stdout, (
        checked.stdout + checked.stderr
    )
    assert "leaked" not in checked.stderr


def test_gpu_lease_waits_for_spire_and_blocks_new_inference(monkeypatch):
    entered, finished = Event(), Event()
    monkeypatch.setattr(gpu, "daemon_resident", False)

    def request_voice():
        entered.set()
        with gpu.daemon_lease():
            finished.set()

    with gpu.gate:
        worker = Thread(target=request_voice)
        worker.start()
        assert entered.wait(2)
        assert not finished.wait(0.05)
    worker.join(2)
    assert finished.is_set() and gpu.daemon_resident


def test_diy_pack_uses_states_and_fallback(tmp_path):
    from sl2_arena.companion.pack_builder import build
    from sl2_arena.rpc.config import PROJECT_ROOT

    src = tmp_path / "source"
    src.mkdir()
    (src / "idle.png").write_bytes(
        (PROJECT_ROOT / "data/companions/whale_musume/main-character.png").read_bytes()
    )
    output = tmp_path / "diy"
    build(src, output)
    pack = json.loads((output / "manifest.json").read_text())
    assert len(pack["states"]) == 14 and set(pack["states"].values()) == {"idle.png"}
    assert (output / "idle.png").stat().st_size > 1000

    for frame in ("idle-01.png", "idle-02.png"):
        (src / frame).write_bytes(
            (PROJECT_ROOT / "data/companions/whale_musume" / frame).read_bytes()
        )
    output = tmp_path / "animated"
    build(src, output)
    pack = json.loads((output / "manifest.json").read_text())
    assert pack["animations"]["idle"] == ["idle-01.png", "idle-02.png"]
    assert (output / "idle.png").read_bytes() == (output / "idle-01.png").read_bytes()


def test_live_replay_and_series_exclude_companion(tmp_path):
    from sl2_arena.agents.replay import ReplayAgent
    from sl2_arena.rpc.config import RunConfig

    config = voice.CompanionConfig(enabled=True, voice_provider="whale_voice")
    replay = ReplayAgent.__new__(ReplayAgent)
    replay.header = {"effective_config": {"character": "IRONCLAD"}}
    runner = RunOrchestrator(
        replay,
        config=RunConfig(),
        trace_dir=tmp_path,
        headless=False,
        companion_config=config,
    )
    assert runner.companion is None
    runner = RunOrchestrator(
        HeuristicAgent(),
        trace_dir=tmp_path,
        headless=False,
        companion_config=config,
        event_context={"tournament_id": "series"},
    )
    assert runner.companion is None


def test_provider_failure_redacts_credentials(monkeypatch, tmp_path):
    from sl2_arena.voice.providers import doubao
    import httpx
    import traceback

    config = tmp_path / "mock.env"
    fake = "test-only-fictitious-secret"
    config.write_text(
        f"API_BASE_URL=https://openspeech.bytedance.com\nAPI_MODEL=fixture\nAPI_KEY={fake}\n"
    )

    async def fail(*_, **__):
        raise httpx.ConnectError(fake)

    monkeypatch.setattr(httpx.AsyncClient, "send", fail)
    with pytest.raises(RuntimeError) as error:
        doubao("这个格挡够啦", "happy", config=config)
    assert fake not in "".join(traceback.format_exception(error.value))


def test_speech_cleanup_and_sentence_boundary():
    from sl2_arena.agents.llm import _speech

    assert _speech("**speech：**（挥手）现在出手") == "现在出手"
    assert _speech("先把格挡补上。" + "鲸" * 50) == "先把格挡补上。"
    assert _speech("鲸" * 36) == "鲸" * 36


def test_resume_companion_and_live_hud(tmp_path):
    from sl2_arena.native_hud import DecisionStream

    runner = RunOrchestrator(
        LLMAgent("fixture", transport=lambda *_: None),
        trace_dir=tmp_path,
        headless=False,
        start_paused=True,
        companion_config=voice.CompanionConfig(enabled=True),
    )
    frames = []
    hud = runner._hud = NativeHud(
        SimpleNamespace(hud_push=lambda payload, **_: frames.append(payload)), {}, None
    )
    hud.companion = runner.companion
    obs = {"runId": "r"}
    runner.pause()
    assert runner.companion.suspended
    runner.resume()
    assert not runner.companion.suspended
    hud.stream = DecisionStream()
    hud.stream.append('{"thinking":"补足格挡')
    hud.push(obs, paused=False, speed=1, force=True)
    assert frames[-1]["thinking"].endswith("补足格挡")
    assert frames[-1]["companion"]["state"] == "thinking"
    runner.pause()
    hud.push(obs, paused=True, speed=1, force=True)
    assert not frames[-1]["thinking"]
    assert runner.step_once() and not runner.companion.suspended
    hud.push(obs, paused=True, pause_reason="step", speed=1, force=True)
    assert not runner.companion.suspended
    hud.push(obs, paused=True, pause_reason="choice", speed=1, force=True)
    assert not runner.companion.suspended
    runner._apply_control(
        SimpleNamespace(takeover_enter=lambda: None), {"action": "takeover.enter"}
    )
    assert runner.companion.suspended
    runner._apply_control(
        SimpleNamespace(takeover_exit=lambda: None), {"action": "takeover.exit"}
    )
    assert not runner.companion.suspended


def test_stream_transport_delivers_public_deltas_and_cleans_failed_decision(
    tmp_path, monkeypatch
):
    import time
    from sl2_arena.agents.llm import Attempt, OpenAITransport

    transport = OpenAITransport("http://localhost", None)
    events = [
        {"reasoning_content": "provider-private"},
        {"content": "先补"},
        {"content": "格挡"},
    ]
    data = (
        b"".join(
            b"data: " + json.dumps({"choices": [{"delta": delta}]}).encode() + b"\n"
            for delta in events
        )
        + b"data: [DONE]\n"
    )
    monkeypatch.setattr(transport, "_chunks", lambda *_: [data[:21], data[21:]])
    attempt = Attempt(time.monotonic() + 10, 5, 5)
    deltas = []
    attempt.on_text = deltas.append
    assert transport._stream(None, None, attempt).content == "先补格挡"
    assert deltas == ["先补", "格挡"]

    agent = LLMAgent("fixture", transport=transport)
    runner = RunOrchestrator(agent, trace_dir=tmp_path, headless=False)
    runner._hud = NativeHud(None, {}, None)
    obs = {"runId": "r", "hostPhase": "decision", "decisionReady": True}
    snapshots = []
    monkeypatch.setattr(
        runner, "_push", lambda *a, **kw: snapshots.append(runner._hud.stream)
    )
    monkeypatch.setattr(runner, "_poll_controls", lambda *_: {})
    monkeypatch.setattr(runner, "_control_changed", lambda *_: False)
    monkeypatch.setattr(runner, "_apply_speed", lambda *_: 1)

    def fail(view, callback):
        callback("先补格挡")
        raise ValueError("invalid reply")

    monkeypatch.setattr(agent, "decide_stream", fail)
    with pytest.raises(ValueError, match="invalid reply"):
        runner._decide(None, obs, 1)
    assert snapshots[0] is not None and runner._hud.stream is None


def test_whale_pack_alpha_bounds():
    import struct
    import subprocess
    from sl2_arena.rpc.config import PROJECT_ROOT

    pack = PROJECT_ROOT / "data/companions/whale_musume"
    manifest = json.loads((pack / "manifest.json").read_text())
    names = set(manifest["states"].values())
    names.update(name for frames in manifest["animations"].values() for name in frames)
    sizes = set()
    baselines = set()
    for name in names:
        path = pack / name
        width, height = struct.unpack(">II", path.read_bytes()[16:24])
        sizes.add((width, height))
        alpha = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(path),
                "-vf",
                "alphaextract",
                "-pix_fmt",
                "gray",
                "-f",
                "rawvideo",
                "-",
            ]
        )
        pixels = [i for i, value in enumerate(alpha) if value]
        assert width < height and min(alpha) == 0
        baselines.add(pixels[-1] // width)
        assert height - 1 - pixels[-1] // width <= 2
        assert pixels[0] // width <= 6
        assert min(i % width for i in pixels) <= 6
        assert width - 1 - max(i % width for i in pixels) <= 6
    assert len(sizes) == len(baselines) == 1
    assert (pack / "idle.png").read_bytes() == (pack / "idle-01.png").read_bytes()


@pytest.mark.parametrize(
    "control", ["complete", "pause", "step", "mute", "stale", "takeover", "abort"]
)
def test_voice_at_decision_boundary(control, monkeypatch, tmp_path):
    from sl2_arena.native_hud import DecisionStream, decision_window
    from sl2_arena.runner import PreparedDecision

    now = [0.0]
    events = []
    monkeypatch.setattr(voice, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(voice, "CACHE", tmp_path)
    (tmp_path / ("a" * 64 + ".wav")).write_bytes(wav())
    monkeypatch.setattr(voice, "synthesize_config", lambda *_: "a" * 64)
    monkeypatch.setattr(
        voice.SERVICE, "submit", lambda job: (events.append("synthesis"), job())
    )
    config = voice.CompanionConfig(
        enabled=True, voice_provider="whale_voice", voice_mode="every"
    )
    runner = RunOrchestrator(
        HeuristicAgent(), headless=False, companion_config=config, pacing="instant"
    )
    action = {"kind": "end_turn", "actionId": 0, "handle": "end_turn:1"}
    window = dict(
        runId="r",
        terminal=None,
        awaiting="none",
        hostPhase="in_run",
        controlMode="ai",
        decisionReady=True,
        decisionSeq=1,
        observationVersion=1,
        ownershipEpoch=0,
        legalActions=[action],
    )
    decision = LLMDecision(
        action_id=0, thinking="补格挡", emotion="proud", speech="格挡够啦"
    )
    prepared = PreparedDecision(
        decision,
        decision_window(window),
        {"action": action},
        {"handle": action["handle"]},
        [],
        1,
    )

    def receive(payload, **_):
        snap = payload["companion"]
        if snap["state"] == "thinking":
            events.append("stream")
        if snap["speech"] and "bubble" not in events:
            assert payload["thinking"] == decision.thinking
            events.append("bubble")
        if snap.get("audio") and "play" not in events:
            events.append("play")

    host = SimpleNamespace(hud_push=receive, takeover_enter=lambda: None)
    runner._hud = NativeHud(host, {}, None)
    runner._hud.companion = runner.companion

    def prepare(obs, speed):
        runner._hud.stream = DecisionStream()
        runner._hud.stream.append('{"thinking":"补')
        runner._push(obs, speed, force=True)
        runner._hud.finish_stream()
        return prepared, obs, speed

    def poll(_):
        if "synthesis" in events and "play" not in events:
            runner._push(window, 1, force=True)
        if "play" in events:
            now[0] += 0.1
            if "interrupt" not in events and control != "complete":
                events.append("interrupt")
                if control == "stale":
                    return {"observationVersion": 2}
                runner._apply_control(
                    host,
                    {
                        "action": {
                            "mute": "companion.mute",
                            "takeover": "takeover.enter",
                        }.get(control, control)
                    },
                )
                if control == "takeover":
                    return {"controlMode": "human_takeover"}
            elif (
                control in ("step", "pause")
                and runner._paused
                and not runner._step_budget
            ):
                runner.step_once()
        return {}

    monkeypatch.setattr(runner, "_poll_controls", poll)
    monkeypatch.setattr(
        runner,
        "_observe",
        lambda *a, **kw: (
            window
            | {
                "terminal": {"outcome": "defeat"},
                "decisionReady": False,
                "observationVersion": 2,
            }
        ),
    )
    if control == "abort":
        with pytest.raises(InterruptedError):
            runner._decision_at_boundary(
                host, window, 1, prepare, finishing=lambda _: False
            )
    elif control in ("stale", "takeover"):
        result, _, _ = runner._decision_at_boundary(
            host, window, 1, prepare, finishing=lambda _: False
        )
        assert result is None
    else:

        class Submitted(Exception):
            pass

        def submit(observation, seq, **payload):
            assert observation is window and seq == 1 and payload == prepared.payload
            events.append("submit")
            raise Submitted

        host.submit = submit
        monkeypatch.setattr(
            runner, "_prepare_decision", lambda _, obs, speed, __: prepare(obs, speed)
        )
        trace = SimpleNamespace(write=lambda *args, **kwargs: None)
        with pytest.raises(Submitted):
            runner._drive(host, tmp_path, trace, window, None, None)
        assert events[-1] == "submit"
        assert (now[0] >= 0.26) == (control == "complete")
    assert events[:4] == ["stream", "bubble", "synthesis", "play"]
    if control != "complete":
        assert runner.companion.audio is None
