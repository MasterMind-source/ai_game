import React, { useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  Crown,
  Flame,
  Layers,
  Loader2,
  Moon,
  RefreshCw,
  RotateCcw,
  Shield,
  Shuffle,
  Sliders,
  Sun,
  Swords,
  Trophy,
  Zap,
} from "lucide-react";
import { ModelFamilySelector } from "../components/common/ModelFamilySelector";
import { TournamentBracket } from "../components/tournament/TournamentBracket";
import {
  TOURNAMENT_FORMATS,
  type TournamentFormatId,
} from "../data/tournamentFormats";
import { xiangqiSfx } from "../lib/xiangqi";
import {
  useTournamentStore,
  type BracketMatch,
} from "../store/useTournamentStore";
import { useXiangqiStore } from "../store/useXiangqiStore";

const FORMAT_ICONS: Record<TournamentFormatId, React.ReactNode> = {
  M1_playoff_championship: <Crown className="h-3.5 w-3.5 text-[#d4a853]" />,
  M2_family_masters: <Trophy className="h-3.5 w-3.5 text-[#d4a853]" />,
  M3_east_west_derby: <Swords className="h-3.5 w-3.5 text-[#c9372c]" />,
  M4_darkhorse_cup: <Shield className="h-3.5 w-3.5 text-emerald-500" />,
  M5_boss_raid: <Flame className="h-3.5 w-3.5 text-amber-500" />,
  M6_custom_8: <Sliders className="h-3.5 w-3.5 text-violet-400" />,
  M7_batch_report: <Layers className="h-3.5 w-3.5 text-sky-400" />,
};

interface TournamentSummaryResp {
  available: boolean;
  preset: string | null;
  summary: { total_games: number } | null;
  modules: Record<string, Record<string, unknown>>;
}

export const TournamentPage: React.FC = () => {
  const {
    meta,
    theme,
    setTheme,
    setActivePage,
    createAndJoinSession,
    arenaSummary,
    fetchReplaysAndArena,
  } = useXiangqiStore();

  const {
    formatId,
    matches,
    customSeeds,
    activeLiveMatchId,
    simulatingMatchId,
    simulatingAll,
    speedMs,
    budgetMs,
    error,
    setSpeedMs,
    setBudgetMs,
    selectFormat,
    resetBracket,
    setCustomSeed,
    fillCustomFromTop8,
    shuffleCustomSeeds,
    markMatchRunning,
    simulateMatch,
    simulateAllRemaining,
  } = useTournamentStore();

  const [batchData, setBatchData] = useState<TournamentSummaryResp | null>(null);

  const isObsidian = theme === "obsidian";
  const strategies = useMemo(() => meta?.strategies ?? [], [meta?.strategies]);
  const strategyIds = useMemo(() => new Set(strategies.map((s) => s.strategy_id)), [strategies]);

  const rankedPool = useMemo(() => {
    const lb = arenaSummary?.leaderboard ?? [];
    const fromLb = lb
      .map((r) => r.strategy_id)
      .filter((id) => strategyIds.has(id) && !id.startsWith("baseline_"));
    if (fromLb.length >= 4) return fromLb;
    const plugins = strategies.filter((s) => !s.is_builtin).map((s) => s.strategy_id);
    return plugins.length > 0 ? plugins : strategies.map((s) => s.strategy_id);
  }, [arenaSummary, strategies, strategyIds]);

  const fetchBatchSummary = async () => {
    try {
      const resp = await fetch("/api/tournament/summary");
      if (resp.ok) {
        setBatchData((await resp.json()) as TournamentSummaryResp);
      }
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    fetchReplaysAndArena();
    void fetchBatchSummary();
  }, [fetchReplaysAndArena]);

  useEffect(() => {
    if (rankedPool.length > 0 && matches.length === 0 && formatId !== "M7_batch_report") {
      selectFormat(formatId, rankedPool);
    }
  }, [rankedPool, matches.length, formatId, selectFormat]);

  const handleWatchMatch = async (match: BracketMatch) => {
    if (!match.red || !match.black) return;
    markMatchRunning(match.id);
    xiangqiSfx.playGameStart();
    await createAndJoinSession({
      rule_id: "standard_xiangqi",
      mode: "ai_vs_ai",
      red: {
        side: "RED",
        name: match.red,
        kind: "scripted_ai",
        strategy_id: match.red,
        chat_enabled: false,
        move_time_budget_ms: budgetMs,
      },
      black: {
        side: "BLACK",
        name: match.black,
        kind: "scripted_ai",
        strategy_id: match.black,
        chat_enabled: false,
        move_time_budget_ms: budgetMs,
      },
      pace: { mode: "slow", delay_ms: speedMs, paused: false },
      allow_cheats: false,
    });
  };

  const completedCount = matches.filter((m) => m.status === "completed").length;
  const hasReady = matches.some((m) => m.status === "ready");
  const activeMeta = TOURNAMENT_FORMATS.find((f) => f.id === formatId);

  return (
    <div
      className={`flex min-h-screen flex-col ${
        isObsidian ? "hall-backdrop-obsidian text-[#f3ead8]" : "hall-backdrop-paper text-[#2a1c11]"
      }`}
    >
      <header
        className={`flex h-12 items-center justify-between border-b px-4 text-xs ${
          isObsidian
            ? "border-[#d4a853]/25 bg-[#150f0b]/95"
            : "border-[#b88d44]/40 bg-[#f6ecd8]/95"
        }`}
      >
        <div className="flex items-center gap-3">
          <button
            onClick={() => setActivePage("lobby")}
            className="inline-flex items-center gap-1 rounded-[2px] border border-current/20 px-2.5 py-1 hover:bg-[#d4a853]/15"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            返回大厅
          </button>
          <div className="flex items-center gap-2 font-bold">
            <Trophy className="h-4 w-4 text-[#d4a853]" />
            <span>多赛制锦标赛 · 巅峰晋级对阵图</span>
          </div>
          {formatId !== "M7_batch_report" && matches.length > 0 && (
            <span className="hidden rounded-[2px] border border-[#d4a853]/40 bg-[#d4a853]/12 px-2 py-0.5 font-mono text-[11px] text-[#d4a853] md:inline">
              完赛 {completedCount}/{matches.length} 场
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          <div className="hidden items-center gap-1.5 lg:flex">
            <span className="opacity-70">步速</span>
            <select
              value={speedMs}
              onChange={(e) => setSpeedMs(Number(e.target.value))}
              className={`rounded-[2px] border border-current/25 px-2 py-1 ${
                isObsidian ? "bg-[#221811]" : "bg-[#fffaf0]"
              }`}
            >
              <option value={200}>极速 0.2s</option>
              <option value={500}>流畅 0.5s</option>
              <option value={900}>解说 0.9s</option>
              <option value={1500}>慢赏 1.5s</option>
            </select>
            <span className="opacity-70">预算</span>
            <select
              value={budgetMs}
              onChange={(e) => setBudgetMs(Number(e.target.value))}
              className={`rounded-[2px] border border-current/25 px-2 py-1 ${
                isObsidian ? "bg-[#221811]" : "bg-[#fffaf0]"
              }`}
            >
              <option value={50}>50ms</option>
              <option value={80}>80ms</option>
              <option value={100}>100ms</option>
              <option value={200}>200ms</option>
            </select>
          </div>

          {formatId !== "M7_batch_report" && (
            <>
              <button
                disabled={!hasReady || simulatingAll || Boolean(simulatingMatchId)}
                onClick={() => void simulateAllRemaining()}
                className="inline-flex items-center gap-1 rounded-[2px] border border-[#d4a853]/60 bg-[#d4a853]/18 px-2.5 py-1 font-bold text-[#d4a853] hover:bg-[#d4a853]/28 disabled:opacity-40"
              >
                {simulatingAll ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Zap className="h-3.5 w-3.5" />
                )}
                {simulatingAll ? "推演中…" : "一键模拟全部"}
              </button>

              <button
                disabled={simulatingAll || Boolean(simulatingMatchId)}
                onClick={() => resetBracket(rankedPool)}
                className="inline-flex items-center gap-1 rounded-[2px] border border-current/20 px-2 py-1 hover:bg-[#d4a853]/15 disabled:opacity-40"
                title="重置当前赛制对阵图"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                重置
              </button>
            </>
          )}

          <button
            onClick={() => {
              fetchReplaysAndArena();
              void fetchBatchSummary();
            }}
            className="rounded-[2px] border border-current/20 p-1.5 hover:bg-[#d4a853]/15"
            title="刷新数据"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
          <button
            onClick={() => setTheme(isObsidian ? "paper" : "obsidian")}
            className="rounded-[2px] border border-current/20 p-1.5 hover:bg-[#d4a853]/15"
          >
            {isObsidian ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          </button>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1440px] flex-1 space-y-6 px-5 py-6">
        {error && (
          <div className="rounded-[3px] border border-red-500/50 bg-red-900/30 px-3 py-2 text-xs text-red-200">
            {error}
          </div>
        )}

        {/* Compact 7-Format Selector Strip (modeled after 02_majiang) */}
        <section className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 lg:grid-cols-7">
          {TOURNAMENT_FORMATS.map((f) => {
            const active = formatId === f.id;
            return (
              <button
                key={f.id}
                onClick={() => selectFormat(f.id, rankedPool)}
                className={`flex flex-col gap-1.5 rounded-[3px] border p-3 text-left transition-all ${
                  active
                    ? "border-[#d4a853] bg-[#d4a853]/18 shadow-sm"
                    : isObsidian
                      ? "border-[#d4a853]/20 bg-[#1a120d]/85 hover:border-[#d4a853]/50"
                      : "border-[#b88d44]/35 bg-[#fbf4e6]/85 hover:border-[#b88d44]"
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="inline-flex items-center gap-1 font-mono text-[10px] font-bold text-[#d4a853]">
                    {FORMAT_ICONS[f.id]}
                    {f.code}
                  </span>
                  <span className="rounded-[2px] bg-current/10 px-1 py-0.5 text-[9px] font-semibold opacity-75">
                    {f.badge}
                  </span>
                </div>
                <div className="truncate text-xs font-bold">{f.title}</div>
              </button>
            );
          })}
        </section>

        {/* Active Format Banner */}
        {activeMeta && (
          <div
            className={`flex flex-wrap items-center justify-between gap-2 rounded-[3px] border px-4 py-3 text-xs ${
              isObsidian
                ? "border-[#d4a853]/25 bg-[#19110c]/85"
                : "border-[#b88d44]/35 bg-[#faf2e2]/85"
            }`}
          >
            <div className="flex items-center gap-2.5">
              <span className="font-bold text-[#d4a853]">{activeMeta.title}</span>
              <span className="opacity-75">{activeMeta.subtitle}</span>
            </div>
            <span className="text-[11px] opacity-60">
              每场支持「观战」与「模拟」；观战结束后关闭弹窗即可直接返回本页
            </span>
          </div>
        )}

        {/* Custom 8-Seat Tournament Builder (M6_custom_8) */}
        {formatId === "M6_custom_8" && (
          <section
            className={`space-y-4 rounded-[3px] border p-5 text-xs ${
              isObsidian
                ? "border-[#d4a853]/30 bg-[#19110c]/90"
                : "border-[#b88d44]/40 bg-[#faf2e2]/90"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-current/12 pb-2.5">
              <div className="font-bold text-[#d4a853]">
                自定义八强席位编排（按大类 → 小类自由选择，修改即实时更新下方对阵图）
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => fillCustomFromTop8(rankedPool)}
                  className="inline-flex items-center gap-1 rounded-[2px] border border-current/25 px-2.5 py-1 text-[11px] hover:bg-[#d4a853]/15"
                >
                  <Trophy className="h-3 w-3 text-[#d4a853]" />
                  填入天梯前8
                </button>
                <button
                  onClick={() => shuffleCustomSeeds()}
                  className="inline-flex items-center gap-1 rounded-[2px] border border-current/25 px-2.5 py-1 text-[11px] hover:bg-[#d4a853]/15"
                >
                  <Shuffle className="h-3 w-3" />
                  随机打乱
                </button>
              </div>
            </div>

            <div className="grid gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
              {[
                { idx: 0, label: "1号种子（上半区 A 红）" },
                { idx: 7, label: "8号种子（上半区 A 黑）" },
                { idx: 3, label: "4号种子（上半区 B 红）" },
                { idx: 4, label: "5号种子（上半区 B 黑）" },
                { idx: 1, label: "2号种子（下半区 C 红）" },
                { idx: 6, label: "7号种子（下半区 C 黑）" },
                { idx: 2, label: "3号种子（下半区 D 红）" },
                { idx: 5, label: "6号种子（下半区 D 黑）" },
              ].map((slot) => (
                <div
                  key={slot.idx}
                  className="rounded-[2px] border border-current/15 bg-black/10 p-2.5"
                >
                  <div className="mb-1.5 text-[10px] font-semibold opacity-75">{slot.label}</div>
                  <ModelFamilySelector
                    strategies={strategies}
                    value={customSeeds[slot.idx] ?? ""}
                    theme={theme}
                    compact
                    onChange={(sid) => setCustomSeed(slot.idx, sid)}
                  />
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Compact Playoff Bracket */}
        {formatId !== "M7_batch_report" && (
          <section
            className={`rounded-[4px] border px-5 py-7 ${
              isObsidian
                ? "border-[#d4a853]/25 bg-[#150f0b]/85"
                : "border-[#b88d44]/40 bg-[#f6ecd8]/85"
            }`}
          >
            <TournamentBracket
              formatId={formatId}
              matches={matches}
              theme={theme}
              activeLiveMatchId={activeLiveMatchId}
              simulatingMatchId={simulatingMatchId}
              simulatingAll={simulatingAll}
              onWatch={(m) => void handleWatchMatch(m)}
              onSimulate={(mid) => void simulateMatch(mid)}
            />
          </section>
        )}

        {/* 7-Module Batch Tournament Report View */}
        {formatId === "M7_batch_report" && (
          <section
            className={`space-y-4 rounded-[3px] border p-4 text-xs ${
              isObsidian
                ? "border-[#d4a853]/30 bg-[#19110c]/90"
                : "border-[#b88d44]/40 bg-[#fbf4e6]/90"
            }`}
          >
            {!batchData?.available ? (
              <div className="py-12 text-center opacity-70">
                尚未检测到多赛制大样本落盘数据，可运行{" "}
                <code className="rounded bg-black/20 px-1.5 py-0.5">
                  scripts/run_xiangqi_tournament.py --preset light
                </code>
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-current/15 pb-3">
                  <div>
                    <h2 className="text-sm font-bold">
                      7 模块批量锦标赛数据（Preset: {batchData.preset}）
                    </h2>
                    <p className="mt-0.5 opacity-65">
                      总对局数：{batchData.summary?.total_games ?? 0} 盘 · 已完成模块：
                      {Object.keys(batchData.modules).join(" / ")}
                    </p>
                  </div>
                  <button
                    onClick={() => setActivePage("replays")}
                    className="rounded-[2px] border border-[#d4a853]/50 bg-[#d4a853]/15 px-3 py-1.5 font-semibold hover:bg-[#d4a853]/25"
                  >
                    前往复盘高光名局 →
                  </button>
                </div>

                <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
                  {Object.entries(batchData.modules).map(([modId, info]) => (
                    <div
                      key={modId}
                      className="rounded-[2px] border border-current/15 bg-black/10 p-3"
                    >
                      <div className="font-mono font-bold text-[#d4a853]">{modId}</div>
                      <div className="mt-1 opacity-80">{String(info.module ?? modId)}</div>
                      <div className="mt-2 space-y-1 font-mono text-[11px] opacity-70">
                        {"games_count" in info && <div>对局数：{String(info.games_count)}</div>}
                        {"league_games_count" in info && (
                          <div>
                            循环赛：{String(info.league_games_count)} 盘 · 决赛：
                            {String(info.finals_games_count ?? 0)} 盘
                          </div>
                        )}
                        {"champion" in info && <div>淘汰杯冠军：{String(info.champion)}</div>}
                        {"boss" in info && <div>守擂魔王：{String(info.boss)}</div>}
                        {"overseas_points" in info && (
                          <div>
                            海外 {String(info.overseas_points)} : {String(info.domestic_points)} 国产
                          </div>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}
          </section>
        )}
      </main>
    </div>
  );
};
