import React from "react";
import { RotateCcw, Sliders, X } from "lucide-react";
import type { RuleOptionSchemaItem, ThemeMode } from "../../types/xiangqi";

interface RuleOptionsDrawerProps {
  schema: RuleOptionSchemaItem[];
  overrides: Record<string, unknown>;
  theme: ThemeMode;
  onChange: (next: Record<string, unknown>) => void;
  onReset: () => void;
  onClose: () => void;
}

export const RuleOptionsDrawer: React.FC<RuleOptionsDrawerProps> = ({
  schema,
  overrides,
  theme,
  onChange,
  onReset,
  onClose,
}) => {
  const isObsidian = theme === "obsidian";

  // Group schema items
  const groups = new Map<string, RuleOptionSchemaItem[]>();
  for (const item of schema) {
    const list = groups.get(item.group) ?? [];
    list.push(item);
    groups.set(item.group, list);
  }

  const getVal = (item: RuleOptionSchemaItem) =>
    item.key in overrides ? overrides[item.key] : item.default;

  const setVal = (key: string, val: unknown) => {
    onChange({ ...overrides, [key]: val });
  };

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/45">
      <div
        className={`flex h-full w-full max-w-md flex-col border-l p-4 text-xs shadow-2xl ${
          isObsidian
            ? "border-[#d4a853]/35 bg-[#16100c] text-[#f3ead8]"
            : "border-[#b88d44]/50 bg-[#faf3e6] text-[#261b12]"
        }`}
      >
        <div className="flex items-center justify-between border-b border-current/15 pb-3">
          <div className="flex items-center gap-2 font-bold">
            <Sliders className="h-4 w-4 text-[#d4a853]" />
            规则细项动态装配
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={onReset}
              className="inline-flex items-center gap-1 rounded-[2px] border border-current/20 px-2 py-1 text-[11px] hover:bg-[#d4a853]/15"
            >
              <RotateCcw className="h-3 w-3" />
              恢复默认
            </button>
            <button onClick={onClose} className="rounded-[2px] p-1 opacity-70 hover:opacity-100">
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="mt-4 flex-1 space-y-5 overflow-y-auto pr-1">
          {Array.from(groups.entries()).map(([groupName, items]) => (
            <div key={groupName} className="space-y-2.5">
              <div className="border-b border-[#d4a853]/30 pb-1 text-[11px] font-bold tracking-wider text-[#b47c18]">
                {groupName}
              </div>

              {items.map((item) => {
                const val = getVal(item);
                return (
                  <div key={item.key} className="flex items-center justify-between gap-3">
                    <div className="min-w-0">
                      <div className="font-medium">{item.label}</div>
                      {item.description && (
                        <div className="text-[10px] opacity-60">{item.description}</div>
                      )}
                    </div>

                    {item.control === "toggle" && (
                      <input
                        type="checkbox"
                        checked={Boolean(val)}
                        onChange={(e) => setVal(item.key, e.target.checked)}
                        className="h-4 w-4 accent-[#b91c1c]"
                      />
                    )}

                    {item.control === "number" && (
                      <input
                        type="number"
                        min={item.min}
                        max={item.max}
                        step={item.step ?? 1}
                        value={Number(val ?? 0)}
                        onChange={(e) => setVal(item.key, Number(e.target.value))}
                        className="w-24 rounded-[2px] border border-current/25 bg-transparent px-2 py-1 text-right font-mono"
                      />
                    )}

                    {item.control === "select" && (
                      <select
                        value={String(val ?? "")}
                        onChange={(e) => setVal(item.key, e.target.value)}
                        className={`rounded-[2px] border border-current/25 px-2 py-1 ${
                          isObsidian ? "bg-[#221811]" : "bg-[#fffaf0]"
                        }`}
                      >
                        {(item.options ?? []).map((opt) => (
                          <option key={String(opt.value)} value={String(opt.value)}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    )}

                    {item.control === "text" && (
                      <input
                        type="text"
                        value={String(val ?? "")}
                        onChange={(e) => setVal(item.key, e.target.value)}
                        className="w-40 rounded-[2px] border border-current/25 bg-transparent px-2 py-1 font-mono text-[11px]"
                      />
                    )}
                  </div>
                );
              })}
            </div>
          ))}
        </div>

        <div className="mt-4 border-t border-current/15 pt-3">
          <button
            onClick={onClose}
            className="seal-button w-full rounded-[2px] py-2 text-xs font-bold tracking-wider"
          >
            应用规则配置
          </button>
        </div>
      </div>
    </div>
  );
};
