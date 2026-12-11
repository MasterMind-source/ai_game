import React, { useMemo, useState } from "react";
import {
  AlertTriangle,
  Brain,
  ChevronDown,
  ChevronUp,
  Cpu,
  Eye,
  HelpCircle,
  Layers,
  Loader2,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import {
  ModelFamilySelector,
  inferFamilyMeta,
  type FamilyOptionItem,
} from "../common/ModelFamilySelector";
import { MahjongTile } from "../table/MahjongTile";
import { useGameStore } from "../../stores/gameStore";
import type {
  AdvisorEngine,
  AdvisorTriggerMode,
  PromptMode,
  StrategyItemMeta,
} from "../../types/majiang";
import { formatTileZh } from "../../utils/tileStats";

export const CheatToolkitPanel: React.FC<{
  selectedDiscardCode?: string | null;
  onSubmitAction?: (actionIndex: number) => void;
  onClose?: () => void;
}> = ({ selectedDiscardCode = null, onSubmitAction, onClose }) => {
  const {
    meta,
    snapshot,
    updateCheats,
    requestAdvice,
    submitHumanAction,
    setLlmHubOpen,
  } = useGameStore();
  const [customNote, setCustomNote] = useState("");
  const [showAdvancedLlm, setShowAdvancedLlm] = useState(false);
  const [showTechDetails, setShowTechDetails] = useState(false);

  const strategyItems = useMemo<FamilyOptionItem[]>(() => {
    const rawItems: StrategyItemMeta[] =
      meta?.strategy_items && meta.strategy_items.length > 0
        ? meta.strategy_items
        : (meta?.strategies ?? []).map((st) => ({
            strategy_id: st,
            label: st,
            source: "builtin",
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

  const realLlmItems = useMemo<FamilyOptionItem[]>(() => {
    return (meta?.llm_profiles ?? [])
      .filter((p) => !p.is_mock)
      .map((p) => {
        const fb = inferFamilyMeta(`${p.profile_id} ${p.provider ?? ""} ${p.model}`);
        return {
          value: p.profile_id,
          label: p.display_model || p.model,
          familyId: p.family_id || fb.familyId,
          familyLabel: p.family_label || fb.familyLabel,
          badge: p.api_key_configured ? `${p.profile_id} · 已就绪` : `${p.profile_id} · 未配Key`,
        };
      });
  }, [meta?.llm_profiles]);

  if (!snapshot || !snapshot.allow_cheats || snapshot.human_seat === null) return null;

  const llmConnected = Boolean(meta?.llm_status?.connected);
  const configuredProfiles = (meta?.llm_profiles ?? []).filter(
    (p) => !p.is_mock && p.api_key_configured
  );
  const advisorPresets = meta?.advisor_presets ?? [];

  const perms = snapshot.cheat_permissions;
  const overlay = snapshot.cheat_overlay;
  const advisor = snapshot.advisor;
  const advisorThinking = Boolean(snapshot.advisor_thinking);
  const humanSeat = snapshot.human_seat;
  const otherSeats = [0, 1, 2, 3].filter((s) => s !== humanSeat);

  const engine: AdvisorEngine = perms.advisor_engine ?? "local_algo";
  const isStrategyTrack = engine === "local_algo" || engine === "strategy_algo";
  const triggerMode: AdvisorTriggerMode = perms.advisor_trigger_mode ?? "on_demand";
  const promptMode: PromptMode = perms.advisor_prompt_mode ?? "none";
  const dealInWarningOn = Boolean(perms.enabled && perms.deal_in_warning);
  const dealInEntries = Object.entries(overlay?.deal_in_map ?? {});

  const dispatchAction = (idx: number) => {
    if (onSubmitAction) {
      onSubmitAction(idx);
    } else {
      submitHumanAction(idx);
    }
  };

  const togglePeekSeat = (seat: number) => {
    const exists = perms.peek_seats.includes(seat);
    const next = exists
      ? perms.peek_seats.filter((s) => s !== seat)
      : [...perms.peek_seats, seat];
    updateCheats({
      enabled: true,
      peek_opponent_hands: next.length > 0,
      peek_seats: next,
    });
  };

  const seatNameById = Object.fromEntries(snapshot.seats.map((s) => [s.seat, s.name]));

  return (
    <div className="flex h-full flex-col border-l border-[#d8b4fe] bg-[#fdfaff] text-xs shadow-xl">
      <div className="flex items-center justify-between border-b border-[#e9d5ff] bg-[#f6edff] px-4 py-2.5">
        <div className="flex items-center gap-2 font-black tracking-wider text-[#6b21a8]">
          <Eye className="h-4 w-4" />
          AI 军师与作弊辅助
        </div>
        <div className="flex items-center gap-2">
          {snapshot.cheat_used && (
            <span className="rounded-[2px] border border-[#c084fc] bg-[#f3e8ff] px-1.5 py-0.5 text-[10px] font-bold text-[#7e22ce]">
              已审计
            </span>
          )}
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="p-1 text-[#7e22ce] hover:text-[#4c1d95] cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-3.5 space-y-4">
        {/* 1. AI Advisor System (Dual-Track: Strategy Algorithm vs Realtime LLM) */}
        <div className="space-y-2.5">
          <div className="flex items-center justify-between">
            <label className="inline-flex items-center gap-1.5 font-bold text-[#2a1f14] cursor-pointer">
              <input
                type="checkbox"
                checked={perms.enabled && perms.decision_advisor}
                onChange={(e) =>
                  updateCheats({
                    enabled: true,
                    decision_advisor: e.target.checked,
                  })
                }
                className="accent-[#7e22ce]"
              />
              <Brain className="h-4 w-4 text-[#9a6318]" />
              启用 AI 军师
            </label>
            <button
              type="button"
              onClick={() => setLlmHubOpen(true)}
              className="inline-flex items-center gap-1 text-[10px] font-bold text-[#1b6e4e] hover:text-[#124d36] cursor-pointer"
            >
              <Cpu className="h-3 w-3" />
              {llmConnected ? "模型中心" : "接入模型"}
            </button>
          </div>

          <div className="space-y-2.5 rounded-[5px] border border-[#e5d4f7] bg-[#f8f2fc] p-2.5">
            {/* Dual-track selector */}
            <div className="grid grid-cols-2 gap-1">
              <button
                type="button"
                onClick={() =>
                  updateCheats({
                    enabled: true,
                    decision_advisor: true,
                    advisor_engine: "local_algo",
                  })
                }
                className={`rounded-[3px] border py-1.5 text-[11px] font-bold transition cursor-pointer ${
                  isStrategyTrack
                    ? "border-[#155d41] bg-[#1b6e4e] text-white"
                    : "border-[#e2d4f0] bg-white text-[#6b5b78] hover:text-[#2a1f14]"
                }`}
              >
                策略算法军师（零延迟）
              </button>
              <button
                type="button"
                onClick={() =>
                  updateCheats({
                    enabled: true,
                    decision_advisor: true,
                    advisor_engine: engine === "llm" ? "llm" : "hybrid",
                    advisor_profile:
                      !perms.advisor_profile && configuredProfiles.length > 0
                        ? configuredProfiles[0].profile_id
                        : perms.advisor_profile,
                  })
                }
                className={`rounded-[3px] border py-1.5 text-[11px] font-bold transition cursor-pointer ${
                  !isStrategyTrack
                    ? "border-[#155d41] bg-[#1b6e4e] text-white"
                    : "border-[#e2d4f0] bg-white text-[#6b5b78] hover:text-[#2a1f14]"
                }`}
              >
                实时大模型军师
              </button>
            </div>

            {/* Track-specific 2-level family -> model selector */}
            {isStrategyTrack ? (
              <div className="space-y-1">
                <div className="text-[10px] font-semibold text-[#6b21a8]">
                  选择策略军师（家族 → 具体策略）
                </div>
                <ModelFamilySelector
                  compact
                  items={strategyItems}
                  value={perms.advisor_strategy_id ?? "sichuan_v1:claude_sonnet_5_5"}
                  onChange={(val) =>
                    updateCheats({
                      enabled: true,
                      decision_advisor: true,
                      advisor_engine: "local_algo",
                      advisor_strategy_id: val || null,
                    })
                  }
                  familyAriaLabel="选择牌桌军师策略家族"
                  itemAriaLabel="选择牌桌具体军师策略"
                />
              </div>
            ) : (
              <div className="space-y-2">
                <div className="space-y-1">
                  <div className="text-[10px] font-semibold text-[#6b21a8]">
                    选择实时模型（家族 → 具体模型）
                  </div>
                  <ModelFamilySelector
                    compact
                    items={realLlmItems}
                    value={perms.advisor_profile ?? ""}
                    onChange={(val) =>
                      updateCheats({
                        enabled: true,
                        decision_advisor: true,
                        advisor_profile: val || null,
                      })
                    }
                    emptyOptionLabel="自动选用已接入模型"
                    familyAriaLabel="选择牌桌实时军师模型家族"
                    itemAriaLabel="选择牌桌具体实时军师模型"
                  />
                </div>

                <label className="flex items-center justify-between text-[11px] font-semibold text-[#4c1d95] cursor-pointer">
                  <span>附带策略算法参考（混合解牌）</span>
                  <input
                    type="checkbox"
                    checked={engine === "hybrid"}
                    onChange={(e) =>
                      updateCheats({
                        enabled: true,
                        decision_advisor: true,
                        advisor_engine: e.target.checked ? "hybrid" : "llm",
                      })
                    }
                    className="accent-[#1b6e4e]"
                  />
                </label>

                <button
                  type="button"
                  onClick={() => setShowAdvancedLlm((v) => !v)}
                  className="inline-flex items-center gap-1 text-[10px] font-bold text-[#7e22ce] hover:text-[#4c1d95] cursor-pointer"
                >
                  {showAdvancedLlm ? (
                    <ChevronUp className="h-3 w-3" />
                  ) : (
                    <ChevronDown className="h-3 w-3" />
                  )}
                  风格预设与临时追问
                </button>

                {showAdvancedLlm && (
                  <div className="space-y-1.5 border-t border-[#e9d5ff] pt-1.5">
                    <div className="grid grid-cols-2 gap-1">
                      {(
                        [
                          { id: "none", label: "默认人话" },
                          { id: "preset", label: "风格预设" },
                        ] as Array<{ id: PromptMode; label: string }>
                      ).map((pm) => (
                        <button
                          key={pm.id}
                          type="button"
                          onClick={() =>
                            updateCheats({
                              enabled: true,
                              decision_advisor: true,
                              advisor_prompt_mode: pm.id,
                              advisor_preset_id:
                                pm.id === "preset"
                                  ? perms.advisor_preset_id || advisorPresets[0]?.preset_id || null
                                  : null,
                            })
                          }
                          className={`rounded-[3px] border py-1 text-[10px] font-bold cursor-pointer ${
                            promptMode === pm.id
                              ? "border-[#c79a4b] bg-[#fdf3dc] text-[#8a5713]"
                              : "border-[#e2d4f0] bg-white text-[#6b5b78]"
                          }`}
                        >
                          {pm.label}
                        </button>
                      ))}
                    </div>

                    {promptMode === "preset" && (
                      <select
                        value={perms.advisor_preset_id ?? ""}
                        onChange={(e) =>
                          updateCheats({
                            enabled: true,
                            decision_advisor: true,
                            advisor_preset_id: e.target.value || null,
                          })
                        }
                        className="w-full rounded-[3px] border border-[#d8c4ea] bg-white px-2 py-1 text-[10px] text-[#2a1f14]"
                      >
                        <option value="">选择军师风格预设</option>
                        {advisorPresets.map((ap) => (
                          <option key={ap.preset_id} value={ap.preset_id}>
                            {ap.name}
                          </option>
                        ))}
                      </select>
                    )}

                    <input
                      placeholder="临时要求（如：我想做清一色行不行）"
                      value={customNote}
                      onChange={(e) => setCustomNote(e.target.value)}
                      onBlur={() =>
                        updateCheats({
                          enabled: true,
                          decision_advisor: true,
                          advisor_prompt_override: customNote.trim() || null,
                        })
                      }
                      className="w-full rounded-[3px] border border-[#d8c4ea] bg-white px-2 py-1 text-[10px] text-[#2a1f14] focus:border-[#7e22ce] focus:outline-none"
                    />
                  </div>
                )}
              </div>
            )}

            {/* Compact Trigger & Scope Row */}
            <div className="grid grid-cols-2 gap-1.5 border-t border-[#e9d5ff] pt-2">
              <div className="grid grid-cols-2 gap-1">
                <button
                  type="button"
                  onClick={() =>
                    updateCheats({
                      enabled: true,
                      decision_advisor: true,
                      advisor_trigger_mode: "on_demand",
                    })
                  }
                  className={`rounded-[3px] border py-1 text-[10px] font-bold cursor-pointer ${
                    triggerMode === "on_demand"
                      ? "border-[#c79a4b] bg-[#fdf3dc] text-[#8a5713]"
                      : "border-[#e2d4f0] bg-white text-[#6b5b78]"
                  }`}
                >
                  按需请教
                </button>
                <button
                  type="button"
                  onClick={() =>
                    updateCheats({
                      enabled: true,
                      decision_advisor: true,
                      advisor_trigger_mode: "always_on",
                    })
                  }
                  className={`rounded-[3px] border py-1 text-[10px] font-bold cursor-pointer ${
                    triggerMode === "always_on"
                      ? "border-[#c79a4b] bg-[#fdf3dc] text-[#8a5713]"
                      : "border-[#e2d4f0] bg-white text-[#6b5b78]"
                  }`}
                >
                  每步自动
                </button>
              </div>

              <div className="grid grid-cols-2 gap-1">
                <button
                  type="button"
                  onClick={() =>
                    updateCheats({
                      enabled: true,
                      decision_advisor: true,
                      advisor_omniscient: false,
                    })
                  }
                  className={`rounded-[3px] border py-1 text-[10px] font-bold cursor-pointer ${
                    !perms.advisor_omniscient
                      ? "border-[#15803d] bg-[#eaf8f1] text-[#146443]"
                      : "border-[#e2d4f0] bg-white text-[#6b5b78]"
                  }`}
                >
                  公平视角
                </button>
                <button
                  type="button"
                  onClick={() =>
                    updateCheats({
                      enabled: true,
                      decision_advisor: true,
                      advisor_omniscient: true,
                    })
                  }
                  className={`rounded-[3px] border py-1 text-[10px] font-bold cursor-pointer ${
                    perms.advisor_omniscient
                      ? "border-[#dc2626] bg-[#fef2f2] text-[#b91c1c]"
                      : "border-[#e2d4f0] bg-white text-[#6b5b78]"
                  }`}
                >
                  全知避炮
                </button>
              </div>
            </div>
          </div>

          {!isStrategyTrack && !llmConnected && (
            <div className="flex items-start gap-2 rounded-[4px] border border-[#d99b38]/50 bg-[#fef8e8] p-2 text-[10px] leading-relaxed text-[#784b0f]">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#d97706]" />
              <div>
                尚未配置实时大模型 API Key，将自动回退所选策略算法。可点击右上角「接入模型」配置。
              </div>
            </div>
          )}

          {advisorThinking && (
            <div className="flex items-center gap-2 rounded-[4px] border border-[#d99b38]/60 bg-[#fef6e4] px-3 py-2 text-[11px] text-[#784b0f]">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-[#d97706]" />
              <div>
                <div className="font-bold">AI 军师推演中…</div>
                <div className="text-[10px] text-[#8a6a3e]">直接打牌会自动取消本次请求</div>
              </div>
            </div>
          )}

          {snapshot.pending_human_action && (
            <div className="space-y-1.5">
              <button
                type="button"
                disabled={advisorThinking}
                onClick={() =>
                  requestAdvice({
                    omniscient: perms.advisor_omniscient,
                    questionText: customNote.trim() || null,
                  })
                }
                className="w-full inline-flex items-center justify-center gap-1.5 rounded-[3px] border border-[#c79a4b] bg-[#fdf3dc] py-2 text-xs font-black text-[#7c4f12] hover:bg-[#fae7be] disabled:opacity-50 cursor-pointer"
              >
                <Brain className="h-3.5 w-3.5 text-[#b87b1e]" />
                请教 AI 军师（{isStrategyTrack ? "策略算法" : "实时模型"} ·{" "}
                {perms.advisor_omniscient ? "全知" : "公平"}）
              </button>

              {selectedDiscardCode && (
                <button
                  type="button"
                  disabled={advisorThinking}
                  onClick={() =>
                    requestAdvice({
                      omniscient: perms.advisor_omniscient,
                      questionTile: selectedDiscardCode,
                      questionText: customNote.trim() || null,
                    })
                  }
                  className="w-full inline-flex items-center justify-center gap-1.5 rounded-[3px] border border-[#0284c7]/50 bg-[#e0f2fe] py-1.5 text-[11px] font-bold text-[#0369a1] hover:bg-[#bae6fd] disabled:opacity-50 cursor-pointer"
                >
                  <HelpCircle className="h-3.5 w-3.5 text-[#0284c7]" />
                  问军师：打「{formatTileZh(selectedDiscardCode)}」行吗？
                </button>
              )}
            </div>
          )}

          {/* 3-Part Plain-Spoken Advice Card */}
          {advisor?.available && (
            <div className="space-y-2.5 rounded-[5px] border border-[#dfcea9] bg-white p-3 shadow-xs">
              <div className="flex flex-wrap items-center justify-between gap-1">
                <span className="rounded-[2px] bg-[#fdf3dc] px-1.5 py-0.5 text-[10px] font-black text-[#8a5713]">
                  {advisor.advisor_source_label ||
                    (advisor.model && advisor.model !== "local_algo"
                      ? advisor.model
                      : "策略算法军师")}
                </span>
                <span
                  className={`rounded-[2px] px-1.5 py-0.5 text-[10px] font-bold ${
                    (advisor.visibility_scope ?? (advisor.omniscient ? "omniscient" : "fair")) ===
                    "omniscient"
                      ? "bg-[#fef2f2] text-[#b91c1c]"
                      : "bg-[#eaf8f1] text-[#146443]"
                  }`}
                >
                  {(advisor.visibility_scope ?? (advisor.omniscient ? "omniscient" : "fair")) ===
                  "omniscient"
                    ? "上帝全知"
                    : "公平视角"}
                  {advisor.latency_ms ? ` · ${Math.round(advisor.latency_ms)}ms` : ""}
                </span>
              </div>

              {advisor.used_fallback && advisor.fallback_reason && (
                <div className="rounded-[3px] border border-[#d99b38]/50 bg-[#fef8e8] px-2 py-1 text-[10px] text-[#784b0f]">
                  {advisor.fallback_reason}
                </div>
              )}

              {/* Part 1: Direct Action Headline */}
              <div className="rounded-[4px] border border-[#f5d08a] bg-[#fffaf0] px-3 py-2">
                <div className="text-[10px] font-bold text-[#9a6318]">先这样做</div>
                <div className="mt-0.5 text-sm font-black text-[#2a1f14]">
                  {advisor.action_headline || advisor.explanation}
                </div>
              </div>

              {advisor.tile_verdict && (
                <div className="rounded-[3px] border border-[#7dd3fc] bg-[#f0f9ff] p-2 text-[11px] leading-relaxed text-[#0c4a6e]">
                  <div className="mb-0.5 text-[10px] font-bold text-[#0369a1]">
                    关于「{advisor.question_tile ? formatTileZh(advisor.question_tile) : ""}」：
                  </div>
                  {advisor.tile_verdict}
                </div>
              )}

              {/* Part 2: Plain-spoken Reason */}
              <div className="space-y-0.5">
                <div className="text-[10px] font-bold text-[#7e22ce]">为什么这样打</div>
                <p className="text-[11px] leading-relaxed text-[#3b2e20]">
                  {advisor.why_plain || advisor.explanation}
                </p>
              </div>

              {/* Part 3: Next-Step Strategy Plan */}
              {advisor.next_plan && (
                <div className="rounded-[4px] border border-[#bbf7d0] bg-[#f2fbf5] px-2.5 py-2 space-y-0.5">
                  <div className="text-[10px] font-bold text-[#146443]">后续策略路线</div>
                  <p className="text-[11px] leading-relaxed text-[#14532d]">{advisor.next_plan}</p>
                </div>
              )}

              {snapshot.pending_human_action && (
                <button
                  type="button"
                  onClick={() => dispatchAction(advisor.recommended_action_index)}
                  className="w-full inline-flex items-center justify-center gap-1 rounded-[3px] border border-[#b45309] bg-[#d97706] py-1.5 text-xs font-bold text-white hover:bg-[#b45309] cursor-pointer"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  一键采纳推荐动作
                </button>
              )}

              {/* Collapsible Technical & Candidate Comparison */}
              {(advisor.top_discards.length > 0 || (advisor.alternatives?.length ?? 0) > 0) && (
                <div className="border-t border-[#efe3cc] pt-2">
                  <button
                    type="button"
                    onClick={() => setShowTechDetails((v) => !v)}
                    className="inline-flex items-center gap-1 text-[10px] font-bold text-[#7c6448] hover:text-[#2a1f14] cursor-pointer"
                  >
                    {showTechDetails ? (
                      <ChevronUp className="h-3 w-3" />
                    ) : (
                      <ChevronDown className="h-3 w-3" />
                    )}
                    备选出牌与详细数据
                  </button>
                  {showTechDetails && (
                    <div className="mt-2 space-y-1.5">
                      {advisor.alternatives && advisor.alternatives.length > 0 && (
                        <div className="space-y-0.5 text-[10px] text-[#5c4934]">
                          {advisor.alternatives.map((alt, i) => (
                            <div key={i}>• {alt}</div>
                          ))}
                        </div>
                      )}
                      {advisor.top_discards.slice(0, 3).map((d) => (
                        <button
                          key={d.action_index}
                          type="button"
                          onClick={() => dispatchAction(d.action_index)}
                          className="flex w-full items-center justify-between rounded-[3px] border border-[#e0d1b5] bg-[#faf4e8] px-2 py-1.5 text-[11px] hover:border-[#b8832a] cursor-pointer"
                        >
                          <span className="font-bold text-[#2a1f14]">{d.tile_zh}</span>
                          <span className="flex items-center gap-2 text-[10px]">
                            <span className="text-[#15803d] font-bold">
                              {d.shanten <= 0 ? "立刻听牌" : `差${d.shanten}步听`}
                            </span>
                            <span className="text-[#0369a1] font-bold">好摸{d.ukeire}张</span>
                            {d.deal_in_seats.length > 0 && (
                              <span className="inline-flex items-center gap-0.5 text-[#dc2626] font-bold">
                                <AlertTriangle className="h-3 w-3" />
                                点炮
                              </span>
                            )}
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {/* 2. Standalone Deal-In Warning Toggle (Independent of AI Advisor!) */}
        <div className="space-y-2 border-t border-[#e9d5ff] pt-3">
          <label className="flex items-center justify-between text-[#2a1f14] cursor-pointer">
            <span className="inline-flex items-center gap-1.5 font-bold text-[#b91c1c]">
              <ShieldAlert className="h-4 w-4 text-[#dc2626]" />
              点炮提醒（危险牌点 3 下防误出）
            </span>
            <input
              type="checkbox"
              checked={dealInWarningOn}
              onChange={(e) =>
                updateCheats({
                  enabled: true,
                  deal_in_warning: e.target.checked,
                })
              }
              className="accent-[#dc2626]"
            />
          </label>
          {dealInWarningOn && (
            <div className="rounded-[4px] border border-[#fca5a5] bg-[#fef2f2] px-2.5 py-2 text-[11px]">
              {dealInEntries.length > 0 ? (
                <div className="space-y-1 text-[#991b1b]">
                  <div className="font-black">当前手牌中以下牌会直接点炮：</div>
                  {dealInEntries.map(([tile, targets]) => (
                    <div key={tile} className="flex items-center justify-between gap-2">
                      <span className="font-black">{formatTileZh(tile)}</span>
                      <span className="font-semibold text-[#b91c1c]">
                        点 {targets.map((t) => `${t.relation}(${t.name})`).join("、")}
                        {targets.length > 1 ? " · 一炮多响" : ""}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="font-semibold text-[#15803d]">
                  当前暂无明确点炮危险牌（开启后会实时监控）
                </div>
              )}
            </div>
          )}
        </div>

        {/* 3. Peek Opponent Hands */}
        <div className="space-y-2 border-t border-[#e9d5ff] pt-3">
          <label className="flex items-center justify-between text-[#2a1f14] cursor-pointer">
            <span className="font-bold">透视 AI 对手手牌（同步计入悬停余张）</span>
            <input
              type="checkbox"
              checked={perms.enabled && perms.peek_opponent_hands}
              onChange={(e) =>
                updateCheats({
                  enabled: true,
                  peek_opponent_hands: e.target.checked,
                  peek_seats: e.target.checked
                    ? perms.peek_seats.length
                      ? perms.peek_seats
                      : otherSeats
                    : perms.peek_seats,
                })
              }
              className="accent-[#7e22ce]"
            />
          </label>
          {perms.peek_opponent_hands && (
            <div className="grid grid-cols-3 gap-1.5">
              {otherSeats.map((s) => {
                const active = perms.peek_seats.includes(s);
                const rel = { 1: "下家", 2: "对家", 3: "上家" }[(s - humanSeat + 4) % 4] ?? `S${s}`;
                return (
                  <button
                    key={s}
                    type="button"
                    onClick={() => togglePeekSeat(s)}
                    title={seatNameById[s] ?? `Seat ${s}`}
                    className={`rounded-[3px] border py-1 text-[11px] font-bold transition cursor-pointer ${
                      active
                        ? "border-[#9333ea] bg-[#7e22ce] text-white"
                        : "border-[#d8c4ea] bg-white text-[#6b5b78]"
                    }`}
                  >
                    {rel}
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* 4. Peek Wall */}
        <div className="space-y-2 border-t border-[#e9d5ff] pt-3">
          <div className="flex items-center justify-between text-[#2a1f14]">
            <span className="inline-flex items-center gap-1.5 font-bold">
              <Layers className="h-3.5 w-3.5 text-[#0284c7]" />
              偷看牌山前 {perms.peek_wall_count} 张
            </span>
            <input
              type="range"
              min={0}
              max={10}
              step={1}
              value={perms.peek_wall_count}
              onChange={(e) =>
                updateCheats({
                  enabled: true,
                  peek_wall_count: Number(e.target.value),
                })
              }
              className="w-24 accent-[#0284c7]"
            />
          </div>
          {overlay && overlay.next_wall_tiles.length > 0 && (
            <div className="space-y-2 rounded-[4px] border border-[#bae6fd] bg-[#f0f9ff] p-2">
              <div>
                <div className="mb-1 text-[10px] font-bold text-[#0369a1]">
                  山顶顺序（普通摸牌{!overlay.next_draw_from_back ? " · 下次从这里摸" : ""}）：
                </div>
                <div className="flex flex-wrap gap-1">
                  {overlay.next_wall_tiles.map((t, i) => (
                    <div key={`f-${t}-${i}`} className="flex flex-col items-center gap-0.5">
                      <MahjongTile code={t} size="xs" peeked />
                      <span className="font-mono text-[9px] font-bold text-[#0369a1]">#{i + 1}</span>
                    </div>
                  ))}
                </div>
              </div>
              {overlay.back_wall_tiles && overlay.back_wall_tiles.length > 0 && (
                <div className="border-t border-[#bae6fd] pt-1.5">
                  <div className="mb-1 text-[10px] font-bold text-[#7e22ce]">
                    山尾顺序（杠后补牌{overlay.next_draw_from_back ? " · 下次从这里补" : ""}）：
                  </div>
                  <div className="flex flex-wrap gap-1">
                    {overlay.back_wall_tiles.slice(0, 4).map((t, i) => (
                      <div key={`b-${t}-${i}`} className="flex flex-col items-center gap-0.5">
                        <MahjongTile code={t} size="xs" peeked />
                        <span className="font-mono text-[9px] font-bold text-[#7e22ce]">尾{i + 1}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
