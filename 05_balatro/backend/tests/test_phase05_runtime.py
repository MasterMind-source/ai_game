import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from balatro_arena.rpc import HostConfig, RPCError, launch
from balatro_arena.rpc.config import ROOT

VERIFY = "tools/verify.sh"
TEMPLATE = ROOT / "data/profile.template"


def command(*args, cwd=ROOT, check=True):
    return subprocess.run(
        args, cwd=cwd, check=check, capture_output=True, text=True, timeout=60
    )


def test_verify_source_failures(tmp_path):
    command("bash", VERIFY)
    for name in ("src", "analysis"):
        shutil.copytree(ROOT / name, tmp_path / name)
    (tmp_path / "tools").mkdir()
    shutil.copyfile(ROOT / VERIFY, tmp_path / VERIFY)

    extra = tmp_path / "src" / "unexpected file"
    extra.touch()
    result = command("bash", VERIFY, cwd=tmp_path, check=False)
    assert result.returncode != 0 and "unexpected file" in result.stderr
    extra.unlink()

    target = tmp_path / "src/conf.lua"
    original = target.read_bytes()
    target.write_bytes(original + b"\n")
    assert command("bash", VERIFY, cwd=tmp_path, check=False).returncode != 0
    target.unlink()
    assert command("bash", VERIFY, cwd=tmp_path, check=False).returncode != 0


@pytest.fixture(scope="session")
def artifacts():
    command("bash", "tools/build_arena.sh")
    return ROOT / "build/Balatro_arena.love", ROOT / "build/Balatro_arena.exe"


def test_build_and_verify_exe(artifacts, tmp_path):
    love, exe = artifacts
    command("bash", VERIFY, "--exe", str(exe))
    with zipfile.ZipFile(love) as archive:
        assert archive.testzip() is None
        assert {"main.lua", "conf.lua", "balatro_arena/init.lua"} <= set(archive.namelist())
        conf = archive.getinfo("conf.lua")
    stub = ROOT / "sample/love_stub.bin"
    assert exe.stat().st_size == stub.stat().st_size + love.stat().st_size

    broken = tmp_path / "truncated.exe"
    payload = exe.read_bytes()
    broken.write_bytes(payload[:-1024])
    assert command("bash", VERIFY, "--exe", str(broken), check=False).returncode != 0
    broken.write_bytes(bytes([payload[0] ^ 1]) + payload[1:])
    assert command("bash", VERIFY, "--exe", str(broken), check=False).returncode != 0
    header = stub.stat().st_size + conf.header_offset
    name_size, extra_size = struct.unpack_from("<HH", payload, header + 26)
    middle = header + 30 + name_size + extra_size + conf.compress_size // 2
    broken.write_bytes(payload[:middle] + bytes([payload[middle] ^ 1]) + payload[middle + 1:])
    assert command("bash", VERIFY, "--exe", str(broken), check=False).returncode != 0


def active(host, phase, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        info = host.client.call("info")
        if info["hostPhase"] == phase:
            return info
        time.sleep(0.05)
    pytest.fail(f"host never reached {phase}, last info was {info}")


def read_reply(reader):
    return json.loads(reader.readline())


def check_stopped(host):
    assert host.process.returncode == 0
    assert not Path(f"/proc/{host.pid}").exists()
    assert not host.save_dir.exists()
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        try:
            os.killpg(host.process.pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.025)
    pytest.fail(f"headless process group {host.process.pid} survived shutdown")


def test_runtime(artifacts):
    with launch(HostConfig(no_sleep=True)) as host:
        ready = host.ready
        assert ready["protocolVersion"] == "0.1"
        assert ready["socketVersion"] == "LuaSocket 3.0-rc1"
        assert ready["jitVersion"].startswith("LuaJIT 2.1")
        assert host.save_dir == Path(ready["saveDir"])
        assert host.save_dir.parent.name == "love"
        assert host.save_dir.parents[1].name == "data"

        with socket.create_connection(("127.0.0.1", host.port), timeout=5) as peer:
            peer.sendall(b'{"id":"\\ud83c')
            peer.settimeout(0.15)
            with pytest.raises(TimeoutError):
                peer.recv(1)
            peer.settimeout(5)
            peer.sendall(b'\\udca1","method":"ping"}\r\n{"id":2,"method":"ping"}\n')
            with peer.makefile("rb") as reader:
                assert read_reply(reader) == {"id": "🂡", "result": {"pong": True}}
                assert read_reply(reader) == {"id": 2, "result": {"pong": True}}

        info = active(host, "menu")
        assert info["jitVersion"] == ready["jitVersion"]
        assert len(info["prngProbe"]) == 8
        assert set(info["capabilities"]) >= {"ping", "info", "start_run", "quit"}
        profile = info["profile"]
        assert profile["language"] == "zh_CN"
        assert profile["allUnlocked"] and profile["tutorialComplete"]
        for name, minimum in {"Joker": 150, "Voucher": 32, "Back": 15, "Stake": 8}.items():
            counts = profile["centers"][name]
            assert counts["total"] >= minimum
            assert counts["total"] == counts["unlocked"] == counts["inMeta"]
        assert not (host.save_dir / "1/save.jkr").exists()

        with pytest.raises(RPCError, match="invalid or locked deck"):
            host.client.call("start_run", deck="j_joker")
        assert host.client.call("start_run", deck="b_blue", stake=2, seed="ARENA01")["accepted"]
        info = active(host, "in_run")
        assert (info["deck"], info["stake"], info["seed"]) == ("b_blue", 2, "ARENA01")
        assert not (host.save_dir / "1/save.jkr").exists()
        assert host.client.call("quit") == {"quitting": True}
    check_stopped(host)


def test_two_hosts_and_backpressure(artifacts):
    template_hashes = {
        file.relative_to(TEMPLATE): hashlib.sha256(file.read_bytes()).digest()
        for file in TEMPLATE.rglob("*.jkr")
    }
    command("sha256sum", "-c", "profile.template.sha256", cwd=ROOT / "data")
    assert len(template_hashes) == 3
    for relative in template_hashes:
        assert (TEMPLATE / relative).stat().st_mode & 0o222 == 0

    with launch() as first, launch() as second:
        assert first.pid != second.pid and first.port != second.port
        assert first.save_dir != second.save_dir
        marker = first.save_dir / "1/host-one"
        marker.write_text("first")
        assert not (second.save_dir / "1/host-one").exists()

        info = active(first, "menu")
        assert info["prngProbe"] == active(second, "menu")["prngProbe"]
        assert second.client.call("start_run", challenge="c_omelette_1", seed="ARENA02")["accepted"]
        challenge = active(second, "in_run")
        assert challenge["challenge"] == "c_omelette_1"
        assert challenge["deck"] == "b_challenge"
        assert active(first, "menu")["hostPhase"] == "menu"

        with socket.socket() as peer, ThreadPoolExecutor(max_workers=1) as pool:
            peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
            peer.settimeout(15)
            peer.connect(("127.0.0.1", first.port))
            ids = [f"{i:04}" + "x" * 32764 for i in range(128)]
            payload = b"".join(
                json.dumps({"id": id_, "method": "ping"}).encode() + b"\n" for id_ in ids
            )
            sender = pool.submit(peer.sendall, payload)
            # A client that has stopped reading must not stop this host's other RPCs.
            time.sleep(0.25)
            assert first.client.call("ping") == {"pong": True}
            with peer.makefile("rb") as reader:
                assert [read_reply(reader)["id"] for _ in ids] == ids
            sender.result(timeout=15)

    check_stopped(first)
    check_stopped(second)
    assert template_hashes == {
        file.relative_to(TEMPLATE): hashlib.sha256(file.read_bytes()).digest()
        for file in TEMPLATE.rglob("*.jkr")
    }


def test_same_runtime_determinism(artifacts, tmp_path):
    replays = []
    for delay in (0, 0.08):
        stage = tmp_path / str(delay)
        shutil.copytree(ROOT / "build/arena_src", stage)
        harness = Path(__file__).with_name("phase05_determinism.lua").read_text()
        with (stage / "main.lua").open("a") as main:
            main.write(f"\nlocal REPLAY_DELAY = {delay}\n")
            main.write(harness)
        replays.append(HostConfig(artifact=stage, no_sleep=True))

    with launch(replays[0]) as fast, launch(replays[1]) as slow:
        reports = []
        for host in (fast, slow):
            path = host.save_dir / "determinism.json"
            deadline = time.monotonic() + 75
            while time.monotonic() < deadline:
                host.client.call("ping")
                if path.exists():
                    try:
                        reports.append(json.loads(path.read_bytes()))
                        break
                    except json.JSONDecodeError:
                        pass  # The harness is still writing its local report.
                time.sleep(0.2)
            else:
                pytest.fail(f"replay did not finish: {host.client.call('info')}")

        first, second = reports
        assert first.keys() == {"shop", "skip", "victory", "defeat"}
        assert first["shop"]["boosters"][0]["center"].startswith("p_buffoon_normal_")
        assert "lucky_mult" in first["shop"]["pseudorandom"]
        assert "lucky_money" in first["shop"]["pseudorandom"]
        assert first["skip"]["skips"] == 1 and first["skip"]["pack"]
        assert first["victory"]["outcome"] == "victory"
        assert first["defeat"]["outcome"] == "defeat" and first["defeat"]["nativeWonFlag"]
        for scenario, state in first.items():
            original = json.dumps(state, sort_keys=True, separators=(",", ":")).encode()
            replay = json.dumps(second[scenario], sort_keys=True, separators=(",", ":")).encode()
            assert hashlib.sha256(original).digest() == hashlib.sha256(replay).digest(), scenario

    check_stopped(fast)
    check_stopped(slow)
