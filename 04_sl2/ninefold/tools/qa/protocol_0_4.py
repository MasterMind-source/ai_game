#!/usr/bin/env python3
"""Headless live contract tests using a writable copy of the Phase 0.5 template."""
import argparse
import concurrent.futures
import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
DIST = ROOT / "ninefold/dist/ninefold"
TEMPLATE = ROOT / "data/userdata.template"
READY = "[ninefold] READY "
OK = {"committed", "canceled", "failed", "selection_opened"}


def expect(reply, **values):
    assert all(reply.get(key) == value for key, value in values.items()), (values, reply)
    return reply


def poll(probe, predicate, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = probe()
        if predicate(result):
            return result
        time.sleep(0.04)
    if isinstance(result, dict) and "player" in result:
        result = {key: result.get(key) for key in (
            "hostPhase", "awaiting", "room", "decisionSeq", "decisionReady",
            "combat", "legalActions", "selectionScope", "pendingParentActionSeq", "terminal")}
    raise AssertionError(f"Polling timed out at {result}")


class Host:
    def __init__(self, ready):
        self.seq = 0
        self.ready = ready
        self.run_id = None

    @contextlib.contextmanager
    def connect(self):
        with socket.create_connection(("127.0.0.1", self.ready["port"]), timeout=15) as peer:
            with peer.makefile("r", encoding="utf-8") as lines:
                yield peer, lines

    def send(self, *requests):
        with self.connect() as (peer, lines):
            peer.sendall("".join(json.dumps(request) + "\n" for request in requests).encode())
            return [json.loads(lines.readline()) for _ in requests]

    def call(self, cmd, **fields):
        return self.send(dict(cmd=cmd, **fields))[0]

    def checked(self, cmd, **fields):
        return expect(self.call(cmd, **fields), ok=True)

    def observe(self, audit=False):
        return self.checked("observe", includeAudit=audit)

    def decision(self, awaiting=None, audit=False, predicate=lambda _: True):
        return poll(lambda: self.observe(audit), lambda obs:
                    (obs["decisionReady"] or obs["terminal"] is not None)
                    and (awaiting is None or obs["awaiting"] == awaiting) and predicate(obs))

    def start(self, **changes):
        poll(lambda: self.checked("info"), lambda info: info["hostPhase"] == "menu_ready")
        config = dict(character="IRONCLAD", act="OVERGROWTH", seed="FLOWTEST", ascension=0)
        config.update(changes)
        expect(self.call("start", **config), ok=True, hostPhase="starting")
        expect(self.call("start", **config), ok=True)
        expect(self.call("start", **(config | {"seed": "CONFLICT"})), code="ERR_START_IN_PROGRESS")
        obs = self.decision()
        self.run_id = obs["runId"]
        return obs

    def payload(self, obs, action=None, **parameters):
        self.seq += 1
        request = dict(cmd="submit", runId=obs["runId"], decisionSeq=obs["decisionSeq"],
                       observationVersion=obs["observationVersion"], actionSeq=self.seq)
        if action is not None:
            request.update(actionId=action["actionId"], handle=action["handle"])
        return request | parameters

    def settle(self, seq, status=None):
        return poll(lambda: self.checked("action.status", runId=self.run_id, actionSeq=seq),
                    lambda reply: reply["status"] == status if status else reply["status"] in OK)

    def submit(self, obs, action=None, **parameters):
        request = self.payload(obs, action, **parameters)
        expect(self.send(request)[0], ok=True, status="accepted")
        return request["actionSeq"], self.settle(request["actionSeq"])

    def act(self, obs, kind, condition=lambda _: True, status="committed"):
        action = next(a for a in obs["legalActions"] if a["kind"] == kind and condition(a["params"]))
        seq, reply = self.submit(obs, action)
        expect(reply, status=status)
        return seq


@contextlib.contextmanager
def launch(log_dir, label, *, bootstrap=False, strict=True, room="Monster", character="IRONCLAD", probe=False):
    with tempfile.TemporaryDirectory(prefix="ninefold-contract-") as tmp:
        sandbox = Path(tmp)
        data = sandbox / "data"
        shutil.copytree(TEMPLATE, data)
        for path in [data, *data.rglob("*")]:
            path.chmod(0o700 if path.is_dir() else 0o600)
        env = {key: value for key, value in os.environ.items() if not key.startswith("NINEFOLD_")}
        env.update(XDG_DATA_HOME=str(data), XDG_CACHE_HOME=str(sandbox / "cache"),
                   XDG_CONFIG_HOME=str(sandbox / "config"), NINEFOLD_PORT="0",
                   NINEFOLD_LAUNCH_ID=label, NINEFOLD_AUTOSTART="0", NINEFOLD_UNLOCK_ALL="0",
                   NINEFOLD_STRICT_PROTOCOL="1" if strict else "0", NINEFOLD_ROOM=room,
                   NINEFOLD_SEED="FLOWTEST", NINEFOLD_CHARACTER=character)
        if probe:
            env["NINEFOLD_DETERMINISM_PROBE"] = "1"
        args = ["./ninefold", "--headless", "--force-steam", "off", "--main-pack", str(DIST / "ninefold.npk")]
        if bootstrap:
            args.append("--bootstrap")
        log = log_dir / f"{label}.log"
        with log.open("w") as out, subprocess.Popen(args, cwd=DIST, env=env, stdout=out, stderr=subprocess.STDOUT) as process:
            host = None
            try:
                def read_ready():
                    assert process.poll() is None, (process.returncode, log)
                    lines = [line.split(READY, 1)[1] for line in log.read_text(errors="replace").splitlines()
                             if READY in line]
                    assert len(lines) <= 1, lines
                    return json.loads(lines[0]) if lines else None
                ready = poll(read_ready, bool)
                expect(ready, pid=process.pid, launchId=label, protocol="0.4")
                assert ready["port"] > 0
                host = Host(ready)
                info = host.checked("hello")
                expect(info, **ready, product="Ninefold Echoes", version="0.4.4",
                       platform="linux", launchMode="bootstrap" if bootstrap else "rpc")
                assert Path(info["userDataDir"]).resolve() == data / "SlayTheSpire2", info
                assert {"FOOL", "IRONCLAD", "SILENT"} <= set(info["characters"])
                assert set(info["acts"]) == {"OVERGROWTH", "HIVE", "GLORY", "UNDERDOCKS"}
                assert {"timeScale", "fastMode", "windowMode", "hostPhase"} <= info.keys()
                yield host
            finally:
                if process.poll() is None and host is not None:
                    with contextlib.suppress(OSError, ValueError, AssertionError):
                        host.checked("quit")
                try:
                    process.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


def choose_attack(obs):
    attacks = {"STRIKE_IRONCLAD", "STRIKE_SILENT", "BASH", "NEUTRALIZE"}
    return next((a for a in obs["legalActions"] if a["kind"] == "play_card"
                 and a["params"]["cardId"] in attacks), None)


def trace(logs, scale):
    label = f"trace-{scale}"
    with launch(logs, label, bootstrap=True) as host:
        expect(host.call("start"), code="ERR_START_OWNER_MISMATCH")
        for command in ("player.buff", "room.enter", "potion.give", "act", "select.take", "map.go", "unlock.all", "state"):
            expect(host.call(command), code="ERR_DEBUG_DISABLED")
        public = host.decision()
        audited = host.decision(audit=True)
        assert public["observationVersion"] == audited["observationVersion"]
        assert public["legalActions"] == audited["legalActions"]
        assert "audit" not in public and "ordered" not in public["player"]["drawPile"]
        draw = audited["player"]["drawPile"]
        assert len(draw["ordered"]) == draw["count"] == sum(card["count"] for card in draw["composition"])
        assert len(audited["audit"]["rng"]) >= 16
        assert any(re.search(r"[\u3400-\u9fff]", c["renderedDesc"]) for c in public["player"]["hand"])
        assert public["combat"]["canEndTurn"] and not public["combat"]["readyToEndTurn"]
        assert all(enemy["targetIndex"] is not None for enemy in public["enemies"] if enemy["hittable"])

        expect(host.call("speed.set", runId=host.run_id, scale=3.0), code="ERR_INVALID_SPEED")
        expect(host.checked("speed.set", runId=host.run_id, scale=scale), scale=scale, appliedAtDecisionSeq=public["decisionSeq"])
        obs = host.decision(audit=True)
        digests = [obs["audit"]["canonicalDigest"]]
        action = choose_attack(obs)
        stale = host.payload(obs, action, observationVersion=obs["observationVersion"] - 1)
        expect(host.send(stale)[0], code="ERR_STALE_OBSERVATION")
        requests = [host.payload(obs, action) for _ in range(2)]
        # Two TCP streams send before either receives the corresponding ACK.
        with host.connect() as (first, first_lines), host.connect() as (second, second_lines):
            for peer, request in zip((first, second), requests):
                peer.sendall((json.dumps(request) + "\n").encode())
            responses = [json.loads(lines.readline()) for lines in (first_lines, second_lines)]
        accepted = [i for i, res in enumerate(responses) if res.get("status") == "accepted"]
        assert len(accepted) == 1, responses
        expect(responses[1 - accepted[0]], code="ERR_DECISION_OCCUPIED")
        request = requests[accepted[0]]
        expect(host.settle(request["actionSeq"]), status="committed")
        expect(host.send(request)[0], status="committed", actionSeq=request["actionSeq"])
        expect(host.send(request | {"handle": "changed"})[0], code="ERR_IDEMPOTENCY_CONFLICT")
        obs = host.decision(audit=True)
        assert len(obs["player"]["hand"]) == len(public["player"]["hand"]) - 1
        digests.append(obs["audit"]["canonicalDigest"])
        while obs["awaiting"] == "none" and len(digests) < 40:
            action = choose_attack(obs)
            if action is None:
                host.act(obs, "end_turn")
            else:
                expect(host.submit(obs, action)[1], status="committed")
            obs = host.decision(audit=True)
            digests.append(obs["audit"]["canonicalDigest"])
        assert obs["awaiting"] == "reward", obs["awaiting"]

        parent = host.act(obs, "reward_take", lambda p: p["type"] == "CardReward", status="selection_opened")
        obs = host.decision("card", audit=True)
        assert obs["pendingParentActionSeq"] == parent
        assert any(re.search(r"[\u3400-\u9fff]", a["params"]["renderedDesc"])
                   for a in obs["legalActions"] if a["kind"] == "card_take")
        digests.append(obs["audit"]["canonicalDigest"])
        host.act(obs, "card_take")
        expect(host.settle(parent, "committed"), status="committed")
        obs = host.decision(audit=True)
        digests.append(obs["audit"]["canonicalDigest"])
        host.act(obs, "reward_skip")
        obs = host.decision("map", audit=True)
        repeat = host.decision("map", audit=True)
        assert repeat["audit"] == obs["audit"] and repeat["observationVersion"] == obs["observationVersion"]
        digests.append(obs["audit"]["canonicalDigest"])
        terminal = host.checked("run.abandon", runId=host.run_id)["terminal"]
        expect(terminal, outcome="abandoned", ascension=0)
        expect(host.observe(), hostPhase="ended", terminal=terminal)
        expect(host.observe(), hostPhase="ended", terminal=terminal)
        expect(host.checked("info"), timeScale=1.0)
        print(f"PASS FLOWTEST at {scale}x, {len(digests)} decisions", flush=True)
        return digests


def selections(logs):
    with launch(logs, "hand-confirm") as host:
        poll(lambda: host.checked("hello"), lambda info: info["hostPhase"] == "menu_ready")
        for key, invalid in (("character", "BOGUS"), ("act", "BOGUS"), ("ascension", 11), ("startRoomMode", "BOGUS")):
            config = dict(character="IRONCLAD", act="GLORY", ascension=0)
            expect(host.call("start", **(config | {key: invalid})), code="ERR_INVALID_ACTION", message=f"Invalid {key}")
        obs = host.start(character="SILENT", startRoomMode="Monster")
        for _ in range(6):
            if any(a["kind"] == "play_card" and a["params"]["cardId"] == "SURVIVOR" for a in obs["legalActions"]):
                break
            host.act(obs, "end_turn")
            obs = host.decision("none")
        parent = host.act(obs, "play_card", lambda p: p["cardId"] == "SURVIVOR", status="selection_opened")
        obs = host.decision("select")
        assert obs["pendingParentActionSeq"] == parent
        scope = expect(obs["selectionScope"], screen="NPlayerHand", min=1, max=1)
        expect(host.call("speed.set", runId=host.run_id, scale=1.5), code="ERR_BUSY_SPEED_CHANGE")
        for invalid in ([0, 0], [len(scope["candidates"])], []):
            req = host.payload(obs, selection=dict(selectionId=scope["selectionId"], mode="take", indices=invalid))
            expect(host.send(req)[0], code="ERR_INVALID_ACTION")
        host.submit(obs, selection=dict(selectionId=scope["selectionId"], mode="take", indices=[0]))
        expect(host.settle(parent, "committed"), status="committed")
        assert host.decision()["pendingParentActionSeq"] is None
        print("PASS native SURVIVOR discard confirmation", flush=True)
    with launch(logs, "shop-cancel") as host:
        obs = host.start(startRoomMode="Shop")
        assert obs["awaiting"] == "shop", obs["awaiting"]
        gold, deck = (obs["player"][key] for key in ("gold", "masterDeck"))
        parent = host.act(obs, "shop_buy", lambda p: p["id"] == "MerchantCardRemovalEntry", status="selection_opened")
        obs = host.decision("select")
        assert obs["pendingParentActionSeq"] == parent
        scope = expect(obs["selectionScope"], cancelable=True)
        seq, reply = host.submit(obs, selection=dict(selectionId=scope["selectionId"], mode="cancel"))
        expect(reply, status="canceled", actionSeq=seq)
        expect(host.settle(parent, "canceled"), status="canceled")
        obs = host.decision("shop")
        expect(obs["player"], gold=gold, masterDeck=deck)
        assert any(a["kind"] == "shop_buy" and a["params"]["id"] == "MerchantCardRemovalEntry" for a in obs["legalActions"])
        print("PASS native merchant removal cancellation", flush=True)
    with launch(logs, "unassigned") as host:
        obs = host.start()
        expect(obs["effectiveConfig"], startRoomMode="Unassigned", ascension=0)
        assert obs["awaiting"] == "event", obs["awaiting"]
        host.act(obs, "event_choose", status="selection_opened")
        obs = host.decision("select")
        scope = obs["selectionScope"]
        expect(host.submit(obs, selection=dict(selectionId=scope["selectionId"], mode="take", indices=[0]))[1],
               status="committed")
        obs = host.decision("event")
        host.act(obs, "event_choose", lambda p: p["proceed"])
        obs = host.decision("map")
        host.act(obs, "map_go")
        host.decision("none")
        print("PASS standard Unassigned opening and native map travel", flush=True)


def treasure(logs):
    with launch(logs, "treasure") as host:
        obs = host.start(startRoomMode="Treasure")
        assert obs["awaiting"] == "treasure", obs["awaiting"]
        host.act(obs, "treasure_open")
        obs = host.decision("reward")
        relic = next(a["params"]["relic"] for a in obs["legalActions"] if a["kind"] == "reward_take")
        host.act(obs, "reward_take", lambda p: p.get("relic") == relic)
        obs = host.decision("map")
        assert relic in {item["id"] for item in obs["player"]["relics"]}
        print("PASS native treasure open and relic claim", flush=True)


def defeat(logs):
    with launch(logs, "defeat") as host:
        obs = host.start(startRoomMode="Monster")
        for _ in range(30):
            if obs["hostPhase"] == "ended":
                break
            host.act(obs, "end_turn")
            obs = host.decision()
        expect(obs["terminal"], outcome="defeat", hpBeforeKill=0, bossesDefeated=0)
        expect(host.observe(), terminal=obs["terminal"])
        print("PASS native defeat terminal", flush=True)


def a10(logs, victory):
    outcome = "victory" if victory else "defeat"
    with launch(logs, f"a10-{outcome}", strict=False) as host:
        obs = host.start(startRoomMode="Boss", ascension=10, seed="FLOWTEST")
        expect(obs["effectiveConfig"], ascension=10)

        def beat(obs):
            while obs["combat"] is not None:
                attacked = False
                for _ in range(8):
                    host.checked("player.buff", enemyHp=1, energy=30, hp=500, maxHp=500)
                    obs = host.decision()
                    action = choose_attack(obs)
                    if action:
                        expect(host.submit(obs, action)[1], status="committed")
                        attacked = True
                        break
                    host.act(obs, "end_turn")
                    obs = host.decision()
                assert attacked, obs["combat"]
                obs = host.decision()
            return obs

        def clear_selection(obs):
            scope = obs["selectionScope"]
            indices = list(range(scope["min"]))
            expect(host.submit(obs, selection=dict(selectionId=scope["selectionId"],
                                                    mode="take", indices=indices))[1], status="committed")

        # The first two acts use isolated debug boss rooms. Both final bosses are reached by normal map travel.
        for act in range(2):
            if act:
                host.checked("room.enter", room="Boss")
                obs = host.decision("none", predicate=lambda state: state["roomType"] == "Boss")
            host.checked("speed.set", runId=host.run_id, scale=2.0)
            obs = beat(obs)
            if obs["awaiting"] == "reward":
                host.act(obs, "reward_skip")
                obs = host.decision()
            host.checked("act.proceed")
            obs = host.decision(predicate=lambda state: state.get("actIndex") == act + 1)
        print(f"A10 {outcome}: entered final act", flush=True)

        first = None
        second = None
        for _ in range(150):
            if obs["awaiting"] == "none":
                if obs["roomType"] == "Boss":
                    if first is None:
                        first = (obs["encounterId"], obs["mapCoord"])
                    elif obs["mapCoord"] != first[1]:
                        second = obs["encounterId"]
                        assert second != first[0]
                        if not victory:
                            for _ in range(7):
                                if obs["terminal"]:
                                    break
                                # Use the native enemy-turn defeat path with a 1 HP fixture.
                                host.checked("player.buff", hp=1)
                                obs = host.decision()
                                host.act(obs, "end_turn")
                                obs = host.decision()
                            expect(obs["terminal"], outcome="defeat", ascension=10, hpBeforeKill=0)
                            assert first[0] in obs["terminal"]["defeatedBossIds"], obs["terminal"]
                            assert second not in obs["terminal"]["defeatedBossIds"]
                            break
                obs = beat(obs)
            elif obs["awaiting"] == "select":
                clear_selection(obs)
            elif obs["awaiting"] == "event":
                host.submit(obs, next(a for a in obs["legalActions"] if a["kind"] == "event_choose"))
            elif obs["awaiting"] == "shop":
                host.act(obs, "shop_leave")
            elif obs["awaiting"] == "rest":
                host.submit(obs, next(a for a in obs["legalActions"] if a["kind"] == "rest_choose"))
            elif obs["awaiting"] == "treasure":
                host.act(obs, "treasure_open")
            elif obs["awaiting"] == "reward":
                host.act(obs, "reward_skip")
            elif obs["awaiting"] == "map":
                choices = [a for a in obs["legalActions"] if a["kind"] == "map_go"]
                if first and obs["mapCoord"] == first[1]:
                    assert len(choices) == 1 and choices[0]["params"]["type"] == "Boss", choices
                    assert all(a["kind"] != "act_proceed" for a in obs["legalActions"])
                priority = {"Shop": 0, "RestSite": 1, "Monster": 2, "Boss": 3, "Elite": 4, "Unknown": 5, "Treasure": 6}
                chosen = min(choices, key=lambda a: priority.get(a["params"]["type"], 10))
                expect(host.submit(obs, chosen)[1], status="committed")
            elif obs["awaiting"] == "act":
                assert first is not None and second is not None
                host.act(obs, "act_proceed")
            elif obs["awaiting"] == "gameover":
                break
            else:
                raise AssertionError(obs)
            obs = host.decision()
        terminal = expect(obs["terminal"], outcome=outcome, ascension=10)
        assert terminal["bossesDefeated"] == (4 if victory else 3), terminal
        if victory:
            assert terminal["hpBeforeKill"] > 0, terminal
            assert terminal["defeatedBossIds"][-2:] == [first[0], second], terminal
        expect(host.observe(), hostPhase="ended", terminal=terminal)
        expect(host.checked("info"), timeScale=1.0)
        print(f"PASS A10 second Boss {outcome}, terminal={terminal['bossesDefeated']} bosses / {terminal['hpBeforeKill']} HP", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--logs", type=Path)
    parser.add_argument("--a10-only", action="store_true")
    args = parser.parse_args()
    logs = args.logs or Path(tempfile.mkdtemp(prefix="ninefold-protocol-0.4-"))
    logs.mkdir(exist_ok=True, parents=True)
    print(f"Headless logs: {logs}", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        if args.a10_only:
            for job in [pool.submit(a10, logs, victory) for victory in (True, False)]:
                job.result()
            return
        jobs = [pool.submit(trace, logs, scale) for scale in (1.0, 1.5, 2.0)]
        other = [pool.submit(test, logs) for test in (selections, defeat, treasure)]
        traces = [job.result() for job in jobs]
        assert traces[0] == traces[1] == traces[2], traces
        print("PASS identical canonical digests across 1.0x, 1.5x, and 2.0x", flush=True)
        for job in other:
            job.result()


if __name__ == "__main__":
    main()
