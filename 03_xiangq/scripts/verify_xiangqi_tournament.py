#!/usr/bin/env python3
"""Independent auditor for multi-format Xiangqi tournament artifacts."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STRATEGIES = ROOT / "strategies/xiangqi_v1"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit_tournament(out_dir: Path) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    manifest_path = out_dir / "tournament_manifest.json"
    if not manifest_path.is_file():
        return {"ok": False, "errors": [f"Missing manifest: {manifest_path}"], "warnings": []}

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    # 1. Verify strategy SHA-256 integrity
    sha_map = manifest.get("strategy_sha256") or {}
    for slot, expected_sha in sha_map.items():
        path = STRATEGIES / f"{slot}.py"
        if not path.is_file():
            errors.append(f"Strategy file missing: {path}")
            continue
        actual = sha256_file(path)
        if actual != expected_sha:
            errors.append(f"SHA-256 mismatch for {slot}: expected {expected_sha}, got {actual}")

    # 2. Audit module JSONs
    module_files = {
        "M1": out_dir / "01_baseline_and_tactics/summary.json",
        "M2": out_dir / "02_round_robin_and_finals/league_summary.json",
        "M3": out_dir / "03_tier_ladder/ladder_summary.json",
        "M4": out_dir / "04_knockout_cup/knockout_summary.json",
        "M5": out_dir / "05_faction_derby/derby_summary.json",
        "M6": out_dir / "06_boss_and_mirror/stress_summary.json",
        "M7": out_dir / "07_time_and_handicap/variants_summary.json",
    }
    total_games = 0
    total_errors = 0
    total_hard_timeouts = 0
    checked_modules: list[str] = []

    for mod in manifest.get("modules", []):
        fp = module_files.get(mod)
        if not fp or not fp.is_file():
            errors.append(f"Missing output for module {mod}: {fp}")
            continue
        checked_modules.append(mod)
        data = json.loads(fp.read_text(encoding="utf-8"))
        games = list(data.get("games", [])) + list(data.get("finals_games", []))
        total_games += len(games)
        for g in games:
            for side_key in ("red_stats", "black_stats"):
                st = g.get(side_key) or {}
                total_errors += int(st.get("errors", 0))
                total_hard_timeouts += int(st.get("hard_timeouts", 0))
        # Check color mirror symmetry for M2 round-robin
        if mod == "M2":
            rr_games = data.get("games", [])
            pair_counts: Counter[tuple[str, str]] = Counter()
            for g in rr_games:
                pair_counts[(g["red"], g["black"])] += 1
            for (r, b), cnt in pair_counts.items():
                if pair_counts[(b, r)] != cnt:
                    errors.append(f"M2 color asymmetry between {r} and {b}: {cnt} vs {pair_counts[(b, r)]}")
            # Verify highlights exist on disk
            for hl in data.get("highlights", []):
                hp = ROOT / hl["path"]
                if not hp.is_file():
                    errors.append(f"Missing highlight JSONL: {hl['path']}")

    if total_errors > 0 or total_hard_timeouts > 0:
        warnings.append(f"Non-zero runtime anomalies: errors={total_errors}, hard_timeouts={total_hard_timeouts}")

    summary_path = out_dir / "master_summary.json"
    if not summary_path.is_file():
        errors.append(f"Missing master_summary.json in {out_dir}")
    else:
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        if not summary.get("available") or not summary.get("leaderboard"):
            errors.append("master_summary.json missing available=true or leaderboard")

    return {
        "ok": len(errors) == 0,
        "out_dir": str(out_dir),
        "preset": manifest.get("preset"),
        "checked_modules": checked_modules,
        "strategies_verified": len(sha_map),
        "total_games_audited": total_games,
        "runtime_errors": total_errors,
        "runtime_hard_timeouts": total_hard_timeouts,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify Xiangqi multi-format tournament artifacts.")
    parser.add_argument("--out-dir", required=True, help="Tournament output directory to audit")
    args = parser.parse_args()
    report = audit_tournament(Path(args.out_dir))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
