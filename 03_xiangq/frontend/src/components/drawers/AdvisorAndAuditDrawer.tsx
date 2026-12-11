import React from "react";
import { Compass, Eye, Loader2, ShieldCheck, Sparkles, X } from "lucide-react";
import { formatEvalCp } from "../../lib/xiangqi";
import type { AdvisorSuggestion, ThemeMode } from "../../types/xiangqi";

interface AdvisorAndAuditDrawerProps {
  allowCheats: boolean;
  cheated: boolean;
  canAskAdvisor: boolean;
  loading: boolean;
  suggestion: AdvisorSuggestion | null;
  showArrow: boolean;
  onToggleArrow: (show: boolean) => void;
  onAskAdvisor: () => void;
  onAdoptMove?: (ucci: string) => void;
  onClose: () => void;
  theme: ThemeMode;
}

export const AdvisorAndAuditDrawer: React.FC<AdvisorAndAuditDrawerProps> = ({
  allowCheats,
  cheated,
  canAskAdvisor,
  loading,
  suggestion,
  showArrow,
  onToggleArrow,
  onAskAdvisor,
  onAdoptMove,
  onClose,
  theme,
}) => {
  const isObsidian = theme === "obsidian";

  return (
    <aside
      className={`flex h-full w-72 shrink-0 flex-col border-l text-xs lg:w-80 ${
        isObsidian
          ? "border-[#d4a853]/25 bg-[#150f0b]/96 text-[#efe2c6]"
          : "border-[#b88d44]/40 bg-[#f9f2e4]/96 text-[#2d1e12]"
      }`}
    >
      <div className="flex items-center justify-between border-b border-current/15 px-3 py-2">
        <div className="flex items-center gap-1.5 font-bold">
          <Compass className="h-4 w-4 text-[#d4a853]" />
          AI 军师与公平审计
        </div>
        <button onClick={onClose} className="rounded-[2px] p-1 opacity-70 hover:opacity-100">
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-3">
        {/* Fairness & Audit Badge */}
        <div className="rounded-[2px] border border-current/15 p-2.5">
          <div className="mb-1 flex items-center gap-1.5 font-semibold">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-500" />
            公平视野隔离状态
          </div>
          <p className="text-[11px] leading-relaxed opacity-75">
            AI 控制器仅接收公平观测快照；所有辅助推演均独立记录审计标记。
          </p>
          <div className="mt-2 flex items-center gap-2 text-[11px]">
            <span className="rounded-[2px] border border-current/20 px-1.5 py-0.5">
              辅助许可：{allowCheats ? "已开启" : "已关闭"}
            </span>
            <span
              className={`rounded-[2px] border px-1.5 py-0.5 ${
                cheated
                  ? "border-amber-500/60 bg-amber-500/15 text-amber-500"
                  : "border-emerald-500/40 bg-emerald-500/10 text-emerald-500"
              }`}
            >
              本局审计：{cheated ? "已使用辅助" : "纯净对局"}
            </span>
          </div>
        </div>

        {/* Trigger Local Algo Advisor */}
        <div className="space-y-2">
          <button
            onClick={onAskAdvisor}
            disabled={!canAskAdvisor || loading}
            className="seal-button flex w-full items-center justify-center gap-1.5 rounded-[2px] px-3 py-2 text-xs font-bold tracking-wider"
          >
            {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
            {loading ? "本地引擎推演中…" : "请教军师（本地算法算路）"}
          </button>

          {!allowCheats && (
            <p className="text-[11px] opacity-65">
              当前对局未开启「允许人工辅助/军师」，可在大厅勾选后启用。
            </p>
          )}

          <label className="flex cursor-pointer items-center justify-between rounded-[2px] border border-current/15 px-2.5 py-1.5">
            <span className="inline-flex items-center gap-1.5">
              <Eye className="h-3.5 w-3.5 opacity-75" />
              在棋盘显示推荐走法箭头
            </span>
            <input
              type="checkbox"
              checked={showArrow}
              onChange={(e) => onToggleArrow(e.target.checked)}
              className="accent-[#10b981]"
            />
          </label>
        </div>

        {/* Advisor Result */}
        {suggestion && (
          <div className="space-y-2.5 rounded-[2px] border border-emerald-500/40 bg-emerald-500/8 p-3">
            <div className="flex items-center justify-between">
              <span className="text-[11px] opacity-75">最佳推荐着法</span>
              <span className="font-mono text-xs font-bold text-emerald-500">
                评估 {formatEvalCp(suggestion.eval_cp)}
              </span>
            </div>

            <div className="flex items-center justify-between">
              <div>
                <div className="text-base font-bold">{suggestion.best_chinese}</div>
                <div className="font-mono text-[11px] opacity-65">UCCI: {suggestion.best_ucci}</div>
              </div>
              {onAdoptMove && (
                <button
                  onClick={() => onAdoptMove(suggestion.best_ucci)}
                  className="rounded-[2px] border border-emerald-500/60 bg-emerald-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-emerald-500"
                >
                  一键采纳
                </button>
              )}
            </div>

            {suggestion.pv && suggestion.pv.length > 0 && (
              <div className="border-t border-current/10 pt-2">
                <div className="mb-1 text-[11px] opacity-70">主变推演 (PV)</div>
                <div className="font-mono text-[11px] opacity-85">{suggestion.pv.join(" → ")}</div>
              </div>
            )}

            {suggestion.candidates && suggestion.candidates.length > 1 && (
              <div className="border-t border-current/10 pt-2">
                <div className="mb-1 text-[11px] opacity-70">候选着法对比</div>
                <div className="space-y-1">
                  {suggestion.candidates.map((cand, idx) => (
                    <div key={`${cand.ucci}-${idx}`} className="flex items-center justify-between text-[11px]">
                      <span>
                        {idx + 1}. {cand.chinese}{" "}
                        <span className="font-mono opacity-60">({cand.ucci})</span>
                      </span>
                      <span className="font-mono">{formatEvalCp(cand.eval_cp)}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {suggestion.analysis_text && (
              <p className="border-t border-current/10 pt-2 leading-relaxed opacity-85">
                {suggestion.analysis_text}
              </p>
            )}
          </div>
        )}
      </div>
    </aside>
  );
};
