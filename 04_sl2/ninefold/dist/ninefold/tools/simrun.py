#!/usr/bin/env python3
"""ninefold batch driver.

Boots one headless game process per seed, walks a scripted policy, and writes a
JSON-lines trace plus a digest per episode. Determinism is checked by rerunning
the same seed and comparing digests.

Usage:
  python3 tools/simrun.py --seeds 3 --policy strike-first --turns 10 --out runs/
  python3 tools/simrun.py --seeds 1 --seed-base NINEFOLD --verify 2
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import random
import socket
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Host:
    """One headless process speaking the JSON-lines protocol."""

    def __init__(self, port: int, env: dict[str, str], log: pathlib.Path):
        self.port = port
        self.log = log
        self.proc = subprocess.Popen(
            [str(ROOT / "ninefold"), "--headless", "--force-steam", "off", "--bootstrap",
             "--main-pack", str(ROOT / "ninefold.npk")],
            cwd=ROOT, env=env, stdout=log.open("wb"), stderr=subprocess.STDOUT,
        )
        self.sock: socket.socket | None = None
        self.reader = None

    def connect(self, timeout: float = 60.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"host exited early, see {self.log}")
            try:
                self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
                self.sock.settimeout(60)
                self.reader = self.sock.makefile("r", encoding="utf-8")
                return
            except OSError:
                time.sleep(0.4)
        raise RuntimeError("rpc port never opened")

    def call(self, **payload):
        self.sock.sendall((json.dumps(payload) + "\n").encode())
        line = self.reader.readline()
        if not line:
            raise RuntimeError("host closed the connection")
        return json.loads(line)

    def close(self) -> None:
        try:
            if self.sock:
                self.call(cmd="quit")
        except Exception:
            pass
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def boot_env(port: int, seed: str, character: str, act: str, room: str, ascension: int) -> dict[str, str]:
    env = dict(os.environ)
    env.update({
        "NINEFOLD_PORT": str(port),
        "NINEFOLD_SEED": seed,
        "NINEFOLD_CHARACTER": character,
        "NINEFOLD_ACT": act,
        "NINEFOLD_ROOM": room,
        "NINEFOLD_ASCENSION": str(ascension),
        "XDG_DATA_HOME": str(ROOT / "userdata"),
        "HOME": env.get("HOME", ""),
    })
    return env


def pick_action(state: dict, policy: str, rng: random.Random) -> dict:
    """Return an `act` payload or `{"cmd": "endturn"}`."""
    player = state.get("player") or {}
    hand = player.get("hand") or []
    enemies = state.get("enemies") or []
    alive = [i for i, e in enumerate(enemies) if not e.get("dead")]
    energy = player.get("energy", 0)

    if policy == "endturn":
        return {"cmd": "endturn"}

    playable = [i for i, c in enumerate(hand) if c.get("playable")]
    affordable = [i for i in playable if hand[i].get("cost", 1) <= energy]
    if affordable:
        playable = affordable
    if not playable or energy <= 0 or not alive:
        return {"cmd": "endturn"}

    if policy == "random":
        index = rng.choice(playable)
    elif policy == "attack-first":
        attacks = [i for i in playable if "STRIKE" in hand[i]["id"] or "BASH" in hand[i]["id"]]
        index = attacks[0] if attacks else playable[0]
    else:  # strike-first: prefer attacks, then anything
        attacks = [i for i in playable if hand[i]["id"].startswith("STRIKE")]
        index = attacks[0] if attacks else playable[0]

    return {"cmd": "act", "index": index, "target": alive[0]}


def episode(seed: str, args, out_dir: pathlib.Path, tag: str) -> dict:
    port = free_port()
    log = out_dir / f"{tag}.log"
    host = Host(port, boot_env(port, seed, args.character, args.act, args.room, args.ascension), log)
    digest = hashlib.sha256()
    trace_path = out_dir / f"{tag}.jsonl"
    rng = random.Random(seed)
    steps = 0
    seen_combat = False
    settled_key = None
    result = {"seed": seed, "tag": tag, "trace": str(trace_path), "log": str(log)}

    try:
        host.connect()
        info = host.call(cmd="info")
        result["characters"] = info.get("characters")

        with trace_path.open("w", encoding="utf-8") as trace:
            deadline = time.time() + args.timeout
            while steps < args.turns and time.time() < deadline:
                state = host.call(cmd="state")
                if not state.get("ok"):
                    break
                if not state.get("inRun"):
                    time.sleep(0.3)
                    continue
                trace.write(json.dumps(state, ensure_ascii=False) + "\n")

                if not state.get("inCombat"):
                    if seen_combat:
                        trace.write(json.dumps(state, ensure_ascii=False) + "\n")
                        break
                    time.sleep(0.3)
                    continue
                seen_combat = True
                if not state.get("canAct"):
                    settled_key = None
                    time.sleep(0.2)
                    continue

                # 只有连续两次采样完全一致才动手，避免在读牌/结算中途出牌
                player_view = state.get("player") or {}
                key = (player_view.get("turn"), player_view.get("energy"), player_view.get("hp"),
                       tuple(c.get("id") for c in player_view.get("hand") or []),
                       tuple(e.get("hp") for e in state.get("enemies") or []))
                if key != settled_key:
                    settled_key = key
                    time.sleep(0.2)
                    continue

                settled_key = None
                action = pick_action(state, args.policy, rng)
                digest.update(json.dumps(action, sort_keys=True, ensure_ascii=False).encode())
                reply = host.call(**action)
                trace.write(json.dumps({"action": action, "reply": reply}, ensure_ascii=False) + "\n")
                if not reply.get("ok"):
                    host.call(cmd="endturn")
                steps += 1
                time.sleep(args.delay)

            result["final"] = host.call(cmd="state")
            final_state = result["final"]
            player = final_state.get("player") or {}
            digest.update(json.dumps({
                "seed": final_state.get("seed"),
                "floor": final_state.get("floor"),
                "turn": player.get("turn"),
                "hp": player.get("hp"),
                "enemies": [e.get("hp") for e in final_state.get("enemies") or []],
            }, sort_keys=True, ensure_ascii=False).encode())
    finally:
        host.close()

    result["steps"] = steps
    result["digest"] = digest.hexdigest()
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, default=1)
    parser.add_argument("--seed-base", default="NINEFOLD")
    parser.add_argument("--character", default="IRONCLAD")
    parser.add_argument("--act", default="0")
    parser.add_argument("--room", default="Monster")
    parser.add_argument("--ascension", type=int, default=0)
    parser.add_argument("--policy", default="strike-first", choices=["strike-first", "attack-first", "random", "endturn"])
    parser.add_argument("--turns", type=int, default=10)
    parser.add_argument("--delay", type=float, default=0.25)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--verify", type=int, default=1, help="rerun each seed N times to compare digests")
    parser.add_argument("--out", default="runs")
    args = parser.parse_args()

    out_dir = (ROOT / args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    report = []

    for i in range(args.seeds):
        seed = f"{args.seed_base}-{i:03d}"
        digests = []
        for attempt in range(max(1, args.verify)):
            tag = f"{seed}-r{attempt}"
            print(f"[simrun] {tag} policy={args.policy}", flush=True)
            try:
                res = episode(seed, args, out_dir, tag)
            except Exception as exc:  # noqa: BLE001
                print(f"[simrun] {tag} failed: {exc}", flush=True)
                report.append({"seed": seed, "tag": tag, "error": str(exc)})
                continue
            digests.append(res["digest"])
            report.append(res)
        if len(digests) > 1:
            same = len(set(digests)) == 1
            print(f"[simrun] {seed} deterministic={same} {digests}", flush=True)

    summary = out_dir / "summary.json"
    summary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[simrun] wrote {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
