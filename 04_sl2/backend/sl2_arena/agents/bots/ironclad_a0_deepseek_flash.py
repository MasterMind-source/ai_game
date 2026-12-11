from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    AgentDecision,
    GameContext,
    extract_context,
    CardFeatures,
    parse_card_features,
    parse_effect_text,
    enemy_incoming_damage,
    total_incoming_damage,
    effective_hp,
    target_enemy_for_action,
    classify_shop_action,
    classify_reward_action,
    classify_rest_action,
    classify_card_alternative,
    classify_selection_intent,
    make_selection_decision,
    MapGraph,
    choose_action,
    safe_fallback_decision,
)


class IroncladA0Bot(BaseArenaBot):
    """铁甲战士 A0 启发式牌手。

    角色：IRONCLAD；升格：0。
    起始遗物：Burning Blood，战后回复作为预期续航，但不为贪刀承担可避免的致命伤害。
    战斗经济：优先合法致命线；按未格挡伤害价值格挡；伤害/格挡/抽牌/能量/力量与易伤弱化按费用效率评分。
    成长计划：力量与多段/高伤攻击、易伤、弱化、抽牌与能量优先；避免无计划堆牌。
    路线偏好：结合生命、金币、牌组强度与药水资源，用 MapGraph 评估可达路径，平衡精英、营火、商店和事件。
    治疗/删牌：生命低优先营火休息；健康且有关键升级目标时锻牌；商店优先删弱基础牌与高质量遗物。
    消耗品：普通战斗克制使用，精英/首领或致命/濒死风险时使用。
    选牌界面：按提示意图选择高价值牌用于升级/获得/复制/返回/保留，选择低价值牌用于弃置/消耗/移除/转化。
    """

    def __init__(self) -> None:
        super().__init__()
        self._run_seed = ""
        self._decision_count = 0

    def on_run_start(self, seed: str) -> None:
        self._run_seed = seed or ""
        self._decision_count = 0

    # ------------------------------------------------------------------
    # 基础工具
    # ------------------------------------------------------------------
    @staticmethod
    def _int(value: Any, default: int = 0) -> int:
        try:
            if value is None:
                return default
            return int(value)
        except Exception:
            return default

    @staticmethod
    def _params(action: Dict[str, Any]) -> Dict[str, Any]:
        p = action.get("params") if isinstance(action, dict) else None
        return p if isinstance(p, dict) else {}

    def _legal_actions(self, observation: Dict[str, Any]) -> List[Dict[str, Any]]:
        raw = observation.get("legalActions") or []
        if not isinstance(raw, list):
            return []
        out: List[Dict[str, Any]] = []
        for a in raw:
            if isinstance(a, dict) and isinstance(a.get("actionId"), int):
                out.append(a)
        return out

    def _ctx(self, observation: Dict[str, Any]) -> Optional[GameContext]:
        try:
            return extract_context(observation)
        except Exception:
            return None

    def _finite_score(self, value: Any) -> float:
        try:
            v = float(value)
            if v != v or v in (float("inf"), float("-inf")):
                return 0.0
            return v
        except Exception:
            return 0.0

    def _choose_best_action(
        self,
        observation: Dict[str, Any],
        scored_list: List[Tuple[Dict[str, Any], float]],
        summary: str,
        thinking: str = "",
    ) -> AgentDecision:
        if not scored_list:
            return safe_fallback_decision(observation, "无合法动作，安全兜底")

        clean: List[Tuple[Dict[str, Any], float]] = []
        for action, score in scored_list:
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if not isinstance(aid, int):
                continue
            clean.append((action, self._finite_score(score)))

        if not clean:
            return safe_fallback_decision(observation, "动作列表无效，安全兜底")

        clean.sort(key=lambda item: (-item[1], item[0].get("actionId")))
        best_action, best_score = clean[0]

        top = []
        for action, score in clean[:3]:
            top.append(
                {
                    "action_id": int(action.get("actionId")),
                    "score": round(float(score), 4),
                }
            )

        return choose_action(
            best_action,
            summary=summary,
            thinking=thinking,
            scored=top,
        )

    # ------------------------------------------------------------------
    # 卡牌解析
    # ------------------------------------------------------------------
    def _card_from_params(self, params: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(params, dict):
            return None

        for key in ("card", "cardData", "item", "choice"):
            v = params.get(key)
            if isinstance(v, dict) and (
                v.get("name")
                or v.get("renderedDesc")
                or v.get("id")
                or v.get("cardType")
                or v.get("type")
            ):
                return v

        if (
            params.get("name")
            or params.get("renderedDesc")
            or params.get("cardType")
            or params.get("type")
            or params.get("id")
        ):
            return params

        return None

    def _card_from_action(
        self, ctx: GameContext, action: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        p = self._params(action)
        direct = self._card_from_params(p)
        if direct is not None:
            return direct

        for key in ("cardInstanceId", "instanceId", "cardId", "id", "modelId"):
            cid = p.get(key)
            if cid is None:
                continue
            try:
                if getattr(ctx, "hand_by_id", None) and cid in ctx.hand_by_id:
                    return ctx.hand_by_id[cid]
            except Exception:
                pass
            try:
                for c in getattr(ctx, "hand", []) or []:
                    if not isinstance(c, dict):
                        continue
                    if (
                        c.get("cardInstanceId") == cid
                        or c.get("instanceId") == cid
                        or c.get("id") == cid
                        or c.get("modelId") == cid
                    ):
                        return c
            except Exception:
                pass

        for key in ("index", "cardIndex", "handIndex", "position"):
            idx = p.get(key)
            if isinstance(idx, int):
                try:
                    if 0 <= idx < len(ctx.hand):
                        return ctx.hand[idx]
                except Exception:
                    pass
            elif isinstance(idx, str) and idx.isdigit():
                i = int(idx)
                try:
                    if 0 <= i < len(ctx.hand):
                        return ctx.hand[i]
                except Exception:
                    pass

        name = p.get("name") or p.get("cardName")
        if name:
            try:
                for c in getattr(ctx, "hand", []) or []:
                    if isinstance(c, dict) and c.get("name") == name:
                        return c
            except Exception:
                pass

        return None

    def _card_features(self, card: Any) -> Optional[CardFeatures]:
        if card is None:
            return None
        try:
            return parse_card_features(card)
        except Exception:
            try:
                name = card.get("name") if isinstance(card, dict) else str(card)
                return parse_card_features(name or "")
            except Exception:
                return None

    def _card_value(
        self, card: Any, ctx: Optional[GameContext], context: str = "general"
    ) -> float:
        if isinstance(card, str):
            try:
                features = parse_card_features(card)
            except Exception:
                return 0.0
        elif isinstance(card, dict):
            features = self._card_features(card)
        else:
            return 0.0

        if features is None:
            return 0.0

        if getattr(features, "is_curse_or_status", False) or getattr(
            features, "unplayable", False
        ):
            return -60.0

        dmg = float(getattr(features, "total_damage", 0) or 0)
        if dmg <= 0:
            dmg = float(getattr(features, "damage", 0) or 0) * max(
                1, int(getattr(features, "hits", 1) or 1)
            )
        block = float(getattr(features, "block", 0) or 0)

        score = dmg * 1.25 + block * 0.95
        score += float(getattr(features, "draw", 0) or 0) * 3.5
        score += float(getattr(features, "energy_gain", 0) or 0) * 7.0
        score += float(getattr(features, "star_gain", 0) or 0) * 1.8
        score += float(getattr(features, "heal", 0) or 0) * 0.9
        score += float(getattr(features, "gain_strength", 0) or 0) * 8.0
        score += float(getattr(features, "gain_dexterity", 0) or 0) * 4.5
        score += float(getattr(features, "gain_focus", 0) or 0) * 4.5
        score += float(getattr(features, "apply_vulnerable", 0) or 0) * 3.5
        score += float(getattr(features, "apply_weak", 0) or 0) * 3.5
        score += float(getattr(features, "apply_poison", 0) or 0) * 3.5

        if getattr(features, "is_aoe", False):
            score += 4.0

        cost = int(getattr(features, "energy_cost", 0) or 0)
        if cost > 0:
            score -= cost * 1.2
        else:
            score += 1.0

        if getattr(features, "is_x_cost", False):
            score += 2.5
        if getattr(features, "exhausts", False):
            score -= 1.5
        if getattr(features, "ethereal", False):
            score -= 1.0

        rarity = str(getattr(features, "rarity", "") or "").lower()
        if "rare" in rarity:
            score += 5.0
        elif "uncommon" in rarity:
            score += 2.5

        if getattr(features, "upgraded", False):
            score += 2.0

        if ctx is not None:
            deck_size = len(getattr(ctx, "master_deck", []) or [])
            if deck_size < 12:
                score += dmg * 0.25 + block * 0.25
            elif deck_size > 22:
                score -= 2.0

            if isinstance(card, dict):
                name = card.get("name") or card.get("id")
                if name:
                    try:
                        count = sum(
                            1
                            for c in ctx.master_deck
                            if isinstance(c, dict)
                            and (c.get("name") or c.get("id")) == name
                        )
                        if count >= 2:
                            score -= 4.0
                    except Exception:
                        pass

        return score

    def _card_reward_score(self, card: Any, ctx: Optional[GameContext]) -> float:
        if not isinstance(card, dict):
            return -5.0

        features = self._card_features(card)
        if features is None:
            return 0.0
        if getattr(features, "is_curse_or_status", False) or getattr(
            features, "unplayable", False
        ):
            return -100.0

        score = self._card_value(card, ctx, "reward")

        attack_count = 0
        block_count = 0
        power_count = 0
        if ctx is not None:
            for c in getattr(ctx, "master_deck", []) or []:
                if not isinstance(c, dict):
                    continue
                cf = self._card_features(c)
                if cf is None:
                    continue
                if (
                    float(getattr(cf, "total_damage", 0) or 0) > 0
                    or float(getattr(cf, "damage", 0) or 0) > 0
                ):
                    attack_count += 1
                if float(getattr(cf, "block", 0) or 0) > 0:
                    block_count += 1
                if "power" in str(getattr(cf, "card_type", "") or "").lower():
                    power_count += 1

        if attack_count < 4 and (
            float(getattr(features, "total_damage", 0) or 0) > 0
            or float(getattr(features, "damage", 0) or 0) > 0
        ):
            score += 5.0
        if block_count < 3 and float(getattr(features, "block", 0) or 0) > 0:
            score += 5.0
        if (
            power_count == 0
            and "power" in str(getattr(features, "card_type", "") or "").lower()
        ):
            score += 3.0

        if ctx is not None:
            deck_size = len(getattr(ctx, "master_deck", []) or [])
            if deck_size < 10:
                score += 3.0
            elif deck_size > 22:
                score -= 3.0

        return score

    # ------------------------------------------------------------------
    # 动作辅助
    # ------------------------------------------------------------------
    def _action_cost(self, action: Dict[str, Any]) -> int:
        p = self._params(action)
        candidates: List[Any] = [
            p.get("cost"),
            p.get("price"),
            p.get("goldCost"),
            p.get("gold"),
        ]
        item = p.get("item")
        if isinstance(item, dict):
            candidates.extend([item.get("cost"), item.get("price")])
        for v in candidates:
            if isinstance(v, (int, float)):
                return max(0, int(v))
            if isinstance(v, str) and v.isdigit():
                return max(0, int(v))
        return 0

    def _action_coord(self, action: Dict[str, Any]) -> Optional[Tuple[int, int]]:
        p = self._params(action)
        containers: List[Dict[str, Any]] = [p]
        for key in ("node", "coord", "position"):
            v = p.get(key)
            if isinstance(v, dict):
                containers.append(v)

        for container in containers:
            col = container.get("col", container.get("x"))
            row = container.get("row", container.get("y"))
            if col is not None and row is not None:
                try:
                    return int(col), int(row)
                except Exception:
                    continue
        return None

    def _node_type_from_observation(
        self, observation: Dict[str, Any], col: int, row: int
    ) -> str:
        try:
            map_data = observation.get("map") or {}
            nodes = map_data.get("nodes") or []
            if isinstance(nodes, dict):
                nodes = list(nodes.values())
            for n in nodes:
                if not isinstance(n, dict):
                    continue
                c = n.get("col", n.get("x"))
                r = n.get("row", n.get("y"))
                if c is None or r is None:
                    coord = n.get("coord") or n.get("position")
                    if isinstance(coord, dict):
                        c = coord.get("col", coord.get("x"))
                        r = coord.get("row", coord.get("y"))
                if self._int(c, -1) == col and self._int(r, -1) == row:
                    return str(n.get("type") or n.get("nodeType") or "")
        except Exception:
            pass
        return ""

    def _map_weights(self, ctx: Optional[GameContext]) -> Dict[str, float]:
        hp = float(getattr(ctx, "hp_ratio", 0.5) if ctx is not None else 0.5)
        gold = self._int(getattr(ctx, "gold", 0) if ctx is not None else 0)
        deck = len(getattr(ctx, "master_deck", []) or []) if ctx is not None else 10

        elite = 1.5
        if hp > 0.7 and deck >= 12:
            elite = 3.2
        elif hp < 0.5:
            elite = -3.5

        rest = 3.0 if hp < 0.6 else 1.2
        shop = 2.0 if gold >= 100 and deck >= 12 else 0.5
        monster = 0.8 if hp > 0.35 else -1.0

        return {
            "Monster": monster,
            "monster": monster,
            "Elite": elite,
            "elite": elite,
            "Rest": rest,
            "rest": rest,
            "Campfire": rest,
            "campfire": rest,
            "Shop": shop,
            "shop": shop,
            "Merchant": shop,
            "merchant": shop,
            "Event": 1.0,
            "event": 1.0,
            "Unknown": 0.8,
            "unknown": 0.8,
            "Treasure": 1.5,
            "treasure": 1.5,
            "Chest": 1.5,
            "chest": 1.5,
            "Boss": 0.0,
            "boss": 0.0,
        }

    # ------------------------------------------------------------------
    # 战斗评分
    # ------------------------------------------------------------------
    def _score_combat_card(self, ctx: GameContext, action: Dict[str, Any]) -> float:
        card = self._card_from_action(ctx, action)
        features = self._card_features(card)
        if features is None:
            return 0.0
        if getattr(features, "is_curse_or_status", False) or getattr(
            features, "unplayable", False
        ):
            return -100.0

        p = self._params(action)
        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None
        if target is None:
            tid = p.get("targetId") or p.get("target")
            if tid and getattr(ctx, "enemies_by_id", None):
                try:
                    target = ctx.enemies_by_id.get(tid)
                except Exception:
                    target = None

        try:
            incoming = int(total_incoming_damage(ctx.living_enemies) or 0)
        except Exception:
            incoming = 0

        block_now = int(getattr(ctx, "block", 0) or 0)
        unblocked = max(0, incoming - block_now)
        hp = int(getattr(ctx, "hp", 0) or 0)
        max_hp = max(1, int(getattr(ctx, "max_hp", 1) or 1))
        hp_ratio = hp / max_hp
        turn = int(getattr(ctx, "turn", 0) or 0)

        score = 0.0

        dmg = float(getattr(features, "total_damage", 0) or 0)
        if dmg <= 0:
            dmg = float(getattr(features, "damage", 0) or 0) * max(
                1, int(getattr(features, "hits", 1) or 1)
            )

        if target is not None and dmg > 0:
            try:
                if features.can_kill(target):
                    score += 600.0 + max(0, int(effective_hp(target) or 0)) * 2.0
            except Exception:
                pass

        if getattr(features, "is_aoe", False) and dmg > 0:
            living = getattr(ctx, "living_enemies", []) or []
            score += dmg * max(0, len(living) - 1) * 0.9
            try:
                if living and all(features.can_kill(e) for e in living):
                    score += 900.0
            except Exception:
                pass

        if dmg > 0:
            score += dmg * 1.7
            if target is not None:
                try:
                    enemy_hp = int(target.get("hp", target.get("currentHp", 0)) or 0)
                except Exception:
                    enemy_hp = 0
                if enemy_hp > 0 and dmg >= enemy_hp:
                    score += 25.0
                try:
                    inc_t = int(enemy_incoming_damage(target) or 0)
                except Exception:
                    inc_t = 0
                score += inc_t * 0.9
                try:
                    if features.can_kill(target):
                        score += 80.0
                except Exception:
                    pass

        block = float(getattr(features, "block", 0) or 0)
        if block > 0:
            if unblocked > 0:
                useful = min(block, unblocked)
                score += useful * 1.6
                if unblocked >= hp:
                    score += useful * 2.2
            else:
                score += block * 0.35

        heal = float(getattr(features, "heal", 0) or 0)
        if heal > 0:
            score += heal * (2.2 if hp_ratio < 0.55 else 0.8)

        score += float(getattr(features, "draw", 0) or 0) * 3.0
        score += float(getattr(features, "energy_gain", 0) or 0) * 6.0
        score += float(getattr(features, "star_gain", 0) or 0) * 1.5

        vuln = float(getattr(features, "apply_vulnerable", 0) or 0)
        weak = float(getattr(features, "apply_weak", 0) or 0)
        poison = float(getattr(features, "apply_poison", 0) or 0)
        if vuln:
            score += vuln * (
                4.0
                if dmg > 0
                or (target is not None and int(target.get("hp", 0) or 0) > 25)
                else 2.0
            )
        if weak:
            score += weak * (4.0 if incoming > 0 else 1.5)
        if poison:
            score += poison * 3.0

        strength = float(getattr(features, "gain_strength", 0) or 0)
        if strength:
            score += strength * (10.0 if turn <= 3 else 7.0)
        dexterity = float(getattr(features, "gain_dexterity", 0) or 0)
        if dexterity:
            score += dexterity * 5.0
        focus = float(getattr(features, "gain_focus", 0) or 0)
        if focus:
            score += focus * 5.0

        cost = int(getattr(features, "energy_cost", 0) or 0)
        if cost > 0:
            score -= cost * 1.0
            if dmg > 0:
                score += min(0.9, dmg / (cost * 12.0))

        if getattr(features, "is_x_cost", False):
            score += 4.0
        if getattr(features, "exhausts", False):
            score -= 1.0
        if getattr(features, "ethereal", False):
            score -= 0.5

        ctype = str(getattr(features, "card_type", "") or "").lower()
        if "power" in ctype:
            score += 5.0 if turn <= 3 else 2.0
        if getattr(features, "upgraded", False):
            score += 1.0

        return score

    def _score_combat_potion(self, ctx: GameContext, action: Dict[str, Any]) -> float:
        p = self._params(action)
        desc = " ".join(
            str(p.get(k) or "") for k in ("renderedDesc", "description", "text", "name")
        )
        try:
            eff = parse_effect_text(desc)
        except Exception:
            eff = None

        hp = int(getattr(ctx, "hp", 0) or 0)
        max_hp = max(1, int(getattr(ctx, "max_hp", 1) or 1))
        hp_ratio = hp / max_hp

        try:
            incoming = int(total_incoming_damage(ctx.living_enemies) or 0)
        except Exception:
            incoming = 0

        unblocked = max(0, incoming - int(getattr(ctx, "block", 0) or 0))
        room = str(getattr(ctx, "room_type", "") or "").lower()

        score = -5.0
        if "elite" not in room and "boss" not in room:
            score -= 25.0

        if unblocked >= hp:
            score += 80.0
        if hp_ratio < 0.35:
            score += 25.0

        if eff is not None:
            dmg = float(getattr(eff, "damage", 0) or 0)
            block = float(getattr(eff, "block", 0) or 0)
            heal = float(getattr(eff, "heal", 0) or 0)
            score += dmg * 1.2 + block * 1.0 + heal * (2.0 if hp_ratio < 0.55 else 0.8)
            if getattr(eff, "aoe", False):
                score += 8.0
            score += float(getattr(eff, "energy_gain", 0) or 0) * 5.0
            score += float(getattr(eff, "draw", 0) or 0) * 2.5
            score += float(getattr(eff, "obtain_relic", 0) or 0) * 4.0

        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None
        if target is not None and eff is not None:
            dmg = float(getattr(eff, "damage", 0) or 0)
            if dmg > 0:
                try:
                    if dmg >= int(target.get("hp", 0) or 0) + int(
                        target.get("block", 0) or 0
                    ):
                        score += 60.0
                except Exception:
                    pass

        return score

    @staticmethod
    def _score_end_turn(ctx: GameContext) -> float:
        return 0.5

    # ------------------------------------------------------------------
    # 选择界面
    # ------------------------------------------------------------------
    def _candidate_value(
        self,
        candidate: Dict[str, Any],
        ctx: Optional[GameContext],
        scope: Dict[str, Any],
    ) -> float:
        cards: List[Dict[str, Any]] = []
        for key in ("cards", "bundle", "items", "cardChoices"):
            v = candidate.get(key)
            if isinstance(v, list):
                cards = [x for x in v if isinstance(x, dict)]
                break

        if not cards:
            card = self._card_from_params(candidate)
            if card is not None:
                cards = [card]

        if cards:
            values = [self._card_value(c, ctx, "selection") for c in cards]
            return sum(values) + max(0, len(values) - 1) * 1.0

        if (
            candidate.get("name")
            or candidate.get("renderedDesc")
            or candidate.get("cardType")
        ):
            return self._card_value(candidate, ctx, "selection")

        text = " ".join(
            str(candidate.get(k) or "")
            for k in ("title", "description", "renderedDesc", "text", "prompt")
        )
        try:
            eff = parse_effect_text(text)
        except Exception:
            eff = None

        score = 0.0
        if eff is not None:
            score += float(getattr(eff, "damage", 0) or 0) * 1.0
            score += float(getattr(eff, "block", 0) or 0) * 0.8
            score += float(getattr(eff, "heal", 0) or 0) * 1.5
            score += float(getattr(eff, "max_hp_gain", 0) or 0) * 6.0
            score -= float(getattr(eff, "max_hp_loss", 0) or 0) * 5.0
            score -= float(getattr(eff, "hp_loss", 0) or 0) * 3.0
            score += float(getattr(eff, "gold_gain", 0) or 0) * 0.2
            score -= float(getattr(eff, "gold_loss", 0) or 0) * 0.3
            score += float(getattr(eff, "draw", 0) or 0) * 2.0
            score += float(getattr(eff, "energy_gain", 0) or 0) * 3.0
            score += float(getattr(eff, "upgrade_card", 0) or 0) * 5.0
            score += float(getattr(eff, "remove_card", 0) or 0) * 6.0
            score += float(getattr(eff, "transform_card", 0) or 0) * 3.0
            score -= float(getattr(eff, "curse_risk", 0) or 0) * 6.0
            score += float(getattr(eff, "obtain_relic", 0) or 0) * 10.0
            score += float(getattr(eff, "obtain_potion", 0) or 0) * 3.0
            score += float(getattr(eff, "obtain_card", 0) or 0) * 3.0

        return score

    def decide_selection(
        self, observation: Dict[str, Any], scope: Dict[str, Any]
    ) -> AgentDecision:
        try:
            if not isinstance(scope, dict):
                scope = observation.get("selectionScope") or {}
            if not isinstance(scope, dict):
                return safe_fallback_decision(observation, "缺少选择范围")

            ctx = self._ctx(observation)

            candidates = scope.get("candidates") or scope.get("options") or []
            if not isinstance(candidates, list) or not candidates:
                return safe_fallback_decision(observation, "无可选候选")

            intent = ""
            try:
                intent = str(classify_selection_intent(scope) or "").lower()
            except Exception:
                intent = ""

            prompt = str(scope.get("prompt") or scope.get("description") or "").lower()
            screen = str(scope.get("screen") or "").lower()
            text = (intent + " " + prompt + " " + screen).lower()

            low_words = (
                "discard",
                "exhaust",
                "remove",
                "transform",
                "lose",
                "destroy",
                "forget",
                "purge",
                "abandon",
                "sacrifice",
                "弃",
                "消耗",
                "移除",
                "失去",
                "变化",
                "摧毁",
                "删除",
            )
            low_value = any(w in text for w in low_words)

            high_phrases = (
                "upgrade a card",
                "choose a card to upgrade",
                "select a card to upgrade",
                "add a card",
                "choose a card to add",
                "select a card to add",
                "copy a card",
                "duplicate a card",
                "return a card",
                "put a card",
                "put into your hand",
                "retain a card",
                "choose a card to retain",
                "choose a card to keep",
                "升级一张牌",
                "选择一张牌升级",
                "添加一张牌",
                "复制一张牌",
                "返回一张牌",
                "保留一张牌",
            )
            if any(w in text for w in high_phrases):
                low_value = False
            if "bundle" in screen:
                low_value = False

            min_n = self._int(scope.get("min"), 1)
            max_n = self._int(scope.get("max"), 1)
            if max_n < min_n:
                max_n = min_n
            if max_n <= 0:
                try:
                    return make_selection_decision(
                        scope,
                        [],
                        prefer_cancel=True,
                        summary="选择：无需选择",
                        thinking="范围允许空选",
                    )
                except Exception:
                    return safe_fallback_decision(observation, "无需选择")

            ranked: List[Tuple[int, float, int]] = []
            for pos, cand in enumerate(candidates):
                if not isinstance(cand, dict):
                    continue
                idx = cand.get("index")
                if not isinstance(idx, int):
                    try:
                        idx = int(idx)
                    except Exception:
                        continue
                value = self._candidate_value(cand, ctx, scope)
                ranked.append((idx, value, pos))

            if not ranked:
                return safe_fallback_decision(observation, "候选索引无效")

            if low_value:
                ranked.sort(key=lambda item: (item[1], item[2]))
            else:
                ranked.sort(key=lambda item: (-item[1], item[2]))

            ranked_indices = [item[0] for item in ranked]

            prefer_cancel = False
            prefer_min = False

            allow_empty = bool(scope.get("allowEmpty"))
            cancelable = bool(scope.get("cancelable"))

            if min_n == 0 and allow_empty and cancelable:
                if low_value:
                    if ranked and ranked[0][1] > 15.0:
                        prefer_cancel = True
                else:
                    if not ranked or ranked[0][1] < 1.0:
                        prefer_cancel = True

            if low_value and max_n > min_n:
                prefer_min = True

            summary = (
                "选择：优先低价值牌用于弃置/消耗/移除/转化"
                if low_value
                else "选择：优先高价值牌用于升级/获得/复制/返回/保留"
            )
            return make_selection_decision(
                scope,
                ranked_indices,
                prefer_cancel=prefer_cancel,
                prefer_min=prefer_min,
                summary=summary,
                thinking="按提示意图与候选牌面价值排序",
            )
        except Exception:
            return safe_fallback_decision(observation, "选择界面安全兜底")

    # ------------------------------------------------------------------
    # 阶段钩子
    # ------------------------------------------------------------------
    def decide_combat(self, observation: Dict[str, Any]) -> AgentDecision:
        try:
            ctx = self._ctx(observation)
            if ctx is None:
                return safe_fallback_decision(observation, "战斗上下文解析失败")

            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "战斗无合法动作")

            scored: List[Tuple[Dict[str, Any], float]] = []
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind == "play_card":
                    scored.append((action, self._score_combat_card(ctx, action)))
                elif kind == "use_potion":
                    scored.append((action, self._score_combat_potion(ctx, action)))
                elif kind == "end_turn":
                    scored.append((action, self._score_end_turn(ctx)))
                elif kind == "drop_potion":
                    scored.append((action, -50.0))
                else:
                    scored.append((action, -20.0))

            return self._choose_best_action(
                observation,
                scored,
                "战斗：按致命线、伤害/格挡性价比、易伤弱化与费用效率选择",
            )
        except Exception:
            return safe_fallback_decision(observation, "战斗安全兜底")

    def decide_card_reward(self, observation: Dict[str, Any]) -> AgentDecision:
        try:
            ctx = self._ctx(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "卡牌奖励无合法动作")

            scored: List[Tuple[Dict[str, Any], float]] = []
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind == "card_take":
                    p = self._params(action)
                    card = self._card_from_params(p) or self._card_from_params(action)
                    scored.append((action, self._card_reward_score(card, ctx)))
                elif kind == "card_alternative":
                    alt = ""
                    try:
                        alt = str(classify_card_alternative(action) or "").lower()
                    except Exception:
                        alt = ""
                    p = self._params(action)
                    alt_type = str(
                        p.get("type") or p.get("alternativeType") or ""
                    ).lower()
                    if (
                        "skip" in alt
                        or "cancel" in alt
                        or "skip" in alt_type
                        or "cancel" in alt_type
                    ):
                        scored.append((action, 0.0))
                    else:
                        scored.append((action, -1.0))
                else:
                    scored.append((action, -5.0))

            best = max((s for _, s in scored), default=-999.0)
            if best < 2.0:
                alternatives = [
                    (a, s)
                    for a, s in scored
                    if str(a.get("kind") or "") == "card_alternative"
                ]
                if alternatives:
                    return self._choose_best_action(
                        observation,
                        alternatives,
                        "卡牌奖励：牌组当前不需要更多低价值牌，选择跳过",
                    )

            return self._choose_best_action(
                observation,
                scored,
                "卡牌奖励：按牌组计划、费用效率与当前短板选择单卡",
            )
        except Exception:
            return safe_fallback_decision(observation, "卡牌奖励安全兜底")

    def decide_reward(self, observation: Dict[str, Any]) -> AgentDecision:
        try:
            ctx = self._ctx(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "奖励阶段无合法动作")

            scored: List[Tuple[Dict[str, Any], float]] = []
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind == "reward_take":
                    rtype = ""
                    try:
                        rtype = str(classify_reward_action(action) or "").lower()
                    except Exception:
                        rtype = ""
                    p = self._params(action)
                    if not rtype:
                        rtype = str(
                            p.get("rewardType")
                            or p.get("type")
                            or p.get("entryType")
                            or ""
                        ).lower()

                    if "gold" in rtype:
                        score = 50.0
                    elif "relic" in rtype:
                        score = 60.0
                    elif "potion" in rtype:
                        score = (
                            20.0
                            if (
                                ctx is not None
                                and getattr(ctx, "open_potion_slots", 0) > 0
                            )
                            else -5.0
                        )
                    elif "card" in rtype:
                        deck_size = (
                            len(getattr(ctx, "master_deck", []) or [])
                            if ctx is not None
                            else 10
                        )
                        score = 15.0 if deck_size < 20 else 5.0
                    else:
                        score = 8.0
                    scored.append((action, score))
                elif kind == "reward_skip":
                    scored.append((action, 1.0))
                else:
                    scored.append((action, -10.0))

            return self._choose_best_action(
                observation,
                scored,
                "奖励：优先遗物与金币，药水按槽位，卡牌按牌组厚度",
            )
        except Exception:
            return safe_fallback_decision(observation, "奖励安全兜底")

    def decide_map(self, observation: Dict[str, Any]) -> AgentDecision:
        try:
            ctx = self._ctx(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "地图阶段无合法动作")

            weights = self._map_weights(ctx)
            map_graph = None
            try:
                map_graph = MapGraph.from_observation(observation)
            except Exception:
                map_graph = None

            scored: List[Tuple[Dict[str, Any], float]] = []
            for action in actions:
                if str(action.get("kind") or "") != "map_go":
                    scored.append((action, -20.0))
                    continue

                p = self._params(action)
                coord = self._action_coord(action)
                node_type = str(p.get("type") or p.get("nodeType") or "")

                if coord is None:
                    scored.append((action, 0.0))
                    continue

                col, row = coord
                if not node_type:
                    node_type = self._node_type_from_observation(observation, col, row)

                base = 0.0
                if map_graph is not None:
                    try:
                        base = float(
                            map_graph.best_path_score(col, row, weights) or 0.0
                        )
                    except Exception:
                        base = 0.0

                immediate = weights.get(node_type, weights.get(node_type.lower(), 0.0))
                score = base + immediate * 1.5

                low = node_type.lower()
                if (
                    "elite" in low
                    and ctx is not None
                    and getattr(ctx, "hp_ratio", 1.0) < 0.5
                ):
                    score -= 10.0
                if (
                    "rest" in low
                    and ctx is not None
                    and getattr(ctx, "hp_ratio", 1.0) < 0.55
                ):
                    score += 3.0

                scored.append((action, score))

            return self._choose_best_action(
                observation,
                scored,
                "地图：结合生命、金币与牌组强度评估可达路径，平衡精英、营火、商店",
            )
        except Exception:
            return safe_fallback_decision(observation, "地图安全兜底")

    def decide_shop(self, observation: Dict[str, Any]) -> AgentDecision:
        try:
            ctx = self._ctx(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "商店阶段无合法动作")

            removal_good = False
            if ctx is not None:
                weak_names = {"strike", "defend", "strike+", "defend+"}
                count = 0
                for c in getattr(ctx, "master_deck", []) or []:
                    if not isinstance(c, dict):
                        continue
                    name = str(c.get("name") or c.get("id") or "").lower()
                    if name in weak_names:
                        count += 1
                removal_good = count >= 2

            scored: List[Tuple[Dict[str, Any], float]] = []
            for action in actions:
                kind = str(action.get("kind") or "")
                if kind == "shop_buy":
                    p = self._params(action)
                    entry = ""
                    try:
                        entry = str(classify_shop_action(action) or "").lower()
                    except Exception:
                        entry = ""
                    if not entry:
                        entry = str(p.get("entryType") or p.get("type") or "").lower()

                    cost = self._action_cost(action)
                    gold = self._int(getattr(ctx, "gold", 0) if ctx is not None else 0)
                    if cost > gold:
                        scored.append((action, -100.0))
                        continue

                    score = 0.0
                    if "removal" in entry or "remove" in entry:
                        score = 25.0 if removal_good else 8.0
                    elif "relic" in entry:
                        score = 30.0
                    elif "card" in entry:
                        card = (
                            self._card_from_params(p)
                            or self._card_from_params(p.get("item"))
                            or p
                        )
                        score = self._card_value(card, ctx, "shop") * 0.8
                    elif "potion" in entry:
                        open_slots = self._int(
                            getattr(ctx, "open_potion_slots", 0)
                            if ctx is not None
                            else 0
                        )
                        score = 12.0 if open_slots > 0 else -5.0
                    else:
                        score = 2.0

                    score -= cost * 0.15
                    scored.append((action, score))
                elif kind == "shop_leave":
                    scored.append((action, 0.5))
                else:
                    scored.append((action, -20.0))

            best_buy = max(
                (s for a, s in scored if str(a.get("kind") or "") == "shop_buy"),
                default=-999.0,
            )
            if best_buy <= 0.5:
                leaves = [
                    (a, s)
                    for a, s in scored
                    if str(a.get("kind") or "") == "shop_leave"
                ]
                if leaves:
                    return self._choose_best_action(
                        observation,
                        leaves,
                        "商店：当前没有高性价比购买，保留金币离店",
                    )

            return self._choose_best_action(
                observation,
                scored,
                "商店：优先遗物/删牌，卡牌按质量与费用，药水按槽位",
            )
        except Exception:
            return safe_fallback_decision(observation, "商店安全兜底")

    def decide_rest(self, observation: Dict[str, Any]) -> AgentDecision:
        try:
            ctx = self._ctx(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "营火阶段无合法动作")

            has_upgradeable = False
            if ctx is not None:
                for c in getattr(ctx, "master_deck", []) or []:
                    if not isinstance(c, dict):
                        continue
                    if c.get("upgraded") is True:
                        continue
                    f = self._card_features(c)
                    if (
                        f is not None
                        and not getattr(f, "is_curse_or_status", False)
                        and not getattr(f, "unplayable", False)
                    ):
                        has_upgradeable = True
                        break

            scored: List[Tuple[Dict[str, Any], float]] = []
            for action in actions:
                if str(action.get("kind") or "") != "rest_choose":
                    scored.append((action, -10.0))
                    continue

                try:
                    choice = str(classify_rest_action(action) or "").lower()
                except Exception:
                    choice = ""
                if not choice:
                    p = self._params(action)
                    choice = str(
                        p.get("choice") or p.get("type") or p.get("restType") or ""
                    ).lower()

                hp_ratio = float(
                    getattr(ctx, "hp_ratio", 0.5) if ctx is not None else 0.5
                )

                if "smith" in choice or "upgrade" in choice:
                    score = 10.0 if (hp_ratio > 0.6 and has_upgradeable) else -5.0
                elif "rest" in choice or "heal" in choice:
                    score = (1.0 - hp_ratio) * 30.0 + 3.0
                    if hp_ratio < 0.45:
                        score += 15.0
                elif "lift" in choice or "girya" in choice:
                    score = 8.0
                elif "recall" in choice:
                    score = 6.0
                elif "dig" in choice or "toil" in choice:
                    score = 5.0
                else:
                    score = 2.0

                if hp_ratio < 0.5 and ("smith" in choice or "upgrade" in choice):
                    score -= 15.0

                scored.append((action, score))

            return self._choose_best_action(
                observation,
                scored,
                "营火：生命偏低优先休息，健康时优先升级关键牌",
            )
        except Exception:
            return safe_fallback_decision(observation, "营火安全兜底")

    def decide_event(self, observation: Dict[str, Any]) -> AgentDecision:
        try:
            ctx = self._ctx(observation)
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "事件阶段无合法动作")

            scored: List[Tuple[Dict[str, Any], float]] = []
            for action in actions:
                if str(action.get("kind") or "") != "event_choose":
                    scored.append((action, -10.0))
                    continue

                p = self._params(action)
                text = " ".join(
                    str(p.get(k) or "")
                    for k in ("title", "description", "renderedDesc", "text", "prompt")
                )

                eff = None
                try:
                    eff = parse_effect_text(text)
                except Exception:
                    eff = None

                score = 0.0
                if eff is not None:
                    score += float(getattr(eff, "max_hp_gain", 0) or 0) * 8.0
                    score -= float(getattr(eff, "max_hp_loss", 0) or 0) * 6.0
                    score += float(getattr(eff, "heal", 0) or 0) * 2.0
                    score -= float(getattr(eff, "hp_loss", 0) or 0) * 4.0
                    score += float(getattr(eff, "gold_gain", 0) or 0) * 0.2
                    score -= float(getattr(eff, "gold_loss", 0) or 0) * 0.3
                    score += float(getattr(eff, "draw", 0) or 0) * 2.0
                    score += float(getattr(eff, "energy_gain", 0) or 0) * 3.0
                    score += float(getattr(eff, "upgrade_card", 0) or 0) * 8.0
                    score += float(getattr(eff, "remove_card", 0) or 0) * 10.0
                    score += float(getattr(eff, "transform_card", 0) or 0) * 5.0
                    score -= float(getattr(eff, "curse_risk", 0) or 0) * 8.0
                    score += float(getattr(eff, "obtain_relic", 0) or 0) * 15.0
                    score += float(getattr(eff, "obtain_potion", 0) or 0) * 5.0
                    score += float(getattr(eff, "obtain_card", 0) or 0) * 5.0
                    score += float(getattr(eff, "aoe", 0) or 0) * 1.0

                low = text.lower()
                if any(w in low for w in ("curse", "咒", "诅咒")):
                    score -= 8.0
                if any(w in low for w in ("relic", "遗物")):
                    score += 6.0
                if any(w in low for w in ("remove", "删除", "移除")):
                    score += 6.0
                if any(w in low for w in ("upgrade", "升级")):
                    score += 5.0
                if any(w in low for w in ("max hp", "最大生命")):
                    score += 5.0
                if any(w in low for w in ("lose", "失去", "伤害")):
                    score -= 3.0
                if any(w in low for w in ("leave", "离开", "拒绝")):
                    score += 0.5

                hp_ratio = float(
                    getattr(ctx, "hp_ratio", 0.5) if ctx is not None else 0.5
                )
                if hp_ratio < 0.4 and any(
                    w in low for w in ("damage", "伤害", "hp", "生命")
                ):
                    score -= 10.0

                scored.append((action, score))

            return self._choose_best_action(
                observation,
                scored,
                "事件：按生命/金币/删牌/升级/遗物收益与风险选择",
            )
        except Exception:
            return safe_fallback_decision(observation, "事件安全兜底")

    def decide_treasure(self, observation: Dict[str, Any]) -> AgentDecision:
        try:
            actions = self._legal_actions(observation)
            for action in actions:
                if str(action.get("kind") or "") == "treasure_open":
                    return choose_action(
                        action,
                        summary="宝箱：开启获取奖励",
                        scored=[
                            {"action_id": int(action.get("actionId")), "score": 10.0}
                        ],
                    )
            return safe_fallback_decision(observation, "宝箱阶段无开启动作")
        except Exception:
            return safe_fallback_decision(observation, "宝箱安全兜底")

    def decide_act(self, observation: Dict[str, Any]) -> AgentDecision:
        try:
            actions = self._legal_actions(observation)
            for action in actions:
                if str(action.get("kind") or "") == "act_proceed":
                    return choose_action(
                        action,
                        summary="推进下一幕",
                        scored=[
                            {"action_id": int(action.get("actionId")), "score": 10.0}
                        ],
                    )
            return safe_fallback_decision(observation, "幕间无推进动作")
        except Exception:
            return safe_fallback_decision(observation, "幕间安全兜底")

    def decide_other(self, observation: Dict[str, Any]) -> AgentDecision:
        try:
            actions = self._legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "通用阶段无合法动作")

            priority = (
                "act_proceed",
                "treasure_open",
                "shop_leave",
                "end_turn",
                "reward_skip",
                "card_alternative",
                "map_go",
                "rest_choose",
                "event_choose",
                "shop_buy",
                "reward_take",
                "card_take",
                "play_card",
                "use_potion",
            )
            for kind in priority:
                for action in actions:
                    if str(action.get("kind") or "") == kind:
                        return choose_action(
                            action,
                            summary="通用阶段：按安全优先级选择合法动作",
                            scored=[
                                {"action_id": int(action.get("actionId")), "score": 1.0}
                            ],
                        )

            action = actions[0]
            return choose_action(
                action,
                summary="通用阶段：选择首个合法动作",
                scored=[{"action_id": int(action.get("actionId")), "score": 0.5}],
            )
        except Exception:
            return safe_fallback_decision(observation, "通用阶段安全兜底")


ALGORITHMS = {
    "ironclad_a0_deepseek_flash": (
        lambda params: IroncladA0Bot(),
        {
            "display_name": "铁甲A0 · DeepSeek-Flash",
            "family": "Ironclad-A0",
            "color": "#38bdf8",
            "version": "1.0.0",
            "description": "铁甲战士 A0 启发式牌手：重视致命线、格挡性价比、力量/易伤协同，兼顾路线与牌组纪律。",
        },
    ),
}
