from __future__ import annotations

from io import BytesIO
import json
import subprocess
from pathlib import Path
import urllib.error

import pytest

from sl2_arena.agents import registry as registry_module
from sl2_arena.agents import generate_bot
from sl2_arena.agents.base import AgentDecision
from sl2_arena.agents.registry import AlgorithmRegistry
from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_reward_action,
    classify_rest_action,
    classify_selection_intent,
    classify_shop_action,
    deterministic_rng,
    effective_hp,
    enemy_attack_hits,
    enemy_incoming_damage,
    enemy_intent_tags,
    extract_context,
    get_power,
    get_relic,
    group_actions,
    has_power,
    has_relic,
    make_selection_decision,
    open_potion_slots,
    parse_card_features,
    parse_effect_text,
    potion_at_slot,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)
from sl2_arena.agents.verify_bot import main, synthetic_observations, verify


def _metadata():
    return """ALGORITHMS = {"bot": (lambda params: AgentImpl(), {
        "display_name": "Bot", "family": "test", "color": "#123456",
        "version": "1", "description": "test", "default_params": {}})}
"""


def _registry(tmp_path, monkeypatch):
    bot_dir = tmp_path / "bots"
    bot_dir.mkdir(exist_ok=True)
    (tmp_path / "registry.py").write_text("", encoding="utf-8")
    for name in ("base.py", "sdk.py", "heuristic.py", "llm.py"):
        (tmp_path / name).write_text(name, encoding="utf-8")
    monkeypatch.setattr(registry_module, "__file__", str(tmp_path / "registry.py"))
    prefix = "from ..base import Agent\nclass AgentImpl(Agent):\n    def _decide(self, observation):\n        return None\n"
    (bot_dir / "bot_a.py").write_text(prefix + _metadata(), encoding="utf-8")
    return bot_dir


def test_algorithm_fingerprint_isolated_and_tracks_transitive_modules(
    tmp_path, monkeypatch
):
    bot_dir = _registry(tmp_path, monkeypatch)
    (bot_dir / "values.py").write_text("VALUE = 1\n", encoding="utf-8")
    (bot_dir / "policies.py").write_text(
        "from .values import VALUE\n", encoding="utf-8"
    )
    (bot_dir / "bot_a.py").write_text(
        "from ..base import Agent\nfrom .policies import VALUE\n"
        "class AgentImpl(Agent):\n    def _decide(self, observation):\n        return None\n"
        + _metadata(),
        encoding="utf-8",
    )
    prefix = "from ..base import Agent\nclass AgentImpl(Agent):\n    def _decide(self, observation):\n        return None\n"
    first = AlgorithmRegistry(bot_dir).get_algorithm("bot").implementation_sha256
    second_source = prefix + _metadata().replace('"bot"', '"bot_b"')
    (bot_dir / "bot_b.py").write_text(second_source, encoding="utf-8")
    assert (
        AlgorithmRegistry(bot_dir).get_algorithm("bot").implementation_sha256 == first
    )
    (bot_dir / "bot_b.py").write_text(second_source + "VALUE = 99\n", encoding="utf-8")
    assert (
        AlgorithmRegistry(bot_dir).get_algorithm("bot").implementation_sha256 == first
    )
    (bot_dir / "values.py").write_text("VALUE = 2\n", encoding="utf-8")
    assert (
        AlgorithmRegistry(bot_dir).get_algorithm("bot").implementation_sha256 != first
    )
    after_policy = AlgorithmRegistry(bot_dir).get_algorithm("bot").implementation_sha256
    with (bot_dir / "bot_a.py").open("a", encoding="utf-8") as file:
        file.write("# own implementation edit\n")
    after_edit = AlgorithmRegistry(bot_dir).get_algorithm("bot").implementation_sha256
    assert after_edit != after_policy
    (tmp_path / "sdk.py").write_text("sdk changed", encoding="utf-8")
    assert (
        AlgorithmRegistry(bot_dir).get_algorithm("bot").implementation_sha256
        != after_edit
    )


def test_context_and_combat_threat_helpers():
    obs = synthetic_observations()["combat"]
    player = obs["player"]
    player["powers"] = [{"id": "STRENGTH_POWER", "amount": 2}]
    obs["effectiveConfig"]["ascension"] = 10
    ctx = extract_context(obs)
    assert ctx.hp_ratio == pytest.approx(40 / 80)
    assert ctx.energy == 2 and not ctx.stars and not ctx.orbs
    assert extract_context(synthetic_observations("REGENT")["combat"]).stars == 2
    assert extract_context(synthetic_observations("DEFECT")["combat"]).orbs
    assert (ctx.turn, ctx.ascension, ctx.encounter_id) == (1, 10, "SYNTHETIC")
    assert not ctx.allies
    necrobinder = extract_context(synthetic_observations("NECROBINDER")["combat"])
    assert necrobinder.allies[0]["allyInstanceId"] == "ally#1"
    assert ctx.draw_pile_count == 4
    assert ctx.draw_pile_composition == ({"id": "STRIKE_IRONCLAD", "count": 4},)
    assert ctx.hand_by_id["card#1:STRIKE_IRONCLAD"] == ctx.hand[0]
    assert ctx.map_data is None and ctx.event_data is None
    assert get_power(player, "STRENGTH_POWER")["amount"] == 2
    assert has_power(player, "STRENGTH_POWER") and not has_power(player, "FOCUS_POWER")
    assert get_relic(player, "BURNING_BLOOD")["renderedDesc"]
    assert has_relic(player, "BURNING_BLOOD") and not has_relic(player, "ANCHOR")
    assert potion_at_slot(player, 1)["id"] == "FIRE_POTION"
    assert potion_at_slot(player, 20) is None
    assert open_potion_slots(player) == ctx.open_potion_slots == (0,)
    assert len(ctx.living_enemies) == 2
    assert len(ctx.hittable_enemies) == 1
    assert enemy_incoming_damage(ctx.enemies[0]) == 8
    assert enemy_attack_hits(ctx.enemies[0]) == 2
    assert enemy_intent_tags(ctx.enemies[0]) == ("attack",)
    assert total_incoming_damage(ctx.enemies) == 8
    assert unblocked_damage(player, ctx.enemies) == 5
    assert effective_hp({"hp": 10, "block": 2}) == 12
    assert target_enemy_for_action(ctx, obs["legalActions"][0]) == ctx.enemies[0]
    for target in ("enemy#2", "enemy#3", "ally#1", None):
        assert (
            target_enemy_for_action(ctx, {"params": {"targetHandle": target}}) is None
        )


def test_combat_intent_tags_include_non_attacks():
    intents = [
        {"type": f"{name}Intent"}
        for name in (
            "Defend",
            "Buff",
            "Debuff",
            "Summon",
            "Sleep",
            "Escape",
            "Unrecognized",
        )
    ]
    assert set(enemy_intent_tags({"intents": intents})) == {
        "block",
        "buff",
        "debuff",
        "summon",
        "sleep",
        "escape",
        "unknown",
    }


def test_card_and_effect_text_parsing():
    card = parse_card_features(
        {
            "renderedDesc": "造成7点伤害。获得4点格挡，抽2张牌，获得1点能量和2点星辉。消耗。",
            "type": "Attack",
            "energyCost": 1,
            "starCost": 2,
            "rarity": "Rare",
            "upgrade": 1,
            "enchantment": "TEST",
            "affliction": "CURSE",
        }
    )
    assert (card.damage, card.total_damage, card.block, card.draw) == (7, 7, 4, 2)
    assert (card.energy_gain, card.star_gain, card.exhausts) == (1, 2, True)
    assert (
        card.rarity == "Rare"
        and card.upgraded
        and card.has_enchantment
        and card.has_affliction
    )
    assert card.can_kill({"hp": 7, "block": 0})
    assert card.is_aoe is False
    effect = parse_effect_text(
        "造成10点伤害，回复5点生命，获得20金币，抽1张牌并获得1点能量。获得遗物和药水并升级一张牌。"
    )
    assert (
        effect.damage,
        effect.heal,
        effect.gold_gain,
        effect.draw,
        effect.energy_gain,
    ) == (10, 5, 20, 1, 1)
    assert effect.obtain_relic and effect.obtain_potion and effect.upgrade_card


def test_localized_combat_features_and_effect_costs():
    card = parse_card_features(
        {
            "renderedDesc": (
                "对所有敌人造成4点伤害两次。回复2点生命。获得[能量][能量]与[星辉]。"
                "给予2层易伤、3层虚弱和4层中毒。获得1点力量、2点敏捷和3点集中。"
                "选择一张卡牌。消耗。虚无。固有。保留。无法打出。"
            ),
            "cardType": "Status",
            "costsX": True,
            "energyCost": 0,
        }
    )
    assert (card.damage, card.hits, card.total_damage, card.is_aoe) == (4, 2, 8, True)
    assert (card.heal, card.energy_gain, card.star_gain) == (2, 2, 1)
    assert (card.apply_vulnerable, card.apply_weak, card.apply_poison) == (2, 3, 4)
    assert (card.gain_strength, card.gain_dexterity, card.gain_focus) == (1, 2, 3)
    assert card.triggers_selection and card.ethereal and card.innate and card.retains
    assert (
        card.exhausts and card.unplayable and card.is_curse_or_status and card.is_x_cost
    )
    assert not card.can_kill({"hp": 7, "block": 2})
    effect = parse_effect_text(
        "对所有敌人造成8点伤害。获得7点格挡。最大生命增加4点。失去5点最大生命。"
        "失去6点生命。支付10金币。移除一张牌并转化一张牌。获得一张诅咒卡牌。"
    )
    assert (effect.damage, effect.block, effect.aoe) == (8, 7, True)
    assert (
        effect.max_hp_gain,
        effect.max_hp_loss,
        effect.hp_loss,
        effect.gold_loss,
    ) == (4, 5, 6, 10)
    assert (
        effect.remove_card
        and effect.transform_card
        and effect.obtain_card
        and effect.curse_risk
    )


def test_action_classification():
    assert (
        classify_shop_action({"params": {"entryType": "card_removal"}})
        == "card_removal"
    )
    assert classify_shop_action({"params": {"type": "MerchantCardEntry"}}) == "card"
    assert classify_reward_action({"params": {"type": "PotionReward"}}) == "potion"
    assert classify_reward_action({"kind": "reward_skip", "params": {}}) == "skip"
    assert classify_shop_action({"kind": "shop_leave", "params": {}}) == "leave"
    assert classify_rest_action({"params": {"id": "SMITH"}}) == "smith"
    assert (
        classify_card_alternative(
            {"kind": "card_alternative", "params": {"id": "Skip"}}
        )
        == "skip"
    )
    cases = synthetic_observations()
    grouped = group_actions(
        [action for case in cases.values() for action in case["legalActions"]]
    )
    assert set(grouped) == {
        "play_card",
        "end_turn",
        "use_potion",
        "drop_potion",
        "card_take",
        "card_alternative",
        "reward_take",
        "reward_skip",
        "map_go",
        "event_choose",
        "rest_choose",
        "shop_buy",
        "shop_leave",
        "treasure_open",
        "act_proceed",
    }
    assert [classify_shop_action(action) for action in grouped["shop_buy"]] == [
        "card",
        "relic",
        "potion",
        "card_removal",
        "other",
    ]
    assert [classify_reward_action(action) for action in grouped["reward_take"]] == [
        "gold",
        "relic",
        "potion",
        "card",
    ]
    assert [classify_rest_action(action) for action in grouped["rest_choose"]] == [
        "heal",
        "smith",
    ]
    for option in ("dig", "lift", "recall", "toke"):
        assert classify_rest_action({"params": {"id": option.upper()}}) == option


def test_deterministic_rng_and_scored_action_builder():
    assert (
        deterministic_rng("test", 2, "salt").getstate()
        == deterministic_rng("test", 2, "salt").getstate()
    )
    assert (
        deterministic_rng("test", 2, "salt").getstate()
        != deterministic_rng("test", 3, "salt").getstate()
    )
    observation = synthetic_observations()["combat"]
    actions = observation["legalActions"]
    decision = choose_action(
        actions[0],
        summary="summary",
        thinking="thinking",
        scored=[
            (actions[0], 10),
            (actions[1], float("nan")),
            (actions[1], 9),
            (actions[2], 8),
            (actions[3], 7),
        ],
    )
    assert decision.resolve(observation) == {"action": actions[0]}
    assert decision.top_candidates == (
        {"action_id": 0, "score": 10},
        {"action_id": 1, "score": 9},
        {"action_id": 2, "score": 8},
    )


def test_map_graph_dag_lookahead_and_missing_graph():
    graph = MapGraph.from_observation(synthetic_observations()["map"])
    assert graph.reachable_type_counts(0, 0) == {"RestSite": 1, "Elite": 1, "Boss": 1}
    assert (
        graph.best_path_score(
            0, 0, {"Monster": 1, "RestSite": 2, "Elite": 5, "Boss": 4}
        )
        == 10
    )
    assert graph.distance_to_next(0, 0, "Boss") == 2
    assert (
        graph.best_path_score(0, 0, {"monster": 1, "rest": 2, "elite": 5, "boss": 4})
        == 10
    )
    assert graph.best_path_score(0, 0, {"Monster": 1, "combat": 100}) == 1
    assert (
        graph.best_path_score(
            0, 0, {"Monster": 1, "RESTSITE": 20, "ELITE": 50, "BOSS": 40}
        )
        == 91
    )
    assert (
        graph.best_path_score(
            0, 0, {"Monster": 1, "RestSite": 2, "RESTSITE": 20, "Elite": 5, "Boss": 4}
        )
        == 10
    )
    assert (
        graph.best_path_score(
            0, 0, {"Monster": 1, "monster": 3, "rest": 7, "Elite": 5, "Boss": 4}
        )
        == 12
    )
    aliased_graph = MapGraph(nodes={(0, 0): {"type": "combat", "children": []}})
    assert aliased_graph.best_path_score(0, 0, {"Monster": 2, "combat": 99}) == 2
    assert graph.distance_to_next(0, 0, "boss") == 2
    assert MapGraph.from_observation({}).nodes == {}


def test_card_for_action_resolves_protocol_shapes():
    observation = synthetic_observations()["combat"]
    ctx = extract_context(observation)
    hand_card = observation["player"]["hand"][0]
    assert (
        card_for_action(
            ctx,
            {
                "kind": "play_card",
                "params": {"cardInstanceId": hand_card["cardInstanceId"]},
            },
        )
        == hand_card
    )
    assert (
        card_for_action(ctx, {"kind": "play_card", "params": {"handIndex": 0}})
        == hand_card
    )
    reward_card = {"id": "BASH", "type": "Attack", "renderedDesc": "desc"}
    assert (
        card_for_action(ctx, {"kind": "card_take", "params": reward_card})
        is reward_card
    )
    shop_params = {
        "entryType": "card",
        "id": "BASH",
        "cardType": "Attack",
        "title": "Bash",
        "energyCost": 2,
        "costsX": False,
        "starCost": 0,
        "upgrade": 0,
        "targetType": "AnyEnemy",
        "rarity": "Basic",
        "renderedDesc": "desc",
    }
    resolved = card_for_action(ctx, {"kind": "shop_buy", "params": shop_params})
    assert resolved == {
        "id": "BASH",
        "title": "Bash",
        "energyCost": 2,
        "costsX": False,
        "starCost": 0,
        "upgrade": 0,
        "targetType": "AnyEnemy",
        "rarity": "Basic",
        "renderedDesc": "desc",
        "type": "Attack",
    }
    assert card_for_action(ctx, {"kind": "end_turn", "params": {}}) == {}


@pytest.mark.parametrize(
    "name",
    [
        "NPlayerHand",
        "NCardGridSelectionScreen",
        "NCombatPileCardSelectScreen",
        "NChooseACardSelectionScreen",
        "NChooseABundleSelectionScreen",
    ],
)
def test_selection_decisions_resolve_for_all_screens(name):
    observation = synthetic_observations()[name]
    scope = observation["selectionScope"]
    decision = make_selection_decision(scope, [8, 5, 5, 99, 2])
    result = decision.resolve(observation)["selection"]
    indices = result.get("indices", [])
    assert len(indices) == len(set(indices))
    assert len(indices) >= scope["min"] and len(indices) <= scope["max"]
    assert set(indices) <= {candidate["index"] for candidate in scope["candidates"]}
    assert indices
    if scope["ordered"]:
        assert indices == [8, 5]


def test_selection_intents_and_safe_fallback():
    for screen, prompt, expected in (
        ("NPlayerHand", "选择1张牌来丢弃", "discard"),
        ("NCardGridSelectionScreen", "选择1张牌来消耗", "exhaust"),
        ("NCardGridSelectionScreen", "选择1张牌来移除", "remove"),
        ("NCardGridSelectionScreen", "选择1张牌来升级", "upgrade"),
        ("NCardGridSelectionScreen", "选择1张牌来变化", "transform"),
        ("NCardGridSelectionScreen", "复制一张牌", "duplicate"),
        ("NPlayerHand", "保留此牌", "retain"),
        ("NCombatPileCardSelectScreen", "回到手牌", "return_to_hand"),
        ("NCombatPileCardSelectScreen", "放回牌库顶", "put_on_deck"),
        ("NChooseACardSelectionScreen", "选择卡牌", "choose_card"),
        ("NChooseABundleSelectionScreen", "选择一组卡牌", "choose_bundle"),
    ):
        assert (
            classify_selection_intent({"screen": screen, "prompt": prompt}) == expected
        )
    cases = synthetic_observations()
    for observation in cases.values():
        decision = safe_fallback_decision(observation)
        decision.resolve(observation)

    cancel_scope = cases["NPlayerHand"]["selectionScope"]
    canceled = make_selection_decision(cancel_scope, [], prefer_cancel=True)
    assert canceled.resolve(cases["NPlayerHand"])["selection"]["mode"] == "cancel"


def test_base_arena_bot_dispatches_to_phase_hook():
    class Bot(BaseArenaBot):
        def decide_map(self, observation):
            return AgentDecision(action_id=observation["legalActions"][0]["actionId"])

    obs = synthetic_observations()["map"]
    decision = Bot().decide(obs)
    assert decision.action_id == 0
    decision.resolve(obs)


@pytest.mark.parametrize(
    "algorithm_id",
    [
        spec.id
        for spec in AlgorithmRegistry().list_algorithms()
        if spec.kind == "algorithm" and not spec.id.startswith("spirenet_")
    ],
)
def test_generated_algorithms_pass_synthetic_verifier(algorithm_id):
    registry = AlgorithmRegistry()
    spec = registry.get_algorithm(algorithm_id)
    character = spec.family.split("-", 1)[0].upper()
    if character not in {
        "IRONCLAD",
        "SILENT",
        "DEFECT",
        "REGENT",
        "NECROBINDER",
        "FOOL",
    }:
        character = "IRONCLAD"
    result = verify(algorithm_id, registry=registry, character=character)
    assert result["synthetic_cases"] >= 15
    assert result["synthetic_decisions"] == result["synthetic_cases"] * 2


def test_verify_bot_cli_emits_report(capsys):
    algorithm_id = next(
        spec.id
        for spec in AlgorithmRegistry().list_algorithms()
        if spec.kind == "algorithm"
    )
    assert main([algorithm_id]) == 0
    assert f'"algorithm_id": "{algorithm_id}"' in capsys.readouterr().out


def test_template_passes_synthetic_verifier(tmp_path):
    template = Path(__file__).parents[2] / "docs" / "ALGORITHM_TEMPLATE.py"
    (tmp_path / template.name).write_bytes(template.read_bytes())
    result = verify("careful_example", registry=AlgorithmRegistry(tmp_path))
    assert result["synthetic_cases"] >= 15
    assert result["default_params"] == {"block_weight": 2}


def test_verifier_rejects_reopened_card_reward_loop(tmp_path, monkeypatch):
    bot_dir = _registry(tmp_path, monkeypatch)
    source = """from ..base import AgentDecision
from ..sdk import BaseArenaBot, choose_action, safe_fallback_decision

class AgentImpl(BaseArenaBot):
    def decide_reward(self, observation):
        actions = observation["legalActions"]
        action = next(a for a in actions if a["kind"] == "reward_take")
        return choose_action(action)

    def decide_card_reward(self, observation):
        action = next(a for a in observation["legalActions"] if a["kind"] == "card_alternative")
        return choose_action(action)

    def decide_other(self, observation):
        return safe_fallback_decision(observation)

"""
    (bot_dir / "bot_a.py").write_text(source + _metadata(), encoding="utf-8")
    with pytest.raises(
        ValueError, match="Anti-loop check failed.*reward_take\\(CardReward\\)"
    ):
        verify("bot", registry=AlgorithmRegistry(bot_dir))


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("sse", [True, False])
def test_generate_bot_accepts_sse_and_json(monkeypatch, stream, sse):
    source = "print('铁甲')\n"
    if sse:
        body = (
            ': keepalive\n\ndata: {"choices": []}\n\n'
            'data: {"choices": [{"delta": {"reasoning_content": "ignore"}}]}\n\n'
            + "data: "
            + json.dumps({"choices": [{"delta": {"content": source[:7]}}]})
            + "\n\ndata: "
            + json.dumps({"choices": [{"delta": {"content": source[7:]}}]})
            + '\n\ndata: [DONE]\n\ndata: {"error": "after done"}\n'
        )
    else:
        body = json.dumps({"choices": [{"message": {"content": source}}]}, indent=2)

    def urlopen(request, *, timeout):
        payload = json.loads(request.data)
        assert payload["stream"] is stream
        assert payload["model"] == "test-model"
        assert 0 < timeout <= 300
        return BytesIO(body.encode())

    monkeypatch.setattr(generate_bot.urllib.request, "urlopen", urlopen)
    assert (
        generate_bot.request_model(
            "https://example.invalid/v1/chat/completions",
            "test-credential",
            "test-model",
            [],
            300,
            stream,
        )
        == source
    )


def test_generate_bot_streams_by_default_and_strips_thinking(monkeypatch):
    def urlopen(request, *, timeout):
        assert json.loads(request.data)["stream"] is True
        return BytesIO(b'data: {"choices": [{"delta": {"content": "ok"}}]}\n\n')

    monkeypatch.setattr(generate_bot.urllib.request, "urlopen", urlopen)
    assert (
        generate_bot.request_model("https://example.invalid", "test", "m", [], 300)
        == "ok"
    )
    assert (
        generate_bot.extract_code(
            "<think>```python\nwrong\n```</think>\n```python\nprint('ok')\n```"
        )
        == "print('ok')\n"
    )


@pytest.mark.parametrize("http_error", [True, False])
def test_generate_bot_redacts_api_errors(monkeypatch, http_error):
    credential = "test-credential"

    def urlopen(request, *, timeout):
        if http_error:
            raise urllib.error.HTTPError(
                request.full_url, 524, "timeout", {}, BytesIO(credential.encode())
            )
        return BytesIO(f'data: {{"error": "{credential}"}}\n\n'.encode())

    monkeypatch.setattr(generate_bot.urllib.request, "urlopen", urlopen)
    with pytest.raises(RuntimeError) as error:
        generate_bot.request_model("https://example.invalid", credential, "m", [], 300)
    assert credential not in str(error.value)
    assert "[REDACTED]" in str(error.value)
    assert ("HTTP 524" if http_error else "SSE error") in str(error.value)


@pytest.mark.parametrize(
    ("base", "suffix"),
    [
        ("https://example.invalid", "/v1/chat/completions"),
        ("https://example.invalid/v1", "/v1/chat/completions"),
        ("https://example.invalid/api/v3/", "/api/v3/chat/completions"),
        ("https://example.invalid/v12", "/v12/chat/completions"),
        (
            "https://example.invalid/api/v3?region=x",
            "/api/v3/chat/completions?region=x",
        ),
    ],
)
def test_generate_bot_endpoint_versions(base, suffix):
    assert generate_bot.endpoint(base) == f"https://example.invalid{suffix}"


@pytest.mark.parametrize("retry_succeeds", [True, False])
def test_generate_bot_retries_temperature_http_400(monkeypatch, retry_succeeds):
    payloads = []

    def urlopen(request, *, timeout):
        assert 0 < timeout <= 300
        payloads.append(json.loads(request.data))
        if len(payloads) == 1 or not retry_succeeds:
            raise urllib.error.HTTPError(
                request.full_url, 400, "error", {}, BytesIO(b"Unsupported temperature")
            )
        return BytesIO(b'data: {"choices": [{"delta": {"content": "ok"}}]}\n')

    monkeypatch.setattr(generate_bot.urllib.request, "urlopen", urlopen)
    if retry_succeeds:
        assert (
            generate_bot.request_model(
                "https://example.invalid", "test", "m", [], 300, max_tokens=32768
            )
            == "ok"
        )
    else:
        with pytest.raises(RuntimeError, match="HTTP 400: Unsupported temperature"):
            generate_bot.request_model(
                "https://example.invalid", "test", "m", [], 300, max_tokens=32768
            )
    assert payloads == [
        {
            "model": "m",
            "messages": [],
            "stream": True,
            "temperature": 0,
            "max_tokens": 32768,
        },
        {"model": "m", "messages": [], "stream": True, "max_tokens": 32768},
    ]


@pytest.mark.parametrize("passes", [True, False])
@pytest.mark.parametrize("repair_existing", [True, False])
def test_generate_bot_publishes_only_valid_isolated_candidate(
    monkeypatch, tmp_path, capsys, passes, repair_existing
):
    output = tmp_path / "bots" / "test_bot.py"
    output.parent.mkdir()
    neighbor = output.parent / "keep.py"
    neighbor.write_text("existing source", encoding="utf-8")
    attempts = []
    if repair_existing:
        output.write_text("# original\n", encoding="utf-8")

    def check_candidate(
        candidate, algorithm_id, metadata, *, character, ascension, live_steps
    ):
        assert (character, ascension, live_steps) == ("IRONCLAD", 0, 25)
        if repair_existing:
            assert output.read_text(encoding="utf-8") == "# original\n"
        else:
            assert not output.exists()
        assert candidate.name == output.name
        assert candidate.parent.parent == output.parent.parent
        assert list(candidate.parent.iterdir()) == [candidate]
        expected = "# original\n" if repair_existing and not attempts else "pass\n"
        assert candidate.read_text(encoding="utf-8") == expected
        assert algorithm_id == "test_bot"
        assert metadata == {
            "display_name": "Bot",
            "family": "Ironclad-A0",
            "color": "#abcdef",
        }
        attempts.append(candidate)
        if len(attempts) == 1 or not passes:
            raise ValueError("live verification failed")
        return {"algorithm_id": algorithm_id}

    monkeypatch.setattr(
        generate_bot,
        "read_env",
        lambda _: {"API_BASE_URL": "https://example.invalid", "API_KEY": "test-key"},
    )
    monkeypatch.setattr(generate_bot, "request_model", lambda *_, **__: "pass")
    monkeypatch.setattr(generate_bot, "check_candidate", check_candidate)
    args = [
        "--env-file",
        "dummy.env",
        "--model",
        "test-model",
        "--character",
        "IRONCLAD",
        "--ascension",
        "0",
        "--algorithm-id",
        "test_bot",
        "--display-name",
        "Bot",
        "--family",
        "Ironclad-A0",
        "--color",
        "#abcdef",
        "--output",
        str(output),
        "--max-repair",
        "1",
        "--live-steps",
        "25",
    ]
    if repair_existing:
        args.append("--repair-existing")
    if passes:
        assert generate_bot.main(args) == 0
        assert output.read_text(encoding="utf-8") == "pass\n"
        assert json.loads(capsys.readouterr().out)["repair_rounds"] == 1
    else:
        with pytest.raises(SystemExit, match="live verification failed"):
            generate_bot.main(args)
        if repair_existing:
            assert output.read_text(encoding="utf-8") == "# original\n"
        else:
            assert not output.exists()
    assert len(attempts) == 2
    assert not any(candidate.parent.exists() for candidate in attempts)
    assert neighbor.read_text(encoding="utf-8") == "existing source"


def test_silent_survivor_and_prompt_specialization():
    obs = synthetic_observations("SILENT", 4)["Survivor discard"]
    assert obs["effectiveConfig"] == {"character": "SILENT", "ascension": 4}
    assert obs["player"]["relics"][0]["id"] == "RING_OF_THE_SNAKE"
    assert not {"orbs", "stars"} & obs["player"].keys()
    scope = obs["selectionScope"]
    assert (scope["screen"], scope["min"], scope["max"]) == ("NPlayerHand", 1, 1)
    assert {card["id"] for card in scope["candidates"]} == {
        "STRIKE_SILENT",
        "DEFEND_SILENT",
    }
    prompt = generate_bot.build_system_prompt("SILENT", 0)
    assert "Anti-Loop State Machine Rules" in prompt
    assert "RING_OF_THE_SNAKE" in prompt and "Survivor" in prompt
    assert "Burning Blood" not in prompt


def test_candidate_live_gate_receives_staged_registry(tmp_path, monkeypatch):
    candidate = tmp_path / "candidate.py"
    template = Path(__file__).parents[2] / "docs" / "ALGORITHM_TEMPLATE.py"
    candidate.write_bytes(template.read_bytes())

    def fail_live(algorithm_id, max_decisions, *, registry, character, ascension):
        assert (algorithm_id, max_decisions, character, ascension) == (
            "careful_example",
            25,
            "SILENT",
            3,
        )
        assert registry.get_algorithm(algorithm_id).source_path == "bots/candidate.py"
        return {"error": "fixture failure"}

    monkeypatch.setattr(generate_bot, "verify", lambda *args, **kwargs: {})
    monkeypatch.setattr(generate_bot, "verify_live", fail_live)
    with pytest.raises(ValueError, match="Live verification failed: fixture failure"):
        generate_bot._validate_in_worker(
            candidate, "careful_example", character="SILENT", ascension=3, live_steps=25
        )


@pytest.mark.parametrize("reopens", [True, False])
def test_silent_reward_sequence_checks_after_other_reward(reopens):
    from sl2_arena.agents.verify_bot import _verify_reward_skip_loop

    class Bot(BaseArenaBot):
        def decide_reward(self, observation):
            actions = observation["legalActions"]
            if observation["decisionSeq"] == 3:
                assert actions[1]["params"]["type"] == "GoldReward"
                return AgentDecision(action_id=1)
            if observation["decisionSeq"] == 4 and not reopens:
                return AgentDecision(action_id=actions[-1]["actionId"])
            return AgentDecision(action_id=0)

        def decide_card_reward(self, observation):
            return AgentDecision(action_id=2)

    if reopens:
        with pytest.raises(ValueError, match="Anti-loop check failed"):
            _verify_reward_skip_loop(Bot(), "FLOWTEST", "SILENT", 0, "first")
    else:
        first = _verify_reward_skip_loop(Bot(), "FLOWTEST", "SILENT", 0, "first")
        assert first == _verify_reward_skip_loop(
            Bot(), "FLOWTEST", "SILENT", 0, "second"
        )
        assert first == (
            "verified",
            [
                ("reward_take", "CardReward"),
                ("card_alternative", "Skip"),
                ("reward_take", "GoldReward"),
                ("reward_skip", None),
            ],
        )


@pytest.mark.parametrize(
    "code",
    [
        "import os as operating_system",
        "from pathlib import Path",
        "from builtins import open as read_file",
        "open('marker', 'w')",
        "eval('1')",
        "exec('pass')",
        "__import__('socket')",
        "import random as rng\nrng.choice([1])",
        "from random import randint as pick",
        "import statistics as stats\nstats.random.random()",
        "from typing import get_type_hints",
        "from sl2_arena.agents.sdk import random as rng",
    ],
)
def test_candidate_ast_rejects_before_starting_worker(tmp_path, monkeypatch, code):
    candidate = tmp_path / "candidate.py"
    candidate.write_text(code)

    def unexpected_worker(*args, **kwargs):
        pytest.fail("unsafe source reached the validation worker")

    monkeypatch.setattr(generate_bot.subprocess, "run", unexpected_worker)
    with pytest.raises(ValueError, match="forbidden candidate"):
        generate_bot.validate(candidate, "example")


def test_candidate_validation_runs_with_only_allowed_environment(tmp_path, monkeypatch):
    candidate = tmp_path / "candidate.py"
    candidate.write_text(
        """
import random as rng
from sl2_arena.agents.sdk import BaseArenaBot, choose_action, make_selection_decision

class AgentImpl(BaseArenaBot):
    def _decide(self, observation):
        scope = observation.get("selectionScope")
        if scope:
            return make_selection_decision(scope, range(scope["min"]))
        actions = observation["legalActions"]
        score = rng.Random(1).random()
        return choose_action(actions[0], scored=[(actions[0], score)])

"""
        + _metadata(),
        encoding="utf-8",
    )
    for name in (
        "API_KEY",
        "OTHER_SECRET",
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "NIRI_SOCKET",
        "SL2_NATIVE_HUD_GUI_TEST",
        "SL2_PERSISTENT_GUI_TEST",
    ):
        monkeypatch.setenv(name, "parent-only")
    run = subprocess.run

    def check_env(*args, **kwargs):
        assert set(kwargs["env"]) == {"PATH", "PYTHONPATH"}
        return run(*args, **kwargs)

    monkeypatch.setattr(generate_bot.subprocess, "run", check_env)
    report = generate_bot.validate(candidate, "bot")
    assert report["algorithm_id"] == "bot"
    assert report["synthetic_fallbacks"] == report["empty_candidates"] == 0

    candidate.write_text(
        candidate.read_text().replace(
            "return choose_action(actions[0], scored=[(actions[0], score)])",
            "return choose_action(actions[0])",
        )
    )
    with pytest.raises(ValueError, match="empty top_candidates=True"):
        generate_bot.validate(candidate, "bot")


def test_verifier_detects_state_left_after_same_instance_reset(tmp_path):
    candidate = tmp_path / "candidate.py"
    candidate.write_text(
        """
from sl2_arena.agents.sdk import BaseArenaBot, choose_action, make_selection_decision

class AgentImpl(BaseArenaBot):
    calls = 0

    def _decide(self, observation):
        self.calls += 1
        if scope := observation.get("selectionScope"):
            return make_selection_decision(scope, range(scope["min"]))
        return choose_action(observation["legalActions"][0], summary=str(self.calls))

"""
        + _metadata()
    )
    with pytest.raises(ValueError, match="same-instance configure_run reset"):
        verify("bot", registry=AlgorithmRegistry(tmp_path))


def test_verify_live_counts_model_decisions_only_after_settlement(monkeypatch):
    from types import SimpleNamespace

    from sl2_arena import runner
    from sl2_arena.agents.spirenet import SpireNetAgent
    from sl2_arena.agents.verify_bot import verify_live

    agent = SpireNetAgent()
    decisions = iter(
        [
            AgentDecision(action_id=0),
            AgentDecision(action_id=0, fallback_used=True, summary="unmapped"),
            AgentDecision(action_id=0),
        ]
    )
    monkeypatch.setattr(agent, "decide_spire", lambda *_: next(decisions))
    registry = SimpleNamespace(create_agent=lambda _: agent)

    class FakeRunner:
        def __init__(self, timed, **kwargs):
            assert kwargs["headless"]
            self.timed = timed

        def run(self, *, max_decisions):
            discarded = self.timed.decide_spire({}, {}, None)
            fallback = self.timed.decide_spire({}, {}, None)
            model = self.timed.decide_spire({}, {}, None)
            self.timed.settle_spire(1, discarded, "committed", "takeover")
            self.timed.settle_spire(2, fallback, "committed")
            self.timed.settle_spire(3, model, "committed")
            self.timed.settle_spire(3, model, "committed")
            return SimpleNamespace(
                decisions=max_decisions, terminal={"execution_status": "stopped"}
            )

    monkeypatch.setattr(runner, "RunOrchestrator", FakeRunner)
    report = verify_live("spirenet_ironclad", 2, registry=registry)
    assert report["inference_attempts"] == 3
    assert report["model_attempts"] == 2
    assert report["model_decisions"] == 1
    assert report["fallback_reasons"] == {"unmapped": 1}
    assert "error" not in report
