import React, { useMemo } from "react";
import {
  AlertCircle,
  Eye,
  Gauge,
  Loader2,
  Play,
  RotateCcw,
  Sliders,
  Trophy,
  Zap,
} from "lucide-react";
import {
  ModelFamilySelector,
  inferFamilyMeta,
  type FamilyOptionItem,
} from "../components/common/ModelFamilySelector";
import { TournamentBracket } from "../components/tournament/TournamentBracket";
import {
  AI_SPEED_PRESETS,
  TOURNAMENT_FORMATS,
  getTournamentFormat,
} from "../data/tournamentFormats";
import { useGameStore } from "../stores/gameStore";
import {
  useTournamentStore,
  type CustomRuleVariant,
} from "../stores/tournamentStore";

export const TournamentPage: React.FC = () => {
  const { meta, setTab, snapshot } = useGameStore();
  const {
    formatId,
    roundsPerStage,
    baseSeed,
    rotateSeats,
    aiDelaySeconds,
    autoAdvance,
    customStrategies,
    customRuleVariant,
    stages,
    tournamentStatus,
    activeLiveMatch,
    batchRunningAll,
    error,
    selectFormat,
    setRoundsPerStage,
    setBaseSeed,
    setRotateSeats,
    setAiDelaySeconds,
    setAutoAdvance,
    setCustomStrategy,
    setCustomRuleVariant,
    resetTournament,
    clearError,
    startOrContinueLiveTournament,
    fastSimulateAll,
  } = useTournamentStore();

  const fmt = getTournamentFormat(formatId);

  const strategyFamilyItems = useMemo<FamilyOptionItem[]>(() => {
    const rawItems =
      meta?.strategy_items && meta.strategy_items.length > 0
        ? meta.strategy_items
        : (meta?.strategies ?? []).map((st) => ({
            strategy_id: st,
            label: st,
            source: "builtin",
            model_label: undefined as string | undefined,
            family_id: undefined as string | undefined,
            family_label: undefined as string | undefined,
            tier_note: undefined as string | undefined,
          }));
    return rawItems.map((st) => {
      const fb = inferFamilyMeta(st.strategy_id);
      return {
        value: st.strategy_id,
        label: st.model_label || st.label,
        familyId: st.family_id || fb.familyId,
        familyLabel: st.family_label || fb.familyLabel,
        badge: st.tier_note,
      };
    });
  }, [meta?.strategy_items, meta?.strategies]);

  const totalStages = stages.length;
  const completedStages = stages.filter((s) => s.status === "completed").length;
  const totalPlayedRounds = stages.reduce((acc, s) => acc + s.roundRecords.length, 0);
  const totalPlannedRounds = totalStages * roundsPerStage;

  return (
    <div className="hall-backdrop flex-1 px-4 py-4 lg:px-6">
      <div className="mx-auto max-w-[1480px] space-y-4">
        {/* Top Title & Quick Status */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Trophy className="h-5 w-5 text-[#c98817]" />
              <h1 className="text-lg font-black tracking-wide text-[#2a1f14]">
                赛制锦标赛 · NBA 季后赛视觉对阵图
              </h1>
              <span className="rounded border border-[#d6c29f] bg-[#fbf5e8] px-2 py-0.5 text-[11px] font-bold text-[#7a6142]">
                {completedStages}/{totalStages} 赛场完赛 · {totalPlayedRounds}/{totalPlannedRounds} 局
              </span>
            </div>
            <p className="mt-0.5 text-xs font-medium text-[#755f44]">
              选择下方任意赛制快捷卡片即可预览对阵图；支持逐场真实慢模拟观战（可实时调速）与一键极速快算。
            </p>
          </div>

          {activeLiveMatch && snapshot && (
            <button
              type="button"
              onClick={() => setTab("table")}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#155d41] bg-[#1b6e4e] px-3 py-1.5 text-xs font-black text-white shadow-sm hover:bg-[#14583e] cursor-pointer"
            >
              <Eye className="h-3.5 w-3.5" />
              <span>
                返回正在进行的牌桌（{activeLiveMatch.stageTitle} 第 {activeLiveMatch.roundIndex + 1} 局）
              </span>
            </button>
          )}
        </div>

        {/* Error Alert */}
        {error && (
          <div className="flex items-center justify-between gap-2 rounded-lg border border-[#e08b8b] bg-[#fef2f2] px-3.5 py-2 text-xs font-bold text-[#991b1b]">
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
            <button
              type="button"
              onClick={clearError}
              className="rounded px-2 py-0.5 text-[11px] hover:bg-[#fee2e2] cursor-pointer"
            >
              关闭
            </button>
          </div>
        )}

        {/* 7 Tournament Format Shortcut Cards */}
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-7">
          {TOURNAMENT_FORMATS.map((item) => {
            const selected = item.id === formatId;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => selectFormat(item.id)}
                className={`group flex flex-col justify-between rounded-lg border p-2.5 text-left transition-all cursor-pointer ${
                  selected
                    ? "border-[#1b6e4e] bg-gradient-to-b from-[#eefaf3] to-[#fffdf8] ring-2 ring-[#1b6e4e]/25 shadow-sm"
                    : "border-[#dac8aa] bg-[#fffdf9] hover:border-[#b8832a] hover:bg-[#fffaf0]"
                }`}
              >
                <div>
                  <div className="flex items-center justify-between gap-1">
                    <span
                      className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-black ${
                        selected
                          ? "bg-[#1b6e4e] text-white"
                          : "bg-[#f2e8d5] text-[#6d583e] group-hover:bg-[#e8d5b3]"
                      }`}
                    >
                      {item.code}
                    </span>
                    <span className="truncate rounded bg-[#faf4e8] px-1.5 py-0.5 text-[10px] font-bold text-[#8a6a3d]">
                      {item.tag}
                    </span>
                  </div>
                  <div className="mt-1.5 text-xs font-black text-[#2a1f14]">
                    {item.shortName}
                  </div>
                </div>
                <div className="mt-1 line-clamp-2 text-[10px] leading-snug font-medium text-[#7b664b]">
                  {item.highlight}
                </div>
              </button>
            );
          })}
        </div>

        {/* Control Bar: Selected Format Info + AI Speed Control + Action Buttons */}
        <div className="rounded-xl border border-[#d6c29f] bg-[#fffdf8] p-3.5 shadow-[0_2px_10px_rgba(79,56,28,0.06)]">
          <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-[#efe3cd]">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded bg-[#1b6e4e] px-2 py-0.5 font-mono text-xs font-black text-white">
                  {fmt.code}
                </span>
                <h2 className="text-sm font-black text-[#2a1f14]">{fmt.name}</h2>
                <span className="rounded border border-[#e3cfa9] bg-[#fdf5e4] px-2 py-0.5 text-[11px] font-bold text-[#8a5713]">
                  {fmt.tag}
                </span>
              </div>
              <p className="mt-1 text-xs font-medium text-[#6f5a40]">{fmt.desc}</p>
            </div>

            {/* Primary Actions */}
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={batchRunningAll}
                onClick={() => void startOrContinueLiveTournament()}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#155d41] bg-[#1b6e4e] px-4 py-2 text-xs font-black text-white shadow-sm hover:bg-[#14583e] disabled:opacity-45 transition cursor-pointer"
              >
                <Play className="h-3.5 w-3.5 fill-current" />
                <span>
                  {tournamentStatus === "completed"
                    ? "慢模拟回看总决赛"
                    : totalPlayedRounds > 0
                      ? "继续慢模拟观战"
                      : "慢模拟开赛（实时看牌桌）"}
                </span>
              </button>

              <button
                type="button"
                disabled={batchRunningAll || tournamentStatus === "completed"}
                onClick={() => void fastSimulateAll()}
                title="后端高速跑完所有赛场并点亮对阵图，之后仍可点任意场次慢模拟回看"
                className="inline-flex items-center gap-1.5 rounded-md border border-[#d49a34] bg-[#fef5df] px-3.5 py-2 text-xs font-black text-[#8f5509] hover:bg-[#fde9bd] disabled:opacity-45 transition cursor-pointer"
              >
                {batchRunningAll ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Zap className="h-3.5 w-3.5" />
                )}
                <span>{batchRunningAll ? "高速演算中…" : "一键快算全赛"}</span>
              </button>

              <button
                type="button"
                disabled={batchRunningAll}
                onClick={resetTournament}
                className="inline-flex items-center gap-1 rounded-md border border-[#d4c09c] bg-white px-3 py-2 text-xs font-bold text-[#5a4630] hover:border-[#b8832a] hover:bg-[#faf4e8] disabled:opacity-45 transition cursor-pointer"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span>重置</span>
              </button>
            </div>
          </div>

          {/* Second Row: AI Speed Controls & Match Parameters */}
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            {/* AI Out-card Speed Controller */}
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex items-center gap-1 text-xs font-black text-[#4a3928]">
                <Gauge className="h-4 w-4 text-[#b87b1e]" />
                <span>AI 出牌速度：</span>
              </div>
              <div className="flex flex-wrap items-center gap-1">
                {AI_SPEED_PRESETS.map((p) => {
                  const active = Math.abs(aiDelaySeconds - p.delaySeconds) < 0.025;
                  return (
                    <button
                      key={p.id}
                      type="button"
                      title={p.desc}
                      onClick={() => setAiDelaySeconds(p.delaySeconds)}
                      className={`rounded border px-2 py-0.5 text-[11px] font-bold transition cursor-pointer ${
                        active
                          ? "border-[#1b6e4e] bg-[#1b6e4e] text-white"
                          : "border-[#dac8aa] bg-[#faf4e8] text-[#5c4934] hover:border-[#b8832a]"
                      }`}
                    >
                      {p.label}
                    </button>
                  );
                })}
              </div>
              <div className="flex items-center gap-1.5 pl-1">
                <input
                  type="range"
                  min={0.05}
                  max={2.5}
                  step={0.05}
                  value={aiDelaySeconds}
                  onChange={(e) => setAiDelaySeconds(Number(e.target.value))}
                  aria-label="AI 出牌延迟秒数"
                  className="w-24 accent-[#1b6e4e] cursor-pointer"
                />
                <span className="w-11 font-mono text-xs font-black text-[#8a5713]">
                  {aiDelaySeconds.toFixed(2)}s
                </span>
              </div>
            </div>

            {/* Rounds, Seed & Auto-Advance */}
            <div className="flex flex-wrap items-center gap-3 text-xs font-bold text-[#5c4934]">
              <div className="flex items-center gap-1">
                <span className="text-[#7d674b]">每组局数：</span>
                {[1, 2, 4, 8, 12].map((n) => (
                  <button
                    key={n}
                    type="button"
                    onClick={() => setRoundsPerStage(n)}
                    className={`rounded border px-2 py-0.5 font-mono text-[11px] font-black transition cursor-pointer ${
                      roundsPerStage === n
                        ? "border-[#b87b1e] bg-[#fdf1d6] text-[#8a520c]"
                        : "border-[#dfd0b6] bg-white text-[#6d583e] hover:border-[#b8832a]"
                    }`}
                  >
                    {n}局
                  </button>
                ))}
              </div>

              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={rotateSeats}
                  onChange={(e) => setRotateSeats(e.target.checked)}
                  className="accent-[#1b6e4e]"
                />
                <span>换座轮转</span>
              </label>

              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoAdvance}
                  onChange={(e) => setAutoAdvance(e.target.checked)}
                  className="accent-[#1b6e4e]"
                />
                <span>自动连播</span>
              </label>

              <div className="flex items-center gap-1">
                <span className="text-[#7d674b]">种子：</span>
                <input
                  type="number"
                  value={baseSeed}
                  onChange={(e) => setBaseSeed(Number(e.target.value))}
                  className="w-16 rounded border border-[#d6c29f] bg-white px-1.5 py-0.5 font-mono text-xs font-bold text-[#2a1f14]"
                />
              </div>
            </div>
          </div>

          {/* M7 Custom Series Configuration Drawer */}
          {formatId === "M7_custom_series" && (
            <div className="mt-3 rounded-lg border border-[#e3d2b4] bg-[#faf4e8] p-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-xs font-black text-[#4a3928]">
                  <Sliders className="h-3.5 w-3.5 text-[#1b6e4e]" />
                  <span>自定义 4 席参赛 AI 与规则变体</span>
                </div>
                <div className="flex items-center gap-1.5">
                  {(
                    [
                      { id: "standard", label: "标准血战到底" },
                      { id: "uncapped", label: "无封顶豪赌（杠钱翻倍）" },
                      { id: "single_win", label: "一胡即止速决" },
                    ] as { id: CustomRuleVariant; label: string }[]
                  ).map((rv) => (
                    <button
                      key={rv.id}
                      type="button"
                      onClick={() => setCustomRuleVariant(rv.id)}
                      className={`rounded border px-2 py-0.5 text-[11px] font-bold transition cursor-pointer ${
                        customRuleVariant === rv.id
                          ? "border-[#1b6e4e] bg-[#1b6e4e] text-white"
                          : "border-[#d6c29f] bg-white text-[#5c4934] hover:border-[#b8832a]"
                      }`}
                    >
                      {rv.label}
                    </button>
                  ))}
                </div>
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">
                {["东家（席0）", "南家（席1）", "西家（席2）", "北家（席3）"].map(
                  (seatTitle, idx) => (
                    <div
                      key={seatTitle}
                      className="rounded border border-[#dfd0b6] bg-white p-2"
                    >
                      <div className="mb-1 text-[11px] font-black text-[#6f5a40]">
                        {seatTitle}
                      </div>
                      <ModelFamilySelector
                        items={strategyFamilyItems}
                        value={customStrategies[idx]}
                        onChange={(val) => setCustomStrategy(idx, val)}
                        compact
                        familyAriaLabel={`${seatTitle}厂商`}
                        itemAriaLabel={`${seatTitle}模型`}
                      />
                    </div>
                  )
                )}
              </div>
            </div>
          )}
        </div>

        {/* Visual NBA Playoff Bracket */}
        <TournamentBracket />
      </div>
    </div>
  );
};
