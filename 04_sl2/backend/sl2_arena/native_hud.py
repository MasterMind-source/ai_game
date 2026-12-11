"""Live HUD presentation and confirmed ownership audit for one engine run."""

import json
import logging
import math
import re
import sys
import time
from collections import Counter, deque
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock

from .l10n import Localization
from .rpc.client import Protocol04Client, ProtocolError
from .trace import digest

logger = logging.getLogger(__name__)

ROOMS = {
    "Monster": "战斗",
    "Elite": "精英",
    "Boss": "首领",
    "SecondBoss": "第二首领",
    "RestSite": "休息处",
    "Treasure": "宝箱",
    "Shop": "商店",
    "Event": "事件",
    "Unknown": "未知房间",
    "Ancient": "远古者",
    "Map": "地图",
}
ACTION_NAMES = {
    "end_turn": "结束回合",
    "reward_skip": "跳过剩余奖励",
    "shop_leave": "离开商店",
    "treasure_open": "打开宝箱",
    "act_proceed": "进入下一幕",
}
CARD_TYPES = ("attack", "skill", "power", "status_curse")
WINDOW_KEYS = ("runId", "decisionSeq", "observationVersion", "ownershipEpoch")
PREVIEW_PARAMS = {
    "play_card": ("cardInstanceId", "targetHandle"),
    "use_potion": ("slot", "potionId", "targetHandle"),
    "drop_potion": ("slot", "potionId"),
    "end_turn": ("turn",),
    "reward_take": ("index", "type", "relic"),
    "reward_skip": (),
    "card_take": ("index", "cardInstanceId"),
    "card_alternative": ("index", "id"),
    "shop_buy": ("index", "id"),
    "shop_leave": (),
    "event_choose": ("index", "id", "proceed"),
    "rest_choose": ("index", "id"),
    "treasure_open": (),
}
THINKING_SOURCES = ("llm", "spirenet")
MAX_PREVIEW_INDICES = 16


@lru_cache(maxsize=1)
def _localization() -> Localization | None:
    try:
        return Localization()
    except FileNotFoundError:
        return None


def _localized_title(table: str, model_id: str) -> str:
    localization = _localization()
    return localization.title(table, model_id) if localization else model_id


def _item_name(table: str, item: dict, fallback: str) -> str:
    native = item.get("name") or item.get("title") or ""
    if native:
        return native
    model_id = item.get("id") or fallback
    title = _localized_title(table, model_id)
    return title


def describe_action(chosen: dict, observation: dict) -> str:
    handle = chosen.get("handle")
    action = next(
        (
            item
            for item in observation.get("legalActions", [])
            if item["handle"] == handle
        ),
        {},
    )
    kind, params = action.get("kind"), action.get("params", {})
    player = observation.get("player") or {}
    target = params.get("targetHandle")
    enemy = next(
        (
            item
            for item in observation.get("enemies", [])
            if item.get("enemyInstanceId") == target
        ),
        {},
    )
    target_name = (
        _item_name("monsters", {**enemy, "id": enemy.get("monsterId")}, "敌人")
        if enemy
        else ""
    )
    if not target_name and target == "player" and params.get("targetType") != "Self":
        target_name = "自己"
    if kind == "play_card":
        card = next(
            (
                item
                for item in player.get("hand", [])
                if item.get("cardInstanceId") == params.get("cardInstanceId")
            ),
            {},
        )
        caption = f"打出【{_item_name('cards', card, params.get('cardId') or '卡牌')}】"
        return f"{caption}→ {target_name}" if target_name else caption
    if kind in {"use_potion", "drop_potion"}:
        item = next(
            (
                item
                for item in player.get("potions", [])
                if item.get("slot") == params.get("slot")
            ),
            {},
        )
        name = _item_name("potions", item, params.get("potionId") or "药水")
        verb = "使用" if kind == "use_potion" else "丢弃"
        return f"{verb}【{name}】" + (f"→ {target_name}" if target_name else "")
    if kind == "card_alternative":
        option = str(params.get("id", ""))
        if option.lower() == "skip":
            return "跳过选牌"
        return f"奖励选项·{params.get('title') or option}" if option else "选择替代奖励"
    if kind == "card_take":
        return f"选牌【{_item_name('cards', params, '卡牌')}】"
    if kind == "reward_take":
        for key, table in (("relic", "relics"), ("potion", "potions")):
            if params.get(key):
                name = _item_name(
                    table, {"id": params[key], "title": params.get("title")}, "奖励"
                )
                return f"领取【{name}】"
        if params.get("gold") is not None:
            return f"领取 {params['gold']} 金币"
        return "查看卡牌奖励" if params.get("type") == "CardReward" else "领取奖励"
    if kind == "map_go":
        room = ROOMS.get(params.get("type"), "未知房间")
        return f"前进 第{(observation.get('totalFloor') or 0) + 1}层·{room}"
    if kind == "rest_choose":
        rest = {"HEAL": "休息", "SMITH": "锻造"}.get(params.get("id"), "选择休整")
        return f"休整·{params.get('title') or rest}"
    if kind == "event_choose":
        return f"事件·{params.get('title') or ('继续' if params.get('proceed') else '选择选项')}"
    if kind == "shop_buy":
        if title := params.get("title") or params.get("name"):
            return f"购买【{title}】"
        model_id = params.get("id") or ""
        for table in ("cards", "relics", "potions"):
            if _localized_title(table, model_id) != model_id:
                return f"购买【{_item_name(table, params, model_id)}】"
        if model_id == "MerchantCardRemovalEntry":
            return "移除卡牌"
        if model_id == "MerchantCardEntry":
            return "购买卡牌"
        if model_id == "MerchantRelicEntry":
            return "购买遗物"
        if model_id == "MerchantPotionEntry":
            return "购买药水"
        return "购买商品"
    if chosen.get("mode") == "cancel":
        return "取消选牌"
    if chosen.get("indices") is not None:
        scope = observation.get("selectionScope") or {}
        cards = {item["index"]: item for item in scope.get("candidates", [])}
        names = []
        for index in chosen["indices"]:
            item = cards.get(index, {})
            names.extend(
                _item_name("cards", card, "卡牌") for card in item.get("cards", [item])
            )
        return f"选牌【{'、'.join(names)}】" if names else "确认选牌（未选）"
    return ACTION_NAMES.get(kind, "执行动作" if handle else "未能决策")


def build_overview(player: dict, new_relics: set[str]) -> dict:
    deck = player.get("masterDeck", [])
    categories = Counter()
    grouped = {}
    for card in deck:
        category = card.get("type", "").lower()
        category = category if category in CARD_TYPES else "status_curse"
        categories[category] += 1
        name = _item_name("cards", card, "卡牌")[:120]
        upgraded = card.get("upgrade", 0) > 0
        key = category, name, upgraded
        entry = grouped.get(key)
        if entry is None:
            entry = grouped[key] = {
                "name": name,
                "type": category,
                "upgraded": upgraded,
                "count": 0,
                "desc": (card.get("renderedDesc") or "")[:8192],
                "cost": "X" if card.get("costsX") else card.get("energyCost"),
                "rarity": card.get("rarity"),
            }
        entry["count"] += 1
    relics = [
        {
            "name": _item_name("relics", item, "遗物")[:120],
            "desc": (item.get("renderedDesc") or "")[:8192],
            "counter": item.get("counter"),
            "showCounter": item.get("showCounter", False),
            "isNew": item.get("id") in new_relics,
        }
        for item in player.get("relics", [])
    ]
    potion_slots = player.get("potions", [])
    potions = [
        {
            "name": _item_name("potions", item, "药水")[:120],
            "desc": (item.get("renderedDesc") or "")[:8192],
            "usage": item.get("usage"),
        }
        for item in potion_slots
        if item.get("id")
    ]
    return {
        "deckCount": len(deck),
        **{key: categories[key] for key in CARD_TYPES},
        "upgradedCount": sum(
            entry["count"] for entry in grouped.values() if entry["upgraded"]
        ),
        "relicCount": len(relics),
        "potionCount": len(potions),
        "potionSlots": player.get("maxPotionCount", len(potion_slots)),
        "gold": player.get("gold", 0),
        "relics": [item["name"] for item in relics],
        "newRelicIndices": [
            index for index, item in enumerate(relics) if item["isNew"]
        ],
        "potions": [item["name"] for item in potions],
        "relicDetails": relics,
        "potionDetails": potions,
        "deck": [
            grouped[key]
            for key in sorted(
                grouped, key=lambda key: (CARD_TYPES.index(key[0]), *key[1:])
            )
        ],
    }


def decision_window(observation: dict) -> tuple:
    return tuple(observation.get(key) for key in WINDOW_KEYS)


def _action_preview(observation: dict, chosen: dict) -> dict | None:
    if (scope := observation.get("selectionScope")) and "handle" not in chosen:
        indices = chosen.get("indices")
        if chosen.get("mode") == "cancel":
            return {
                "kind": "select",
                "selectionId": scope["selectionId"],
                "mode": "cancel",
            }
        if indices is not None and len(indices) <= MAX_PREVIEW_INDICES:
            return {
                "kind": "select",
                "selectionId": scope["selectionId"],
                "mode": "take",
                "indices": indices,
            }
        return None

    for action in observation.get("legalActions", ()):
        if action["handle"] != chosen.get("handle"):
            continue
        kind = action["kind"]
        if kind not in PREVIEW_PARAMS:
            return None
        params = action.get("params") or {}
        return {
            "kind": kind,
            "handle": action["handle"],
            "params": {
                key: params[key] for key in PREVIEW_PARAMS[kind] if key in params
            },
        }
    return None


def _evaluation(observation: dict, metadata: dict) -> dict | None:
    if (observation.get("combat") or {}).get("inCombat") is not True:
        return None
    result = {}
    for source, key in (
        ("win_prob", "winProb"),
        ("value", "value"),
        ("post_combat_hp_ratio", "postCombatHpRatio"),
    ):
        value = metadata.get(source)
        if (
            type(value) not in (int, float)
            or not -sys.float_info.max <= value <= sys.float_info.max
        ):
            continue
        if key != "value" and not 0 <= value <= 1:
            continue
        result[key] = value
    max_hp = (observation.get("player") or {}).get("maxHp")
    if "postCombatHpRatio" in result and type(max_hp) is int and max_hp > 0:
        result["postCombatHp"] = round(result["postCombatHpRatio"] * max_hp)
    return result or None


def build_map_plan(
    observation: dict, chosen: dict, top_candidates: list[dict]
) -> dict | None:
    if observation.get("awaiting") != "map" or not (map_data := observation.get("map")):
        return None

    nodes = {(node["col"], node["row"]): node for node in map_data.get("nodes", [])}
    actions = {
        action["handle"]: action["params"]
        for action in observation.get("legalActions", [])
        if action["kind"] == "map_go"
    }
    scores = {candidate["handle"]: candidate["score"] for candidate in top_candidates}

    def point(handle):
        if handle not in actions:
            return None
        params = actions[handle]
        coord = params["col"], params["row"]
        score = scores.get(handle)
        return {
            "col": coord[0],
            "row": coord[1],
            "type": params.get("type") or nodes.get(coord, {}).get("type"),
            "score": score
            if type(score) in (int, float) and math.isfinite(score)
            else None,
        }

    recommended = point(chosen.get("handle"))
    alternatives = [candidate for handle in scores if (candidate := point(handle))]
    path = []
    if recommended:
        start = recommended["col"], recommended["row"]
        # Compute the best suffix for every node, prioritizing a route to the boss.
        preferences = {"RestSite", "Elite", "Treasure", "Shop"}
        suffixes = {}
        for coord in sorted(nodes, key=lambda coord: (-coord[1], coord[0])):
            node = nodes[coord]
            children = sorted(
                child
                for raw in node.get("children", [])
                if (child := tuple(raw))[1] > coord[1] and child in suffixes
            )
            if node.get("type") in {"Boss", "SecondBoss"} and not children:
                suffixes[coord] = (True, 0, 1), [coord]
                continue
            score, suffix = max(
                (suffixes[child] for child in children),
                key=lambda route: route[0],
                default=((False, 0, 0), []),
            )
            boss, preferred, length = score
            suffixes[coord] = (
                (
                    boss or node.get("type") in {"Boss", "SecondBoss"},
                    preferred + (node.get("type") in preferences),
                    length + 1,
                ),
                [coord, *suffix],
            )
        path = suffixes.get(start, (None, [start]))[1]
        current = tuple(map_data.get("currentCoord") or ())
        if start in map(tuple, nodes.get(current, {}).get("children", [])):
            path = [current, *path]
    return {
        "actIndex": map_data.get("actIndex", 0),
        "chosen": recommended,
        "candidates": alternatives,
        "path": [list(coord) for coord in path],
    }


@dataclass(frozen=True)
class DecisionPreview:
    window: tuple
    label: str
    summary: str
    thinking: str
    thinking_source: str | None
    top_candidates: tuple
    action: dict | None
    evaluation: dict | None
    map_plan: dict | None


class DecisionStream:
    # Only display the public rationale fields as the response JSON arrives.
    _fields = re.compile(r'"(?:thinking|summary)"\s*:\s*"((?:[^"\\]|\\.)*)')

    def __init__(self):
        self.started = time.monotonic()
        self.lock = Lock()
        self.text = ""

    def append(self, delta):
        with self.lock:
            self.text = (self.text + delta)[-8192:]

    def render(self, now):
        with self.lock:
            text = self.text
        lines = []
        for fragment in self._fields.findall(text):
            try:
                lines.append(json.loads('"' + fragment + '"'))
            except ValueError:
                # A unicode escape can span two chunks.
                lines.append(fragment.rsplit("\\", 1)[0])
        progress = "\n".join(lines)[-2000:]
        return f"思考中… {now - self.started:.1f}s\n{progress}".rstrip()


class NativeHud:
    def __init__(
        self, client: Protocol04Client, meta: dict, leaderboard, win_rates=None
    ):
        self.companion = None
        self.stream = None
        self.client = client
        self.meta = meta
        self.leaderboard = leaderboard
        self._win_rates = win_rates
        self._win_rate_rows = []
        self._next_win_rates = 0.0
        self.calls = deque(maxlen=80)
        self.thinking = ""
        self.summary = ""
        self.top_candidates = ()
        self._preview: DecisionPreview | None = None
        self._map_plan = None
        self.new_relics = set()
        self.notice = ""
        self.drift = ""
        self.mode = "ai"
        self.epoch = 0
        self.human_epoch = 0
        self.segments: list[dict] = []
        self._next_push = 0.0
        self._last_player = {}
        self.submitted_steps = 0
        self._applied_seq = 0
        self._acked_seq = 0

    def finish_stream(self):
        self.stream = None
        self._next_push = 0.0

    def controls(self, observation: dict, apply) -> None:
        for event in observation.get("hudControlEvents", ()):
            seq = event["seq"]
            if event["runId"] != self.client.run_id or seq <= self._applied_seq:
                continue
            try:
                apply(event)
            except ProtocolError as error:
                if error.code in {"ERR_TIMEOUT", "ERR_QUEUE_FULL"}:
                    raise TimeoutError(str(error)) from error
                self.notice = (
                    "当前 AI 选牌完成后可接管"
                    if error.code == "ERR_PENDING_PARENT_ACTION"
                    else f"控制未受理 · {error.code or 'RPC'}"
                )
            self._applied_seq = seq
        if self._applied_seq > self._acked_seq:
            self.client.hud_ack(self._applied_seq)
            self._acked_seq = self._applied_seq

    def ownership(self, observation: dict) -> bool:
        epoch = observation.get("ownershipEpoch", 0)
        mode = observation.get("controlMode", "ai")
        human_epoch = observation.get("lastHumanOwnershipEpoch", 0)
        changed = epoch != self.epoch
        if human_epoch > self.human_epoch:
            self.close_segment(observation)
            self.segments.append(
                {
                    "run_id": observation["runId"],
                    "enter_epoch": human_epoch,
                    "enter_observation_version": observation["observationVersion"],
                    "enter_digest": digest(observation),
                    "entry_observed": mode in {"human_takeover", "exiting"},
                }
            )
            self.human_epoch = human_epoch
        if mode == "ai" or observation["hostPhase"] != "in_run":
            self.close_segment(observation)
        if (
            changed
            and observation.get("ownershipNotice") == "ERR_PENDING_PARENT_ACTION"
        ):
            self.notice = "当前 AI 选牌完成后可接管"
        if changed:
            self.thinking = self.summary = ""
            self.top_candidates = ()
            self._preview = self._map_plan = None
        self.mode, self.epoch = mode, epoch
        return changed

    def close_segment(self, observation: dict) -> None:
        if self.segments and "exit_epoch" not in self.segments[-1]:
            self.segments[-1].update(
                exit_epoch=observation.get("ownershipEpoch", self.epoch),
                exit_observation_version=observation["observationVersion"],
                exit_digest=digest(observation),
            )

    def audit(self) -> dict:
        return {
            "strict_replayable": not self.segments,
            "takeover_used": bool(self.segments),
            "human_takeover_segments": self.segments,
        }

    def record_call(self, call: dict, observation: dict) -> None:
        is_llm = self.meta.get("isLlm", False)
        tokens = call.get("tokens") or {}
        entry = {
            "actionSeq": call.get("action_seq", call["decision_seq"]),
            "action": call.get("action_label")
            or describe_action(call.get("action", {}), observation)[:140],
            "latencyMs": call.get("latency_ms", 0),
            "isLlm": is_llm,
            "status": {
                "ok": "完成",
                "fallback": "完成",
                "failed": "失败",
                "submitted": "已提交",
            }[call["status"]],
            **(
                {"tokens": tokens.get("total_tokens", tokens.get("total", 0))}
                if is_llm
                else {}
            ),
        }
        self.calls.appendleft(entry)
        if call.get("action_seq") is not None and call["status"] != "failed":
            self.submitted_steps = max(self.submitted_steps, call["action_seq"])

    def settle_call(self, action_seq, status):
        caption = {
            "selection_opened": "待选",
            "canceled": "取消",
            "failed": "失败",
            "rejected": "失败",
            "committed": "完成",
        }.get(status, "完成")
        for entry in self.calls:
            if entry["actionSeq"] == action_seq:
                entry["status"] = caption
                break

    def _shows_thinking(self, source: str | None) -> bool:
        return bool(self.meta.get("isLlm")) or source in THINKING_SOURCES

    def record_decision(
        self,
        call: dict,
        observation: dict,
        *,
        thinking: str,
        thinking_source: str | None = None,
    ):
        self.record_call(call, observation)
        self.thinking = thinking if self._shows_thinking(thinking_source) else ""
        self.summary = call["decision_summary"]
        self.top_candidates = self._describe_candidates(
            call["top_candidates"], observation
        )
        self._map_plan = (
            decision_window(observation),
            build_map_plan(observation, call["action"], call["top_candidates"]),
        )
        self._preview = None

    @staticmethod
    def _describe_candidates(top_candidates, observation):
        return tuple(
            {
                "action": describe_action({"handle": candidate["handle"]}, observation)[
                    :80
                ],
                "score": candidate["score"],
            }
            for candidate in top_candidates[:3]
        )

    def preview(self, observation, decision, chosen, top_candidates) -> None:
        window = decision_window(observation)
        if self._preview is None or self._preview.window != window:
            metadata = getattr(decision, "metadata", None) or {}
            self._preview = DecisionPreview(
                window,
                describe_action(chosen, observation)[:140],
                decision.decision_summary or decision.summary,
                decision.thinking,
                metadata.get("thinking_source"),
                self._describe_candidates(top_candidates, observation),
                _action_preview(observation, chosen),
                _evaluation(observation, metadata),
                build_map_plan(observation, chosen, top_candidates),
            )

    def record_diff(self, diff: dict):
        self.new_relics.difference_update(diff["removed_relics"])
        self.new_relics.update(diff["added_relics"])

    @property
    def push_due(self) -> bool:
        return time.monotonic() >= self._next_push or bool(
            self.companion and self.companion.audio_ready.is_set()
        )

    @property
    def acked_seq(self) -> int:
        return self._acked_seq

    def push(
        self,
        observation: dict,
        *,
        paused: bool,
        speed: float,
        waiting_start: bool = False,
        awaiting_return: bool = False,
        pause_reason: str | None = None,
        pause_on_choice: bool = True,
        requested_speed: float | None = None,
        pacing: str = "instant",
        force=False,
    ) -> None:
        now = time.monotonic()
        if not force and not self.push_due:
            return
        self._next_push = now + (0.16 if self.stream else 0.12)
        if self._map_plan and self._map_plan[0] != decision_window(observation):
            self._map_plan = None
        player = observation.get("player") or {}
        terminal = observation.get("terminal") or {}
        if "masterDeck" in player:
            self._last_player = player
        elif terminal.get("masterDeck") is not None:
            player = {**self._last_player, "masterDeck": terminal["masterDeck"]}
            if terminal.get("gold") is not None:
                player["gold"] = terminal["gold"]
        else:
            player = self._last_player
        steps = self.submitted_steps
        window = decision_window(observation)
        if self._preview and (
            self._preview.window != window
            or observation.get("controlMode", "ai") != "ai"
            or not observation.get("decisionReady")
            or awaiting_return
            or terminal
        ):
            self._preview = None
        preview = self._preview
        planned = preview.label if preview else None
        summary = preview.summary if preview else self.summary
        thinking = self.thinking
        if preview:
            thinking = (
                preview.thinking
                if self.companion
                or paused
                or self._shows_thinking(preview.thinking_source)
                else ""
            )
        live = (
            self.stream
            if (
                not paused
                or (
                    self.companion
                    and pause_reason in {"step", "choice", "first_combat"}
                )
            )
            and not terminal
            and not awaiting_return
            and observation.get("controlMode", "ai") == "ai"
            else None
        )
        if live:
            thinking = live.render(now)
            summary = ""
        top_candidates = preview.top_candidates if preview else self.top_candidates
        map_plan = (
            preview.map_plan
            if preview and observation.get("awaiting") == "map"
            else self._map_plan[1]
            if self._map_plan and observation.get("awaiting") == "map"
            else None
        )
        if awaiting_return or observation.get("awaiting") != "map":
            map_plan = None
        if self._win_rates and now >= self._next_win_rates:
            self._next_win_rates = now + 5
            self._win_rate_rows = [
                {
                    "rank": row["rank"],
                    "display_name": row["display_name"][:80],
                    "color": row["color"][:16],
                    "win_rate": row["win_rate"],
                    "runs": row["runs"],
                }
                for row in self._win_rates()[:5]
            ]
        payload = {
            "runMeta": {
                **self.meta,
                "paused": paused,
                "speed": speed,
                "requestedSpeed": requested_speed
                if requested_speed is not None
                else speed,
                "pauseOnChoice": pause_on_choice,
                "pacing": pacing,
                "waitingStart": waiting_start,
                "ended": awaiting_return,
                "outcome": terminal.get("outcome"),
            },
            "awaitingReturn": awaiting_return,
            "winRates": list(self._win_rate_rows),
            "controlMode": self.mode,
            "thinking": thinking[-2400:],
            "plannedAction": planned,
            "pauseReason": pause_reason if paused else None,
            "mapPlan": map_plan,
            "ackHudSeq": self._acked_seq,
            "callLogs": list(self.calls),
            "leaderboard": self.leaderboard(observation, steps)
            if self.leaderboard
            else [],
            "driftAlert": self.drift[:400],
            "controlNotice": self.notice[:300],
            "summary": {
                "floor": observation.get("totalFloor"),
                "room": ROOMS.get(observation.get("roomType")),
                "decision": summary[:500],
                "hp": terminal.get("hpBeforeKill", player.get("hp")),
                "maxHp": terminal.get("maxHp", player.get("maxHp")),
                "steps": steps,
                "topCandidates": list(top_candidates),
            },
            "build": build_overview(player, self.new_relics),
        }
        if preview:
            if preview.action is not None:
                payload["actionPreview"] = preview.action
            if preview.evaluation and (observation.get("combat") or {}).get("inCombat"):
                payload["evaluation"] = preview.evaluation
            if map_plan or "actionPreview" in payload or "evaluation" in payload:
                payload["previewWindow"] = dict(zip(WINDOW_KEYS[1:], window[1:]))
        # Leave room for the RPC envelope and keep build totals when detail is trimmed.
        build = payload["build"]

        def oversized():
            return (
                len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
                >= 63 * 1024
            )

        if self.companion:
            self.companion.suspend(
                (paused and pause_reason not in {"step", "choice", "first_combat"})
                or observation.get("controlMode", "ai") != "ai"
            )
            companion = payload["companion"] = self.companion.snapshot()
            if live:
                companion["state"] = "thinking"
                companion["speech"] = ""
                companion.pop("audio", None)
            if oversized():
                companion.pop("audio", None)
            if oversized():
                companion["speech"] = ""
        if oversized():
            for entry in build["deck"]:
                entry.pop("desc")
            build["relicDetails"] = []
            build["potionDetails"] = []
            build["detailsTruncated"] = True
        for limit in (40, 20, 10, 5):
            if not oversized():
                break
            del payload["callLogs"][limit:]
        while oversized():
            if build["deck"]:
                del build["deck"][len(build["deck"]) // 2 :]
            elif build["relics"]:
                del build["relics"][len(build["relics"]) // 2 :]
                build["newRelicIndices"] = [
                    i for i in build["newRelicIndices"] if i < len(build["relics"])
                ]
            elif build["potions"]:
                del build["potions"][len(build["potions"]) // 2 :]
            else:
                break
        # Keep the current row when history is long.
        while oversized():
            board = payload["leaderboard"]
            index = next(
                (i for i in range(len(board) - 1, -1, -1) if not board[i]["isCurrent"]),
                None,
            )
            if payload["thinking"]:
                payload["thinking"] = ""
            elif payload["summary"]["decision"]:
                payload["summary"]["decision"] = ""
            elif payload["summary"]["topCandidates"]:
                payload["summary"]["topCandidates"].pop()
            elif payload["callLogs"]:
                payload["callLogs"].pop()
            elif index is not None:
                board.pop(index)
            elif payload["winRates"]:
                payload["winRates"].pop()
            elif payload["mapPlan"]:
                payload["mapPlan"] = None
            elif "actionPreview" in payload:
                del payload["actionPreview"]
            elif "evaluation" in payload:
                del payload["evaluation"]
            else:
                logger.warning("Native HUD payload exceeds the RPC size limit")
                return
        if not (
            payload["mapPlan"] or "actionPreview" in payload or "evaluation" in payload
        ):
            payload.pop("previewWindow", None)
        try:
            self.client.hud_push(payload, run_id=observation["runId"])
            if self.companion and (audio := payload.get("companion", {}).get("audio")):
                self.companion.delivered(audio)
        except (OSError, ProtocolError) as error:
            logger.debug("Native HUD push failed: %s", error)
