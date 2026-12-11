import React from "react";
import { Lock, X } from "lucide-react";
import type { ControllerKind, SeatConfig, StrategyInfo, ThemeMode } from "../../types/xiangqi";
import { ModelFamilySelector } from "../common/ModelFamilySelector";

interface SeatConfigDrawerProps {
  seat: SeatConfig;
  strategies: StrategyInfo[];
  theme: ThemeMode;
  onChange: (next: SeatConfig) => void;
  onClose: () => void;
}

export const SeatConfigDrawer: React.FC<SeatConfigDrawerProps> = ({
  seat,
  strategies,
  theme,
  onChange,
  onClose,
}) => {
  const isObsidian = theme === "obsidian";
  const isRed = seat.side === "RED";

  const handleKindChange = (kind: ControllerKind) => {
    const defaultStrat = strategies.find((s) => s.strategy_id === "baseline_ab_d3")?.strategy_id ?? strategies[0]?.strategy_id ?? "baseline_ab_d3";
    onChange({
      ...seat,
      kind,
      name: kind === "human" ? "master" : kind === "scripted_ai" ? (isRed ? "红方策略AI" : "黑方策略AI") : isRed ? "红方LLM" : "黑方LLM",
      strategy_id: kind === "scripted_ai" ? seat.strategy_id || defaultStrat : null,
      chat_enabled: kind === "realtime_llm" ? seat.chat_enabled : false,
    });
  };

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/45">
      <div
        className={`flex h-full w-full max-w-sm flex-col border-l p-4 text-xs shadow-2xl ${
          isObsidian
            ? "border-[#d4a853]/35 bg-[#16100c] text-[#f3ead8]"
            : "border-[#b88d44]/50 bg-[#faf3e6] text-[#261b12]"
        }`}
      >
        <div className="flex items-center justify-between border-b border-current/15 pb-3">
          <div className="flex items-center gap-2">
            <span
              className={`inline-flex h-6 w-6 items-center justify-center rounded-[2px] text-xs font-bold ${
                isRed ? "bg-[#a51818] text-[#fff8e7]" : "bg-[#1c2824] text-[#d9efe6]"
              }`}
            >
              {isRed ? "红" : "黑"}
            </span>
            <h3 className="text-sm font-bold">{isRed ? "红方（先手）" : "黑方（后手）"}席位设置</h3>
          </div>
          <button onClick={onClose} className="rounded-[2px] p-1 opacity-70 hover:opacity-100">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 flex-1 space-y-4 overflow-y-auto">
          <div>
            <label className="mb-1 block font-semibold opacity-80">席位名称</label>
            <input
              type="text"
              value={seat.name}
              onChange={(e) => onChange({ ...seat, name: e.target.value })}
              className="w-full rounded-[2px] border border-current/25 bg-transparent px-2.5 py-1.5"
            />
          </div>

          <div>
            <label className="mb-1 block font-semibold opacity-80">控制类型</label>
            <div className="grid grid-cols-3 gap-1.5">
              {(
                [
                  { id: "human", label: "本地人类" },
                  { id: "scripted_ai", label: "策略脚本" },
                  { id: "realtime_llm", label: "实时 LLM" },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  onClick={() => handleKindChange(opt.id)}
                  className={`rounded-[2px] border px-2 py-1.5 font-medium ${
                    seat.kind === opt.id
                      ? "border-[#d4a853] bg-[#d4a853]/20 font-bold"
                      : "border-current/20 opacity-75 hover:opacity-100"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {seat.kind === "scripted_ai" && (
            <>
              <div>
                <label className="mb-1.5 block font-semibold opacity-80">选择象棋策略（先选大类，再选小类）</label>
                <ModelFamilySelector
                  strategies={strategies}
                  value={seat.strategy_id ?? ""}
                  theme={theme}
                  onChange={(strategyId, chosen) => {
                    onChange({
                      ...seat,
                      strategy_id: strategyId,
                      name: chosen ? chosen.display_name : seat.name,
                    });
                  }}
                />
              </div>

              <div>
                <label className="mb-1 flex justify-between font-semibold opacity-80">
                  <span>单步思考时间预算</span>
                  <span className="font-mono">{seat.move_time_budget_ms} ms</span>
                </label>
                <input
                  type="range"
                  min={50}
                  max={500}
                  step={50}
                  value={seat.move_time_budget_ms}
                  onChange={(e) =>
                    onChange({ ...seat, move_time_budget_ms: Number(e.target.value) })
                  }
                  className="w-full accent-[#b91c1c]"
                />
                <div className="mt-1 flex justify-between text-[10px] opacity-55">
                  <span>50ms 超快</span>
                  <span>100ms 竞技标准</span>
                  <span>500ms 深度</span>
                </div>
              </div>
            </>
          )}

          {seat.kind === "realtime_llm" && (
            <div className="space-y-3 rounded-[2px] border border-[#d4a853]/35 bg-[#d4a853]/10 p-3">
              <div className="text-[11px] font-semibold">实时 LLM 模式（Phase 3 接入外部 API）</div>
              <label className="flex items-center justify-between">
                <span>开启棋桌发言干扰</span>
                <input
                  type="checkbox"
                  checked={seat.chat_enabled}
                  onChange={(e) => onChange({ ...seat, chat_enabled: e.target.checked })}
                  className="accent-[#b91c1c]"
                />
              </label>
            </div>
          )}

          {seat.kind !== "realtime_llm" && (
            <div className="flex items-center gap-2 rounded-[2px] border border-current/15 px-2.5 py-2 opacity-60">
              <Lock className="h-3.5 w-3.5 shrink-0" />
              <span>棋桌发言仅对「实时 LLM」席位开放（架构级强校验禁言）。</span>
            </div>
          )}
        </div>

        <div className="mt-4 border-t border-current/15 pt-3">
          <button
            onClick={onClose}
            className="seal-button w-full rounded-[2px] py-2 text-xs font-bold tracking-wider"
          >
            确认席位设置
          </button>
        </div>
      </div>
    </div>
  );
};
