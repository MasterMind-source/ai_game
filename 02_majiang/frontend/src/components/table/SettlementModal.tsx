import React, { useEffect, useMemo, useState } from "react";
import { motion } from "framer-motion";
import {
  Activity,
  ChevronDown,
  ChevronUp,
  Crown,
  Film,
  Loader2,
  RotateCcw,
  Sparkles,
  Trophy,
  X,
} from "lucide-react";
import { api } from "../../services/api";
import { audioManager } from "../../services/audioManager";
import { useGameStore } from "../../stores/gameStore";
import type {
  LLMTelemetry,
  MeldData,
  RoundReview,
  RoundSettlement,
  SeatSpec,
} from "../../types/majiang";
import { BrandLogo, resolveTableBrands } from "../../utils/aiBranding";
import { MahjongTile } from "./MahjongTile";

interface SettlementModalProps {
  sessionId?: string | null;
  settlement: RoundSettlement;
  seats: SeatSpec[];
  hands?: Record<string, string[]>;
  melds?: Record<string, MeldData[]>;
  humanSeat?: number | null;
  replayFilename?: string | null;
  telemetry?: LLMTelemetry | null;
  cleanMode?: boolean;
  onClose: () => void;
  onBackToLobby: () => void;
  onOpenReplay: (filename: string) => void;
}

const WIN_KIND_ZH: Record<string, string> = {
  zimo: "自摸胡",
  dianpao: "点炮胡",
  rob_gang: "抢杠胡",
  gang_shang_hua: "杠上开花",
  gang_shang_pao: "杠上炮",
  qiang_gang_hu: "抢杠胡",
  tianhu: "天胡",
  dihu: "地胡",
  haidi_zimo: "海底捞月",
  haidi_pao: "海底炮",
};

const GANG_TYPE_ZH: Record<string, string> = {
  gang_ming: "刮风（直杠）",
  gang_bu: "刮风（补杠）",
  gang_an: "下雨（暗杠）",
};

/** Smooth animated integer counter for dramatic score reveal */
const AnimatedDelta: React.FC<{ value: number; className?: string }> = ({
  value,
  className = "",
}) => {
  const [shown, setShown] = useState(0);
  useEffect(() => {
    const start = performance.now();
    const duration = 680;
    let raf = 0;
    const tick = (now: number) => {
      const p = Math.min(1, (now - start) / duration);
      const eased = 1 - (1 - p) ** 3;
      setShown(Math.round(value * eased));
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value]);

  return (
    <span className={className}>
      {shown > 0 ? `+${shown}` : shown}
    </span>
  );
};

export const SettlementModal: React.FC<SettlementModalProps> = ({
  sessionId = null,
  settlement,
  seats,
  hands = {},
  melds = {},
  humanSeat = null,
  replayFilename,
  telemetry = null,
  cleanMode = false,
  onClose,
  onBackToLobby,
  onOpenReplay,
}) => {
  const { meta, setLlmHubOpen } = useGameStore();
  const brands = useMemo(() => resolveTableBrands(seats), [seats]);
  const seatLabelMap = useMemo(
    () =>
      Object.fromEntries(
        seats.map((s) => [s.seat, brands[s.seat]?.shortName ?? s.name])
      ),
    [seats, brands]
  );

  // Rank seats by round score_deltas descending so MVP is always showcased first
  const rankedSeats = useMemo(() => {
    return [...seats].sort((a, b) => {
      const da = settlement.score_deltas[String(a.seat)] ?? 0;
      const db = settlement.score_deltas[String(b.seat)] ?? 0;
      if (db !== da) return db - da;
      return a.seat - b.seat;
    });
  }, [seats, settlement.score_deltas]);

  const mvpSeat = rankedSeats[0];
  const mvpBrand = mvpSeat ? brands[mvpSeat.seat] : null;
  const mvpDelta = mvpSeat ? settlement.score_deltas[String(mvpSeat.seat)] ?? 0 : 0;

  const configuredProfiles = (meta?.llm_profiles ?? []).filter(
    (p) => !p.is_mock && p.api_key_configured
  );

  const [reviewProfileId, setReviewProfileId] = useState<string>(
    configuredProfiles[0]?.profile_id ?? ""
  );
  const [reviewLoading, setReviewLoading] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [review, setReview] = useState<RoundReview | null>(null);
  const [toolsExpanded, setToolsExpanded] = useState(false);

  useEffect(() => {
    if (!reviewProfileId && configuredProfiles.length > 0) {
      setReviewProfileId(configuredProfiles[0].profile_id);
    }
  }, [configuredProfiles, reviewProfileId]);

  useEffect(() => {
    if (settlement.is_draw) {
      audioManager.playSettlement("draw");
      return;
    }
    if (humanSeat !== null) {
      const delta = settlement.score_deltas[String(humanSeat)] ?? 0;
      const won = settlement.winners.includes(humanSeat);
      audioManager.playSettlement(won || delta > 0 ? "win" : "loss");
    } else {
      audioManager.playSettlement("win");
    }
  }, [
    settlement.round_id,
    settlement.seed,
    settlement.is_draw,
    settlement.winners,
    settlement.score_deltas,
    humanSeat,
  ]);

  const handleRequestReview = async () => {
    if (!sessionId) return;
    setReviewLoading(true);
    setReviewError(null);
    try {
      const res = await api.requestRoundReview(sessionId, {
        profile_id: reviewProfileId || null,
        focus_seat: humanSeat ?? 0,
      });
      setReview(res.review);
    } catch (err) {
      setReviewError(err instanceof Error ? err.message : "AI 复盘请求失败");
    } finally {
      setReviewLoading(false);
    }
  };

  const hasTelemetry =
    Boolean(telemetry) &&
    ((telemetry?.seats.length ?? 0) > 0 || (telemetry?.advisor.calls ?? 0) > 0);

  return (
    <div
      onClick={() => {
        if (!cleanMode) onClose();
      }}
      className={`fixed inset-0 z-50 flex items-center justify-center bg-[#18120c]/62 p-2 sm:p-4 backdrop-blur-[3px] ${
        !cleanMode ? "cursor-pointer" : ""
      }`}
    >
      <motion.div
        initial={{ scale: 0.92, y: 20, opacity: 0 }}
        animate={{ scale: 1, y: 0, opacity: 1 }}
        transition={{ type: "spring", stiffness: 320, damping: 24 }}
        onClick={(e) => e.stopPropagation()}
        className="gilt-panel relative max-h-[96vh] w-[96vw] max-w-[1720px] cursor-default overflow-y-auto rounded-[10px] shadow-[0_28px_72px_rgba(12,18,14,0.48)]"
        style={
          mvpBrand
            ? {
                borderColor: mvpBrand.accent,
                boxShadow: `0 0 48px ${mvpBrand.glowRgba}, 0 28px 72px rgba(12,18,14,0.48)`,
              }
            : undefined
        }
      >
        {/* Dynamic MVP Signature Hero Header */}
        <div
          className="relative overflow-hidden px-7 py-4 text-white"
          style={{
            background: mvpBrand
              ? `linear-gradient(125deg, ${mvpBrand.accentDark} 0%, ${mvpBrand.accent} 58%, #1f2937 100%)`
              : "linear-gradient(125deg, #7f1d1d 0%, #c82323 65%, #292524 100%)",
          }}
        >
          {/* Decorative Giant MVP Watermark Logo */}
          {mvpBrand && (
            <div className="pointer-events-none absolute -right-4 -top-6 opacity-18">
              <BrandLogo family={mvpBrand.family} size={172} color="#ffffff" />
            </div>
          )}

          <div className="relative z-10 flex items-center justify-between gap-4">
            <div className="flex items-center gap-4">
              <div
                className="flex h-16 w-16 shrink-0 items-center justify-center rounded-[10px] border-2 border-[#fde68a] shadow-lg"
                style={{ background: mvpBrand?.tileBack.bg ?? "#c82323" }}
              >
                {mvpBrand ? (
                  <BrandLogo family={mvpBrand.family} size={38} color="#ffffff" />
                ) : (
                  <Trophy className="h-7 w-7 text-[#fff6d6]" />
                )}
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-3">
                  <h3 className="text-3xl sm:text-4xl font-black tracking-[0.22em] text-white drop-shadow">
                    {settlement.is_draw ? "流 局 结 算" : "终 局 战 报"}
                  </h3>
                  {mvpBrand && mvpDelta > 0 && (
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-[#fde68a]/85 bg-black/30 px-3.5 py-1 text-sm sm:text-base font-black text-[#fef08a]">
                      <Crown className="h-4 w-4" />
                      本局 MVP · {mvpBrand.shortName} (+{mvpDelta})
                    </span>
                  )}
                </div>
                <p className="mt-1 text-sm font-semibold text-white/85">
                  {settlement.rule_id === "sichuan_blood" ? "四川血战到底" : settlement.rule_id} ·
                  Seed {settlement.seed} · 共 {settlement.total_turns} 巡
                  {mvpBrand ? ` · ${mvpBrand.winTagline}` : ""}
                  {settlement.cheated ? " · 本局启用辅助" : ""}
                </p>
              </div>
            </div>

            {!cleanMode && (
              <button
                type="button"
                onClick={onClose}
                className="rounded-full bg-black/20 p-2 text-white/85 hover:bg-black/35 hover:text-white cursor-pointer"
                title="关闭结算回到牌桌"
              >
                <X className="h-6 w-6" />
              </button>
            )}
          </div>
        </div>

        <div className="p-4 sm:p-5 space-y-3.5">
          {/* 4-Seat Ranked Scoreboard Cards with Per-AI Branding & Rolling Numbers */}
          <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-4">
            {rankedSeats.map((s, idx) => {
              const b = brands[s.seat];
              const delta = settlement.score_deltas[String(s.seat)] ?? 0;
              const finalSc = settlement.final_scores[String(s.seat)] ?? 100;
              const won = settlement.winners.includes(s.seat);
              const isMvp = idx === 0 && delta > 0;
              return (
                <motion.div
                  key={s.seat}
                  initial={{ y: 16, opacity: 0 }}
                  animate={{ y: 0, opacity: 1 }}
                  transition={{ delay: idx * 0.08, type: "spring", stiffness: 320, damping: 24 }}
                  className="relative overflow-hidden rounded-[8px] border-2 bg-white px-4 py-3 shadow-sm"
                  style={{
                    borderColor: isMvp ? b.accent : won ? `${b.accent}88` : "#e2d3b8",
                    background: isMvp
                      ? `linear-gradient(180deg, ${b.accentLight} 0%, #ffffff 78%)`
                      : "#ffffff",
                  }}
                >
                  <div
                    className="absolute inset-x-0 top-0 h-1.5"
                    style={{ background: b.tileBack.bg }}
                  />
                  <div className="mt-1 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <div
                        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[6px] shadow-xs"
                        style={{ background: b.tileBack.bg }}
                      >
                        <BrandLogo family={b.family} size={22} color="#ffffff" />
                      </div>
                      <span className="text-base sm:text-lg font-black leading-tight text-[#2a1f14]">
                        {b.shortName}
                      </span>
                    </div>
                    {isMvp ? (
                      <Crown className="h-5 w-5 shrink-0 text-[#d97706]" />
                    ) : won ? (
                      <span
                        className="shrink-0 rounded-[3px] px-2 py-0.5 text-xs font-black text-white"
                        style={{ background: b.accent }}
                      >
                        胡
                      </span>
                    ) : null}
                  </div>

                  <div className="mt-2.5 flex items-baseline justify-between">
                    <AnimatedDelta
                      value={delta}
                      className={`font-mono text-3xl sm:text-4xl font-black tracking-tight ${
                        delta > 0
                          ? "text-[#15803d]"
                          : delta < 0
                            ? "text-[#dc2626]"
                            : "text-[#6b563c]"
                      }`}
                    />
                    <span className="text-sm font-bold text-[#7c6448]">
                      总 <span className="font-mono text-lg font-black text-[#2a1f14]">{finalSc}</span>
                    </span>
                  </div>
                </motion.div>
              );
            })}
          </div>

          {/* Winning Hands & Detailed Fan Breakdown (Full-Width Broadcast Showcase) */}
          {settlement.win_records.length > 0 && (
            <div className="rounded-[8px] border border-[#dfcea9] bg-[#faf4e8] p-3.5 space-y-2.5">
              <div className="flex items-center justify-between border-b border-[#e2d3b8] pb-1.5">
                <span className="text-base font-black tracking-widest text-[#8a5713]">
                  胡牌成牌与番型明细
                </span>
                <span className="text-sm font-bold text-[#7c6448]">
                  共 {settlement.win_records.length} 家胡牌
                </span>
              </div>

              <div className="space-y-2.5">
                {settlement.win_records.map((w, idx) => {
                  const wb = brands[w.winner_seat];
                  const winnerName = seatLabelMap[w.winner_seat] ?? `Seat ${w.winner_seat}`;
                  const fromName =
                    w.from_seat !== null ? seatLabelMap[w.from_seat] ?? `S${w.from_seat}` : null;
                  const kindLabel = WIN_KIND_ZH[w.win_kind] ?? w.win_kind;
                  const rawHand = hands[String(w.winner_seat)] ?? [];
                  const seatMelds = melds[String(w.winner_seat)] ?? [];
                  const canShowFullHand = rawHand.length > 0 && rawHand[0] !== "BACK";

                  let displayHand = [...rawHand];
                  let extractedWinTile = w.win_tile;
                  if (canShowFullHand && w.win_tile) {
                    const lastIdx = displayHand.lastIndexOf(w.win_tile);
                    if (lastIdx >= 0) {
                      displayHand.splice(lastIdx, 1);
                    }
                  }

                  return (
                    <motion.div
                      key={idx}
                      initial={{ x: -12, opacity: 0 }}
                      animate={{ x: 0, opacity: 1 }}
                      transition={{ delay: 0.14 + idx * 0.1 }}
                      className="rounded-[8px] border-l-[6px] border border-[#e0d1b5] bg-white px-4 py-2.5 space-y-2 shadow-xs"
                      style={{ borderLeftColor: wb?.accent ?? "#c82323" }}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <div className="flex items-center gap-3">
                          <div
                            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-[8px] shadow-xs"
                            style={{ background: wb?.tileBack.bg ?? "#c82323" }}
                          >
                            {wb && <BrandLogo family={wb.family} size={26} color="#ffffff" />}
                          </div>
                          <div>
                            <div className="flex flex-wrap items-center gap-2.5">
                              <span className="text-xl font-black text-[#2a1f14]">
                                {winnerName}
                              </span>
                              <span
                                className="rounded-[4px] px-2.5 py-0.5 text-sm font-black text-white"
                                style={{ background: wb?.accent ?? "#c82323" }}
                              >
                                {kindLabel}
                              </span>
                              {fromName && (
                                <span className="text-sm font-extrabold text-[#b91c1c]">
                                  点炮方：{fromName}
                                </span>
                              )}
                              <span className="text-sm font-bold text-[#6e5a42]">
                                合计{" "}
                                <span className="font-mono text-base font-black text-[#b87b1e]">
                                  {w.total_fan} 番
                                </span>{" "}
                                ·{" "}
                                <span className="font-mono text-base font-black text-[#1b6e4e]">
                                  {w.multiplier} 倍
                                </span>
                              </span>
                            </div>
                          </div>
                        </div>

                        <div className="flex items-baseline gap-2">
                          <span className="font-mono text-3xl font-black text-[#15803d]">
                            +{w.points} 分
                          </span>
                          <span className="text-xs font-bold text-[#7c6448]">胡牌番分</span>
                        </div>
                      </div>

                      {/* Full Winning Hand + Fan Chips in a crisp wide row */}
                      <div className="flex flex-wrap items-center justify-between gap-3 rounded-[6px] bg-[#175e41]/10 px-3.5 py-2">
                        <div className="flex flex-wrap items-center gap-2">
                          {seatMelds.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5 mr-1">
                              {seatMelds.map((m, mi) => (
                                <div
                                  key={mi}
                                  className="flex items-center gap-[2px] rounded-[4px] border border-[#d6c29f] bg-white/85 p-0.5"
                                >
                                  {m.tiles.map((t, ti) => (
                                    <MahjongTile
                                      key={ti}
                                      code={t}
                                      size="xs"
                                      tileBack={wb?.tileBack}
                                    />
                                  ))}
                                </div>
                              ))}
                            </div>
                          )}
                          {canShowFullHand ? (
                            <div className="flex flex-wrap items-center gap-[3px]">
                              {displayHand.map((t, ti) => (
                                <MahjongTile
                                  key={ti}
                                  code={t}
                                  size="sm"
                                  tileBack={wb?.tileBack}
                                />
                              ))}
                              {extractedWinTile && (
                                <div className="ml-2.5">
                                  <MahjongTile
                                    code={extractedWinTile}
                                    size="sm"
                                    tileBack={wb?.tileBack}
                                    highlighted
                                    badge={{ text: "胡", tone: "rose" }}
                                  />
                                </div>
                              )}
                            </div>
                          ) : (
                            extractedWinTile && (
                              <MahjongTile
                                code={extractedWinTile}
                                size="sm"
                                tileBack={wb?.tileBack}
                                highlighted
                                badge={{ text: "胡", tone: "rose" }}
                              />
                            )
                          )}
                        </div>

                        {/* Fan Items placed cleanly on right side in widescreen */}
                        <div className="flex flex-wrap gap-1.5">
                          {w.items.map((it, itemIdx) => (
                            <span
                              key={itemIdx}
                              className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#dfcea9] bg-[#fef8eb] px-3 py-1 text-sm font-extrabold text-[#2a1f14]"
                            >
                              <span>{it.name}</span>
                              <span
                                className="rounded-[3px] px-1.5 py-[1px] font-mono text-xs font-black text-white"
                                style={{ background: wb?.accent ?? "#d97706" }}
                              >
                                {it.fan > 0 ? `+${it.fan}番` : "底番"}
                              </span>
                            </span>
                          ))}
                        </div>
                      </div>
                    </motion.div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Gang Settlement Records (fixed total_amount mapping!) */}
          {settlement.gang_records.length > 0 && (
            <div className="rounded-[8px] border border-[#dfcea9] bg-[#faf4e8] px-4 py-2.5">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="text-sm font-black tracking-wider text-[#8a5713]">
                  刮风下雨：
                </span>
                {settlement.gang_records.map((g, idx) => {
                  const gSeat = Number(g.seat ?? 0);
                  const gb = brands[gSeat];
                  const gType = String(g.gang_type ?? g.type ?? "");
                  const gPoints = Number(g.total_amount ?? g.total_points ?? g.points ?? 0);
                  const transferred = Boolean(g.transferred);
                  return (
                    <span
                      key={idx}
                      className="inline-flex items-center gap-1.5 rounded-[4px] border border-[#dfd0b3] bg-white px-3 py-1 text-sm font-bold text-[#2a1f14]"
                    >
                      {gb && (
                        <span
                          className="inline-flex h-5 w-5 items-center justify-center rounded-[3px]"
                          style={{ background: gb.tileBack.bg }}
                        >
                          <BrandLogo family={gb.family} size={13} color="#ffffff" />
                        </span>
                      )}
                      <span>
                        {seatLabelMap[gSeat] ?? `S${gSeat}`} · {GANG_TYPE_ZH[gType] ?? gType}
                      </span>
                      {gPoints > 0 && (
                        <span
                          className={`font-mono font-black ${
                            transferred ? "text-[#b91c1c] line-through" : "text-[#15803d]"
                          }`}
                        >
                          +{gPoints}分
                        </span>
                      )}
                      {transferred && (
                        <span className="rounded-[2px] bg-[#dc2626] px-1.5 text-xs font-black text-white">
                          已转
                        </span>
                      )}
                    </span>
                  );
                })}
              </div>
            </div>
          )}

          {/* Exhaustive Draw Info */}
          {settlement.exhaustive_draw_info && (
            <div className="rounded-[6px] border border-[#dc2626]/45 bg-[#fef2f2] px-4 py-3 text-sm font-bold text-[#991b1b]">
              流局查大叫 / 查花猪：
              {Array.isArray(settlement.exhaustive_draw_info.flower_pigs) &&
              settlement.exhaustive_draw_info.flower_pigs.length > 0
                ? `花猪座位 ${(settlement.exhaustive_draw_info.flower_pigs as number[])
                    .map((s) => seatLabelMap[s] ?? `S${s}`)
                    .join("、")}`
                : "无花猪"}
            </div>
          )}

          {/* Collapsible Utility Area (AI Review + Telemetry hidden by default for crisp screenshots) */}
          {!cleanMode && (
            <div className="border-t border-[#e5d8bf] pt-3">
              <div className="flex flex-wrap items-center justify-between gap-2.5">
                <button
                  type="button"
                  onClick={() => setToolsExpanded((v) => !v)}
                  className="inline-flex items-center gap-1.5 rounded-[3px] border border-[#d6c29f] bg-[#faf4e8] px-3 py-1.5 text-xs font-bold text-[#6b563c] hover:border-[#b8832a] cursor-pointer"
                >
                  <Sparkles className="h-3.5 w-3.5 text-[#b87b1e]" />
                  <span>AI 复盘与调用遥测</span>
                  {toolsExpanded ? (
                    <ChevronUp className="h-3.5 w-3.5" />
                  ) : (
                    <ChevronDown className="h-3.5 w-3.5" />
                  )}
                </button>

                <div className="flex flex-wrap justify-end gap-2">
                  {replayFilename && (
                    <button
                      type="button"
                      onClick={() => onOpenReplay(replayFilename)}
                      className="inline-flex items-center gap-1.5 rounded-[3px] border border-[#d4c09c] bg-white px-4 py-1.5 text-xs font-bold text-[#4a3928] hover:border-[#b8832a] cursor-pointer"
                    >
                      <Film className="h-3.5 w-3.5" />
                      录像回放
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={onBackToLobby}
                    className="seal-button inline-flex items-center gap-1.5 rounded-[3px] px-4 py-1.5 text-xs font-black tracking-widest text-white cursor-pointer"
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    返回大厅
                  </button>
                </div>
              </div>

              {toolsExpanded && (
                <div className="mt-3 space-y-3">
                  {hasTelemetry && telemetry && (
                    <div className="rounded-[4px] border border-[#dfcea9] bg-[#faf4e8] p-3 space-y-2">
                      <div className="flex items-center justify-between text-xs">
                        <span className="inline-flex items-center gap-1.5 font-black text-[#15803d]">
                          <Activity className="h-3.5 w-3.5" />
                          本局 AI 调用遥测统计
                        </span>
                        <span className="font-mono text-[11px] text-[#5c4934]">
                          调用 {telemetry.totals.llm_calls} 次 · 兜底 {telemetry.totals.fallbacks} ·
                          Tokens {telemetry.totals.total_tokens}
                        </span>
                      </div>
                      <div className="grid gap-2 sm:grid-cols-2 text-[11px]">
                        {telemetry.seats.map((st) => (
                          <div
                            key={st.seat}
                            className="flex items-center justify-between rounded-[3px] border border-[#dfd0b3] bg-white px-2.5 py-1.5"
                          >
                            <span className="font-bold text-[#2a1f14]">
                              S{st.seat} {st.name} ({st.model})
                            </span>
                            <span className="font-mono text-[#5c4934]">
                              {st.llm_calls}次 / {st.avg_latency_ms}ms
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {sessionId && (
                    <div className="rounded-[4px] border border-[#dfcea9] bg-[#faf4e8] p-3.5 space-y-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-black text-[#2a1f14]">AI 复盘本局</span>
                        <div className="flex items-center gap-2">
                          {configuredProfiles.length > 0 ? (
                            <>
                              <select
                                value={reviewProfileId}
                                onChange={(e) => setReviewProfileId(e.target.value)}
                                className="rounded-[3px] border border-[#d6c29f] bg-white px-2 py-1 text-xs text-[#2a1f14]"
                              >
                                {configuredProfiles.map((p) => (
                                  <option key={p.profile_id} value={p.profile_id}>
                                    {p.profile_id} ({p.model})
                                  </option>
                                ))}
                              </select>
                              <button
                                type="button"
                                disabled={reviewLoading}
                                onClick={handleRequestReview}
                                className="inline-flex items-center gap-1.5 rounded-[3px] border border-[#155d41] bg-[#1b6e4e] px-3 py-1 text-xs font-bold text-white hover:bg-[#14583e] disabled:opacity-50 cursor-pointer"
                              >
                                {reviewLoading ? (
                                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                ) : (
                                  <Sparkles className="h-3.5 w-3.5 text-[#fde047]" />
                                )}
                                {review ? "重新复盘" : "开始复盘"}
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setLlmHubOpen(true)}
                              className="rounded-[3px] border border-[#d99b38] bg-[#fef6e4] px-3 py-1 text-xs font-bold text-[#9a5b0c] hover:bg-[#fae7be] cursor-pointer"
                            >
                              未接入大模型 · 点击配置
                            </button>
                          )}
                        </div>
                      </div>
                      {reviewError && (
                        <div className="rounded-[3px] border border-[#dc2626]/50 bg-[#fef2f2] px-3 py-2 text-xs text-[#b91c1c]">
                          {reviewError}
                        </div>
                      )}
                      {review && (
                        <div className="space-y-2 rounded-[4px] border border-[#dfd0b3] bg-white p-3 text-xs leading-relaxed">
                          <div className="font-black text-[#8a5713]">{review.headline}</div>
                          <p className="text-[#2a1f14]">{review.overall_summary}</p>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      </motion.div>
    </div>
  );
};
