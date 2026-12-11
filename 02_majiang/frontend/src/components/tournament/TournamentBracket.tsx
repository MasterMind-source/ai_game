import React from "react";
import { Award, Crown, Eye, Flame, Loader2, Play, Shield, Sparkles, Trophy, Zap } from "lucide-react";
import { getStrategyMeta, getTournamentFormat } from "../../data/tournamentFormats";
import {
  useTournamentStore,
  type StageStandingRow,
  type TournamentStageState,
} from "../../stores/tournamentStore";

interface StageCardProps {
  stage: TournamentStageState;
  roundsPerStage: number;
  isActiveLive: boolean;
  isBatchLoading: boolean;
  onWatchLive: (stageId: string, roundIndex?: number, isReplayWatch?: boolean) => void;
  onFastSim: (stageId: string) => void;
  compact?: boolean;
}

const StageCard: React.FC<StageCardProps> = ({
  stage,
  roundsPerStage,
  isActiveLive,
  isBatchLoading,
  onWatchLive,
  onFastSim,
  compact = false,
}) => {
  const isDone = stage.status === "completed";
  const isPending = stage.status === "pending";
  const isRunning = stage.status === "running" || isActiveLive;
  const hasEntrants = stage.entrants.length === 4;
  const playedCount = stage.roundRecords.length;

  const statusBadge = isPending
    ? { text: "待晋级", cls: "border-[#d8c8ae] bg-[#f7f1e5] text-[#8d7960]" }
    : isDone
      ? {
          text: `✓ 完赛 ${playedCount}/${roundsPerStage}局`,
          cls: "border-[#1b8a5a]/40 bg-[#e7f8ef] text-[#136543]",
        }
      : isRunning
        ? {
            text: `● 激战 ${playedCount}/${roundsPerStage}局`,
            cls: "border-[#d97706]/50 bg-[#fef3c7] text-[#b45309] animate-pulse",
          }
        : {
            text: `待开赛 · ${roundsPerStage}局`,
            cls: "border-[#cbb691] bg-[#fbf5e8] text-[#6d583e]",
          };

  const cardBorder = stage.isFinals
    ? isDone
      ? "border-[#d99b26] ring-2 ring-[#f3c65f]/40 bg-gradient-to-b from-[#fffdf5] via-[#fffaf0] to-[#fdf3dc]"
      : "border-[#c79333] bg-gradient-to-b from-[#fffdf7] to-[#fbf3e1]"
    : isActiveLive
      ? "border-[#1b6e4e] ring-2 ring-[#1b6e4e]/25 bg-[#f7fdf9]"
      : isDone
        ? "border-[#a8c5b5] bg-[#fffefb]"
        : "border-[#dac8aa] bg-[#fffdf9]";

  return (
    <div
      className={`rounded-lg border shadow-[0_3px_12px_rgba(68,48,24,0.08)] transition-all ${cardBorder} ${
        compact ? "p-2.5" : "p-3"
      }`}
    >
      {/* Header */}
      <div className="flex items-start justify-between gap-2 pb-1.5 border-b border-[#eadbc1]">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            {stage.isFinals && <Trophy className="h-3.5 w-3.5 shrink-0 text-[#c98817]" />}
            {stage.isBossStage && <Flame className="h-3.5 w-3.5 shrink-0 text-[#c82323]" />}
            <h4 className="truncate text-xs font-black tracking-wide text-[#2a1f14]">
              {stage.title}
            </h4>
          </div>
          <div className="mt-0.5 flex items-center gap-1.5 text-[10px] font-bold text-[#826c50]">
            <span className="rounded bg-[#f3ead8] px-1.5 py-0.2 text-[#695238]">
              {stage.ruleTag}
            </span>
            {stage.advanceTop > 0 && !stage.isFinals && !stage.isBossStage && (
              <span>取前 {stage.advanceTop} 晋级</span>
            )}
          </div>
        </div>
        <span
          className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-black ${statusBadge.cls}`}
        >
          {statusBadge.text}
        </span>
      </div>

      {/* Entrant / Standings Rows */}
      <div className="mt-2 space-y-1">
        {hasEntrants ? (
          stage.standings.map((row: StageStandingRow) => {
            const isChamp = Boolean(stage.isFinals && isDone && row.rank === 1);
            const isAdv = Boolean(
              !stage.isFinals && !stage.isBossStage && isDone && row.rank <= stage.advanceTop
            );
            const isElim = Boolean(
              !stage.isBossStage && isDone && !isChamp && !isAdv && !stage.isFinals
            );
            const rankBadge = isChamp
              ? "🏆"
              : stage.isFinals && isDone && row.rank === 2
                ? "🥈"
                : stage.isFinals && isDone && row.rank === 3
                  ? "🥉"
                  : String(row.rank);

            return (
              <div
                key={row.slotKey}
                className={`relative flex items-center gap-1.5 overflow-hidden rounded border px-2 py-1 text-xs transition ${
                  isChamp
                    ? "border-[#e0a82e] bg-[#fef6dc] shadow-xs"
                    : isAdv
                      ? "border-[#1b8a5a]/45 bg-[#eefaf3]"
                      : isElim
                        ? "border-[#e8dcc8] bg-[#faf7f1] opacity-65"
                        : "border-[#eadec8] bg-white"
                }`}
              >
                <span
                  className="absolute inset-y-0 left-0 w-[3.5px]"
                  style={{ backgroundColor: row.brandColor }}
                />
                <span className="ml-1 w-4 shrink-0 text-center font-mono text-[11px] font-black text-[#6f5a40]">
                  {rankBadge}
                </span>
                <span
                  className="min-w-0 flex-1 truncate font-bold text-[#2b2118]"
                  title={row.label}
                >
                  {row.short}
                </span>
                {isChamp && (
                  <span className="shrink-0 rounded bg-[#d98a12] px-1 py-0.2 text-[9px] font-black text-white">
                    总冠军
                  </span>
                )}
                {isAdv && (
                  <span className="shrink-0 rounded bg-[#1b6e4e] px-1 py-0.2 text-[9px] font-black text-white">
                    晋级
                  </span>
                )}
                <div className="shrink-0 text-right font-mono">
                  {row.roundsPlayed > 0 ? (
                    <div className="flex items-baseline gap-1">
                      <span className="text-[10px] font-semibold text-[#8a755b]">
                        {row.wins}胡
                      </span>
                      <span
                        className={`text-xs font-black ${
                          row.netScore > 0
                            ? "text-[#15803d]"
                            : row.netScore < 0
                              ? "text-[#b91c1c]"
                              : "text-[#6b5b47]"
                        }`}
                      >
                        {row.netScore > 0 ? `+${row.netScore}` : row.netScore}
                      </span>
                    </div>
                  ) : (
                    <span className="text-[11px] text-[#a59177]">—</span>
                  )}
                </div>
              </div>
            );
          })
        ) : (
          (stage.fromStages ?? []).map((ref, idx) => (
            <div
              key={`${ref.stageId}_${ref.rank}_${idx}`}
              className="relative flex items-center gap-1.5 overflow-hidden rounded border border-dashed border-[#d8c7ab] bg-[#faf5eb]/70 px-2 py-1 text-xs text-[#8f7b62]"
            >
              <span className="absolute inset-y-0 left-0 w-[3.5px] bg-[#cbb99d]" />
              <span className="ml-1 w-4 text-center font-mono text-[11px] font-bold">
                {idx + 1}
              </span>
              <span className="flex-1 truncate font-semibold">{ref.label}</span>
              <span className="text-[10px]">待定</span>
            </div>
          ))
        )}
      </div>

      {/* Per-round clickable pills (click to watch slow-sim replay of that exact round!) */}
      {stage.roundRecords.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1 border-t border-[#efe3cd] pt-1.5">
          {stage.roundRecords.map((rec) => {
            let topIdx = 0;
            for (let i = 1; i < 4; i++) {
              if (rec.scoreDeltas[i] > rec.scoreDeltas[topIdx]) topIdx = i;
            }
            const topScore = rec.scoreDeltas[topIdx];
            const topMeta = getStrategyMeta(rec.seatStrategies[topIdx]);
            return (
              <button
                key={rec.roundIndex}
                type="button"
                onClick={() => onWatchLive(stage.stageId, rec.roundIndex, true)}
                title={`点击以慢模拟重看第 ${rec.roundIndex + 1} 局 (Seed ${rec.seed}) · 本局最高：${topMeta.label} (${topScore >= 0 ? `+${topScore}` : topScore})`}
                className="inline-flex items-center gap-1 rounded border border-[#dfd0b6] bg-[#faf4e8] px-1.5 py-0.5 text-[10px] font-bold text-[#5a4630] hover:border-[#1b6e4e] hover:bg-[#eaf8f1] hover:text-[#14583e] transition cursor-pointer"
              >
                <Play className="h-2.5 w-2.5 fill-current" />
                <span>
                  第{rec.roundIndex + 1}局 {topMeta.short.split(" ")[0]}{" "}
                  {topScore >= 0 ? `+${topScore}` : topScore}
                </span>
              </button>
            );
          })}
        </div>
      )}

      {/* Action Buttons */}
      <div className="mt-2.5 flex items-center gap-1.5">
        <button
          type="button"
          disabled={!hasEntrants || isBatchLoading}
          onClick={() =>
            onWatchLive(
              stage.stageId,
              isDone ? 0 : stage.roundRecords.length,
              isDone
            )
          }
          className="inline-flex flex-1 items-center justify-center gap-1 rounded border border-[#155d41] bg-[#1b6e4e] px-2 py-1 text-[11px] font-black text-white shadow-xs hover:bg-[#14583e] disabled:opacity-40 transition cursor-pointer"
        >
          <Eye className="h-3 w-3" />
          {isDone ? "慢模拟回看" : playedCount > 0 ? `继续第${playedCount + 1}局` : "慢模拟观看"}
        </button>

        {!isDone && (
          <button
            type="button"
            disabled={!hasEntrants || isBatchLoading}
            onClick={() => onFastSim(stage.stageId)}
            title="使用后端高速引擎瞬间跑完本组全部局数，并保留每局可回看种子"
            className="inline-flex items-center justify-center gap-1 rounded border border-[#d4a448] bg-[#fef6e4] px-2 py-1 text-[11px] font-black text-[#8f570d] hover:bg-[#fdecc6] disabled:opacity-40 transition cursor-pointer"
          >
            {isBatchLoading ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              <Zap className="h-3 w-3" />
            )}
            快算
          </button>
        )}
      </div>
    </div>
  );
};

const PlayoffForkSvg: React.FC<{ side: "left" | "right"; topDone: boolean; bottomDone: boolean }> = ({
  side,
  topDone,
  bottomDone,
}) => {
  const topStroke = topDone ? "#d9931a" : "#d4c3a4";
  const botStroke = bottomDone ? "#d9931a" : "#d4c3a4";
  const midStroke = topDone || bottomDone ? "#d9931a" : "#d4c3a4";
  const topW = topDone ? 3 : 2;
  const botW = bottomDone ? 3 : 2;
  const midW = topDone || bottomDone ? 3 : 2;

  return (
    <div className="hidden lg:flex w-10 xl:w-12 shrink-0 items-center self-stretch" aria-hidden="true">
      <svg viewBox="0 0 48 260" preserveAspectRatio="none" className="h-full w-full">
        {side === "left" ? (
          <>
            <path d="M 0 64 H 24 V 130" fill="none" stroke={topStroke} strokeWidth={topW} />
            <path d="M 0 196 H 24 V 130" fill="none" stroke={botStroke} strokeWidth={botW} />
            <path d="M 24 130 H 48" fill="none" stroke={midStroke} strokeWidth={midW} />
          </>
        ) : (
          <>
            <path d="M 48 64 H 24 V 130" fill="none" stroke={topStroke} strokeWidth={topW} />
            <path d="M 48 196 H 24 V 130" fill="none" stroke={botStroke} strokeWidth={botW} />
            <path d="M 24 130 H 0" fill="none" stroke={midStroke} strokeWidth={midW} />
          </>
        )}
      </svg>
    </div>
  );
};

const SingleArrowSvg: React.FC<{ lit: boolean }> = ({ lit }) => (
  <div className="hidden lg:flex w-10 shrink-0 items-center justify-center" aria-hidden="true">
    <svg viewBox="0 0 40 60" className="h-12 w-full">
      <path
        d="M 0 30 H 34 M 27 23 L 35 30 L 27 37"
        fill="none"
        stroke={lit ? "#d9931a" : "#d4c3a4"}
        strokeWidth={lit ? 3 : 2}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  </div>
);

export const TournamentBracket: React.FC = () => {
  const {
    formatId,
    stages,
    roundsPerStage,
    tournamentStatus,
    activeLiveMatch,
    batchLoadingStageId,
    startLiveStageRound,
    fastSimulateStage,
  } = useTournamentStore();

  const fmt = getTournamentFormat(formatId);

  const handleWatchLive = (stageId: string, roundIndex?: number, isReplayWatch?: boolean) => {
    void startLiveStageRound(stageId, roundIndex, isReplayWatch);
  };

  const handleFastSim = (stageId: string) => {
    void fastSimulateStage(stageId);
  };

  // Compute championship summary if completed
  const championSummary = React.useMemo(() => {
    if (tournamentStatus !== "completed") return null;

    if (fmt.layout === "boss_raid") {
      // Best challenger (slot_0 of each boss stage)
      const challengers = stages
        .map((st) => st.standings.find((r) => r.slotKey === "slot_0"))
        .filter((r): r is StageStandingRow => Boolean(r))
        .sort((a, b) => b.netScore - a.netScore);
      const top = challengers[0];
      return top
        ? {
            title: "头号屠龙勇士",
            winner: top.label,
            brandColor: top.brandColor,
            subtitle: `1v3 围剿净胜 ${top.netScore >= 0 ? `+${top.netScore}` : top.netScore} 分（${top.wins} 胡）`,
          }
        : null;
    }

    if (fmt.layout === "ironman_3stage") {
      // Aggregate across all 3 stages by strategyId
      const agg = new Map<string, { label: string; brandColor: string; netScore: number; wins: number }>();
      for (const st of stages) {
        for (const r of st.standings) {
          const cur = agg.get(r.strategyId) ?? {
            label: r.label,
            brandColor: r.brandColor,
            netScore: 0,
            wins: 0,
          };
          cur.netScore += r.netScore;
          cur.wins += r.wins;
          agg.set(r.strategyId, cur);
        }
      }
      const sorted = Array.from(agg.values()).sort((a, b) => b.netScore - a.netScore);
      const top = sorted[0];
      return top
        ? {
            title: "三项全能规则王",
            winner: top.label,
            brandColor: top.brandColor,
            subtitle: `三赛场累计总分 ${top.netScore >= 0 ? `+${top.netScore}` : top.netScore} 分（${top.wins} 胡）`,
          }
        : null;
    }

    const finals = stages.find((s) => s.isFinals) ?? stages[stages.length - 1];
    const top = finals?.standings[0];
    if (!top) return null;
    return {
      title: `${fmt.name} · 总冠军`,
      winner: top.label,
      brandColor: top.brandColor,
      subtitle: `总决赛净胜 ${top.netScore >= 0 ? `+${top.netScore}` : top.netScore} 分 · ${top.wins} 次胡牌 · 场均 ${top.avgScore >= 0 ? `+${top.avgScore}` : top.avgScore}`,
    };
  }, [fmt.layout, fmt.name, stages, tournamentStatus]);

  // Ironman combined leaderboard
  const ironmanCombined = React.useMemo(() => {
    if (fmt.layout !== "ironman_3stage") return [];
    const agg = new Map<
      string,
      { strategyId: string; label: string; brandColor: string; netScore: number; wins: number; stageScores: number[] }
    >();
    stages.forEach((st, stIdx) => {
      st.standings.forEach((r) => {
        const cur = agg.get(r.strategyId) ?? {
          strategyId: r.strategyId,
          label: r.label,
          brandColor: r.brandColor,
          netScore: 0,
          wins: 0,
          stageScores: [0, 0, 0],
        };
        cur.netScore += r.netScore;
        cur.wins += r.wins;
        cur.stageScores[stIdx] = r.netScore;
        agg.set(r.strategyId, cur);
      });
    });
    return Array.from(agg.values()).sort((a, b) => b.netScore - a.netScore);
  }, [fmt.layout, stages]);

  // M3 East vs West faction score
  const derbyFactionSummary = React.useMemo(() => {
    if (formatId !== "M3_east_west_derby") return null;
    const finals = stages.find((s) => s.isFinals);
    if (!finals || finals.roundRecords.length === 0) return null;
    let overseas = 0;
    let domestic = 0;
    for (const r of finals.standings) {
      if (r.faction === "海外") overseas += r.netScore;
      else if (r.faction === "国产") domestic += r.netScore;
    }
    return { overseas, domestic };
  }, [formatId, stages]);

  return (
    <div className="space-y-4">
      {/* Championship Finale Podium Banner */}
      {championSummary && (
        <div className="relative overflow-hidden rounded-xl border-2 border-[#d99b26] bg-gradient-to-r from-[#231910] via-[#342415] to-[#1f3b2e] px-5 py-4 text-[#fff8e7] shadow-[0_8px_24px_rgba(68,48,24,0.22)]">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3.5">
              <div
                className="flex h-12 w-12 items-center justify-center rounded-full border-2 border-[#f5c85b] shadow-lg"
                style={{ backgroundColor: championSummary.brandColor }}
              >
                <Crown className="h-6 w-6 text-white" />
              </div>
              <div>
                <div className="flex items-center gap-2 text-xs font-bold tracking-widest text-[#f5c85b]">
                  <Sparkles className="h-3.5 w-3.5" />
                  <span>{championSummary.title}</span>
                </div>
                <div className="mt-0.5 text-xl font-black tracking-wide text-white">
                  {championSummary.winner}
                </div>
                <div className="text-xs font-medium text-[#e5d4b3]">
                  {championSummary.subtitle}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2 rounded-lg border border-[#f5c85b]/35 bg-white/10 px-3 py-1.5 text-xs font-bold text-[#fde6a8]">
              <Award className="h-4 w-4 text-[#f5c85b]" />
              <span>点击下方任意场次或局数胶囊，可随时慢模拟复盘</span>
            </div>
          </div>
        </div>
      )}

      {/* Layout 1: NBA 4-Group Symmetrical Playoff Bracket (Left 2 -> Center Finals <- Right 2) */}
      {fmt.layout === "nba_4group" && (
        <div className="rounded-xl border border-[#d6c29f] bg-[#fbf6ec]/90 p-4 shadow-inner">
          <div className="mb-3 flex items-center justify-between text-[11px] font-black tracking-widest text-[#7d674b]">
            <span>◀ 左半区 · 分区小组赛</span>
            <span className="text-[#b57816]">🏆 巅峰总决赛 🏆</span>
            <span>右半区 · 分区小组赛 ▶</span>
          </div>
          <div className="grid grid-cols-1 gap-4 lg:flex lg:items-center lg:gap-0">
            {/* Left Conference (2 groups) */}
            <div className="flex-1 space-y-4">
              {stages
                .filter((s) => s.zone === "left")
                .map((st) => (
                  <StageCard
                    key={st.stageId}
                    stage={st}
                    roundsPerStage={roundsPerStage}
                    isActiveLive={activeLiveMatch?.stageId === st.stageId}
                    isBatchLoading={batchLoadingStageId === st.stageId}
                    onWatchLive={handleWatchLive}
                    onFastSim={handleFastSim}
                    compact
                  />
                ))}
            </div>

            <PlayoffForkSvg
              side="left"
              topDone={stages.filter((s) => s.zone === "left")[0]?.status === "completed"}
              bottomDone={stages.filter((s) => s.zone === "left")[1]?.status === "completed"}
            />

            {/* Center Finals */}
            <div className="lg:w-[290px] xl:w-[320px] shrink-0">
              {stages
                .filter((s) => s.zone === "center")
                .map((st) => (
                  <StageCard
                    key={st.stageId}
                    stage={st}
                    roundsPerStage={roundsPerStage}
                    isActiveLive={activeLiveMatch?.stageId === st.stageId}
                    isBatchLoading={batchLoadingStageId === st.stageId}
                    onWatchLive={handleWatchLive}
                    onFastSim={handleFastSim}
                  />
                ))}
            </div>

            <PlayoffForkSvg
              side="right"
              topDone={stages.filter((s) => s.zone === "right")[0]?.status === "completed"}
              bottomDone={stages.filter((s) => s.zone === "right")[1]?.status === "completed"}
            />

            {/* Right Conference (2 groups) */}
            <div className="flex-1 space-y-4">
              {stages
                .filter((s) => s.zone === "right")
                .map((st) => (
                  <StageCard
                    key={st.stageId}
                    stage={st}
                    roundsPerStage={roundsPerStage}
                    isActiveLive={activeLiveMatch?.stageId === st.stageId}
                    isBatchLoading={batchLoadingStageId === st.stageId}
                    onWatchLive={handleWatchLive}
                    onFastSim={handleFastSim}
                    compact
                  />
                ))}
            </div>
          </div>
        </div>
      )}

      {/* Layout 2: NBA East/West Conference Finals -> Grand Finals */}
      {fmt.layout === "nba_2conf" && (
        <div className="rounded-xl border border-[#d6c29f] bg-[#fbf6ec]/90 p-4 shadow-inner">
          <div className="grid grid-cols-1 gap-4 lg:flex lg:items-center lg:gap-0">
            <div className="flex-1">
              {stages
                .filter((s) => s.zone === "left")
                .map((st) => (
                  <StageCard
                    key={st.stageId}
                    stage={st}
                    roundsPerStage={roundsPerStage}
                    isActiveLive={activeLiveMatch?.stageId === st.stageId}
                    isBatchLoading={batchLoadingStageId === st.stageId}
                    onWatchLive={handleWatchLive}
                    onFastSim={handleFastSim}
                  />
                ))}
            </div>

            <SingleArrowSvg
              lit={stages.filter((s) => s.zone === "left")[0]?.status === "completed"}
            />

            <div className="lg:w-[320px] xl:w-[350px] shrink-0 space-y-2.5">
              {stages
                .filter((s) => s.zone === "center")
                .map((st) => (
                  <StageCard
                    key={st.stageId}
                    stage={st}
                    roundsPerStage={roundsPerStage}
                    isActiveLive={activeLiveMatch?.stageId === st.stageId}
                    isBatchLoading={batchLoadingStageId === st.stageId}
                    onWatchLive={handleWatchLive}
                    onFastSim={handleFastSim}
                  />
                ))}
              {derbyFactionSummary && (
                <div className="flex items-center justify-between rounded-lg border border-[#d6c29f] bg-white px-3 py-2 text-xs font-black">
                  <span className="text-[#c2410c]">
                    海外阵营：{derbyFactionSummary.overseas >= 0 ? `+${derbyFactionSummary.overseas}` : derbyFactionSummary.overseas}
                  </span>
                  <span className="text-[#9c876c]">VS</span>
                  <span className="text-[#1d4ed8]">
                    国产阵营：{derbyFactionSummary.domestic >= 0 ? `+${derbyFactionSummary.domestic}` : derbyFactionSummary.domestic}
                  </span>
                </div>
              )}
            </div>

            <div className="hidden lg:flex w-10 shrink-0 items-center justify-center rotate-180" aria-hidden="true">
              <SingleArrowSvg
                lit={stages.filter((s) => s.zone === "right")[0]?.status === "completed"}
              />
            </div>

            <div className="flex-1">
              {stages
                .filter((s) => s.zone === "right")
                .map((st) => (
                  <StageCard
                    key={st.stageId}
                    stage={st}
                    roundsPerStage={roundsPerStage}
                    isActiveLive={activeLiveMatch?.stageId === st.stageId}
                    isBatchLoading={batchLoadingStageId === st.stageId}
                    onWatchLive={handleWatchLive}
                    onFastSim={handleFastSim}
                  />
                ))}
            </div>
          </div>
        </div>
      )}

      {/* Layout 3: 1v3 Boss Raid */}
      {fmt.layout === "boss_raid" && (
        <div className="space-y-3 rounded-xl border border-[#d6c29f] bg-[#fbf6ec]/90 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#e06d3b]/45 bg-gradient-to-r from-[#fff3ec] to-[#fef7e6] px-4 py-2.5">
            <div className="flex items-center gap-2 text-sm font-black text-[#9a3b14]">
              <Shield className="h-4 w-4 text-[#e06d3b]" />
              <span>守擂大魔王：Claude Sonnet 5.5 × 3 克隆体联合坐镇</span>
            </div>
            <span className="text-xs font-bold text-[#8a5713]">
              4 位挑战者轮番 1v3 单挑，比拼逆风净胜分
            </span>
          </div>
          <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
            {stages.map((st) => (
              <StageCard
                key={st.stageId}
                stage={st}
                roundsPerStage={roundsPerStage}
                isActiveLive={activeLiveMatch?.stageId === st.stageId}
                isBatchLoading={batchLoadingStageId === st.stageId}
                onWatchLive={handleWatchLive}
                onFastSim={handleFastSim}
              />
            ))}
          </div>
        </div>
      )}

      {/* Layout 4: Ironman 3-Stage Variant Showdown */}
      {fmt.layout === "ironman_3stage" && (
        <div className="space-y-4 rounded-xl border border-[#d6c29f] bg-[#fbf6ec]/90 p-4">
          <div className="grid grid-cols-1 gap-3 lg:flex lg:items-stretch lg:gap-0">
            {stages.map((st, idx) => (
              <React.Fragment key={st.stageId}>
                <div className="flex-1">
                  <StageCard
                    stage={st}
                    roundsPerStage={roundsPerStage}
                    isActiveLive={activeLiveMatch?.stageId === st.stageId}
                    isBatchLoading={batchLoadingStageId === st.stageId}
                    onWatchLive={handleWatchLive}
                    onFastSim={handleFastSim}
                  />
                </div>
                {idx < stages.length - 1 && (
                  <SingleArrowSvg lit={st.status === "completed"} />
                )}
              </React.Fragment>
            ))}
          </div>

          {ironmanCombined.length > 0 && (
            <div className="rounded-lg border border-[#d8c4a0] bg-white p-3">
              <div className="mb-2 text-xs font-black text-[#4a3928]">
                🏅 三项全能累计总分榜（无封顶 + 一胡即止 + 标准血战）
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {ironmanCombined.map((item, idx) => (
                  <div
                    key={item.strategyId}
                    className="relative flex items-center justify-between overflow-hidden rounded border border-[#e5d6bc] bg-[#fffdf8] px-3 py-2 text-xs"
                  >
                    <span
                      className="absolute inset-y-0 left-0 w-1"
                      style={{ backgroundColor: item.brandColor }}
                    />
                    <div className="ml-1 min-w-0">
                      <div className="truncate font-black text-[#2a1f14]">
                        #{idx + 1} {item.label}
                      </div>
                      <div className="text-[10px] font-semibold text-[#826c50]">
                        {item.wins} 胡 · 分段{" "}
                        {item.stageScores.map((s) => (s >= 0 ? `+${s}` : `${s}`)).join(" / ")}
                      </div>
                    </div>
                    <span
                      className={`font-mono text-sm font-black ${
                        item.netScore >= 0 ? "text-[#15803d]" : "text-[#b91c1c]"
                      }`}
                    >
                      {item.netScore >= 0 ? `+${item.netScore}` : item.netScore}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Layout 5: Custom Single Series */}
      {fmt.layout === "custom_single" && (
        <div className="mx-auto max-w-2xl rounded-xl border border-[#d6c29f] bg-[#fbf6ec]/90 p-4">
          {stages.map((st) => (
            <StageCard
              key={st.stageId}
              stage={st}
              roundsPerStage={roundsPerStage}
              isActiveLive={activeLiveMatch?.stageId === st.stageId}
              isBatchLoading={batchLoadingStageId === st.stageId}
              onWatchLive={handleWatchLive}
              onFastSim={handleFastSim}
            />
          ))}
        </div>
      )}
    </div>
  );
};
