#!/usr/bin/env python3
"""整局外部驱动：战斗→奖励(含卡牌)→地图→事件/休息→药水，跑到指定楼层。"""
import json, socket, sys, time

PORT = int(sys.argv[1]); TARGET_FLOOR = int(sys.argv[2]) if len(sys.argv) > 2 else 4
TANK = "--tank" in sys.argv

def call(**p):
    with socket.create_connection(("127.0.0.1", PORT), timeout=20) as s:
        s.sendall((json.dumps(p) + "\n").encode())
        return json.loads(s.makefile("r").readline())

def st():
    return call(cmd="state")

def wait_ready(timeout=45):
    for _ in range(timeout * 2):
        d = st()
        if (d.get("inRun") and d.get("awaiting") not in ("booting", "moving", None)
                and d.get("roomType") not in (None, "none", "?")):
            return d
        time.sleep(0.5)
    raise RuntimeError("timed out waiting for an initialized room")

def fight():
    for _ in range(600):
        d = st()
        if d.get("awaiting") in ("reward", "select", "card", "treasure") or not d.get("inCombat"):
            return d
        if not d.get("canAct"):
            time.sleep(0.1); continue
        p = d["player"]; hand = p["hand"]
        energy = p["energy"]
        affordable = [j for j, c in enumerate(hand) if c["playable"] and 0 <= c["cost"] <= energy]
        powers = [j for j in affordable if hand[j].get("type") == "Power"]
        attacks = [j for j in affordable if hand[j].get("type") == "Attack"]
        skills = [j for j in affordable if hand[j].get("type") == "Skill"]
        hurt = p["hp"] < 0.5 * p["maxHp"]
        if hurt and skills:
            pick = skills[0]
        elif powers and p["turn"] <= 2:
            pick = powers[0]
        else:
            pick = (attacks or skills or powers or affordable or [None])[0]
        enemies = d.get("enemies") or []
        potions = [i for i, x in enumerate(d.get("potions") or []) if x]
        if potions and p["hp"] < 0.6 * p["maxHp"]:
            tgt = min(range(len(enemies)), key=lambda i: enemies[i]["hp"]) if enemies else 0
            if call(cmd="potion.use", slot=potions[0], target=tgt).get("ok"):
                time.sleep(0.3)
                continue
        target = min(range(len(enemies)), key=lambda i: enemies[i]["hp"]) if enemies else 0
        call(cmd="endturn" if pick is None else "act", **({} if pick is None else {"index": pick, "target": target}))
    return st()

def resolve_rewards():
    for _ in range(20):
        d = call(cmd="reward.list")
        if not d.get("ok"):
            return
        rewards = d.get("rewards") or []
        pending = [r for r in rewards if not r["taken"]]
        if not pending:
            print("  skip remaining"); call(cmd="reward.skip"); return
        r = pending[0]
        print("  take", r["type"], r["index"])
        call(cmd="reward.take", index=r["index"])
        time.sleep(0.8)
        if r["type"] == "CardReward":
            cards = call(cmd="reward.list").get("cardOptions") or []
            if cards:
                print("  card", cards[0]); call(cmd="card.take", index=0)
                time.sleep(0.8)

def resolve_select():
    d = call(cmd="select.list")
    cards = d.get("cards") or []
    if not cards:
        return
    need = max(1, int(d.get("min") or 1))
    need = min(need, len(cards))
    picks = list(range(need))
    print("  select", d.get("prompt") or d.get("screen"), "->", picks)
    if need == 1:
        call(cmd="select.take", index=picks[0])
    else:
        call(cmd="select.take", indices=picks)
    time.sleep(0.8)

buff_done = False

last = {}
print("== boot awaiting", wait_ready().get("awaiting"))
for _ in range(1200):
    d = st(); aw = d.get("awaiting"); floor = d.get("floor") or 0
    p0 = d.get("player") or {}
    if TANK and p0 and (p0.get("hp") or 0) < 150 and aw not in ("booting", "moving", "gameover"):
        call(cmd="player.buff", hp=300, maxHp=300)
    if floor >= TARGET_FLOOR and aw == "map":
        print("== reached target floor", floor); break
    if aw == "select":
        resolve_select(); continue
    if aw == "reward":
        resolve_rewards(); time.sleep(1.0); continue
    if aw == "card":
        d2 = call(cmd="reward.list")
        cards = d2.get("cardOptions") or []
        if cards: print("  card-only", cards[0]); call(cmd="card.take", index=0)
        time.sleep(0.8); continue
    if aw == "event":
        ev = call(cmd="event.list")
        opts = [o for o in ev.get("options", []) if not o["locked"]]
        pick = (opts or [{"index": 0}])[0]["index"]
        if pick != last.get("event"):
            print("  event", ev.get("event"), "choose", pick)
            last["event"] = pick
        call(cmd="event.choose", index=pick)
        time.sleep(1.2); continue
    if aw == "rest":
        opts = [o for o in call(cmd="rest.list").get("options", []) if o["enabled"]]
        if opts:
            print("  rest", opts[0]["id"]); call(cmd="rest.choose", index=opts[0]["index"])
        time.sleep(1.2); continue
    if aw == "shop":
        shop = call(cmd="shop.list")
        entries = [e for e in shop.get("entries") or [] if e["stocked"] and e["affordable"]]
        if entries:
            pick = entries[0]
            print("  shop buy", pick["kind"], pick["id"], pick["cost"])
            call(cmd="shop.buy", index=pick["index"])
        else:
            print("  shop empty/expensive -> leave")
            result = call(cmd="shop.leave")
            if not result.get("ok"):
                raise RuntimeError(f"shop.leave failed: {result}")
        time.sleep(1.2); continue
    if aw == "treasure":
        print("  treasure open")
        call(cmd="treasure.open")
        time.sleep(1.2); continue
    if aw == "act":
        print("== act clear, proceeding")
        call(cmd="act.proceed")
        time.sleep(4.0); continue
    if aw == "gameover":
        d2 = st()
        print("== run over: hp", (d2.get("player") or {}).get("hp"), "floor", d2.get("floor"))
        break
    if aw in ("booting", "moving"):
        time.sleep(0.3); continue
    if aw == "map":
        if TANK and not buff_done:
            buff_done = True
            print("== tank buff", call(cmd="player.buff", hp=250, maxHp=250, gold=900))
        pts = call(cmd="map.list").get("points") or []
        if pts:
            choice = next((p for p in pts if p["type"] == "RestSite"), pts[0])
            print("  map ->", choice["type"], choice["col"], choice["row"])
            call(cmd="map.go", col=choice["col"], row=choice["row"])
        time.sleep(3.5); continue
    if d.get("inCombat"):
        fight(); continue
    pts = call(cmd="map.list").get("points") or []
    if pts:
        choice = next((p for p in pts if p["type"] == "RestSite"), pts[0])
        print("  map(fallback) ->", choice["type"], choice["col"], choice["row"])
        call(cmd="map.go", col=choice["col"], row=choice["row"])
        time.sleep(1.2); continue
    time.sleep(0.1)

d = st()
print("== end floor", d.get("floor"), "awaiting", d.get("awaiting"), "hp", (d.get("player") or {}).get("hp"), "gold", (d.get("player") or {}).get("gold"))
