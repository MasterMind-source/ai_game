"""Cross-source analytics for locally persisted Arena runs."""

import csv
import io
import json
import logging
from collections import Counter
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from ..agents.registry import list_algorithms
from ..results import result_qualification


logger = logging.getLogger(__name__)


def _read_json(path: Path, default):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Expected JSON object")
        return value
    except FileNotFoundError:
        return default
    except (ValueError, OSError) as error:
        logger.warning("Could not read analytics source %s: %s", path, error)
        return default


def _effective(row):
    config = row.get("effective_config") or {}
    terminal = row.get("terminal") or {}
    params = row.get("effective_params")
    if not isinstance(params, dict):
        params = row.get("algorithm_params")
    if not isinstance(params, dict):
        params = (row.get("agent_config") or {}).get("params") or {}
    qualification = result_qualification(row)
    return {
        "run_id": row.get("run_id"),
        "seed": str(row.get("seed") or config.get("rawSeed") or ""),
        "character": row.get("character") or config.get("character") or "",
        "ascension": int(row.get("ascension", config.get("ascension", 0))),
        "algorithm_id": row.get("algorithm_id") or "unknown",
        "algorithm_name": row.get("algorithm_name") or row.get("name"),
        "algorithm_version": str(row.get("algorithm_version") or "legacy"),
        "algorithm_fingerprint": row.get("algorithm_fingerprint")
        or row.get("implementation_sha256")
        or "legacy",
        "effective_params": params,
        "status": row.get("status", "unknown"),
        "outcome": terminal.get("outcome", ""),
        "floor": int(row.get("floor") or terminal.get("totalFloor") or 0),
        "bosses": int(row.get("bosses") or terminal.get("bossesDefeated") or 0),
        "hp": row.get("hp", terminal.get("hpBeforeKill")),
        "max_hp": row.get("max_hp", terminal.get("maxHp")),
        "decision_ms": row.get("avg_decision_ms"),
        "elapsed_ms": row.get("elapsed_ms"),
        "strict": qualification["strict"],
        "takeover_possible": bool(row.get("allow_human_takeover", False)),
        "trace_path": row.get("trace_path") or row.get("source_trace_path") or "",
        "replayable": qualification["replayable"],
        "competitive": qualification["competitive"],
        "operational_exception": qualification["operational_exception"]
        and row.get("mode") != "replay",
        "source": "tournament" if row.get("tournament_id") else "single",
        "raw": row,
    }


def _records(trace_dir: Path):
    rows = {}

    def add(record, source, **fields):
        try:
            if not isinstance(record, dict):
                raise ValueError("Expected a result object")
            row = _effective({**fields, **record})
            if row["run_id"]:
                rows[row["run_id"]] = row
        except (ValueError, TypeError, AttributeError) as error:
            logger.warning("Skipping malformed result from %s: %s", source, error)

    history = _read_json(trace_dir / "history.json", {})
    for key, record in history.items():
        add(record, "history.json", run_id=key)
    for key, record in _read_json(
        trace_dir / "tournaments" / "history.json", {}
    ).items():
        if isinstance(record, dict) and isinstance(record.get("participants"), list):
            for participant in record["participants"]:
                add(participant, "tournaments/history.json", tournament_id=key)
    for report_path in sorted(
        (trace_dir / "tournaments").glob("*/tournament_report.json")
    ):
        report = _read_json(report_path, {})
        matches = report.get("matches", report.get("participants", []))
        if not isinstance(matches, list):
            logger.warning("Ignoring malformed match list in %s", report_path)
            continue
        for record in matches:
            add(
                record,
                report_path,
                tournament_id=report.get("tournament_id", report_path.parent.name),
            )
    return list(rows.values())


def summarize(
    trace_dir: Path,
    *,
    character=None,
    ascension=None,
    seed_pool_id=None,
    source="all",
    category=None,
    model_family=None,
    sort="win_rate",
    leaderboard_only=False,
    exclude_non_strict=False,
    seed_pools=None,
):
    pools = seed_pools or []
    pool = (
        next((item for item in pools if item.get("id") == seed_pool_id), None)
        if seed_pool_id
        else None
    )
    pool_seeds = set(pool.get("seeds", [])) if pool else None
    if seed_pool_id and pool is None:
        raise ValueError("Unknown seed_pool_id")
    algorithms = {entry.id: entry for entry in list_algorithms()}

    def matches_algorithm(row):
        spec = algorithms.get(row["algorithm_id"])
        return (not category or (spec and spec.category == category)) and (
            not model_family or (spec and spec.model_family == model_family)
        )

    records = _records(Path(trace_dir))
    filtered = [
        row
        for row in records
        if (not character or row["character"] == character)
        and (ascension is None or row["ascension"] == ascension)
        and (pool_seeds is None or row["seed"] in pool_seeds)
        and (source == "all" or row["source"] == source)
        and (not exclude_non_strict or row["strict"])
        and matches_algorithm(row)
    ]
    operational = Counter(
        row["status"] for row in filtered if row["operational_exception"]
    )
    rows = [row for row in filtered if row["competitive"]]
    for row in rows:
        spec = algorithms.get(row["algorithm_id"])
        row.update(
            algorithm_name=row["algorithm_name"]
            or (spec.display_name if spec else "未知算法"),
            color=spec.color if spec else "#94a3b8",
            family=spec.family if spec else "未知",
            category=spec.category if spec else "",
            model_family=spec.model_family if spec else "",
        )
    groups = {}
    for row in rows:
        identity = (
            row["algorithm_id"],
            row["algorithm_version"],
            row["algorithm_fingerprint"],
            json.dumps(row["effective_params"], sort_keys=True, ensure_ascii=False),
        )
        groups.setdefault(identity, []).append(row)
    ladder = []
    for (algorithm_id, version, fingerprint, _), group in groups.items():
        wins = sum(row["outcome"] == "victory" for row in group)
        floors = [row["floor"] for row in group]
        durations = [
            row["decision_ms"]
            for row in group
            if type(row["decision_ms"]) in (int, float)
        ]
        wall_times = [
            row["elapsed_ms"]
            for row in group
            if type(row["elapsed_ms"]) in (int, float)
        ]
        ladder.append(
            {
                "algorithm_id": algorithm_id,
                "algorithm_version": version,
                "algorithm_fingerprint": fingerprint,
                "effective_params": group[0]["effective_params"],
                "display_name": group[0]["algorithm_name"],
                "family": group[0]["family"],
                "category": group[0]["category"],
                "model_family": group[0]["model_family"],
                "characters": sorted(
                    {row["character"] for row in group if row["character"]}
                ),
                "losses": len(group) - wins,
                "color": group[0]["color"],
                "runs": len(group),
                "wins": wins,
                "win_rate": round(wins / len(group), 4),
                "avg_floor": round(sum(floors) / len(floors), 2),
                "max_floor": max(floors),
                "avg_bosses": round(
                    sum(row["bosses"] for row in group) / len(group), 2
                ),
                "act1_clear_rate": round(
                    sum(row["floor"] >= 18 or row["bosses"] >= 1 for row in group)
                    / len(group),
                    4,
                ),
                "act2_clear_rate": round(
                    sum(row["floor"] >= 34 or row["bosses"] >= 2 for row in group)
                    / len(group),
                    4,
                ),
                "act3_clear_rate": round(
                    sum(
                        row["floor"] >= 51
                        or row["bosses"] >= 3
                        or row["outcome"] == "victory"
                        for row in group
                    )
                    / len(group),
                    4,
                ),
                "avg_elapsed_ms": round(sum(wall_times) / len(wall_times), 2)
                if wall_times
                else None,
                "avg_decision_ms": round(sum(durations) / len(durations), 2)
                if durations
                else None,
            }
        )
    ladder.sort(
        key=lambda row: (
            -row[sort],
            -row["win_rate"],
            -row["avg_floor"],
            row["algorithm_id"],
            row["algorithm_version"],
            row["algorithm_fingerprint"],
        )
    )
    for rank, row in enumerate(ladder, 1):
        row["rank"] = rank
    if leaderboard_only:
        wins = sum(row["wins"] for row in ladder)
        return {
            "entries": [
                {
                    key: row[key]
                    for key in (
                        "rank",
                        "display_name",
                        "color",
                        "category",
                        "model_family",
                        "characters",
                        "runs",
                        "wins",
                        "losses",
                        "win_rate",
                        "avg_floor",
                        "avg_bosses",
                    )
                }
                for row in ladder
            ],
            "runs": len(rows),
            "wins": wins,
            "win_rate": wins / len(rows) if rows else 0,
        }
    global_rows = [row for row in records if row["competitive"]]
    global_wins = sum(row["outcome"] == "victory" for row in global_rows)
    global_overview = {
        "total_runs": len(global_rows),
        "wins": global_wins,
        "win_rate": global_wins / len(global_rows) if global_rows else 0,
    }
    seeds = {}
    for row in rows:
        seeds.setdefault(row["seed"], []).append(row)
    seed_ladder = []
    for seed, group in seeds.items():
        floors = [row["floor"] for row in group]
        best = max(group, key=lambda row: (row["floor"], row["outcome"] == "victory"))
        worst = min(group, key=lambda row: (row["floor"], row["outcome"] == "victory"))
        wins = sum(row["outcome"] == "victory" for row in group)
        seed_ladder.append(
            {
                "seed": seed,
                "runs": len(group),
                "unique_algorithms": len({row["algorithm_id"] for row in group}),
                "wins": wins,
                "win_rate": round(wins / len(group), 4),
                "avg_floor": round(sum(floors) / len(floors), 2),
                "min_floor": min(floors),
                "max_floor": max(floors),
                "floor_spread": max(floors) - min(floors),
                "best_algorithm": best["algorithm_name"],
                "worst_algorithm": worst["algorithm_name"],
            }
        )
    seed_ladder.sort(key=lambda row: (-row["floor_spread"], -row["runs"], row["seed"]))
    highlights = []

    def highlight(tag, title, row, reason):
        highlights.append(
            {
                "tag": tag,
                "title": title,
                "reason": reason,
                **{
                    key: row.get(key)
                    for key in (
                        "run_id",
                        "seed",
                        "character",
                        "ascension",
                        "algorithm_id",
                        "algorithm_name",
                        "color",
                        "floor",
                        "bosses",
                        "hp",
                        "max_hp",
                        "status",
                        "trace_path",
                        "replayable",
                    )
                },
                "strict": row["strict"],
            }
        )

    for row in rows:
        if row["outcome"] == "victory":
            highlight("victory", "通关胜利", row, f"在第 {row['floor']} 层完成通关")
            if row["hp"] is not None and int(row["hp"]) <= 5:
                highlight(
                    "clutch_victory", "残血险胜", row, f"仅剩 {row['hp']} HP 完成通关"
                )
    losses = [row for row in rows if row["outcome"] != "victory"]
    if losses:
        best_loss = max(losses, key=lambda row: (row["floor"], row["bosses"]))
        highlight(
            "near_miss",
            "最高层惜败",
            best_loss,
            f"未通关局中到达最高的第 {best_loss['floor']} 层",
        )
    if seed_ladder and seed_ladder[0]["floor_spread"] > 0:
        item = seed_ladder[0]
        contenders = seeds[item["seed"]]
        champion = max(contenders, key=lambda row: row["floor"])
        highlight(
            "max_seed_spread",
            "种子分差冠军",
            champion,
            f"种子 {item['seed']} 的最高与最低楼层相差 {item['floor_spread']} 层",
        )
    if rows:
        slayer = max(rows, key=lambda row: (row["bosses"], row["floor"]))
        if slayer["bosses"]:
            highlight(
                "boss_slayer", "Boss 猎手", slayer, f"击败 {slayer['bosses']} 个 Boss"
            )
    highlights = list(
        {(item["tag"], item["run_id"]): item for item in highlights}.values()
    )
    highlights.sort(key=lambda item: (item["tag"], -(item["floor"] or 0)))
    floors = [row["floor"] for row in rows]
    return {
        "overview": {
            "total_runs": len(rows),
            "algorithms": len({row["algorithm_id"] for row in rows}),
            "seeds": len(seeds),
            "wins": sum(row["outcome"] == "victory" for row in rows),
            "win_rate": round(
                sum(row["outcome"] == "victory" for row in rows) / len(rows), 4
            )
            if rows
            else 0,
            "avg_floor": round(sum(floors) / len(floors), 2) if floors else 0,
            "max_floor": max(floors, default=0),
            "operational_statuses": dict(operational),
            "non_strict_runs": sum(
                not row["strict"]
                and row["status"] in {"completed", "stopped"}
                and row["raw"].get("mode") != "replay"
                for row in filtered
            ),
        },
        "algorithm_ladder": ladder,
        "global_overview": global_overview,
        "seed_difficulty": seed_ladder,
        "highlights": highlights,
    }


def export_analytics(trace_dir: Path, summary: dict, format: str, persist=False):
    if format == "json":
        content = json.dumps(summary, ensure_ascii=False, indent=2).encode()
        rows = sum(
            len(summary[key])
            for key in ("algorithm_ladder", "seed_difficulty", "highlights")
        )
    elif format == "csv":
        output = io.StringIO(newline="")
        fields = [
            "section",
            "tag",
            "algorithm_id",
            "algorithm_version",
            "algorithm_fingerprint",
            "effective_params",
            "display_name",
            "seed",
            "runs",
            "wins",
            "win_rate",
            "avg_floor",
            "max_floor",
            "floor_spread",
            "avg_decision_ms",
            "avg_elapsed_ms",
            "run_id",
            "reason",
        ]
        writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        records = (
            [
                {
                    "section": "algorithm",
                    **row,
                    "effective_params": json.dumps(
                        row.get("effective_params", {}),
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                }
                for row in summary["algorithm_ladder"]
            ]
            + [{"section": "seed", **row} for row in summary["seed_difficulty"]]
            + [{"section": "highlight", **row} for row in summary["highlights"]]
        )
        writer.writerows(records)
        content = output.getvalue().encode("utf-8-sig")
        rows = len(records)
    else:
        raise ValueError("format must be json or csv")
    path = None
    if persist:
        directory = Path(trace_dir) / "exports"
        directory.mkdir(parents=True, exist_ok=True)
        path = (
            directory
            / f"analytics_{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}_{uuid4().hex}.{format}"
        )
        fd, temporary = tempfile.mkstemp(dir=directory, prefix=".analytics-")
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    return content, {
        "path": str(path) if path else None,
        "rows": rows,
        "bytes": len(content),
    }
