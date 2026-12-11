import React from "react";
import { AlertTriangle, Check, Hand, Sparkles } from "lucide-react";
import type { AdvisorResult, DealInTarget, LegalActionItem } from "../../types/majiang";

interface HumanActionBarProps {
  legalActions: LegalActionItem[];
  hand: string[];
  advisor: AdvisorResult | null;
  swapSelectedIndices: number[];
  swapThreeMode?: string;
  selectedDiscardCode?: string | null;
  selectedDangerTargets?: DealInTarget[] | null;
  dangerConfirmArmed?: boolean;
  paused?: boolean;
  onSubmitAction: (actionIndex: number) => void;
  onConfirmDiscardSelected?: () => void;
  onCancelDiscardSelected?: () => void;
  onConfirmSwap: () => void;
  onClearSwap: () => void;
}

const SUIT_ZH: Record<string, string> = { W: "万", T: "条", B: "筒" };
const NUM_ZH: Record<string, string> = {
  "1": "一",
  "2": "二",
  "3": "三",
  "4": "四",
  "5": "五",
  "6": "六",
  "7": "七",
  "8": "八",
  "9": "九",
};
const HONOR_ZH: Record<string, string> = {
  EW: "东风",
  SW: "南风",
  WW: "西风",
  NW: "北风",
  RD: "红中",
  GD: "发财",
  WD: "白板",
};

function tileCodeZh(code: string): string {
  if (HONOR_ZH[code]) return HONOR_ZH[code];
  if (code.length === 2 && NUM_ZH[code[0]] && SUIT_ZH[code[1]]) {
    return `${NUM_ZH[code[0]]}${SUIT_ZH[code[1]]}`;
  }
  return code;
}

const ACTION_LABEL: Record<string, { text: string; cls: string }> = {
  hu: {
    text: "胡",
    cls: "seal-button text-[#fffdf7] font-black px-5 animate-pulse",
  },
  gang_ming: {
    text: "明杠",
    cls: "border border-[#155d41] bg-[#1b6e4e] text-[#fffdf7] hover:bg-[#14583e]",
  },
  gang_an: {
    text: "暗杠",
    cls: "border border-[#155d41] bg-[#1b6e4e] text-[#fffdf7] hover:bg-[#14583e]",
  },
  gang_bu: {
    text: "补杠",
    cls: "border border-[#155d41] bg-[#1b6e4e] text-[#fffdf7] hover:bg-[#14583e]",
  },
  peng: {
    text: "碰",
    cls: "border border-[#1d4ed8] bg-[#2563eb] text-white hover:bg-[#1d4ed8]",
  },
  chi: {
    text: "吃",
    cls: "border border-[#6d28d9] bg-[#7c3aed] text-white hover:bg-[#6d28d9]",
  },
  pass: {
    text: "过",
    cls: "border border-[#cbb794] bg-[#faf4e8] text-[#5c4934] hover:border-[#9a7b4c] hover:bg-[#f2e7d3] hover:text-[#2b2118]",
  },
};

export const HumanActionBar: React.FC<HumanActionBarProps> = ({
  legalActions,
  hand,
  advisor,
  swapSelectedIndices,
  swapThreeMode = "same_suit",
  selectedDiscardCode = null,
  selectedDangerTargets = null,
  dangerConfirmArmed = false,
  paused = false,
  onSubmitAction,
  onConfirmDiscardSelected,
  onCancelDiscardSelected,
  onConfirmSwap,
  onClearSwap,
}) => {
  if (!legalActions.length) return null;

  if (paused) {
    return (
      <div className="gilt-panel flex items-center justify-center rounded-[4px] px-4 py-2 text-sm font-black text-[#9a5b0c]">
        对局已暂停，请先点击顶部「继续」后再操作
      </div>
    );
  }

  const firstType = legalActions[0].action_type;

  // 1. Ding Que phase
  if (firstType === "ding_que") {
    const counts: Record<string, number> = { W: 0, T: 0, B: 0 };
    for (const t of hand) {
      const s = t.slice(-1);
      if (s in counts) counts[s] += 1;
    }
    return (
      <div className="gilt-panel flex flex-wrap items-center justify-center gap-3 rounded-[4px] px-4 py-2.5">
        <span className="text-sm sm:text-base font-black tracking-wider text-[#8a5713]">
          请选择定缺：
        </span>
        {legalActions.map((act) => {
          const suit = String(act.metadata.suit ?? "");
          const isRec = advisor?.available && advisor.recommended_action_index === act.index;
          return (
            <button
              key={act.index}
              type="button"
              onClick={() => onSubmitAction(act.index)}
              className={`rounded-[3px] border px-4 py-2 text-sm font-black transition cursor-pointer ${
                isRec
                  ? "border-[#e6be6a] bg-[#c82323] text-white shadow-sm"
                  : "border-[#d4c09c] bg-white text-[#2b2118] hover:border-[#b8832a] hover:bg-[#fdf6e7]"
              }`}
            >
              缺{SUIT_ZH[suit] ?? suit} ({counts[suit] ?? 0}张)
              {isRec && <span className="ml-1 text-[#fde047]">★</span>}
            </button>
          );
        })}
      </div>
    );
  }

  // 2. Swap Three phase
  if (firstType === "swap_three") {
    const canConfirm = swapSelectedIndices.length === 3;
    const quickIdx = advisor?.available ? advisor.recommended_action_index : 0;
    const quickTiles = legalActions[quickIdx]?.tiles ?? [];

    return (
      <div className="gilt-panel flex flex-wrap items-center justify-center gap-3 rounded-[4px] px-4 py-2.5">
        <span className="text-sm font-black text-[#8a5713]">
          换三张：点选{swapThreeMode === "any_suit" ? "任意花色" : "同花色"} 3 张（
          {swapSelectedIndices.length}/3）
        </span>
        <button
          type="button"
          disabled={!canConfirm}
          onClick={onConfirmSwap}
          className="inline-flex items-center gap-1 rounded-[3px] border border-[#155d41] bg-[#1b6e4e] px-4 py-1.5 text-sm font-black text-white hover:bg-[#14583e] disabled:opacity-40 cursor-pointer"
        >
          <Check className="h-4 w-4" />
          确认换牌
        </button>
        {swapSelectedIndices.length > 0 && (
          <button
            type="button"
            onClick={onClearSwap}
            className="rounded-[3px] border border-[#d4c09c] bg-white px-3 py-1.5 text-sm font-bold text-[#5c4934] hover:bg-[#faf2e3] cursor-pointer"
          >
            重选
          </button>
        )}
        <button
          type="button"
          onClick={() => onSubmitAction(quickIdx)}
          className="inline-flex items-center gap-1 rounded-[3px] border border-[#d4a853] bg-[#fdf3dc] px-3 py-1.5 text-sm font-bold text-[#8a5713] hover:bg-[#fae7be] cursor-pointer"
        >
          <Sparkles className="h-4 w-4 text-[#b87b1e]" />
          快捷换 ({quickTiles.join(",")})
        </button>
      </div>
    );
  }

  // 3. Regular turn / response window
  const nonDiscards = legalActions.filter((a) => a.action_type !== "discard");
  const hasDiscards = legalActions.some((a) => a.action_type === "discard");

  return (
    <div className="gilt-panel flex min-h-[46px] flex-wrap items-center justify-center gap-2.5 rounded-[4px] px-4 py-1.5">
      {hasDiscards && !selectedDiscardCode && (
        <span className="inline-flex items-center gap-1.5 text-sm font-black text-[#8a5713]">
          <Hand className="h-4 w-4 text-[#b87b1e]" />
          点击手牌选中，再次点击打出
        </span>
      )}

      {hasDiscards && selectedDiscardCode && onConfirmDiscardSelected && (
        <div className="flex flex-wrap items-center gap-2">
          {selectedDangerTargets && selectedDangerTargets.length > 0 ? (
            <button
              type="button"
              onClick={onConfirmDiscardSelected}
              className={`inline-flex items-center gap-1.5 rounded-[3px] border px-4 py-1.5 text-sm font-black tracking-wider text-white cursor-pointer shadow ${
                dangerConfirmArmed
                  ? "border-[#fecaca] bg-[#b91c1c] animate-pulse ring-2 ring-[#ef4444]"
                  : "border-[#fca5a5] bg-[#dc2626] hover:bg-[#b91c1c]"
              }`}
            >
              <AlertTriangle className="h-4 w-4" />
              {dangerConfirmArmed
                ? `确认强制打出 ${tileCodeZh(selectedDiscardCode)}（点炮 · 第3下）`
                : `小心点炮！再点确认打 ${tileCodeZh(selectedDiscardCode)}`}
            </button>
          ) : (
            <button
              type="button"
              onClick={onConfirmDiscardSelected}
              className="seal-button inline-flex items-center gap-1 rounded-[3px] px-4 py-1.5 text-sm font-black tracking-wider text-white cursor-pointer"
            >
              打出 {tileCodeZh(selectedDiscardCode)}
            </button>
          )}
          {onCancelDiscardSelected && (
            <button
              type="button"
              onClick={onCancelDiscardSelected}
              className="rounded-[3px] border border-[#d4c09c] bg-white px-3 py-1.5 text-sm font-bold text-[#5c4934] hover:bg-[#faf2e3] cursor-pointer"
            >
              取消
            </button>
          )}
        </div>
      )}

      {nonDiscards.map((act) => {
        const style = ACTION_LABEL[act.action_type] ?? {
          text: act.action_type,
          cls: "border border-[#d4c09c] bg-white text-[#2b2118]",
        };
        const isRec = advisor?.available && advisor.recommended_action_index === act.index;
        const tileTag =
          act.action_type === "chi"
            ? ` ${act.tiles.join("-")}`
            : act.tiles.length > 0 && act.action_type !== "pass"
              ? ` ${tileCodeZh(act.tiles[0])}`
              : "";
        return (
          <button
            key={act.index}
            type="button"
            onClick={() => onSubmitAction(act.index)}
            className={`inline-flex items-center gap-1 rounded-[3px] px-4 py-2 text-sm sm:text-base font-black shadow-sm transition cursor-pointer ${style.cls} ${
              isRec ? "ring-2 ring-[#f59e0b]" : ""
            }`}
          >
            {style.text}
            {tileTag}
            {isRec && <span className="text-[#fde047]">★</span>}
          </button>
        );
      })}

      {advisor?.available && (
        <button
          type="button"
          onClick={() => onSubmitAction(advisor.recommended_action_index)}
          className="inline-flex items-center gap-1 rounded-[3px] border border-[#9333ea] bg-[#7e22ce] px-3.5 py-2 text-sm font-black text-white hover:bg-[#6b21a8] cursor-pointer"
        >
          <Sparkles className="h-4 w-4" />
          采纳军师
        </button>
      )}
    </div>
  );
};
