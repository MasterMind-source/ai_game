import React from "react";
import { evalCpToRedPercent, formatEvalCp } from "../../lib/xiangqi";
import type { ThemeMode } from "../../types/xiangqi";

interface EvalBarProps {
  evalCp: number;
  flipped: boolean;
  theme: ThemeMode;
}

export const EvalBar: React.FC<EvalBarProps> = ({ evalCp, flipped, theme }) => {
  const redPct = evalCpToRedPercent(evalCp);
  const blackPct = 100 - redPct;
  const topPct = flipped ? redPct : blackPct;
  const isObsidian = theme === "obsidian";

  return (
    <div className="flex flex-col items-center gap-1.5 self-stretch py-1">
      <div
        className={`relative flex w-6 flex-1 flex-col overflow-hidden rounded-[2px] border ${
          isObsidian ? "border-[#d4a853]/40 bg-[#1a130e]" : "border-[#8d6134]/50 bg-[#2b2420]"
        }`}
        title={`当前局势评估（红方视角）：${formatEvalCp(evalCp)}`}
      >
        <div
          className="w-full transition-all duration-300"
          style={{
            height: `${topPct}%`,
            background: flipped
              ? "linear-gradient(180deg, #b91c1c 0%, #8f1616 100%)"
              : "linear-gradient(180deg, #1f2926 0%, #121816 100%)",
          }}
        />
        <div
          className="w-full flex-1 transition-all duration-300"
          style={{
            background: flipped
              ? "linear-gradient(180deg, #1f2926 0%, #121816 100%)"
              : "linear-gradient(180deg, #c92424 0%, #991818 100%)",
          }}
        />
        <div className="pointer-events-none absolute inset-x-0 top-1/2 h-[1px] bg-[#d4a853]/70" />
      </div>
      <span
        className={`font-mono text-[11px] font-semibold ${
          evalCp >= 0
            ? isObsidian
              ? "text-red-400"
              : "text-[#a51818]"
            : isObsidian
              ? "text-emerald-300"
              : "text-[#1d3b32]"
        }`}
      >
        {formatEvalCp(evalCp)}
      </span>
    </div>
  );
};
