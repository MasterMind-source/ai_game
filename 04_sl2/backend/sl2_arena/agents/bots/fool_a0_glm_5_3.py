"""愚者（FOOL）A0 机器人 · GLM-5.3

角色：FOOL（愚者）／飞升等级：A0／初始遗物：颂歌之弓（Song Bow）

核心思路
--------
* 战斗内：以「颂歌之弓」的节奏型出牌为核心——先铺能量/抽牌/增益，再集中输出；
  每一手都同时评估斩杀、格挡缺口、易伤/虚弱收益与能量性价比，药水只在真正救场时使用。
* 战斗外：A0 容错较高，路线偏进攻但保留血量底线；低血量优先营火，富裕时进商店，
  卡牌奖励按牌组规模动态收紧阈值，绝不因为贪牌而污染牌组。
* 选择界面：严格遵循 min/max 与可取消规则，按「取高弃低」意图排序返回候选索引。
* 防死循环：记录已跳过的卡牌奖励 (act, floor)、商店/事件已尝试句柄，保证状态机单调推进。
"""

from __future__ import annotations

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_reward_action,
    classify_selection_intent,
    classify_shop_action,
    effective_hp,
    extract_context,
    group_actions,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)

# ---------------------------------------------------------------------------
# 通用小工具（模块级、纯函数、无状态）
# ---------------------------------------------------------------------------

_MAX_SCORE = 1e6


def _finite(value, default=0.0):
    """把任意数值收敛为有限浮点数。"""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num or num in (float("inf"), float("-inf")):
        return default
    return max(-_MAX_SCORE, min(_MAX_SCORE, num))


def _num(value, default=0.0):
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _power_names(enemy):
    """兼容 list/dict 两种 powers 表示，返回小写名称列表。"""
    if not isinstance(enemy, dict):
        return []
    powers = enemy.get("powers")
    names = []
    if isinstance(powers, dict):
        for key, val in powers.items():
            if val:
                names.append(str(key))
    elif isinstance(powers, (list, tuple)):
        for item in powers:
            if isinstance(item, dict):
                for key in ("name", "id", "powerId", "title"):
                    if item.get(key):
                        names.append(str(item[key]))
                        break
            elif isinstance(item, str):
                names.append(item)
    return [n.lower() for n in names]


def _has_power(enemy, needle):
    needle = needle.lower()
    return any(needle in name for name in _power_names(enemy))


def _rest_kind(action):
    """归一化营火选项类型：rest / smith / other。"""
    kind = ""
    try:
        kind = str(classify_rest_action(action) or "").lower()
    except Exception:
        kind = ""
    params = action.get("params") or {}
    blob = " ".join(
        str(params.get(key) or "")
        for key in ("id", "title", "renderedDesc", "description")
    ).lower()
    if (
        kind in ("rest", "heal", "sleep")
        or "休息" in blob
        or "rest" in blob
        or "heal" in blob
    ):
        return "rest"
    if (
        kind in ("smith", "upgrade", "forge")
        or "锻造" in blob
        or "升级" in blob
        or "smith" in blob
    ):
        return "smith"
    return kind or "other"


def _potion_for_action(ctx, action):
    """根据 use_potion 动作定位药水对象。"""
    params = action.get("params") or {}
    potions = ctx.potions or ()
    slot = params.get("slot")
    if isinstance(slot, int) and 0 <= slot < len(potions):
        item = potions[slot]
        if isinstance(item, dict) and not item.get("empty"):
            return item
    potion_id = params.get("potionId") or params.get("id")
    if potion_id is not None:
        for item in potions:
            if isinstance(item, dict) and str(item.get("id")) == str(potion_id):
                return item
    index = params.get("index")
    if isinstance(index, int) and 0 <= index < len(potions):
        item = potions[index]
        if isinstance(item, dict):
            return item
    return {}


# ---------------------------------------------------------------------------
# 机器人
# ---------------------------------------------------------------------------


class FoolA0Bot(BaseArenaBot):
    """愚者 A0 专用启发式机器人。"""

    def __init__(self) -> None:
        try:
            super().__init__()
        except Exception:
            pass
        self._reset_state()

    # -- 运行期状态 ---------------------------------------------------------

    def _reset_state(self) -> None:
        self._skipped_card_rewards = set()  # {(act_index, total_floor)}
        self._shop_tried = {}  # {(act, floor): {handle, ...}}
        self._event_tried = {}  # {(act, floor): {handle, ...}}
        self._turn_marker = (-1, -1)

    def on_run_start(self, seed: str) -> None:
        try:
            super().on_run_start(seed)
        except Exception:
            pass
        self._reset_state()

    # -- 候选排序 / 统一出口 ------------------------------------------------

    def _rank(self, scored, all_actions):
        """按分数降序去重取前三；不足三个时用剩余合法动作补齐。"""
        best = {}
        for act, score in scored:
            if not isinstance(act, dict):
                continue
            aid = act.get("actionId")
            if not isinstance(aid, int):
                continue
            val = _finite(score)
            if aid not in best or val > best[aid][1]:
                best[aid] = (act, val)
        if len(best) < 3:
            for act in all_actions or ():
                if not isinstance(act, dict):
                    continue
                aid = act.get("actionId")
                if isinstance(aid, int) and aid not in best:
                    best[aid] = (act, -1000.0)
                    if len(best) >= 3:
                        break
        rows = sorted(
            best.values(), key=lambda pair: (-pair[1], pair[0].get("actionId", 0))
        )
        return rows[:3]

    def _emit(self, scored, all_actions, summary, thinking=""):
        rows = self._rank(scored, all_actions)
        if not rows:
            return None
        return choose_action(
            rows[0][0],
            summary=summary,
            thinking=thinking,
            scored=[(act, score) for act, score in rows],
        )

    # -- 卡牌估值 -----------------------------------------------------------

    def _card_value(self, card):
        """静态牌面价值：用于选牌、商店、升级/移除判断。"""
        try:
            feat = parse_card_features(card)
        except Exception:
            return 0.0
        if feat.is_curse_or_status or feat.unplayable:
            return -8.0
        value = 0.0
        value += min(_num(feat.total_damage), 30.0) * 0.35
        value += min(_num(feat.block), 25.0) * 0.28
        value += _num(feat.heal) * 0.30
        value += _num(feat.draw) * 1.10
        value += _num(feat.energy_gain) * 1.80
        value += _num(feat.star_gain) * 0.50
        value += (_num(feat.apply_vulnerable) + _num(feat.apply_weak)) * 1.20
        value += _num(feat.apply_poison) * 0.90
        value += _num(feat.gain_strength) * 1.60
        value += _num(feat.gain_dexterity) * 1.30
        value += _num(feat.gain_focus) * 1.40
        value += _num(feat.damage) * max(0, _num(feat.hits) - 1) * 0.05
        value -= max(0.0, _num(feat.energy_cost)) * 0.70
        if feat.is_x_cost:
            value += 1.0
        ctype = str(feat.card_type or "").lower()
        value += {"attack": 0.4, "skill": 0.5, "power": 1.2}.get(ctype, 0.3)
        rarity = str(feat.rarity or "").lower()
        value += {"common": 0.0, "uncommon": 0.8, "rare": 1.8}.get(rarity, 0.0)
        if feat.upgraded:
            value += 0.3
        if feat.exhausts:
            value -= 0.6
        if feat.ethereal:
            value -= 0.4
        return _finite(value)

    def _take_threshold(self, ctx):
        deck_size = len(ctx.master_deck or ())
        if deck_size < 10:
            return 0.5
        if deck_size < 16:
            return 2.5
        return 4.5

    def _has_upgradeable(self, ctx):
        for card in ctx.master_deck or ():
            try:
                feat = parse_card_features(card)
            except Exception:
                continue
            if feat.is_curse_or_status or feat.unplayable:
                continue
            if not feat.upgraded:
                return True
        return False

    def _wants_removal(self, ctx):
        deck = list(ctx.master_deck or ())
        for card in deck:
            try:
                feat = parse_card_features(card)
            except Exception:
                continue
            if feat.is_curse_or_status or feat.unplayable:
                return True
        return len(deck) >= 13

    # ------------------------------------------------------------------
    # 战斗
    # ------------------------------------------------------------------

    def decide_combat(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            if not actions:
                return safe_fallback_decision(observation, "战斗无可用动作")
            buckets = group_actions(actions)
            plays = buckets.get("play_card", [])
            potions = buckets.get("use_potion", [])
            ends = buckets.get("end_turn", [])

            incoming = total_incoming_damage(ctx.living_enemies)
            need_block = max(0, incoming - int(ctx.block or 0))
            lethal = incoming > 0 and incoming >= int(ctx.hp or 0)

            scored = []
            for act in plays:
                scored.append(
                    (act, self._score_play(ctx, act, incoming, need_block, lethal))
                )
            for act in potions:
                pot_score = self._score_potion(ctx, act, lethal, need_block)
                if pot_score > 0:
                    scored.append((act, pot_score))
            for act in ends:
                end_score = -1.0
                if need_block > 0:
                    end_score -= min(need_block, 20) * 0.05
                scored.append((act, end_score))

            if not scored:
                return safe_fallback_decision(observation, "战斗无可评估动作")
            summary = self._combat_summary(ctx, scored, actions, incoming, need_block)
            decision = self._emit(scored, actions, summary)
            if decision is None:
                return safe_fallback_decision(observation, "战斗排序失败")
            return decision
        except Exception:
            return safe_fallback_decision(observation, "战斗决策异常兜底")

    def _score_play(self, ctx, action, incoming, need_block, lethal):
        try:
            card = card_for_action(ctx, action) or {}
        except Exception:
            card = {}
        try:
            feat = parse_card_features(card)
        except Exception:
            return -50.0
        if feat.unplayable or feat.is_curse_or_status:
            return -60.0
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        score = 0.0
        total_damage = _num(feat.total_damage)

        if total_damage > 0:
            score += total_damage * 0.95
            if isinstance(target, dict) and target:
                try:
                    if feat.can_kill(target):
                        score += 60.0 + effective_hp(target) * 0.5
                    else:
                        score += 2.5
                except Exception:
                    score += 2.0
                if _has_power(target, "vulnerable"):
                    score += _num(feat.apply_vulnerable) * 1.5
                else:
                    score += _num(feat.apply_vulnerable) * 6.0
            else:
                score += _num(feat.apply_vulnerable) * 4.0
            if feat.is_aoe:
                score += 3.5 * max(0, len(ctx.hittable_enemies) - 1)
        else:
            score += _num(feat.apply_vulnerable) * 5.0

        if _num(feat.apply_weak) > 0:
            already_weak = all(_has_power(e, "weak") for e in ctx.living_enemies)
            score += _num(feat.apply_weak) * (1.5 if already_weak else 4.5)

        block = _num(feat.block)
        if block > 0:
            if need_block > 0:
                score += min(block, need_block) * 1.40
                score += max(0.0, block - need_block) * 0.25
                if lethal:
                    score += 25.0
            else:
                score += block * 0.30

        heal = _num(feat.heal)
        if heal > 0:
            score += heal * (2.2 if ctx.hp_ratio < 0.5 else 0.8)

        score += _num(feat.draw) * 2.5
        score += _num(feat.energy_gain) * 5.0
        score += _num(feat.star_gain) * 1.2
        score += _num(feat.apply_poison) * 2.5
        score += _num(feat.gain_strength) * (5.0 if ctx.turn <= 3 else 3.0)
        score += _num(feat.gain_dexterity) * 3.5
        score += _num(feat.gain_focus) * 3.5

        if str(feat.card_type or "").lower() == "power":
            score += 4.0 if ctx.turn <= 3 else 1.0

        score -= max(0.0, _num(feat.energy_cost)) * 0.45
        if feat.exhausts:
            score -= 1.2
        if feat.ethereal:
            score -= 0.5

        return _finite(score)

    def _score_potion(self, ctx, action, lethal, need_block):
        potion = _potion_for_action(ctx, action)
        desc = ""
        if isinstance(potion, dict):
            desc = str(
                potion.get("renderedDesc")
                or potion.get("description")
                or potion.get("name")
                or ""
            )
        try:
            eff = parse_effect_text(desc)
        except Exception:
            return -6.0

        score = -6.0  # 保存倾向：非必要不喝
        damage = _num(eff.damage)
        if damage > 0:
            score += damage * 0.50
            for enemy in ctx.hittable_enemies:
                if damage >= effective_hp(enemy):
                    score += 30.0
                    break
        block = _num(eff.block)
        if block > 0:
            score += min(block, max(need_block, 1)) * 0.60
            if lethal:
                score += 35.0
        heal = _num(eff.heal)
        if heal > 0:
            score += heal * (1.2 if ctx.hp_ratio < 0.5 else 0.3)
            if lethal:
                score += 25.0
        score += _num(eff.energy_gain) * 2.0
        score += _num(eff.draw) * 1.5
        score += _num(eff.max_hp_gain) * 1.0
        if eff.curse_risk:
            score -= 8.0
        return _finite(score)

    def _combat_summary(self, ctx, scored, actions, incoming, need_block):
        rows = self._rank(scored, actions)
        if not rows:
            return "第%d回合：无可用动作" % ctx.turn
        act = rows[0][0]
        kind = act.get("kind")
        if kind == "end_turn":
            return "第%d回合：无增值出牌，结束回合（来袭%d点）" % (ctx.turn, incoming)
        if kind == "use_potion":
            return "第%d回合：药水救场（来袭%d点，需挡%d）" % (
                ctx.turn,
                incoming,
                need_block,
            )
        try:
            card = card_for_action(ctx, act) or {}
        except Exception:
            card = {}
        name = str(card.get("name") or card.get("id") or "卡牌")
        return "第%d回合：打出「%s」（来袭%d点，需挡%d）" % (
            ctx.turn,
            name,
            incoming,
            need_block,
        )

    # ------------------------------------------------------------------
    # 卡牌奖励
    # ------------------------------------------------------------------

    def decide_card_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            takes = [a for a in actions if a.get("kind") == "card_take"]
            skips = []
            for act in actions:
                try:
                    if classify_card_alternative(act) == "skip":
                        skips.append(act)
                except Exception:
                    continue
            key = (ctx.act_index, ctx.total_floor)
            already_skipped = key in self._skipped_card_rewards

            scored = []
            for act in takes:
                try:
                    card = card_for_action(ctx, act) or (act.get("params") or {})
                except Exception:
                    card = act.get("params") or {}
                scored.append((act, self._card_value(card)))

            if not scored and not skips:
                return safe_fallback_decision(observation, "卡牌奖励无可用选项")

            best = max((s for _, s in scored), default=-99.0)

            if already_skipped:
                # 已经放弃过这张卡：不再打开同一奖励，直接取最优或跳过
                if scored:
                    decision = self._emit(
                        scored, actions, "该卡牌奖励已放弃，改取可用卡牌"
                    )
                else:
                    decision = self._emit(
                        [(skips[0], 1.0)] if skips else [],
                        actions,
                        "该卡牌奖励已放弃，跳过",
                    )
                return decision or safe_fallback_decision(observation, "卡牌奖励兜底")

            if skips and best < self._take_threshold(ctx):
                self._skipped_card_rewards.add(key)
                scored.append((skips[0], best + 2.0))
                decision = self._emit(scored, actions, "牌面价值不足，放弃该卡牌奖励")
                return decision or safe_fallback_decision(observation, "卡牌奖励兜底")

            decision = self._emit(scored, actions, "选取契合牌组的卡牌")
            if decision is None and skips:
                decision = self._emit([(skips[0], 1.0)], actions, "无合适卡牌，跳过")
            return decision or safe_fallback_decision(observation, "卡牌奖励兜底")
        except Exception:
            return safe_fallback_decision(observation, "卡牌奖励异常兜底")

    # ------------------------------------------------------------------
    # 通用奖励
    # ------------------------------------------------------------------

    def decide_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            takes = [a for a in actions if a.get("kind") == "reward_take"]
            skips = []
            for act in actions:
                try:
                    if classify_reward_action(act) == "skip":
                        skips.append(act)
                except Exception:
                    continue

            key = (ctx.act_index, ctx.total_floor)
            skipped_card = key in self._skipped_card_rewards
            has_open_slot = bool(ctx.open_potion_slots)

            scored = []
            for act in takes:
                params = act.get("params") or {}
                rtype = str(params.get("type") or "").lower()
                if "card" in rtype:
                    if skipped_card:
                        continue
                    value = 4.0
                elif "gold" in rtype:
                    value = 6.0
                elif "relic" in rtype:
                    value = 9.0
                elif "potion" in rtype:
                    value = 3.0 if has_open_slot else 0.5
                else:
                    value = 2.0
                scored.append((act, value))

            for act in skips:
                scored.append((act, -2.0))

            if not scored:
                return safe_fallback_decision(observation, "奖励界面无可用选项")
            decision = self._emit(scored, actions, "领取收益最高的奖励")
            return decision or safe_fallback_decision(observation, "奖励兜底")
        except Exception:
            return safe_fallback_decision(observation, "奖励异常兜底")

    # ------------------------------------------------------------------
    # 地图
    # ------------------------------------------------------------------

    def decide_map(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = [
                a
                for a in (observation.get("legalActions") or [])
                if a.get("kind") == "map_go"
            ]
            if not actions:
                return safe_fallback_decision(observation, "地图无可用节点")

            graph = None
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None
            weights = self._route_weights(ctx)

            scored = []
            for act in actions:
                params = act.get("params") or {}
                col = params.get("col")
                row = params.get("row")
                node_type = params.get("type") or "Unknown"
                value = self._node_bonus(ctx, node_type)
                if graph is not None and isinstance(col, int) and isinstance(row, int):
                    try:
                        value += graph.best_path_score(col, row, weights) * 0.6
                    except Exception:
                        pass
                scored.append((act, value))

            decision = self._emit(scored, actions, "选择风险与收益平衡的路线")
            return decision or safe_fallback_decision(observation, "地图兜底")
        except Exception:
            return safe_fallback_decision(observation, "地图异常兜底")

    def _route_weights(self, ctx):
        hp = ctx.hp_ratio
        elite = 2.2 if hp > 0.70 else (-1.5 if hp < 0.45 else 0.6)
        rest = 2.6 if hp < 0.60 else 1.0
        shop = 2.0 if ctx.gold >= 200 else 0.8
        return {
            "Monster": 1.0,
            "Elite": elite,
            "RestSite": rest,
            "Shop": shop,
            "Treasure": 2.8,
            "Unknown": 1.2,
            "Boss": 4.0,
            "SecondBoss": 4.0,
        }

    def _node_bonus(self, ctx, node_type):
        key = str(node_type or "").strip().lower()
        hp = ctx.hp_ratio
        if key in ("monster", "combat", "enemy"):
            return 1.2 if hp > 0.50 else 0.4
        if key in ("elite",):
            if hp > 0.70:
                return 2.4
            return -2.0 if hp < 0.45 else 0.8
        if key in ("restsite", "rest", "campfire"):
            return 3.2 if hp < 0.55 else 1.0
        if key in ("shop", "merchant"):
            return 2.6 if ctx.gold >= 180 else 0.6
        if key in ("treasure", "chest"):
            return 3.0
        if key in ("unknown", "event", "?"):
            return 1.4
        if key in ("boss", "secondboss"):
            return 5.0
        return 0.8

    # ------------------------------------------------------------------
    # 商店
    # ------------------------------------------------------------------

    def decide_shop(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            buys = [a for a in actions if a.get("kind") == "shop_buy"]
            leaves = []
            for act in actions:
                try:
                    if classify_shop_action(act) == "leave":
                        leaves.append(act)
                except Exception:
                    continue

            key = (ctx.act_index, ctx.total_floor)
            tried = self._shop_tried.setdefault(key, set())

            def _handle(act):
                return str(act.get("handle") or act.get("actionId"))

            stale = any(_handle(a) in tried for a in buys)
            if stale or len(tried) >= 6:
                if leaves:
                    decision = self._emit(
                        [(leaves[0], 5.0)] + [(a, 0.0) for a in buys],
                        actions,
                        "商店已无可推进交易，离开",
                    )
                    return decision or safe_fallback_decision(observation, "商店兜底")
                return safe_fallback_decision(observation, "商店无离开选项")

            scored = []
            for act in buys:
                params = act.get("params") or {}
                entry = str(params.get("entryType") or "").lower()
                cost = _num(params.get("cost"))
                if cost > ctx.gold:
                    continue
                if entry == "card":
                    value = self._card_value(params) - cost * 0.03
                    if value < 3.0:
                        continue
                elif entry == "relic":
                    value = 8.0 - cost * 0.02
                elif entry == "potion":
                    if not ctx.open_potion_slots:
                        continue
                    value = 3.0 - cost * 0.02
                elif entry == "card_removal":
                    if not self._wants_removal(ctx):
                        continue
                    value = 7.0 - cost * 0.02
                else:
                    continue
                if value <= 0:
                    continue
                scored.append((act, value))

            for act in leaves:
                scored.append((act, 0.6))

            if not scored:
                return safe_fallback_decision(observation, "商店无可用动作")

            decision = self._emit(scored, actions, "按性价比采购并保留金币")
            rows = self._rank(scored, actions)
            if rows and rows[0][0].get("kind") == "shop_buy":
                tried.add(_handle(rows[0][0]))
            return decision or safe_fallback_decision(observation, "商店兜底")
        except Exception:
            return safe_fallback_decision(observation, "商店异常兜底")

    # ------------------------------------------------------------------
    # 营火
    # ------------------------------------------------------------------

    def decide_rest(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = [
                a
                for a in (observation.get("legalActions") or [])
                if a.get("kind") == "rest_choose"
            ]
            if not actions:
                return safe_fallback_decision(observation, "营火无可用选项")

            scored = []
            for act in actions:
                kind = _rest_kind(act)
                if kind == "rest":
                    value = 3.0 - ctx.hp_ratio * 4.0
                    value += max(0.0, 0.70 - ctx.hp_ratio) * 8.0
                elif kind == "smith":
                    value = 2.0 if ctx.hp_ratio > 0.55 else 0.2
                    value += 1.0 if self._has_upgradeable(ctx) else -3.0
                else:
                    value = 1.0
                scored.append((act, value))

            decision = self._emit(scored, actions, "按血量在治疗与锻造之间取舍")
            return decision or safe_fallback_decision(observation, "营火兜底")
        except Exception:
            return safe_fallback_decision(observation, "营火异常兜底")

    # ------------------------------------------------------------------
    # 事件
    # ------------------------------------------------------------------

    def decide_event(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = [
                a
                for a in (observation.get("legalActions") or [])
                if a.get("kind") == "event_choose"
            ]
            if not actions:
                return safe_fallback_decision(observation, "事件无可用选项")

            key = (ctx.act_index, ctx.total_floor)
            tried = self._event_tried.setdefault(key, set())

            def _handle(act):
                return str(act.get("handle") or act.get("actionId"))

            scored = []
            for act in actions:
                params = act.get("params") or {}
                text = " ".join(
                    str(params.get(k) or "")
                    for k in ("title", "renderedDesc", "description")
                )
                try:
                    eff = parse_effect_text(text)
                except Exception:
                    eff = None
                value = 0.0
                if eff is not None:
                    value += _num(eff.gold_gain) * 0.08
                    value -= _num(eff.gold_loss) * 0.06
                    value += _num(eff.heal) * (0.9 if ctx.hp_ratio < 0.6 else 0.3)
                    value += _num(eff.max_hp_gain) * 1.2
                    value -= _num(eff.max_hp_loss) * 1.5
                    value -= _num(eff.hp_loss) * (1.6 if ctx.hp_ratio < 0.5 else 0.6)
                    value += _num(eff.obtain_relic) * 6.0
                    value += _num(eff.obtain_potion) * 1.5
                    value += _num(eff.upgrade_card) * 2.0
                    value += _num(eff.remove_card) * 2.0
                    value -= _num(eff.curse_risk) * 4.0
                low = text.lower()
                if "离开" in text or "leave" in low or "ignore" in low:
                    value += 0.2
                if _handle(act) in tried:
                    value -= 50.0  # 未推进的事件选项
                scored.append((act, value))

            decision = self._emit(scored, actions, "评估事件代价与收益后抉择")
            rows = self._rank(scored, actions)
            if rows:
                tried.add(_handle(rows[0][0]))
            return decision or safe_fallback_decision(observation, "事件兜底")
        except Exception:
            return safe_fallback_decision(observation, "事件异常兜底")

    # ------------------------------------------------------------------
    # 宝箱 / 幕间推进 / 其他
    # ------------------------------------------------------------------

    def decide_treasure(self, observation: dict):
        try:
            actions = [
                a
                for a in (observation.get("legalActions") or [])
                if a.get("kind") == "treasure_open"
            ]
            if not actions:
                return safe_fallback_decision(observation, "宝箱无可用选项")
            scored = [(actions[0], 10.0)] + [(a, 1.0) for a in actions[1:]]
            decision = self._emit(scored, actions, "开启宝箱获取遗物")
            return decision or safe_fallback_decision(observation, "宝箱兜底")
        except Exception:
            return safe_fallback_decision(observation, "宝箱异常兜底")

    def decide_act(self, observation: dict):
        try:
            actions = [
                a
                for a in (observation.get("legalActions") or [])
                if a.get("kind") == "act_proceed"
            ]
            if not actions:
                return safe_fallback_decision(observation, "无幕间推进动作")
            scored = [(actions[0], 10.0)] + [(a, 1.0) for a in actions[1:]]
            decision = self._emit(scored, actions, "推进至下一幕")
            return decision or safe_fallback_decision(observation, "幕间兜底")
        except Exception:
            return safe_fallback_decision(observation, "幕间异常兜底")

    def decide_other(self, observation: dict):
        try:
            actions = observation.get("legalActions") or []
            if not actions:
                return safe_fallback_decision(observation, "无可用动作")
            scored = [(act, -float(i)) for i, act in enumerate(actions)]
            decision = self._emit(scored, actions, "兜底：按协议顺序选择动作")
            return decision or safe_fallback_decision(observation, "兜底")
        except Exception:
            return safe_fallback_decision(observation, "兜底异常")

    # ------------------------------------------------------------------
    # 选择界面
    # ------------------------------------------------------------------

    def decide_selection(self, observation: dict, scope: dict):
        try:
            scope = scope or observation.get("selectionScope") or {}
            candidates = scope.get("candidates") or []
            if not candidates:
                return make_selection_decision(
                    scope, [], prefer_cancel=True, summary="无候选，取消选择"
                )

            intent = self._selection_intent(scope)
            scored = []
            for cand in candidates:
                if not isinstance(cand, dict):
                    continue
                index = cand.get("index")
                if not isinstance(index, int):
                    continue
                scored.append((index, self._candidate_value(cand, intent)))
            if not scored:
                return make_selection_decision(
                    scope, [], prefer_cancel=True, summary="候选无效，取消选择"
                )
            scored.sort(key=lambda pair: (-pair[1], pair[0]))

            min_count = int(_num(scope.get("min"), 0))
            max_count = int(_num(scope.get("max"), 0)) or max(min_count, 1)
            cancelable = bool(scope.get("cancelable"))
            allow_empty = bool(scope.get("allowEmpty"))

            if min_count > 0:
                count = min_count
            elif allow_empty:
                count = 0
            else:
                count = 1
            count = max(0, min(count, max_count, len(scored)))
            if count == 0 and not cancelable:
                count = min(max_count, 1, len(scored))

            ranked = [index for index, _ in scored[:count]]
            prefer_cancel = count == 0 and cancelable
            summary = "按「%s」意图选择%d项" % (intent, count)
            return make_selection_decision(
                scope,
                ranked,
                prefer_cancel=prefer_cancel,
                prefer_min=True,
                summary=summary,
            )
        except Exception:
            return safe_fallback_decision(observation, "选择异常兜底")

    def _selection_intent(self, scope):
        text = " ".join(
            str(scope.get(key) or "") for key in ("prompt", "screen", "selectionId")
        ).lower()
        raw = ""
        try:
            raw = str(classify_selection_intent(scope) or "").lower()
        except Exception:
            raw = ""
        blob = text + " " + raw
        if any(k in blob for k in ("discard", "弃置", "丢弃", "舍弃")):
            return "discard"
        if any(k in blob for k in ("exhaust", "消耗")):
            return "exhaust"
        if any(
            k in blob for k in ("remove", "移除", "删除", "transform", "转化", "变换")
        ):
            return "remove"
        if any(k in blob for k in ("upgrade", "升级", "锻造")):
            return "upgrade"
        if any(k in blob for k in ("duplicate", "copy", "复制")):
            return "copy"
        return "take"

    def _candidate_value(self, cand, intent):
        base = self._card_value(cand)
        if base == 0.0:
            # 非卡牌候选（遗物/药水/整包）：用稀有度或描述兜底
            desc = str(cand.get("renderedDesc") or cand.get("description") or "")
            if desc:
                try:
                    eff = parse_effect_text(desc)
                    base = (
                        _num(eff.damage) * 0.3
                        + _num(eff.block) * 0.25
                        + _num(eff.heal) * 0.3
                        + _num(eff.gold_gain) * 0.08
                        + _num(eff.obtain_relic) * 3.0
                        - _num(eff.curse_risk) * 3.0
                    )
                except Exception:
                    base = 0.0
        if intent in ("discard", "exhaust", "remove"):
            return _finite(-base)
        if intent == "upgrade":
            try:
                feat = parse_card_features(cand)
                return _finite(base + (2.0 if not feat.upgraded else -3.0))
            except Exception:
                return _finite(base)
        if intent == "copy":
            return _finite(base * 1.2)
        return _finite(base)


ALGORITHMS = {
    "fool_a0_glm_5_3": (
        lambda params: FoolA0Bot(),
        {
            "display_name": "愚者A0 · GLM-5.3",
            "family": "Fool-A0",
            "color": "#34d399",
            "version": "1.0.0",
            "description": "愚者 A0 节奏流机器人：颂歌之弓出牌排序、斩杀优先、稳健路线与资源守恒。",
        },
    ),
}
