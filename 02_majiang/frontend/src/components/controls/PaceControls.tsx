import React from "react";
import {
  ArrowLeft,
  Award,
  Eye,
  FastForward,
  Gauge,
  MessageSquare,
  Pause,
  Play,
  SkipForward,
  Trophy,
} from "lucide-react";
import { AI_SPEED_PRESETS, getTournamentFormat } from "../../data/tournamentFormats";
import { useGameStore } from "../../stores/gameStore";
import { useTournamentStore } from "../../stores/tournamentStore";

interface TableTopBarProps {
  rightDrawer: "none" | "cheat" | "chat";
  onToggleDrawer: (drawer: "cheat" | "chat") => void;
  onShowSettlement: () => void;
}

export const PaceControls: React.FC<TableTopBarProps> = ({
  rightDrawer,
  onToggleDrawer,
  onShowSettlement,
}) => {
  const { meta, snapshot, perspective, sendCommand, setPerspective, setTab } = useGameStore();
  const {
    formatId,
    activeLiveMatch,
    autoAdvance,
    setAutoAdvance,
    setAiDelaySeconds,
    advanceToNextLiveRound,
  } = useTournamentStore();
  if (!snapshot) return null;

  const llmConnected = Boolean(meta?.llm_status?.connected);
  const { paused, delay_seconds } = snapshot.pace;
  const isFinished = snapshot.status === "finished";
  const chatCount = snapshot.state?.chat_history.length ?? 0;

  const isTournamentSession = Boolean(
    activeLiveMatch &&
      (!activeLiveMatch.sessionId || activeLiveMatch.sessionId === snapshot.session_id)
  );
  const fmt = isTournamentSession ? getTournamentFormat(formatId) : null;

  const applyDelay = (sec: number) => {
    const clamped = Math.max(0.05, Math.min(2.5, Number(sec.toFixed(2))));
    sendCommand({ type: "set_delay", delay_seconds: clamped });
    if (isTournamentSession) {
      setAiDelaySeconds(clamped);
    }
  };

  return (
    <div className="border-b border-[#d8c4a0] bg-[#fbf6ec]/95 shadow-[0_2px_8px_rgba(79,56,28,0.05)]">
      {/* Tournament Live Banner when watching a tournament match */}
      {isTournamentSession && activeLiveMatch && fmt && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e5d2af] bg-gradient-to-r from-[#223d31] via-[#1c4b39] to-[#2c3420] px-3.5 py-1.5 text-xs text-[#fff8e7]">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 rounded bg-[#d99b26] px-1.5 py-0.5 font-mono text-[10px] font-black text-[#1f160c]">
              <Trophy className="h-3 w-3" />
              {fmt.code}
            </span>
            <span className="font-black tracking-wide">{fmt.shortName}</span>
            <span className="text-[#d6c29f]">·</span>
            <span className="font-bold text-[#fde6a8]">{activeLiveMatch.stageTitle}</span>
            <span className="rounded border border-white/20 bg-white/10 px-1.5 py-0.5 font-mono text-[10px] font-bold">
              第 {activeLiveMatch.roundIndex + 1}/{activeLiveMatch.totalRounds} 局
              {activeLiveMatch.isReplayWatch ? "（回看）" : ""}
            </span>
          </div>

          <div className="flex items-center gap-2">
            {!activeLiveMatch.isReplayWatch && (
              <label className="inline-flex items-center gap-1 text-[11px] font-bold text-[#e7decb] cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoAdvance}
                  onChange={(e) => setAutoAdvance(e.target.checked)}
                  className="accent-[#f5c85b]"
                />
                <span>自动连播</span>
              </label>
            )}

            {!activeLiveMatch.isReplayWatch && (
              <button
                type="button"
                onClick={async () => {
                  const moved = await advanceToNextLiveRound();
                  if (!moved) setTab("tournament");
                }}
                className="inline-flex items-center gap-1 rounded border border-[#f5c85b]/50 bg-[#d99b26]/20 px-2 py-0.5 text-[11px] font-black text-[#fde6a8] hover:bg-[#d99b26]/35 transition cursor-pointer"
              >
                <FastForward className="h-3 w-3" />
                <span>{isFinished ? "下一局" : "切下一场"}</span>
              </button>
            )}

            <button
              type="button"
              onClick={() => setTab("tournament")}
              className="inline-flex items-center gap-1 rounded border border-white/30 bg-white/15 px-2.5 py-0.5 text-[11px] font-black text-white hover:bg-white/25 transition cursor-pointer"
            >
              <Trophy className="h-3 w-3 text-[#f5c85b]" />
              <span>返回对阵图</span>
            </button>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2 text-sm font-bold">
        {/* Left: Back + Rule Badge */}
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => setTab(isTournamentSession ? "tournament" : "lobby")}
            className="inline-flex items-center gap-1 rounded-[3px] border border-[#d4c09c] bg-white px-3 py-1 font-bold text-[#4a3928] hover:border-[#b8832a] hover:bg-[#fdf6e7] cursor-pointer"
          >
            <ArrowLeft className="h-4 w-4" />
            {isTournamentSession ? "对阵图" : "大厅"}
          </button>
          <span className="text-base font-black tracking-wide text-[#2a1f14]">
            {snapshot.display_name.split("（")[0]}
          </span>
          <span className="hidden md:inline font-mono text-xs font-bold text-[#826c50]">
            Seed {snapshot.seed}
          </span>
          {snapshot.cheat_used && (
            <span className="rounded-[2px] border border-[#c084fc] bg-[#f3e8ff] px-2 py-0.5 text-xs font-black text-[#7e22ce]">
              已用辅助
            </span>
          )}
        </div>

        {/* Center: Slow Sim Pace & AI Speed Controls */}
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={isFinished}
            onClick={() => sendCommand({ type: paused ? "resume" : "pause" })}
            className="inline-flex items-center gap-1 rounded-[3px] border border-[#155d41] bg-[#1b6e4e] px-3 py-1 font-black text-white hover:bg-[#14583e] disabled:opacity-40 cursor-pointer"
          >
            {paused ? <Play className="h-4 w-4" /> : <Pause className="h-4 w-4" />}
            {paused ? "继续" : "暂停"}
          </button>

          <button
            type="button"
            disabled={isFinished || !paused}
            onClick={() => sendCommand({ type: "step" })}
            title="暂停时可单步推进"
            className="inline-flex items-center gap-1 rounded-[3px] border border-[#d4c09c] bg-white px-3 py-1 font-bold text-[#4a3928] hover:border-[#b8832a] disabled:opacity-40 cursor-pointer"
          >
            <SkipForward className="h-4 w-4" />
            单步
          </button>

          {/* AI Out-card Speed Quick Presets + Slider */}
          <div className="flex flex-wrap items-center gap-1 rounded border border-[#dfd0b6] bg-white/80 px-2 py-0.5 text-[#5c4934]">
            <Gauge className="h-3.5 w-3.5 text-[#b87b1e]" />
            <div className="hidden sm:flex items-center gap-0.5">
              {AI_SPEED_PRESETS.slice(0, 4).map((p) => {
                const active = Math.abs(delay_seconds - p.delaySeconds) < 0.03;
                return (
                  <button
                    key={p.id}
                    type="button"
                    title={p.desc}
                    onClick={() => applyDelay(p.delaySeconds)}
                    className={`rounded px-1.5 py-0.5 text-[10px] font-black transition cursor-pointer ${
                      active
                        ? "bg-[#1b6e4e] text-white"
                        : "text-[#6d583e] hover:bg-[#f2e8d5]"
                    }`}
                  >
                    {p.shortLabel}
                  </button>
                );
              })}
            </div>
            <input
              type="range"
              min={0.05}
              max={2.5}
              step={0.05}
              value={delay_seconds}
              onChange={(e) => applyDelay(Number(e.target.value))}
              aria-label="AI 出牌速度"
              className="w-16 sm:w-20 accent-[#1b6e4e] cursor-pointer"
            />
            <span className="w-10 font-mono text-[11px] font-black text-[#8a5713]">
              {delay_seconds.toFixed(2)}s
            </span>
          </div>

          <select
            value={perspective}
            onChange={(e) => setPerspective(e.target.value)}
            className="rounded-[3px] border border-[#d4c09c] bg-white px-2.5 py-1 text-xs font-bold text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
          >
            {(snapshot.human_seat === null || snapshot.allow_cheats) && (
              <option value="god">上帝全亮视角</option>
            )}
            {snapshot.seats.map((s) => (
              <option key={s.seat} value={`seat_${s.seat}`}>
                视角: {s.name}
              </option>
            ))}
          </select>
        </div>

        {/* Right: Drawer Toggles & Settlement */}
        <div className="flex items-center gap-1.5">
          {snapshot.settlement && (
            <button
              type="button"
              onClick={onShowSettlement}
              className="inline-flex items-center gap-1 rounded-[3px] border border-[#e6be6a] bg-[#c82323] px-2.5 py-1 font-bold text-white hover:bg-[#b91c1c] cursor-pointer"
            >
              <Award className="h-3.5 w-3.5" />
              结算单
            </button>
          )}

          {snapshot.allow_cheats && snapshot.human_seat !== null && (
            <button
              type="button"
              onClick={() => onToggleDrawer("cheat")}
              title={
                llmConnected
                  ? "打开作弊工具与 AI 军师"
                  : "打开作弊工具与牌效军师（当前未接入外部大模型 AI，军师由本地算法提供）"
              }
              className={`inline-flex items-center gap-1 rounded-[3px] border px-2.5 py-1 font-bold transition cursor-pointer ${
                rightDrawer === "cheat"
                  ? "border-[#9333ea] bg-[#7e22ce] text-white"
                  : "border-[#d8b4fe] bg-[#faf5ff] text-[#7e22ce] hover:border-[#9333ea]"
              }`}
            >
              <Eye className="h-3.5 w-3.5" />
              {llmConnected ? "作弊/AI辅助" : "作弊/本地辅助"}
            </button>
          )}

          <button
            type="button"
            onClick={() => onToggleDrawer("chat")}
            className={`inline-flex items-center gap-1 rounded-[3px] border px-2.5 py-1 font-bold transition cursor-pointer ${
              rightDrawer === "chat"
                ? "border-[#b8832a] bg-[#fdf3dc] text-[#8a5713]"
                : "border-[#d4c09c] bg-white text-[#5c4934] hover:border-[#b8832a]"
            }`}
          >
            <MessageSquare className="h-3.5 w-3.5" />
            记录 ({chatCount})
          </button>
        </div>
      </div>
    </div>
  );
};
