#!/usr/bin/env python3
"""Live viewer for a running ninefold host.

Boots its own headless host (or attaches with --attach) and repaints the state every
tick. Keys go through a second loop: `1..9` plays a hand card at that index, `e` ends
the turn, `q` quits.

  python3 tools/watch.py --seed LIVE-1
  python3 tools/watch.py --attach 8770
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import select
import socket
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Conn:
    def __init__(self, port: int):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.sock.settimeout(20)
        self.reader = self.sock.makefile("r", encoding="utf-8")

    def call(self, **payload):
        self.sock.sendall((json.dumps(payload) + "\n").encode())
        return json.loads(self.reader.readline())


def bar(value: int, maximum: int, width: int = 20) -> str:
    if maximum <= 0:
        return " " * width
    filled = max(0, min(width, round(width * value / maximum)))
    return "█" * filled + "·" * (width - filled)


def render(state: dict) -> str:
    out = ["\x1b[H\x1b[2J"]
    out.append(f"seed={state.get('seedInput')} ({state.get('seed')})  floor={state.get('floor')}  "
               f"room={state.get('roomType')}  combat={state.get('inCombat')}  "
               f"canAct={state.get('canAct')}\n")
    player = state.get("player") or {}
    out.append(f"player {player.get('name')}  hp {player.get('hp')}/{player.get('maxHp')} "
               f"[{bar(player.get('hp', 0), player.get('maxHp', 1))}]  block {player.get('block')}\n")
    out.append(f"energy {player.get('energy')}/{player.get('maxEnergy')}  gold {player.get('gold')}  "
               f"draw {player.get('draw')}  discard {player.get('discard')}\n")
    powers = ", ".join(f"{p['id']}:{p['amount']}" for p in player.get("powers") or []) or "-"
    out.append(f"powers {powers}\n\n")

    out.append("enemies:\n")
    for i, enemy in enumerate(state.get("enemies") or []):
        intents = ",".join(
            f"{x.get('type')}{'' if 'damage' not in x else ' ' + str(x['damage']) + 'x' + str(x.get('repeats', 0))}"
            for x in enemy.get("intents") or [])
        out.append(f"  [{i}] {enemy.get('name')} hp {enemy.get('hp')}/{enemy.get('maxHp')} "
                   f"[{bar(enemy.get('hp', 0), enemy.get('maxHp', 1))}] block {enemy.get('block')} "
                   f"intent {intents or '-'} dead={enemy.get('dead')}\n")

    out.append("\nhand:\n")
    for i, card in enumerate(player.get("hand") or []):
        mark = " " if card.get("playable") else "x"
        out.append(f"  {mark}[{i}] {card.get('id')} cost={card.get('cost')} up={card.get('upgrade')}\n")

    out.append("\nkeys: 0-9 play card at that index, e end turn, r refresh, q quit\n")
    return "".join(out)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--attach", type=int)
    parser.add_argument("--seed", default="LIVE-000")
    parser.add_argument("--character", default="IRONCLAD")
    parser.add_argument("--act", default="0")
    parser.add_argument("--room", default="Monster")
    parser.add_argument("--ascension", type=int, default=0)
    parser.add_argument("--tick", type=float, default=0.6)
    args = parser.parse_args()

    proc = None
    port = args.attach
    if port is None:
        (ROOT / "runs").mkdir(parents=True, exist_ok=True)
        port = free_port()
        env = dict(os.environ)
        env.update({
            "NINEFOLD_PORT": str(port),
            "NINEFOLD_SEED": args.seed,
            "NINEFOLD_CHARACTER": args.character,
            "NINEFOLD_ACT": args.act,
            "NINEFOLD_ROOM": args.room,
            "NINEFOLD_ASCENSION": str(args.ascension),
            "XDG_DATA_HOME": str(ROOT / "userdata"),
        })
        proc = subprocess.Popen(
            [str(ROOT / "ninefold"), "--headless", "--force-steam", "off", "--bootstrap",
             "--main-pack", str(ROOT / "ninefold.npk")],
            cwd=ROOT, env=env, stdout=(ROOT / "runs" / "watch.log").open("wb"),
            stderr=subprocess.STDOUT)
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                sock = socket.create_connection(("127.0.0.1", port), timeout=2)
                sock.close()
                break
            except OSError:
                time.sleep(0.4)

    conn = Conn(port)
    try:
        while True:
            state = conn.call(cmd="state")
            print(render(state), end="", flush=True)
            ready, _, _ = select.select([sys.stdin], [], [], args.tick)
            if not ready:
                continue
            key = sys.stdin.readline().strip()
            if not key:
                time.sleep(args.tick)
                continue
            if key == "q":
                break
            if key == "e":
                conn.call(cmd="endturn")
            elif key.isdigit():
                target = 0
                enemies = [i for i, e in enumerate(state.get("enemies") or []) if not e.get("dead")]
                if enemies:
                    target = enemies[0]
                reply = conn.call(cmd="act", index=int(key), target=target)
                if not reply.get("ok"):
                    print(f"\n{reply.get('error')}", end="", flush=True)
                    time.sleep(0.6)
    finally:
        try:
            conn.call(cmd="quit")
        except Exception:
            pass
        if proc:
            proc.wait(timeout=15)
    return 0


if __name__ == "__main__":
    sys.exit(main())
