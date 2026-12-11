import React from "react";
import { BrandLogo, type TileBackTheme } from "../../utils/aiBranding";

interface MahjongTileProps {
  code: string;
  size?: "xxs" | "xs" | "sm" | "md" | "lg" | "xl";
  orientation?: "upright" | "side";
  tileBack?: TileBackTheme | null;
  dimmed?: boolean;
  highlighted?: boolean;
  matchHighlight?: "none" | "public" | "peeked";
  dangerPulse?: boolean;
  selected?: boolean;
  isNewDraw?: boolean;
  peeked?: boolean;
  missingBadge?: boolean;
  badge?: { text: string; tone: "amber" | "rose" | "purple" | "emerald" | "cyan" } | null;
  onClick?: () => void;
  onMouseEnter?: () => void;
  onMouseLeave?: () => void;
}

const ZH_NUMS: Record<number, string> = {
  1: "一",
  2: "二",
  3: "三",
  4: "四",
  5: "五",
  6: "六",
  7: "七",
  8: "八",
  9: "九",
};

const HONOR_MAP: Record<string, { label: string; color: string }> = {
  EW: { label: "東", color: "#0f172a" },
  SW: { label: "南", color: "#0f172a" },
  WW: { label: "西", color: "#0f172a" },
  NW: { label: "北", color: "#0f172a" },
  RD: { label: "中", color: "#b91c1c" },
  GD: { label: "發", color: "#047857" },
  WD: { label: "白", color: "#1d4ed8" },
};

const SIZE_CLASSES: Record<"xxs" | "xs" | "sm" | "md" | "lg" | "xl", string> = {
  xxs: "w-[36px] h-[50px] rounded-[2px]",
  xs: "w-[44px] h-[60px] rounded-[3px]",
  sm: "w-[50px] h-[68px] rounded-[3px]",
  md: "w-[56px] h-[76px] rounded-[4px]",
  lg: "w-[66px] h-[88px] rounded-[4px]",
  xl: "w-[74px] h-[98px] rounded-[5px]",
};

const C_GREEN = "#046c4e";
const C_RED = "#b91c1c";
const C_BLUE = "#1e40af";

/** Bold Authentic Chinese Mahjong 饼 / 筒 (Circles) */
function renderDotsSvg(rank: number) {
  // 1B: Bold ornate large lotus/flower pancake (一筒 / 大饼)
  if (rank === 1) {
    const petalAngles = [0, 45, 90, 135, 180, 225, 270, 315];
    return (
      <svg viewBox="0 0 40 52" className="w-full h-full">
        <circle cx="20" cy="26" r="17.5" fill={C_GREEN} />
        <circle cx="20" cy="26" r="14.5" fill="#fffdf6" />
        <circle cx="20" cy="26" r="13" fill="none" stroke={C_GREEN} strokeWidth="2.2" />
        {petalAngles.map((deg) => {
          const rad = (deg * Math.PI) / 180;
          const px = 20 + Math.cos(rad) * 10.6;
          const py = 26 + Math.sin(rad) * 10.6;
          return <circle key={deg} cx={px} cy={py} r="2.45" fill={C_GREEN} />;
        })}
        <circle cx="20" cy="26" r="9.0" fill={C_RED} />
        <circle cx="20" cy="26" r="5.2" fill="#fffdf6" />
        <circle cx="20" cy="26" r="3.4" fill={C_RED} />
      </svg>
    );
  }

  const layouts: Record<number, { r: number; dots: Array<[number, number, string]> }> = {
    2: {
      r: 9.2,
      dots: [
        [20, 14, C_GREEN],
        [20, 38, C_BLUE],
      ],
    },
    3: {
      r: 7.1,
      dots: [
        [10.2, 11.2, C_BLUE],
        [20, 26, C_RED],
        [29.8, 40.8, C_GREEN],
      ],
    },
    4: {
      r: 7.6,
      dots: [
        [11.2, 14, C_BLUE],
        [28.8, 14, C_GREEN],
        [11.2, 38, C_GREEN],
        [28.8, 38, C_BLUE],
      ],
    },
    5: {
      r: 6.4,
      dots: [
        [10.2, 12, C_BLUE],
        [29.8, 12, C_GREEN],
        [20, 26, C_RED],
        [10.2, 40, C_GREEN],
        [29.8, 40, C_BLUE],
      ],
    },
    6: {
      r: 6.1,
      dots: [
        [11.8, 10.5, C_GREEN],
        [28.2, 10.5, C_GREEN],
        [11.8, 28, C_RED],
        [28.2, 28, C_RED],
        [11.8, 41.8, C_RED],
        [28.2, 41.8, C_RED],
      ],
    },
    7: {
      r: 5.5,
      dots: [
        [9.2, 9.2, C_GREEN],
        [20, 12.8, C_GREEN],
        [30.8, 16.4, C_GREEN],
        [12.2, 29.8, C_RED],
        [27.8, 29.8, C_RED],
        [12.2, 42.2, C_RED],
        [27.8, 42.2, C_RED],
      ],
    },
    8: {
      r: 5.4,
      dots: [
        [11.8, 9, C_BLUE],
        [28.2, 9, C_BLUE],
        [11.8, 20.3, C_BLUE],
        [28.2, 20.3, C_BLUE],
        [11.8, 31.7, C_BLUE],
        [28.2, 31.7, C_BLUE],
        [11.8, 43, C_BLUE],
        [28.2, 43, C_BLUE],
      ],
    },
    9: {
      r: 5.4,
      dots: [
        [9.2, 10.5, C_GREEN],
        [20, 10.5, C_GREEN],
        [30.8, 10.5, C_GREEN],
        [9.2, 26, C_RED],
        [20, 26, C_RED],
        [30.8, 26, C_RED],
        [9.2, 41.5, C_BLUE],
        [20, 41.5, C_BLUE],
        [30.8, 41.5, C_BLUE],
      ],
    },
  };

  const spec = layouts[rank] ?? layouts[2];
  const { r, dots } = spec;

  return (
    <svg viewBox="0 0 40 52" className="w-full h-full">
      {dots.map(([cx, cy, color], i) => (
        <g key={i}>
          <circle cx={cx} cy={cy} r={r} fill={color} />
          <circle cx={cx} cy={cy} r={r * 0.56} fill="#fffdf6" />
          <circle cx={cx} cy={cy} r={r * 0.4} fill={color} />
          <circle cx={cx} cy={cy} r={r * 0.14} fill="#fffdf6" />
        </g>
      ))}
    </svg>
  );
}

/** Chunky, high-contrast carved Chinese Mahjong bamboo stick segment */
const BambooStick: React.FC<{
  x: number;
  y: number;
  w?: number;
  h?: number;
  color: string;
  rotate?: number;
}> = ({ x, y, w = 6.6, h = 15, color, rotate = 0 }) => {
  const cx = x + w / 2;
  const cy = y + h / 2;
  return (
    <g transform={rotate ? `rotate(${rotate} ${cx} ${cy})` : undefined}>
      {/* Main thick carved stalk */}
      <rect
        x={x + 0.5}
        y={y + 0.8}
        width={w - 1.0}
        height={h - 1.6}
        rx={1.8}
        fill={color}
        stroke="rgba(15,23,42,0.22)"
        strokeWidth="0.45"
      />
      {/* Top & bottom flared bamboo nodes */}
      <rect x={x} y={y} width={w} height={3.3} rx={1.3} fill={color} />
      <rect x={x} y={y + h - 3.3} width={w} height={3.3} rx={1.3} fill={color} />
      {/* Bold center bamboo joint ring */}
      <rect x={x + 0.25} y={cy - 1.25} width={w - 0.5} height={2.5} rx={0.6} fill="#fffdf6" />
      {/* Crisp vertical ivory carving highlight */}
      <line
        x1={cx}
        y1={y + 2.6}
        x2={cx}
        y2={cy - 1.5}
        stroke="#fffdf6"
        strokeWidth="1.25"
        strokeLinecap="round"
        opacity="0.88"
      />
      <line
        x1={cx}
        y1={cy + 1.5}
        x2={cx}
        y2={y + h - 2.6}
        stroke="#fffdf6"
        strokeWidth="1.25"
        strokeLinecap="round"
        opacity="0.88"
      />
    </g>
  );
};

/** Bold Authentic Chinese Mahjong 条 / 索 (Bamboo: 1T = 幺鸡, 2T-9T = chunky bamboo formations) */
function renderBambooSvg(rank: number) {
  // 1T: Bold traditional Mahjong sparrow/peacock (幺鸡)
  if (rank === 1) {
    return (
      <svg viewBox="0 0 40 52" className="w-full h-full">
        {/* Bold red crest */}
        <path d="M15 10.5 C14 4.5, 20 3.5, 22.5 8 C25 4.5, 29.5 7, 26 11.5 Z" fill={C_RED} />
        {/* Head */}
        <circle cx="20.2" cy="14" r="5.2" fill={C_GREEN} />
        {/* Beak */}
        <polygon points="15,13.5 9.5,15.5 15.5,17.2" fill="#d97706" />
        {/* Eye */}
        <circle cx="18.5" cy="13.4" r="1.45" fill="#fffdf6" />
        <circle cx="18.2" cy="13.4" r="0.75" fill="#0f172a" />
        {/* Fuller emerald body */}
        <ellipse cx="21" cy="27.2" rx="9.6" ry="10.4" fill={C_GREEN} />
        {/* Bold cinnabar wing */}
        <path d="M15.2 21.5 C24.5 20.5, 30.2 27.5, 25.8 35 C18.8 34, 13.5 28.5, 15.2 21.5 Z" fill={C_RED} />
        <path d="M18.8 24.5 C23.5 24.5, 26.2 28, 24 31.8" stroke="#fffdf6" strokeWidth="1.8" fill="none" strokeLinecap="round" />
        {/* Bold fanned tail feathers */}
        <path d="M13.5 34.5 L6.5 46.5 L15 42 Z" fill={C_GREEN} />
        <path d="M20 36 L17.5 48.5 L23.5 46 Z" fill={C_RED} />
        <path d="M25.5 34.5 L33 46.5 L24.5 42 Z" fill={C_BLUE} />
        {/* Thick perch legs */}
        <line x1="17" y1="36.5" x2="15.2" y2="42.5" stroke="#b45309" strokeWidth="2.3" strokeLinecap="round" />
        <line x1="23.5" y1="36.5" x2="25.2" y2="42.5" stroke="#b45309" strokeWidth="2.3" strokeLinecap="round" />
      </svg>
    );
  }

  if (rank === 2) {
    return (
      <svg viewBox="0 0 40 52" className="w-full h-full">
        <BambooStick x={15.7} y={5} w={8.6} h={19.5} color={C_BLUE} />
        <BambooStick x={15.7} y={27.5} w={8.6} h={19.5} color={C_GREEN} />
      </svg>
    );
  }

  if (rank === 3) {
    return (
      <svg viewBox="0 0 40 52" className="w-full h-full">
        <BambooStick x={16.2} y={5} w={7.6} h={19} color={C_BLUE} />
        <BambooStick x={7.2} y={27.5} w={7.6} h={19} color={C_GREEN} />
        <BambooStick x={25.2} y={27.5} w={7.6} h={19} color={C_GREEN} />
      </svg>
    );
  }

  if (rank === 4) {
    return (
      <svg viewBox="0 0 40 52" className="w-full h-full">
        <BambooStick x={7.2} y={5} w={7.6} h={19} color={C_BLUE} />
        <BambooStick x={25.2} y={5} w={7.6} h={19} color={C_GREEN} />
        <BambooStick x={7.2} y={28} w={7.6} h={19} color={C_GREEN} />
        <BambooStick x={25.2} y={28} w={7.6} h={19} color={C_BLUE} />
      </svg>
    );
  }

  if (rank === 5) {
    return (
      <svg viewBox="0 0 40 52" className="w-full h-full">
        <BambooStick x={5} y={5.5} w={7.2} h={18} color={C_GREEN} />
        <BambooStick x={27.8} y={5.5} w={7.2} h={18} color={C_BLUE} />
        <BambooStick x={16.4} y={17} w={7.2} h={18} color={C_RED} />
        <BambooStick x={5} y={28.5} w={7.2} h={18} color={C_BLUE} />
        <BambooStick x={27.8} y={28.5} w={7.2} h={18} color={C_GREEN} />
      </svg>
    );
  }

  if (rank === 6) {
    return (
      <svg viewBox="0 0 40 52" className="w-full h-full">
        {[5.2, 16.6, 28].map((x) => (
          <BambooStick key={`t-${x}`} x={x} y={5} w={6.8} h={19} color={C_GREEN} />
        ))}
        {[5.2, 16.6, 28].map((x) => (
          <BambooStick key={`b-${x}`} x={x} y={28} w={6.8} h={19} color={C_BLUE} />
        ))}
      </svg>
    );
  }

  if (rank === 7) {
    return (
      <svg viewBox="0 0 40 52" className="w-full h-full">
        <BambooStick x={16.7} y={3.2} w={6.6} h={13.8} color={C_RED} />
        {[5.2, 16.7, 28.2].map((x) => (
          <BambooStick key={`m-${x}`} x={x} y={19} w={6.6} h={14.2} color={C_GREEN} />
        ))}
        {[5.2, 16.7, 28.2].map((x) => (
          <BambooStick key={`b-${x}`} x={x} y={35} w={6.6} h={14.2} color={C_BLUE} />
        ))}
      </svg>
    );
  }

  if (rank === 8) {
    // Bold classic Chinese Mahjong symmetric M / W pattern
    return (
      <svg viewBox="0 0 40 52" className="w-full h-full">
        <BambooStick x={4.4} y={4.5} w={6.2} h={18} color={C_GREEN} />
        <BambooStick x={13.2} y={5.5} w={6.0} h={16.5} color={C_GREEN} rotate={-28} />
        <BambooStick x={20.8} y={5.5} w={6.0} h={16.5} color={C_GREEN} rotate={28} />
        <BambooStick x={29.4} y={4.5} w={6.2} h={18} color={C_GREEN} />
        <BambooStick x={4.4} y={29.5} w={6.2} h={18} color={C_BLUE} />
        <BambooStick x={13.2} y={30} w={6.0} h={16.5} color={C_BLUE} rotate={28} />
        <BambooStick x={20.8} y={30} w={6.0} h={16.5} color={C_BLUE} rotate={-28} />
        <BambooStick x={29.4} y={29.5} w={6.2} h={18} color={C_BLUE} />
      </svg>
    );
  }

  // 9T: Bold 3x3 grid (left green, center crimson, right blue)
  return (
    <svg viewBox="0 0 40 52" className="w-full h-full">
      {[3.8, 19, 34.2].map((y) => (
        <React.Fragment key={y}>
          <BambooStick x={5.2} y={y} w={6.6} h={13.8} color={C_GREEN} />
          <BambooStick x={16.7} y={y} w={6.6} h={13.8} color={C_RED} />
          <BambooStick x={28.2} y={y} w={6.6} h={13.8} color={C_BLUE} />
        </React.Fragment>
      ))}
    </svg>
  );
}

/** Extra-bold traditional calligraphy 万 (Characters) */
function renderWanSvg(rank: number) {
  const num = ZH_NUMS[rank] ?? String(rank);
  return (
    <svg viewBox="0 0 40 52" className="w-full h-full">
      <text
        x="20"
        y="22.5"
        textAnchor="middle"
        fill="#0f172a"
        stroke="#0f172a"
        strokeWidth="1.25"
        paintOrder="stroke"
        fontSize="24"
        fontWeight="900"
      >
        {num}
      </text>
      <text
        x="20"
        y="47.5"
        textAnchor="middle"
        fill={C_RED}
        stroke={C_RED}
        strokeWidth="1.25"
        paintOrder="stroke"
        fontSize="26"
        fontWeight="900"
      >
        萬
      </text>
    </svg>
  );
}

/** Extra-bold traditional 字牌 (Winds & Dragons) */
function renderHonorSvg(code: string) {
  const info = HONOR_MAP[code] ?? { label: code, color: "#0f172a" };
  if (code === "WD") {
    return (
      <svg viewBox="0 0 40 52" className="w-full h-full">
        <rect
          x="5.5"
          y="6.5"
          width="29"
          height="39"
          rx="2.5"
          fill="none"
          stroke={C_BLUE}
          strokeWidth="4.0"
        />
        <rect
          x="10.5"
          y="11.5"
          width="19"
          height="29"
          rx="1.2"
          fill="none"
          stroke="#60a5fa"
          strokeWidth="1.8"
        />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 40 52" className="w-full h-full">
      <text
        x="20"
        y="37"
        textAnchor="middle"
        fill={info.color}
        stroke={info.color}
        strokeWidth="1.3"
        paintOrder="stroke"
        fontSize="32"
        fontWeight="900"
      >
        {info.label}
      </text>
    </svg>
  );
}

export const MahjongTile: React.FC<MahjongTileProps> = ({
  code,
  size = "md",
  orientation = "upright",
  tileBack = null,
  dimmed = false,
  highlighted = false,
  matchHighlight = "none",
  dangerPulse = false,
  selected = false,
  isNewDraw = false,
  peeked = false,
  missingBadge = false,
  badge = null,
  onClick,
  onMouseEnter,
  onMouseLeave,
}) => {
  // Enlarged side-standing concealed back for Left (West) and Right (East) players
  if (code === "BACK" && orientation === "side") {
    return (
      <div
        className="mahjong-tile-back h-[26px] w-[48px] rounded-[3px] border flex items-center justify-center select-none"
        style={
          tileBack
            ? {
                background: tileBack.bg,
                borderColor: tileBack.border,
                boxShadow: `0 2px 0 ${tileBack.edge}, 0 3px 6px rgba(10,30,22,0.35), inset 0 1px 0 rgba(255,255,255,0.38)`,
              }
            : { borderColor: "rgba(52, 211, 153, 0.45)" }
        }
      >
        <div
          className="h-[16px] w-[36px] rounded-[2px] border flex items-center justify-center bg-black/10"
          style={{
            borderColor: tileBack?.innerBorder ?? "rgba(167, 243, 208, 0.3)",
          }}
        >
          {tileBack && (
            <BrandLogo family={tileBack.family} size={13} color={tileBack.logoTint} />
          )}
        </div>
      </div>
    );
  }

  const sizeCls = SIZE_CLASSES[size];

  if (code === "BACK") {
    const logoSize =
      size === "xxs"
        ? 14
        : size === "xs"
          ? 17
          : size === "sm"
            ? 20
            : size === "md"
              ? 24
              : size === "lg"
                ? 28
                : 32;
    return (
      <div
        className={`mahjong-tile-back ${sizeCls} relative select-none border flex items-center justify-center`}
        style={
          tileBack
            ? {
                background: tileBack.bg,
                borderColor: tileBack.border,
                boxShadow: `0 3px 0 ${tileBack.edge}, 0 4px 8px rgba(10,30,22,0.34), inset 0 1px 0 rgba(255,255,255,0.4)`,
              }
            : { borderColor: "rgba(52, 211, 153, 0.45)" }
        }
      >
        <div
          className="w-[74%] h-[74%] rounded-[2px] border flex items-center justify-center bg-black/10"
          style={{
            borderColor: tileBack?.innerBorder ?? "rgba(167, 243, 208, 0.3)",
          }}
        >
          {tileBack && (
            <BrandLogo family={tileBack.family} size={logoSize} color={tileBack.logoTint} />
          )}
        </div>
      </div>
    );
  }

  let graphic: React.ReactNode = null;
  if (code.length === 2 && /[1-9]/.test(code[0])) {
    const rank = Number(code[0]);
    const suit = code[1];
    if (suit === "W") graphic = renderWanSvg(rank);
    else if (suit === "T") graphic = renderBambooSvg(rank);
    else if (suit === "B") graphic = renderDotsSvg(rank);
  } else {
    graphic = renderHonorSvg(code);
  }

  const badgeToneCls: Record<string, string> = {
    amber: "bg-[#e5b84b] text-[#1a1109]",
    rose: "bg-[#c81e1e] text-white",
    purple: "bg-[#a21caf] text-white",
    emerald: "bg-[#059669] text-white",
    cyan: "bg-[#0284c7] text-white",
  };

  const matchCls =
    matchHighlight === "peeked"
      ? "ring-[3px] ring-[#e879f9] border-[#d946ef] -translate-y-1.5 shadow-[0_0_18px_rgba(217,70,239,0.92)]"
      : matchHighlight === "public"
        ? "ring-[2.5px] ring-[#38bdf8] border-[#0284c7] shadow-[0_0_14px_rgba(56,189,248,0.85)]"
        : "";

  const dangerCls = dangerPulse
    ? "ring-[3px] ring-[#ef4444] border-[#dc2626] animate-pulse shadow-[0_0_20px_rgba(239,68,68,0.9)]"
    : "";

  return (
    <div
      role={onClick ? "button" : undefined}
      tabIndex={onClick ? 0 : undefined}
      onClick={onClick}
      onKeyDown={
        onClick
          ? (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onClick();
              }
            }
          : undefined
      }
      onMouseEnter={onMouseEnter}
      onMouseLeave={onMouseLeave}
      title={code}
      className={`group ${sizeCls} relative inline-flex shrink-0 select-none bg-transparent p-0 focus:outline-none ${
        onClick ? "cursor-pointer" : "cursor-default"
      } ${selected || matchHighlight === "peeked" ? "z-20" : onClick ? "hover:z-10" : ""}`}
    >
      {/* Inner visual face moves on hover/select while outer hitbox stays 100% stationary */}
      <span
        style={
          tileBack
            ? {
                borderTopWidth: size === "xxs" ? "3px" : "4px",
                borderTopColor: tileBack.edge,
                boxShadow: `0 3px 0 ${tileBack.edge}, 0 5px 9px rgba(18, 38, 28, 0.34), inset 0 1px 0 rgba(255, 255, 255, 0.94)`,
              }
            : undefined
        }
        className={`mahjong-tile-face pointer-events-none relative flex h-full w-full items-center justify-center rounded-[inherit] border p-[2px] transition-transform duration-150 will-change-transform ${
          peeked
            ? "border-[#d946ef]/85 ring-1 ring-[#d946ef]/50"
            : isNewDraw
              ? "border-[#10b981] ring-2 ring-[#34d399]/85 shadow-[0_0_16px_rgba(52,211,153,0.5)]"
              : "border-[#cbb68c]"
        } ${dimmed ? "opacity-45 grayscale-[45%]" : ""} ${
          selected
            ? "ring-2 ring-[#f5c451] -translate-y-3.5 shadow-[0_12px_20px_rgba(245,196,81,0.45)]"
            : onClick
              ? highlighted
                ? "ring-2 ring-[#f5c451] -translate-y-1 group-hover:-translate-y-2.5"
                : "group-hover:-translate-y-2.5"
              : highlighted
                ? "ring-2 ring-[#f5c451] -translate-y-1"
                : ""
        } ${matchCls} ${dangerCls}`}
      >
        {graphic}

        {isNewDraw && (
          <span className="pointer-events-none absolute -top-2.5 -left-1 rounded-[2px] border border-[#a7f3d0] bg-[#059669] px-1.5 py-[1px] text-[11px] font-black leading-none text-white shadow">
            新摸
          </span>
        )}

        {missingBadge && !badge && (
          <span className="pointer-events-none absolute -top-2 -right-1 rounded-[2px] bg-[#b91c1c] px-1.5 py-[1px] text-[11px] font-black leading-tight text-white shadow">
            缺
          </span>
        )}

        {badge && (
          <span
            className={`pointer-events-none absolute -top-2.5 -right-1 rounded-[2px] px-1.5 py-[1px] text-[11px] font-black leading-tight shadow ${
              badgeToneCls[badge.tone]
            }`}
          >
            {badge.text}
          </span>
        )}
      </span>
    </div>
  );
};
