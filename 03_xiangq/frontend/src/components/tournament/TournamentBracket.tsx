import React from "react";
import { Crown, Eye, Loader2, Trophy, Zap } from "lucide-react";
import {
  TOURNAMENT_FORMATS,
  getModelMeta,
  type TournamentFormatId,
} from "../../data/tournamentFormats";
import type { BracketMatch } from "../../store/useTournamentStore";
import type { ThemeMode } from "../../types/xiangqi";

interface MatchNodeCardProps {
  match: BracketMatch;
  theme: ThemeMode;
  isLive: boolean;
  isSimulating: boolean;
  busy: boolean;
  onWatch: (match: BracketMatch) => void;
  onSimulate: (matchId: string) => void;
}

const MatchNodeCard: React.FC<MatchNodeCardProps> = ({
  match,
  theme,
  isLive,
  isSimulating,
  busy,
  onWatch,
  onSimulate,
}) => {
  const isObsidian = theme === "obsidian";
  const isDone = match.status === "completed";
  const isReady = match.status === "ready" || match.status === "running" || isDone;
  const hasBoth = Boolean(match.red && match.black);

  const redMeta = getModelMeta(match.red);
  const blackMeta = getModelMeta(match.black);
  const redWon = isDone && match.winnerStrategyId === match.red;
  const blackWon = isDone && match.winnerStrategyId === match.black;

  const borderCls = match.isFinals
    ? isDone
      ? "border-[#e4ba67] ring-2 ring-[#d4a853]/45"
      : "border-[#d4a853]/70"
    : isLive
      ? "border-emerald-500 ring-2 ring-emerald-500/30"
      : isDone
        ? "border-emerald-600/45"
        : isObsidian
          ? "border-[#d4a853]/25"
          : "border-[#b88d44]/45";

  const bgCls = isObsidian
    ? match.isFinals
      ? "bg-gradient-to-b from-[#2a1d11] to-[#1a120b]"
      : "bg-[#1a120d]/95"
    : match.isFinals
      ? "bg-gradient-to-b from-[#fff9eb] to-[#f7e8c6]"
      : "bg-[#fbf4e6]/95";

  return (
    <div
      className={`flex min-w-0 flex-col gap-2.5 rounded-[4px] border p-3 shadow-sm transition-all ${borderCls} ${bgCls}`}
    >
      {/* Header */}
      <div className="flex items-center justify-between gap-1.5 border-b border-current/12 pb-1.5 text-[11px]">
        <span className="flex min-w-0 items-center gap-1 truncate font-bold text-[#d4a853]">
          {match.isFinals && <Trophy className="h-3.5 w-3.5 shrink-0" />}
          <span className="truncate">{match.title}</span>
        </span>
        <span
          className={`shrink-0 rounded-[2px] px-1.5 py-0.5 font-mono text-[9px] font-semibold ${
            isDone
              ? "bg-emerald-600/20 text-emerald-400"
              : isLive
                ? "animate-pulse bg-amber-500/20 text-amber-400"
                : hasBoth
                  ? "bg-[#d4a853]/15 text-[#d4a853]"
                  : "bg-current/10 opacity-55"
          }`}
        >
          {isDone
            ? `${match.totalPlies ?? 0}步`
            : isLive
              ? "激战"
              : hasBoth
                ? "待战"
                : "待定"}
        </span>
      </div>

      {/* Red Row */}
      <div
        title={redMeta.label}
        className={`flex items-center justify-between gap-1.5 rounded-[2px] border px-2 py-1.5 text-xs ${
          redWon
            ? "border-[#d4a853] bg-[#a51818]/25 font-bold"
            : "border-[#b91c1c]/30 bg-[#b91c1c]/10"
        }`}
      >
        <div className="flex min-w-0 items-center gap-1.5">
          <span
            className="h-2 w-2 shrink-0 rounded-full"
            style={{ backgroundColor: match.red ? redMeta.color : "#64748b" }}
          />
          <span className="truncate font-semibold">{redMeta.short}</span>
        </div>
        {redWon && <Crown className="h-3.5 w-3.5 shrink-0 text-[#f5c451]" />}
      </div>

      {/* Black Row */}
      <div
        title={blackMeta.label}
        className={`flex items-center justify-between gap-1.5 rounded-[2px] border px-2 py-1.5 text-xs ${
          blackWon
            ? "border-[#d4a853] bg-emerald-700/25 font-bold"
            : "border-current/15 bg-black/15"
        }`}
      >
        <div className="flex min-w-0 items-center gap-1.5">
          <span
            className="h-2 w-2 shrink-0 rounded-full"
            style={{ backgroundColor: match.black ? blackMeta.color : "#64748b" }}
          />
          <span className="truncate font-semibold">{blackMeta.short}</span>
        </div>
        {blackWon && <Crown className="h-3.5 w-3.5 shrink-0 text-[#f5c451]" />}
      </div>

      {/* Dual Action Buttons: Watch Live & Fast Simulate */}
      <div className="grid grid-cols-2 gap-1.5 pt-1">
        <button
          disabled={!hasBoth || busy}
          onClick={() => onWatch(match)}
          className="inline-flex items-center justify-center gap-1 rounded-[2px] border border-[#b91c1c]/60 bg-[#a51818]/90 px-2 py-1.5 text-[11px] font-bold text-[#fff8e7] hover:bg-[#b91c1c] disabled:opacity-35"
        >
          <Eye className="h-3 w-3 shrink-0" />
          <span className="truncate">{isDone ? "重看" : "观战"}</span>
        </button>

        <button
          disabled={!hasBoth || !isReady || busy}
          onClick={() => onSimulate(match.id)}
          className="inline-flex items-center justify-center gap-1 rounded-[2px] border border-[#d4a853]/55 bg-[#d4a853]/18 px-2 py-1.5 text-[11px] font-bold text-[#d4a853] hover:bg-[#d4a853]/28 disabled:opacity-35"
        >
          {isSimulating ? (
            <Loader2 className="h-3 w-3 shrink-0 animate-spin" />
          ) : (
            <Zap className="h-3 w-3 shrink-0" />
          )}
          <span className="truncate">{isSimulating ? "推演" : isDone ? "重跑" : "模拟"}</span>
        </button>
      </div>
    </div>
  );
};

interface TournamentBracketProps {
  formatId: TournamentFormatId;
  matches: BracketMatch[];
  theme: ThemeMode;
  activeLiveMatchId: string | null;
  simulatingMatchId: string | null;
  simulatingAll: boolean;
  onWatch: (match: BracketMatch) => void;
  onSimulate: (matchId: string) => void;
}

export const TournamentBracket: React.FC<TournamentBracketProps> = ({
  formatId,
  matches,
  theme,
  activeLiveMatchId,
  simulatingMatchId,
  simulatingAll,
  onWatch,
  onSimulate,
}) => {
  const busy = Boolean(simulatingMatchId) || simulatingAll;
  const byId = (id: string) => matches.find((m) => m.id === id);
  const fmtMeta = TOURNAMENT_FORMATS.find((f) => f.id === formatId);

  const is8Bracket =
    formatId === "M1_playoff_championship" ||
    formatId === "M2_family_masters" ||
    formatId === "M3_east_west_derby" ||
    formatId === "M4_darkhorse_cup" ||
    formatId === "M6_custom_8";

  // Compact 1-screen 5-Column Symmetric Playoff Bracket (fits 1280px cleanly with zero horizontal scroll)
  if (is8Bracket) {
    const qf1 = byId("qf1");
    const qf2 = byId("qf2");
    const sf1 = byId("sf1");
    const fin = byId("finals");
    const sf2 = byId("sf2");
    const qf3 = byId("qf3");
    const qf4 = byId("qf4");
    const champMeta = getModelMeta(fin?.winnerStrategyId);

    return (
      <div className="w-full py-2">
        <div className="grid w-full grid-cols-[minmax(0,1fr)_16px_minmax(0,1fr)_16px_minmax(0,1.08fr)_16px_minmax(0,1fr)_16px_minmax(0,1fr)] items-center">
          {/* Col 1: Left Quarterfinals */}
          <div className="flex min-w-0 flex-col gap-7">
            <div className="text-center text-xs font-bold tracking-wider opacity-70">
              {fmtMeta?.leftTitle ?? "上半区"} · 1/4
            </div>
            {qf1 && (
              <MatchNodeCard
                match={qf1} theme={theme} isLive={activeLiveMatchId === qf1.id}
                isSimulating={simulatingMatchId === qf1.id} busy={busy}
                onWatch={onWatch} onSimulate={onSimulate}
              />
            )}
            {qf2 && (
              <MatchNodeCard
                match={qf2} theme={theme} isLive={activeLiveMatchId === qf2.id}
                isSimulating={simulatingMatchId === qf2.id} busy={busy}
                onWatch={onWatch} onSimulate={onSimulate}
              />
            )}
          </div>

          {/* Connector Left QF -> SF */}
          <div className="mt-7 flex h-56 items-center justify-center">
            <div className="h-full w-2 rounded-r border-y-2 border-r-2 border-[#d4a853]/45" />
            <div className="h-0.5 w-2 bg-[#d4a853]/45" />
          </div>

          {/* Col 2: Left Semifinal */}
          <div className="flex min-w-0 flex-col gap-3">
            <div className="text-center text-xs font-bold tracking-wider opacity-70">
              {fmtMeta?.leftTitle ?? "上半区"}决赛
            </div>
            {sf1 && (
              <MatchNodeCard
                match={sf1} theme={theme} isLive={activeLiveMatchId === sf1.id}
                isSimulating={simulatingMatchId === sf1.id} busy={busy}
                onWatch={onWatch} onSimulate={onSimulate}
              />
            )}
          </div>

          {/* Connector Left SF -> Finals */}
          <div className="mt-6 flex items-center justify-center">
            <div className="h-0.5 w-full bg-[#d4a853]/60" />
          </div>

          {/* Col 3: Center Championship Finals */}
          <div className="flex min-w-0 flex-col gap-3.5">
            <div className="flex items-center justify-center gap-1.5 text-sm font-black tracking-wider text-[#d4a853]">
              <Trophy className="h-4 w-4 shrink-0" />
              <span className="truncate">{fmtMeta?.finalsTitle ?? "巅峰总决赛"}</span>
            </div>
            {fin && (
              <MatchNodeCard
                match={fin} theme={theme} isLive={activeLiveMatchId === fin.id}
                isSimulating={simulatingMatchId === fin.id} busy={busy}
                onWatch={onWatch} onSimulate={onSimulate}
              />
            )}
            {fin?.status === "completed" && fin.winnerStrategyId && (
              <div
                title={champMeta.label}
                className="rounded-[3px] border border-[#e4ba67] bg-[#d4a853]/20 px-2.5 py-2 text-center"
              >
                <div className="text-[10px] tracking-widest text-[#d4a853]">本届总冠军</div>
                <div className="mt-0.5 flex items-center justify-center gap-1 text-xs font-black text-[#f5c451]">
                  <Crown className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate">{champMeta.short}</span>
                </div>
              </div>
            )}
          </div>

          {/* Connector Finals <- Right SF */}
          <div className="mt-6 flex items-center justify-center">
            <div className="h-0.5 w-full bg-[#d4a853]/60" />
          </div>

          {/* Col 4: Right Semifinal */}
          <div className="flex min-w-0 flex-col gap-3">
            <div className="text-center text-xs font-bold tracking-wider opacity-70">
              {fmtMeta?.rightTitle ?? "下半区"}决赛
            </div>
            {sf2 && (
              <MatchNodeCard
                match={sf2} theme={theme} isLive={activeLiveMatchId === sf2.id}
                isSimulating={simulatingMatchId === sf2.id} busy={busy}
                onWatch={onWatch} onSimulate={onSimulate}
              />
            )}
          </div>

          {/* Connector Right SF <- Right QF */}
          <div className="mt-7 flex h-56 items-center justify-center">
            <div className="h-0.5 w-2 bg-[#d4a853]/45" />
            <div className="h-full w-2 rounded-l border-y-2 border-l-2 border-[#d4a853]/45" />
          </div>

          {/* Col 5: Right Quarterfinals */}
          <div className="flex min-w-0 flex-col gap-7">
            <div className="text-center text-xs font-bold tracking-wider opacity-70">
              {fmtMeta?.rightTitle ?? "下半区"} · 1/4
            </div>
            {qf3 && (
              <MatchNodeCard
                match={qf3} theme={theme} isLive={activeLiveMatchId === qf3.id}
                isSimulating={simulatingMatchId === qf3.id} busy={busy}
                onWatch={onWatch} onSimulate={onSimulate}
              />
            )}
            {qf4 && (
              <MatchNodeCard
                match={qf4} theme={theme} isLive={activeLiveMatchId === qf4.id}
                isSimulating={simulatingMatchId === qf4.id} busy={busy}
                onWatch={onWatch} onSimulate={onSimulate}
              />
            )}
          </div>
        </div>
      </div>
    );
  }

  // Boss Raid Grid
  return (
    <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
      {matches.map((m) => (
        <MatchNodeCard
          key={m.id}
          match={m}
          theme={theme}
          isLive={activeLiveMatchId === m.id}
          isSimulating={simulatingMatchId === m.id}
          busy={busy}
          onWatch={onWatch}
          onSimulate={onSimulate}
        />
      ))}
    </div>
  );
};
