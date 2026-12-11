#!/usr/bin/env python3
"""Render 1080p publication-grade Chinese charts from Xiangqi tournament results."""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CJK_CANDIDATES = [
    "/usr/share/fonts/google-noto-sans-cjk-vf-fonts/NotoSansCJK-VF.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
]


def setup_style() -> None:
    for fp in CJK_CANDIDATES:
        if Path(fp).is_file():
            font_manager.fontManager.addfont(fp)
            prop = font_manager.FontProperties(fname=fp)
            plt.rcParams["font.sans-serif"] = [prop.get_name(), "DejaVu Sans"]
            break
    else:
        plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "WenQuanYi Zen Hei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.facecolor"] = "#140f0b"
    plt.rcParams["axes.facecolor"] = "#1d1510"
    plt.rcParams["text.color"] = "#f5ead6"
    plt.rcParams["axes.labelcolor"] = "#f5ead6"
    plt.rcParams["xtick.color"] = "#d8c7ab"
    plt.rcParams["ytick.color"] = "#f5ead6"
    plt.rcParams["axes.edgecolor"] = "#4a3829"


def plot_elo_forest(leaderboard: list[dict[str, Any]], out_path: Path) -> None:
    rows = list(reversed(leaderboard))
    names = [r["strategy_id"] for r in rows]
    elos = [r["elo"] for r in rows]
    lows = [max(0.0, r["elo"] - r.get("ci95_low", r["elo"])) for r in rows]
    highs = [max(0.0, r.get("ci95_high", r["elo"]) - r["elo"]) for r in rows]
    colors = [
        "#c9372c" if "overseas" in (r.get("tags") or []) else (
            "#d4a853" if "domestic" in (r.get("tags") or []) else "#7a8b99"
        )
        for r in rows
    ]
    fig, ax = plt.subplots(figsize=(16, 9), dpi=120)
    y = list(range(len(names)))
    ax.barh(y, elos, color=colors, alpha=0.85, height=0.62, edgecolor="#f5ead6", linewidth=0.4)
    ax.errorbar(elos, y, xerr=[lows, highs], fmt="none", ecolor="#f5ead6", elinewidth=1.4, capsize=4)
    ax.axvline(1500, color="#9e8b70", linestyle="--", linewidth=1.1, alpha=0.8)
    for yi, r in zip(y, rows, strict=True):
        ax.text(r["elo"] + max(highs[yi], 12) + 8, yi, f"{r['elo']}  ({r['score_rate']*100:.1f}%)",
                va="center", fontsize=10, color="#f5ead6", fontweight="bold")
    ax.set_yticks(y)
    ax.set_yticklabels(names, fontsize=11)
    ax.set_xlabel("Elo 评分（含 Bootstrap 95% 置信区间）", fontsize=12)
    ax.set_title("master_象弈坊 · 大模型中国象棋锦标赛 Elo 总榜", fontsize=18, fontweight="bold", pad=16)
    min_elo = min(elos) - 120 if elos else 1200
    max_elo = max(elos) + 220 if elos else 1800
    ax.set_xlim(min_elo, max_elo)
    ax.grid(axis="x", linestyle=":", alpha=0.25, color="#d4a853")
    fig.tight_layout()
    fig.savefig(out_path, dpi=120)
    plt.close(fig)


def plot_h2h_heatmap(leaderboard: list[dict[str, Any]], h2h: dict[str, Any], out_path: Path) -> None:
    names = [r["strategy_id"] for r in leaderboard]
    n = len(names)
    if n < 2:
        return
    grid = [[0.5 for _ in range(n)] for _ in range(n)]
    for i, a in enumerate(names):
        for j, b in enumerate(names):
            if i == j:
                grid[i][j] = float("nan")
                continue
            cell = (h2h.get(a) or {}).get(b) or {}
            w, d, l_cnt = cell.get("wins", 0), cell.get("draws", 0), cell.get("losses", 0)
            tot = w + d + l_cnt
            grid[i][j] = (w + 0.5 * d) / tot if tot else 0.5
    fig, ax = plt.subplots(figsize=(16, 9), dpi=120)
    im = ax.imshow(grid, cmap="RdYlGn", vmin=0.0, vmax=1.0, aspect="auto")
    ax.set_xticks(range(n))
    ax.set_yticks(range(n))
    ax.set_xticklabels(names, rotation=35, ha="right", fontsize=9)
    ax.set_yticklabels(names, fontsize=9)
    for i in range(n):
        for j in range(n):
            if i != j:
                ax.text(j, i, f"{grid[i][j]*100:.0f}%", ha="center", va="center",
                        fontsize=8, color="#140f0b", fontweight="bold")
    cbar = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    cbar.set_label("行选手对列选手得分率", color="#f5ead6")
    ax.set_title("master_象弈坊 · 直接交锋 H2H 得分率矩阵", fontsize=17, fontweight="bold", pad=14)
    fig.tight_layout()
    fig.savefig(out_path, dpi=120)
    plt.close(fig)


def plot_time_sensitivity(m7_data: dict[str, Any], out_path: Path) -> None:
    sens = m7_data.get("time_sensitivity") or {}
    budgets = m7_data.get("budgets_ms") or []
    if not sens or not budgets:
        return
    fig, ax = plt.subplots(figsize=(16, 9), dpi=120)
    x = list(range(len(budgets)))
    palette = ["#d4a853", "#c9372c", "#4aa3a2", "#8cb369", "#b5838d"]
    for idx, (model, vals) in enumerate(sens.items()):
        y = [vals.get(f"{b}ms", 0.0) * 100 for b in budgets]
        ax.plot(x, y, marker="o", linewidth=2.6, markersize=8, label=model, color=palette[idx % len(palette)])
    ax.set_xticks(x)
    ax.set_xticklabels([f"{b} ms" for b in budgets], fontsize=12)
    ax.set_ylabel("对阵 baseline_ab_d3 得分率 (%)", fontsize=12)
    ax.set_ylim(0, 105)
    ax.set_title("M7 时间预算灵敏度曲线（迭代加深算力扩展性）", fontsize=17, fontweight="bold", pad=14)
    ax.grid(True, linestyle=":", alpha=0.3, color="#d4a853")
    ax.legend(facecolor="#1d1510", edgecolor="#4a3829", fontsize=11)
    fig.tight_layout()
    fig.savefig(out_path, dpi=120)
    plt.close(fig)


def plot_latency_vs_score(leaderboard: list[dict[str, Any]], out_path: Path) -> None:
    fig, ax = plt.subplots(figsize=(16, 9), dpi=120)
    for r in leaderboard:
        col = "#c9372c" if "overseas" in (r.get("tags") or []) else (
            "#d4a853" if "domestic" in (r.get("tags") or []) else "#7a8b99"
        )
        ax.scatter(r["avg_ms"], r["score_rate"] * 100, s=160, color=col, edgecolors="#f5ead6", linewidth=1.2)
        ax.annotate(r["strategy_id"], (r["avg_ms"], r["score_rate"] * 100),
                    xytext=(6, 4), textcoords="offset points", fontsize=9, color="#f5ead6")
    ax.set_xlabel("平均单步耗时 (ms)", fontsize=12)
    ax.set_ylabel("综合得分率 (%)", fontsize=12)
    ax.set_title("算力预算利用率 vs 综合得分率（为什么早停模型吃亏？）", fontsize=17, fontweight="bold", pad=14)
    ax.grid(True, linestyle=":", alpha=0.3, color="#d4a853")
    fig.tight_layout()
    fig.savefig(out_path, dpi=120)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate 1080p tournament charts.")
    parser.add_argument("--out-dir", required=True, help="Tournament output directory")
    parser.add_argument("--sync-video-ref", action="store_true",
                        help="Copy generated charts to ref/charts/ for video pipeline")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    summary = json.loads((out_dir / "master_summary.json").read_text(encoding="utf-8"))
    charts_dir = out_dir / "charts"
    charts_dir.mkdir(parents=True, exist_ok=True)
    setup_style()

    generated: list[Path] = []
    lb = summary.get("leaderboard") or []
    if lb:
        p1 = charts_dir / "01_elo_leaderboard.png"
        plot_elo_forest(lb, p1)
        generated.append(p1)

        p4 = charts_dir / "04_latency_vs_score.png"
        plot_latency_vs_score(lb, p4)
        generated.append(p4)

    h2h = summary.get("h2h_matrix") or {}
    if lb and h2h:
        p2 = charts_dir / "02_h2h_heatmap.png"
        plot_h2h_heatmap(lb, h2h, p2)
        generated.append(p2)

    m7_path = out_dir / "07_time_and_handicap/variants_summary.json"
    if m7_path.is_file():
        p3 = charts_dir / "03_time_sensitivity.png"
        plot_time_sensitivity(json.loads(m7_path.read_text(encoding="utf-8")), p3)
        generated.append(p3)

    if args.sync_video_ref:
        ref_charts = ROOT / "ref/charts"
        ref_charts.mkdir(parents=True, exist_ok=True)
        for fp in generated:
            shutil.copy2(fp, ref_charts / fp.name)

    print(json.dumps({"charts": [str(p) for p in generated]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
