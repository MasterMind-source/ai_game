import React, { useEffect } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { BrandLogo, type AIBrandProfile, type WinEffectTheme } from "../../utils/aiBranding";
import type { FanItem } from "../../types/majiang";
import { MahjongTile } from "./MahjongTile";

export interface WinCutInEntry {
  winnerSeat: number;
  brand: AIBrandProfile;
  winTile: string;
  winKind: string;
  fromSeat: number | null;
  fromBrand?: AIBrandProfile | null;
  totalFan: number;
  multiplier: number;
  points: number;
  callTransferAmount?: number;
  items: FanItem[];
}

export interface WinCutInPayload {
  id: string;
  entries: WinCutInEntry[];
}

const WIN_KIND_TITLE: Record<string, string> = {
  zimo: "自 摸 胡",
  dianpao: "点 炮 胡",
  rob_gang: "抢 杠 胡",
  qiang_gang_hu: "抢 杠 胡",
  gang_shang_hua: "杠 上 开 花",
  gang_shang_pao: "杠 上 炮",
  tianhu: "天 胡",
  dihu: "地 胡",
  haidi_zimo: "海 底 捞 月",
  haidi_pao: "海 底 炮",
};

const ThemeBackdropFx: React.FC<{ theme: WinEffectTheme; accent: string; big: boolean }> = ({
  theme,
  accent,
  big,
}) => {
  switch (theme) {
    case "claude_sunburst":
      return (
        <div className="pointer-events-none absolute inset-0 overflow-hidden">
          <motion.div
            initial={{ rotate: -25, scale: 0.6, opacity: 0 }}
            animate={{ rotate: 45, scale: big ? 1.35 : 1.05, opacity: 0.34 }}
            transition={{ duration: 1.6, ease: "easeOut" }}
            className="absolute left-1/2 top-1/2 h-[540px] w-[540px] -translate-x-1/2 -translate-y-1/2"
            style={{
              background: `repeating-conic-gradient(from 0deg, ${accent} 0deg 10deg, transparent 10deg 30deg)`,
              maskImage: "radial-gradient(circle, black 15%, transparent 70%)",
              WebkitMaskImage: "radial-gradient(circle, black 15%, transparent 70%)",
            }}
          />
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <motion.span
              key={i}
              initial={{ scale: 0, x: 0, y: 0, opacity: 0.9 }}
              animate={{
                scale: [0, 1.2, 0],
                x: Math.cos((i * Math.PI) / 3) * (big ? 210 : 140),
                y: Math.sin((i * Math.PI) / 3) * (big ? 95 : 65),
                opacity: [0, 1, 0],
              }}
              transition={{ duration: 1.2, delay: i * 0.06 }}
              className="absolute left-1/2 top-1/2 h-3 w-3 rounded-full"
              style={{ background: "#fde68a", boxShadow: `0 0 14px ${accent}` }}
            />
          ))}
        </div>
      );

    case "claude_slash":
      return (
        <div className="pointer-events-none absolute inset-0 overflow-hidden">
          {[-1, 1].map((dir, i) => (
            <motion.div
              key={i}
              initial={{ x: dir * -520, opacity: 0 }}
              animate={{ x: dir * 520, opacity: [0, 0.95, 0] }}
              transition={{ duration: 0.85, delay: i * 0.12, ease: "easeInOut" }}
              className="absolute left-1/2 top-1/2 h-3 w-[480px] -translate-x-1/2 -translate-y-1/2 -rotate-12"
              style={{
                background: `linear-gradient(90deg, transparent, #fbcfe8, ${accent}, transparent)`,
                boxShadow: `0 0 24px ${accent}`,
              }}
            />
          ))}
        </div>
      );

    case "deepseek_pulse":
      return (
        <div className="pointer-events-none absolute inset-0 overflow-hidden">
          {[0, 1, 2].map((ring) => (
            <motion.div
              key={ring}
              initial={{ scale: 0.25, opacity: 0.85 }}
              animate={{ scale: big ? 2.4 : 1.7, opacity: 0 }}
              transition={{ duration: 1.35, delay: ring * 0.22, ease: "easeOut" }}
              className="absolute left-1/2 top-1/2 h-44 w-44 -translate-x-1/2 -translate-y-1/2 rounded-full border-[3px]"
              style={{ borderColor: accent, boxShadow: `0 0 22px ${accent}` }}
            />
          ))}
          <motion.div
            initial={{ x: "-110%" }}
            animate={{ x: "110%" }}
            transition={{ duration: 0.95, ease: "easeInOut" }}
            className="absolute inset-y-0 w-1/3"
            style={{
              background: `linear-gradient(90deg, transparent, rgba(96,165,250,0.45), transparent)`,
            }}
          />
        </div>
      );

    case "gemini_prism":
      return (
        <div className="pointer-events-none absolute inset-0 overflow-hidden">
          <motion.div
            initial={{ scale: 0.3, rotate: 0, opacity: 0 }}
            animate={{ scale: big ? 1.5 : 1.15, rotate: 90, opacity: [0, 0.85, 0.25] }}
            transition={{ duration: 1.4, ease: "easeOut" }}
            className="absolute left-1/2 top-1/2 h-72 w-72 -translate-x-1/2 -translate-y-1/2"
            style={{
              background:
                "conic-gradient(from 45deg, rgba(139,92,246,0.55), rgba(34,211,238,0.55), rgba(236,72,153,0.45), rgba(139,92,246,0.55))",
              clipPath:
                "polygon(50% 0%, 62% 38%, 100% 50%, 62% 62%, 50% 100%, 38% 62%, 0% 50%, 38% 38%)",
            }}
          />
        </div>
      );

    case "gemini_thunder":
      return (
        <div className="pointer-events-none absolute inset-0 overflow-hidden">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: [0, 0.5, 0.12, 0.42, 0.08] }}
            transition={{ duration: 0.85 }}
            className="absolute inset-0"
            style={{
              background:
                "radial-gradient(circle, rgba(168,85,247,0.45) 0%, rgba(17,24,39,0.2) 72%)",
            }}
          />
          <svg
            viewBox="0 0 600 220"
            className="absolute inset-0 h-full w-full"
            preserveAspectRatio="none"
          >
            <motion.path
              d="M40 15 L145 78 L112 96 L245 162 M560 20 L455 82 L488 102 L360 168"
              stroke="#e9d5ff"
              strokeWidth="4"
              fill="none"
              strokeLinecap="round"
              initial={{ pathLength: 0, opacity: 0 }}
              animate={{ pathLength: 1, opacity: [0, 1, 0.35, 1, 0] }}
              transition={{ duration: 1.05 }}
              style={{ filter: "drop-shadow(0 0 10px #a855f7)" }}
            />
          </svg>
        </div>
      );

    case "openai_matrix":
      return (
        <div className="pointer-events-none absolute inset-0 overflow-hidden">
          <motion.div
            initial={{ scale: 0.7, opacity: 0 }}
            animate={{ scale: 1.15, opacity: 0.32 }}
            transition={{ duration: 0.7 }}
            className="absolute inset-0"
            style={{
              backgroundImage: `radial-gradient(${accent} 1.5px, transparent 1.5px)`,
              backgroundSize: "18px 18px",
            }}
          />
          <motion.div
            initial={{ scale: 1.45, opacity: 0 }}
            animate={{ scale: 1, opacity: 0.9 }}
            transition={{ duration: 0.45, ease: "easeOut" }}
            className="absolute inset-3 rounded-[6px] border-2 border-dashed"
            style={{ borderColor: accent }}
          />
        </div>
      );

    case "minimax_wave":
      return (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center gap-2 overflow-hidden opacity-35">
          {Array.from({ length: 17 }).map((_, i) => (
            <motion.div
              key={i}
              initial={{ scaleY: 0.2 }}
              animate={{ scaleY: [0.25, 0.6 + ((i * 7) % 5) * 0.25, 0.3] }}
              transition={{
                duration: 0.75,
                delay: Math.abs(i - 8) * 0.04,
                repeat: 1,
              }}
              className="h-36 w-2 rounded-full"
              style={{ background: accent }}
            />
          ))}
        </div>
      );

    case "kimi_lunar":
      return (
        <div className="pointer-events-none absolute inset-0 overflow-hidden">
          <motion.div
            initial={{ scale: 0.5, rotate: -40, opacity: 0 }}
            animate={{ scale: 1.25, rotate: 10, opacity: 0.4 }}
            transition={{ duration: 1.1, ease: "easeOut" }}
            className="absolute left-1/2 top-1/2 h-60 w-60 -translate-x-1/2 -translate-y-1/2 rounded-full border-[10px] border-transparent"
            style={{ borderTopColor: accent, borderRightColor: "#bae6fd" }}
          />
        </div>
      );

    default:
      return (
        <div className="pointer-events-none absolute inset-0 overflow-hidden">
          <motion.div
            initial={{ scale: 0.4, opacity: 0 }}
            animate={{ scale: 1.35, opacity: 0.32 }}
            transition={{ duration: 1.0 }}
            className="absolute left-1/2 top-1/2 h-72 w-72 -translate-x-1/2 -translate-y-1/2 rounded-full"
            style={{
              background: `radial-gradient(circle, ${accent} 0%, transparent 70%)`,
            }}
          />
        </div>
      );
  }
};

interface WinEffectOverlayProps {
  payload: WinCutInPayload | null;
  cleanMode?: boolean;
  fastMode?: boolean;
  onDone: () => void;
}

export const WinEffectOverlay: React.FC<WinEffectOverlayProps> = ({
  payload,
  cleanMode = false,
  fastMode = false,
  onDone,
}) => {
  const isMulti = (payload?.entries.length ?? 0) >= 2;
  const primary = payload?.entries[0] ?? null;
  const maxFan = payload
    ? Math.max(...payload.entries.map((e) => e.totalFan))
    : 0;
  const isDramatic = Boolean(
    payload &&
      (isMulti ||
        maxFan >= 3 ||
        payload.entries.some(
          (e) =>
            e.winKind === "tianhu" ||
            e.winKind === "dihu" ||
            e.winKind === "rob_gang" ||
            e.winKind === "gang_shang_hua" ||
            (e.callTransferAmount ?? 0) > 0
        ))
  );

  useEffect(() => {
    if (!payload) return;
    const durationMs = fastMode
      ? isDramatic
        ? 1050
        : 750
      : isDramatic
        ? 1400
        : 1050;
    const timer = window.setTimeout(onDone, durationMs);
    return () => window.clearTimeout(timer);
  }, [payload, isDramatic, fastMode, onDone]);

  return (
    <AnimatePresence>
      {payload && primary && (
        <motion.div
          key={payload.id}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.16 }}
          onClick={onDone}
          title={cleanMode ? undefined : "点击屏幕任意处立即关闭"}
          className={`pointer-events-auto cursor-pointer absolute inset-0 z-40 flex items-center justify-center rounded-[2px] ${
            isDramatic ? "bg-[#091d14]/62 backdrop-blur-[2px]" : "bg-[#091d14]/30"
          }`}
        >
          <motion.div
            initial={{ scale: 0.72, y: 20, opacity: 0 }}
            animate={{ scale: 1, y: 0, opacity: 1 }}
            exit={{ scale: 1.06, opacity: 0 }}
            transition={{ type: "spring", stiffness: 360, damping: 24 }}
            className="relative mx-4 w-full max-w-[920px] overflow-hidden rounded-[8px] border-2 px-8 py-6 shadow-[0_24px_64px_rgba(0,0,0,0.52)]"
            style={{
              borderColor: primary.brand.accent,
              background: isDramatic
                ? `linear-gradient(135deg, rgba(18, 22, 29, 0.94) 0%, rgba(28, 32, 42, 0.92) 55%, rgba(18, 22, 29, 0.95) 100%)`
                : `linear-gradient(135deg, rgba(255, 253, 248, 0.97) 0%, ${primary.brand.accentLight} 100%)`,
              boxShadow: `0 0 42px ${primary.brand.glowRgba}, 0 22px 54px rgba(0,0,0,0.45)`,
            }}
          >
            {/* Signature Per-AI Animated Background Effect */}
            <ThemeBackdropFx
              theme={primary.brand.winEffect}
              accent={primary.brand.accent}
              big={isDramatic}
            />

            {/* Top Color Ribbon */}
            <div
              className="absolute inset-x-0 top-0 h-1.5"
              style={{
                background: isMulti
                  ? `linear-gradient(90deg, ${payload.entries.map((e) => e.brand.accent).join(", ")})`
                  : `linear-gradient(90deg, ${primary.brand.accentDark}, ${primary.brand.accent}, #fde047, ${primary.brand.accent})`,
              }}
            />

            <div className="relative z-10 flex flex-col items-center gap-3">
              {/* Top Win Kind Stamp */}
              <div className="flex flex-wrap items-center justify-center gap-2.5">
                <motion.span
                  initial={{ scale: 1.5, rotate: -6 }}
                  animate={{ scale: 1, rotate: 0 }}
                  transition={{ type: "spring", stiffness: 420, damping: 18 }}
                  className="rounded-[4px] border border-[#fde68a] px-4 py-1 text-2xl sm:text-3xl font-black tracking-[0.28em] text-white shadow-lg"
                  style={{
                    background: isMulti
                      ? "linear-gradient(135deg, #dc2626 0%, #991b1b 100%)"
                      : `linear-gradient(135deg, ${primary.brand.accent} 0%, ${primary.brand.accentDark} 100%)`,
                  }}
                >
                  {isMulti
                    ? "一 炮 多 响"
                    : WIN_KIND_TITLE[primary.winKind] ?? primary.winKind}
                </motion.span>
                {!isMulti && (
                  <span
                    className={`text-xs font-extrabold tracking-[0.2em] ${
                      isDramatic ? "text-[#fde68a]" : "text-[#7c6448]"
                    }`}
                  >
                    {primary.brand.winTagline}
                  </span>
                )}
              </div>

              {/* Winners Row (supports single or multi-hu side-by-side) */}
              <div
                className={`grid w-full gap-3 ${
                  payload.entries.length > 1 ? "grid-cols-2" : "grid-cols-1"
                }`}
              >
                {payload.entries.map((entry, idx) => (
                  <div
                    key={`${entry.winnerSeat}-${idx}`}
                    className={`flex flex-wrap items-center justify-between gap-3 rounded-[6px] border px-4 py-3 ${
                      isDramatic
                        ? "border-white/15 bg-white/8 text-white"
                        : "border-[#e3d3b6] bg-white/90 text-[#2a1f14]"
                    }`}
                  >
                    <div className="flex items-center gap-3">
                      <div
                        className="flex h-12 w-12 shrink-0 items-center justify-center rounded-[8px] border-2 shadow-md"
                        style={{
                          background: entry.brand.tileBack.bg,
                          borderColor: entry.brand.tileBack.border,
                        }}
                      >
                        <BrandLogo family={entry.brand.family} size={28} color="#ffffff" />
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-lg font-black tracking-wide">
                            {entry.brand.shortName}
                          </span>
                          <span
                            className="rounded-[2px] px-1.5 py-0.5 text-[10px] font-black tracking-wider"
                            style={{
                              background: entry.brand.badgeBg,
                              color: entry.brand.badgeText,
                            }}
                          >
                            {entry.brand.tierBadge}
                          </span>
                        </div>
                        <div
                          className={`mt-0.5 text-xs font-bold ${
                            isDramatic ? "text-slate-200" : "text-[#6e5a42]"
                          }`}
                        >
                          {entry.fromBrand
                            ? `点炮方：${entry.fromBrand.shortName}`
                            : "三家通吃自摸"}
                          {(entry.callTransferAmount ?? 0) > 0 && (
                            <span className="ml-2 rounded-[2px] bg-[#dc2626] px-1.5 py-0.5 text-[10px] font-black text-white">
                              呼叫转移 +{entry.callTransferAmount}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-3">
                      {entry.winTile && (
                        <MahjongTile
                          code={entry.winTile}
                          size="sm"
                          tileBack={entry.brand.tileBack}
                          highlighted
                        />
                      )}
                      <div className="text-right">
                        <div className="font-mono text-3xl font-black leading-none text-[#facc15] drop-shadow-[0_2px_6px_rgba(0,0,0,0.45)]">
                          +{entry.points}
                        </div>
                        <div
                          className={`mt-1 text-xs font-black ${
                            isDramatic ? "text-[#fde68a]" : "text-[#9a5b0c]"
                          }`}
                        >
                          {entry.totalFan} 番 · {entry.multiplier} 倍
                        </div>
                      </div>
                    </div>

                    {/* Fan Chips */}
                    {entry.items.length > 0 && (
                      <div className="flex w-full flex-wrap gap-1.5 pt-1">
                        {entry.items.map((it, ii) => (
                          <span
                            key={ii}
                            className={`inline-flex items-center gap-1 rounded-[3px] px-2 py-0.5 text-xs font-black ${
                              isDramatic
                                ? "bg-white/15 text-[#fef3c7] border border-white/20"
                                : "bg-[#fef7e4] text-[#2a1f14] border border-[#e3cca0]"
                            }`}
                          >
                            <span>{it.name}</span>
                            <span
                              className="rounded-[2px] px-1 font-mono text-[10px] text-white"
                              style={{ background: entry.brand.accent }}
                            >
                              {it.fan > 0 ? `+${it.fan}番` : "底"}
                            </span>
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
              {!cleanMode && (
                <div
                  className={`mt-1 text-[11px] font-bold tracking-widest ${
                    isDramatic ? "text-white/65" : "text-[#7c6448]/80"
                  }`}
                >
                  轻点屏幕任意处立即关闭
                </div>
              )}
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};
