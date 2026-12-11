#!/usr/bin/env python3
"""
Generate 8 publication-grade LIGHT-THEME analytical PNG charts (1 Executive Summary Infographic +
7 deep-dive charts) in bold, high-contrast editorial style with explicit Chinese metric explanations
and built-in per-chart conclusion callout boxes.

Output directory: research/runs/batch_sim_v2/_charts/
"""

import json
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib as mpl
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.font_manager as fm
from matplotlib.ticker import FuncFormatter

ROOT = Path(__file__).resolve().parents[1]
ANALYTICS_DIR = ROOT / "runs/batch_sim_v2/_analytics"
M2_DIR = ROOT / "runs/mass_sim/M2_elo_ladder"
BATCH_DIR = ROOT / "runs/batch_sim_v2"
OUT_DIR = ROOT / "runs/batch_sim_v2/_charts"
FONT_CACHE_DIR = Path(__file__).resolve().parent / ".font_cache"
OUT_DIR.mkdir(parents=True, exist_ok=True)

# Register static Medium (550) & Bold (750) Noto Sans CJK SC fonts (avoids matplotlib VF weight=100 thin bug)
for font_file in ("NotoSansSCStatic-Medium.otf", "NotoSansSCStatic-Bold.otf"):
    fp = FONT_CACHE_DIR / font_file
    if fp.exists():
        fm.fontManager.addfont(str(fp))

# Light Editorial Palette (crisp high-contrast ink on white/off-white)
BG = "#F8FAFC"
PANEL = "#FFFFFF"
BORDER = "#CBD5E1"
GRID = "#E2E8F0"
TEXT = "#0F172A"
SUBTEXT = "#1E293B"
MUTED = "#334155"
ACCENT = "#0284C7"
GOLD = "#D97706"
RED = "#DC2626"
GREEN = "#059669"
BOX_BG = "#F1F5F9"

FAMILY_COLORS = {
    "Gemini": "#7E22CE",
    "GPT": "#059669",
    "Claude": "#EA580C",
    "DeepSeek": "#2563EB",
    "Doubao": "#0891B2",
    "Kimi": "#CA8A04",
    "GLM": "#DB2777",
    "Qwen": "#65A30D",
    "MiniMax": "#E11D48",
    "Other": "#475569",
}

mpl.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Noto Sans SC Static", "FandolHei", "LXGW WenKai", "DejaVu Sans"],
    "font.weight": "bold",
    "axes.titleweight": "bold",
    "axes.labelweight": "bold",
    "axes.unicode_minus": False,
    "figure.facecolor": BG,
    "axes.facecolor": PANEL,
    "axes.edgecolor": BORDER,
    "axes.labelcolor": TEXT,
    "axes.titlecolor": TEXT,
    "xtick.color": SUBTEXT,
    "ytick.color": TEXT,
    "text.color": TEXT,
    "grid.color": GRID,
    "grid.alpha": 0.9,
    "grid.linestyle": "--",
    "savefig.facecolor": BG,
    "savefig.edgecolor": BG,
    "savefig.dpi": 200,
})


def style_ax(ax, grid_axis="x"):
    ax.set_facecolor(PANEL)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#64748B")
        ax.spines[sp].set_linewidth(1.2)
    ax.tick_params(axis="both", labelsize=9.5, width=1.1)
    if grid_axis:
        ax.grid(True, axis=grid_axis, linewidth=0.9, alpha=0.85)
        ax.set_axisbelow(True)


def add_header_and_conclusion(fig, title, subtitle, guide, conclusions, accent_color=ACCENT):
    # Top title + subtitle + explicit reading guide
    fig.text(0.035, 0.956, title, fontsize=18.0, fontweight="bold", color=TEXT)
    fig.text(0.035, 0.922, subtitle, fontsize=10.6, color=SUBTEXT, fontweight="normal")
    fig.text(
        0.035, 0.890, f"读图与口径说明：{guide}",
        fontsize=9.3, color=SUBTEXT, fontweight="normal",
        bbox=dict(boxstyle="round,pad=0.34", facecolor="#EEF2F7", edgecolor="#94A3B8", lw=1.0),
    )

    # Bottom Conclusion Callout Card
    box_x, box_y, box_w, box_h = 0.035, 0.033, 0.93, 0.115
    bg_rect = mpatches.FancyBboxPatch(
        (box_x, box_y), box_w, box_h,
        boxstyle="round,pad=0.006,rounding_size=0.01",
        transform=fig.transFigure, facecolor=BOX_BG, edgecolor="#94A3B8", linewidth=1.1, zorder=10,
    )
    bar_rect = mpatches.Rectangle(
        (box_x, box_y), 0.0065, box_h,
        transform=fig.transFigure, facecolor=accent_color, edgecolor="none", zorder=11,
    )
    fig.patches.extend([bg_rect, bar_rect])

    fig.text(box_x + 0.016, box_y + box_h - 0.024, "核心结论", fontsize=11.0, fontweight="bold", color=accent_color, zorder=12)
    y_cursor = box_y + box_h - 0.052
    step = 0.0285 if len(conclusions) <= 3 else 0.022
    for line in conclusions:
        fig.text(box_x + 0.016, y_cursor, f"•  {line}", fontsize=9.4, fontweight="normal", color=TEXT, zorder=12)
        y_cursor -= step

    fig.text(
        0.965, 0.008,
        "数据来源：Tank Trouble AI Arena 全量无头模拟（28 组 1,115 届 / 48,515 小局 + M2 无偏置天梯 1,386 场）",
        fontsize=8.3, color=MUTED, fontweight="normal", ha="right",
    )


def save_fig(fig, name):
    path = OUT_DIR / name
    fig.savefig(path, dpi=200)
    plt.close(fig)
    print(f"[CHART] Saved -> {path}")


# Load data
suite_df = pd.read_csv(ANALYTICS_DIR / "suite_summary.csv")
cross_df = pd.read_csv(ANALYTICS_DIR / "cross_format_matrix.csv")
f4_df = pd.read_csv(ANALYTICS_DIR / "f4_causal_mirror.csv")
weapon_df = pd.read_csv(ANALYTICS_DIR / "weapon_efficiency.csv")
map_df = pd.read_csv(ANALYTICS_DIR / "map_cell_sensitivity.csv")
pareto_df = pd.read_csv(ANALYTICS_DIR / "pareto_frontier.csv")
seat_data = json.loads((ANALYTICS_DIR / "seat_fairness.json").read_text(encoding="utf-8"))
m2_comb = pd.DataFrame(json.loads((M2_DIR / "combined_v1_vs_v2_leaderboard.json").read_text(encoding="utf-8")))


# ==============================================================================
# Chart 00: Executive Summary Infographic (Single Most Intuitive Overview)
# ==============================================================================
def chart_00_executive_summary():
    fig = plt.figure(figsize=(18.2, 12.4), facecolor=BG)

    # Top Title & Subtitle
    fig.text(
        0.030, 0.955,
        "Tank Trouble 大模型竞技场｜全赛制大样本实测一图总览",
        fontsize=21.5, fontweight="bold", color=TEXT,
    )
    fig.text(
        0.030, 0.922,
        "19 款大模型 · 8 大赛制（F1–F8）· 28 组实验深度评测：谁是综合王者？规则升级如何改写格局？什么武器与赛制最值得看？",
        fontsize=11.0, fontweight="normal", color=SUBTEXT,
    )

    # Row 1: 5 KPI Cards
    kpis = [
        ("48,515 局", "28 组赛制 · 1,115 届大样本", "#0284C7"),
        ("160.7 小时", "等效实时模拟 · 0 报错", "#7E22CE"),
        ("Gemini Neon", "V1(2039) & V2(1975) 双代第1", "#059669"),
        ("97.5% 反相", "Gemini V1胜V2 vs GPT V2胜V1", "#DC2626"),
        ("p = 0.994", "500 场 4P 随机座次 100% 公平", "#D97706"),
    ]
    kpi_y, kpi_h, gap = 0.822, 0.080, 0.012
    kpi_w = (0.940 - 4 * gap) / 5
    for idx, (val, desc, col) in enumerate(kpis):
        kx = 0.030 + idx * (kpi_w + gap)
        card = mpatches.FancyBboxPatch(
            (kx, kpi_y), kpi_w, kpi_h,
            boxstyle="round,pad=0.004,rounding_size=0.009",
            transform=fig.transFigure, facecolor=PANEL, edgecolor=BORDER, linewidth=1.1, zorder=2,
        )
        top_bar = mpatches.Rectangle(
            (kx, kpi_y + kpi_h - 0.008), kpi_w, 0.008,
            transform=fig.transFigure, facecolor=col, edgecolor="none", zorder=3,
        )
        fig.patches.extend([card, top_bar])
        fig.text(kx + 0.012, kpi_y + 0.040, val, fontsize=15.5, fontweight="bold", color=col, zorder=4)
        fig.text(kx + 0.012, kpi_y + 0.013, desc, fontsize=8.8, fontweight="normal", color=SUBTEXT, zorder=4)

    def draw_card(x, y, w, h, title, accent):
        c = mpatches.FancyBboxPatch(
            (x, y), w, h,
            boxstyle="round,pad=0.004,rounding_size=0.010",
            transform=fig.transFigure, facecolor=PANEL, edgecolor=BORDER, linewidth=1.15, zorder=2,
        )
        pill = mpatches.Rectangle(
            (x + 0.010, y + h - 0.032), 0.0055, 0.022,
            transform=fig.transFigure, facecolor=accent, edgecolor="none", zorder=3,
        )
        fig.patches.extend([c, pill])
        fig.text(x + 0.021, y + h - 0.028, title, fontsize=11.8, fontweight="bold", color=TEXT, zorder=4)

    # ------------------------------------------------------------------
    # LEFT CARD: V2 Unbiased ELO Top 12 Leaderboard + V1->V2 Shifts
    # ------------------------------------------------------------------
    draw_card(0.030, 0.148, 0.468, 0.654, "一、PowerUp V2 无偏置实力天梯 Top 12（含较 V1 升降）", "#7E22CE")

    top12 = m2_comb[m2_comb["v2Elo"].notna()].sort_values("v2Elo", ascending=False).head(12).copy()
    top12 = top12.iloc[::-1].reset_index(drop=True)

    ax_l = fig.add_axes([0.130, 0.205, 0.228, 0.545], zorder=5)
    style_ax(ax_l, grid_axis="x")
    y_l = np.arange(len(top12))
    bar_cols = [FAMILY_COLORS.get(f, ACCENT) for f in top12["family"]]
    ax_l.barh(y_l, top12["v2Elo"], height=0.66, color=bar_cols, alpha=0.92, edgecolor="#FFFFFF", linewidth=0.8)
    ax_l.axvline(1500, color="#475569", linestyle=":", linewidth=1.4)
    ax_l.text(1508, len(top12) - 0.35, "均值 1500", fontsize=8.3, color="#475569", va="top", fontweight="bold")

    role_tags = {
        "Gemini Neon": "双代总王",
        "GPT Sol": "道具大赢家",
        "Gemini Carbon": "V1霸主",
        "GPT Astra": "40px窄图王",
        "DS Flash": "国产第1·0.48ms",
        "Doubao Turbo": "豆包V2族长",
        "Claude Opus": "道具掉队",
    }

    for i, r in top12.iterrows():
        v2 = r["v2Elo"]
        delta = r["eloDeltaV1ToV2"]
        rk_d = int(r["rankDeltaV1ToV2"])
        sign = "+" if delta >= 0 else ""
        rk_txt = f"+{rk_d}▲" if rk_d > 0 else (f"{rk_d}▼" if rk_d < 0 else "持平")
        d_col = GREEN if delta > 30 else (RED if delta < -30 else MUTED)
        ax_l.text(
            v2 + 16, i, f"{v2:.0f}", va="center", ha="left", fontsize=9.6, fontweight="bold", color=TEXT,
            bbox=dict(facecolor="#FFFFFF", edgecolor="none", pad=0.6, alpha=0.88), zorder=6,
        )
        # Delta + concise badge to the right of the plot
        ax_l.text(2115, i, f"{sign}{delta:.0f} ({rk_txt})", va="center", ha="left", fontsize=8.9, fontweight="bold", color=d_col)
        tag = role_tags.get(r["label"])
        if tag:
            ax_l.text(
                2455, i, tag, va="center", ha="left", fontsize=8.0, fontweight="bold",
                color=FAMILY_COLORS.get(r["family"], ACCENT),
                bbox=dict(boxstyle="round,pad=0.20", facecolor="#F8FAFC", edgecolor=FAMILY_COLORS.get(r["family"], BORDER), lw=0.9),
            )

    ax_l.set_yticks(y_l)
    ax_l.set_yticklabels([f"#{int(r['v2Rank'])} {r['label']}" for _, r in top12.iterrows()], fontsize=9.6, fontweight="bold")
    ax_l.set_xlim(1100, 2100)
    ax_l.set_ylim(-0.65, len(top12) - 0.25)
    ax_l.set_xlabel("M2 无偏置 V2 ELO 评分（右侧为较 V1 纯枪法的得分与排名变化）", fontsize=9.0, labelpad=6)

    fig.text(
        0.042, 0.160,
        "阵营色标：紫=Gemini · 绿=GPT · 蓝=DeepSeek · 青=Doubao · 橙=Claude · 黄=Kimi（共17款V2模型入榜，此处列Top 12）",
        fontsize=8.2, fontweight="normal", color=MUTED, zorder=5,
    )

    # ------------------------------------------------------------------
    # RIGHT TOP CARD: F4 Causal Mirror Flip (S14 vs S15)
    # ------------------------------------------------------------------
    draw_card(0.512, 0.588, 0.458, 0.214, "二、最反直觉发现：规则升级产生「同题反相」（F4 镜像）", "#DC2626")

    ax_r1 = fig.add_axes([0.625, 0.604, 0.198, 0.114], zorder=5)
    style_ax(ax_r1, grid_axis="x")
    y_f4 = np.array([1, 0])
    h_f4 = 0.35
    s14 = f4_df[f4_df["suiteId"] == "S14"].iloc[0]
    s15 = f4_df[f4_df["suiteId"] == "S15"].iloc[0]
    v1_vals = [s14["v1FactionWinRate"] * 100, s15["v1FactionWinRate"] * 100]
    v2_vals = [s14["v2FactionWinRate"] * 100, s15["v2FactionWinRate"] * 100]

    ax_r1.barh(y_f4 + h_f4 / 2, v1_vals, h_f4, color="#9333EA", label="V1 纯枪法")
    ax_r1.barh(y_f4 - h_f4 / 2, v2_vals, h_f4, color="#10B981", label="V2 道具版")
    for yi, v1v, v2v in zip(y_f4, v1_vals, v2_vals):
        ax_r1.text(v1v + 2.0, yi + h_f4 / 2, f"{v1v:.1f}%", va="center", ha="left", fontsize=9.0, fontweight="bold", color="#6B21A8")
        ax_r1.text(v2v + 2.0, yi - h_f4 / 2, f"{v2v:.1f}%", va="center", ha="left", fontsize=9.0, fontweight="bold", color="#047857")

    ax_r1.set_yticks(y_f4)
    ax_r1.set_yticklabels(["S14 Gemini 镜像\n(V1 vs V2, n=40)", "S15 GPT 镜像\n(V1 vs V2, n=40)"], fontsize=9.0, fontweight="bold")
    ax_r1.set_xlim(0, 122)
    ax_r1.set_xticks([0, 50, 100])
    ax_r1.set_xticklabels(["0%", "50%", "100%"], fontsize=8.5)
    ax_r1.legend(loc="lower center", bbox_to_anchor=(0.48, 1.04), ncol=2, frameon=False, fontsize=8.6)

    # Callout explanations to the right of ax_r1
    fig.text(
        0.836, 0.692,
        "Gemini V1 横扫 V2\nV2 自杀率翻倍\n11.5% → 23.2%",
        fontsize=8.6, fontweight="bold", color="#6B21A8", va="center",
        bbox=dict(boxstyle="round,pad=0.32", facecolor="#F3E8FF", edgecolor="#9333EA", lw=1.0), zorder=6,
    )
    fig.text(
        0.836, 0.626,
        "GPT V2 反杀 V1\n击杀暴涨 2.2×\n耗时骤降 3–17×",
        fontsize=8.6, fontweight="bold", color="#065F46", va="center",
        bbox=dict(boxstyle="round,pad=0.32", facecolor="#D1FAE5", edgecolor="#059669", lw=1.0), zorder=6,
    )

    # ------------------------------------------------------------------
    # RIGHT MID CARD: Weapon Lethality vs Suicide (15,948 shots)
    # ------------------------------------------------------------------
    draw_card(0.512, 0.362, 0.458, 0.210, "三、四大武器「击杀 vs 自杀」效率（共 15,948 发统计）", "#0284C7")

    ax_r2 = fig.add_axes([0.605, 0.378, 0.222, 0.118], zorder=5)
    style_ax(ax_r2, grid_axis="x")
    wdf = weapon_df.copy()
    wdf["order"] = wdf["weapon"].map({"laser": 3, "shotgun": 2, "homing": 1, "frag": 0})
    wdf = wdf.sort_values("order").reset_index(drop=True)
    wn = {"laser": "反射激光", "shotgun": "五连散弹", "homing": "追踪导弹", "frag": "子母破片"}
    wtag = {"laser": "44.1× 绝对死神", "shotgun": "4.15× 稳健中坚", "homing": "2.10× 高危双刃剑", "frag": "2.02× 高自毁"}
    yw = np.arange(len(wdf))
    hw = 0.36
    ax_r2.barh(yw + hw / 2, wdf["killPerShot"] * 100, hw, color="#0284C7", label="单发击杀率")
    ax_r2.barh(yw - hw / 2, wdf["suicidePerShot"] * 100, hw, color="#EF4444", label="单发自杀率")
    for i, r in wdf.iterrows():
        kp = r["killPerShot"] * 100
        sp = r["suicidePerShot"] * 100
        ax_r2.text(kp + 1.5, i + hw / 2, f"{kp:.1f}%", va="center", ha="left", fontsize=8.4, fontweight="bold", color="#0369A1")
        ax_r2.text(sp + 1.5, i - hw / 2, f"{sp:.1f}%", va="center", ha="left", fontsize=8.4, fontweight="bold", color=RED)
        is_l = r["weapon"] == "laser"
        ax_r2.text(
            102, i, wtag[r["weapon"]], va="center", ha="left", fontsize=8.6, fontweight="bold",
            color="#92400E" if is_l else SUBTEXT,
            bbox=dict(boxstyle="round,pad=0.22", facecolor="#FEF3C7" if is_l else "#F1F5F9", edgecolor=GOLD if is_l else BORDER, lw=0.9),
        )
    ax_r2.set_yticks(yw)
    ax_r2.set_yticklabels([wn[k] for k in wdf["weapon"]], fontsize=9.2, fontweight="bold")
    ax_r2.set_xlim(0, 96)
    ax_r2.set_xticks([0, 25, 50, 75])
    ax_r2.set_xticklabels(["0%", "25%", "50%", "75%"], fontsize=8.4)
    ax_r2.legend(loc="lower center", bbox_to_anchor=(0.48, 1.03), ncol=2, frameon=False, fontsize=8.6)

    # ------------------------------------------------------------------
    # RIGHT BOTTOM CARD: 2x2 Key Scenario Insights
    # ------------------------------------------------------------------
    draw_card(0.512, 0.148, 0.458, 0.198, "四、四大专项看点（直播选型 · 窄图 · 豆包 · 算力）", "#059669")

    tiles = [
        (0.524, 0.236, "#EFF6FF", "#0284C7", "直播最推荐赛制", "F2 定局存活(S04) 胶着 56.3% / 加赛 22%\nF1 复活赛(S02) 外卡逆袭夺冠 42.0%"),
        (0.748, 0.236, "#FFFBEB", "#D97706", "场景专精与通道规律", "40px 极窄图 GPT Astra 52.5% 夺冠压 Neon\n通道 40→120px 自杀单调降 18.8%→12.6%"),
        (0.524, 0.158, "#ECFEFF", "#0891B2", "豆包家族真实定位", "V2 内战 Turbo 夺冠 80–90% 全面称王\nF8 外战 82.5–85% 杀穿国产组进巅峰决赛"),
        (0.748, 0.158, "#ECFDF5", "#059669", "亚毫秒算力性价比前沿", "国产包揽 <0.5ms 前沿：Lite 0.18ms →\nKimi 0.21ms → DS Flash 0.48ms (1575)"),
    ]
    tw, th = 0.212, 0.068
    for tx, ty, tbg, tcol, ttitle, tbody in tiles:
        box = mpatches.FancyBboxPatch(
            (tx, ty), tw, th,
            boxstyle="round,pad=0.003,rounding_size=0.008",
            transform=fig.transFigure, facecolor=tbg, edgecolor=tcol, linewidth=1.05, zorder=4,
        )
        fig.patches.append(box)
        fig.text(tx + 0.008, ty + th - 0.019, ttitle, fontsize=9.2, fontweight="bold", color=tcol, zorder=5)
        fig.text(tx + 0.008, ty + 0.011, tbody, fontsize=8.1, fontweight="normal", color=TEXT, linespacing=1.35, zorder=5)

    # ------------------------------------------------------------------
    # BOTTOM SYNTHESIS BANNER
    # ------------------------------------------------------------------
    bx, by, bw, bh = 0.030, 0.024, 0.940, 0.108
    b_rect = mpatches.FancyBboxPatch(
        (bx, by), bw, bh,
        boxstyle="round,pad=0.005,rounding_size=0.010",
        transform=fig.transFigure, facecolor="#EEF2F7", edgecolor="#64748B", linewidth=1.2, zorder=4,
    )
    b_bar = mpatches.Rectangle(
        (bx, by), 0.007, bh,
        transform=fig.transFigure, facecolor="#0F172A", edgecolor="none", zorder=5,
    )
    fig.patches.extend([b_rect, b_bar])
    fig.text(bx + 0.017, by + bh - 0.024, "三句话看懂全部 48,515 局实测", fontsize=11.5, fontweight="bold", color="#0F172A", zorder=6)
    summary_lines = [
        "1. 谁最强？Gemini Neon 是唯一双世代全能王（V1 2039 / V2 1975，1v1 车轮战一穿五率 95%）；GPT Sol（1802）与 GPT Astra（+411 分逆袭、40px 窄图王）紧随其后，DeepSeek Flash（0.48ms / 1575）领跑国产阵营。",
        "2. 规则升级改变了什么？加道具并不是普惠红利：Gemini V2 因自杀率翻倍在同门镜像惨败给 V1（0:39），而 GPT V2 借重构实现 2.2 倍火力跃升反杀 V1（39:1）；Claude 全系因少捡道具大幅掉队。",
        "3. 什么最好看、最靠谱？武器中反射激光杀/自比高达 44.1× 堪称死神，追踪弹与破片则是 2× 级爆笑自毁双刃剑；F2 定局存活与 F1 复活赛最具直播悬念，且物理引擎 100% 座位公平（p=0.994）。",
    ]
    yc = by + bh - 0.049
    for sl in summary_lines:
        fig.text(bx + 0.017, yc, sl, fontsize=9.1, fontweight="normal", color=TEXT, zorder=6)
        yc -= 0.0245

    save_fig(fig, "00_executive_summary_infographic.png")


# ==============================================================================
# Chart 01: Classic V1 -> PowerUp V2 Unbiased ELO Shakeup
# ==============================================================================
def chart_01_elo_shakeup():
    df = m2_comb.copy()
    df["sort_elo"] = df["v2Elo"].fillna(df["v1Elo"] - 500)
    df = df.sort_values("sort_elo", ascending=True).reset_index(drop=True)

    fig, ax = plt.subplots(figsize=(14.0, 9.4))
    fig.subplots_adjust(left=0.145, right=0.84, top=0.845, bottom=0.215)
    style_ax(ax, grid_axis="x")

    y = np.arange(len(df))
    for i, row in df.iterrows():
        v1 = row["v1Elo"]
        v2 = row["v2Elo"]
        fam_col = FAMILY_COLORS.get(row["family"], MUTED)
        if pd.notna(v1) and pd.notna(v2):
            delta = v2 - v1
            line_col = GREEN if delta >= 0 else RED
            ax.plot([v1, v2], [i, i], color=line_col, linewidth=2.8, alpha=0.85, zorder=2)
            ax.scatter([v1], [i], color="#FFFFFF", edgecolor="#64748B", s=68, zorder=3, linewidth=1.6)
            ax.scatter([v2], [i], color=fam_col, edgecolor="#FFFFFF", s=115, zorder=4, linewidth=1.4)
            rk_d = int(row["rankDeltaV1ToV2"]) if pd.notna(row["rankDeltaV1ToV2"]) else 0
            rk_txt = f"+{rk_d}名▲" if rk_d > 0 else (f"{rk_d}名▼" if rk_d < 0 else "持平")
            sign = "+" if delta >= 0 else ""
            ax.text(
                2125, i, f"V2: {v2:.0f}  ({sign}{delta:.0f} / {rk_txt})",
                va="center", ha="left", fontsize=9.0,
                color=GREEN if delta > 30 else (RED if delta < -30 else SUBTEXT),
                fontweight="bold" if abs(delta) >= 150 else "normal",
            )
        elif pd.notna(v1):
            ax.scatter([v1], [i], color="#E2E8F0", edgecolor="#64748B", s=68, marker="D", zorder=3, linewidth=1.2)
            ax.text(2125, i, f"仅 V1: {v1:.0f}（V2 上游受阻）", va="center", ha="left", fontsize=8.8, color=MUTED)

    ax.axvline(1500, color=ACCENT, linestyle=":", linewidth=1.4, alpha=0.85)
    ax.text(1508, len(df) - 0.35, "天梯均值基准线 1500", fontsize=8.8, color=ACCENT, va="top", fontweight="bold")

    ax.set_yticks(y)
    ax.set_yticklabels(df["label"], fontsize=10, fontweight="bold")
    ax.set_xlim(1020, 2110)
    ax.set_ylim(-0.8, len(df) - 0.1)
    ax.set_xlabel("无偏置综合 ELO 评分（横轴越右战力越强；空心灰点 = Classic V1 纯枪法，彩色实心点 = PowerUp V2 道具赛）", fontsize=10, labelpad=8)

    handles = [
        plt.Line2D([0], [0], marker="o", color="none", markerfacecolor="#FFFFFF", markeredgecolor="#64748B", markeredgewidth=1.6, markersize=8, label="Classic V1 纯枪法 ELO"),
        plt.Line2D([0], [0], marker="o", color="none", markerfacecolor=ACCENT, markeredgecolor="#FFFFFF", markersize=9.5, label="PowerUp V2 道具赛 ELO（按阵营着色）"),
        plt.Line2D([0], [0], color=GREEN, lw=2.8, label="绿线：切入道具赛后 ELO 跃升"),
        plt.Line2D([0], [0], color=RED, lw=2.8, label="红线：切入道具赛后 ELO 下滑"),
    ]
    ax.legend(handles=handles, loc="lower right", frameon=True, facecolor=PANEL, edgecolor=BORDER, fontsize=8.8)

    add_header_and_conclusion(
        fig,
        "图 1｜Classic V1 → PowerUp V2 全模型无偏置 ELO 格局大洗牌",
        "规则从「纯枪法反弹」升级为「四武器道具混战」后，19 款大模型实力梯队发生剧烈重构",
        "基于 M2 全循环 1v1 + 4P 随机混编（V2 17 模 844 场 + V1 19 模 542 场，共 7,217 小局）；右侧括号标注「ELO 净变化 / 排名升降」。",
        [
            "双代总王稳固：Gemini Neon 在 V1（2039）与 V2（1975）均高居第 1，是唯一在纯枪法与道具战都无短板的六边形战士。",
            "道具赛最大赢家：GPT Astra（+411 分 / +10 名）、DeepSeek Flash（+286 分 / +7 名）、Doubao Turbo（+255 分 / +8 名）和 GPT Sol（+107 分 / 升至第 2）凭借积极抢点或低耗时策略强势逆袭。",
            "Claude 全系大幅掉队：Opus（-402 / -7 名）、Fable（-248 / -4 名）、Sonnet（-210 / -7 名）因在道具赛中极少主动拾取武器，从 V1 前五跌至中下游。",
        ],
        accent_color=GREEN,
    )
    save_fig(fig, "01_elo_v1_vs_v2_dumbbell.png")


# ==============================================================================
# Chart 02: F4 Causal Mirror Decomposition (S13 / S14 / S15)
# ==============================================================================
def chart_02_f4_causal_mirror():
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.8, 7.8), gridspec_kw={"width_ratios": [1.1, 1.0]})
    fig.subplots_adjust(left=0.065, right=0.96, top=0.79, bottom=0.24, wspace=0.26)

    labels = [
        "S13 经典跨代\nGemini V1 vs GPT V2\n(n=50 届)",
        "S14 镜像因果①\nGemini V1 vs Gemini V2\n(n=40 届)",
        "S15 镜像因果②\nGPT V1 vs GPT V2\n(n=40 届)",
    ]
    x = np.arange(len(labels))
    w = 0.34

    def wilson_err(k_arr, n_arr):
        z = 1.96
        lo, hi = [], []
        for k, n in zip(k_arr, n_arr):
            p = k / n
            d = 1 + z * z / n
            c = (p + z * z / (2 * n)) / d
            h = z * np.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / d
            lo.append(max(0, (p - max(0, c - h)) * 100))
            hi.append(max(0, (min(1, c + h) - p) * 100))
        return np.array([lo, hi])

    v1_pct = f4_df["v1FactionWinRate"].values * 100
    v2_pct = f4_df["v2FactionWinRate"].values * 100
    v1_err = wilson_err(f4_df["v1FactionWins"].values, f4_df["editions"].values)
    v2_err = wilson_err(f4_df["v2FactionWins"].values, f4_df["editions"].values)

    style_ax(ax1, grid_axis="y")
    b1 = ax1.bar(x - w / 2, v1_pct, w, color="#9333EA", edgecolor="#6B21A8", linewidth=1.0, label="V1 纯枪法阵营（不知道具协议）")
    b2 = ax1.bar(x + w / 2, v2_pct, w, color="#10B981", edgecolor="#047857", linewidth=1.0, label="V2 道具专家阵营（懂四武器协议）")
    ax1.errorbar(x - w / 2, v1_pct, yerr=v1_err, fmt="none", ecolor="#0F172A", elinewidth=1.5, capsize=4)
    ax1.errorbar(x + w / 2, v2_pct, yerr=v2_err, fmt="none", ecolor="#0F172A", elinewidth=1.5, capsize=4)

    for rect, val, e_hi in zip(b1, v1_pct, v1_err[1]):
        ax1.text(rect.get_x() + rect.get_width() / 2, min(110, val + e_hi + 2.2), f"{val:.1f}%", ha="center", va="bottom", fontsize=10, fontweight="bold", color="#6B21A8")
    for rect, val, e_hi in zip(b2, v2_pct, v2_err[1]):
        ax1.text(rect.get_x() + rect.get_width() / 2, min(110, val + e_hi + 2.2), f"{val:.1f}%", ha="center", va="bottom", fontsize=10, fontweight="bold", color="#047857")

    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=9.2, fontweight="bold")
    ax1.set_ylim(0, 124)
    ax1.set_ylabel("阵营夺冠胜率 (% ± 95% Wilson 置信区间)", fontsize=10)
    ax1.set_title("A. 阵营胜率：同家族镜像呈现 97.5% 反向极化", fontsize=11.5, fontweight="bold", pad=10)
    ax1.legend(loc="upper center", frameon=True, facecolor=PANEL, edgecolor=BORDER, fontsize=8.6, ncol=2)

    style_ax(ax2, grid_axis="y")
    s13 = f4_df[f4_df["suiteId"] == "S13"].iloc[0]
    s14 = f4_df[f4_df["suiteId"] == "S14"].iloc[0]
    s15 = f4_df[f4_df["suiteId"] == "S15"].iloc[0]
    suic_v1 = [s13["v1SuicideRate"] * 100, s14["v1SuicideRate"] * 100, s15["v1SuicideRate"] * 100]
    suic_v2 = [s13["v2SuicideRate"] * 100, s14["v2SuicideRate"] * 100, s15["v2SuicideRate"] * 100]
    kills_v1 = [s13["avgV1Kills"], s14["avgV1Kills"], s15["avgV1Kills"]]
    kills_v2 = [s13["avgV2Kills"], s14["avgV2Kills"], s15["avgV2Kills"]]

    r1 = ax2.bar(x - w / 2, suic_v1, w, color="#94A3B8", edgecolor="#475569", label="V1 阵营自杀率 (%)")
    r2 = ax2.bar(x + w / 2, suic_v2, w, color="#EF4444", edgecolor="#B91C1C", label="V2 阵营自杀率 (%)")
    for rect, val, kl in zip(r1, suic_v1, kills_v1):
        ax2.text(rect.get_x() + rect.get_width() / 2, val + 0.6, f"{val:.1f}%\n(均{kl:.1f}杀)", ha="center", va="bottom", fontsize=8.8, color=SUBTEXT, fontweight="bold")
    for rect, val, kl in zip(r2, suic_v2, kills_v2):
        ax2.text(rect.get_x() + rect.get_width() / 2, val + 0.6, f"{val:.1f}%\n(均{kl:.1f}杀)", ha="center", va="bottom", fontsize=8.8, color=RED, fontweight="bold")

    ax2.annotate(
        "Gemini V2 自杀率翻倍\n(+11.7pp，火力反降 35%)",
        xy=(1 + w / 2, suic_v2[1] + 4.5), xytext=(0.15, 29.0),
        arrowprops=dict(arrowstyle="->", color=GOLD, lw=1.8),
        fontsize=8.8, fontweight="bold", color="#92400E",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#FEF3C7", edgecolor=GOLD, lw=1.1),
    )
    ax2.annotate(
        "GPT V2 击杀暴涨 2.2×\n自杀率仅微增 +1.9pp",
        xy=(2 + w / 2, suic_v2[2] + 4.8), xytext=(1.55, 23.0),
        arrowprops=dict(arrowstyle="->", color=GREEN, lw=1.8),
        fontsize=8.8, fontweight="bold", color="#065F46",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#D1FAE5", edgecolor=GREEN, lw=1.1),
    )

    ax2.set_xticks(x)
    ax2.set_xticklabels(["S13\nGemini V1 vs GPT V2", "S14 镜像\nGemini V1 vs V2", "S15 镜像\nGPT V1 vs V2"], fontsize=9.2, fontweight="bold")
    ax2.set_ylim(0, 35)
    ax2.set_ylabel("阵营自杀率 (%) · 柱顶括号附场均击杀数", fontsize=10)
    ax2.set_title("B. 机制归因：自杀率恶化 vs 道具火力增益", fontsize=11.5, fontweight="bold", pad=10)
    ax2.legend(loc="upper left", frameon=True, facecolor=PANEL, edgecolor=BORDER, fontsize=8.6)

    add_header_and_conclusion(
        fig,
        "图 2｜「规则复杂度稀释效应」的严格因果拆解（F4 跨代镜像实验 S13–S15）",
        "全部在 PowerUp 道具场进行 2v2 阵营对抗，通过「同模型 V1 vs V2」严格剥离模型强弱与规则复杂度的混杂",
        "左图误差棒为 95% Wilson 置信区间；右图柱高为阵营总自杀率（自杀数/总阵亡数），柱顶括号内为单届场均阵营总击杀数。",
        [
            "Gemini 家族证实「复杂度稀释」：S14 同族镜像中 V1 纯枪法以 97.5%（39胜1平0负）碾压 V2；原因是引入四武器逻辑后 Gemini 自杀率翻倍（11.5%→23.2%），Carbon 单轮胜率从 46.3% 跌至 0%。",
            "GPT 家族呈现完全相反的正向跃升：S15 同族镜像中 V2 以 97.5%（39胜1负）反杀 V1；GPT V2 将决策耗时压缩 3–17 倍，场均击杀翻倍（27.4→60.5），且自杀率基本稳定（11.1%→13.0%）。",
            "方法论启示：增加规则与提示词复杂度并非对所有模型同向增益——对原版躲弹已近极限的策略（Gemini）会稀释基础精度，对原版受算力拖累的策略（GPT）则是架构重构红利。",
        ],
        accent_color="#7E22CE",
    )
    save_fig(fig, "02_f4_causal_mirror.png")


# ==============================================================================
# Chart 03: Cross-Format Model Specialization Heatmap
# ==============================================================================
def chart_03_cross_format_heatmap():
    cols = ["1v1_v2_wr", "4p_v2_surv_wr", "4p_v2_combat_wr", "4p_v1_classic_wr", "1v1_v1_wr", "narrow_40px_wr", "random_map_wr"]
    col_labels = ["V2 1v1\n单挑赛", "V2 4P\n存活分", "V2 4P\n战斗分", "V1 4P\n经典赛", "V1 1v1\n单挑赛", "40px\n极窄图", "随机多\n尺寸图"]

    df = cross_df[cross_df["v2Elo"].notna()].copy()
    df = df.sort_values("v2Elo", ascending=False).reset_index(drop=True)

    mat = np.full((len(df), len(cols)), np.nan)
    for r_i, row in df.iterrows():
        for c_i, col in enumerate(cols):
            val = row[col]
            if pd.notna(val) and str(val) != "":
                mat[r_i, c_i] = float(val) * 100.0

    fig, (ax, ax_elo) = plt.subplots(1, 2, figsize=(14.8, 9.6), gridspec_kw={"width_ratios": [3.5, 1.1]})
    fig.subplots_adjust(left=0.135, right=0.955, top=0.815, bottom=0.215, wspace=0.07)

    cmap = plt.cm.YlGnBu.copy()
    cmap.set_bad(color="#F1F5F9")
    im = ax.imshow(mat, cmap=cmap, aspect="auto", vmin=0, vmax=95)

    # Cell borders for crisp table feel
    ax.set_xticks(np.arange(-0.5, len(cols), 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(df), 1), minor=True)
    ax.grid(which="minor", color="#FFFFFF", linestyle="-", linewidth=1.2)
    ax.tick_params(which="minor", bottom=False, left=False)

    for r_i in range(mat.shape[0]):
        for c_i in range(mat.shape[1]):
            v = mat[r_i, c_i]
            if np.isnan(v):
                ax.text(c_i, r_i, "未参赛", ha="center", va="center", color="#94A3B8", fontsize=8.0)
            else:
                txt_col = "#FFFFFF" if v >= 52 else TEXT
                ax.text(c_i, r_i, f"{v:.1f}%", ha="center", va="center", color=txt_col, fontsize=9.2, fontweight="bold" if v >= 40 else "normal")

    ax.set_xticks(np.arange(len(col_labels)))
    ax.set_xticklabels(col_labels, fontsize=9.5, fontweight="bold", color=TEXT)
    ax.xaxis.tick_top()
    ax.set_yticks(np.arange(len(df)))
    ax.set_yticklabels(df["label"], fontsize=9.8, fontweight="bold")
    for sp in ax.spines.values():
        sp.set_color(BORDER)

    style_ax(ax_elo, grid_axis="x")
    y = np.arange(len(df))
    colors = [FAMILY_COLORS.get(f, ACCENT) for f in df["family"]]
    ax_elo.barh(y, df["v2Elo"], height=0.68, color=colors, alpha=0.9)
    ax_elo.invert_yaxis()
    ax_elo.set_ylim(len(df) - 0.5, -0.5)
    ax_elo.set_xlim(950, 2140)
    ax_elo.set_yticks([])
    ax_elo.set_xlabel("M2 V2 无偏置综合 ELO", fontsize=9.5)
    ax_elo.set_title("无偏置综合 ELO", fontsize=10.5, fontweight="bold", pad=14)
    for i, v in enumerate(df["v2Elo"]):
        ax_elo.text(v + 18, i, f"{v:.0f}", va="center", ha="left", fontsize=8.8, color=TEXT, fontweight="bold")

    cbar = fig.colorbar(im, ax=ax, orientation="horizontal", fraction=0.04, pad=0.04)
    cbar.set_label("实测单轮胜率 (Match Win Rate, %；颜色越深胜率越高)", color=SUBTEXT, fontsize=9.2)
    cbar.ax.tick_params(colors=SUBTEXT)

    add_header_and_conclusion(
        fig,
        "图 3｜全模型跨赛制专精能力热力矩阵（17 款 V2 模型 × 7 大实战场景）",
        "按 M2 无偏置 V2 ELO 降序排列，横向对比各模型在单挑、4P 混战、经典纯枪法与极端地图下的能力分化",
        "单元格数值为该模型在对应赛制池中的实测单轮胜率（获胜轮数/参战轮数）；灰底「未参赛」表示该模型未编入对应专项赛制阵容。",
        [
            "全能统治者：Gemini Neon 是唯一在 V2 单挑 (90.3%)、4P 存活 (68.2%)、4P 战斗 (67.0%)、V1 经典 (59.6%) 与随机多图 (45.0%) 全线领跑的模型。",
            "显著场景专精：GPT Astra 在 40px 极窄地狱图以 38.8% 单轮胜率反超 Neon (28.7%) 与 Sol (22.5%)；Gemini Carbon 统治 V1 经典 4P (69.7%) 与 1v1 (68.7%)，但在 V2 4P 战斗分跌至 18.7%。",
            "策略反差样本：Doubao Turbo 在豆包系 V2 1v1 单挑录得 91.3% 胜率、4P 存活 42.2%，展现极强低耗时生存韧性；DeepSeek Flash 在 4P 战斗分 (37.8%) 表现远好于 1v1 (17.1%)。",
        ],
        accent_color=ACCENT,
    )
    save_fig(fig, "03_cross_format_heatmap.png")


# ==============================================================================
# Chart 04: S01-S28 Champion Dominance (95% CI) & Suspense Quadrant
# ==============================================================================
def chart_04_formats_suspense():
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15.5, 9.6), gridspec_kw={"width_ratios": [1.3, 1.0]})
    fig.subplots_adjust(left=0.20, right=0.96, top=0.835, bottom=0.21, wspace=0.24)

    pick_ids = ["S01", "S02", "S03", "S04", "S05", "S06", "S07", "S08", "S09", "S10", "S11", "S12", "S16", "S17", "S19", "S21", "S23", "S27"]
    sub = suite_df[suite_df["suiteId"].isin(pick_ids)].copy()
    sub["order"] = sub["suiteId"].apply(lambda x: pick_ids.index(x))
    sub = sub.sort_values("order", ascending=False).reset_index(drop=True)

    style_ax(ax1, grid_axis="x")
    y = np.arange(len(sub))
    rates = sub["topChampRate"].values * 100
    lo = (sub["topChampRate"].values - sub["topChampCiLo"].values) * 100
    hi = (sub["topChampCiHi"].values - sub["topChampRate"].values) * 100

    def champ_color(name):
        if "Neon" in name or "Carbon" in name or "Hydro" in name:
            return FAMILY_COLORS["Gemini"]
        if "GPT" in name:
            return FAMILY_COLORS["GPT"]
        if "Doubao" in name:
            return FAMILY_COLORS["Doubao"]
        return ACCENT

    cols = [champ_color(n) for n in sub["topChampion"]]
    ax1.errorbar(rates, y, xerr=[lo, hi], fmt="none", ecolor="#64748B", elinewidth=1.8, capsize=3.5, zorder=2)
    ax1.scatter(rates, y, c=cols, s=85, edgecolor="#FFFFFF", linewidth=1.3, zorder=3)
    for i, r in sub.iterrows():
        ax1.text(r["topChampCiHi"] * 100 + 2.0, i, f"{r['topChampion']} {r['topChampRate']*100:.0f}%", va="center", ha="left", fontsize=8.6, color=TEXT, fontweight="bold")

    short_y = {
        "S01": "S01 · F1 直通版 (V2)", "S02": "S02 · F1 复活赛 (V2)", "S03": "S03 · F1 复活赛 (V1)",
        "S04": "S04 · F2 定局存活 (V2)", "S05": "S05 · F2 定局战斗 (V2)", "S06": "S06 · F2 抢5存活 (V2)",
        "S07": "S07 · F2 定局存活 (V1)", "S08": "S08 · F2 豆包专场 (V2)", "S09": "S09 · F3 1v1巅峰杯 (V2)",
        "S10": "S10 · F3 1v1巅峰杯 (V1)", "S11": "S11 · F3 车轮战 Sol", "S12": "S12 · F3 车轮战 Neon",
        "S16": "S16 · F5 巅峰铁人 (F1分)", "S17": "S17 · F7 豆包4P (V2)", "S19": "S19 · F7 豆包1v1 (V2)",
        "S21": "S21 · F8 豆包标准外战", "S23": "S23 · F6 40px极窄图", "S27": "S27 · F6 纯追踪专场",
    }
    ax1.set_yticks(y)
    ax1.set_yticklabels([short_y.get(r["suiteId"], r["suiteId"]) for _, r in sub.iterrows()], fontsize=8.8, fontweight="medium")
    ax1.set_xlim(15, 130)
    ax1.set_xlabel("第一名冠军夺冠率 (% ± 95% Wilson 置信区间)", fontsize=9.8)
    ax1.set_title("A. 18 组代表性赛制冠军统治力与置信区间", fontsize=11.5, fontweight="bold", pad=10)

    style_ax(ax2, grid_axis="both")
    mod_colors = {"A": "#0284C7", "B": "#7E22CE", "C": "#0891B2", "D": "#D97706"}
    mod_labels = {"A": "模块 A · F1/F2 正赛", "B": "模块 B · F3/F4/F5 单挑跨代", "C": "模块 C · F7/F8 豆包专项", "D": "模块 D · F6 机制专项"}

    rect = mpatches.FancyBboxPatch((1.35, 48), 0.55, 42, boxstyle="round,pad=0.02", facecolor="#ECFDF5", edgecolor=GREEN, linestyle="--", linewidth=1.4)
    ax2.add_patch(rect)
    ax2.text(1.88, 88, "高悬念直播黄金区\n(冠军分散 + 高胶着)", ha="right", va="top", fontsize=9, fontweight="bold", color="#065F46")

    for m_key in ("A", "B", "C", "D"):
        part = suite_df[suite_df["module"] == m_key]
        ax2.scatter(
            part["championEntropy"],
            part["closeMatchRate"] * 100,
            s=85 + part["overtimeMatchRate"] * 450,
            color=mod_colors[m_key],
            alpha=0.88,
            edgecolor="#FFFFFF",
            linewidth=1.1,
            label=mod_labels[m_key],
            zorder=3,
        )

    annot_ids = ["S01", "S02", "S04", "S05", "S06", "S07", "S08", "S09", "S12", "S15", "S17", "S19", "S23", "S27"]
    offsets = {
        "S01": (0.04, 2.2), "S02": (-0.11, 3.2), "S04": (-0.10, -4.5), "S05": (0.04, 1.5),
        "S06": (-0.12, 2.5), "S07": (0.04, -3.5), "S08": (0.04, 0.5), "S09": (0.04, 2.2),
        "S12": (0.04, 2.2), "S15": (0.04, 1.8), "S17": (0.04, -4.5), "S19": (0.04, -4.2),
        "S23": (-0.09, 3.8), "S27": (0.04, 1.8),
    }
    for _, r in suite_df[suite_df["suiteId"].isin(annot_ids)].iterrows():
        dx, dy = offsets.get(r["suiteId"], (0.03, 1.5))
        ax2.text(r["championEntropy"] + dx, r["closeMatchRate"] * 100 + dy, r["suiteId"], fontsize=8.5, fontweight="bold", color=TEXT)

    ax2.set_xlim(0.15, 1.95)
    ax2.set_ylim(-2, 96)
    ax2.set_xlabel("冠军香农熵 H（越高表示冠军归属越分散、悬念越强）", fontsize=9.8)
    ax2.set_ylabel("单轮胶着率（分差 ≤ 1 占比, %）· 气泡面积 = 加赛率", fontsize=9.8)
    ax2.set_title("B. 全部 28 组赛制观赏性象限：悬念熵 × 胶着率 × 加赛率", fontsize=11.5, fontweight="bold", pad=10)
    ax2.legend(loc="lower right", frameon=True, facecolor=PANEL, edgecolor=BORDER, fontsize=8.5)

    add_header_and_conclusion(
        fig,
        "图 4｜全赛制（F1–F8）冠军统治力置信区间与直播悬念象限图",
        "横向评估 28 组赛制的「竞技区分度」与「节目观赏悬念」，为直播主赛、锦标赛与单挑定榜提供选型依据",
        "左图按 95% Wilson 置信区间展示每组第一名的夺冠占比（圆点颜色=冠军阵营）；右图横轴香农熵 H 越高代表越无绝对垄断，气泡越大代表加赛越频繁。",
        [
            "直播主赛黄金区：F2 定局存活（S04 均长 9.5m / 加赛率 22% / 胶着率 56.3%）、F2 豆包专场（S08）及 F1 复活赛（S02 外卡逆袭夺冠率达 42.0%）完美落在右上角黄金区。",
            "战斗分与抢分制的取舍：F2 战斗分（S05）将胶着率降至 16.7%，但把落后翻盘率推高至全场最高的 35.7%；F2 抢5分（S06）耗时翻倍（19.6m）且无加赛，更适合长篇复盘。",
            "1v1 绝对硬实力标尺：F3 车轮战中 Gemini Neon 一穿五率高达 95.0% [83.5–98.6%]（S12），显著压过 GPT Sol 的 67.5%（S11），单挑统治力断层领先。",
        ],
        accent_color=ACCENT,
    )
    save_fig(fig, "04_formats_suspense_ci.png")


# ==============================================================================
# Chart 05: Doubao Seed Family Deep Dive (S17-S22 + S08)
# ==============================================================================
def chart_05_doubao_profile():
    fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(16.0, 7.6), gridspec_kw={"width_ratios": [1.15, 1.15, 0.95]})
    fig.subplots_adjust(left=0.055, right=0.97, top=0.775, bottom=0.24, wspace=0.27)

    models = ["doubao_seed_2_1_turbo", "doubao_seed_evolving", "doubao_seed_2_1_lite", "doubao_seed_2_1_pro"]
    mlbls = ["Doubao\nTurbo", "Doubao\nEvo", "Doubao\nLite", "Doubao\n2.1 Pro"]
    mcols = ["#0891B2", "#7C3AED", "#059669", "#D97706"]

    def get_champ_rates(sid):
        s = json.loads((BATCH_DIR / sid / "summary.json").read_text(encoding="utf-8"))
        n = s["overview"]["editions"]
        cmap = {c["key"]: c["count"] / n * 100 for c in s["champions"]}
        return [cmap.get(m, 0.0) for m in models]

    style_ax(ax1, grid_axis="y")
    scenes = ["V1 内战\n(S18, n=20)", "V2 4P内战\n(S17, n=40)", "V2 1v1杯\n(S19, n=40)", "双模铁人\n(S20, n=25)"]
    sids = ["S18", "S17", "S19", "S20"]
    data_a = np.array([get_champ_rates(sid) for sid in sids])
    x = np.arange(len(scenes))
    w = 0.19
    for idx in range(4):
        bars = ax1.bar(x + (idx - 1.5) * w, data_a[:, idx], w, color=mcols[idx], label=mlbls[idx].replace("\n", " "))
        for b, v in zip(bars, data_a[:, idx]):
            if v >= 10:
                ax1.text(b.get_x() + b.get_width() / 2, v + 1.5, f"{v:.0f}%", ha="center", va="bottom", fontsize=8.0, fontweight="bold", color=TEXT)
    ax1.set_xticks(x)
    ax1.set_xticklabels(scenes, fontsize=8.8, fontweight="bold")
    ax1.set_ylim(0, 116)
    ax1.set_ylabel("总冠军占比 (%)", fontsize=10)
    ax1.set_title("A. 豆包四版本内战格局（V1→V2 权杖易主）", fontsize=11, fontweight="bold", pad=10)
    ax1.legend(loc="upper right", frameon=True, facecolor=PANEL, edgecolor=BORDER, fontsize=8.2, ncol=2)

    style_ax(ax2, grid_axis="y")
    s17 = json.loads((BATCH_DIR / "S17/summary.json").read_text(encoding="utf-8"))
    s17m = {m["modelKey"]: m for m in s17["modelsAgg"]}
    suic = [s17m[m]["suicideRate"] * 100 for m in models]
    pick = [s17m[m]["pickupsPerRound"] * 100 for m in models]
    kpr = [s17m[m]["killsPerRound"] * 100 for m in models]

    xb = np.arange(4)
    wb = 0.25
    b_su = ax2.bar(xb - wb, suic, wb, color="#EF4444", label="自杀率 (%)")
    b_pk = ax2.bar(xb, pick, wb, color="#0284C7", label="拾取率 (次/100局)")
    b_kr = ax2.bar(xb + wb, kpr, wb, color="#F59E0B", label="击杀率 (杀/100局)")
    for bars, col in ((b_su, RED), (b_pk, ACCENT), (b_kr, GOLD)):
        for b in bars:
            v = b.get_height()
            ax2.text(b.get_x() + b.get_width() / 2, v + 1.2, f"{v:.1f}", ha="center", va="bottom", fontsize=8.0, color=col, fontweight="bold")

    ax2.set_xticks(xb)
    ax2.set_xticklabels(mlbls, fontsize=9.2, fontweight="bold")
    ax2.set_ylim(0, 78)
    ax2.set_ylabel("行为指标（百分比 / 每百局次数）", fontsize=10)
    ax2.set_title("B. S17 V2 4P 行为画像（自杀 vs 拾取 vs 击杀）", fontsize=11, fontweight="bold", pad=10)
    ax2.legend(loc="upper left", frameon=True, facecolor=PANEL, edgecolor=BORDER, fontsize=8.3)

    style_ax(ax3, grid_axis="y")
    s21 = json.loads((BATCH_DIR / "S21/summary.json").read_text(encoding="utf-8"))["f8Summary"]
    s22 = json.loads((BATCH_DIR / "S22/summary.json").read_text(encoding="utf-8"))["f8Summary"]
    stages = ["第1阶\n豆包内选", "第2阶突围\n杀入巅峰", "第3阶外战\n巅峰夺冠"]
    std_vals = [100.0, s21["doubaoApexAppearanceRate"] * 100, s21["doubaoApexChampionRate"] * 100]
    hell_vals = [100.0, s22["doubaoApexAppearanceRate"] * 100, s22["doubaoApexChampionRate"] * 100]
    xc = np.arange(3)
    wc = 0.32
    c1 = ax3.bar(xc - wc / 2, std_vals, wc, color="#0891B2", label="S21 标准外战 (Sol+Fable)")
    c2 = ax3.bar(xc + wc / 2, hell_vals, wc, color="#7E22CE", label="S22 地狱外战 (Neon+Sol)")
    for bars in (c1, c2):
        for b in bars:
            v = b.get_height()
            lbl = "100%" if v >= 99.95 else f"{v:.1f}%"
            ax3.text(b.get_x() + b.get_width() / 2, v + 1.8, lbl, ha="center", va="bottom", fontsize=8.5, fontweight="bold", color=TEXT)
    ax3.set_xticks(xc)
    ax3.set_xticklabels(stages, fontsize=9.0, fontweight="bold")
    ax3.set_ylim(0, 118)
    ax3.set_ylabel("豆包阵营晋级 / 夺冠届率 (%)", fontsize=10)
    ax3.set_title("C. F8 三阶突围外战漏斗（各 40 届）", fontsize=11, fontweight="bold", pad=10)
    ax3.legend(loc="upper right", frameon=True, facecolor=PANEL, edgecolor=BORDER, fontsize=8.2)

    add_header_and_conclusion(
        fig,
        "图 5｜豆包 Seed 四版本全维度实战专题（内战 × 行为画像 × F8 外战漏斗）",
        "首次将豆包四款模型纳入全赛制统计：揭示其内部代际反差、不同行为风格及对抗国产/海外强敌的真实上限",
        "图 A 对比四版本在 4 种赛制下的夺冠占比；图 B 拆解 S17 (4P V2) 自杀/拾取/击杀；图 C 展示 F8 外战从国产突围到海外总决的晋级漏斗。",
        [
            "V1→V2 族长彻底易主：Classic V1 内战由 Doubao 2.1 Pro（60%）领跑，但切入 V2 道具赛后 Doubao Turbo 在 4P（80%）、1v1（90%）与双模铁人（52%）全面接管统治权。",
            "行为机制分化极大：Doubao Evo 自杀率低至 7.2% 且积极抢道具（22.2 次/百局）；Doubao Lite 决策仅 0.17ms 且击杀率居家族第一；Doubao 2.1 Pro V2 因自杀率高达 63.2% 与高耗时垫底。",
            "外战定位清晰：面对国产强敌（DS Flash / GLM / DS V4），豆包在 82.5%–85.0% 的届次能稳定杀入巅峰决赛，并在 S21 面对 GPT Sol + Claude Fable 时成功偷下 1 冠（2.5%）。",
        ],
        accent_color="#0891B2",
    )
    save_fig(fig, "05_doubao_family_profile.png")


# ==============================================================================
# Chart 06: Weapon Lethality vs Suicide & Map Channel Width Sensitivity
# ==============================================================================
def chart_06_weapon_and_map():
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15.0, 7.8), gridspec_kw={"width_ratios": [1.1, 1.0]})
    fig.subplots_adjust(left=0.065, right=0.935, top=0.79, bottom=0.24, wspace=0.29)

    style_ax(ax1, grid_axis="y")
    w_names = {"laser": "反射激光\nLaser", "homing": "追踪导弹\nHoming", "shotgun": "五连散弹\nShotgun", "frag": "子母破片\nFrag"}
    wdf = weapon_df.copy()
    wdf["order"] = wdf["weapon"].map({"laser": 0, "homing": 1, "shotgun": 2, "frag": 3})
    wdf = wdf.sort_values("order").reset_index(drop=True)

    x = np.arange(len(wdf))
    w = 0.34
    k_pct = wdf["killPerShot"].values * 100
    s_pct = wdf["suicidePerShot"].values * 100
    ax1.bar(x - w / 2, k_pct, w, color="#0284C7", edgecolor="#0369A1", label="单发击杀敌人率 (%)")
    ax1.bar(x + w / 2, s_pct, w, color="#EF4444", edgecolor="#B91C1C", label="单发误伤自杀率 (%)")
    for i, r in wdf.iterrows():
        ax1.text(x[i] - w / 2, r["killPerShot"] * 100 + 1.5, f"{r['killPerShot']*100:.1f}%", ha="center", va="bottom", fontsize=9.5, fontweight="bold", color="#0369A1")
        ax1.text(x[i] + w / 2, r["suicidePerShot"] * 100 + 1.5, f"{r['suicidePerShot']*100:.1f}%", ha="center", va="bottom", fontsize=9.5, fontweight="bold", color=RED)
        ax1.text(
            x[i], max(r["killPerShot"], r["suicidePerShot"]) * 100 + 8.5,
            f"杀/自比 {r['killToSuicideRatio']:.1f}×\n(共 {int(r['shots']):,} 发)",
            ha="center", va="bottom", fontsize=8.5, color=GOLD if r["weapon"] == "laser" else SUBTEXT,
            fontweight="bold" if r["weapon"] == "laser" else "medium",
        )

    ax1.set_xticks(x)
    ax1.set_xticklabels([w_names[k] for k in wdf["weapon"]], fontsize=9.6, fontweight="bold")
    ax1.set_ylim(0, 102)
    ax1.set_ylabel("单发命中转化率 (%)", fontsize=10)
    ax1.set_title("A. 四大特殊武器「击杀 vs 自杀」转化率（共 15,948 发）", fontsize=11.2, fontweight="bold", pad=10)
    ax1.legend(loc="upper right", frameon=True, facecolor=PANEL, edgecolor=BORDER, fontsize=8.8)

    style_ax(ax2, grid_axis="y")
    same4 = map_df[map_df["lineup"].str.contains("S23/S24")].sort_values("cell").reset_index(drop=True)
    xm = np.arange(len(same4))
    suic_m = same4["suicideRate"].values * 100
    dur_m = same4["avgRoundSec"].values
    lbls_m = [f"{int(c)}px 通道\n(共 {int(r)} 小局)" for c, r in zip(same4["cell"], same4["rounds"])]

    bars_m = ax2.bar(xm, suic_m, width=0.45, color=["#FCA5A5", "#FCD34D", "#6EE7B7"], edgecolor=["#DC2626", "#D97706", "#059669"], linewidth=1.3, label="全局自杀率 (% · 左轴)")
    for b, v in zip(bars_m, suic_m):
        ax2.text(b.get_x() + b.get_width() / 2, v + 0.6, f"自杀率 {v:.1f}%", ha="center", va="bottom", fontsize=9.8, fontweight="bold", color=TEXT)

    ax2.set_xticks(xm)
    ax2.set_xticklabels(lbls_m, fontsize=9.6, fontweight="bold")
    ax2.set_ylim(0, 26)
    ax2.set_ylabel("全局自杀率 (%)", fontsize=10, color=RED)

    ax2_r = ax2.twinx()
    ax2_r.spines["top"].set_visible(False)
    ax2_r.spines["left"].set_visible(False)
    ax2_r.spines["right"].set_color(ACCENT)
    ax2_r.plot(xm, dur_m, color=ACCENT, marker="o", markersize=9, linewidth=2.8, label="单局平均时长 (s · 右轴)", zorder=5)
    for xi, dv in zip(xm, dur_m):
        ax2_r.text(
            xi, dv - 1.35, f"均长 {dv:.1f}s",
            ha="center", va="top", fontsize=9.0, fontweight="bold", color="#0369A1",
            bbox=dict(boxstyle="round,pad=0.24", facecolor="#FFFFFF", edgecolor=ACCENT, lw=1.0, alpha=0.95),
            zorder=6,
        )
    ax2_r.set_ylim(10, 26)
    ax2_r.set_ylabel("单局平均时长 (秒)", fontsize=10, color=ACCENT)
    ax2_r.tick_params(axis="y", colors=ACCENT)

    ax2.set_title("B. 同 4 强阵容迷宫通道宽度敏感度（40px → 60px → 120px）", fontsize=11.2, fontweight="bold", pad=10)
    h1, l1 = ax2.get_legend_handles_labels()
    h2, l2 = ax2_r.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, loc="upper right", frameon=True, facecolor=PANEL, edgecolor=BORDER, fontsize=8.6)

    add_header_and_conclusion(
        fig,
        "图 6｜武器双刃剑转化率与迷宫通道宽度机制敏感度分析",
        "定量拆解 PowerUp V2 四种核心武器的收益/风险比，以及地图通道宽度对自杀率与单局节奏的物理影响",
        "左图汇总全部 28 组 V2 对局的 15,948 次特殊武器发射（杀/自比 = 击杀数÷自杀数）；右图固定相同 4 强高速阵容，严格控制单变量改变迷宫通道宽度。",
        [
            "反射激光是绝对死神：单发击杀率高达 77.8%，误伤自杀率仅 1.8%（杀/自比 44.1×），证明顶级模型已吃透多段镜面反射安全自检算法。",
            "追踪弹与破片为高危双刃剑：追踪弹虽有 60.5% 击杀率，但因 36 帧后锁最近坦克（含自己）导致单发自杀率飙至 28.8%；子母破片单发自杀率亦高达 23.3%（杀/自比仅 ~2.0×）。",
            "通道宽度单调决定自杀与节奏：通道从 40px 拓宽至 120px，自杀率从 18.8% 单调降至 12.6%；极窄 40px 迷宫不仅高自杀，更把单局均长拉长 32%（20.8s），且护盾五件套（S28）触发 42 次致命格挡。",
        ],
        accent_color=GOLD,
    )
    save_fig(fig, "06_weapon_and_map_sensitivity.png")


# ==============================================================================
# Chart 07: Pareto Compute Efficiency Frontier & Seat Fairness Audit
# ==============================================================================
def chart_07_pareto_and_fairness():
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15.6, 7.8), gridspec_kw={"width_ratios": [1.22, 1.0]})
    fig.subplots_adjust(left=0.065, right=0.96, top=0.79, bottom=0.24, wspace=0.24)

    style_ax(ax1, grid_axis="both")
    pdf = pareto_df.sort_values("avgMs").reset_index(drop=True)
    front = pdf[pdf["isPareto"] == True]
    ax1.plot(front["avgMs"], front["v2Elo"], color=ACCENT, linewidth=2.2, linestyle="--", alpha=0.9, zorder=2, label="帕累托最优前沿（同等耗时下战力最高）")

    for _, r in pdf.iterrows():
        col = FAMILY_COLORS.get(r["family"], MUTED)
        is_p = bool(r["isPareto"])
        ax1.scatter(
            [r["avgMs"]], [r["v2Elo"]],
            s=165 if is_p else 78,
            color=col,
            marker="*" if is_p else "o",
            edgecolor="#0F172A" if is_p else "#FFFFFF",
            linewidth=0.9 if is_p else 1.0,
            zorder=4 if is_p else 3,
        )

    lbl_pt_offsets = {
        "Doubao Lite": (10, -14, "left"),
        "Kimi K3": (-8, 13, "right"),
        "GLM 5.3": (10, -14, "left"),
        "Claude Fable": (-8, 13, "right"),
        "DS Flash": (-8, 13, "right"),
        "Doubao Turbo": (10, 9, "left"),
        "Claude Opus": (10, -11, "left"),
        "DS V4 Pro": (12, -2, "left"),
        "Gemini Hydro": (-10, 12, "right"),
        "Claude Sonnet": (10, -4, "left"),
        "GPT Astra": (10, -14, "left"),
        "GPT Terra": (10, 0, "left"),
        "Gemini Carbon": (10, -14, "left"),
        "GPT Sol": (-10, 10, "right"),
        "Gemini Neon": (-10, 8, "right"),
        "Doubao Evo": (10, 0, "left"),
        "Doubao 2.1": (-10, 11, "right"),
    }
    for _, r in pdf.iterrows():
        dx, dy, ha = lbl_pt_offsets.get(r["label"], (8, 6, "left"))
        is_p = bool(r["isPareto"])
        ax1.annotate(
            f"{'★ ' if is_p else ''}{r['label']}",
            xy=(r["avgMs"], r["v2Elo"]),
            xytext=(dx, dy),
            textcoords="offset points",
            ha=ha, va="center",
            fontsize=8.3 if is_p else 7.8,
            fontweight="bold" if is_p else "normal",
            color=TEXT if is_p else SUBTEXT,
            arrowprops=dict(arrowstyle="-", color="#94A3B8", lw=0.75, alpha=0.8) if abs(dx) + abs(dy) >= 18 else None,
        )

    ax1.set_xscale("log")
    ax1.set_xlim(0.11, 55)
    ax1.set_ylim(1010, 2065)
    ax1.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}ms"))
    ax1.set_xlabel("V2 平均单帧决策耗时 (ms，对数刻度，越靠左计算越快)", fontsize=9.8)
    ax1.set_ylabel("M2 V2 无偏置综合 ELO（越高越强）", fontsize=9.8)
    ax1.set_title("A. 算力性价比帕累托前沿（耗时 ms vs 战力 ELO）", fontsize=11.2, fontweight="bold", pad=10)
    ax1.legend(loc="lower left", frameon=True, facecolor=PANEL, edgecolor=BORDER, fontsize=8.5)

    style_ax(ax2, grid_axis="y")
    groups = [
        ("4P 随机乱序\nM2 (n=500)\np=0.994 · 通过", seat_data["4P_random_M2"]["rates"]),
        ("4P 满4轮轮换\nS17 (n=160)\np=0.080 · 通过", seat_data["4P_full_rot_S17"]["rates"]),
        ("4P 非满轮换\nrps=2 (n=3860)\n受首列排序混杂", seat_data["4P_partial_rps2"]["rates"]),
    ]
    xg = np.arange(len(groups))
    wg = 0.18
    seat_cols = ["#0284C7", "#7E22CE", "#059669", "#D97706"]
    for s_idx in range(4):
        vals = [g[1][s_idx] * 100 for g in groups]
        bars = ax2.bar(xg + (s_idx - 1.5) * wg, vals, wg, color=seat_cols[s_idx], alpha=0.88, label=f"P{s_idx + 1} 出生座次")
        for b, v in zip(bars, vals):
            ax2.text(b.get_x() + b.get_width() / 2, v + 0.7, f"{v:.1f}%", ha="center", va="bottom", fontsize=7.6, color=TEXT, fontweight="bold")

    ax2.axhline(25.0, color="#0F172A", linestyle="--", linewidth=1.3, alpha=0.8)
    ax2.text(
        2.44, 36.2, "虚线 = 完全公平理论线 25%",
        ha="right", va="top", fontsize=8.4, color="#0F172A", fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.25", facecolor="#FFFFFF", edgecolor="#CBD5E1", lw=0.9, alpha=0.95),
    )

    ax2.set_xticks(xg)
    ax2.set_xticklabels([g[0] for g in groups], fontsize=8.8, fontweight="bold")
    ax2.set_ylim(0, 40)
    ax2.set_ylabel("各出生座次单轮胜率 (%)", fontsize=9.8)
    ax2.set_title("B. 4P 座次公平性卡方检验（验证引擎零位置偏差）", fontsize=11.2, fontweight="bold", pad=10)
    ax2.legend(loc="upper left", frameon=True, facecolor=PANEL, edgecolor=BORDER, fontsize=8.3, ncol=2)

    add_header_and_conclusion(
        fig,
        "图 7｜算力性价比帕累托前沿与物理引擎座次公平性卡方验真",
        "从「算力效率」与「评测公平性」两个工程维度验收全模型表现与对战底座可信度",
        "左图星标 ★ 表示帕累托前沿模型（同耗时内无更强者）；右图对比 4P 四座次实测胜率与理论 25% 均值的卡方检验结果（p ≥ 0.05 即无显著偏差）。",
        [
            "国产模型统治亚毫秒帕累托前沿：Doubao Lite (0.18ms) → Kimi K3 (0.21ms) → DS Flash (0.48ms / ELO 1575) 以不到旗舰 1/15 的耗时打出中上流战力；高算力段则由 GPT Astra / Gemini Carbon / GPT Sol / Gemini Neon 接力攀顶。",
            "物理引擎绝对位置公平：在 500 场随机乱序 4P（24.8% / 24.6% / 25.2% / 25.4%, p=0.994）与 160 场满 4 轮轮换（p=0.080）中均无任何出生点红利。",
            "赛制配置避坑提示：当 4P 仅打 2 轮（rps=2）时，因预设名单中 Neon/Sol 固定位于第 2/3 顺位且只顺移一次，造成表观 P2/P3 偏高（29.5%）；高公平正式锦标赛务必设置 3P 满 3 轮、4P 满 4 轮。",
        ],
        accent_color=GREEN,
    )
    save_fig(fig, "07_pareto_efficiency_and_fairness.png")


if __name__ == "__main__":
    chart_00_executive_summary()
    chart_01_elo_shakeup()
    chart_02_f4_causal_mirror()
    chart_03_cross_format_heatmap()
    chart_04_formats_suspense()
    chart_05_doubao_profile()
    chart_06_weapon_and_map()
    chart_07_pareto_and_fairness()
    print(f"\n[DONE] Generated all 8 BOLD LIGHT-THEME charts (00 Executive Summary + 01-07) -> {OUT_DIR}")
