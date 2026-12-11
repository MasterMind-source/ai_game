import React from "react";
import type { SeatTenpaiEntry } from "../../types/majiang";
import { MahjongTile } from "./MahjongTile";

interface SeatTenpaiBadgeProps {
  entry?: SeatTenpaiEntry | null;
  compact?: boolean;
  hoveredTileCode?: string | null;
  onHoverTile?: (code: string | null) => void;
}

export const SeatTenpaiBadge: React.FC<SeatTenpaiBadgeProps> = ({
  entry,
  compact = false,
  hoveredTileCode = null,
  onHoverTile,
}) => {
  if (!entry || !entry.is_tenpai || entry.waits.length === 0) return null;

  const hasInWall = entry.total_in_wall > 0;
  const maxShown = compact ? 4 : 6;
  const shownWaits = entry.waits.slice(0, maxShown);
  const extraCount = Math.max(0, entry.waits.length - shownWaits.length);

  return (
    <div
      className={`inline-flex flex-wrap items-center gap-1.5 rounded-[4px] border px-2 py-1 shadow-[0_3px_10px_rgba(7,35,23,0.35)] backdrop-blur-sm ${
        hasInWall
          ? "border-[#f3c65f]/80 bg-[#0b3524]/92 text-[#fef9e7]"
          : "border-[#fca5a5]/75 bg-[#3f1414]/92 text-[#fee2e2]"
      }`}
    >
      {/* Left Label */}
      <div className="flex flex-col items-center leading-tight">
        <span
          className={`rounded-[2px] px-1.5 py-0.5 text-[10px] font-black tracking-wider ${
            hasInWall ? "bg-[#eab308] text-[#1f160c]" : "bg-[#dc2626] text-white"
          }`}
        >
          听牌
        </span>
        <span
          className={`mt-0.5 font-mono text-[9px] font-black whitespace-nowrap ${
            hasInWall ? "text-[#86efac]" : "text-[#fca5a5]"
          }`}
          title={`牌堆剩余 ${entry.total_in_wall} 张，场上未亮出共 ${entry.total_live} 张`}
        >
          {hasInWall
            ? `牌堆${entry.total_in_wall}张`
            : entry.total_live > 0
              ? "牌堆无"
              : "全绝张"}
        </span>
      </div>

      {/* Waiting Tiles with Wall Remaining Status */}
      <div className="flex flex-wrap items-center gap-1">
        {shownWaits.map((w) => {
          const isMatched = Boolean(hoveredTileCode && hoveredTileCode === w.tile);
          const wallOk = w.in_wall > 0;
          const handOnly = w.in_wall === 0 && w.in_other_hands > 0;
          const statusLabel = wallOk
            ? `堆${w.in_wall}`
            : handOnly
              ? `堆0·手${w.in_other_hands}`
              : "绝张";
          const statusCls = wallOk
            ? "bg-[#15803d] text-white"
            : handOnly
              ? "bg-[#d97706] text-white"
              : "bg-[#7f1d1d] text-[#fecaca] line-through";

          return (
            <div
              key={w.tile}
              title={`听 ${w.tile_zh} · 牌堆剩 ${w.in_wall} 张 · 别家手里 ${w.in_other_hands} 张`}
              onMouseEnter={() => onHoverTile?.(w.tile)}
              onMouseLeave={() => onHoverTile?.(null)}
              className="flex flex-col items-center gap-[2px] cursor-pointer"
            >
              <div className={w.live_total === 0 ? "opacity-55 grayscale" : ""}>
                <MahjongTile
                  code={w.tile}
                  size="xxs"
                  matchHighlight={isMatched ? "public" : "none"}
                />
              </div>
              <span
                className={`rounded-[2px] px-1 py-[0.5px] font-mono text-[9px] font-black leading-none whitespace-nowrap ${statusCls}`}
              >
                {statusLabel}
              </span>
            </div>
          );
        })}

        {extraCount > 0 && (
          <span className="rounded bg-white/15 px-1.5 py-0.5 font-mono text-[10px] font-black text-[#fde68a]">
            +{extraCount}
          </span>
        )}
      </div>
    </div>
  );
};
