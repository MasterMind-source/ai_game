import React, { useMemo } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  PIECE_LABELS,
  buildLegalTargetsMap,
  parseUcciMove,
  sqToRowCol,
  sqToUcci,
} from "../../lib/xiangqi";
import type { LastMoveInfo, Side, ThemeMode } from "../../types/xiangqi";

interface XiangqiBoardProps {
  squares: number[];
  sideToMove: Side;
  legalMovesUcci: string[];
  interactive: boolean;
  flipped: boolean;
  theme: ThemeMode;
  inCheck: boolean;
  lastMove: LastMoveInfo | null;
  advisorBestUcci?: string | null;
  selectedSq: number | null;
  onSelectSq: (sq: number | null) => void;
  onSubmitMove: (ucci: string) => void;
  statusBanner?: string | null;
  compact?: boolean;
}

const CELL = 64;
const PAD_X = 48;
const PAD_Y = 50;
const BOARD_W = PAD_X * 2 + CELL * 8; // 608
const BOARD_H = PAD_Y * 2 + CELL * 9; // 676

const RED_FILE_LABELS = ["九", "八", "七", "六", "五", "四", "三", "二", "一"];
const BLACK_FILE_LABELS = ["1", "2", "3", "4", "5", "6", "7", "8", "9"];

// Authentic cannon (2,1/7 & 7,1/7) and pawn (3,0/2/4/6/8 & 6,0/2/4/6/8) star marker intersections
const STAR_POINTS: Array<[number, number]> = [
  [2, 1],
  [2, 7],
  [3, 0],
  [3, 2],
  [3, 4],
  [3, 6],
  [3, 8],
  [6, 0],
  [6, 2],
  [6, 4],
  [6, 6],
  [6, 8],
  [7, 1],
  [7, 7],
];

function renderStarMark(row: number, col: number, color: string) {
  const cx = PAD_X + col * CELL;
  const cy = PAD_Y + row * CELL;
  const g = 5;
  const len = 10;
  const segs: string[] = [];

  if (col > 0) {
    // left-top & left-bottom L-corners
    segs.push(`M ${cx - g - len} ${cy - g} L ${cx - g} ${cy - g} L ${cx - g} ${cy - g - len}`);
    segs.push(`M ${cx - g - len} ${cy + g} L ${cx - g} ${cy + g} L ${cx - g} ${cy + g + len}`);
  }
  if (col < 8) {
    // right-top & right-bottom L-corners
    segs.push(`M ${cx + g + len} ${cy - g} L ${cx + g} ${cy - g} L ${cx + g} ${cy - g - len}`);
    segs.push(`M ${cx + g + len} ${cy + g} L ${cx + g} ${cy + g} L ${cx + g} ${cy + g + len}`);
  }
  return <path key={`star-${row}-${col}`} d={segs.join(" ")} fill="none" stroke={color} strokeWidth={1.35} />;
}

export const XiangqiBoard: React.FC<XiangqiBoardProps> = ({
  squares,
  sideToMove,
  legalMovesUcci,
  interactive,
  flipped,
  theme,
  inCheck,
  lastMove,
  advisorBestUcci,
  selectedSq,
  onSelectSq,
  onSubmitMove,
  statusBanner,
  compact = false,
}) => {
  const legalTargetsMap = useMemo(() => buildLegalTargetsMap(legalMovesUcci), [legalMovesUcci]);
  const selectedTargets = selectedSq !== null ? legalTargetsMap.get(selectedSq) : undefined;
  const advisorMove = useMemo(
    () => (advisorBestUcci ? parseUcciMove(advisorBestUcci) : null),
    [advisorBestUcci],
  );

  const isObsidian = theme === "obsidian";
  const lineColor = isObsidian ? "rgba(218, 179, 102, 0.56)" : "#5c3b1e";
  const outerBorderColor = isObsidian ? "rgba(218, 179, 102, 0.82)" : "#472a13";
  const riverTextColor = isObsidian ? "rgba(224, 187, 114, 0.72)" : "rgba(92, 59, 30, 0.78)";
  const coordColor = isObsidian ? "rgba(218, 184, 122, 0.62)" : "rgba(92, 59, 30, 0.7)";

  const toViewCoords = (sq: number) => {
    const [r, c] = sqToRowCol(sq);
    const vr = flipped ? 9 - r : r;
    const vc = flipped ? 8 - c : c;
    return { x: PAD_X + vc * CELL, y: PAD_Y + vr * CELL };
  };

  const checkedKingSq = useMemo(() => {
    if (!inCheck) return null;
    const targetKing = sideToMove === "RED" ? 1 : -1;
    const idx = squares.indexOf(targetKing);
    return idx >= 0 ? idx : null;
  }, [inCheck, sideToMove, squares]);

  const handleIntersectionClick = (sq: number) => {
    if (!interactive) return;
    const piece = squares[sq] ?? 0;
    const isOwnPiece = sideToMove === "RED" ? piece > 0 : piece < 0;

    if (selectedSq !== null) {
      if (selectedSq === sq) {
        onSelectSq(null);
        return;
      }
      if (selectedTargets && selectedTargets.has(sq)) {
        const ucci = `${sqToUcci(selectedSq)}${sqToUcci(sq)}`;
        onSelectSq(null);
        onSubmitMove(ucci);
        return;
      }
    }

    if (isOwnPiece && legalTargetsMap.has(sq)) {
      onSelectSq(sq);
    } else {
      onSelectSq(null);
    }
  };

  const topLabels = flipped ? [...RED_FILE_LABELS].reverse() : BLACK_FILE_LABELS;
  const bottomLabels = flipped ? [...BLACK_FILE_LABELS].reverse() : RED_FILE_LABELS;

  const renderVectorArrow = (
    fromSq: number,
    toSq: number,
    stroke: string,
    markerId: string,
    dashed = false,
  ) => {
    const from = toViewCoords(fromSq);
    const to = toViewCoords(toSq);
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    const dist = Math.hypot(dx, dy) || 1;
    const startOffset = 18;
    const endOffset = 22;
    const x1 = from.x + (dx / dist) * startOffset;
    const y1 = from.y + (dy / dist) * startOffset;
    const x2 = to.x - (dx / dist) * endOffset;
    const y2 = to.y - (dy / dist) * endOffset;

    return (
      <line
        x1={x1}
        y1={y1}
        x2={x2}
        y2={y2}
        stroke={stroke}
        strokeWidth={4.5}
        strokeLinecap="round"
        strokeDasharray={dashed ? "7 5" : undefined}
        markerEnd={`url(#${markerId})`}
        opacity={0.86}
      />
    );
  };

  return (
    <div
      className={`relative flex h-full w-full select-none items-center justify-center rounded-[4px] p-2 sm:p-2.5 ${
        isObsidian ? "chess-wood-frame-obsidian" : "chess-wood-frame-paper"
      }`}
    >
      <div
        className="relative h-full w-full overflow-hidden rounded-[2px]"
        style={{
          background: isObsidian
            ? "radial-gradient(ellipse at 50% 45%, #241b13 0%, #1a120c 68%, #130d08 100%)"
            : "radial-gradient(ellipse at 50% 45%, #f5e2ba 0%, #ecd2a2 65%, #dfc08b 100%)",
          boxShadow: isObsidian
            ? "inset 0 0 0 1px rgba(212, 168, 83, 0.35), inset 0 0 42px rgba(0,0,0,0.65)"
            : "inset 0 0 0 1px rgba(105, 64, 28, 0.45), inset 0 0 36px rgba(132, 86, 36, 0.16)",
        }}
      >
        <svg
          viewBox={`0 0 ${BOARD_W} ${BOARD_H}`}
          preserveAspectRatio="xMidYMid meet"
          className={`block h-full w-full ${compact ? "max-h-[62vh]" : "max-h-[93vh]"}`}
          style={{ aspectRatio: `${BOARD_W} / ${BOARD_H}` }}
        >
          <defs>
            {/* Arrow markers */}
            <marker id="arrow-last" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill={isObsidian ? "#e6b85c" : "#c27d18"} />
            </marker>
            <marker id="arrow-advisor" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981" />
            </marker>

            {/* 3D Carved Wood Piece Gradients */}
            <radialGradient id="piece-wood-paper" cx="38%" cy="30%" r="68%">
              <stop offset="0%" stopColor="#fffdf6" />
              <stop offset="58%" stopColor="#f5e6c8" />
              <stop offset="88%" stopColor="#dfc293" />
              <stop offset="100%" stopColor="#be9660" />
            </radialGradient>
            <radialGradient id="piece-wood-obsidian-red" cx="36%" cy="28%" r="70%">
              <stop offset="0%" stopColor="#3c1b18" />
              <stop offset="65%" stopColor="#26100e" />
              <stop offset="100%" stopColor="#160807" />
            </radialGradient>
            <radialGradient id="piece-wood-obsidian-black" cx="36%" cy="28%" r="70%">
              <stop offset="0%" stopColor="#1d2825" />
              <stop offset="65%" stopColor="#111917" />
              <stop offset="100%" stopColor="#090e0d" />
            </radialGradient>
            <filter id="piece-shadow" x="-25%" y="-25%" width="150%" height="150%">
              <feDropShadow dx="0" dy="3" stdDeviation="2.2" floodColor="#180d05" floodOpacity="0.46" />
            </filter>
          </defs>

          {/* Outer double traditional frame */}
          <rect
            x={PAD_X - 9}
            y={PAD_Y - 9}
            width={CELL * 8 + 18}
            height={CELL * 9 + 18}
            fill="none"
            stroke={outerBorderColor}
            strokeWidth={2.5}
          />
          <rect
            x={PAD_X}
            y={PAD_Y}
            width={CELL * 8}
            height={CELL * 9}
            fill="none"
            stroke={lineColor}
            strokeWidth={1.6}
          />

          {/* Horizontal rank lines */}
          {Array.from({ length: 10 }, (_, r) => (
            <line
              key={`h-${r}`}
              x1={PAD_X}
              y1={PAD_Y + r * CELL}
              x2={PAD_X + CELL * 8}
              y2={PAD_Y + r * CELL}
              stroke={lineColor}
              strokeWidth={1.35}
            />
          ))}

          {/* Vertical file lines (split across Chu River / Han Border for inner files 1..7) */}
          {Array.from({ length: 9 }, (_, c) => {
            const x = PAD_X + c * CELL;
            if (c === 0 || c === 8) {
              return (
                <line
                  key={`v-${c}`}
                  x1={x}
                  y1={PAD_Y}
                  x2={x}
                  y2={PAD_Y + CELL * 9}
                  stroke={lineColor}
                  strokeWidth={1.5}
                />
              );
            }
            return (
              <g key={`v-${c}`}>
                <line x1={x} y1={PAD_Y} x2={x} y2={PAD_Y + CELL * 4} stroke={lineColor} strokeWidth={1.35} />
                <line x1={x} y1={PAD_Y + CELL * 5} x2={x} y2={PAD_Y + CELL * 9} stroke={lineColor} strokeWidth={1.35} />
              </g>
            );
          })}

          {/* Palace diagonals (top & bottom) */}
          <line x1={PAD_X + 3 * CELL} y1={PAD_Y} x2={PAD_X + 5 * CELL} y2={PAD_Y + 2 * CELL} stroke={lineColor} strokeWidth={1.35} />
          <line x1={PAD_X + 5 * CELL} y1={PAD_Y} x2={PAD_X + 3 * CELL} y2={PAD_Y + 2 * CELL} stroke={lineColor} strokeWidth={1.35} />
          <line x1={PAD_X + 3 * CELL} y1={PAD_Y + 7 * CELL} x2={PAD_X + 5 * CELL} y2={PAD_Y + 9 * CELL} stroke={lineColor} strokeWidth={1.35} />
          <line x1={PAD_X + 5 * CELL} y1={PAD_Y + 7 * CELL} x2={PAD_X + 3 * CELL} y2={PAD_Y + 9 * CELL} stroke={lineColor} strokeWidth={1.35} />

          {/* Cannon & Pawn cross star markers */}
          {STAR_POINTS.map(([r, c]) => renderStarMark(r, c, lineColor))}

          {/* Chu River / Han Border calligraphy */}
          <text
            x={PAD_X + CELL * 2}
            y={PAD_Y + CELL * 4.5 + 10}
            textAnchor="middle"
            fill={riverTextColor}
            fontSize={29}
            fontWeight={600}
            letterSpacing="0.35em"
          >
            {flipped ? "漢 界" : "楚 河"}
          </text>
          <text
            x={PAD_X + CELL * 6}
            y={PAD_Y + CELL * 4.5 + 10}
            textAnchor="middle"
            fill={riverTextColor}
            fontSize={29}
            fontWeight={600}
            letterSpacing="0.35em"
          >
            {flipped ? "楚 河" : "漢 界"}
          </text>

          {/* File coordinate labels (top & bottom) */}
          {topLabels.map((lbl, i) => (
            <text
              key={`top-lbl-${i}`}
              x={PAD_X + i * CELL}
              y={24}
              textAnchor="middle"
              fill={coordColor}
              fontSize={13}
              fontWeight={600}
            >
              {lbl}
            </text>
          ))}
          {bottomLabels.map((lbl, i) => (
            <text
              key={`bot-lbl-${i}`}
              x={PAD_X + i * CELL}
              y={BOARD_H - 14}
              textAnchor="middle"
              fill={coordColor}
              fontSize={13}
              fontWeight={600}
            >
              {lbl}
            </text>
          ))}

          {/* Last Move origin & destination corner brackets */}
          {lastMove && (
            <g>
              {[lastMove.from_sq, lastMove.to_sq].map((sq, idx) => {
                const { x, y } = toViewCoords(sq);
                const r = 27;
                const c = isObsidian ? "#eab308" : "#c87a10";
                return (
                  <rect
                    key={`lm-${idx}`}
                    x={x - r}
                    y={y - r}
                    width={r * 2}
                    height={r * 2}
                    rx={4}
                    fill={idx === 1 ? (isObsidian ? "rgba(234,179,8,0.14)" : "rgba(217,119,6,0.14)") : "none"}
                    stroke={c}
                    strokeWidth={idx === 1 ? 2.2 : 1.5}
                    strokeDasharray={idx === 0 ? "5 4" : undefined}
                  />
                );
              })}
              {renderVectorArrow(
                lastMove.from_sq,
                lastMove.to_sq,
                isObsidian ? "rgba(230, 184, 92, 0.72)" : "rgba(194, 125, 24, 0.65)",
                "arrow-last",
              )}
            </g>
          )}

          {/* Advisor Recommended Move Arrow */}
          {advisorMove &&
            renderVectorArrow(
              advisorMove.fromSq,
              advisorMove.toSq,
              "#10b981",
              "arrow-advisor",
              true,
            )}

          {/* Checked King crimson pulse halo */}
          {checkedKingSq !== null && (() => {
            const { x, y } = toViewCoords(checkedKingSq);
            return (
              <circle
                cx={x}
                cy={y}
                r={31}
                fill="rgba(220, 38, 38, 0.24)"
                stroke="#ef4444"
                strokeWidth={2.8}
              />
            );
          })()}

          {/* Chess pieces */}
          {squares.map((piece, sq) => {
            if (piece === 0) return null;
            const { x, y } = toViewCoords(sq);
            const isRed = piece > 0;
            const isSelected = selectedSq === sq;
            const isCaptureTarget = Boolean(selectedTargets && selectedTargets.has(sq));
            const label = PIECE_LABELS[piece] ?? "?";
            const canClick =
              interactive &&
              ((sideToMove === "RED" ? isRed : !isRed) && legalTargetsMap.has(sq) || isCaptureTarget);

            const fillUrl = isObsidian
              ? isRed
                ? "url(#piece-wood-obsidian-red)"
                : "url(#piece-wood-obsidian-black)"
              : "url(#piece-wood-paper)";

            const strokeOuter = isSelected
              ? "#eab308"
              : isObsidian
                ? isRed
                  ? "#df5b4e"
                  : "#6fa692"
                : isRed
                  ? "#a1201b"
                  : "#25302d";

            const textColor = isObsidian
              ? isRed
                ? "#f87171"
                : "#9ce0c7"
              : isRed
                ? "#b41b16"
                : "#1b2421";

            return (
              <g
                key={`piece-${sq}`}
                transform={`translate(${x}, ${y})`}
                onClick={() => handleIntersectionClick(sq)}
                className={canClick ? "cursor-pointer" : "cursor-default"}
                filter="url(#piece-shadow)"
              >
                {isSelected && (
                  <circle
                    r={30}
                    fill="none"
                    stroke="#f5c451"
                    strokeWidth={2.8}
                    opacity={0.95}
                  />
                )}
                {isCaptureTarget && (
                  <circle
                    r={30}
                    fill="rgba(220, 38, 38, 0.16)"
                    stroke="#dc2626"
                    strokeWidth={2.6}
                    strokeDasharray="6 3"
                  />
                )}
                <circle r={26} fill={fillUrl} stroke={strokeOuter} strokeWidth={2.2} />
                <circle
                  r={21.5}
                  fill="none"
                  stroke={strokeOuter}
                  strokeWidth={1.1}
                  opacity={0.68}
                />
                <text
                  x={0}
                  y={9.5}
                  textAnchor="middle"
                  fill={textColor}
                  fontSize={27}
                  fontWeight={700}
                  style={{ pointerEvents: "none" }}
                >
                  {label}
                </text>
              </g>
            );
          })}

          {/* Legal move target dots on empty intersections + invisible hit areas */}
          {interactive &&
            Array.from({ length: 90 }, (_, sq) => {
              if (squares[sq] !== 0) return null;
              const isTarget = Boolean(selectedTargets && selectedTargets.has(sq));
              if (!isTarget) return null;
              const { x, y } = toViewCoords(sq);
              return (
                <g
                  key={`target-${sq}`}
                  transform={`translate(${x}, ${y})`}
                  onClick={() => handleIntersectionClick(sq)}
                  className="cursor-pointer"
                >
                  <circle r={24} fill="transparent" />
                  <circle
                    r={8}
                    fill={isObsidian ? "rgba(234, 179, 8, 0.85)" : "rgba(185, 28, 28, 0.78)"}
                    stroke="#fffaf0"
                    strokeWidth={1.8}
                  />
                </g>
              );
            })}
        </svg>

        {/* Dramatic Check / Checkmate Seal Banner */}
        <AnimatePresence>
          {statusBanner && (
            <motion.div
              initial={{ opacity: 0, scale: 0.72 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.9 }}
              transition={{ duration: 0.22 }}
              className="pointer-events-none absolute inset-0 flex items-center justify-center"
            >
              <div className="border-2 border-[#f2c86b] bg-[#9f1414]/92 px-7 py-2.5 text-3xl font-bold tracking-[0.35em] text-[#fff8e7] shadow-2xl">
                {statusBanner}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
};
