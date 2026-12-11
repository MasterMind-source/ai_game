import React from "react";
import { Award, Film, Home, RotateCcw, ShieldAlert, Trophy } from "lucide-react";
import { reasonCodeToLabel } from "../../lib/xiangqi";
import type { Settlement, ThemeMode } from "../../types/xiangqi";

interface SettlementModalProps {
  settlement: Settlement;
  redName: string;
  blackName: string;
  theme: ThemeMode;
  isTournamentMatch?: boolean;
  onRematch: () => void;
  onOpenReplay: (replayId: string) => void;
  onBackToLobby: () => void;
  onClose: () => void;
}

export const SettlementModal: React.FC<SettlementModalProps> = ({
  settlement,
  redName,
  blackName,
  theme,
  isTournamentMatch = false,
  onRematch,
  onOpenReplay,
  onBackToLobby,
  onClose,
}) => {
  const isObsidian = theme === "obsidian";
  const winnerTitle =
    settlement.winner === "RED"
      ? `红方胜 · ${redName}`
      : settlement.winner === "BLACK"
        ? `黑方胜 · ${blackName}`
        : "和棋收官";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 p-4 backdrop-blur-[2px]">
      <div
        className={`w-full max-w-lg rounded-[3px] p-5 ${
          isObsidian ? "gilt-plaque-obsidian text-[#f3ead8]" : "gilt-plaque-paper text-[#261b12]"
        }`}
      >
        <div className="flex items-start justify-between border-b border-[#d4a853]/35 pb-3">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-[2px] border border-[#e4ba67] bg-[#a51818] text-[#fff8e7]">
              <Award className="h-6 w-6" />
            </div>
            <div>
              <h2 className="text-lg font-bold tracking-wider">{winnerTitle}</h2>
              <p className="text-xs opacity-75">
                {reasonCodeToLabel(settlement.reason_code)} · {settlement.reason_text}（共{" "}
                {settlement.total_plies} 半回合）
              </p>
            </div>
          </div>

          <button
            onClick={isTournamentMatch ? onBackToLobby : onClose}
            className="text-xs opacity-60 hover:opacity-100"
          >
            {isTournamentMatch ? "退出并返回锦标赛" : "关闭"}
          </button>
        </div>

        {settlement.cheated && (
          <div className="mt-3 flex items-center gap-2 rounded-[2px] border border-amber-500/50 bg-amber-500/12 px-3 py-1.5 text-xs text-amber-500">
            <ShieldAlert className="h-4 w-4 shrink-0" />
            本局启用过军师/辅助功能，已记录审计标记（cheated: true）。
          </div>
        )}

        {/* Telemetry table */}
        <div className="mt-4 grid grid-cols-2 gap-3 text-xs">
          {[
            { label: `红方 · ${redName}`, stats: settlement.red_stats, accent: "border-red-600/40" },
            { label: `黑方 · ${blackName}`, stats: settlement.black_stats, accent: "border-emerald-600/40" },
          ].map((col) => (
            <div key={col.label} className={`rounded-[2px] border p-3 ${col.accent}`}>
              <div className="mb-2 truncate font-bold">{col.label}</div>
              <div className="space-y-1 font-mono text-[11px] opacity-85">
                <div className="flex justify-between">
                  <span>均步耗时</span>
                  <span>{col.stats.avg_ms.toFixed(1)} ms</span>
                </div>
                <div className="flex justify-between">
                  <span>P99 耗时</span>
                  <span>{col.stats.p99_ms.toFixed(1)} ms</span>
                </div>
                <div className="flex justify-between">
                  <span>超时 / 兜底</span>
                  <span>
                    {col.stats.timeouts} / {col.stats.fallbacks}
                  </span>
                </div>
              </div>
            </div>
          ))}
        </div>

        {settlement.replay_id && (
          <div className="mt-3 font-mono text-[11px] opacity-65">
            回放归档：{settlement.replay_id}.jsonl
          </div>
        )}

        <div className="mt-5 flex flex-wrap items-center justify-end gap-2">
          {isTournamentMatch ? (
            <>
              {settlement.replay_id && (
                <button
                  onClick={() => onOpenReplay(settlement.replay_id!)}
                  className="inline-flex items-center gap-1.5 rounded-[2px] border border-[#d4a853]/50 bg-[#d4a853]/15 px-3 py-1.5 text-xs font-semibold hover:bg-[#d4a853]/25"
                >
                  <Film className="h-3.5 w-3.5" />
                  复盘本局
                </button>
              )}
              <button
                onClick={onRematch}
                className="inline-flex items-center gap-1.5 rounded-[2px] border border-current/25 px-3 py-1.5 text-xs hover:bg-[#d4a853]/15"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                重赛本场
              </button>
              <button
                onClick={onBackToLobby}
                className="seal-button inline-flex items-center gap-1.5 rounded-[2px] px-4 py-1.5 text-xs font-bold"
              >
                <Trophy className="h-3.5 w-3.5" />
                返回锦标赛（战果已记入）
              </button>
            </>
          ) : (
            <>
              <button
                onClick={onBackToLobby}
                className="inline-flex items-center gap-1.5 rounded-[2px] border border-current/25 px-3 py-1.5 text-xs hover:bg-[#d4a853]/15"
              >
                <Home className="h-3.5 w-3.5" />
                返回大厅
              </button>

              {settlement.replay_id && (
                <button
                  onClick={() => onOpenReplay(settlement.replay_id!)}
                  className="inline-flex items-center gap-1.5 rounded-[2px] border border-[#d4a853]/50 bg-[#d4a853]/15 px-3 py-1.5 text-xs font-semibold hover:bg-[#d4a853]/25"
                >
                  <Film className="h-3.5 w-3.5" />
                  进入复盘
                </button>
              )}

              <button
                onClick={onRematch}
                className="seal-button inline-flex items-center gap-1.5 rounded-[2px] px-4 py-1.5 text-xs font-bold"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                再来一局
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
