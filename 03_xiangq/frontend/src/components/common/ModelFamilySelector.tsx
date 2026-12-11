import React, { useMemo } from "react";
import type { StrategyInfo, ThemeMode } from "../../types/xiangqi";

export interface FamilyOptionItem {
  value: string;
  label: string;
  familyId: string;
  familyLabel: string;
  badge?: string;
}

const FAMILY_ORDER = [
  "gemini",
  "openai",
  "claude",
  "deepseek",
  "glm",
  "doubao",
  "qwen",
  "minimax",
  "kimi",
  "builtin",
  "other",
];

function familyRank(fid: string): number {
  const idx = FAMILY_ORDER.indexOf(fid);
  return idx >= 0 ? idx : 99;
}

export function inferXiangqiFamilyMeta(
  strategyId: string,
  isBuiltin?: boolean,
): { familyId: string; familyLabel: string } {
  const s = strategyId.toLowerCase();
  if (isBuiltin || s.startsWith("baseline_")) {
    return { familyId: "builtin", familyLabel: "内置基准标尺" };
  }
  if (s.includes("gemini")) return { familyId: "gemini", familyLabel: "Google / Gemini" };
  if (s.includes("gpt") || s.includes("openai")) {
    return { familyId: "openai", familyLabel: "OpenAI / GPT" };
  }
  if (s.includes("claude")) return { familyId: "claude", familyLabel: "Anthropic / Claude" };
  if (s.includes("ds_") || s.includes("deepseek")) {
    return { familyId: "deepseek", familyLabel: "DeepSeek 深度求索" };
  }
  if (s.includes("glm")) return { familyId: "glm", familyLabel: "智谱 GLM" };
  if (s.includes("doubao")) return { familyId: "doubao", familyLabel: "字节豆包 Doubao" };
  if (s.includes("qwen")) return { familyId: "qwen", familyLabel: "通义 Qwen" };
  if (s.includes("minimax")) return { familyId: "minimax", familyLabel: "MiniMax" };
  if (s.includes("kimi")) return { familyId: "kimi", familyLabel: "Moonshot Kimi" };
  return { familyId: "other", familyLabel: "其他策略插件" };
}

export function strategiesToFamilyItems(strategies: StrategyInfo[]): FamilyOptionItem[] {
  return strategies.map((st) => {
    const fam = inferXiangqiFamilyMeta(st.strategy_id, st.is_builtin);
    return {
      value: st.strategy_id,
      label: st.display_name || st.strategy_id,
      familyId: fam.familyId,
      familyLabel: fam.familyLabel,
      badge: st.is_builtin ? "标尺" : "模型",
    };
  });
}

interface ModelFamilySelectorProps {
  strategies: StrategyInfo[];
  value: string;
  theme: ThemeMode;
  onChange: (strategyId: string, chosen?: StrategyInfo) => void;
  compact?: boolean;
  disabled?: boolean;
}

/**
 * Two-level selector: [大类 / 模型家族] -> [小类 / 具体算法策略]
 * Modeled after 02_majiang's ModelFamilySelector for fast navigation across 18+ strategies.
 */
export const ModelFamilySelector: React.FC<ModelFamilySelectorProps> = ({
  strategies,
  value,
  theme,
  onChange,
  compact = false,
  disabled = false,
}) => {
  const isObsidian = theme === "obsidian";
  const items = useMemo(() => strategiesToFamilyItems(strategies), [strategies]);

  const families = useMemo(() => {
    const map = new Map<string, { id: string; label: string; items: FamilyOptionItem[] }>();
    for (const item of items) {
      const existing = map.get(item.familyId);
      if (existing) {
        existing.items.push(item);
      } else {
        map.set(item.familyId, { id: item.familyId, label: item.familyLabel, items: [item] });
      }
    }
    return Array.from(map.values()).sort(
      (a, b) => familyRank(a.id) - familyRank(b.id) || a.label.localeCompare(b.label),
    );
  }, [items]);

  const selectedItem = useMemo(
    () => items.find((i) => i.value === value) ?? items[0] ?? null,
    [items, value],
  );
  const activeFamily =
    families.find((f) => f.id === selectedItem?.familyId) ?? families[0] ?? null;
  const visibleItems = activeFamily ? activeFamily.items : items;

  const selectCls = `w-full rounded-[2px] border border-current/25 transition-colors focus:border-[#d4a853] focus:outline-none disabled:opacity-50 ${
    compact ? "px-2 py-1 text-[11px]" : "px-2.5 py-1.5 text-xs"
  } ${isObsidian ? "bg-[#221811] text-[#f3ead8]" : "bg-[#fffaf0] text-[#261b12]"}`;

  const handleFamilyChange = (nextFamId: string) => {
    const fam = families.find((f) => f.id === nextFamId);
    if (!fam || fam.items.length === 0) return;
    const first = fam.items[0];
    onChange(
      first.value,
      strategies.find((s) => s.strategy_id === first.value),
    );
  };

  return (
    <div className="grid grid-cols-2 gap-1.5">
      <div>
        {!compact && (
          <div className="mb-1 text-[10px] font-semibold opacity-65">大类 · 模型家族</div>
        )}
        <select
          aria-label="选择模型大类"
          disabled={disabled}
          value={activeFamily?.id ?? ""}
          onChange={(e) => handleFamilyChange(e.target.value)}
          className={selectCls}
        >
          {families.map((fam) => (
            <option key={fam.id} value={fam.id}>
              {fam.label} ({fam.items.length})
            </option>
          ))}
        </select>
      </div>

      <div>
        {!compact && (
          <div className="mb-1 text-[10px] font-semibold opacity-65">小类 · 具体策略</div>
        )}
        <select
          aria-label="选择具体策略"
          disabled={disabled}
          value={selectedItem?.value ?? ""}
          onChange={(e) =>
            onChange(
              e.target.value,
              strategies.find((s) => s.strategy_id === e.target.value),
            )
          }
          className={selectCls}
        >
          {visibleItems.map((it) => (
            <option key={it.value} value={it.value}>
              {it.label}
            </option>
          ))}
        </select>
      </div>
    </div>
  );
};
