"""Verify a registered Arena algorithm against synthetic and optional live windows."""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path

from .base import Agent, AgentDecision
from .registry import AlgorithmRegistry
from .spirenet import ensure_character

DEFAULT_SEED = "FLOWTEST"


STARTERS = {
    "IRONCLAD": (80, "BURNING_BLOOD", "战斗结束时回复6点生命。"),
    "SILENT": (70, "RING_OF_THE_SNAKE", "首回合额外抽2张牌。"),
    "DEFECT": (75, "CRACKED_CORE", "战斗开始时生成1个闪电充能球。"),
    "REGENT": (75, "DIVINE_RIGHT", "战斗开始时获得星辉。"),
    "NECROBINDER": (66, "BOUND_PHYLACTERY", "战斗开始时召唤奥斯提。"),
    "FOOL": (77, "SONG_BOW", "起始遗物。"),
}


def synthetic_observations(character="IRONCLAD", ascension=0) -> dict[str, dict]:
    """Build fresh Protocol 0.4 decision windows in a reproducible order."""
    max_hp, relic, relic_desc = STARTERS[character]
    strike = {
        "cardInstanceId": f"card#1:STRIKE_{character}",
        "id": f"STRIKE_{character}",
        "type": "Attack",
        "targetType": "AnyEnemy",
        "energyCost": 1,
        "costsX": False,
        "starCost": 0,
        "rarity": "Basic",
        "upgrade": 0,
        "renderedDesc": "造成6点伤害。",
    }
    player = {
        "character": character,
        "hp": 40,
        "maxHp": max_hp,
        "block": 3,
        "gold": 150,
        "energy": 2,
        "maxEnergy": 3,
        "relics": [{"id": relic, "renderedDesc": relic_desc}],
        "potions": [
            {"slot": 0, "id": None, "empty": True, "renderedDesc": ""},
            {
                "slot": 1,
                "id": "FIRE_POTION",
                "empty": False,
                "renderedDesc": "造成20点伤害。",
            },
        ],
        "hand": [strike],
        "masterDeck": [strike],
        "drawPile": {"count": 4, "composition": [{"id": strike["id"], "count": 4}]},
        "discardPile": [],
        "exhaustPile": [],
    }
    if character == "REGENT":
        player["stars"] = 2
    if character == "DEFECT":
        player["orbs"] = [{"id": "LIGHTNING", "passive": 3, "evoke": 8}]
    enemy = {
        "enemyInstanceId": "enemy#1",
        "monsterId": "SLIME",
        "hp": 10,
        "block": 0,
        "dead": False,
        "hittable": True,
        "intents": [{"type": "MultiAttackIntent", "totalDamage": 8.0, "repeats": 2}],
    }
    cases = {}

    def add(name: str, phase: str, actions=(), **fields):
        window = {
            "runId": "synthetic",
            "decisionSeq": len(cases) + 1,
            "observationVersion": len(cases) + 1,
            "awaiting": phase,
            "effectiveConfig": {"character": character, "ascension": ascension},
            "actIndex": 0,
            "totalFloor": len(cases) + 1,
            "roomType": phase,
            "encounterId": None,
            "bossesDefeated": 0,
            "combat": None,
            "player": player | {"hand": [], "energy": 0},
            "enemies": [],
            "allies": [],
            "terminal": None,
            "legalActions": [
                {
                    "actionId": index,
                    "kind": kind,
                    "handle": f"{kind}:{index}",
                    "params": params,
                }
                for index, (kind, params) in enumerate(actions)
            ],
            **fields,
        }
        cases[name] = deepcopy(window)

    potion = {"slot": 1, "potionId": "FIRE_POTION"}
    add(
        "combat",
        "none",
        [
            ("play_card", strike | {"handIndex": 0, "targetHandle": "enemy#1"}),
            ("end_turn", {"turn": 1}),
            ("use_potion", potion | {"targetHandle": "enemy#1"}),
            ("drop_potion", potion),
        ],
        combat={"inCombat": True, "turn": 1},
        player=player,
        roomType="Monster",
        encounterId="SYNTHETIC",
        enemies=[
            enemy,
            enemy
            | {"enemyInstanceId": "enemy#2", "hp": 0, "dead": True, "hittable": False},
            enemy
            | {
                "enemyInstanceId": "enemy#3",
                "hittable": False,
                "intents": [{"type": "BuffIntent"}],
            },
        ],
        allies=[{"allyInstanceId": "ally#1", "targetIndex": 0, "hp": 5}]
        if character == "NECROBINDER"
        else [],
    )
    add(
        "empty combat",
        "none",
        [("end_turn", {"turn": 2})],
        combat={"inCombat": True, "turn": 2},
        player=player | {"energy": 0, "hand": [], "potions": []},
        enemies=[enemy | {"intents": [{"type": "SleepIntent"}]}],
    )
    add(
        "card reward",
        "card",
        [("card_take", strike), ("card_alternative", {"id": "Skip"})],
    )
    add(
        "rewards",
        "reward",
        [
            ("reward_take", {"type": "GoldReward", "gold": 20}),
            ("reward_take", {"type": "RelicReward", "relic": "TEST_RELIC"}),
            ("reward_take", {"type": "PotionReward", "potion": "FIRE_POTION"}),
            ("reward_take", {"type": "CardReward", "cards": [strike]}),
            ("reward_skip", {}),
        ],
    )
    shop_items = {
        "card": strike | {"cardType": strike["type"]},
        "relic": {"id": "TEST_RELIC", "rarity": "Rare"},
        "potion": {"id": "FIRE_POTION", "rarity": "Common"},
        "card_removal": {"id": "MerchantCardRemovalEntry"},
        "other": {"id": "OtherEntry"},
    }
    add(
        "shop",
        "shop",
        [
            ("shop_buy", item | {"entryType": kind, "cost": 45, "index": index})
            for index, (kind, item) in enumerate(shop_items.items())
        ]
        + [("shop_leave", {}), ("drop_potion", potion)],
    )
    add("treasure", "treasure", [("treasure_open", {})])
    map_actions = [
        ("map_go", {"col": 0, "row": 1, "type": "RestSite"}),
        ("map_go", {"col": 1, "row": 1, "type": "Elite"}),
    ]
    add(
        "map",
        "map",
        map_actions,
        map={
            "actIndex": 0,
            "currentCoord": [0, 0],
            "bossCoord": [0, 2],
            "secondBossCoord": None,
            "nodes": [
                {"col": 0, "row": 0, "type": "Monster", "children": [[0, 1], [1, 1]]},
                {"col": 0, "row": 1, "type": "RestSite", "children": [[0, 2]]},
                {"col": 1, "row": 1, "type": "Elite", "children": [[0, 2]]},
                {"col": 0, "row": 2, "type": "Boss", "children": []},
            ],
        },
    )
    add("map without graph", "map", map_actions)
    event_actions = [
        (
            "event_choose",
            {
                "id": "GIFT",
                "title": "拿走",
                "renderedDesc": "获得20金币。",
                "proceed": False,
            },
        )
    ]
    add(
        "event",
        "event",
        event_actions,
        event={
            "id": "SYNTHETIC",
            "title": "选择",
            "description": "路边捡到一个钱袋。",
            "finished": False,
        },
    )
    add(
        "event without context",
        "event",
        [("event_choose", {"id": "PROCEED", "proceed": True})],
    )
    add(
        "rest",
        "rest",
        [("rest_choose", {"id": option}) for option in ("HEAL", "SMITH")],
    )
    add("act", "act", [("act_proceed", {"actIndex": 0})])
    for screen, prompt, minimum, maximum, cancelable, ordered in (
        ("NPlayerHand", "选择 1 张牌来弃置", 0, 2, True, False),
        ("NCardGridSelectionScreen", "选择 1 张牌来升级", 1, 1, False, False),
        ("NCombatPileCardSelectScreen", "选择 2 张牌放回手牌", 2, 2, False, True),
        ("NChooseACardSelectionScreen", "选择卡牌", 1, 1, True, False),
        ("NChooseABundleSelectionScreen", "选择一组卡牌", 1, 1, False, False),
    ):
        add(
            screen,
            "select",
            selectionScope={
                "selectionId": f"synthetic-{screen}",
                "screen": screen,
                "prompt": prompt,
                "min": minimum,
                "max": maximum,
                "allowEmpty": False,
                "cancelable": cancelable,
                "ordered": ordered,
                "candidates": [
                    strike
                    | {
                        "index": index,
                        "handle": f"card#{index}",
                        "cardInstanceId": f"card#{index}:STRIKE_{character}",
                    }
                    for index in (2, 5, 8)
                ],
            },
        )
    add(
        "cancel-only selection",
        "select",
        selectionScope=cases["NPlayerHand"]["selectionScope"] | {"max": 0},
    )
    if character == "SILENT":
        defend = strike | {
            "id": "DEFEND_SILENT",
            "cardInstanceId": "card#2:DEFEND_SILENT",
            "type": "Skill",
            "targetType": "Self",
            "renderedDesc": "获得5点格挡。",
        }
        hand = [strike, defend]
        add(
            "Survivor discard",
            "select",
            roomType="Monster",
            combat={"inCombat": True, "turn": 1},
            player=player | {"hand": hand, "energy": 1, "block": 11},
            enemies=[enemy],
            selectionScope={
                "selectionId": "synthetic-survivor",
                "screen": "NPlayerHand",
                "prompt": "选择 1 张牌来弃置",
                "min": 1,
                "max": 1,
                "allowEmpty": False,
                "cancelable": False,
                "ordered": False,
                "candidates": [
                    card | {"index": index, "handle": card["cardInstanceId"]}
                    for index, card in enumerate(hand)
                ],
            },
        )
    return cases


def _latency_stats(samples: list[float]) -> dict[str, float]:
    return {
        "max": round(max(samples, default=0.0), 3),
        "avg": round(statistics.fmean(samples) if samples else 0.0, 3),
    }


def _reward_loop_observation(
    decision_seq: int,
    *,
    card_screen: bool,
    character="IRONCLAD",
    ascension=0,
    run_id="synthetic-reward-loop",
    other_reward=False,
) -> dict:
    max_hp, relic, relic_desc = STARTERS[character]
    card = {
        "id": f"STRIKE_{character}",
        "cardInstanceId": f"card#1:STRIKE_{character}",
        "name": "Strike",
        "type": "Attack",
        "rarity": "Basic",
        "renderedDesc": "造成6点伤害。",
    }
    if card_screen:
        defend = card | {
            "id": f"DEFEND_{character}",
            "cardInstanceId": f"card#2:DEFEND_{character}",
            "name": "Defend",
            "type": "Skill",
            "renderedDesc": "获得5点格挡。",
        }
        actions = [
            ("card_take", card | {"index": 0}),
            ("card_take", defend | {"index": 1}),
            ("card_alternative", {"id": "Skip"}),
        ]
    else:
        actions = [("reward_take", {"type": "CardReward", "cards": [card]})]
        if other_reward:
            actions.append(("reward_take", {"type": "GoldReward", "gold": 20}))
        actions.append(("reward_skip", {}))
    return {
        "runId": run_id,
        "decisionSeq": decision_seq,
        "observationVersion": decision_seq,
        "awaiting": "card" if card_screen else "reward",
        "effectiveConfig": {"character": character, "ascension": ascension},
        "actIndex": 0,
        "totalFloor": 2,
        "roomType": "Monster",
        "player": {
            "character": character,
            "hp": 40,
            "maxHp": max_hp,
            "gold": 20 if decision_seq == 4 else 0,
            "hand": [],
            "relics": [{"id": relic, "renderedDesc": relic_desc}],
        },
        "legalActions": [
            {
                "actionId": index,
                "kind": kind,
                "handle": f"{kind}:{index}",
                "params": params,
            }
            for index, (kind, params) in enumerate(actions)
        ],
    }


def _verify_reward_skip_loop(agent, seed, character, ascension, run_id, *, decide=None):
    agent.configure_run(seed)
    actions = []
    decide = decide or agent.decide

    def choose(seq, *, card_screen=False, other_reward=False):
        obs = _reward_loop_observation(
            seq,
            card_screen=card_screen,
            character=character,
            ascension=ascension,
            run_id=run_id,
            other_reward=other_reward,
        )
        action = decide(obs).resolve(obs)["action"]
        kind, params = action.get("kind"), action.get("params", {})
        result = (kind, params.get("type") or params.get("id"))
        actions.append(result)
        return result

    reopen = ("reward_take", "CardReward")
    if choose(1) != reopen or choose(2, card_screen=True) != (
        "card_alternative",
        "Skip",
    ):
        return "not_triggered", actions
    after_skip = choose(3, other_reward=character == "SILENT")
    if after_skip == reopen or (
        after_skip == ("reward_take", "GoldReward") and choose(4) == reopen
    ):
        raise ValueError(
            "Anti-loop check failed: bot re-entered reward_take(CardReward) after "
            "card_alternative(Skip) on the same floor; choose reward_skip or an unskipped reward."
        )
    return "verified", actions


def verify(
    algorithm_id: str,
    *,
    seed: str = DEFAULT_SEED,
    character="IRONCLAD",
    ascension=0,
    registry: AlgorithmRegistry | None = None,
    strict_candidates: bool = False,
) -> dict:
    """Check registry metadata, default construction, legality and determinism."""
    registry = registry or AlgorithmRegistry()
    spec = registry.get_algorithm(algorithm_id)
    if spec.kind != "algorithm":
        raise ValueError(f"{algorithm_id!r} is not a local algorithm")
    for key in (
        "id",
        "display_name",
        "family",
        "version",
        "description",
        "source_path",
    ):
        value = getattr(spec, key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Invalid algorithm metadata field {key!r}")
    if not isinstance(spec.color, str) or not re.fullmatch(
        r"#[\da-fA-F]{6}", spec.color
    ):
        raise ValueError("Invalid metadata color")
    if not re.fullmatch(r"[a-f\d]{64}", spec.implementation_sha256):
        raise ValueError("Invalid implementation SHA-256")
    if not isinstance(spec.default_params, dict):
        raise ValueError("default_params must be a dict")
    json.dumps(spec.default_params, allow_nan=False)
    latencies = []
    first_run = {}
    synthetic_fallbacks = empty_candidates = 0

    def checked_decision(agent, obs):
        nonlocal synthetic_fallbacks, empty_candidates
        decision = agent.decide(obs)
        if not isinstance(decision, AgentDecision):
            raise TypeError("Expected AgentDecision")
        resolved = decision.resolve(obs)
        if "action" in resolved:
            synthetic_fallbacks += int(decision.fallback_used)
            empty_candidates += int(not decision.top_candidates)
            if strict_candidates and (
                decision.fallback_used or not decision.top_candidates
            ):
                raise ValueError(
                    f"Strict candidates failed: fallback_used={decision.fallback_used}, "
                    f"empty top_candidates={not decision.top_candidates}"
                )
        return decision

    agent = registry.create_agent(algorithm_id)
    for run, run_id in enumerate(("synthetic-1", "synthetic-1", "synthetic-2"), 1):
        if run == 3:
            agent = registry.create_agent(algorithm_id)
        ensure_character(agent, character)
        agent.configure_run(seed)
        for label, obs in synthetic_observations(character, ascension).items():
            obs["runId"] = run_id
            try:
                started = time.perf_counter_ns()
                decision = checked_decision(agent, obs)
                # Keep the existing timing sample set of the two fresh runs.
                if run != 2:
                    latencies.append((time.perf_counter_ns() - started) / 1_000_000)
                comparable = replace(decision, latency_ms=0)
                if run == 1:
                    first_run[label] = comparable
                elif first_run[label] != comparable:
                    check = (
                        " after same-instance configure_run reset" if run == 2 else ""
                    )
                    raise ValueError(
                        f"Non-deterministic decision{check}: "
                        f"{first_run[label]!r} != {comparable!r}"
                    )
            except Exception as error:
                raise ValueError(
                    f"Synthetic case {label!r}, run {run}: {error}"
                ) from error
    try:
        anti_loop = []
        for run in (1, 2):
            agent = registry.create_agent(algorithm_id)
            anti_loop.append(
                _verify_reward_skip_loop(
                    agent,
                    seed,
                    character,
                    ascension,
                    f"synthetic-reward-loop-{run}",
                    decide=lambda obs: checked_decision(agent, obs),
                )
            )
        if anti_loop[0] != anti_loop[1]:
            raise ValueError("Non-deterministic reward sequence across run IDs")
    except Exception as error:
        raise ValueError(f"Synthetic anti-loop check: {error}") from error
    return {
        "algorithm_id": spec.id,
        "version": spec.version,
        "implementation_sha256": spec.implementation_sha256,
        "default_params": spec.default_params,
        "seed": seed,
        "character": character,
        "ascension": ascension,
        "anti_loop": anti_loop[0][0],
        "synthetic_cases": len(first_run),
        "synthetic_decisions": len(latencies),
        "synthetic_fallbacks": synthetic_fallbacks,
        "empty_candidates": empty_candidates,
        "latency_ms": _latency_stats(latencies),
    }


def verify_live(
    algorithm_id: str,
    max_decisions: int,
    seed: str = DEFAULT_SEED,
    *,
    character="IRONCLAD",
    ascension=0,
    registry: AlgorithmRegistry | None = None,
) -> dict:
    """Exercise the actual simulator through a bounded headless run."""
    from ..rpc.config import RunConfig
    from ..runner import RunOrchestrator

    agent = (registry or AlgorithmRegistry()).create_agent(algorithm_id)
    ensure_character(agent, character)
    latencies = []
    fallback_reasons = Counter()
    decision_attempts = 0
    model_attempts = 0
    committed_model_actions = set()

    class TimedAgent(Agent):
        def configure_run(self, run_seed: str) -> None:
            agent.configure_run(run_seed)

        def _decide(self, observation: dict) -> AgentDecision:
            nonlocal decision_attempts
            decision_attempts += 1
            started = time.perf_counter_ns()
            try:
                return agent.decide(observation)
            finally:
                latencies.append((time.perf_counter_ns() - started) / 1_000_000)

    timed = TimedAgent()
    if hasattr(agent, "decide_spire"):

        def decide_spire(observation, frame, cancelled):
            nonlocal decision_attempts, model_attempts
            decision_attempts += 1
            started = time.perf_counter_ns()
            try:
                decision = agent.decide_spire(observation, frame, cancelled)
                if decision.fallback_used:
                    fallback_reasons[decision.summary] += 1
                else:
                    model_attempts += 1
                return decision
            finally:
                latencies.append((time.perf_counter_ns() - started) / 1_000_000)

        def settle_spire(action_seq, decision, status, lifecycle_reason=None):
            agent.settle_spire(action_seq, decision, status, lifecycle_reason)
            if (
                not lifecycle_reason
                and not decision.fallback_used
                and (
                    status == "committed" or (status == "canceled" and decision.cancel)
                )
            ):
                committed_model_actions.add(action_seq)

        timed.character = agent.character
        timed.spire_frame_contract = agent.spire_frame_contract
        timed.decide_spire = decide_spire
        timed.settle_spire = settle_spire
        timed.interrupt_spire = agent.interrupt_spire

    started = time.perf_counter()
    report = {
        "max_decisions": max_decisions,
        "character": character,
        "ascension": ascension,
        "seed": seed,
    }
    try:
        with TemporaryDirectory(prefix="sl2-verify-") as trace_dir:
            result = RunOrchestrator(
                timed,
                config=RunConfig(seed=seed, character=character, ascension=ascension),
                trace_dir=Path(trace_dir),
                headless=True,
            ).run(max_decisions=max_decisions)
        status = result.terminal["execution_status"]
        report.update(
            status=status,
            decisions=result.decisions,
            outcome=result.terminal.get("outcome"),
        )
        if status not in {"completed", "stopped"}:
            report["error"] = (
                result.terminal.get("error") or f"Live run ended with status {status}"
            )
        elif status == "stopped" and result.decisions != max_decisions:
            report["error"] = (
                f"Stopped after {result.decisions} decisions, expected {max_decisions}"
            )
    except Exception as error:
        report.update(status="error", error=f"{type(error).__name__}: {error}")
    report.update(
        elapsed_s=round(time.perf_counter() - started, 3),
        decision_attempts=decision_attempts,
        latency_ms=_latency_stats(latencies),
    )
    if hasattr(agent, "decide_spire"):
        report.update(
            inference_attempts=decision_attempts,
            model_attempts=model_attempts,
            model_decisions=len(committed_model_actions),
            fallback_count=sum(fallback_reasons.values()),
            fallback_reasons=dict(fallback_reasons),
        )
        if not committed_model_actions:
            report.setdefault("error", "SpireNet committed no model decisions")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("algorithm_id")
    parser.add_argument("--character", choices=STARTERS, default="IRONCLAD")
    parser.add_argument("--ascension", type=int, choices=range(11), default=0)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--seed", default=DEFAULT_SEED)
    parser.add_argument("--max-decisions", type=int, default=25)
    args = parser.parse_args(argv)
    if args.max_decisions < 1:
        parser.error("--max-decisions must be positive")
    if not args.seed.strip():
        parser.error("--seed must be nonempty")
    try:
        report = verify(
            args.algorithm_id,
            seed=args.seed,
            character=args.character,
            ascension=args.ascension,
        )
        if args.live:
            report["live"] = verify_live(
                args.algorithm_id,
                args.max_decisions,
                args.seed,
                character=args.character,
                ascension=args.ascension,
            )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int("error" in report.get("live", {}))
    except Exception as error:
        print(
            f"verify_bot failed for {args.algorithm_id}: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
