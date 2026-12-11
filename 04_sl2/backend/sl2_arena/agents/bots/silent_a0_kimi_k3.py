"""猎手 A0 · Kimi-K3 — Silent-A0 arena bot.

Silent at Ascension 0: 70 HP, RING_OF_THE_SNAKE (extra draw turn one),
Neutralize (free Weak) and Survivor (block + discard selection).
No innate post-combat healing, so HP is a real resource: route toward
rest sites, keep efficient block, and let poison/shivs carry the scaling.
"""

from __future__ import annotations

import math

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_shop_action,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)

# --------------------------------------------------------------------------
# small utilities
# --------------------------------------------------------------------------


def _finite(value, default=0.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _aid(action):
    try:
        return int(action.get("actionId"))
    except (TypeError, ValueError, AttributeError):
        return 0


def _params(action):
    params = action.get("params")
    return params if isinstance(params, dict) else {}


def _kind(action):
    return str(action.get("kind") or "")


def _guard(fn):
    """Never let an exception escape a decision hook."""

    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except Exception:
            observation = args[0] if args and isinstance(args[0], dict) else {}
            return safe_fallback_decision(observation)

    wrapper.__name__ = getattr(fn, "__name__", "guarded")
    wrapper.__doc__ = getattr(fn, "__doc__", None)
    return wrapper


def _resolve_decision(actions, scorer, summary_fn, thinking="", on_choice=None):
    """Rank legal actions, keep the top three, emit choose_action."""
    scored = []
    for action in actions:
        try:
            value = _finite(scorer(action))
        except Exception:
            value = 0.0
        scored.append((action, value))
    if not scored:
        return None
    scored.sort(key=lambda pair: (-pair[1], _aid(pair[0])))
    top = scored[:3]
    best = top[0][0]
    if on_choice is not None:
        try:
            on_choice(best)
        except Exception:
            pass
    try:
        summary = summary_fn(best) if callable(summary_fn) else str(summary_fn)
    except Exception:
        summary = "安全决策"
    try:
        return choose_action(
            best,
            summary=summary,
            thinking=thinking,
            scored=[(action, value) for action, value in top],
        )
    except Exception:
        return None


def _norm_name(card):
    raw = card.get("name") or card.get("id") or ""
    text = str(raw).strip().lower().replace("_", " ").replace("-", " ")
    return " ".join(text.split())


# --------------------------------------------------------------------------
# Silent card knowledge (A0 priorities, normalized lowercase names)
# --------------------------------------------------------------------------

_CARD_PRIORITY = {
    # basics / starters
    "strike": 2.0,
    "defend": 2.0,
    "neutralize": 6.5,
    "survivor": 6.0,
    # premium skills
    "footwork": 9.5,
    "leg sweep": 9.2,
    "backflip": 9.0,
    "after image": 8.8,
    "adrenaline": 9.4,
    "well laid plans": 8.0,
    "piercing wail": 8.2,
    "burst": 8.5,
    "blade dance": 8.0,
    "cloak and dagger": 8.0,
    "acrobatics": 7.5,
    "tools of the trade": 7.5,
    "infinite blades": 7.2,
    "calculated gamble": 7.2,
    "escape plan": 7.0,
    "blur": 6.8,
    "dodge and roll": 6.8,
    "deflect": 6.5,
    "expertise": 6.5,
    "reflex": 6.5,
    "tactician": 6.5,
    "alchemize": 6.0,
    "setup": 5.8,
    "prepared": 5.5,
    "concentrate": 5.5,
    "distraction": 5.5,
    "doppelganger": 5.0,
    # poison / scaling
    "noxious fumes": 9.0,
    "corpse explosion": 8.8,
    "catalyst": 8.6,
    "bouncing flask": 8.2,
    "deadly poison": 8.0,
    "thousand cuts": 8.5,
    "envenom": 7.2,
    "malaise": 7.5,
    # attacks
    "die die die": 8.5,
    "wraith form": 9.6,
    "phantasmal killer": 8.0,
    "predator": 7.8,
    "dagger spray": 7.8,
    "all out attack": 7.5,
    "grand finale": 7.5,
    "skewer": 7.5,
    "glass knife": 7.5,
    "poisoned stab": 7.2,
    "heel hook": 7.2,
    "riddle with holes": 7.2,
    "sucker punch": 7.2,
    "dagger throw": 7.0,
    "quick slash": 7.0,
    "eviscerate": 7.0,
    "flechettes": 7.0,
    "unload": 7.0,
    "backstab": 7.0,
    "accuracy": 7.0,
    "bullet time": 7.0,
    "storm of steel": 7.0,
    "dash": 7.0,
    "choke": 6.8,
    "finisher": 6.8,
    "bane": 6.5,
    "flying knee": 6.5,
    "sneak attack": 6.5,
    "signature move": 6.5,
    "endless agony": 6.5,
    "masterful stab": 6.0,
    "nightmare": 6.0,
    "slice": 5.5,
}

_BAD_WORDS = ("诅咒", "curse")
_LEAVE_WORDS = ("离开", "离去", "走开", "返回", "放弃")


def _priority_lookup(name):
    if not name:
        return None
    exact = _CARD_PRIORITY.get(name)
    if exact is not None:
        return exact
    best = None
    best_len = 0
    for key, value in _CARD_PRIORITY.items():
        if name.startswith(key) and len(key) > best_len:
            best = value
            best_len = len(key)
    return best


def _generic_card_value(card):
    try:
        feats = parse_card_features(card)
    except Exception:
        return 3.0
    if getattr(feats, "is_curse_or_status", False) or getattr(
        feats, "unplayable", False
    ):
        return 0.4
    value = 2.2
    value += _finite(getattr(feats, "total_damage", 0.0)) * 0.16
    value += _finite(getattr(feats, "block", 0.0)) * 0.13
    value += _finite(getattr(feats, "apply_poison", 0.0)) * 0.45
    value += _finite(getattr(feats, "apply_vulnerable", 0.0)) * 0.35
    value += _finite(getattr(feats, "apply_weak", 0.0)) * 0.35
    value += _finite(getattr(feats, "draw", 0.0)) * 0.30
    value += _finite(getattr(feats, "energy_gain", 0.0)) * 0.90
    value += _finite(getattr(feats, "gain_dexterity", 0.0)) * 0.50
    value += _finite(getattr(feats, "gain_strength", 0.0)) * 0.50
    value += _finite(getattr(feats, "heal", 0.0)) * 0.50
    value -= max(0.0, _finite(getattr(feats, "energy_cost", 0.0)) - 1.0) * 0.35
    return max(0.0, value)


def _card_value(card):
    if not isinstance(card, dict):
        return 0.0
    card_type = str(card.get("type") or card.get("cardType") or "").lower()
    if "curse" in card_type or "status" in card_type:
        return 0.3
    base = _priority_lookup(_norm_name(card))
    if base is None:
        base = _generic_card_value(card)
    if bool(card.get("upgraded")) or _finite(card.get("upgrade")) > 0:
        base += 0.35
    rarity = str(card.get("rarity") or "").lower()
    if "rare" in rarity:
        base += 0.45
    elif "uncommon" in rarity:
        base += 0.20
    return max(0.0, base)


def _is_card_reward(params):
    rtype = str(params.get("type") or "").lower()
    if "card" in rtype:
        return True
    for key in ("cards", "cardChoices", "cardReward"):
        if params.get(key):
            return True
    return False


# --------------------------------------------------------------------------
# bot
# --------------------------------------------------------------------------


class SilentA0Bot(BaseArenaBot):
    """Ascension 0 Silent: poison scaling, efficient block, careful routing."""

    def __init__(self, *args, **kwargs):
        try:
            super().__init__(*args, **kwargs)
        except Exception:
            pass
        self._reset_state()

    # -- deterministic per-run state ---------------------------------------
    def _reset_state(self):
        self._skipped_card_rewards = set()
        self._screen_tried = {}
        self._screen_visits = {}

    def _ensure_state(self):
        if not hasattr(self, "_skipped_card_rewards"):
            self._reset_state()
        if not hasattr(self, "_screen_tried"):
            self._screen_tried = {}
        if not hasattr(self, "_screen_visits"):
            self._screen_visits = {}

    def on_run_start(self, seed: str) -> None:
        self._reset_state()

    # -- shared helpers ----------------------------------------------------
    def _deck_size(self, ctx):
        try:
            return len(ctx.master_deck or ())
        except Exception:
            return 0

    def _needs_removal(self, ctx):
        curses = 0
        basics = 0
        try:
            deck = list(ctx.master_deck or ())
        except Exception:
            deck = []
        for card in deck:
            if not isinstance(card, dict):
                continue
            ctype = str(card.get("type") or card.get("cardType") or "").lower()
            if "curse" in ctype or "status" in ctype:
                curses += 1
            name = _norm_name(card)
            if name.startswith("strike") or name.startswith("defend"):
                basics += 1
        return curses > 0 or basics >= 4

    def _card_reward_bar(self, ctx):
        bar = 5.0
        size = self._deck_size(ctx)
        if size > 22:
            bar += 0.6
        elif size < 12:
            bar -= 0.6
        return bar

    def _screen_key(self, ctx, tag):
        return (int(_finite(ctx.act_index)), int(_finite(ctx.total_floor)), tag)

    def _tried_set(self, key):
        bucket = self._screen_tried.get(key)
        if bucket is None:
            bucket = set()
            self._screen_tried[key] = bucket
        return bucket

    # ==================================================================
    # combat
    # ==================================================================
    @_guard
    def decide_combat(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        if not actions:
            return safe_fallback_decision(observation)

        player = observation.get("player")
        if not isinstance(player, dict):
            player = {}
        enemies = [e for e in (ctx.living_enemies or ()) if isinstance(e, dict)]

        try:
            incoming = _finite(total_incoming_damage(enemies))
        except Exception:
            incoming = 0.0
        block = _finite(ctx.block)
        deficit = max(0.0, incoming - block)
        hp_ratio = _finite(ctx.hp_ratio)
        energy = _finite(ctx.energy)

        def score(action):
            kind = _kind(action)
            if kind == "play_card":
                return self._score_play(ctx, action, enemies, deficit)
            if kind == "end_turn":
                if energy <= 0:
                    return 900.0
                if not any(_kind(a) == "play_card" for a in actions):
                    return 400.0
                return 0.6
            if kind == "use_potion":
                return self._score_potion_combat(ctx, action, deficit, hp_ratio)
            if kind == "drop_potion":
                return -3.0
            return 0.0

        def summary(best):
            kind = _kind(best)
            if kind == "end_turn":
                return "结束回合，保持防御与毒伤节奏"
            if kind == "use_potion":
                return "危急时刻饮下药水稳住血量"
            if kind == "play_card":
                name = self._played_card_name(ctx, best)
                return "出牌：%s" % name if name else "打出最优手牌"
            return "执行战斗操作"

        return _resolve_decision(actions, score, summary) or safe_fallback_decision(
            observation
        )

    def _played_card_name(self, ctx, action):
        try:
            card = card_for_action(ctx, action)
            if isinstance(card, dict):
                return str(card.get("name") or card.get("id") or "")
        except Exception:
            pass
        return ""

    def _score_play(self, ctx, action, enemies, deficit):
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = None
        if not isinstance(card, dict) or not card:
            return 0.5
        try:
            feats = parse_card_features(card)
        except Exception:
            return 0.5
        if getattr(feats, "unplayable", False) or getattr(
            feats, "is_curse_or_status", False
        ):
            return -25.0

        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        value = 0.4

        damage = _finite(getattr(feats, "total_damage", 0.0))
        if damage > 0:
            killed = False
            if isinstance(target, dict):
                try:
                    killed = bool(feats.can_kill(target))
                except Exception:
                    killed = (
                        _finite(target.get("hp")) <= damage
                        and _finite(target.get("block")) <= 0
                    )
            if killed:
                value += 70.0 + damage * 0.6
            else:
                value += damage * 1.05

        if getattr(feats, "is_aoe", False) and len(enemies) > 1:
            value += 3.5 * (len(enemies) - 1)

        block = _finite(getattr(feats, "block", 0.0))
        if block > 0:
            if deficit > 0:
                value += min(block, deficit) * 1.7 + max(0.0, block - deficit) * 0.30
            else:
                value += block * 0.35

        value += _finite(getattr(feats, "heal", 0.0)) * 1.4
        value += _finite(getattr(feats, "apply_poison", 0.0)) * 3.0
        value += _finite(getattr(feats, "apply_vulnerable", 0.0)) * 2.6
        value += _finite(getattr(feats, "apply_weak", 0.0)) * 2.4
        value += _finite(getattr(feats, "gain_strength", 0.0)) * 3.0
        value += _finite(getattr(feats, "gain_dexterity", 0.0)) * 2.8
        value += _finite(getattr(feats, "gain_focus", 0.0)) * 2.0
        value += _finite(getattr(feats, "draw", 0.0)) * 1.7
        value += _finite(getattr(feats, "energy_gain", 0.0)) * 4.5
        value += _finite(getattr(feats, "star_gain", 0.0)) * 1.0
        if getattr(feats, "exhausts", False):
            value -= 0.8

        cost = _finite(getattr(feats, "energy_cost", 0.0))
        if getattr(feats, "is_x_cost", False):
            cost = _finite(ctx.energy)
        return value / (1.0 + 0.55 * max(0.0, cost))

    def _score_potion_combat(self, ctx, action, deficit, hp_ratio):
        params = _params(action)
        text = str(params.get("renderedDesc") or params.get("description") or "")
        try:
            eff = parse_effect_text(text)
        except Exception:
            eff = None
        danger = hp_ratio < 0.40 or deficit > _finite(ctx.hp) * 0.6
        if not danger:
            return 0.2
        value = 20.0
        if eff is not None:
            value += _finite(eff.damage) * 0.5
            value += _finite(eff.block) * 0.5
            value += _finite(eff.heal) * 0.8
        return value

    # ==================================================================
    # card reward (post-combat card pick)
    # ==================================================================
    @_guard
    def decide_card_reward(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        if not actions:
            return safe_fallback_decision(observation)

        bar = self._card_reward_bar(ctx)

        best_value = -1.0
        for action in actions:
            if _kind(action) != "card_take":
                continue
            try:
                card = card_for_action(ctx, action) or _params(action)
            except Exception:
                card = _params(action)
            best_value = max(best_value, _card_value(card))

        want_skip = best_value < bar

        def score(action):
            kind = _kind(action)
            if kind == "card_take":
                try:
                    card = card_for_action(ctx, action) or _params(action)
                except Exception:
                    card = _params(action)
                value = _card_value(card)
                if value >= bar:
                    return value * 10.0 + 20.0
                return value * 10.0 - 30.0
            if kind == "card_alternative":
                try:
                    if classify_card_alternative(action) == "skip":
                        return 60.0 if want_skip else -60.0
                except Exception:
                    return -10.0
                return 0.0
            return 0.0

        def on_choice(chosen):
            if _kind(chosen) == "card_alternative":
                try:
                    if classify_card_alternative(chosen) == "skip":
                        self._skipped_card_rewards.add(
                            (int(_finite(ctx.act_index)), int(_finite(ctx.total_floor)))
                        )
                except Exception:
                    pass

        def summary(best):
            if _kind(best) == "card_alternative":
                return "跳过本次卡牌奖励，保持卡组精简"
            try:
                card = card_for_action(ctx, best) or _params(best)
                name = str(card.get("name") or card.get("id") or "卡牌")
            except Exception:
                name = "卡牌"
            return "选取卡牌：%s" % name

        return _resolve_decision(
            actions, score, summary, on_choice=on_choice
        ) or safe_fallback_decision(observation)

    # ==================================================================
    # generic reward screen
    # ==================================================================
    @_guard
    def decide_reward(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        if not actions:
            return safe_fallback_decision(observation)

        key = (int(_finite(ctx.act_index)), int(_finite(ctx.total_floor)))
        skipped = key in self._skipped_card_rewards
        open_slots = len(ctx.open_potion_slots or ())

        visits_key = self._screen_key(ctx, "reward")
        visits = self._screen_visits.get(visits_key, 0) + 1
        self._screen_visits[visits_key] = visits

        has_alternative = any(
            _kind(a) != "reward_take" or not _is_card_reward(_params(a))
            for a in actions
        )
        block_card_reward = skipped and has_alternative

        def score(action):
            kind = _kind(action)
            params = _params(action)
            if kind == "reward_take":
                if _is_card_reward(params):
                    if block_card_reward:
                        return -500.0
                    return 40.0
                rtype = str(params.get("type") or "").lower()
                if "gold" in rtype:
                    return 90.0 + _finite(params.get("gold")) * 0.2
                if "relic" in rtype:
                    return 95.0
                if "potion" in rtype:
                    return 70.0 if open_slots > 0 else 5.0
                return 50.0
            if kind == "reward_skip":
                return 1.0
            if kind == "card_alternative":
                return -10.0
            return 0.0

        def summary(best):
            kind = _kind(best)
            params = _params(best)
            if kind == "reward_skip":
                return "跳过本次奖励，继续推进"
            if _is_card_reward(params):
                return "领取卡牌奖励"
            rtype = str(params.get("type") or "")
            if "gold" in rtype.lower():
                return "领取金币"
            if "relic" in rtype.lower():
                return "领取遗物"
            if "potion" in rtype.lower():
                return "领取药水"
            return "领取战斗奖励"

        return _resolve_decision(actions, score, summary) or safe_fallback_decision(
            observation
        )

    # ==================================================================
    # map routing
    # ==================================================================
    @_guard
    def decide_map(self, observation):
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        if not actions:
            return safe_fallback_decision(observation)

        hp_ratio = _finite(ctx.hp_ratio)
        gold = _finite(ctx.gold)

        weights = {
            "Monster": 1.0,
            "Elite": 3.0,
            "RestSite": 3.5,
            "Shop": 2.5,
            "Treasure": 3.0,
            "Unknown": 1.5,
            "Boss": 0.0,
        }
        if hp_ratio < 0.45:
            weights["Elite"] = 0.2
            weights["RestSite"] = 6.0
            weights["Monster"] = 0.8
            weights["Unknown"] = 0.8
        elif hp_ratio > 0.80:
            weights["Elite"] = 4.5
            weights["RestSite"] = 2.5
        if gold >= 120:
            weights["Shop"] = 4.0

        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        def node_bonus(node_type):
            t = str(node_type or "").strip().lower()
            if t in ("restsite", "rest"):
                return 6.0 if hp_ratio < 0.60 else 1.0
            if t == "elite":
                return 5.0 if hp_ratio > 0.70 else -8.0
            if t == "shop":
                return 3.0 if gold >= 90 else 0.5
            if t == "treasure":
                return 4.0
            if t == "monster":
                return 1.0
            if t == "unknown":
                return 1.5 if hp_ratio > 0.50 else 0.5
            if t in ("boss", "secondboss"):
                return 2.0
            return 0.0

        def score(action):
            params = _params(action)
            col = int(_finite(params.get("col")))
            row = int(_finite(params.get("row")))
            node_type = str(params.get("type") or "")
            value = 0.0
            if graph is not None:
                try:
                    value = _finite(graph.best_path_score(col, row, weights))
                except Exception:
                    value = 0.0
            return value + node_bonus(node_type)

        def summary(best):
            node_type = str(_params(best).get("type") or "")
            if node_type.lower() in ("restsite", "rest"):
                return "前往休息处，恢复生命"
            if node_type.lower() == "elite":
                return "挑战精英，换取遗物收益"
            if node_type.lower() == "shop":
                return "前往商店，精简卡组"
            if node_type.lower() == "treasure":
                return "前往宝箱房"
            return "沿安全路线推进"

        return _resolve_decision(actions, score, summary) or safe_fallback_decision(
            observation
        )

    # ==================================================================
    # shop
    # ==================================================================
    @_guard
    def decide_shop(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        if not actions:
            return safe_fallback_decision(observation)

        key = self._screen_key(ctx, "shop")
        tried = self._tried_set(key)
        gold = _finite(ctx.gold)
        open_slots = len(ctx.open_potion_slots or ())
        force_leave = len(tried) >= 6
        needs_removal = self._needs_removal(ctx)

        def score(action):
            kind = _kind(action)
            if kind == "shop_leave":
                return 50.0 if force_leave else 1.0
            if kind != "shop_buy":
                return 0.0
            handle = action.get("handle")
            if handle in tried:
                return -200.0
            params = _params(action)
            cost = _finite(params.get("cost"))
            if cost > gold:
                return -500.0
            entry = str(params.get("entryType") or "").lower()
            if not entry:
                try:
                    entry = str(classify_shop_action(action) or "").lower()
                except Exception:
                    entry = ""
            if entry == "card":
                try:
                    card = card_for_action(ctx, action) or params
                except Exception:
                    card = params
                gain = (_card_value(card) - 4.5) * 10.0
            elif entry == "relic":
                gain = 42.0
            elif entry == "potion":
                gain = 26.0 if open_slots > 0 else -60.0
            elif entry in ("card_removal", "removal", "purge"):
                gain = 48.0 if needs_removal else 6.0
            else:
                gain = 10.0
            return gain - cost * 0.35

        def on_choice(chosen):
            if _kind(chosen) == "shop_buy":
                tried.add(chosen.get("handle"))

        def summary(best):
            kind = _kind(best)
            if kind == "shop_leave":
                return "离开商店，保留金币"
            params = _params(best)
            entry = str(params.get("entryType") or "").lower()
            if entry == "card":
                try:
                    card = card_for_action(ctx, best) or params
                    name = str(card.get("name") or card.get("id") or "卡牌")
                except Exception:
                    name = "卡牌"
                return "购买卡牌：%s" % name
            if entry == "relic":
                return "购买遗物强化卡组"
            if entry == "potion":
                return "补充药水"
            if entry in ("card_removal", "removal", "purge"):
                return "付费移除废牌，精简卡组"
            return "购买商店物品"

        return _resolve_decision(
            actions, score, summary, on_choice=on_choice
        ) or safe_fallback_decision(observation)

    # ==================================================================
    # rest site
    # ==================================================================
    @_guard
    def decide_rest(self, observation):
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        if not actions:
            return safe_fallback_decision(observation)

        hp_ratio = _finite(ctx.hp_ratio)
        want_heal = hp_ratio < 0.62 or _finite(ctx.hp) < 32.0

        def classify(action):
            text_parts = []
            params = _params(action)
            for field in ("id", "optionId", "key", "title", "name", "description"):
                text_parts.append(str(params.get(field) or ""))
            text = " ".join(text_parts).lower()
            try:
                cls = str(classify_rest_action(action) or "").lower()
            except Exception:
                cls = ""
            if "rest" in cls or "heal" in cls:
                return "heal"
            if "smith" in cls or "upgrade" in cls:
                return "upgrade"
            if "rest" in text or "heal" in text or "休息" in text or "回复" in text:
                return "heal"
            if "smith" in text or "upgrade" in text or "锻造" in text or "升级" in text:
                return "upgrade"
            return "other"

        def score(action):
            if _kind(action) != "rest_choose":
                return 0.0
            cls = classify(action)
            if cls == "heal":
                return 80.0 if want_heal else 10.0
            if cls == "upgrade":
                return 70.0 if not want_heal else 8.0
            return 5.0

        def summary(best):
            cls = classify(best)
            if cls == "heal":
                return "休息恢复生命，保留血量优势"
            if cls == "upgrade":
                return "锻造升级核心卡牌"
            return "执行休息处选项"

        return _resolve_decision(actions, score, summary) or safe_fallback_decision(
            observation
        )

    # ==================================================================
    # events
    # ==================================================================
    @_guard
    def decide_event(self, observation):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        if not actions:
            return safe_fallback_decision(observation)

        key = self._screen_key(ctx, "event")
        tried = self._tried_set(key)
        visits = self._screen_visits.get(key, 0) + 1
        self._screen_visits[key] = visits
        force_leave = visits > 8 or len(tried) >= 4

        def score(action):
            kind = _kind(action)
            if kind != "event_choose":
                return 0.0
            handle = action.get("handle")
            if handle in tried:
                return -120.0
            params = _params(action)
            text = " ".join(
                str(params.get(field) or "")
                for field in (
                    "title",
                    "description",
                    "renderedDesc",
                    "text",
                    "label",
                    "prompt",
                )
            )
            low = text.lower()
            if (
                any(word in text for word in _LEAVE_WORDS)
                or "leave" in low
                or "proceed" in low
            ):
                return 40.0 if force_leave else 0.5
            try:
                eff = parse_effect_text(text)
            except Exception:
                eff = None
            value = 0.0
            hp_ratio = _finite(ctx.hp_ratio)
            if eff is not None:
                value += _finite(eff.gold_gain) * 0.12
                value -= _finite(eff.gold_loss) * 0.12
                value += _finite(eff.obtain_relic) * 9.0
                value += _finite(eff.obtain_card) * 3.0
                value += _finite(eff.obtain_potion) * 2.0
                value += _finite(eff.heal) * 0.7
                value += _finite(eff.max_hp_gain) * 1.6
                value -= _finite(eff.max_hp_loss) * 3.0
                value += _finite(eff.upgrade_card) * 4.0
                value += _finite(eff.remove_card) * 5.0
                value += _finite(eff.transform_card) * 2.0
                value -= _finite(eff.curse_risk) * 7.0
                hp_loss = _finite(eff.hp_loss)
                if hp_loss > 0:
                    value -= hp_loss * (3.5 if hp_ratio < 0.50 else 1.2)
            if any(word in text for word in _BAD_WORDS):
                value -= 8.0
            return value

        def on_choice(chosen):
            tried.add(chosen.get("handle"))

        def summary(best):
            params = _params(best)
            title = str(params.get("title") or params.get("label") or "").strip()
            if title:
                return "事件选择：%s" % title
            return "选择收益最高的事件选项"

        return _resolve_decision(
            actions, score, summary, on_choice=on_choice
        ) or safe_fallback_decision(observation)

    # ==================================================================
    # treasure / act / other
    # ==================================================================
    @_guard
    def decide_treasure(self, observation):
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        if not actions:
            return safe_fallback_decision(observation)

        def score(action):
            if _kind(action) == "treasure_open":
                return 100.0
            return 0.0

        def summary(best):
            if _kind(best) == "treasure_open":
                return "开启宝箱，获取遗物"
            return "处理宝箱房"

        return _resolve_decision(actions, score, summary) or safe_fallback_decision(
            observation
        )

    @_guard
    def decide_act(self, observation):
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        if not actions:
            return safe_fallback_decision(observation)

        def score(action):
            if _kind(action) == "act_proceed":
                return 100.0
            return 0.0

        return _resolve_decision(
            actions, score, lambda best: "进入下一幕，继续推进"
        ) or safe_fallback_decision(observation)

    @_guard
    def decide_other(self, observation):
        actions = [
            a for a in (observation.get("legalActions") or []) if isinstance(a, dict)
        ]
        if not actions:
            return safe_fallback_decision(observation)

        preferred = {
            "reward_take": 20.0,
            "card_take": 20.0,
            "act_proceed": 20.0,
            "treasure_open": 20.0,
            "map_go": 20.0,
            "end_turn": 10.0,
            "shop_leave": 8.0,
            "reward_skip": 1.0,
            "card_alternative": 0.0,
        }

        def score(action):
            return preferred.get(_kind(action), 0.0)

        return _resolve_decision(
            actions, score, lambda best: "执行当前阶段可用操作"
        ) or safe_fallback_decision(observation)

    # ==================================================================
    # selection screens
    # ==================================================================
    @_guard
    def decide_selection(self, observation, scope):
        self._ensure_state()
        if not isinstance(scope, dict):
            scope = observation.get("selectionScope") or {}
        if not isinstance(scope, dict):
            scope = {}

        candidates = [
            c
            for c in (scope.get("candidates") or [])
            if isinstance(c, dict) and isinstance(c.get("index"), int)
        ]
        if not candidates:
            return make_selection_decision(
                scope, [], prefer_cancel=True, summary="无有效候选，取消选择"
            )

        prompt = str(scope.get("prompt") or "")
        screen = str(scope.get("screen") or "")
        low = prompt.lower()

        if any(word in prompt for word in ("弃置", "丢弃", "舍弃")) or "discard" in low:
            intent = "discard"
        elif any(word in prompt for word in ("消耗", "除外")) or "exhaust" in low:
            intent = "exhaust"
        elif any(word in prompt for word in ("移除", "删除")) or "remove" in low:
            intent = "remove"
        elif "升级" in prompt or "upgrade" in low:
            intent = "upgrade"
        elif any(word in prompt for word in ("变化", "转变")) or "transform" in low:
            intent = "transform"
        elif "复制" in prompt or "duplicate" in low or "copy" in low:
            intent = "copy"
        else:
            intent = "choose"

        if intent == "choose" and screen == "NPlayerHand":
            intent = "discard"

        valued = []
        for cand in candidates:
            value = _card_value(cand)
            nested = cand.get("cards")
            if isinstance(nested, list) and nested:
                total = 0.0
                count = 0
                for entry in nested:
                    if isinstance(entry, dict):
                        total += _card_value(entry)
                        count += 1
                if count:
                    value = max(value, total / count)
            valued.append((cand, value))

        ascending = intent in ("discard", "exhaust", "remove", "transform")
        if ascending:
            valued.sort(key=lambda pair: (pair[1], pair[0].get("index", 0)))
        else:
            valued.sort(key=lambda pair: (-pair[1], pair[0].get("index", 0)))

        try:
            min_sel = int(scope.get("min") or 0)
        except (TypeError, ValueError):
            min_sel = 0
        try:
            max_sel = int(scope.get("max") or 0)
        except (TypeError, ValueError):
            max_sel = 0
        if max_sel <= 0:
            max_sel = len(candidates)
        max_sel = min(max_sel, len(candidates))
        min_sel = max(0, min(min_sel, max_sel))

        allow_empty = bool(scope.get("allowEmpty"))
        cancelable = bool(scope.get("cancelable"))

        if min_sel > 0:
            count = min_sel
        elif allow_empty:
            if ascending:
                bad = [pair for pair in valued if pair[1] < 3.0]
                count = min(len(bad), max_sel) if bad else 0
            else:
                count = max_sel
        else:
            count = max_sel

        count = max(0, min(count, max_sel, len(valued)))

        ranked = [pair[0]["index"] for pair in valued[:count]]
        prefer_cancel = cancelable and count == 0 and allow_empty

        if ascending:
            summary = "挑选价值最低的卡牌（%s）" % {
                "discard": "弃置",
                "exhaust": "消耗",
                "remove": "移除",
                "transform": "变化",
            }.get(intent, "处理")
        else:
            summary = "挑选价值最高的卡牌（%s）" % {
                "upgrade": "升级",
                "copy": "复制",
                "choose": "获取",
            }.get(intent, "获取")

        return make_selection_decision(
            scope,
            ranked,
            prefer_cancel=prefer_cancel,
            prefer_min=True,
            summary=summary,
            thinking="按卡组价值排序后取前 %d 张" % count,
        )


ALGORITHMS = {
    "silent_a0_kimi_k3": (
        lambda params: SilentA0Bot(),
        {
            "display_name": "猎手A0 · Kimi-K3",
            "family": "Silent-A0",
            "color": "#f472b6",
            "version": "1.0.0",
            "description": "A0 猎手：以毒伤与灵巧防御滚雪球，重视休息处回血、卡组精简与药水时机。",
        },
    ),
}
