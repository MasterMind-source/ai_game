import React from "react";
import { Bot, Clock, MessageSquare, User } from "lucide-react";
import { PIECE_LABELS } from "../../lib/xiangqi";
import type { ChatMessage, SeatRuntimeState, ThemeMode } from "../../types/xiangqi";

interface PlayerBannerProps {
  seat: SeatRuntimeState;
  isTurn: boolean;
  isThinking: boolean;
  capturedPieces: number[];
  latestChat?: ChatMessage | null;
  theme: ThemeMode;
}

const KIND_BADGE: Record<string, string> = {
  human: "人类",
  scripted_ai: "策略脚本",
  realtime_llm: "实时 LLM",
};

export const PlayerBanner: React.FC<PlayerBannerProps> = ({
  seat,
  isTurn,
  isThinking,
  capturedPieces,
  latestChat,
  theme,
}) => {
  const isRed = seat.side === "RED";
  const isObsidian = theme === "obsidian";

  return (
    <div
      className={`relative flex flex-col gap-2 rounded-[3px] p-3 transition-colors ${
        isObsidian ? "gilt-plaque-obsidian" : "gilt-plaque-paper"
      } ${
        isTurn
          ? isRed
            ? "ring-1 ring-[#dc2626]"
            : "ring-1 ring-[#10b981]"
          : ""
      }`}
    >
      {/* Row 1: Emblem + Full Name */}
      <div className="flex items-center gap-2.5">
        <div
          className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-[2px] border text-base font-bold ${
            isRed
              ? "border-[#e4ba67] bg-[#a51818] text-[#fff8e7]"
              : "border-[#94a89e] bg-[#1c2824] text-[#d9efe6]"
          }`}
        >
          {isRed ? "帅" : "将"}
        </div>

        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-bold tracking-wide" title={seat.name}>
            {seat.name}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            <span
              className={`inline-flex items-center gap-1 whitespace-nowrap rounded-[2px] border px-1.5 py-0.5 text-[10px] font-medium ${
                isObsidian
                  ? "border-[#d4a853]/35 bg-[#2a1f16] text-[#e6c88a]"
                  : "border-[#b88d44]/40 bg-[#f1e4cb] text-[#6d491d]"
              }`}
            >
              {seat.kind === "human" ? <User className="h-2.5 w-2.5" /> : <Bot className="h-2.5 w-2.5" />}
              {KIND_BADGE[seat.kind] ?? seat.kind}
            </span>
            {isThinking && (
              <span className="animate-pulse whitespace-nowrap rounded-[2px] bg-[#d4a853]/20 px-1.5 py-0.5 text-[10px] font-semibold text-[#d4a853]">
                推演中…
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Row 2: Timing & Telemetry */}
      <div className="flex items-center justify-between border-t border-current/12 pt-1.5 font-mono text-[11px]">
        <span className="inline-flex items-center gap-1 opacity-80">
          <Clock className="h-3 w-3 opacity-70" />
          {seat.avg_ms > 0 ? `${seat.avg_ms.toFixed(1)} ms/步` : "—"}
        </span>
        <span className="text-[10px] opacity-60">
          总 {(seat.total_time_ms / 1000).toFixed(1)}s
          {seat.timeouts > 0 ? ` · 超时 ${seat.timeouts}` : ""}
        </span>
      </div>

      {/* Row 3: Captured enemy pieces strip */}
      <div className="flex min-h-[18px] flex-wrap items-center gap-1 text-[11px]">
        {capturedPieces.length === 0 ? (
          <span className="opacity-45">暂无吃子</span>
        ) : (
          capturedPieces.map((p, idx) => (
            <span
              key={`${p}-${idx}`}
              className={`inline-flex h-4 w-4 items-center justify-center rounded-full border text-[10px] font-bold ${
                p > 0
                  ? "border-red-700/50 bg-red-950/15 text-red-700"
                  : isObsidian
                    ? "border-emerald-400/40 bg-emerald-950/30 text-emerald-300"
                    : "border-stone-600/50 bg-stone-800/10 text-stone-800"
              }`}
            >
              {PIECE_LABELS[p] ?? "?"}
            </span>
          ))
        )}
      </div>

      {/* Live AI Chat Bubble (only appears for realtime_llm chat_enabled) */}
      {latestChat && (
        <div
          className={`absolute -top-9 right-3 z-20 flex max-w-xs items-center gap-1.5 rounded-[3px] border px-2.5 py-1 text-xs shadow-lg ${
            isObsidian
              ? "border-[#d4a853]/60 bg-[#231912] text-[#f5e7c9]"
              : "border-[#b6893e] bg-[#fffaf0] text-[#3a2512]"
          }`}
        >
          <MessageSquare className="h-3 w-3 shrink-0 text-[#d4a853]" />
          <span className="truncate">{latestChat.text}</span>
        </div>
      )}
    </div>
  );
};
