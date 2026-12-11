"""Deterministic strategy helpers over the Protocol 0.1 public observation."""

from collections import Counter
from dataclasses import dataclass
from itertools import combinations, permutations
from math import comb

from ..sim.hands import SUITS, active_jokers, enhancement, is_debuffed, is_unknown, matches_suit
from ..sim.scoring import (
    BASE_HANDS, COPY, TYPE_XMULT, ScoreEstimate, ability_value, edition_bonus, estimate_score,
)

PLANETS = dict(zip(
    ("c_pluto", "c_mercury", "c_uranus", "c_venus", "c_saturn", "c_jupiter", "c_earth",
     "c_mars", "c_neptune", "c_planet_x", "c_ceres", "c_eris"),
    BASE_HANDS,
))
JOKER_VALUE = {
    "j_joker": 5, "j_half": 8, "j_banner": 7, "j_blue_joker": 8, "j_abstract": 7,
    "j_gros_michel": 8, "j_cavendish": 12, "j_ice_cream": 8, "j_popcorn": 7,
    "j_photograph": 7, "j_smiley": 7, "j_scary_face": 7, "j_splash": 6,
    "j_card_sharp": 9, "j_supernova": 7, "j_blueprint": 13, "j_brainstorm": 12,
    "j_sly": 7, "j_jolly": 7, "j_stuntman": 12, "j_blackboard": 7,
    "j_four_fingers": 7, "j_shortcut": 6, "j_raised_fist": 7,
    "j_greedy_joker": 6, "j_lusty_joker": 6, "j_wrathful_joker": 6, "j_gluttenous_joker": 6,
    **dict.fromkeys(TYPE_XMULT, 8),
}
VOUCHER_VALUE = {
    "v_grabber": 13, "v_nacho_tong": 13, "v_paint_brush": 12, "v_palette": 12,
    "v_wasteful": 9, "v_recyclomancy": 9, "v_seed_money": 8, "v_money_tree": 9,
}
TARGET_TAROTS = {
    "c_empress", "c_heirophant", "c_lovers", "c_chariot", "c_justice", "c_devil",
    "c_magician", "c_tower", "c_star", "c_moon", "c_sun", "c_world", "c_strength",
}
SUIT_TAROTS = dict(zip(("c_world", "c_sun", "c_moon", "c_star"), SUITS))


@dataclass(frozen=True)
class PlayCandidate:
    hand_uids: tuple[str, ...]
    estimate: ScoreEstimate
    utility: float

    @property
    def action(self):
        return {"kind": "play_hand", "handUids": list(self.hand_uids)}


@dataclass(frozen=True)
class DiscardCandidate:
    hand_uids: tuple[str, ...]
    expected_gain: float
    target_hand: str

    @property
    def action(self):
        return {"kind": "discard_hand", "handUids": list(self.hand_uids)}


def action_scope(obs, kind):
    scopes = obs.get("actionScopes", {})
    alias = {"play_hand": "playHand", "discard_hand": "discardHand"}.get(kind)
    legal = obs.get("legalActions", scopes)
    if kind not in legal and (alias is None or alias not in legal):
        return {}
    return scopes.get(kind, scopes.get(alias, {}))


def _selections(scope):
    required = frozenset(scope.get("forcedHandUids", []))
    uids = scope.get("uids", [])
    if not required.issubset(uids):
        return
    optional = [uid for uid in uids if uid not in required]
    for size in range(max(len(required), scope.get("minCards", 1)), scope.get("maxCards", 0) + 1):
        for added in combinations(optional, size - len(required)):
            used = required.union(added)
            yield tuple(uid for uid in uids if uid in used)


def search_best_plays(obs, *, limit=None, held_value=0) -> list[PlayCandidate]:
    """Rank executable selections, keeping known blind-debuffed plays as a last resort."""
    hand = {card["uid"]: card for card in obs.get("hand", [])}
    candidates = []
    for uids in _selections(action_scope(obs, "play_hand")):
        estimate = estimate_score(obs, uids)
        utility = estimate.total
        if held_value:
            # Steel and held-Joker interactions already enter the score estimate.
            utility += held_value * sum(
                not is_unknown(card) and not is_debuffed(card) and enhancement(card) == "m_gold"
                for uid, card in hand.items() if uid not in uids
            )
        candidates.append(PlayCandidate(uids, estimate, utility))
    candidates.sort(key=lambda item: (
        item.estimate.total > 0, item.utility,
        item.estimate.coverage == "exact", -len(item.hand_uids),
    ), reverse=True)
    return candidates[:limit]


def _multiplicative(card):
    return (card.get("key") in {*TYPE_XMULT, "j_cavendish", "j_blackboard", "j_card_sharp"}
            or edition_bonus(card)[2] > 1 or ability_value(card, "x_mult", 1) > 1
            or ability_value(card, "Xmult", 1) > 1)


def recommend_joker_order(obs, plays=None) -> tuple[str, ...]:
    """Recommend active scoring order, evaluating copy positions on likely plays."""
    jokers = obs.get("jokers", [])
    current = tuple(card["uid"] for card in jokers)
    if len(jokers) < 2:
        return current
    if plays is None:
        plays = search_best_plays(obs, limit=3)
    sorted_order = tuple(sorted(range(len(jokers)), key=lambda i: _multiplicative(jokers[i])))
    if not any(card.get("key") in COPY for card in jokers):
        return tuple(current[i] for i in sorted_order)
    if not plays:
        # Target a multiplier if the next hand has yet to be drawn.
        def score(order):
            count = 0
            for position, i in enumerate(order):
                key = jokers[i].get("key")
                target = position + 1 if key == "j_blueprint" else 0
                if key in COPY and target < len(order) and order[target] != i:
                    count += 1 + _multiplicative(jokers[order[target]])
            return count
    else:
        def score(order):
            lineup = [jokers[i] for i in order]
            return sum(estimate_score(obs, play.hand_uids, jokers=lineup).total for play in plays)

    orders = [tuple(range(len(jokers))), sorted_order]
    if len(jokers) <= 5:
        orders.extend(permutations(range(len(jokers))))
    else:
        for i in sorted_order:
            if jokers[i].get("key") in COPY:
                others = tuple(j for j in sorted_order if j != i)
                orders.extend(others[:pos] + (i,) + others[pos:] for pos in range(len(jokers)))
    return tuple(current[i] for i in max(orders, key=score))


def _draw_at_least(pool, hits, draws, need):
    if need <= 0:
        return 1.0
    hits = min(pool, max(0, hits))
    return sum(comb(hits, n) * comb(pool - hits, draws - n)
               for n in range(max(need, draws - (pool - hits)), min(draws, hits) + 1)) / comb(pool, draws)


def _draw_all_ranks(pool, counts, draws):
    # Inclusion-exclusion over missing ranks. Rank buckets are disjoint.
    return sum((-1) ** size * comb(max(0, pool - sum(group)), draws)
               for size in range(len(counts) + 1)
               for group in combinations(counts, size)) / comb(pool, draws)


def evaluate_discards(obs, *, current=None, preferred=None, limit=None) -> list[DiscardCandidate]:
    """Estimate the best single improvement route per discard from public marginals.

    Rank and suit histograms overlap, so routes are compared without summing them.
    The unknown face-down bucket stays in the aggregate draw population.
    """
    deck = obs.get("deckPublic", {})
    count = deck.get("count", 0)
    if count <= 0:
        return []
    pool = count + deck.get("unknown", 0)
    ranks = {int(rank): n for rank, n in deck.get("ranks", {}).items()}
    suits = deck.get("effectiveSuits") or deck.get("suits", {})
    jokers = obs.get("jokers", [])
    modifiers = active_jokers(jokers)
    size = 4 if "j_four_fingers" in modifiers else 5
    hand = obs.get("hand", [])
    best = search_best_plays(obs, limit=1)
    protected = {hand[i]["uid"] for i in best[0].estimate.scoring_indices} if best else set()
    if current is None:
        current = best[0].estimate.total if best else 0
    info = obs.get("roundInfo", {})
    levels = obs.get("handLevels", {})
    candidates = []
    for uids in _selections(action_scope(obs, "discard_hand")):
        held = [card for card in obs.get("hand", []) if card["uid"] not in uids]
        visible = [card for card in held if not is_unknown(card) and enhancement(card) != "m_stone"]
        held_ranks = Counter(card["rank"] for card in visible)
        draws = min(count, len(uids))
        routes = []
        for rank, n in held_ranks.items():
            for need, name in ((2, "Pair"), (3, "Three of a Kind"), (4, "Four of a Kind")):
                if n < need:
                    routes.append((name, _draw_at_least(pool, ranks.get(rank, 0), draws, need - n),
                                   need * min(rank, 11)))
        for suit in SUITS:
            matches = sum(matches_suit(card, suit, modifiers, classifying=True) for card in visible)
            if 0 < matches < size:
                routes.append(("Flush", _draw_at_least(pool, suits.get(suit, 0), draws, size - matches),
                               size * 8))
        for window in range(1, 16 - size):
            wanted = {14 if rank == 1 else rank for rank in range(window, window + size)}
            missing = wanted - held_ranks.keys()
            if 0 < len(missing) <= min(2, draws):
                odds = _draw_all_ranks(pool, [ranks.get(rank, 0) for rank in sorted(missing)], draws)
                routes.append(("Straight", odds, sum(min(rank, 11) for rank in wanted)))

        target_name, gain = "High Card", 0.0
        for name, probability, nominal in routes:
            if not info.get("blindDisabled") and (
                info.get("blindKey") == "bl_eye" and levels.get(name, {}).get("playedThisRound")
                or info.get("blindKey") == "bl_mouth" and info.get("onlyHand") not in (None, name)
            ):
                continue
            chips, mult = BASE_HANDS[name]
            level = levels.get(name, {})
            projected = (level.get("chips", chips) + nominal) * level.get("mult", mult)
            if info.get("deckKey") == "b_plasma":
                projected = ((level.get("chips", chips) + nominal + level.get("mult", mult)) // 2) ** 2
            value = probability * max(0, projected - current) * (1.15 if name == preferred else 1)
            if value > gain:
                target_name, gain = name, value
        lost = sum(not is_unknown(card) and enhancement(card) in {"m_steel", "m_gold"}
                   for card in hand if card["uid"] in uids)
        candidates.append(DiscardCandidate(
            uids, gain - len(protected.intersection(uids)) * 4 - lost * 5, target_name,
        ))
    candidates.sort(key=lambda item: (item.expected_gain, -len(item.hand_uids)), reverse=True)
    return candidates[:limit]


def interest_cost(obs, cost):
    info = obs.get("roundInfo", {})
    dollars, cap = info.get("dollars", 0), info.get("interestCap", 25)
    before = max(0, min(dollars, cap)) // 5
    after = max(0, min(dollars - cost, cap)) // 5
    return (before - after) * info.get("interestAmount", 1)


def consumable_value(card, obs, *, preferred=None):
    key = card.get("key")
    info = obs.get("roundInfo", {})
    if key in PLANETS:
        hand = PLANETS[key]
        plays = obs.get("handLevels", {}).get(hand, {}).get("played", 0)
        return 8 if hand == preferred else 3 + min(plays, 4) + (hand in {"Pair", "Flush", "Straight"})
    if key == "c_hermit":
        return min(20, max(0, info.get("dollars", 0))) * .8
    if key == "c_temperance":
        return min(50, sum(j.get("sellCost", 0) for j in obs.get("jokers", []))) * .6
    if key in SUIT_TAROTS:
        return 7 if preferred == "Flush" else 2
    if key in TARGET_TAROTS:
        return 5 if key in {"c_chariot", "c_justice", "c_empress", "c_heirophant"} else 3
    return 0


def item_value(card, obs, *, preferred=None, synergy=None):
    key, kind = card.get("key", ""), card.get("set")
    if kind == "Joker":
        value = JOKER_VALUE.get(key, 3)
        chips, mult, factor = edition_bonus(card)
        value += chips / 20 + mult / 4 + max(0, factor - 1) * 5
        if isinstance(card.get("edition"), dict) and card["edition"].get("negative"):
            value += 3
        value -= 2 * bool(card.get("rental"))
        value -= bool(card.get("perishable"))
    elif kind == "Voucher":
        value = VOUCHER_VALUE.get(key, 3)
    elif kind == "Booster":
        category = next((name for name in ("buffoon", "celestial", "arcana", "standard", "spectral")
                         if name in key), "")
        info = obs.get("roundInfo", {})
        space = len(obs.get("jokers", [])) < info.get("jokerLimit", 5)
        value = {"buffoon": 8 if space else 1, "celestial": 6, "arcana": 5,
                 "standard": 5, "spectral": 4}.get(category, 0)
    elif kind in {"Default", "Enhanced"}:
        value = 1 + 3 * (enhancement(card) not in {None, "c_base"})
        value += 2 * bool(card.get("edition")) + bool(card.get("seal"))
    else:
        value = consumable_value(card, obs, preferred=preferred)
    return value + (synergy(card) if synergy else 0)


def skip_tag_value(obs, *, preferred=None):
    info = obs.get("roundInfo", {})
    choice = info.get("blindChoice") or {}
    key = choice.get("skipTag")
    values = {"tag_investment": 12, "tag_coupon": 9, "tag_charm": 7, "tag_meteor": 7,
              "tag_buffoon": 8, "tag_handy": min(12, info.get("round", 0) * 2)}
    value = values.get(key, 0)
    if key == "tag_orbital":
        value = 12 if choice.get("orbitalHand") == preferred else 4
    return value - choice.get("dollars", 0) - interest_cost(obs, info.get("dollars", 0))


def value_actions(obs, *, preferred=None, synergy=None, thrift=1.0):
    """Return ranked affordable purchases, pack picks, and scoped consumable uses."""
    shop, pack = obs.get("shop") or {}, obs.get("pack") or {}
    info = obs.get("roundInfo", {})
    hand = {card["uid"]: card for card in obs.get("hand", [])}
    candidates = []
    for kind, cards in (
        ("buy_card", shop.get("cards", [])), ("buy_and_use", shop.get("cards", [])),
        ("redeem_voucher", shop.get("vouchers", [])), ("open_booster", shop.get("boosters", [])),
        ("pick_pack_card", pack.get("cards", [])), ("use_consumable", obs.get("consumeables", [])),
    ):
        available = {card["uid"]: card for card in cards if card.get("facing") != "back"}
        for option in action_scope(obs, kind).get("cards", []):
            uid = option["uid"]
            if uid not in available:
                continue
            card = available[uid]
            value = item_value(card, obs, preferred=preferred, synergy=synergy)
            if kind in {"buy_card", "buy_and_use", "redeem_voucher", "open_booster"}:
                cost = card.get("cost", 0)
                if cost and info.get("dollars", 0) - cost < info.get("bankruptAt", 0):
                    continue
                value -= .75 * cost + thrift * interest_cost(obs, cost)
                if card.get("set") == "Joker" and not obs.get("jokers"):
                    value += 3
            action = {"kind": kind, "packCardUid" if kind == "pick_pack_card" else "cardUid": uid}
            if "minTargets" in option:
                forced = option.get("forcedHandUids", [])
                targets = [i for i in option["targetHandUids"] if i not in forced]
                targets.sort(key=lambda i: (
                    not is_unknown(hand[i]), not is_debuffed(hand[i]),
                    hand[i].get("suit") != SUIT_TAROTS[card["key"]] if card["key"] in SUIT_TAROTS else
                    enhancement(hand[i]) in {None, "c_base"} if not is_unknown(hand[i]) else False,
                    hand[i].get("rank", 0) if not is_unknown(hand[i]) else 0,
                ), reverse=True)
                minimum, maximum = option["minTargets"], option["maxTargets"]
                count = maximum if card.get("key") in TARGET_TAROTS else minimum
                if count and (not all(i in hand and not is_unknown(hand[i]) for i in forced)
                              or sum(not is_unknown(hand[i]) for i in targets) + len(forced) < minimum):
                    continue
                visible_targets = [i for i in targets if not is_unknown(hand[i])]
                action["targetHandUids"] = [*forced, *visible_targets[:max(0, count - len(forced))]]
            candidates.append((value, action, card))
    return sorted(candidates, key=lambda item: item[0], reverse=True)
