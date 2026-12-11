#!/usr/bin/env python3
"""Strict integrity & anti-shortcut verifier for Sichuan Multi-Format Tournament outputs."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from majiang.analytics.recorder import ReplayRecorder


def _load_json(path: Path) -> dict:
    if not path.exists():
        raise AssertionError(f"Missing required artifact: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def verify(output_dir: Path, highlights_dir: Path, preset: str) -> None:
    checks_passed = 0

    def ok(msg: str) -> None:
        nonlocal checks_passed
        checks_passed += 1
        print(f"  [PASS] {msg}")

    # 1. Manifest & strategy SHA-256 integrity
    manifest = _load_json(output_dir / "manifest.json")
    assert manifest["preset"] == preset, f"Preset mismatch: {manifest['preset']} != {preset}"
    assert manifest["global_health"]["errors"] == 0, f"Non-zero errors: {manifest['global_health']}"
    strat_dir = REPO_ROOT / "strategies" / "sichuan_v1"
    live_hashes = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(strat_dir.glob("*.py"))
    }
    assert len(live_hashes) == 13
    assert manifest["strategy_sha256"] == live_hashes, "Strategy SHA-256 mismatch!"
    ok("Manifest + 13 strategy SHA-256 hashes verified (0 errors)")

    # 2. MASTER_REPORT.md must be a genuine full markdown report
    master_md = (output_dir / "MASTER_REPORT.md").read_text(encoding="utf-8")
    assert len(master_md) > 4000, f"MASTER_REPORT.md too short ({len(master_md)} bytes)"
    for marker in ("全赛制冠军总览", "Meta Shift", "PG(2,3)", "天梯升降级", "末位淘汰大逃杀", "筹码半庄"):
        assert marker in master_md, f"MASTER_REPORT.md missing section marker: {marker}"
    ok(f"MASTER_REPORT.md verified ({len(master_md):,} bytes)")

    # 3. Module 1: Baseline
    b_sum = _load_json(output_dir / "01_baseline" / "summary.json")
    assert len(b_sum["leaderboard"]) == 13
    sample_b = _load_json(output_dir / "01_baseline" / "model_00_claude_fable_5_2.json")
    assert sample_b["mode"] == "duplicate_4rot_6order"
    ok(f"01_baseline verified ({b_sum['total_rounds']:,} rounds, 6-order balance)")

    # 4. Module 2: PG(2,3) + Dynamic Finals + H2H + 8D CSV
    pg_sum = _load_json(output_dir / "02_pg23_and_finals" / "league_summary.json")
    h2h = _load_json(output_dir / "02_pg23_and_finals" / "h2h_matrix.json")
    finals = _load_json(output_dir / "02_pg23_and_finals" / "finals.json")
    assert len(pg_sum["ranking"]) == 13
    assert len(h2h) == 13 and all(len(v) == 12 for v in h2h.values())
    assert finals["seats"] == pg_sum["top4"], (
        f"Finals seats {finals['seats']} != PG(2,3) Top 4 {pg_sum['top4']}"
    )
    with (output_dir / "02_pg23_and_finals" / "radar_8d.csv").open("r", encoding="utf-8") as f:
        csv_rows = list(csv.DictReader(f))
    assert len(csv_rows) == 13
    assert "avg_win_turn" in csv_rows[0] and "big_fan_rate" in csv_rows[0]
    ok(
        f"02_pg23_and_finals verified (league={pg_sum['total_rounds']:,}, "
        f"finals={finals['total_rounds']:,}, top4={finals['seats']}, H2H=13x12, radar_8d=13)"
    )

    # 5. Module 3: 16-Player 6-Round Tier Ladder
    lad = _load_json(output_dir / "03_tier_ladder" / "ladder_summary.json")
    assert lad["participants"] == 16 and lad["num_rounds"] == 6
    assert len(lad["round_history"]) == 6
    assert len(lad["standings"]) == 16
    assert all(len(x["tier_history"]) == 6 for x in lad["standings"])
    ok(f"03_tier_ladder verified (16 players x 6 rounds = {lad['total_rounds']:,} rounds)")

    # 6. Module 4: 4-Round Survival Royale
    surv = _load_json(output_dir / "04_survival_royale" / "survival_summary.json")
    assert len(surv["rounds"]["round_1_13_to_10"]["eliminated"]) == 3
    assert len(surv["rounds"]["round_2_10_to_8"]["eliminated"]) == 2
    assert len(surv["rounds"]["round_3_8_to_4"]["eliminated"]) == 4
    assert len(surv["rounds"]["round_4_finals"]["leaderboard"]) == 4
    ok(f"04_survival_royale verified (13->10->8->4->1, {surv['total_rounds']:,} rounds)")

    # 7. Module 5: Faction & Family Derbies
    derby = _load_json(output_dir / "05_faction_derby" / "derby_summary.json")
    assert len(derby["tables"]) == 6
    assert "paired_test_overseas_minus_domestic" in derby["faction_2v2_battle"]
    ok(f"05_faction_derby verified (6 tables, {derby['total_rounds']:,} rounds)")

    # 8. Module 6: Boss Gauntlet (against actual PG(2,3) #1) + 4-Copy Mirror DNA
    boss = _load_json(output_dir / "06_stress_and_mirror" / "boss_gauntlet.json")
    mirror = _load_json(output_dir / "06_stress_and_mirror" / "mirror_dna.json")
    assert boss["boss_model"] == pg_sum["champion"], (
        f"Boss {boss['boss_model']} != PG(2,3) #1 {pg_sum['champion']}"
    )
    assert len(boss["leaderboard"]) == 12
    assert len(mirror["dna_profiles"]) == 13
    ok(
        f"06_stress_and_mirror verified (boss={boss['boss_model']}, "
        f"boss={boss['total_rounds']:,}, mirror={mirror['total_rounds']:,})"
    )

    # 9. Module 7: Rule-Shift Variants + Bankroll Hanchan Survival
    unc = _load_json(output_dir / "07_variants_and_bankroll" / "uncapped.json")
    unc_c = _load_json(output_dir / "07_variants_and_bankroll" / "uncapped_challenger.json")
    sw = _load_json(output_dir / "07_variants_and_bankroll" / "single_win.json")
    bk = _load_json(output_dir / "07_variants_and_bankroll" / "bankroll_hanchan.json")
    assert unc["effective_rule_options"]["max_fan"] == 0, "Uncapped did not apply max_fan=0!"
    assert unc["effective_rule_options"]["dian_gang_points"] == 4
    assert unc_c["effective_rule_options"]["max_fan"] == 0
    assert sw["effective_rule_options"]["blood_battle_mode"] == "single_win"
    assert len(bk["leaderboard"]) == 4
    for fld in ("first_rate", "top2_rate", "fourth_rate", "bust_rate", "avg_final_chips", "avg_max_drawdown"):
        assert fld in bk["leaderboard"][0], f"Bankroll missing {fld}"
    ok(
        f"07_variants_and_bankroll verified (max_fan=0, single_win, bankroll={bk['total_hanchans']} hanchans)"
    )

    # 10. Top 10 Finals Highlight Replays (REAL event-sourced JSONL)
    hl_idx = _load_json(highlights_dir / "index.json")
    assert hl_idx["count"] == 10 and len(hl_idx["highlights"]) == 10
    for item in hl_idx["highlights"]:
        fp = highlights_dir / item["filename"]
        loaded = ReplayRecorder.load(fp)
        assert loaded["total_events"] >= 20, f"Fake/tiny replay {fp}: {loaded['total_events']} events"
        assert loaded["header"].get("rule_id") == "sichuan_blood"
        assert len(loaded["settlements"]) == 1
    ok(f"Top 10 Finals highlights verified (all 10 real replays load with >=20 events)")

    print(f"\nALL {checks_passed} INTEGRITY CHECKS PASSED! Total rounds={manifest['total_rounds']:,}")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--output-dir", required=True)
    p.add_argument("--highlights-dir", required=True)
    p.add_argument("--preset", choices=["fast", "standard"], default="standard")
    args = p.parse_args()
    verify(Path(args.output_dir), Path(args.highlights_dir), args.preset)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
