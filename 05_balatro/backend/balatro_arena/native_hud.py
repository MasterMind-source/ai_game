"""Presentation snapshots shared by the native HUD and the console."""
import json
from collections import deque
from collections.abc import Callable, Sequence
from typing import Any

from .agents import AgentDecision
from .rpc.client import RPCClient

PAYLOAD_LIMIT = 63 * 1024
LINE_LIMIT = 64 * 1024
IDENTITY_FIELDS = ("runId", "decisionSeq", "observationVersion", "ownershipEpoch")

ACTION_LABELS = {
    "select_blind": "挑战盲注", "skip_blind": "跳过盲注", "play_hand": "出牌",
    "discard_hand": "弃牌", "reorder_hand": "整理手牌", "reorder_jokers": "调整小丑牌",
    "cash_out": "领取奖励", "buy_card": "购买卡牌", "buy_and_use": "购买并使用",
    "sell_joker": "出售小丑牌", "sell_consumable": "出售消耗牌",
    "use_consumable": "使用消耗牌", "redeem_voucher": "兑换优惠券",
    "open_booster": "打开补充包", "reroll_shop": "刷新商店", "next_round": "进入下一轮",
    "pick_pack_card": "选择卡牌", "skip_pack": "跳过补充包", "finish_victory": "完成胜利",
    "continue_endless": "继续无尽模式",
}
HAND_LABELS = {
    "Flush Five": "同花五条", "Flush House": "同花葫芦", "Five of a Kind": "五条",
    "Straight Flush": "同花顺", "Four of a Kind": "四条", "Full House": "葫芦",
    "Flush": "同花", "Straight": "顺子", "Three of a Kind": "三条",
    "Two Pair": "两对", "Pair": "对子", "High Card": "高牌",
}
DECK_LABELS = {
    "b_red": "红牌组", "b_blue": "蓝牌组", "b_yellow": "黄牌组", "b_green": "绿牌组",
    "b_black": "黑牌组", "b_magic": "魔术牌组", "b_nebula": "星云牌组", "b_ghost": "幽灵牌组",
    "b_abandoned": "废弃牌组", "b_checkered": "方格牌组", "b_zodiac": "黄道牌组",
    "b_painted": "彩绘牌组", "b_anaglyph": "浮雕牌组", "b_plasma": "等离子牌组", "b_erratic": "古怪牌组",
}


def _fits(payload: dict[str, Any]) -> bool:
    try:
        size = len(json.dumps(payload, allow_nan=False, separators=(",", ":")))
    except (ValueError, TypeError, RecursionError, OverflowError):
        return False
    # JSON-RPC envelope, newline and ample room for the monotonically increasing ID.
    return size <= PAYLOAD_LIMIT and size + 128 <= LINE_LIMIT


def build_snapshot(
    obs: dict[str, Any], *, seed: str, decision: AgentDecision | None = None,
    leaderboard: Sequence[dict[str, Any]] = (),
    recent_actions: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    info = obs.get("roundInfo", {})
    blind_raw = info.get("blind") if isinstance(info.get("blind"), dict) else {}
    payload: dict[str, Any] = {
        "seed": seed, "phase": obs["phase"], "controlMode": obs["controlMode"],
        "outcome": obs.get("outcome"),
        "summary": "对局结束" if obs.get("outcome") else "等待行动",
        "build": {
            "jokers": [str(card.get("key", ""))[:100] for card in obs.get("jokers", [])[:64]],
            "vouchers": list(obs.get("vouchersOwned", [])[:64]),
            "dollars": info.get("dollars"), "ante": info.get("ante"), "round": info.get("round"),
        },
        "leaderboard": [],
        "actionPreview": None,
    }
    evaluation = decision.metadata.get("evaluation") if decision else None
    if decision is not None:
        action = decision.action
        label = ACTION_LABELS.get(action["kind"], "执行行动")
        targets = [action[key] for key in ("cardUid", "packCardUid") if key in action]
        for key in ("handUids", "targetHandUids", "uids"):
            targets.extend(action.get(key, []))
        payload["summary"] = f"{label} · {decision.summary[:240]}" if decision.summary else label
        preview: dict[str, Any] = {
            **{key: obs[key] for key in IDENTITY_FIELDS},
            "kind": action["kind"], "description": label, "targetUids": targets[:128],
        }
        if (
            action["kind"] == "play_hand"
            and isinstance(evaluation, dict)
            and isinstance(evaluation.get("projectedScore"), (int, float))
        ):
            preview["projectedScore"] = evaluation["projectedScore"]
        elif decision.summary:
            preview["description"] = f"{label} · {decision.summary[:24]}"
        payload["actionPreview"] = preview

    deck_key = info.get("deckKey")
    deck_name = DECK_LABELS.get(deck_key, deck_key) if isinstance(deck_key, str) else None
    telemetry = {
        "decisionSeq": obs.get("decisionSeq"),
        "deck": deck_name,
        "stake": info.get("stake"),
        "handsLeft": info.get("handsLeft"),
        "discardsLeft": info.get("discardsLeft"),
        "currentChips": info.get("chips"),
        "blindName": info.get("blindName") or blind_raw.get("name") or blind_raw.get("key"),
        "blindChips": info.get("blindChips") or blind_raw.get("chips"),
        "latencyMs": decision.latency_ms if decision else None,
    }
    thinking = decision.thinking[:900] if decision and decision.thinking else None
    candidates = []
    for item in (decision.top_candidates[:5] if decision else ()):
        if not isinstance(item, dict):
            continue
        act = item.get("action") if isinstance(item.get("action"), dict) else {}
        cand_label = (
            item.get("label")
            or HAND_LABELS.get(item.get("hand"), item.get("hand"))
            or ACTION_LABELS.get(act.get("kind", ""), act.get("kind"))
            or "候选"
        )
        candidates.append({"label": str(cand_label)[:80], "score": item.get("score")})

    # Optional data is added in priority order and discarded whole when budget is tight.
    for field, value in (
        ("leaderboard", [row for row in leaderboard if row.get("seed") == seed][:50]),
        ("evaluation", evaluation),
        ("telemetry", telemetry),
        ("thinking", thinking),
        ("topCandidates", candidates or None),
        ("recentActions", list(recent_actions)[-6:] or None),
    ):
        if value is not None and _fits(payload | {field: value}):
            payload[field] = value
    return payload


class HUDPublisher:
    def __init__(self, *, native: bool, callback: Callable[[dict], None] | None = None,
                 leaderboard: Callable[[str], Sequence[dict]] | None = None):
        self.native = native
        self.callback = callback
        self.leaderboard = leaderboard
        self._recent: deque[dict[str, Any]] = deque(maxlen=6)

    def publish(self, rpc: RPCClient, obs: dict, seed: str,
                decision: AgentDecision | None = None) -> None:
        if not self.native and self.callback is None:
            return
        if decision is not None:
            label = ACTION_LABELS.get(decision.action.get("kind", ""), "执行行动")
            self._recent.append({
                "seq": obs.get("decisionSeq"),
                "label": label,
                "summary": (decision.summary or "")[:120],
                "latencyMs": decision.latency_ms,
            })
        payload = build_snapshot(
            obs, seed=seed, decision=decision,
            leaderboard=self.leaderboard(seed) if self.leaderboard else (),
            recent_actions=tuple(self._recent),
        )
        if self.native:
            rpc.call("hud.push", **payload)
        if self.callback:
            self.callback(payload)
