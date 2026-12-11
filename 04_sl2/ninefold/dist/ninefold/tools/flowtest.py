#!/usr/bin/env python3
"""验证首场战斗、奖励和地图推进，也可单独检查其他房间。"""
import json
import os
import socket
import sys
import time

PORT = int(sys.argv[1])
MODE = sys.argv[2] if len(sys.argv) > 2 else "combat"
TEST_PID = os.environ.get("NINEFOLD_TEST_PID")
SETTLEMENT = ("reward", "card", "act", "gameover")

def call(**p):
    with socket.create_connection(("127.0.0.1", PORT), timeout=15) as s, s.makefile("r") as reader:
        s.sendall((json.dumps(p) + "\n").encode())
        reply = reader.readline()
        if not reply:
            raise ConnectionError("headless closed the connection")
        return json.loads(reply)

def checked(cmd, **params):
    result = call(cmd=cmd, **params)
    if result.get("ok") is not True:
        raise RuntimeError(f"{cmd} failed: {result}")
    return result

def state():
    return checked("state")

def wait_state(predicate, description, timeout=45):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        if TEST_PID:
            os.kill(int(TEST_PID), 0)
        try:
            last = state()
        except OSError:
            time.sleep(0.25)
            continue
        if predicate(last):
            return last
        time.sleep(0.25)
    raise RuntimeError(f"timed out waiting for {description}: {last}")

def wait_ready(timeout=45):
    return wait_state(
        lambda d: d.get("inRun")
        and d.get("awaiting") not in ("booting", "moving", None)
        and d.get("roomType") not in (None, "none", "?")
        and (MODE != "combat" or d.get("inCombat") or d.get("awaiting") in SETTLEMENT),
        "an initialized room", timeout,
    )

def fight(max_steps=250):
    saw_potion_during_transition = False
    for _ in range(max_steps):
        st = state()
        if st.get("awaiting") in SETTLEMENT:
            assert saw_potion_during_transition, "no combat transition sampled with potion"
            assert "FIRE_POTION" in st["potions"], st["potions"]
            return st
        if st.get("canAct"):
            p = st["player"]
            affordable = [i for i, c in enumerate(p["hand"]) if c["playable"] and 0 <= c["cost"] <= p["energy"]]
            attacks = [i for i in affordable if p["hand"][i]["type"] == "Attack"]
            pick = (attacks or affordable or [None])[0]
            if pick is None:
                call(cmd="endturn")
            else:
                call(cmd="act", index=pick, target=0)

        deadline = time.monotonic() + 0.2
        while time.monotonic() < deadline:
            obs = checked("observe")
            combat = obs["combat"] or {}
            if obs["awaiting"] == "none" and not combat.get("canAct"):
                assert not obs["decisionReady"] and not obs["legalActions"], obs
                if any(potion["id"] == "FIRE_POTION" for potion in obs["player"]["potions"]):
                    saw_potion_during_transition = True
            time.sleep(0.01)
    raise RuntimeError(f"combat did not settle within {max_steps} steps")

if MODE == "quit":
    if TEST_PID and checked("info")["pid"] != int(TEST_PID):
        raise RuntimeError("the RPC port belongs to another process")
    print("== quit", checked("quit"))
    sys.exit()

if TEST_PID:
    wait_state(lambda _: True, "the RPC server")
    if checked("info")["pid"] != int(TEST_PID):
        raise RuntimeError("the RPC port belongs to another process")
print("== start", json.dumps(wait_ready().get("awaiting")))
if MODE == "combat":
    checked("potion.give", id="FIRE_POTION")
    st = fight()
    print("== after fight awaiting=", st.get("awaiting"), "inCombat=", st.get("inCombat"), "hp=", st["player"]["hp"])
    listed = checked("reward.list")
    print("== reward.list", listed)
    gold = next(reward for reward in listed["rewards"] if reward["type"] == "GoldReward")
    card = next(reward for reward in listed["rewards"] if reward["type"] == "CardReward")
    print("== reward.take gold", checked("reward.take", index=gold["index"]))
    wait_state(lambda d: d["player"]["gold"] > st["player"]["gold"], "gold reward")
    print("== reward.take card", checked("reward.take", index=card["index"]))
    wait_state(lambda d: d.get("awaiting") == "card", "card reward selection")
    cards = checked("reward.list")["cardOptions"]
    if not cards:
        raise RuntimeError("card reward has no card options")
    print("== card.take", checked("card.take", index=0))
    wait_state(lambda d: len(d["player"]["masterDeck"]) > len(st["player"]["masterDeck"]), "card added to deck")
    remaining = call(cmd="reward.list")
    if remaining.get("ok"):
        print("== reward.skip", checked("reward.skip"))
    wait_state(lambda d: d.get("awaiting") == "map", "map after rewards")
    points = checked("map.list")["points"]
    print("== map.list", points)
    if not points:
        raise RuntimeError("no reachable map point after the first room")
    point = points[0]
    print("== map.go", checked("map.go", col=point["col"], row=point["row"]))
    floor = st["floor"]
    st = wait_state(
        lambda d: d.get("floor", 0) > floor and d.get("awaiting") not in ("booting", "moving", None)
        and d.get("roomType") not in (None, "none", "?"),
        "the next room",
    )
    print("== after map room=", st.get("roomType"), "awaiting=", st.get("awaiting"), "inCombat=", st.get("inCombat"))
elif MODE == "event":
    time.sleep(1.0)
    print("== event.list", json.dumps(call(cmd="event.list"), ensure_ascii=False))
    print("== event.choose 0", json.dumps(call(cmd="event.choose", index=0), ensure_ascii=False))
    time.sleep(2.0)
    print("== state", json.dumps({k: state().get(k) for k in ("awaiting", "roomType", "floor")}, ensure_ascii=False))
elif MODE == "rest":
    time.sleep(1.0)
    print("== rest.list", json.dumps(call(cmd="rest.list"), ensure_ascii=False))
    print("== rest.choose 0", json.dumps(call(cmd="rest.choose", index=0), ensure_ascii=False))
    time.sleep(2.0)
    print("== state", json.dumps({k: state().get(k) for k in ("awaiting", "roomType", "floor")}, ensure_ascii=False))
elif MODE == "shop":
    time.sleep(1.0)
    print("== awaiting", state().get("awaiting"))
    print("== shop.list", json.dumps(call(cmd="shop.list"), ensure_ascii=False))
    entries = call(cmd="shop.list").get("entries") or []
    affordable = [e for e in entries if e["stocked"] and e["affordable"]]
    if affordable:
        print("== shop.buy", json.dumps(call(cmd="shop.buy", index=affordable[0]["index"]), ensure_ascii=False))
    time.sleep(2.0)
    print("== gold", (state().get("player") or {}).get("gold"))
elif MODE == "treasure":
    time.sleep(1.0)
    print("== awaiting", state().get("awaiting"))
    print("== treasure.open", json.dumps(call(cmd="treasure.open"), ensure_ascii=False))
    time.sleep(2.5)
    print("== awaiting", state().get("awaiting"))
elif MODE == "select":
    time.sleep(1.0)
    print("== select.list", json.dumps(call(cmd="select.list"), ensure_ascii=False))
elif MODE == "multi":
    # 需要一局已在多选屏（如铁甲战士的升级奖励）时手工跑
    d = call(cmd="select.list")
    print("== select.list", json.dumps(d, ensure_ascii=False))
    n = max(1, int(d.get("min") or 1))
    picks = list(range(min(n, len(d.get("cards") or []))))
    print("== select.take", json.dumps(call(cmd="select.take", indices=picks), ensure_ascii=False))
elif MODE == "restart":
    print("== start 1", json.dumps(call(cmd="start", seed="AAAA", character="IRONCLAD", act="Act1", room="Monster", ascension=0), ensure_ascii=False))
    time.sleep(6.0)
    print("== floor", state().get("floor"))
    print("== abandon", json.dumps(call(cmd="run.abandon", runId=checked("info")["runId"]), ensure_ascii=False))
    time.sleep(2.0)
    print("== inRun", state().get("inRun"))
    print("== start 2", json.dumps(call(cmd="start", seed="BBBB", character="IRONCLAD", act="Act1", room="Monster", ascension=0), ensure_ascii=False))
    time.sleep(6.0)
    st = state()
    print("== inRun", st.get("inRun"), "seed", st.get("seed"), "floor", st.get("floor"))
elif MODE == "potion":
    print("== potion.list", json.dumps(call(cmd="potion.list"), ensure_ascii=False))
