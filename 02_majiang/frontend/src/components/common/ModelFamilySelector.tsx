import React, { useMemo } from "react";

export interface FamilyOptionItem {
  value: string;
  label: string;
  familyId: string;
  familyLabel: string;
  badge?: string;
  disabled?: boolean;
}

interface ModelFamilySelectorProps {
  items: FamilyOptionItem[];
  value: string;
  onChange: (value: string) => void;
  emptyOptionLabel?: string;
  compact?: boolean;
  disabled?: boolean;
  familyAriaLabel?: string;
  itemAriaLabel?: string;
}

const FAMILY_ORDER = [
  "openai",
  "claude",
  "deepseek",
  "gemini",
  "minimax",
  "glm",
  "kimi",
  "qwen",
  "builtin",
  "mock",
  "other",
];

function familyRank(fid: string): number {
  const idx = FAMILY_ORDER.indexOf(fid);
  return idx >= 0 ? idx : 99;
}

export function inferFamilyMeta(raw: string): { familyId: string; familyLabel: string } {
  const s = raw.toLowerCase();
  if (s.includes("gpt") || s.includes("openai")) {
    return { familyId: "openai", familyLabel: "OpenAI / GPT" };
  }
  if (s.includes("claude") || s.includes("anthropic")) {
    return { familyId: "claude", familyLabel: "Anthropic / Claude" };
  }
  if (s.includes("gemini") || s.includes("google")) {
    return { familyId: "gemini", familyLabel: "Google / Gemini" };
  }
  if (s.includes("deepseek") || s.includes("ds_")) {
    return { familyId: "deepseek", familyLabel: "DeepSeek" };
  }
  if (s.includes("minimax")) {
    return { familyId: "minimax", familyLabel: "MiniMax" };
  }
  if (s.includes("glm") || s.includes("zhipu")) {
    return { familyId: "glm", familyLabel: "智谱 GLM" };
  }
  if (s.includes("kimi") || s.includes("moonshot")) {
    return { familyId: "kimi", familyLabel: "Moonshot Kimi" };
  }
  if (s.includes("qwen") || s.includes("tongyi")) {
    return { familyId: "qwen", familyLabel: "通义 Qwen" };
  }
  if (s.includes("mock")) {
    return { familyId: "mock", familyLabel: "离线模拟" };
  }
  if (
    s.includes("greedy") ||
    s.includes("balanced") ||
    s.includes("random") ||
    s === "builtin"
  ) {
    return { familyId: "builtin", familyLabel: "内置基础策略" };
  }
  return { familyId: "other", familyLabel: "其他模型" };
}

/**
 * Reusable 2-level selector: [Family] -> [Specific Model / Strategy].
 * Keeps all families (including OpenAI / GPT) cleanly visible without huge flat dropdowns.
 */
export const ModelFamilySelector: React.FC<ModelFamilySelectorProps> = ({
  items,
  value,
  onChange,
  emptyOptionLabel,
  compact = false,
  disabled = false,
  familyAriaLabel = "选择模型家族",
  itemAriaLabel = "选择具体模型",
}) => {
  const families = useMemo(() => {
    const map = new Map<string, { id: string; label: string; items: FamilyOptionItem[] }>();
    for (const item of items) {
      const existing = map.get(item.familyId);
      if (existing) {
        existing.items.push(item);
      } else {
        map.set(item.familyId, {
          id: item.familyId,
          label: item.familyLabel,
          items: [item],
        });
      }
    }
    return Array.from(map.values()).sort(
      (a, b) => familyRank(a.id) - familyRank(b.id) || a.label.localeCompare(b.label)
    );
  }, [items]);

  const selectedItem = useMemo(
    () => items.find((i) => i.value === value) ?? null,
    [items, value]
  );

  const activeFamilyId = selectedItem?.familyId ?? (value ? "" : "__default__");
  const activeFamily = families.find((f) => f.id === activeFamilyId) ?? null;
  const visibleItems = activeFamily ? activeFamily.items : items;

  const selectCls = compact
    ? "w-full rounded-[3px] border border-[#d8c4ea] bg-white px-2 py-1 text-[11px] font-semibold text-[#2a1f14] focus:border-[#7e22ce] focus:outline-none disabled:opacity-50"
    : "w-full rounded-[3px] border border-[#d6c29f] bg-white px-2 py-1.5 text-xs font-semibold text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none disabled:opacity-50";

  const handleFamilyChange = (nextFamId: string) => {
    if (nextFamId === "__default__") {
      onChange("");
      return;
    }
    const fam = families.find((f) => f.id === nextFamId);
    if (!fam || fam.items.length === 0) return;
    const firstEnabled = fam.items.find((x) => !x.disabled) ?? fam.items[0];
    onChange(firstEnabled.value);
  };

  return (
    <div className="grid grid-cols-2 gap-1.5">
      <select
        aria-label={familyAriaLabel}
        disabled={disabled}
        value={activeFamily ? activeFamily.id : emptyOptionLabel ? "__default__" : families[0]?.id ?? ""}
        onChange={(e) => handleFamilyChange(e.target.value)}
        className={selectCls}
      >
        {emptyOptionLabel && <option value="__default__">默认（不指定家族）</option>}
        {families.map((fam) => (
          <option key={fam.id} value={fam.id}>
            {fam.label} ({fam.items.length})
          </option>
        ))}
      </select>

      <select
        aria-label={itemAriaLabel}
        disabled={disabled}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className={selectCls}
      >
        {emptyOptionLabel && <option value="">{emptyOptionLabel}</option>}
        {visibleItems.map((it) => (
          <option key={it.value} value={it.value} disabled={it.disabled}>
            {it.label}
            {it.badge ? ` · ${it.badge}` : ""}
          </option>
        ))}
      </select>
    </div>
  );
};
