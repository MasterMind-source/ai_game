"""Event-sourced JSONL ReplayRecorder & minimal Chinese/UCCI PGN exporter."""
from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[4]
REPLAYS_DIR = PROJECT_ROOT / "data" / "replays"
MAX_REPLAY_BYTES = 10 * 1024 * 1024  # 10 MB per ARCHITECTURE.md §6


class ReplayRecorder:
    def __init__(
        self,
        replay_id: str,
        *,
        replays_dir: Path | None = None,
        seed: int | None = None,
        rule_id: str = "standard_xiangqi",
        config_hash: str = "",
        resolved_options: dict[str, Any] | None = None,
        initial_fen: str = "",
        red_meta: dict[str, Any] | None = None,
        black_meta: dict[str, Any] | None = None,
    ) -> None:
        self.replay_id = replay_id
        self.replays_dir = replays_dir or REPLAYS_DIR
        self.replays_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.replays_dir / f"{replay_id}.jsonl"
        self._bytes_written = 0

        header = {
            "type": "replay_header",
            "schema_version": "1.0",
            "replay_id": replay_id,
            "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "seed": seed,
            "rule_id": rule_id,
            "config_hash": config_hash,
            "resolved_options": resolved_options or {},
            "initial_fen": initial_fen,
            "red": red_meta or {},
            "black": black_meta or {},
        }
        self._append_line(header)

    def _append_line(self, obj: dict[str, Any]) -> None:
        line = json.dumps(obj, ensure_ascii=False) + "\n"
        encoded = line.encode("utf-8")
        if self._bytes_written + len(encoded) > MAX_REPLAY_BYTES:
            return
        with self.path.open("ab") as fp:
            fp.write(encoded)
        self._bytes_written += len(encoded)

    def record_event(self, seq: int, event_type: str, payload: dict[str, Any]) -> None:
        self._append_line(
            {
                "schema_version": "1.0",
                "seq": seq,
                "ts_ms": int(time.time() * 1000),
                "type": event_type,
                "payload": payload,
            }
        )


def list_replays(replays_dir: Path | None = None) -> list[dict[str, Any]]:
    directory = replays_dir or REPLAYS_DIR
    if not directory.exists():
        return []
    items: list[dict[str, Any]] = []
    for fp in sorted(directory.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            lines = fp.read_text(encoding="utf-8").splitlines()
            if not lines:
                continue
            header = json.loads(lines[0])
            winner = None
            reason_code = None
            total_plies = 0
            for raw in lines[1:]:
                ev = json.loads(raw)
                if ev.get("type") == "move_applied":
                    total_plies += 1
                elif ev.get("type") == "game_finished":
                    sett = ev.get("payload", {}).get("settlement") or {}
                    winner = sett.get("winner")
                    reason_code = sett.get("reason_code")
                    total_plies = int(sett.get("total_plies", total_plies))
            items.append(
                {
                    "replay_id": header.get("replay_id", fp.stem),
                    "created_at": header.get("created_at"),
                    "rule_id": header.get("rule_id", "standard_xiangqi"),
                    "red_name": (header.get("red") or {}).get("name", "红方"),
                    "black_name": (header.get("black") or {}).get("name", "黑方"),
                    "winner": winner,
                    "reason_code": reason_code,
                    "total_plies": total_plies,
                    "size_bytes": fp.stat().st_size,
                }
            )
        except Exception:
            continue
    return items


def load_replay(replay_id: str, replays_dir: Path | None = None) -> dict[str, Any]:
    directory = replays_dir or REPLAYS_DIR
    safe_id = Path(replay_id).name
    fp = directory / f"{safe_id}.jsonl"
    if not fp.exists():
        raise FileNotFoundError(f"REPLAY_NOT_FOUND: {replay_id}")
    lines = fp.read_text(encoding="utf-8").splitlines()
    if not lines:
        raise FileNotFoundError(f"REPLAY_NOT_FOUND: {replay_id}")
    header = json.loads(lines[0])
    events = [json.loads(line) for line in lines[1:] if line.strip()]
    pgn = export_minimal_pgn(header, events)
    return {"header": header, "events": events, "pgn": pgn}


def export_minimal_pgn(header: dict[str, Any], events: list[dict[str, Any]]) -> str:
    red_name = (header.get("red") or {}).get("name", "RED")
    black_name = (header.get("black") or {}).get("name", "BLACK")
    result_str = "*"
    moves_cn: list[str] = []
    for ev in events:
        if ev.get("type") == "move_applied":
            rec = ev.get("payload", {}).get("move_record") or {}
            if rec.get("chinese"):
                moves_cn.append(str(rec["chinese"]))
        elif ev.get("type") == "game_finished":
            w = (ev.get("payload", {}).get("settlement") or {}).get("winner")
            result_str = "1-0" if w == "RED" else "0-1" if w == "BLACK" else "1/2-1/2"

    lines = [
        '[Game "Chinese Chess (master_象弈坊)"]',
        f'[Event "{header.get("rule_id", "standard_xiangqi")}"]',
        f'[Date "{str(header.get("created_at", ""))[:10]}"]',
        f'[Red "{red_name}"]',
        f'[Black "{black_name}"]',
        f'[FEN "{header.get("initial_fen", "")}"]',
        f'[Result "{result_str}"]',
        "",
    ]
    move_tokens: list[str] = []
    for i in range(0, len(moves_cn), 2):
        round_no = i // 2 + 1
        red_mv = moves_cn[i]
        black_mv = moves_cn[i + 1] if i + 1 < len(moves_cn) else ""
        move_tokens.append(f"{round_no}. {red_mv} {black_mv}".strip())
    move_tokens.append(result_str)
    lines.append(" ".join(move_tokens))
    return "\n".join(lines)
