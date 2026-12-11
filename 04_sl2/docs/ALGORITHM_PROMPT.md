# SL2 Arena algorithm authoring contract

Generate one self-contained Python module for `backend/sl2_arena/agents/bots/`. The registry imports every module in that directory and reads its `ALGORITHMS` mapping. Use the SDK and contracts documented here as implemented in `backend/sl2_arena/agents/sdk.py` and `agents/base.py`.

## Required module export

```python
from sl2_arena.agents.sdk import BaseArenaBot, ...

class IroncladA0Bot(BaseArenaBot):
    ...

ALGORITHMS = {
    "algorithm_id": (
        lambda params: IroncladA0Bot(),
        {
            "display_name": "Display name",
            "family": "Character-Ascension",
            "color": "#38bdf8",
            "version": "1.0.0",
            "description": "Short description",
        },
    ),
}
```

The ID and metadata must match the generation request. The factory accepts a dictionary and returns an `Agent`. `BaseArenaBot` dispatches `_decide` into phase hooks. Override `on_run_start(self, seed: str) -> None` only for resetting deterministic per-run state, then override applicable hooks. Every hook returns `AgentDecision`.

## SDK API reference

Signatures below reflect `sdk.py`. `AgentDecision` is defined in `agents/base.py`.

- `BaseArenaBot(Agent)` with `on_run_start(self, seed: str) -> None`, `configure_run(self, seed: str) -> None`, `_decide(self, observation: dict) -> AgentDecision`, and hooks `decide_selection(self, observation: dict, scope: dict)`, `decide_combat(self, observation: dict)`, `decide_card_reward(self, observation: dict)`, `decide_reward(self, observation: dict)`, `decide_map(self, observation: dict)`, `decide_shop(self, observation: dict)`, `decide_rest(self, observation: dict)`, `decide_event(self, observation: dict)`, `decide_treasure(self, observation: dict)`, `decide_act(self, observation: dict)`, and `decide_other(self, observation: dict)`, each returning `AgentDecision`.
- `GameContext` is a frozen dataclass with `observation`, phase/run fields (`awaiting`, `act_index`, `total_floor`, `room_type`, `encounter_id`, `character`, `ascension`, `bosses_defeated`), combat/player fields (`in_combat`, `turn`, `hp`, `max_hp`, `hp_ratio`, `block`, `gold`, `energy`, `max_energy`, `stars`), collections (`orbs`, `relics`, `potions`, `open_potion_slots`, `master_deck`, `hand`, `hand_by_id`, `draw_pile_count`, `draw_pile_composition`, `discard_pile`, `exhaust_pile`, `enemies`, `living_enemies`, `hittable_enemies`, `enemies_by_id`, `allies`), and optional `map_data`, `event_data`.
- `extract_context(observation: dict) -> GameContext`.
- `card_for_action(ctx: GameContext, action: dict) -> dict` resolves the full card for `play_card`, `card_take`, and card `shop_buy` actions. For `play_card`, use `cardInstanceId` with `handIndex` fallback. `card_take.params` is itself the detailed card. Card shop items normalize `type` from `type` or `cardType`.
- `CardFeatures` fields are `damage`, `hits`, `total_damage`, `is_aoe`, `block`, `heal`, `draw`, `energy_gain`, `star_gain`, `apply_vulnerable`, `apply_weak`, `apply_poison`, `gain_strength`, `gain_dexterity`, `gain_focus`, `exhausts`, `ethereal`, `innate`, `retains`, `unplayable`, `is_curse_or_status`, `is_x_cost`, `energy_cost`, `star_cost`, `card_type`, `rarity`, `upgraded`, `has_enchantment`, `has_affliction`, `triggers_selection`; method `can_kill(self, enemy: dict) -> bool`.
- `EffectFeatures` fields are `damage`, `block`, `heal`, `max_hp_gain`, `max_hp_loss`, `hp_loss`, `gold_gain`, `gold_loss`, `draw`, `energy_gain`, `upgrade_card`, `remove_card`, `transform_card`, `curse_risk`, `obtain_relic`, `obtain_potion`, `obtain_card`, `aoe`.
- `parse_card_features(card: dict | str) -> CardFeatures`; `parse_effect_text(text: str) -> EffectFeatures`.
- `enemy_incoming_damage(enemy: dict) -> int`; `enemy_attack_hits(enemy: dict) -> int`; `enemy_intent_tags(enemy: dict) -> tuple[str, ...]`; `total_incoming_damage(enemies: Iterable[dict]) -> int`; `unblocked_damage(player: dict, enemies: Iterable[dict]) -> int`; `effective_hp(enemy: dict) -> int`; `target_enemy_for_action(ctx: GameContext, action: dict) -> dict | None`.
- `group_actions(actions: Iterable[dict]) -> dict[str, list[dict]]`; `classify_shop_action(action: dict) -> str` returns `"leave"` for `shop_leave`; `classify_reward_action(action: dict) -> str` returns `"skip"` for `reward_skip`; `classify_rest_action(action: dict) -> str`; `classify_card_alternative(action: dict) -> str`; `classify_selection_intent(scope: dict) -> str`.
- `make_selection_decision(scope: dict, ranked_indices: Iterable[int], *, prefer_cancel=False, prefer_min=True, summary="", thinking="") -> AgentDecision`.
- `MapGraph` is a frozen dataclass with `nodes`, `current_coord`, `boss_coord`, `second_boss_coord`, `act_index`. Methods: `from_observation(cls, observation: dict) -> MapGraph`, `reachable_type_counts(self, col: int, row: int) -> dict[str, int]`, `best_path_score(self, col: int, row: int, weights: dict[str, float]) -> float`, `distance_to_next(self, col: int, row: int, node_type: str) -> int | None`.
- `deterministic_rng(seed: str, decision_seq: int, salt: str = "") -> random.Random`.
- `choose_action(action: dict, *, summary="", thinking="", scored=()) -> AgentDecision`; `safe_fallback_decision(observation: dict, reason="安全兜底") -> AgentDecision`.
- `AgentDecision` fields are `action_id: int | None`, `indices: tuple[int, ...] | None`, `cancel: bool`, `thinking: str`, `summary: str`, `latency_ms: int`, `tokens: dict[str, int]`, `fallback_used: bool`, `top_candidates: tuple[dict, ...]`, `decision_summary: str`. `resolve(observation: dict) -> dict` verifies that its action or selection is currently legal.

Import the listed helpers and classes directly from `sl2_arena.agents.sdk`. That module defines the SDK helpers and imports `Agent` and `AgentDecision` from `sl2_arena.agents.base`.

## Observation protocol

An observation is a JSON object with run and decision identity (`runId`, `decisionSeq`, `observationVersion`), phase (`awaiting`, `roomType`), run progress (`effectiveConfig.character`, `effectiveConfig.ascension`, `actIndex`, `totalFloor`, `bossesDefeated`), `encounterId`, `combat`, `player`, `enemies`, `allies`, `map`, `event`, `terminal`, `legalActions`, and optional `selectionScope`. `legalActions` rows contain integer `actionId`, string `kind`, stable `handle`, and object `params`. Choose only a supplied action ID. The 15 action kinds exercised by the synthetic verifier are `play_card`, `end_turn`, `use_potion`, `drop_potion`, `card_take`, `card_alternative`, `reward_take`, `reward_skip`, `shop_buy`, `shop_leave`, `treasure_open`, `act_proceed`, `map_go`, `event_choose`, and `rest_choose`.

`awaiting` routes decision phases: `none` means combat/ordinary action, with room context distinguishing other actions; other common values are `card`, `reward`, `map`, `shop`, `rest`, `event`, `treasure`, `act`, and `select`. Never infer a legal action that is absent from `legalActions`.

`player` includes character, HP/max HP, block, gold, energy/max energy, stars, `hand`, `masterDeck`, `drawPile`, discard/exhaust piles, relics, potions, and orbs. Card objects may include `cardInstanceId`, `id`, `name`, `type` or `cardType`, target type, costs, rarity, upgrade state, and `renderedDesc`. `masterDeck[*]` is a full descriptive card entry with name, instance/id, costs, rarity, and rendered description. `relics[*].renderedDesc` and `potions[*].renderedDesc` expose localized descriptions. Empty potion slots carry `empty: true`, `id: null`, slot number, and empty description.

`enemies[*]` exposes instance/model identity, HP, block, dead/hittable state, powers and intent rows. Intent rows can include type, damage, totalDamage, and repeats. `map` contains act index, current/boss coordinates and nodes with `col`, `row`, `type`, and child coordinates. It is a directed acyclic route graph, so use `MapGraph` for reachable future route evaluation. `event` carries event identity/title/description/finished state when present.

`shop_buy.params.entryType` is one of `card`, `relic`, `potion`, `card_removal`, `other`. Details may include cost, item identity, card attributes, title and `renderedDesc`. `reward_take.params` identifies reward type and may carry gold, relic, potion, or card choices. Event and rest choices include IDs, titles/descriptions and indices.

Use only the actual action fields shown here. In particular, a play action carries card identity in `params.cardInstanceId` and target identity in `params.targetHandle`. Never invent `params.card` or `params.target`.

```json
{"actionId":0,"kind":"play_card","params":{"cardInstanceId":"card#1:STRIKE_IRONCLAD","handIndex":0,"targetHandle":"enemy#1"}}
{"actionId":1,"kind":"card_take","params":{"id":"BASH","name":"Bash","type":"Attack","energyCost":2,"upgrade":0,"renderedDesc":"造成伤害。"}}
{"actionId":2,"kind":"reward_take","params":{"type":"GoldReward","gold":20}}
{"actionId":3,"kind":"reward_skip","params":{}}
{"actionId":4,"kind":"shop_buy","params":{"entryType":"card","id":"BASH","cardType":"Attack","cost":45}}
{"actionId":5,"kind":"shop_leave","params":{}}
{"actionId":6,"kind":"map_go","params":{"col":0,"row":1,"type":"RestSite"}}
```

```json
{"selectionScope":{"selectionId":"pick-1","screen":"NPlayerHand","prompt":"选择 1 张牌来弃置","min":1,"max":1,"allowEmpty":false,"cancelable":true,"ordered":false,"candidates":[{"index":0,"handle":"card#1","id":"STRIKE_IRONCLAD","type":"Attack"}]}}
```

Map node types use these exact canonical spellings: `Monster`, `Elite`, `RestSite`, `Shop`, `Treasure`, `Unknown`, `Boss`, and `SecondBoss`. MapGraph also accepts common case and aliases such as `combat`, `rest`, and `event` for lookup and weights. Exact canonical weight keys take priority.

There are five selection screen families in the current verifier: `NPlayerHand`, `NCardGridSelectionScreen`, `NCombatPileCardSelectScreen`, `NChooseACardSelectionScreen`, and `NChooseABundleSelectionScreen`. `selectionScope` contains `selectionId`, `screen`, `prompt`, `min`, `max`, `allowEmpty`, `cancelable`, `ordered`, and candidate objects with unique integer `index`, handle, and relevant card data. Return indices, not action IDs. Honor count bounds, candidate indices, cancellation rules, and preserve ranking order only when `ordered` is true.

Bots receive `public_view(observation)`. It recursively strips audit data, RNG state/counters, raw and canonical seed fields, and HUD control events. The draw pile contains only `count` and aggregate `composition`, never ordered hidden cards. Do not depend on removed fields or attempt to reconstruct hidden information.

## Decision quality and runtime requirements

### Anti-Loop State Machine Rules (MANDATORY)

1. After `reward_take(CardReward)`, choosing `card_alternative(Skip)` returns to `awaiting == "reward"` on the same floor with that `CardReward` still present. Track skipped card rewards by `(act_index, total_floor)`, reset this state in `on_run_start`, and choose `reward_skip` or another unskipped reward instead of reopening the skipped `CardReward`.
2. Always use `card_for_action(ctx, action)` to resolve card details and `target_enemy_for_action(ctx, action)` to resolve the selected enemy. This keeps action reasoning tied to the protocol's actual fields and current legal targets.
3. Never repeat non-advancing shop or event actions indefinitely. Track attempted choices for the current screen and take a legal leave/proceed/alternative action when a choice does not advance it.

Make decisions deterministic for the same observation and run seed. Do not use process-global randomness, wall-clock values, filesystem/network access, or mutable shared state. If randomized tie-breaking is valuable, use `deterministic_rng` keyed by seed, `decisionSeq`, and a stable purpose salt. Keep per-run state reset in `on_run_start`.

Every decision must be exception-free for valid protocol observations, including empty/optional fields and all selection screens. Use `safe_fallback_decision` when a specialized rule cannot resolve a valid choice. Return only legal action IDs and valid selections. Keep average decision time well under 1000 ms, ideally below 5 ms. Avoid expensive search, imports, or repeated parsing in the hot path.

Provide a concise, human-readable Chinese `decision_summary` and up to three ranked `top_candidates` for HUD viewers. Candidate rows use `{"action_id": int, "score": finite_number}`. Prefer `choose_action(..., summary=..., scored=...)` for action choices. Explain the tactical reason in the summary without exposing hidden information. Keep `thinking` optional and brief.

## Character and ascension specialization template

For each generated bot, explicitly state its character, ascension, starting relic, combat economy, scaling plan, route appetite, healing/removal priorities, consumable policy, and selection-screen intent. Separate in-combat and out-of-combat priorities.

### IRONCLAD A0 filled specialization

- Starting relic and sustain: account for Burning Blood healing after combat. Treat it as expected recovery, not a reason to take preventable lethal damage. Compare current HP and upcoming route danger when choosing rest healing.
- Damage versus block economy: spend energy on damage when it prevents enemy turns or secures lethal. Against unavoidable attacks, value block up to expected unblocked damage, then consider scaling, draw, and efficient attacks. Do not over-block without a concrete benefit.
- Lethal priority: evaluate target HP plus block, targetability, multi-hit damage, Vulnerable, and attack order. Prefer legal lethal lines, especially against dangerous attackers, while respecting card costs and target rules.
- Synergy: value Vulnerable with multi-hit/high-damage attacks, Weak against incoming attacks, Strength with repeated attacks, and Exhaust effects that enable draw, scaling, or exhaust synergies. Account for statuses/curses and finite deck cycles.
- Deck discipline: add cards only when they improve the deck's plan or solve a current weakness. Prefer removing weak starter cards when affordable and evaluate upgrades by repeated value and key breakpoints.
- Act routing: use `MapGraph` on the map DAG. Balance elite/reward opportunities against HP, deck strength, potion resources, and reachable rest sites. Compare full reachable paths rather than only the next node.
- Potion discipline: preserve strong potions for Elites and bosses when safe, but use them to prevent death or materially improve a dangerous combat. Consider potion-slot opportunity cost before taking replacements.
- Intent-aware selection: use `selectionScope.prompt`, screen, candidate descriptions and intent classifiers to choose upgrades, discards, exhausts, returns, transforms, and bundles. Honor `min`, `max`, `allowEmpty`, `cancelable`, and `ordered` exactly.

For another character or ascension, replace this filled section with a specialization that reflects that character's actual resources and constraints. Do not claim mechanics absent from the observation or SDK.
