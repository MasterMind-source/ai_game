import React from "react";
import { BrandLogo, type AIBrandProfile } from "../../utils/aiBranding";
import { MahjongTile } from "./MahjongTile";

interface SeatOrder {
  bottom: number;
  right: number;
  top: number;
  left: number;
}

interface CenterBoardProps {
  discards: Record<string, string[]>;
  wallRemaining: number;
  turnIndex: number;
  currentSeat: number;
  finished: boolean;
  winners: number[];
  lastDiscardSeat: number | null;
  seatOrder?: SeatOrder;
  brands?: Record<number, AIBrandProfile>;
  peekNextTiles?: string[];
  dice?: number[];
  hoveredTileCode?: string | null;
  onHoverTile?: (code: string | null) => void;
  compact?: boolean;
}

function allocateWallStacks(wallRemaining: number): [number, number, number, number] {
  const totalStacks = Math.ceil(wallRemaining / 2);
  const capPerSide = 9;
  const counts: [number, number, number, number] = [0, 0, 0, 0];
  let rem = totalStacks;
  for (let side = 0; side < 4 && rem > 0; side++) {
    const take = Math.min(capPerSide, rem);
    counts[side] = take;
    rem -= take;
  }
  return counts;
}

const DiscardRiver: React.FC<{
  tiles: string[];
  columns: number;
  isLatestSeat: boolean;
  label: string;
  brand?: AIBrandProfile;
  hoveredTileCode?: string | null;
  onHoverTile?: (code: string | null) => void;
  compact?: boolean;
  horizontal?: boolean;
}> = ({
  tiles,
  columns,
  isLatestSeat,
  label,
  brand,
  hoveredTileCode = null,
  onHoverTile,
  compact = false,
  horizontal = true,
}) => {
  // Dynamic column expansion + gentle inner scale so even 30+ discards stay 100% visible
  // without ever resizing the fixed outer pond slot.
  const tileSize: "xxs" | "xs" | "sm" | "md" = compact
    ? tiles.length > (horizontal ? 14 : 12)
      ? "xxs"
      : "xs"
    : tiles.length > (horizontal ? 20 : 16)
      ? "xxs"
      : tiles.length > (horizontal ? 14 : 11)
        ? "xs"
        : tiles.length > (horizontal ? 9 : 7)
          ? "sm"
          : "md";

  let effectiveCols = columns;
  if (horizontal) {
    if (tiles.length > 27) effectiveCols = 11;
    else if (tiles.length > 21) effectiveCols = 10;
    else if (tiles.length > 14) effectiveCols = 9;
    else effectiveCols = compact ? 7 : 8;
  } else {
    if (tiles.length > 24) effectiveCols = 7;
    else if (tiles.length > 16) effectiveCols = 6;
    else if (tiles.length > 12) effectiveCols = 5;
    else effectiveCols = 4;
  }

  const rows = Math.max(1, Math.ceil(tiles.length / effectiveCols));
  const maxComfortRows = horizontal ? 3 : 4;
  const maxComfortCols = horizontal ? (compact ? 9 : 11) : compact ? 5 : 6;
  const rowScale = rows > maxComfortRows ? maxComfortRows / rows : 1;
  const colScale = effectiveCols > maxComfortCols ? maxComfortCols / effectiveCols : 1;
  const innerScale = Math.max(0.68, Math.min(1, rowScale, colScale));

  // Fixed slot dimensions so adding discard rows NEVER resizes the surrounding table
  const boxStyle: React.CSSProperties = horizontal
    ? {
        width: compact ? 304 : 456,
        height: compact ? 118 : 156,
        borderColor: brand ? `${brand.accent}99` : "rgba(245, 223, 166, 0.4)",
        boxShadow: isLatestSeat && brand ? `0 0 14px ${brand.glowRgba}` : undefined,
      }
    : {
        width: compact ? 200 : 282,
        height: compact ? 164 : 228,
        borderColor: brand ? `${brand.accent}99` : "rgba(245, 223, 166, 0.4)",
        boxShadow: isLatestSeat && brand ? `0 0 14px ${brand.glowRgba}` : undefined,
      };

  return (
    <div
      className="relative flex flex-col items-center justify-center rounded-[5px] border bg-[#0f4c34]/26 px-2 pt-3.5 pb-1.5"
      style={boxStyle}
    >
      {/* Top-Left Brand Owner Pill */}
      <div
        className="pointer-events-none absolute -top-2.5 left-2 z-10 inline-flex items-center gap-1 rounded-[3px] border px-1.5 py-[1px] text-[10px] font-black shadow-xs"
        style={
          brand
            ? {
                background: brand.accent,
                borderColor: brand.tileBack.border,
                color: "#ffffff",
              }
            : {
                background: "#0f4c34",
                borderColor: "rgba(245,223,166,0.5)",
                color: "#fef3c7",
              }
        }
      >
        {brand && <BrandLogo family={brand.family} size={11} color="#ffffff" />}
        <span>{brand ? brand.shortName : label}</span>
        {tiles.length > 0 && (
          <span className="ml-0.5 rounded bg-black/25 px-1 font-mono text-[9px] font-bold">
            {tiles.length}
          </span>
        )}
      </div>

      {tiles.length === 0 ? (
        <span className="text-xs font-extrabold tracking-widest text-[#e6f7ef]/55 select-none">
          暂未出牌
        </span>
      ) : (
        <div
          className="grid content-center justify-items-center gap-[2px] origin-center transition-transform duration-150"
          style={{
            gridTemplateColumns: `repeat(${effectiveCols}, minmax(0, auto))`,
            transform: innerScale < 1 ? `scale(${innerScale})` : undefined,
          }}
        >
          {tiles.map((code, idx) => {
            const isNewest = isLatestSeat && idx === tiles.length - 1;
            const isMatched = Boolean(hoveredTileCode && code === hoveredTileCode);
            return (
              <div key={`${code}-${idx}`} className="relative">
                <MahjongTile
                  code={code}
                  size={tileSize}
                  tileBack={brand?.tileBack}
                  highlighted={isNewest}
                  matchHighlight={isMatched ? "public" : "none"}
                  onMouseEnter={onHoverTile ? () => onHoverTile(code) : undefined}
                  onMouseLeave={onHoverTile ? () => onHoverTile(null) : undefined}
                />
                {isNewest && (
                  <span className="pointer-events-none absolute -top-3 left-1/2 -translate-x-1/2 text-xs font-black leading-none text-[#fde047] drop-shadow animate-bounce">
                    ▼
                  </span>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

export const CenterBoard: React.FC<CenterBoardProps> = ({
  discards,
  wallRemaining,
  turnIndex,
  currentSeat,
  finished,
  winners,
  lastDiscardSeat,
  seatOrder = { bottom: 0, right: 1, top: 2, left: 3 },
  brands = {},
  peekNextTiles = [],
  dice = [],
  hoveredTileCode = null,
  onHoverTile,
  compact = false,
}) => {
  const [northWall, eastWall, southWall, westWall] = allocateWallStacks(wallRemaining);

  const activeDir = (seat: number) => !finished && currentSeat === seat;
  const activeColor = (seat: number) => brands[seat]?.accent ?? "#d97706";

  return (
    <div className="relative grid grid-cols-[auto_auto_auto] grid-rows-[auto_auto_auto] items-center justify-items-center gap-2">
      {/* Row 1, Col 2: Top Seat Discard River */}
      <div className="col-start-2 row-start-1">
        <DiscardRiver
          tiles={discards[String(seatOrder.top)] ?? []}
          columns={compact ? 6 : 7}
          isLatestSeat={lastDiscardSeat === seatOrder.top}
          label="对家舍牌"
          brand={brands[seatOrder.top]}
          hoveredTileCode={hoveredTileCode}
          onHoverTile={onHoverTile}
          compact={compact}
          horizontal
        />
      </div>

      {/* Row 2, Col 1: Left Seat Discard River */}
      <div className="col-start-1 row-start-2">
        <DiscardRiver
          tiles={discards[String(seatOrder.left)] ?? []}
          columns={4}
          isLatestSeat={lastDiscardSeat === seatOrder.left}
          label="上家舍牌"
          brand={brands[seatOrder.left]}
          hoveredTileCode={hoveredTileCode}
          onHoverTile={onHoverTile}
          compact={compact}
          horizontal={false}
        />
      </div>

      {/* Row 2, Col 2: Central 4-Side Tile Wall + Sunlit Compass */}
      <div className="relative col-start-2 row-start-2 flex flex-col items-center justify-center p-1">
        {/* North Wall */}
        <div className="mb-1.5 flex h-[14px] items-center justify-center gap-[2px]">
          {Array.from({ length: 9 }).map((_, i) => (
            <div
              key={`nw-${i}`}
              className={`h-[13px] w-[14px] rounded-[1px] transition-opacity duration-300 ${
                i < northWall ? "wall-brick-h opacity-100" : "opacity-0"
              }`}
            />
          ))}
        </div>

        <div className="flex items-center justify-center gap-1.5">
          {/* West Wall */}
          <div className="flex w-[14px] flex-col items-center justify-center gap-[2px]">
            {Array.from({ length: 9 }).map((_, i) => (
              <div
                key={`ww-${i}`}
                className={`h-[11px] w-[13px] rounded-[1px] transition-opacity duration-300 ${
                  i < westWall ? "wall-brick-v opacity-100" : "opacity-0"
                }`}
              />
            ))}
          </div>

          {/* Center Compass Plaque */}
          <div className="relative flex h-[120px] w-[166px] flex-col items-center justify-center rounded-[5px] border-2 border-[#d4a853] bg-[#fffdf7]/96 shadow-[0_8px_22px_rgba(8,40,27,0.28),inset_0_0_0_1px_rgba(255,255,255,0.8)]">
            <div
              className="absolute top-0 left-3 right-3 h-[4px] rounded-b transition-colors"
              style={{
                background: activeDir(seatOrder.top) ? activeColor(seatOrder.top) : "#e7dac2",
                boxShadow: activeDir(seatOrder.top)
                  ? `0 0 10px ${activeColor(seatOrder.top)}`
                  : undefined,
              }}
            />
            <div
              className="absolute bottom-0 left-3 right-3 h-[4px] rounded-t transition-colors"
              style={{
                background: activeDir(seatOrder.bottom)
                  ? activeColor(seatOrder.bottom)
                  : "#e7dac2",
                boxShadow: activeDir(seatOrder.bottom)
                  ? `0 0 10px ${activeColor(seatOrder.bottom)}`
                  : undefined,
              }}
            />
            <div
              className="absolute left-0 top-3 bottom-3 w-[4px] rounded-r transition-colors"
              style={{
                background: activeDir(seatOrder.left) ? activeColor(seatOrder.left) : "#e7dac2",
                boxShadow: activeDir(seatOrder.left)
                  ? `0 0 10px ${activeColor(seatOrder.left)}`
                  : undefined,
              }}
            />
            <div
              className="absolute right-0 top-3 bottom-3 w-[4px] rounded-l transition-colors"
              style={{
                background: activeDir(seatOrder.right) ? activeColor(seatOrder.right) : "#e7dac2",
                boxShadow: activeDir(seatOrder.right)
                  ? `0 0 10px ${activeColor(seatOrder.right)}`
                  : undefined,
              }}
            />

            <span
              className="absolute top-1.5 text-[11px] font-black"
              style={{ color: activeDir(seatOrder.top) ? activeColor(seatOrder.top) : "#a48f72" }}
            >
              对
            </span>
            <span
              className="absolute bottom-1.5 text-[11px] font-black"
              style={{
                color: activeDir(seatOrder.bottom) ? activeColor(seatOrder.bottom) : "#a48f72",
              }}
            >
              本
            </span>
            <span
              className="absolute left-1.5 text-[11px] font-black"
              style={{ color: activeDir(seatOrder.left) ? activeColor(seatOrder.left) : "#a48f72" }}
            >
              上
            </span>
            <span
              className="absolute right-1.5 text-[11px] font-black"
              style={{
                color: activeDir(seatOrder.right) ? activeColor(seatOrder.right) : "#a48f72",
              }}
            >
              下
            </span>

            <div className="text-[11px] font-extrabold tracking-widest text-[#826c50]">余 牌</div>
            <div className="font-mono text-3xl font-black leading-none text-[#1b6e4e]">
              {wallRemaining}
            </div>
            <div className="mt-1 text-xs font-extrabold text-[#6b563c]">
              第 <span className="font-mono font-black text-[#c82323]">{turnIndex}</span> 巡
              {dice.length === 2 && (
                <span className="ml-1.5 font-mono font-black text-[#826c50]" title="本局开牌骰子">
                  骰 {dice[0]}+{dice[1]}
                </span>
              )}
            </div>
            {winners.length > 0 && (
              <div className="mt-1 flex items-center gap-1 rounded-[3px] bg-[#2a1f14]/90 px-1.5 py-[2px]">
                <span className="text-[10px] font-black text-[#fde047]">胡</span>
                {winners.map((w) => {
                  const wb = brands[w];
                  return (
                    <span
                      key={w}
                      title={wb?.shortName ?? `S${w}`}
                      className="inline-flex h-4 w-4 items-center justify-center rounded-[2px]"
                      style={{ background: wb?.tileBack.bg ?? "#c82323" }}
                    >
                      {wb ? (
                        <BrandLogo family={wb.family} size={11} color="#ffffff" />
                      ) : (
                        <span className="text-[9px] font-black text-white">{w}</span>
                      )}
                    </span>
                  );
                })}
              </div>
            )}
          </div>

          {/* East Wall */}
          <div className="flex w-[14px] flex-col items-center justify-center gap-[2px]">
            {Array.from({ length: 9 }).map((_, i) => (
              <div
                key={`ew-${i}`}
                className={`h-[11px] w-[13px] rounded-[1px] transition-opacity duration-300 ${
                  i < eastWall ? "wall-brick-v opacity-100" : "opacity-0"
                }`}
              />
            ))}
          </div>
        </div>

        {/* South Wall */}
        <div className="mt-1.5 flex h-[14px] items-center justify-center gap-[2px]">
          {Array.from({ length: 9 }).map((_, i) => (
            <div
              key={`sw-${i}`}
              className={`h-[13px] w-[14px] rounded-[1px] transition-opacity duration-300 ${
                i < southWall ? "wall-brick-h opacity-100" : "opacity-0"
              }`}
            />
          ))}
        </div>

        {peekNextTiles.length > 0 && (
          <div className="pointer-events-none absolute -bottom-11 left-1/2 z-20 flex -translate-x-1/2 items-center gap-1 whitespace-nowrap rounded-[3px] border border-[#c084fc] bg-[#faf5ff]/95 px-2 py-1 shadow-md">
            <span className="text-[10px] font-black text-[#7e22ce]">来牌</span>
            {peekNextTiles.slice(0, 5).map((t, idx) => (
              <MahjongTile
                key={`pw-${idx}`}
                code={t}
                size="xxs"
                peeked
                matchHighlight={hoveredTileCode && t === hoveredTileCode ? "peeked" : "none"}
              />
            ))}
          </div>
        )}
      </div>

      {/* Row 2, Col 3: Right Seat Discard River */}
      <div className="col-start-3 row-start-2">
        <DiscardRiver
          tiles={discards[String(seatOrder.right)] ?? []}
          columns={4}
          isLatestSeat={lastDiscardSeat === seatOrder.right}
          label="下家舍牌"
          brand={brands[seatOrder.right]}
          hoveredTileCode={hoveredTileCode}
          onHoverTile={onHoverTile}
          compact={compact}
          horizontal={false}
        />
      </div>

      {/* Row 3, Col 2: Bottom Seat Discard River */}
      <div className="col-start-2 row-start-3">
        <DiscardRiver
          tiles={discards[String(seatOrder.bottom)] ?? []}
          columns={compact ? 6 : 7}
          isLatestSeat={lastDiscardSeat === seatOrder.bottom}
          label="本家舍牌"
          brand={brands[seatOrder.bottom]}
          hoveredTileCode={hoveredTileCode}
          onHoverTile={onHoverTile}
          compact={compact}
          horizontal
        />
      </div>
    </div>
  );
};
