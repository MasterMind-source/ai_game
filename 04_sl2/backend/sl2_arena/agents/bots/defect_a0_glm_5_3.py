"""故障机器人 A0 机器人 —— 故障A0 · GLM-5.3。

角色 / 升华：DEFECT（故障机器人）/ A0。
初始遗物：Cracked Core —— 每场战斗开始自动充能 1 个闪电球。

战斗经济（in-combat）
    1. 优先用低费高收益牌把每回合能量打满，0 费牌额外加权。
    2. 充能/激发/集中按「集中 > 充能 > 激发」排序；集中是最强成长轴。
    3. 闪电负责输出，冰霜负责承伤；先算 incoming 再决定防御额度。
    4. 斩杀线（dmg >= effective_hp）给高额奖励，鼓励集火低血量目标。
    5. 药水只在濒死、精英、Boss 或受伤溢出时使用，避免浪费。

成长规划（out-of-combat）
    1. 卡牌奖励按「伤害/格挡 ÷ 费用 + 稀有度 + 球协同」打分，基础打击/防御降权。
    2. 卡组 < 12 张时放宽门槛，>= 28 张时显著收紧，避免稀释。
    3. 商店优先买遗物与关键卡，卡组有诅咒时优先删牌。
    4. 休息点：HP < 60% 休息，否则锻造升级。

路线胃口
    HP > 75% 时接受精英（拿遗物），HP < 55% 时避开精英、偏向休息点与商店。
    宝藏永远优先，未知房间保持中性偏好。

选牌界面意图
    弃置/消耗 → 优先丢诅咒与最低价值牌；升级/复制 → 优先最高价值牌；
    移除 → 先诅咒再基础打击/防御。
"""

from __future__ import annotations

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_selection_intent,
    classify_shop_action,
    effective_hp,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)

__all__ = ["DefectA0Bot", "ALGORITHMS"]

_ALGORITHM_ID = "defect_a0_glm_5_3"


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------
def _finite(value, default: float = 0.0) -> float:
    """把任意输入压成有限浮点数。"""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num or num in (float("inf"), float("-inf")):
        return default
    return num


def _alt_tag(action) -> str:
    try:
        return str(classify_card_alternative(action) or "other")
    except Exception:
        return "other"


def _rest_tag(action) -> str:
    try:
        return str(classify_rest_action(action) or "other")
    except Exception:
        return "other"


def _shop_tag(action) -> str:
    try:
        return str(classify_shop_action(action) or "other")
    except Exception:
        return "other"


def _ranked_decision(observation, action, summary, ranked, thinking=""):
    """统一出口：保证 chosen 第一、分数降序、至多 3 个互不相同的候选。"""
    actions = observation.get("legalActions") or []
    by_id: dict[int, dict] = {}
    legal: list[dict] = []
    for item in actions:
        if not isinstance(item, dict):
            continue
        aid = item.get("actionId")
        if not isinstance(aid, int) or aid in by_id:
            continue
        by_id[aid] = item
        legal.append(item)

    if not legal:
        return safe_fallback_decision(observation, "无合法动作，安全兜底")

    chosen_id = action.get("actionId") if isinstance(action, dict) else None
    if chosen_id not in by_id:
        action = legal[0]
        chosen_id = action["actionId"]

    picked: list[tuple[dict, float]] = []
    used: set[int] = set()
    for entry in ranked or ():
        if not isinstance(entry, (tuple, list)) or len(entry) < 2:
            continue
        act = entry[0]
        if not isinstance(act, dict):
            continue
        aid = act.get("actionId")
        if not isinstance(aid, int) or aid not in by_id or aid in used:
            continue
        used.add(aid)
        picked.append((by_id[aid], _finite(entry[1])))

    if chosen_id not in used:
        used.add(chosen_id)
        picked.append((by_id[chosen_id], 0.0))

    for act in legal:
        if len(picked) >= 3:
            break
        if act["actionId"] in used:
            continue
        used.add(act["actionId"])
        picked.append((act, -1.0))

    top = max((score for _, score in picked), default=0.0)
    final: list[tuple[dict, float]] = []
    for act, score in picked:
        if act["actionId"] == chosen_id:
            score = top + 1.0
        final.append((act, _finite(score)))

    final.sort(key=lambda pair: pair[1], reverse=True)

    if len(final) > 3:
        head = [pair for pair in final if pair[0]["actionId"] == chosen_id][:1]
        rest = [pair for pair in final if pair[0]["actionId"] != chosen_id]
        final = head + rest[: max(0, 3 - len(head))]

    scored = tuple((act, _finite(score)) for act, score in final)
    return choose_action(action, summary=summary, thinking=thinking, scored=scored)


# ---------------------------------------------------------------------------
# 机器人
# ---------------------------------------------------------------------------
class DefectA0Bot(BaseArenaBot):
    """故障机器人 A0 策略机器人。"""

    def __init__(self) -> None:
        try:
            super().__init__()
        except Exception:
            pass
        self._reset_state()

    # -- 状态管理 ---------------------------------------------------------
    def _reset_state(self) -> None:
        self._seed = ""
        self._skipped_card_rewards: set = set()
        self._shop_tried: set = set()
        self._event_tried: set = set()
        self._shop_floor = None
        self._shop_visits = 0
        self._event_floor = None
        self._event_visits = 0

    def on_run_start(self, seed: str) -> None:
        try:
            super().on_run_start(seed)
        except Exception:
            pass
        self._reset_state()
        self._seed = str(seed or "")

    # ------------------------------------------------------------------
    # 卡牌价值（静态，不依赖战况）
    # ------------------------------------------------------------------
    def _card_static_value(self, card) -> float:
        try:
            f = parse_card_features(card)
        except Exception:
            return 5.0
        cost = 1.0 if f.is_x_cost else max(1.0, _finite(f.energy_cost, 1.0))
        value = 0.0
        dmg = _finite(f.total_damage, 0.0)
        if dmg > 0:
            value += min(dmg, 40.0) / cost * 0.8
            if f.is_aoe:
                value += 2.5
            if _finite(f.hits, 1.0) > 1:
                value += 0.8
        blk = _finite(f.block, 0.0)
        if blk > 0:
            value += min(blk, 40.0) / cost * 0.7
        value += _finite(f.draw, 0.0) * 1.2
        value += _finite(f.energy_gain, 0.0) * 2.5
        value += _finite(f.gain_focus, 0.0) * 4.0
        value += _finite(f.gain_strength, 0.0) * 2.5
        value += _finite(f.gain_dexterity, 0.0) * 2.0
        value += _finite(f.heal, 0.0) * 0.6
        value += (
            _finite(f.apply_vulnerable, 0.0)
            + _finite(f.apply_weak, 0.0)
            + _finite(f.apply_poison, 0.0)
        ) * 0.4
        if str(f.card_type or "").lower() == "power":
            value += 2.5
        if f.rarity == "Rare":
            value += 2.0
        elif f.rarity == "Uncommon":
            value += 0.8
        if f.upgraded:
            value += 0.6
        if f.exhausts:
            value -= 0.6
        if f.ethereal:
            value -= 0.5
        if f.is_curse_or_status:
            value -= 20.0
        cid = ""
        if isinstance(card, dict):
            cid = str(card.get("id") or card.get("name") or "").upper()
        if cid.startswith("STRIKE") or cid.startswith("DEFEND"):
            value -= 3.0
        return value

    def _card_take_threshold(self, ctx) -> float:
        size = len(ctx.master_deck)
        if size < 12:
            return 3.0
        if size < 20:
            return 3.6
        if size < 28:
            return 4.2
        return 6.0

    def _card_reward_score(self, ctx, card) -> float:
        try:
            f = parse_card_features(card)
        except Exception:
            return -10.0
        if f.is_curse_or_status or f.unplayable:
            return -60.0
        value = self._card_static_value(card)
        cid = ""
        if isinstance(card, dict):
            desc = str(card.get("renderedDesc") or "")
            if "集中" in desc or "Focus" in desc:
                value += 4.0
            if "充能" in desc or "Channel" in desc:
                value += 2.0
            if "冰霜" in desc or "Frost" in desc:
                value += 1.2
            cid = str(card.get("id") or card.get("name") or "")
        if cid:
            dup = 0
            for owned in ctx.master_deck:
                if str(owned.get("id") or owned.get("name") or "") == cid:
                    dup += 1
            if dup >= 1:
                value -= 1.8 * dup
        size = len(ctx.master_deck)
        if size >= 28:
            value -= (size - 27) * 0.7
        return value

    # ------------------------------------------------------------------
    # 战斗
    # ------------------------------------------------------------------
    def decide_combat(self, observation: dict):
        try:
            return self._combat(observation)
        except Exception:
            return safe_fallback_decision(observation, "战斗决策异常，安全兜底")

    def _combat(self, observation: dict):
        ctx = extract_context(observation)
        actions = observation.get("legalActions") or []
        living = list(ctx.living_enemies)
        incoming = total_incoming_damage(living)

        play_scores: dict[int, float] = {}
        best_play = -999.0
        for act in actions:
            if not isinstance(act, dict) or act.get("kind") != "play_card":
                continue
            aid = act.get("actionId")
            if not isinstance(aid, int):
                continue
            card = card_for_action(ctx, act)
            score = (
                self._score_play(ctx, act, card, incoming, living) if card else -50.0
            )
            play_scores[aid] = score
            if score > best_play:
                best_play = score

        ranked: list[tuple[dict, float]] = []
        for act in actions:
            if not isinstance(act, dict):
                continue
            kind = act.get("kind")
            aid = act.get("actionId")
            if kind == "play_card":
                ranked.append((act, play_scores.get(aid, -50.0)))
            elif kind == "use_potion":
                ranked.append((act, self._score_potion(ctx, act, incoming)))
            elif kind == "end_turn":
                if not play_scores:
                    score = 9.0
                elif best_play >= 2.0:
                    score = 0.4
                elif best_play > 0.0:
                    score = 1.2
                else:
                    score = 6.5
                if ctx.energy > 0 and best_play > 0.0:
                    score -= 0.5
                ranked.append((act, score))
            elif kind == "drop_potion":
                ranked.append((act, -25.0))
            else:
                ranked.append((act, 0.0))

        if not ranked:
            return safe_fallback_decision(observation, "战斗阶段无可用动作")

        ranked.sort(key=lambda pair: pair[1], reverse=True)
        chosen = ranked[0][0]
        summary = self._combat_summary(ctx, chosen, ranked[0][1], incoming)
        return _ranked_decision(observation, chosen, summary, ranked)

    def _score_play(self, ctx, action, card, incoming, living) -> float:
        try:
            f = parse_card_features(card)
        except Exception:
            return -40.0
        if f.is_curse_or_status or f.unplayable:
            return -60.0

        cost = 0.0 if f.is_x_cost else _finite(f.energy_cost, 0.0)
        if not f.is_x_cost and cost > ctx.energy + 1e-9:
            return -80.0

        score = 0.0
        dmg = _finite(f.total_damage, 0.0)
        if dmg > 0.0 and living:
            if f.is_aoe:
                applied = 0.0
                kills = 0
                for enemy in living:
                    hp = max(0, effective_hp(enemy))
                    applied += min(dmg, hp)
                    if hp > 0 and dmg >= hp:
                        kills += 1
                score += applied * 1.05 + kills * 14.0
                if len(living) >= 3:
                    score += 5.0
            else:
                target = target_enemy_for_action(ctx, action)
                if target is not None:
                    hp = max(0, effective_hp(target))
                    score += min(dmg, hp) * 1.05
                    if hp > 0 and dmg >= hp:
                        score += 16.0
                        score += max(0, len(living) - 1) * 2.0
                    score += max(0.0, 25.0 - hp) * 0.1
                else:
                    score += dmg * 0.8
        elif dmg > 0.0:
            score += dmg * 0.6

        blk = _finite(f.block, 0.0)
        if blk > 0.0:
            need = max(0.0, incoming - ctx.block)
            score += min(blk, need) * 1.2 + max(0.0, blk - need) * 0.28

        heal = _finite(f.heal, 0.0)
        if heal > 0.0:
            score += min(heal, max(0.0, ctx.max_hp - ctx.hp)) * 1.7

        score += _finite(f.draw, 0.0) * 1.15
        score += _finite(f.energy_gain, 0.0) * 2.4
        score += _finite(f.star_gain, 0.0) * 0.4
        score += _finite(f.gain_strength, 0.0) * 7.0
        score += _finite(f.gain_dexterity, 0.0) * 5.0
        score += _finite(f.gain_focus, 0.0) * 14.0

        vuln = _finite(f.apply_vulnerable, 0.0)
        if vuln > 0.0:
            score += 3.0 + min(6.0, vuln * 1.5)
        weak = _finite(f.apply_weak, 0.0)
        if weak > 0.0:
            score += (4.0 if incoming > 0 else 1.5) + min(4.0, weak)
        poison = _finite(f.apply_poison, 0.0)
        if poison > 0.0:
            score += 2.5 + min(5.0, poison * 0.8)

        if str(f.card_type or "").lower() == "power":
            score += 9.0 if ctx.turn <= 3 else 4.0
        if f.exhausts:
            score -= 1.2
        if f.ethereal:
            score -= 1.0
        if f.has_enchantment:
            score += 0.8

        if isinstance(card, dict):
            text = (
                str(card.get("renderedDesc") or "") + " " + str(card.get("name") or "")
            )
            if "集中" in text or "Focus" in text:
                score += 6.0
            if "充能" in text or "Channel" in text:
                score += 4.0
            if "激发" in text or "Evoke" in text:
                score += 3.0
                if len(ctx.orbs) >= 3:
                    score += 2.0
            if "闪电" in text or "Lightning" in text:
                score += 1.5
            if "冰霜" in text or "Frost" in text:
                score += 2.0
            if "黑暗" in text or "Darkness" in text:
                score += 2.5

        score -= cost * 0.45
        if cost == 0.0:
            score += 0.8
        return score

    def _score_potion(self, ctx, action, incoming) -> float:
        params = action.get("params") if isinstance(action, dict) else None
        if not isinstance(params, dict):
            params = {}
        text = str(params.get("renderedDesc") or params.get("name") or "")
        value = 0.0
        try:
            eff = parse_effect_text(text)
        except Exception:
            eff = None
        if eff is not None:
            value += _finite(eff.damage, 0.0) * 0.8
            value += _finite(eff.block, 0.0) * 0.9
            value += _finite(eff.heal, 0.0) * 1.1
            value += _finite(eff.energy_gain, 0.0) * 2.0
            value += _finite(eff.draw, 0.0) * 1.0
            value += _finite(eff.max_hp_gain, 0.0) * 2.5
            if eff.aoe:
                value += 4.0
        if value <= 0.0:
            return 0.0
        danger = ctx.hp_ratio < 0.45 or incoming >= ctx.hp
        encounter = str(ctx.encounter_id or "").lower()
        if "boss" in encounter or "elite" in encounter:
            danger = True
        if not danger:
            value *= 0.12
        return min(value, 45.0)

    def _combat_summary(self, ctx, action, score, incoming) -> str:
        kind = action.get("kind") if isinstance(action, dict) else ""
        if kind == "play_card":
            card = card_for_action(ctx, action) or {}
            name = card.get("name") or card.get("id") or "卡牌"
            target = target_enemy_for_action(ctx, action)
            target_name = (target or {}).get("name") or ""
            if target_name:
                return f"出牌「{name}」指向 {target_name}，收益约 {score:.0f}"
            return f"出牌「{name}」，收益约 {score:.0f}"
        if kind == "end_turn":
            return f"结束回合，承伤预估 {incoming}，保留能量 {ctx.energy}"
        if kind == "use_potion":
            return "使用药水化解当前威胁"
        return "执行战斗动作"

    # ------------------------------------------------------------------
    # 卡牌奖励
    # ------------------------------------------------------------------
    def decide_card_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            key = (int(ctx.act_index or 0), int(ctx.total_floor or 0))
            threshold = self._card_take_threshold(ctx)
            if key in self._skipped_card_rewards:
                threshold = 1000.0

            ranked: list[tuple[dict, float]] = []
            for act in actions:
                if not isinstance(act, dict):
                    continue
                kind = act.get("kind")
                if kind == "card_take":
                    card = card_for_action(ctx, act) or (act.get("params") or {})
                    ranked.append((act, self._card_reward_score(ctx, card)))
                elif kind == "card_alternative":
                    if _alt_tag(act) == "skip":
                        ranked.append((act, threshold))
                    else:
                        ranked.append((act, 2.0))
                else:
                    ranked.append((act, 0.0))

            if not ranked:
                return safe_fallback_decision(observation, "卡牌奖励无可用动作")

            ranked.sort(key=lambda pair: pair[1], reverse=True)
            chosen = ranked[0][0]
            if chosen.get("kind") == "card_alternative" and _alt_tag(chosen) == "skip":
                self._skipped_card_rewards.add(key)
                summary = "卡牌奖励：当前选项均低于卡组质量线，跳过"
            else:
                card = card_for_action(ctx, chosen) or {}
                name = card.get("name") or card.get("id") or "卡牌"
                summary = f"卡牌奖励：选取「{name}」提升卡组质量"
            return _ranked_decision(observation, chosen, summary, ranked)
        except Exception:
            return safe_fallback_decision(observation, "卡牌奖励决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 奖励
    # ------------------------------------------------------------------
    def decide_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            key = (int(ctx.act_index or 0), int(ctx.total_floor or 0))
            skipped = key in self._skipped_card_rewards
            has_slot = bool(ctx.open_potion_slots)
            deck_wants = len(ctx.master_deck) < 30

            ranked: list[tuple[dict, float]] = []
            for act in actions:
                if not isinstance(act, dict):
                    continue
                kind = act.get("kind")
                if kind == "reward_take":
                    params = (
                        act.get("params") if isinstance(act.get("params"), dict) else {}
                    )
                    score = self._reward_score(
                        ctx, params, skipped, has_slot, deck_wants
                    )
                    ranked.append((act, score))
                elif kind == "reward_skip":
                    ranked.append((act, 12.0 if skipped else 1.5))
                else:
                    ranked.append((act, 0.0))

            if not ranked:
                return safe_fallback_decision(observation, "奖励阶段无可用动作")

            ranked.sort(key=lambda pair: pair[1], reverse=True)
            chosen = ranked[0][0]
            summary = self._reward_summary(ctx, chosen, skipped)
            return _ranked_decision(observation, chosen, summary, ranked)
        except Exception:
            return safe_fallback_decision(observation, "奖励决策异常，安全兜底")

    def _reward_score(self, ctx, params, skipped, has_slot, deck_wants) -> float:
        rtype = str(params.get("type") or "")
        if rtype == "GoldReward":
            return 9.0
        if rtype == "RelicReward":
            return 10.0
        if rtype == "PotionReward":
            return 6.0 if has_slot else 1.0
        if rtype == "CardReward":
            if skipped:
                return -50.0
            if not deck_wants:
                return -6.0
            choices = params.get("cards") or params.get("cardChoices") or []
            if isinstance(choices, list) and choices:
                best = -999.0
                for card in choices:
                    if isinstance(card, dict):
                        best = max(best, self._card_reward_score(ctx, card))
                if best < self._card_take_threshold(ctx):
                    return 0.5
            return 7.0
        return 6.0

    def _reward_summary(self, ctx, action, skipped) -> str:
        kind = action.get("kind") if isinstance(action, dict) else ""
        params = action.get("params") if isinstance(action.get("params"), dict) else {}
        if kind == "reward_skip":
            return (
                "跳过已放弃的卡牌奖励，避免循环"
                if skipped
                else "跳过当前奖励，保持卡组精简"
            )
        rtype = str(params.get("type") or "")
        mapping = {
            "GoldReward": "领取金币",
            "RelicReward": "领取遗物",
            "PotionReward": "领取药水",
            "CardReward": "查看卡牌奖励",
        }
        return mapping.get(rtype, "领取奖励")

    # ------------------------------------------------------------------
    # 地图
    # ------------------------------------------------------------------
    def decide_map(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = [
                act
                for act in (observation.get("legalActions") or [])
                if isinstance(act, dict) and act.get("kind") == "map_go"
            ]
            if not actions:
                return safe_fallback_decision(observation, "地图阶段无可用节点")

            weights = self._map_weights(ctx)
            graph = None
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None

            ranked: list[tuple[dict, float]] = []
            for act in actions:
                params = (
                    act.get("params") if isinstance(act.get("params"), dict) else {}
                )
                node_type = str(params.get("type") or "Unknown")
                col = params.get("col")
                row = params.get("row")
                score = self._node_base_score(ctx, node_type)
                if graph is not None and isinstance(col, int) and isinstance(row, int):
                    try:
                        score += graph.best_path_score(col, row, weights) * 0.9
                    except Exception:
                        pass
                ranked.append((act, score))

            ranked.sort(key=lambda pair: pair[1], reverse=True)
            chosen = ranked[0][0]
            params = (
                chosen.get("params") if isinstance(chosen.get("params"), dict) else {}
            )
            node_type = str(params.get("type") or "Unknown")
            summary = (
                f"路线：前往 {node_type}（HP {ctx.hp}/{ctx.max_hp}，金币 {ctx.gold}）"
            )
            return _ranked_decision(observation, chosen, summary, ranked)
        except Exception:
            return safe_fallback_decision(observation, "地图决策异常，安全兜底")

    def _map_weights(self, ctx) -> dict:
        hp = _finite(ctx.hp_ratio, 0.7)
        weights = {
            "Monster": 1.0,
            "Elite": 0.0,
            "RestSite": 1.8,
            "Shop": 1.5,
            "Treasure": 5.0,
            "Unknown": 1.2,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        if hp > 0.75:
            weights["Elite"] = 4.0
        elif hp > 0.55:
            weights["Elite"] = 2.0
        else:
            weights["Elite"] = -1.5
        weights["RestSite"] = 3.5 if hp < 0.6 else 1.8
        weights["Shop"] = 3.0 if ctx.gold >= 120 else 1.5
        return weights

    def _node_base_score(self, ctx, node_type: str) -> float:
        name = str(node_type or "").lower()
        hp = _finite(ctx.hp_ratio, 0.7)
        if "treasure" in name:
            return 8.0
        if "rest" in name:
            return 5.0 if hp < 0.6 else 2.0
        if "shop" in name:
            return 3.5 if ctx.gold >= 100 else 2.0
        if "elite" in name:
            return 4.0 if hp > 0.7 else -2.0
        if "secondboss" in name or "boss" in name:
            return 0.0
        if "monster" in name or "combat" in name:
            return 2.5
        if "unknown" in name or "event" in name:
            return 2.0
        return 1.0

    # ------------------------------------------------------------------
    # 商店
    # ------------------------------------------------------------------
    def decide_shop(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            floor = int(ctx.total_floor or 0)
            if self._shop_floor != floor:
                self._shop_floor = floor
                self._shop_visits = 0
            self._shop_visits += 1

            curse_count = self._count_curses(ctx)
            basics = self._count_basics(ctx)

            buy_scores: list[tuple[dict, float]] = []
            for act in actions:
                if not isinstance(act, dict) or act.get("kind") != "shop_buy":
                    continue
                buy_scores.append(
                    (act, self._shop_buy_score(ctx, act, floor, curse_count, basics))
                )

            best_buy = max((score for _, score in buy_scores), default=-999.0)
            ranked: list[tuple[dict, float]] = list(buy_scores)
            for act in actions:
                if not isinstance(act, dict):
                    continue
                kind = act.get("kind")
                if kind == "shop_buy":
                    continue
                if kind == "shop_leave" or _shop_tag(act) == "leave":
                    leave = 9.0 if best_buy < 4.0 else 2.5
                    if self._shop_visits > 12:
                        leave += 100.0
                    ranked.append((act, leave))
                else:
                    ranked.append((act, 0.0))

            if not ranked:
                return safe_fallback_decision(observation, "商店阶段无可用动作")

            ranked.sort(key=lambda pair: pair[1], reverse=True)
            chosen = ranked[0][0]
            if chosen.get("kind") == "shop_buy":
                handle = str(chosen.get("handle") or "")
                if handle:
                    self._shop_tried.add((floor, handle))
                params = (
                    chosen.get("params")
                    if isinstance(chosen.get("params"), dict)
                    else {}
                )
                entry = str(params.get("entryType") or "item")
                summary = f"商店：购入 {entry}（花费 {params.get('cost')}，剩余金币 {ctx.gold}）"
            else:
                summary = "商店：当前货架性价比不足，离开"
            return _ranked_decision(observation, chosen, summary, ranked)
        except Exception:
            return safe_fallback_decision(observation, "商店决策异常，安全兜底")

    def _count_curses(self, ctx) -> int:
        total = 0
        for card in ctx.master_deck:
            ctype = str(card.get("type") or card.get("cardType") or "").lower()
            if ctype in ("curse", "status"):
                total += 1
        return total

    def _count_basics(self, ctx) -> int:
        total = 0
        for card in ctx.master_deck:
            cid = str(card.get("id") or card.get("name") or "").upper()
            if cid.startswith("STRIKE") or cid.startswith("DEFEND"):
                total += 1
        return total

    def _shop_buy_score(self, ctx, action, floor, curse_count, basics) -> float:
        params = action.get("params") if isinstance(action.get("params"), dict) else {}
        entry = str(params.get("entryType") or _shop_tag(action) or "other")
        cost = _finite(params.get("cost"), 999.0)
        if cost > ctx.gold:
            return -50.0
        handle = str(action.get("handle") or "")
        if handle and (floor, handle) in self._shop_tried:
            return -40.0

        if entry == "card":
            card = card_for_action(ctx, action) or params
            score = self._card_reward_score(ctx, card) - cost * 0.045
            if score < 5.5:
                score -= 3.0
            return score
        if entry == "relic":
            score = 9.0 - cost * 0.035
            if ctx.gold - cost < 25:
                score -= 2.0
            return score
        if entry == "potion":
            if not ctx.open_potion_slots:
                return -5.0
            return 4.0 - cost * 0.03
        if entry == "card_removal":
            if curse_count > 0:
                base = 9.0
            elif basics > 3:
                base = 5.5
            else:
                base = 2.0
            return base - cost * 0.04
        return 1.0

    # ------------------------------------------------------------------
    # 休息点
    # ------------------------------------------------------------------
    def decide_rest(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            hp = _finite(ctx.hp_ratio, 0.7)
            ranked: list[tuple[dict, float]] = []
            for act in actions:
                if not isinstance(act, dict):
                    continue
                kind = act.get("kind")
                if kind != "rest_choose":
                    ranked.append((act, 0.0))
                    continue
                params = (
                    act.get("params") if isinstance(act.get("params"), dict) else {}
                )
                text = " ".join(
                    str(params.get(key) or "")
                    for key in ("id", "title", "description", "text", "name")
                ).lower()
                tag = _rest_tag(act).lower()
                blob = text + " " + tag
                if any(
                    k in blob for k in ("rest", "heal", "sleep", "休息", "回复", "治疗")
                ):
                    score = 9.0 if hp < 0.6 else 2.5
                elif any(k in blob for k in ("smith", "upgrade", "锻造", "升级")):
                    score = 8.0 if hp >= 0.6 else 5.0
                elif any(k in blob for k in ("lift", "dig", "toke", "举重", "挖掘")):
                    score = 6.0
                else:
                    score = 3.0
                ranked.append((act, score))

            if not ranked:
                return safe_fallback_decision(observation, "休息点无可用动作")

            ranked.sort(key=lambda pair: pair[1], reverse=True)
            chosen = ranked[0][0]
            summary = f"休息点：HP {ctx.hp}/{ctx.max_hp}（{hp:.0%}），按血量优先级抉择"
            return _ranked_decision(observation, chosen, summary, ranked)
        except Exception:
            return safe_fallback_decision(observation, "休息点决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 事件
    # ------------------------------------------------------------------
    def decide_event(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            floor = int(ctx.total_floor or 0)
            if self._event_floor != floor:
                self._event_floor = floor
                self._event_visits = 0
            self._event_visits += 1

            ranked: list[tuple[dict, float]] = []
            for act in actions:
                if not isinstance(act, dict):
                    continue
                kind = act.get("kind")
                if kind != "event_choose":
                    ranked.append((act, 1.0))
                    continue
                params = (
                    act.get("params") if isinstance(act.get("params"), dict) else {}
                )
                text = " ".join(
                    str(params.get(key) or "")
                    for key in ("id", "title", "description", "text", "name")
                )
                score = self._event_option_score(ctx, text)
                token = str(
                    act.get("handle") or params.get("index") or params.get("id") or ""
                )
                if token and (floor, token) in self._event_tried:
                    score -= 60.0
                if self._event_visits > 8 and (
                    "离开" in text or "leave" in text.lower()
                ):
                    score += 20.0
                ranked.append((act, score))

            if not ranked:
                return safe_fallback_decision(observation, "事件无可用选项")

            ranked.sort(key=lambda pair: pair[1], reverse=True)
            chosen = ranked[0][0]
            if chosen.get("kind") == "event_choose":
                params = (
                    chosen.get("params")
                    if isinstance(chosen.get("params"), dict)
                    else {}
                )
                token = str(
                    chosen.get("handle")
                    or params.get("index")
                    or params.get("id")
                    or ""
                )
                if token:
                    self._event_tried.add((floor, token))
            return _ranked_decision(
                observation, chosen, "事件：选择风险收益最优的选项", ranked
            )
        except Exception:
            return safe_fallback_decision(observation, "事件决策异常，安全兜底")

    def _event_option_score(self, ctx, text: str) -> float:
        blob = str(text or "")
        score = 3.0
        try:
            eff = parse_effect_text(blob)
        except Exception:
            eff = None
        if eff is not None:
            score += _finite(eff.gold_gain, 0.0) * 0.12
            score += _finite(eff.heal, 0.0) * 0.5
            score += _finite(eff.max_hp_gain, 0.0) * 2.0
            score += _finite(eff.obtain_relic, 0.0) * 4.0
            score += _finite(eff.obtain_potion, 0.0) * 1.0
            score += _finite(eff.upgrade_card, 0.0) * 2.0
            score += _finite(eff.remove_card, 0.0) * 2.0
            score -= _finite(eff.hp_loss, 0.0) * (
                0.6 if _finite(ctx.hp_ratio, 0.7) > 0.5 else 2.0
            )
            score -= _finite(eff.max_hp_loss, 0.0) * 1.5
            score -= _finite(eff.curse_risk, 0.0) * 3.0
            score -= _finite(eff.gold_loss, 0.0) * 0.05
        low = blob.lower()
        if "诅咒" in blob or "curse" in low:
            score -= 6.0
        if "遗物" in blob or "relic" in low:
            score += 4.0
        if "离开" in blob or "leave" in low:
            score += 1.0
        return score

    # ------------------------------------------------------------------
    # 宝箱 / 幕间
    # ------------------------------------------------------------------
    def decide_treasure(self, observation: dict):
        try:
            actions = observation.get("legalActions") or []
            ranked: list[tuple[dict, float]] = []
            for act in actions:
                if not isinstance(act, dict):
                    continue
                if act.get("kind") == "treasure_open":
                    ranked.append((act, 10.0))
                else:
                    ranked.append((act, 0.0))
            if not ranked:
                return safe_fallback_decision(observation, "宝箱阶段无可用动作")
            ranked.sort(key=lambda pair: pair[1], reverse=True)
            return _ranked_decision(
                observation, ranked[0][0], "宝箱：开启获取遗物", ranked
            )
        except Exception:
            return safe_fallback_decision(observation, "宝箱决策异常，安全兜底")

    def decide_act(self, observation: dict):
        try:
            actions = observation.get("legalActions") or []
            ranked: list[tuple[dict, float]] = []
            for act in actions:
                if not isinstance(act, dict):
                    continue
                if act.get("kind") == "act_proceed":
                    ranked.append((act, 10.0))
                else:
                    ranked.append((act, 0.0))
            if not ranked:
                return safe_fallback_decision(observation, "幕间阶段无可用动作")
            ranked.sort(key=lambda pair: pair[1], reverse=True)
            return _ranked_decision(
                observation, ranked[0][0], "幕间：进入下一幕", ranked
            )
        except Exception:
            return safe_fallback_decision(observation, "幕间决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 通用兜底
    # ------------------------------------------------------------------
    def decide_other(self, observation: dict):
        try:
            actions = observation.get("legalActions") or []
            ranked: list[tuple[dict, float]] = []
            for act in actions:
                if not isinstance(act, dict):
                    continue
                kind = str(act.get("kind") or "")
                if kind in (
                    "act_proceed",
                    "treasure_open",
                    "map_go",
                    "reward_take",
                    "card_take",
                ):
                    score = 5.0
                elif kind in ("shop_leave", "reward_skip"):
                    score = 0.5
                else:
                    score = 1.0
                ranked.append((act, score))
            if not ranked:
                return safe_fallback_decision(observation, "通用阶段无可用动作")
            ranked.sort(key=lambda pair: pair[1], reverse=True)
            return _ranked_decision(
                observation, ranked[0][0], "通用阶段：选择推进动作", ranked
            )
        except Exception:
            return safe_fallback_decision(observation, "通用决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 选牌界面
    # ------------------------------------------------------------------
    def decide_selection(self, observation: dict, scope: dict):
        """选牌界面：返回候选 index，遵守 min/max 与取消规则。"""
        try:
            if not isinstance(scope, dict) or not scope:
                scope = observation.get("selectionScope") or {}
            if not isinstance(scope, dict):
                scope = {}

            candidates = scope.get("candidates") or []
            intent = self._selection_intent(scope)

            if not candidates:
                return self._selection_fallback(scope, "无候选，取消选择")

            scored: list[tuple[int, float]] = []
            for cand in candidates:
                if not isinstance(cand, dict):
                    continue
                idx = cand.get("index")
                if not isinstance(idx, int):
                    continue
                scored.append((idx, self._candidate_score(intent, cand)))

            if not scored:
                return self._selection_fallback(scope, "候选无效，取消选择")

            scored.sort(key=lambda pair: pair[1], reverse=True)
            indices = [idx for idx, _ in scored]

            max_n = int(_finite(scope.get("max"), 0))
            min_n = int(_finite(scope.get("min"), 1))
            allow_empty = bool(scope.get("allowEmpty"))
            cancelable = bool(scope.get("cancelable"))

            if max_n <= 0:
                return self._selection_fallback(scope, "本次选择无需选牌，跳过")

            if allow_empty and cancelable and min_n <= 0:
                return self._selection_fallback(scope, "跳过本次选择")

            prefer_min = intent not in ("upgrade", "duplicate")
            summary = f"选牌界面（{intent}）：按卡牌价值排序取最优"
            return make_selection_decision(
                scope, indices, prefer_min=prefer_min, summary=summary
            )
        except Exception:
            try:
                scope2 = observation.get("selectionScope") or {}
                if isinstance(scope2, dict):
                    return make_selection_decision(
                        scope2, [], prefer_cancel=True, summary="选择异常，安全兜底"
                    )
            except Exception:
                pass
            return safe_fallback_decision(observation, "选择界面异常，安全兜底")

    def _selection_fallback(self, scope: dict, summary: str):
        """取消/空选择兜底，优先使用 make_selection_decision。"""
        try:
            if isinstance(scope, dict) and scope:
                return make_selection_decision(
                    scope, [], prefer_cancel=True, summary=summary
                )
        except Exception:
            pass
        return safe_fallback_decision({"legalActions": []}, summary)

    def _selection_intent(self, scope) -> str:
        prompt = str(scope.get("prompt") or "") if isinstance(scope, dict) else ""
        tag = ""
        try:
            tag = str(classify_selection_intent(scope) or "")
        except Exception:
            tag = ""
        blob = prompt + " " + tag
        low = blob.lower()
        if "弃置" in blob or "丢弃" in blob or "discard" in low:
            return "discard"
        if "消耗" in blob or "exhaust" in low:
            return "exhaust"
        if "升级" in blob or "upgrade" in low:
            return "upgrade"
        if "移除" in blob or "删除" in blob or "remove" in low:
            return "remove"
        if "复制" in blob or "duplicate" in low:
            return "duplicate"
        if "变形" in blob or "transform" in low:
            return "transform"
        return "generic"

    def _candidate_score(self, intent: str, candidate) -> float:
        is_bad = False
        try:
            features = parse_card_features(candidate)
            is_bad = bool(features.is_curse_or_status)
        except Exception:
            features = None
        value = self._card_static_value(candidate)
        if intent in ("discard", "exhaust", "transform", "remove"):
            if is_bad:
                return 100.0
            return 30.0 - value
        if intent in ("upgrade", "duplicate"):
            return value
        return value


ALGORITHMS = {
    _ALGORITHM_ID: (
        lambda params: DefectA0Bot(),
        {
            "display_name": "故障A0 · GLM-5.3",
            "family": "Defect-A0",
            "color": "#34d399",
            "version": "1.0.0",
            "description": (
                "故障机器人 A0：以集中为核心成长轴，闪电主攻、冰霜主防，"
                "按承伤预估分配能量，稳健走图并精简卡组。"
            ),
        },
    ),
}
