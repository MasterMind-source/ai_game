import json
import time

import pytest

from balatro_arena.agents import Agent, AgentDecision, public_view
from balatro_arena.agents.replay import ReplayAgent
from balatro_arena.rpc import HostConfig, RPCError, launch
from balatro_arena.rpc.config import ROOT
from balatro_arena.runner import IDENTITY_FIELDS, RunOrchestrator
from balatro_arena.trace import ReplayDrift
from test_phase05_runtime import active, check_stopped

# Fixtures instrument only a disposable copy of the packaged host. The native
# event queue, callbacks, scoring, transitions and overlays still execute.
FIXTURE = r"""
local fixture = %s
local start, set_blind, shop = Game.start_run, Blind.set_blind, Game.update_shop
local create_shop_card, native_draw = create_card_for_shop, Game.draw

function Game:draw()
    assert(not G.FIXTURE_BROKEN_DRAW, 'partial native state cannot be drawn')
    native_draw(self)
end

function create_card_for_shop(area)
    if fixture == 'shop' and #area.cards == 2 then
        local card = create_card('Planet', area, nil, nil, nil, nil, 'c_pluto')
        create_shop_card_ui(card)
        card:start_materialize()
        return card
    end
    return create_shop_card(area)
end

local function own(key, area)
    local card = create_card(G.P_CENTERS[key].set, area, nil, nil, nil, nil, key)
    card:add_to_deck()
    area:emplace(card)
end

function Game:start_run(args)
    start(self, args)
    local resets = G.GAME.round_resets
    if fixture == 'shop' then
        G.GAME.dollars = 100
        own('j_joker', G.jokers)
        own('j_greedy_joker', G.jokers)
        own('c_pluto', G.consumeables)
        own('c_hermit', G.consumeables)
        G.GAME.shop.joker_max = 3
        G.jokers.cards[1]:set_eternal(true)
        resets.blind_tags.Big = 'tag_charm'
    elseif fixture == 'pack_variants' then
        resets.blind_tags.Small, resets.blind_tags.Big = 'tag_meteor', 'tag_ethereal'
    elseif fixture == 'fault' then
        G.FUNCS.select_blind = function()
            G.GAME.dollars = G.GAME.dollars - 1
            G.FIXTURE_BROKEN_DRAW = true
            error('fixture fault after changing dollars')
        end
    elseif fixture == 'bones' then
        own('j_mr_bones', G.jokers)
        resets.hands = 1
        G.GAME.current_round.hands_left = 1
    elseif fixture == 'zero' then
        G.hand.config.card_limit = 0
    elseif fixture ~= 'plain' then
        resets.blind_states.Small, resets.blind_states.Big = 'Hide', 'Hide'
        resets.blind_choices.Boss = ({
            bell = 'bl_final_bell', psychic = 'bl_psychic', eye = 'bl_eye',
            mouth = 'bl_mouth', fish = 'bl_fish', house = 'bl_house',
            boss_defeat = 'bl_hook', victory = 'bl_hook', endless = 'bl_hook'
        })[fixture]
        if fixture == 'boss_defeat' or fixture == 'victory' or fixture == 'endless' then
            resets.ante, resets.blind_ante = G.GAME.win_ante, G.GAME.win_ante
        end
        if fixture == 'boss_defeat' then
            resets.hands, G.GAME.current_round.hands_left = 1, 1
        end
    end
end

function Blind:set_blind(blind, reset, silent)
    set_blind(self, blind, reset, silent)
    if not blind then return end
    if fixture == 'shop' or fixture == 'victory' or
        (fixture == 'endless' and G.GAME.round_resets.ante == G.GAME.win_ante) then
        self.chips = 1
    elseif fixture == 'bones' then
        self.chips, G.GAME.chips = 100, 25
    elseif fixture == 'eye' then
        self.hands['High Card'] = true
    elseif fixture == 'mouth' then
        self.only_hand = 'Pair'
    elseif fixture == 'endless' then
        G.GAME.current_round.hands_left = 1
    end
end

function Game:update_shop(dt)
    if fixture == 'shop' and not G.STATE_COMPLETE and not G.shop then
        G.GAME.current_round.used_packs = {'p_buffoon_mega_1', 'p_standard_normal_1'}
    end
    shop(self, dt)
end
"""


def fixture_host(tmp_path, name):
    # Copy just the entry point and link the other immutable build inputs.
    stage = tmp_path / "game"
    stage.mkdir()
    source = ROOT / "build/arena_src"
    for item in source.iterdir():
        if item.name != "main.lua":
            (stage / item.name).symlink_to(item, target_is_directory=item.is_dir())
    (stage / "main.lua").write_text(
        (source / "main.lua").read_text() + (FIXTURE % json.dumps(name))
    )
    return HostConfig(artifact=stage, no_sleep=True)


def boundary(rpc, *, timeout=35, mode=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        obs = rpc.call("observe")
        assert not obs.get("fault"), obs.get("fault")
        if mode and obs["controlMode"] == mode:
            return obs
        if mode is None and obs["audit"] and (obs["canAct"] or obs.get("outcome")):
            return obs
        time.sleep(0.02)
    pytest.fail(f"no decision boundary: {obs}")


def submit(rpc, obs, seq, kind, **params):
    return rpc.call("submit", **{key: obs[key] for key in IDENTITY_FIELDS},
                    actionSeq=seq, action={"kind": kind, **params})


def play(rpc, obs, seq, count=1):
    return submit(rpc, obs, seq, "play_hand", handUids=[card["uid"] for card in obs["hand"][:count]])


def start(host, **params):
    active(host, "menu")
    rpc = host.client
    rpc.call("start_run", seed="ARENA01", **params)
    obs = boundary(rpc)
    rpc.call("speed.set", speed=4)
    return obs


class ShopScript(Agent):
    def __init__(self):
        self.steps = iter(("select_blind", "reorder_hand", "discard_hand", "play_hand", "cash_out",
                           "buy_card", "reorder_jokers", "sell_joker", "use_consumable", "sell_consumable",
                           "reroll_shop", "buy_and_use", "redeem_voucher", "open_booster", "pick_pack_card",
                           "pick_pack_card", "open_booster", "skip_pack", "next_round",
                           "skip_blind", "skip_pack"))
        self.phases = []

    def decide(self, obs):
        self.phases.append(obs["phase"])
        kind = next(self.steps)
        scope = obs["actionScopes"][kind]
        if kind == "sell_joker":
            eternal = {card["uid"] for card in obs["jokers"] if card["eternal"]}
            assert eternal and eternal.isdisjoint(card["uid"] for card in scope["cards"])
        action = {"kind": kind}
        if "cards" in scope:
            option = scope["cards"][0]
            action["packCardUid" if kind == "pick_pack_card" else "cardUid"] = option["uid"]
        elif kind.startswith("reorder"):
            action["uids"] = list(reversed(scope["uids"]))
        elif "minCards" in scope:
            action["handUids"] = scope["uids"][:1 if kind == "discard_hand" else 5]
        return AgentDecision(action)


def test_shop_pack_lifecycle_and_strict_independent_replay(tmp_path):
    config = fixture_host(tmp_path, "shop")
    trace = tmp_path / "run.jsonl"
    events = []
    runner = RunOrchestrator(config, on_event=events.append)
    agent = ShopScript()
    terminal = runner.run(agent, seed="ARENA01", speed=4, max_actions=21, trace_path=trace)
    assert terminal["outcome"] == "abandoned"
    assert {"BLIND_SELECT", "SELECTING_HAND", "ROUND_EVAL", "SHOP", "BUFFOON_PACK",
            "STANDARD_PACK", "TAROT_PACK"} <= set(agent.phases)
    assert agent.phases.count("BUFFOON_PACK") == 2
    assert events[0]["event"] == "run_start"
    assert events[-1]["event"] == "run_finished"
    assert sum(row["event"] == "decision_committed" for row in events) == 21
    replay = ReplayAgent(trace)
    assert runner.run(replay, **replay.header["run"])["outcome"] == "abandoned"
    assert replay.index == 21

    rows = [json.loads(line) for line in trace.read_text().splitlines()]
    rows[1]["canonical_pre_hash"] = "bad"
    drift = tmp_path / "drift.jsonl"
    drift.write_text("".join(json.dumps(row) + "\n" for row in rows))
    replay = ReplayAgent(drift)
    with pytest.raises(ReplayDrift, match="canonical_hash"):
        replay.validate_pre({"phase": rows[1]["phase"],
                             "audit": {"canonicalDigest": "different",
                                       "rngDigest": rows[1]["checkpoint"]["rng_digest"],
                                       "deckOrderHash": rows[1]["checkpoint"]["deck_order_hash"]},
                             "roundInfo": rows[1]["checkpoint"]["round_info"]})


def test_ledger_stale_version_hud_and_takeover(tmp_path):
    with launch(fixture_host(tmp_path, "plain")) as host:
        rpc = host.client
        obs = start(host, allowHumanTakeover=True)
        assert rpc.call("hud.push", summary="phase one")["accepted"]
        assert rpc.call("hud.push", summary="latest", evaluation={"winProb": 0.4})["accepted"]
        rpc.call("hud.ack", ackHudSeq=0)
        same = boundary(rpc)
        assert same["audit"] == obs["audit"]
        with pytest.raises(ValueError, match="frame limit"):
            rpc.call("hud.push", summary="x" * 65536)
        with pytest.raises(RPCError, match="stale observationVersion"):
            submit(rpc, {**obs, "observationVersion": obs["observationVersion"] - 1}, 1,
                   "select_blind")
        response = rpc.call("takeover.set", enabled=True)
        assert response["controlMode"] == "entering"
        human = boundary(rpc, mode="human_takeover")
        assert not human["canAct"] and human["ownershipEpoch"] > obs["ownershipEpoch"]
        assert rpc.call("takeover.set", enabled=False)["controlMode"] == "exiting"
        ai = boundary(rpc)
        assert ai["ownershipEpoch"] > human["ownershipEpoch"]
        with pytest.raises(RPCError, match="stale ownershipEpoch"):
            submit(rpc, obs, 1, "select_blind")
        assert submit(rpc, ai, 1, "select_blind")["status"] == "accepted"
        with pytest.raises(RPCError):
            submit(rpc, ai, 2, "skip_blind")
        rpc.call("takeover.set", enabled=True)
        during_settlement = boundary(rpc, mode="human_takeover")
        selected = rpc.call("observe", settlementActionSeq=1)
        assert not during_settlement["canAct"] and selected["phase"] == "SELECTING_HAND"
        repeated = submit(rpc, ai, 1, "select_blind")
        assert selected["lastActionResult"] == repeated
        assert repeated["status"] == "committed" and selected["roundInfo"]["round"] == 1
        rpc.call("run.abandon")
        assert boundary(rpc)["outcome"] == "abandoned"
    check_stopped(host)


def test_planet_and_spectral_packs(tmp_path):
    with launch(fixture_host(tmp_path, "pack_variants")) as host:
        rpc = host.client
        obs = start(host)
        submit(rpc, obs, 1, "skip_blind")
        planet = boundary(rpc)
        assert planet["phase"] == "PLANET_PACK"
        option = planet["actionScopes"]["pick_pack_card"]["cards"][0]
        submit(rpc, planet, 2, "pick_pack_card", packCardUid=option["uid"])
        remaining = boundary(rpc)
        assert remaining["phase"] == "PLANET_PACK"
        assert remaining["pack"]["choices"] == planet["pack"]["choices"] - 1
        submit(rpc, remaining, 3, "skip_pack")
        big = boundary(rpc)
        assert big["phase"] == "BLIND_SELECT" and big["roundInfo"]["onDeck"] == "Big"
        submit(rpc, big, 4, "skip_blind")
        spectral = boundary(rpc)
        assert spectral["phase"] == "SPECTRAL_PACK"
        submit(rpc, spectral, 5, "skip_pack")
        boss = boundary(rpc)
        assert boss["phase"] == "BLIND_SELECT" and boss["roundInfo"]["onDeck"] == "Boss"
    check_stopped(host)


def test_partial_native_action_faults_and_cannot_retry(tmp_path):
    with launch(fixture_host(tmp_path, "fault")) as host:
        rpc = host.client
        obs = start(host)
        result = submit(rpc, obs, 1, "select_blind")
        assert result["status"] == "faulted" and "after changing dollars" in result["error"]
        status = rpc.call("observe", controlOnly=True)
        assert not status["canAct"] and status["hostPhase"] == "faulted"
        assert submit(rpc, obs, 1, "select_blind") == result
        with pytest.raises(RPCError):
            submit(rpc, status, 2, "select_blind")
    check_stopped(host)


@pytest.mark.parametrize("name", ("bell", "psychic", "eye", "mouth", "fish", "house",
                                  "bones", "zero", "boss_defeat", "victory", "endless"))
def test_native_edge_cases(tmp_path, name):
    with launch(fixture_host(tmp_path, name)) as host:
        rpc = host.client
        obs = start(host)
        with pytest.raises(RPCError, match="takeover is disabled"):
            rpc.call("takeover.set", enabled=True)
        submit(rpc, obs, 1, "select_blind")
        hand = boundary(rpc)
        if name == "zero":
            assert hand["outcome"] == "defeat"
        elif name == "bell":
            forced = next(card["uid"] for card in hand["hand"] if card["forced"])
            other = next(card["uid"] for card in hand["hand"] if not card["forced"])
            for action in ("play_hand", "discard_hand"):
                with pytest.raises(RPCError, match="forced card"):
                    submit(rpc, hand, 2, action, handUids=[other])
            submit(rpc, hand, 2, "discard_hand", handUids=[forced, other])
            assert boundary(rpc)["roundInfo"]["discardsLeft"] == hand["roundInfo"]["discardsLeft"] - 1
        elif name in {"psychic", "eye", "mouth"}:
            assert play(rpc, hand, 2)["detail"]["willDebuffHand"] is True
            after = boundary(rpc)
            assert after["roundInfo"]["chips"] == 0
            assert after["roundInfo"]["handsLeft"] == hand["roundInfo"]["handsLeft"] - 1
        elif name in {"fish", "house"}:
            if name == "fish":
                play(rpc, hand, 2, count=3)
                hand = boundary(rpc)
            visible = public_view(hand)
            hidden = [card for card in visible["hand"] if "rank" not in card]
            assert len(hidden) >= (8 if name == "house" else 1)
            assert all(set(card) == {"uid", "slot", "forced"} for card in hidden)
            assert "audit" not in visible and visible["deckPublic"]["unknown"] >= len(hidden)
        else:
            play(rpc, hand, 2)
            after = boundary(rpc)
            if name == "bones":
                assert after["phase"] == "ROUND_EVAL" and not after["jokers"]
            elif name == "boss_defeat":
                assert after["outcome"] == "defeat" and not after["roundInfo"]["clearedAnte8"]
            else:
                assert after["phase"] == "WIN_OVERLAY" and after["roundInfo"]["clearedAnte8"]
                if name == "victory":
                    submit(rpc, after, 3, "finish_victory")
                    assert boundary(rpc)["outcome"] == "victory"
                else:
                    submit(rpc, after, 3, "continue_endless")
                    for seq, kind in enumerate(("cash_out", "next_round", "select_blind"), 4):
                        submit(rpc, boundary(rpc), seq, kind)
                    play(rpc, boundary(rpc), 7)
                    assert boundary(rpc)["outcome"] == "endless_defeat"
    check_stopped(host)
