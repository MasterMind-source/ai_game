"""Deterministic helpers for algorithms consuming Protocol 0.4 observations.

The module has no I/O and depends only on the standard library and the agent
decision contract. Observation fields are intentionally accessed defensively so
older protocol captures remain usable.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
import hashlib
import json
import math
import random
import re
from typing import Any

from .base import Agent, AgentDecision


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _number(value: Any, default: int = 0) -> int:
    if type(value) is int:
        return value
    return int(value) if isinstance(value, float) and math.isfinite(value) else default


def _id(entity: dict) -> str | None:
    value = entity.get("id") or entity.get("powerId") or entity.get("relicId")
    return value if isinstance(value, str) else None


def get_power(entity: dict, power_id: str) -> dict | None:
    for power in _list(_dict(entity).get("powers")):
        if _id(_dict(power)) == power_id:
            return power
    return None


def has_power(entity: dict, power_id: str) -> bool:
    return get_power(entity, power_id) is not None


def has_relic(player: dict, relic_id: str) -> bool:
    return get_relic(player, relic_id) is not None


def get_relic(player: dict, relic_id: str) -> dict | None:
    data = _dict(player)
    for relic in _list(data.get("relicDetails")) + _list(data.get("relics")):
        if isinstance(relic, str) and relic == relic_id:
            return {"id": relic}
        if _id(_dict(relic)) == relic_id:
            return relic
    return None


def potion_at_slot(player: dict, slot: int) -> dict | None:
    """Return the item in a slot, treating an empty slot as None."""
    for index, potion in enumerate(_list(_dict(player).get("potions"))):
        entry = _dict(potion)
        if entry.get("slot", index) == slot:
            if entry.get("id") and not entry.get("empty"):
                return entry
            return {"id": potion} if isinstance(potion, str) and potion else None
    return None


def open_potion_slots(player: dict) -> tuple[int, ...]:
    """Return free slot numbers in ascending order."""
    data = _dict(player)
    potions = _list(data.get("potions"))
    count = max(len(potions), _number(data.get("maxPotionCount")))
    return tuple(slot for slot in range(count) if potion_at_slot(data, slot) is None)


@dataclass(frozen=True)
class GameContext:
    """Typed convenience view over a single public observation."""

    observation: dict
    awaiting: str
    act_index: int
    total_floor: int
    room_type: str
    encounter_id: str | None
    character: str | None
    ascension: int
    bosses_defeated: int
    in_combat: bool
    turn: int
    hp: int
    max_hp: int
    hp_ratio: float
    block: int
    gold: int
    energy: int
    max_energy: int
    stars: int
    orbs: tuple[dict, ...]
    relics: tuple[Any, ...]
    potions: tuple[Any, ...]
    open_potion_slots: tuple[int, ...]
    master_deck: tuple[dict, ...]
    hand: tuple[dict, ...]
    hand_by_id: dict[str, dict]
    draw_pile_count: int
    draw_pile_composition: tuple[dict, ...]
    discard_pile: tuple[dict, ...]
    exhaust_pile: tuple[dict, ...]
    enemies: tuple[dict, ...]
    living_enemies: tuple[dict, ...]
    hittable_enemies: tuple[dict, ...]
    enemies_by_id: dict[str, dict]
    allies: tuple[dict, ...]
    map_data: dict | None
    event_data: dict | None


def extract_context(observation: dict) -> GameContext:
    """Read both live observations and older captures with omitted fields."""
    obs = _dict(observation)
    player = _dict(obs.get("player"))
    combat = _dict(obs.get("combat"))
    config = _dict(obs.get("effectiveConfig"))
    hand = _records(player.get("hand"))
    enemies = _records(obs.get("enemies"))
    living = tuple(enemy for enemy in enemies if _living(enemy))
    hittable = tuple(enemy for enemy in living if enemy.get("hittable", True))
    by_id = {
        str(enemy.get("enemyInstanceId") or enemy.get("id")): enemy
        for enemy in enemies
        if enemy.get("enemyInstanceId") or enemy.get("id")
    }
    draw = _dict(player.get("drawPile"))
    hp = _number(player.get("hp"))
    max_hp = _number(player.get("maxHp"))
    potions = tuple(_list(player.get("potions")))
    return GameContext(
        observation=obs,
        awaiting=obs.get("awaiting") or "none",
        act_index=_number(obs.get("actIndex")),
        total_floor=_number(obs.get("totalFloor")),
        room_type=obs.get("roomType") or "none",
        encounter_id=obs.get("encounterId")
        if isinstance(obs.get("encounterId"), str)
        else None,
        character=player.get("character") or config.get("character"),
        ascension=_number(config.get("ascension", obs.get("ascension"))),
        bosses_defeated=_number(obs.get("bossesDefeated")),
        in_combat=bool(combat.get("inCombat", obs.get("inCombat", False))),
        turn=_number(combat.get("turn", player.get("turn"))),
        hp=hp,
        max_hp=max_hp,
        hp_ratio=hp / max_hp if max_hp > 0 else 0.0,
        block=_number(player.get("block")),
        gold=_number(player.get("gold")),
        energy=_number(player.get("energy")),
        max_energy=_number(player.get("maxEnergy")),
        stars=_number(player.get("stars")),
        orbs=_records(player.get("orbs")),
        relics=tuple(_list(player.get("relics"))),
        potions=potions,
        open_potion_slots=open_potion_slots(player),
        master_deck=_records(player.get("masterDeck")),
        hand=hand,
        hand_by_id={
            str(c.get("cardInstanceId")): c for c in hand if c.get("cardInstanceId")
        },
        draw_pile_count=_number(draw.get("count", player.get("draw"))),
        draw_pile_composition=_records(draw.get("composition")),
        discard_pile=_records(player.get("discardPile")),
        exhaust_pile=_records(player.get("exhaustPile")),
        enemies=enemies,
        living_enemies=living,
        hittable_enemies=hittable,
        enemies_by_id=by_id,
        allies=_records(obs.get("allies")),
        map_data=_dict(obs.get("map")) or None,
        event_data=_dict(obs.get("event")) or None,
    )


def _records(value: Any) -> tuple[dict, ...]:
    return tuple(item for item in _list(value) if isinstance(item, dict))


def _living(enemy: dict) -> bool:
    return not enemy.get("dead") and _number(enemy.get("hp"), 1) > 0


def _attack_repeats(intent: dict) -> int:
    return max(1, _number(intent.get("repeats", intent.get("hits")), 1))


def enemy_incoming_damage(enemy: dict) -> int:
    """Sum attack intent totals before player block, ignoring dead enemies."""
    enemy = _dict(enemy)
    if not _living(enemy):
        return 0
    total = 0
    for intent in _records(enemy.get("intents")):
        total += max(
            0,
            _number(
                intent.get("totalDamage"),
                _number(intent.get("damage")) * _attack_repeats(intent),
            ),
        )
    return total


def enemy_attack_hits(enemy: dict) -> int:
    """Count attacks including hits currently reduced to zero damage."""
    enemy = _dict(enemy)
    if not _living(enemy):
        return 0
    return sum(
        _attack_repeats(intent)
        for intent in _records(enemy.get("intents"))
        if _intent_tag(intent) == "attack"
    )


def _intent_tag(intent: dict) -> str:
    name = str(
        intent.get("type") or intent.get("intent") or intent.get("name") or ""
    ).lower()
    if (
        "attack" in name
        or "deathblow" in name
        or "totalDamage" in intent
        or "damage" in intent
    ):
        return "attack"
    for tag in ("debuff", "buff", "summon", "sleep", "escape", "heal", "stun"):
        if tag in name:
            return tag
    if "defend" in name or "block" in name:
        return "block"
    return "debuff" if "status" in name else "unknown"


def enemy_intent_tags(enemy: dict) -> tuple[str, ...]:
    """Return unique intent categories in sorted order."""
    return tuple(
        sorted(
            {_intent_tag(intent) for intent in _records(_dict(enemy).get("intents"))}
        )
    )


def total_incoming_damage(enemies: Iterable[dict]) -> int:
    return sum(enemy_incoming_damage(_dict(enemy)) for enemy in enemies)


def unblocked_damage(player: dict, enemies: Iterable[dict]) -> int:
    return max(0, total_incoming_damage(enemies) - _number(_dict(player).get("block")))


def effective_hp(enemy: dict) -> int:
    item = _dict(enemy)
    return max(0, _number(item.get("hp")) + _number(item.get("block")))


def target_enemy_for_action(ctx: GameContext, action: dict) -> dict | None:
    """Resolve an explicit enemy target, if it is still hittable."""
    params = _dict(_dict(action).get("params"))
    target_id = (
        params.get("targetHandle")
        or params.get("targetEnemyInstanceId")
        or params.get("enemyInstanceId")
    )
    target = ctx.enemies_by_id.get(str(target_id))
    return target if target in ctx.hittable_enemies else None


def card_for_action(ctx: GameContext, action: dict) -> dict:
    """Resolve the detailed card represented by a legal action."""
    action = _dict(action)
    params = _dict(action.get("params"))
    kind = action.get("kind")
    if kind == "play_card":
        card = ctx.hand_by_id.get(params.get("cardInstanceId"))
        if card is not None:
            return card
        hand_index = params.get("handIndex")
        if type(hand_index) is int and 0 <= hand_index < len(ctx.hand):
            return ctx.hand[hand_index]
        return {}
    if kind == "card_take":
        return params
    if kind == "shop_buy" and classify_shop_action(action) == "card":
        card = {
            key: params[key]
            for key in (
                "id",
                "name",
                "title",
                "energyCost",
                "costsX",
                "starCost",
                "upgrade",
                "targetType",
                "rarity",
                "renderedDesc",
            )
            if key in params
        }
        card["type"] = params.get("type") or params.get("cardType")
        return card
    return {}


_NUM = r"(\d+)"
_DAMAGE = r"造成\s*" + _NUM + r"\s*点?伤害"
_AOE = r"所有(?:玩家和)?敌人|全体敌人|每个敌人|每名敌人"
_ACTION_CLAUSE = r"[^。；;，,\n]*?"
_HIT_COUNTS = {
    "一": 1,
    "两": 2,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}
_HITS = r"(\d+|[一两二三四五六七八九十Xx])\s*次"
_FORMATTING = re.compile(r"\[/?(?!能量\]|星辉\])[\w]+(?:=[^\]]+)?\]")


def _amount(text: str, pattern: str) -> int:
    match = re.search(pattern, text)
    return int(match[1]) if match else 0


def _resource_gain(text: str, resource: str) -> int:
    total = 0
    pattern = rf"(?:{_NUM}\s*点?\s*)?(?:\[{resource}\]|{resource})"
    for clause in re.split(r"[。；;，,\n]", text):
        icon_only = re.fullmatch(rf"(?:\s*(?:\d+\s*)?\[{resource}\])+\s*", clause)
        for match in re.finditer(pattern, clause):
            prefix = clause[: match.start()]
            verbs = re.findall(
                r"获得|得到|失去|消耗|耗能|花费|支付|使用|需要|每个", prefix
            )
            if icon_only or (verbs and verbs[-1] in ("获得", "得到")):
                total += int(match[1]) if match[1] else 1
    return total


@dataclass(frozen=True)
class EffectFeatures:
    damage: int = 0
    block: int = 0
    heal: int = 0
    max_hp_gain: int = 0
    max_hp_loss: int = 0
    hp_loss: int = 0
    gold_gain: int = 0
    gold_loss: int = 0
    draw: int = 0
    energy_gain: int = 0
    upgrade_card: bool = False
    remove_card: bool = False
    transform_card: bool = False
    curse_risk: bool = False
    obtain_relic: bool = False
    obtain_potion: bool = False
    obtain_card: bool = False
    aoe: bool = False


@dataclass(frozen=True)
class CardFeatures:
    damage: int = 0
    hits: int = 1
    total_damage: int = 0
    is_aoe: bool = False
    block: int = 0
    heal: int = 0
    draw: int = 0
    energy_gain: int = 0
    star_gain: int = 0
    apply_vulnerable: int = 0
    apply_weak: int = 0
    apply_poison: int = 0
    gain_strength: int = 0
    gain_dexterity: int = 0
    gain_focus: int = 0
    exhausts: bool = False
    ethereal: bool = False
    innate: bool = False
    retains: bool = False
    unplayable: bool = False
    is_curse_or_status: bool = False
    is_x_cost: bool = False
    energy_cost: int = 0
    star_cost: int = 0
    card_type: str = ""
    rarity: str = ""
    upgraded: bool = False
    has_enchantment: bool = False
    has_affliction: bool = False
    triggers_selection: bool = False

    def can_kill(self, enemy: dict) -> bool:
        """Compare parsed damage with a live target's HP plus block."""
        return (
            _living(_dict(enemy))
            and self.total_damage > 0
            and self.total_damage >= effective_hp(enemy)
        )


def parse_card_features(card: dict | str) -> CardFeatures:
    """Combine a card or shop action payload with features from its zhs text.

    Text describes potential effects. Conditional triggers and in-combat
    modifiers may change the realised amounts.
    """
    data = _dict(card)
    text = _FORMATTING.sub(
        "", card if isinstance(card, str) else data.get("renderedDesc") or ""
    )
    effect = _parse_effect(text)
    energy_cost = _number(data.get("energyCost"))
    hit_match = re.search(r"(?:攻击|命中)\s*" + _HITS, text) or re.search(
        _DAMAGE + r"\s*" + _HITS, text
    )
    if hit_match:
        count = hit_match[hit_match.lastindex]
        hits = int(count) if count.isdecimal() else _HIT_COUNTS.get(count, energy_cost)
    else:
        hits = 1
    card_type = data.get("cardType") or data.get("type") or ""

    def keyword(pattern: str) -> bool:
        return bool(
            re.search(rf"(?:^|[。\n；;])\s*(?:{pattern})\s*(?=[。\n；;]|$)", text)
        )

    def debuff(name: str) -> int:
        return _amount(
            text, r"(?:施加|给予|附加)" + _ACTION_CLAUSE + _NUM + rf"\s*层?{name}"
        )

    def buff(name: str) -> int:
        return _amount(
            text, r"(?:获得|得到)" + _ACTION_CLAUSE + _NUM + rf"\s*点?{name}"
        )

    selection = re.search(
        r"(?:丢弃|弃置|弃掉|消耗|选择)\s*(?:\d+|[一两二三四五六七八九十Xx任意]+)\s*(?:张|组)|放回牌库顶",
        text,
    )
    return CardFeatures(
        damage=effect.damage,
        hits=hits,
        total_damage=effect.damage * hits,
        is_aoe=effect.aoe or data.get("targetType") == "AllEnemies",
        block=effect.block,
        heal=effect.heal,
        draw=effect.draw,
        energy_gain=effect.energy_gain,
        star_gain=_resource_gain(text, "星辉"),
        apply_vulnerable=debuff("易伤"),
        apply_weak=debuff("虚弱"),
        apply_poison=debuff("中毒"),
        gain_strength=buff("力量"),
        gain_dexterity=buff("敏捷"),
        gain_focus=buff("集中"),
        exhausts=keyword("消耗"),
        ethereal=keyword("虚无"),
        innate=keyword("固有"),
        retains=keyword("保留"),
        unplayable=keyword("无法(?:被)?打出|不能(?:被)?打出"),
        is_curse_or_status=card_type.lower() in {"curse", "status"},
        is_x_cost=bool(data.get("costsX"))
        or str(data.get("energyCost", "")).upper() == "X",
        energy_cost=energy_cost,
        star_cost=_number(data.get("starCost")),
        card_type=card_type,
        rarity=data.get("rarity") or "",
        upgraded=bool(data.get("upgraded")) or _number(data.get("upgrade")) > 0,
        has_enchantment=bool(data.get("enchantment")),
        has_affliction=bool(data.get("affliction")),
        triggers_selection=bool(
            selection
            and "随机" not in text[max(0, selection.start() - 2) : selection.start()]
        ),
    )


def parse_effect_text(text: str) -> EffectFeatures:
    """Extract numeric and categorical signals from a zhs option or item."""
    return _parse_effect(_FORMATTING.sub("", text or ""))


def _parse_effect(text: str) -> EffectFeatures:
    def match(pattern: str) -> bool:
        return bool(re.search(pattern, text))

    def amount(pattern: str) -> int:
        return _amount(text, pattern)

    max_hp = r"最大生命(?:值)?"
    gold = r"(?:金币|金钱)"
    life = r"(?:生命(?:值)?|HP)"
    gain = r"(?:获得|得到|获取)"
    loss = r"(?:失去|支付|花费)"
    count = _NUM + r"\s*点?\s*"
    card = r"(?:卡?牌(?:组)?|[一两二三\d]+张|防御|打击)"
    return EffectFeatures(
        damage=amount(_DAMAGE),
        block=amount(r"获得\s*" + count + r"格挡"),
        heal=amount(r"(?:回复|恢复|治疗)\s*" + count + life)
        or amount(
            r"(?:回复|恢复)" + _ACTION_CLAUSE + max_hp + r"的\d+%\s*[（(]" + _NUM
        ),
        max_hp_gain=amount(r"(?:获得|提高|增加)\s*" + count + max_hp)
        or amount(max_hp + r"\s*(?:提高|增加)\s*" + _NUM),
        max_hp_loss=amount(r"(?:失去|降低|减少)\s*" + count + max_hp)
        or amount(max_hp + r"\s*(?:降低|减少|失去)\s*" + _NUM),
        hp_loss=amount(r"失去\s*" + count + life)
        or amount(r"受到\s*" + count + r"伤害"),
        gold_gain=amount(gain + r"\s*" + count + gold),
        gold_loss=amount(loss + r"\s*" + count + gold),
        draw=amount(r"(?<!少)(?:抽取?|摸)\s*" + _NUM + r"\s*张"),
        energy_gain=_resource_gain(text, "能量"),
        upgrade_card=match(r"升级" + _ACTION_CLAUSE + card),
        remove_card=match(
            r"(?:移除|删除)"
            + _ACTION_CLAUSE
            + card
            + "|"
            + card
            + _ACTION_CLAUSE
            + r"移除"
        ),
        transform_card=match(
            r"(?:转化|变化|转换)"
            + _ACTION_CLAUSE
            + card
            + "|"
            + card
            + _ACTION_CLAUSE
            + r"(?:变化|转化)"
        ),
        curse_risk="诅咒" in text,
        obtain_relic=match(gain + _ACTION_CLAUSE + r"遗物"),
        obtain_potion=match(gain + _ACTION_CLAUSE + r"药水"),
        obtain_card=match(
            gain
            + _ACTION_CLAUSE
            + r"(?:卡牌|张[^。；;，,\n]*牌)|添加到[^。；;，,\n]*牌组"
        ),
        aoe=match(_AOE),
    )


def group_actions(actions: Iterable[dict]) -> dict[str, list[dict]]:
    """Group legal actions by kind, preserving their order within each group."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for action in actions:
        groups[action["kind"]].append(action)
    return dict(groups)


def classify_shop_action(action: dict) -> str:
    if _dict(action).get("kind") == "shop_leave":
        return "leave"
    params = _dict(_dict(action).get("params"))
    kind = params.get("entryType")
    if kind in ("card", "relic", "potion", "card_removal", "other"):
        return kind
    entry = " ".join(
        str(params.get(key, "")) for key in ("type", "entry", "kind", "id")
    ).lower()
    if "removal" in entry:
        return "card_removal"
    if "cardType" in params or "energyCost" in params:
        return "card"
    for name in ("card", "relic", "potion"):
        if name in entry:
            return name
    return "other"


def classify_reward_action(action: dict) -> str:
    if _dict(action).get("kind") == "reward_skip":
        return "skip"
    params = _dict(_dict(action).get("params"))
    text = " ".join(
        str(params.get(k, "")) for k in ("type", "id", "handle", "rewardType")
    ).lower()
    for key in ("gold", "relic", "potion", "card"):
        if key in text or ("cards" if key == "card" else key) in params:
            return key
    return "other"


def classify_rest_action(action: dict) -> str:
    params = _dict(_dict(action).get("params"))
    text = " ".join(
        str(params.get(k, "")) for k in ("type", "option", "id", "title")
    ).lower()
    for key, words in {
        "heal": ("heal", "休息", "恢复"),
        "smith": ("smith", "锻造", "升级"),
        "dig": ("dig", "挖掘"),
        "lift": ("lift", "举重"),
        "recall": ("recall", "回忆"),
        "toke": ("toke", "吸食"),
    }.items():
        if any(word in text for word in words):
            return key
    return "other"


def classify_card_alternative(action: dict) -> str:
    params = _dict(action.get("params"))
    text = " ".join(
        str(value)
        for value in (
            action.get("handle"),
            action.get("label"),
            params.get("type"),
            params.get("id"),
            params.get("title"),
        )
    )
    return "skip" if any(word in text.lower() for word in ("skip", "跳过")) else "other"


def classify_selection_intent(scope: dict) -> str:
    """Interpret a selection prompt, with screen-based defaults for pickers."""
    text = str(scope.get("prompt") or "").lower()
    for intent, words in (
        (
            "put_on_deck",
            ("put on deck", "top of your", "牌库顶", "抽牌堆顶", "放回牌库"),
        ),
        ("return_to_hand", ("to hand", "回到手牌", "放回手牌", "加入手牌", "放入手牌")),
        ("discard", ("discard", "弃置", "丢弃", "弃掉")),
        ("exhaust", ("exhaust", "消耗")),
        ("remove", ("remove", "移除")),
        ("upgrade", ("upgrade", "升级")),
        ("transform", ("transform", "转化", "变化")),
        ("duplicate", ("duplicate", "复制")),
        ("retain", ("retain", "保留")),
    ):
        if any(word in text for word in words):
            return intent
    screen = str(scope.get("screen", ""))
    if "Bundle" in screen:
        return "choose_bundle"
    if "ChooseACard" in screen:
        return "choose_card"
    return "unknown"


def make_selection_decision(
    scope: dict,
    ranked_indices: Iterable[int],
    *,
    prefer_cancel=False,
    prefer_min=True,
    summary="",
    thinking="",
) -> AgentDecision:
    """Build a legal selection, preserving rank order on ordered screens.

    Missing ranks are filled from the candidate list. A cancel-only window
    yields a cancel decision. An impossible scope raises ValueError.
    """
    if prefer_cancel and scope.get("cancelable"):
        return AgentDecision(cancel=True, summary=summary, thinking=thinking)
    allowed = dict.fromkeys(
        item["index"]
        for item in _records(scope.get("candidates"))
        if type(item.get("index")) is int
    )
    minimum = scope["min"]
    if not scope.get("allowEmpty", minimum == 0):
        minimum = max(1, minimum)
    maximum = min(len(allowed), scope["max"])
    if minimum > maximum:
        if scope.get("cancelable"):
            return AgentDecision(cancel=True, summary=summary, thinking=thinking)
        raise ValueError("Selection scope has no legal completion")
    ranked = dict.fromkeys(
        index for index in ranked_indices if type(index) is int and index in allowed
    )
    count = minimum if prefer_min else maximum
    chosen = tuple(ranked | allowed)[:count]
    return AgentDecision(indices=chosen, summary=summary, thinking=thinking)


@dataclass(frozen=True)
class MapGraph:
    """Map nodes keyed by (column, row) for deterministic route evaluation."""

    nodes: dict[tuple[int, int], dict] = field(default_factory=dict)
    current_coord: tuple[int, int] | None = None
    boss_coord: tuple[int, int] | None = None
    second_boss_coord: tuple[int, int] | None = None
    act_index: int = 0

    @classmethod
    def from_observation(cls, observation: dict) -> MapGraph:
        data = _dict(_dict(observation).get("map"))
        nodes = {}
        for node in _records(data.get("nodes")):
            coord = _coord((node.get("col"), node.get("row")))
            if coord is not None:
                nodes.setdefault(coord, node)
        return cls(
            nodes=nodes,
            current_coord=_coord(data.get("currentCoord")),
            boss_coord=_coord(data.get("bossCoord")),
            second_boss_coord=_coord(data.get("secondBossCoord")),
            act_index=_number(data.get("actIndex")),
        )

    def _children(self, coord: tuple[int, int]) -> list[tuple[int, int]]:
        children = {
            point
            for value in _list(self.nodes.get(coord, {}).get("children"))
            if (point := _coord(value)) is not None and point in self.nodes
        }
        return sorted(children, key=lambda point: (point[1], point[0]))

    def reachable_type_counts(self, col: int, row: int) -> dict[str, int]:
        """Count each reachable descendant once, including merged routes."""
        seen, stack, counts = set(), [(col, row)], defaultdict(int)
        while stack:
            point = stack.pop()
            if point in seen or point not in self.nodes:
                continue
            seen.add(point)
            if point != (col, row):
                node_type = str(self.nodes[point].get("type", "other"))
                counts[_canonical_node_type(node_type)] += 1
            stack.extend(reversed(self._children(point)))
        return dict(counts)

    def best_path_score(self, col: int, row: int, weights: dict[str, float]) -> float:
        """Return the largest weight sum from the supplied node to a leaf."""
        origin = (col, row)
        if origin not in self.nodes:
            return 0.0
        memo: dict[tuple[int, int], float] = {}
        visiting: set[tuple[int, int]] = set()

        def score(point: tuple[int, int]) -> float:
            if point in memo:
                return memo[point]
            if point in visiting:
                raise ValueError(f"Cycle in act map at {point}")
            visiting.add(point)
            node = self.nodes[point]
            node_type = str(node.get("type", "other"))
            own = _node_weight(weights, node_type)
            children = self._children(point)
            memo[point] = own + max((score(child) for child in children), default=0.0)
            visiting.remove(point)
            return memo[point]

        return score(origin)

    def distance_to_next(self, col: int, row: int, node_type: str) -> int | None:
        """Find the shortest distance in edges to a matching descendant."""
        queue = deque([((col, row), 0)])
        seen = set()
        while queue:
            point, distance = queue.popleft()
            if point in seen:
                continue
            seen.add(point)
            actual_type = str(self.nodes.get(point, {}).get("type", ""))
            if distance and _canonical_node_type(actual_type) == _canonical_node_type(
                node_type
            ):
                return distance
            queue.extend((child, distance + 1) for child in self._children(point))
        return None


_NODE_TYPE_ALIASES = {
    "monster": "Monster",
    "combat": "Monster",
    "elite": "Elite",
    "restsite": "RestSite",
    "rest": "RestSite",
    "shop": "Shop",
    "treasure": "Treasure",
    "unknown": "Unknown",
    "event": "Unknown",
    "boss": "Boss",
    "secondboss": "SecondBoss",
}


def _canonical_node_type(node_type: str) -> str:
    return _NODE_TYPE_ALIASES.get(node_type.lower(), node_type)


def _node_weight(weights: dict[str, float], node_type: str) -> float:
    # An exact spelling is the most specific override, especially when both
    # canonical and alias keys are supplied.
    canonical = _canonical_node_type(node_type)
    if canonical in weights:
        return float(weights[canonical])
    if node_type in weights:
        return float(weights[node_type])
    folded = {str(key).casefold(): value for key, value in weights.items()}
    aliases = [key for key, value in _NODE_TYPE_ALIASES.items() if value == canonical]
    for key in (canonical.casefold(), *aliases):
        if key.casefold() in folded:
            return float(folded[key.casefold()])
    return 0.0


def _coord(value: Any) -> tuple[int, int] | None:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        col, row = value
        if type(col) is int and type(row) is int:
            return col, row
    return None


def deterministic_rng(seed: str, decision_seq: int, salt: str = "") -> random.Random:
    """Create an independent random stream for a run decision and purpose."""
    payload = json.dumps((seed, decision_seq, salt), separators=(",", ":")).encode()
    return random.Random(int.from_bytes(hashlib.sha256(payload).digest(), "big"))


def choose_action(action: dict, *, summary="", thinking="", scored=()) -> AgentDecision:
    """Choose an action and attach the first three finite scores in rank order."""
    action_id = action["actionId"]
    if type(action_id) is not int:
        raise ValueError("Expected an integer actionId")
    candidates = []
    seen = set()
    for item in scored:
        if isinstance(item, (tuple, list)) and len(item) == 2:
            candidate_action, score = item
            candidate_id = _dict(candidate_action).get("actionId")
        else:
            entry = _dict(item)
            score = entry.get("score")
            candidate_id = entry.get("action_id", entry.get("actionId"))
        if (
            type(candidate_id) is int
            and candidate_id not in seen
            and isinstance(score, (int, float))
            and math.isfinite(score)
        ):
            candidates.append({"action_id": candidate_id, "score": float(score)})
            seen.add(candidate_id)
            if len(candidates) == 3:
                break
    return AgentDecision(
        action_id=action_id,
        summary=summary,
        thinking=thinking,
        top_candidates=tuple(candidates),
    )


def safe_fallback_decision(observation: dict, reason="安全兜底") -> AgentDecision:
    """Select a legal default in a decision-ready observation."""
    obs = _dict(observation)
    scope = _dict(obs.get("selectionScope"))
    if scope:
        return replace(
            make_selection_decision(scope, (), summary=reason), fallback_used=True
        )
    actions = _list(obs.get("legalActions"))
    if not actions:
        raise ValueError("Observation has no legal action or selection candidates")
    return replace(choose_action(actions[0], summary=reason), fallback_used=True)


class BaseArenaBot(Agent):
    """Dispatch public observations to phase hooks with legal defaults.

    Each phase hook receives the observation. The selection hook additionally
    receives its active scope. Use extract_context for typed state access.
    """

    def on_run_start(self, seed: str) -> None:
        pass

    def configure_run(self, seed: str) -> None:
        self.on_run_start(seed)

    def _decide(self, observation: dict) -> AgentDecision:
        scope = observation.get("selectionScope")
        if scope:
            return self.decide_selection(observation, scope)
        phase = str(observation.get("awaiting", "none"))
        hooks = {
            "none": self.decide_combat,
            "card": self.decide_card_reward,
            "reward": self.decide_reward,
            "map": self.decide_map,
            "shop": self.decide_shop,
            "rest": self.decide_rest,
            "event": self.decide_event,
            "treasure": self.decide_treasure,
            "act": self.decide_act,
        }
        return hooks.get(phase, self.decide_other)(observation)

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        return safe_fallback_decision(observation)

    def decide_combat(self, observation: dict) -> AgentDecision:
        return safe_fallback_decision(observation)

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        return safe_fallback_decision(observation)

    def decide_reward(self, observation: dict) -> AgentDecision:
        return safe_fallback_decision(observation)

    def decide_map(self, observation: dict) -> AgentDecision:
        return safe_fallback_decision(observation)

    def decide_shop(self, observation: dict) -> AgentDecision:
        return safe_fallback_decision(observation)

    def decide_rest(self, observation: dict) -> AgentDecision:
        return safe_fallback_decision(observation)

    def decide_event(self, observation: dict) -> AgentDecision:
        return safe_fallback_decision(observation)

    def decide_treasure(self, observation: dict) -> AgentDecision:
        return safe_fallback_decision(observation)

    def decide_act(self, observation: dict) -> AgentDecision:
        return safe_fallback_decision(observation)

    def decide_other(self, observation: dict) -> AgentDecision:
        return safe_fallback_decision(observation)
