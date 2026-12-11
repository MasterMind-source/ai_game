"""Headless cancellation, launch ownership, and trace status regressions."""

import json
import os
import sys
import time
from pathlib import Path
from threading import Event, Thread

import pytest

from sl2_arena.agents.heuristic import HeuristicAgent
from sl2_arena.rpc.config import PlatformProfile, RunConfig
from sl2_arena.rpc.launcher import ProcessLauncher
from sl2_arena.rpc.sandbox import SandboxDirManager
from sl2_arena.runner import RunOrchestrator
from sl2_arena.server.manager import ArenaService, RunControl, RunRequest
from sl2_arena.tournament import TournamentAgent, TournamentRequest
from sl2_arena.trace import read_trace
from sl2_arena.trace.timeline import FILENAME


def wait_until(predicate, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := predicate():
            return result
        time.sleep(0.02)
    pytest.fail("Timed out waiting for lifecycle state")


@pytest.mark.skipif(sys.platform != "linux", reason="Linux process-group reaping")
def test_stopping_ready_wait_reaps_the_owned_process_group(tmp_path):
    child = tmp_path / "helper.py"
    child.write_text(
        """
import os
import signal
import sys
import time
from pathlib import Path

def stopped(*_):
    Path(sys.argv[2]).touch()
    sys.exit(0)

signal.signal(signal.SIGTERM, stopped)
Path(sys.argv[1]).write_text(str(os.getpid()))
time.sleep(60)
"""
    )
    mark = tmp_path / "helper.pid"
    stopped = tmp_path / "helper.stopped"
    program = """
import signal, subprocess, sys, time
child = subprocess.Popen([sys.executable, *sys.argv[1:]])
signal.signal(signal.SIGTERM, lambda *_: sys.exit(child.wait(timeout=2)))
time.sleep(60)
"""

    class Profile(PlatformProfile):
        def args(self, **_):
            return [sys.executable, "-c", program, str(child), str(mark), str(stopped)]

    stopping = Event()
    failures = []
    with SandboxDirManager(Profile(executable=Path(sys.executable))) as sandbox:
        launcher = ProcessLauncher(sandbox, RunConfig(), stopping=stopping)

        def launch():
            try:
                with launcher:
                    pytest.fail("Launcher must never become ready")
            except InterruptedError as error:
                failures.append(error)

        thread = Thread(target=launch)
        thread.start()
        try:
            wait_until(lambda: mark.exists() and mark.read_text())
        finally:
            stopping.set()
            thread.join(timeout=3)
        assert not thread.is_alive()
        assert failures
        assert stopped.exists()
        assert launcher.process.returncode is not None
        with pytest.raises(ProcessLookupError):
            os.kill(int(mark.read_text()), 0)
    assert not sandbox.path.exists()


@pytest.mark.parametrize("tournament", [False, True])
def test_cancel_headless_during_blocked_decision(tmp_path, monkeypatch, tournament):
    deciding, release = Event(), Event()
    host = {}

    def blocking_decide(self, observation):
        deciding.set()
        release.wait(15)
        return original_decide(self, observation)

    def observe_play(self, client, sandbox, *args):
        host.update(pid=client.ready.pid, sandbox=sandbox.path)
        return original_play(self, client, sandbox, *args)

    original_decide, original_play = HeuristicAgent._decide, RunOrchestrator._play
    monkeypatch.setattr(HeuristicAgent, "_decide", blocking_decide)
    monkeypatch.setattr(RunOrchestrator, "_play", observe_play)
    arena = ArenaService(trace_dir=tmp_path, native_desktop=True)
    try:
        if tournament:
            row = arena.tournaments.create(
                TournamentRequest(
                    seed="FLOWTEST",
                    agents=[TournamentAgent(name="a"), TournamentAgent(name="b")],
                    concurrency=1,
                )
            )
        else:
            row = arena.start_run(RunRequest(mode="headless", seed="FLOWTEST"))
        assert deciding.wait(12)
        started = time.monotonic()
        if tournament:
            arena.tournaments.cancel(row["tournament_id"])
        else:
            arena.control(row["run_id"], RunControl(action="abort"))
        arena.shutdown()
        assert time.monotonic() - started < 3
        assert not host["sandbox"].exists()
        with pytest.raises(ProcessLookupError):
            os.kill(host["pid"], 0)
        if tournament:
            record = arena.tournaments.get(row["tournament_id"])
            assert record["status"] == "cancelled"
            assert [item["status"] for item in record["participants"]] == [
                "aborted",
                "cancelled",
            ]
        else:
            record = arena.get_run(row["run_id"])
            assert record["status"] == "aborted"
    finally:
        release.set()
        arena.shutdown()


def test_timeout_status_is_consistent_in_history_trace_and_timeline(
    tmp_path, monkeypatch
):
    def fail(*_, **__):
        raise TimeoutError("injected settlement deadline")

    monkeypatch.setattr(
        "sl2_arena.rpc.client.Protocol04Client.wait_for_settlement", fail
    )
    arena = ArenaService(trace_dir=tmp_path, native_desktop=True)
    try:
        run = arena.start_run(RunRequest(mode="headless", seed="FLOWTEST"))
        record = wait_until(
            lambda: (
                current
                if "finished_at" in (current := arena.get_run(run["run_id"]))
                else None
            )
        )
        assert record["status"] == "timeout"
        trace = read_trace(Path(record["trace_path"]))
        assert trace[-1]["execution_status"] == "timeout"
        timeline = json.loads((tmp_path / trace[0]["run_id"] / FILENAME).read_text())
        assert timeline["events"][-1]["terminal"]["execution_status"] == "timeout"
        assert trace[0]["pack_name"] == "ninefold.npk"
        assert len(trace[0]["pack_hash"]) == 64
    finally:
        arena.shutdown()


@pytest.mark.parametrize("interrupt_parent", ["stop", "failure"])
def test_parent_terminal_for_stopped_and_failed_actions(
    tmp_path, monkeypatch, interrupt_parent
):
    from sl2_arena.rpc.client import Protocol04Client, ProtocolError

    wait_for_settlement = Protocol04Client.wait_for_settlement

    def settle(client, action_seq, **kwargs):
        result = wait_for_settlement(client, action_seq, **kwargs)
        if kwargs.get("final") and interrupt_parent == "failure":
            return result | {"status": "failed", "error": "injected parent failure"}
        return result

    monkeypatch.setattr(Protocol04Client, "wait_for_settlement", settle)
    runner = RunOrchestrator(
        HeuristicAgent(), config=RunConfig(seed="FLOWTEST"), trace_dir=tmp_path
    )
    if interrupt_parent == "stop":
        result = runner.run(max_decisions=1)
        trace = read_trace(result.trace_path)
        assert trace[-2]["status"] == "selection_opened"
        assert trace[-1]["parent_settlement"]["status"] == "canceled"
        assert trace[-1]["execution_status"] == "stopped"
    else:
        with pytest.raises(ProtocolError, match="ERR_PARENT_ACTION_FAILED"):
            runner.run()
        trace = read_trace(next(tmp_path.glob("*.jsonl")))
        assert trace[-2]["parent_settlement"]["action_seq"] == 1
        assert trace[-2]["parent_settlement"]["status"] == "failed"
        assert trace[-1]["execution_status"] == "failed"


def test_cancel_interrupts_an_inflight_rpc_receive():
    import socket

    from sl2_arena.rpc.client import Protocol04Client, cancelable_requests
    from sl2_arena.rpc.launcher import Ready

    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(3)
        request_received = Event()
        runner = RunOrchestrator(HeuristicAgent())
        replies = []

        def server():
            for index in range(2):
                peer, _ = listener.accept()
                with peer, peer.makefile("rb") as stream:
                    peer.settimeout(3)
                    if index == 0:
                        stream.readline()
                        peer.sendall(
                            (
                                json.dumps(
                                    {
                                        "ok": True,
                                        "pid": 1,
                                        "port": listener.getsockname()[1],
                                        "launchId": "fixture",
                                        "protocol": "0.4",
                                    }
                                )
                                + "\n"
                            ).encode()
                        )
                    else:
                        stream.readline()
                        request_received.set()
                        replies.append(peer.recv(1))

        thread = Thread(target=server)
        thread.start()
        client = Protocol04Client(Ready(1, listener.getsockname()[1], "fixture", "0.4"))
        failures = []

        def probe():
            with cancelable_requests(runner._check_abort):
                try:
                    client.wait_for_settlement(1)
                except InterruptedError as error:
                    failures.append(error)

        waiter = Thread(target=probe)
        waiter.start()
        try:
            assert request_received.wait(3)
        finally:
            runner.abort()
            waiter.join(timeout=1)
            thread.join(timeout=3)
        assert not waiter.is_alive()
        assert not thread.is_alive()
        assert failures and replies == [b""]


def test_ready_identity_retries_a_delayed_pump(monkeypatch):
    from sl2_arena.rpc.client import Protocol04Client
    from sl2_arena.rpc.launcher import Ready

    commands = []

    def reply(self, request, timeout):
        commands.append(json.loads(request)["cmd"])
        if len(commands) == 1:
            raise TimeoutError("RPC pump has not attached")
        return {
            "ok": True,
            "pid": 1,
            "port": 1234,
            "launchId": "stub",
            "protocol": "0.4",
        }

    monkeypatch.setattr(Protocol04Client, "_exchange", reply)
    client = Protocol04Client(Ready(1, 1234, "stub", "0.4"))
    assert client.identity["pid"] == 1
    assert commands == ["info", "info"]
