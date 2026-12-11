import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Eye } from "lucide-react";
import { ChatAndLogPanel, SeatSpeechBubble } from "../components/chat/ChatAndLogPanel";
import { CheatToolkitPanel } from "../components/cheat/CheatToolkitPanel";
import { PaceControls } from "../components/controls/PaceControls";
import { CenterBoard } from "../components/table/CenterBoard";
import { DiceRollOverlay } from "../components/table/DiceRollOverlay";
import { HumanActionBar } from "../components/table/HumanActionBar";
import { MahjongTile } from "../components/table/MahjongTile";
import { SeatTenpaiBadge } from "../components/table/SeatTenpaiBadge";
import { SettlementModal } from "../components/table/SettlementModal";
import {
  WinEffectOverlay,
  type WinCutInEntry,
  type WinCutInPayload,
} from "../components/table/WinEffectOverlay";
import { audioManager } from "../services/audioManager";
import { useGameStore } from "../stores/gameStore";
import type { ChatMessage, DealInTarget, FanItem, MeldData, SeatSpec } from "../types/majiang";
import {
  BrandLogo,
  resolveTableBrands,
  type AIBrandProfile,
  type TileBackTheme,
} from "../utils/aiBranding";
import {
  computeTileVisibilityStats,
  countPeekedOpponentCopies,
  formatTileZh,
} from "../utils/tileStats";

const SUIT_SEAL: Record<string, { text: string; cls: string }> = {
  W: { text: "缺万", cls: "bg-[#c82323] text-white" },
  T: { text: "缺条", cls: "bg-[#157347] text-white" },
  B: { text: "缺筒", cls: "bg-[#1d4ed8] text-white" },
};

const PlayerPlaque: React.FC<{
  spec: SeatSpec;
  brand?: AIBrandProfile;
  windLabel: string;
  score: number;
  initialPoints?: number;
  isDealer: boolean;
  isCurrent: boolean;
  isWinner: boolean;
  isPeeked: boolean;
  dingQue?: string;
  compact?: boolean;
}> = ({
  spec,
  brand,
  windLabel,
  score,
  initialPoints = 100,
  isDealer,
  isCurrent,
  isWinner,
  isPeeked,
  dingQue,
  compact = false,
}) => {
  const dq = dingQue ? SUIT_SEAL[dingQue] : null;
  const delta = score - initialPoints;
  const displayName = brand?.shortName ?? spec.name;
  const accent = brand?.accent ?? "#d97706";
  const glow = brand?.glowRgba ?? "rgba(245,184,65,0.55)";

  return (
    <div
      className={`relative overflow-hidden flex ${
        compact ? "flex-col items-start gap-1.5 px-3 pt-2.5 pb-2" : "items-center gap-2.5 px-3.5 py-2"
      } rounded-[6px] border-2 text-sm shadow-md transition-all duration-200`}
      style={{
        borderColor: isCurrent ? accent : brand ? `${accent}88` : "rgba(216,193,150,0.85)",
        background: isCurrent
          ? brand?.accentLight ?? "#fff7de"
          : "rgba(255, 253, 248, 0.96)",
        boxShadow: isCurrent
          ? `0 0 20px ${glow}, 0 6px 16px rgba(8, 36, 24, 0.28)`
          : "0 4px 12px rgba(10, 44, 30, 0.24)",
      }}
    >
      {/* Top Signature Brand Strip */}
      {brand && (
        <div
          className="pointer-events-none absolute inset-x-0 top-0 h-[3.5px]"
          style={{ background: brand.tileBack.bg }}
        />
      )}

      <div className="flex items-center gap-2">
        {/* Official-Style Brand SVG Avatar */}
        <div
          className={`flex shrink-0 items-center justify-center rounded-[5px] border shadow-xs ${
            compact ? "h-8 w-8" : "h-9 w-9"
          }`}
          style={
            brand
              ? {
                  background: brand.tileBack.bg,
                  borderColor: brand.tileBack.border,
                }
              : { background: "#d97706", borderColor: "#fde68a" }
          }
        >
          {brand ? (
            <BrandLogo family={brand.family} size={compact ? 19 : 22} color="#ffffff" />
          ) : (
            <span className="text-xs font-black text-white">{windLabel}</span>
          )}
        </div>

        <div className="flex flex-col min-w-0">
          <div className="flex items-center gap-1.5">
            <span
              className="rounded-[2px] px-1.5 py-[1px] text-[10px] font-black"
              style={
                isCurrent
                  ? { background: accent, color: "#ffffff" }
                  : { background: "#f3e6cc", color: "#8a5713" }
              }
            >
              {windLabel}
            </span>
            <span className="max-w-[165px] truncate text-sm sm:text-[15px] font-black text-[#2a1f14]">
              {displayName}
            </span>
            {isDealer && (
              <span className="rounded-[2px] bg-[#c82323] px-1.5 py-[1px] text-[10px] font-black text-white">
                庄
              </span>
            )}
            {isCurrent && (
              <span
                className="h-2 w-2 shrink-0 rounded-full animate-ping"
                style={{ background: accent }}
              />
            )}
          </div>
          {brand && !compact && (
            <div className="mt-0.5 flex items-center gap-1.5">
              <span
                className="rounded-[2px] px-1.5 py-[0.5px] text-[9px] font-black tracking-wider"
                style={{ background: brand.badgeBg, color: brand.badgeText }}
              >
                {brand.tierBadge}
              </span>
              <span className="text-[10px] font-bold text-[#7c6448]">
                {isCurrent ? "思考 / 出牌中" : brand.winTagline.split("·")[0].trim()}
              </span>
            </div>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {dq && (
          <span className={`rounded-[2px] px-1.5 py-0.5 text-[11px] font-black ${dq.cls}`}>
            {dq.text}
          </span>
        )}
        {isPeeked && (
          <span className="inline-flex items-center gap-0.5 rounded-[2px] bg-[#9333ea] px-1.5 py-0.5 text-[11px] font-black text-white">
            <Eye className="h-3 w-3" />透
          </span>
        )}
        {isWinner && (
          <span
            className="rounded-[2px] px-1.5 py-0.5 text-[11px] font-black text-white shadow-xs"
            style={{ background: accent }}
          >
            已胡
          </span>
        )}
        <div className="flex items-baseline gap-1">
          <span className="font-mono text-base sm:text-lg font-black text-[#2a1f14]">{score}</span>
          {delta !== 0 && (
            <span
              className={`rounded-[2px] px-1 py-[0.5px] font-mono text-[11px] font-black ${
                delta > 0
                  ? "bg-[#dcfce7] text-[#15803d]"
                  : "bg-[#fee2e2] text-[#dc2626]"
              }`}
            >
              {delta > 0 ? `+${delta}` : delta}
            </span>
          )}
        </div>
      </div>
    </div>
  );
};

const MeldStrip: React.FC<{
  melds: MeldData[];
  tileBack?: TileBackTheme | null;
  vertical?: boolean;
  tileSize?: "xxs" | "xs" | "sm";
  hoveredTileCode?: string | null;
  onHoverTile?: (code: string | null) => void;
}> = ({
  melds,
  tileBack = null,
  vertical = false,
  tileSize = "xs",
  hoveredTileCode = null,
  onHoverTile,
}) => {
  if (!melds.length) return null;
  return (
    <div className={`flex ${vertical ? "flex-col" : "flex-row flex-wrap"} gap-1`}>
      {melds.map((m, idx) => (
        <div
          key={idx}
          className="flex items-center gap-[2px] rounded-[3px] border border-[#f2dca8]/55 bg-[#0e4a33]/35 p-0.5 shadow-sm"
        >
          {m.tiles.map((t, ti) => (
            <MahjongTile
              key={ti}
              code={t}
              size={tileSize}
              tileBack={tileBack}
              matchHighlight={hoveredTileCode && t !== "BACK" && t === hoveredTileCode ? "public" : "none"}
              onMouseEnter={onHoverTile && t !== "BACK" ? () => onHoverTile(t) : undefined}
              onMouseLeave={onHoverTile && t !== "BACK" ? () => onHoverTile(null) : undefined}
            />
          ))}
        </div>
      ))}
    </div>
  );
};

export const TablePage: React.FC = () => {
  const {
    snapshot,
    events,
    setTab,
    setSelectedReplayFile,
    submitHumanAction,
    sendCommand,
    cleanRecordMode,
    skipDiceOverlayNext,
    setSkipDiceOverlayNext,
    previewWinCutIn,
    triggerPreviewWinCutIn,
  } = useGameStore();
  const [modalDismissedFor, setModalDismissedFor] = useState<string | null>(null);
  const [swapSelectedIndices, setSwapSelectedIndices] = useState<number[]>([]);
  const [selectedDiscardIdx, setSelectedDiscardIdx] = useState<number | null>(null);
  const [dangerConfirmTile, setDangerConfirmTile] = useState<string | null>(null);
  const [hoveredTileCode, setHoveredTileCode] = useState<string | null>(null);
  const [rightDrawer, setRightDrawer] = useState<"none" | "cheat" | "chat">("none");
  const [diceOverlayVisible, setDiceOverlayVisible] = useState<boolean>(false);
  const [liveWinCutIn, setLiveWinCutIn] = useState<WinCutInPayload | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const [stageDims, setStageDims] = useState<{ w: number; h: number }>({
    w: 1600,
    h: 900,
  });
  const seenDiceSessionRef = useRef<string | null>(null);
  const lastSoundSeqRef = useRef<number>(0);
  const lastWinSeqRef = useRef<number>(0);
  const winBatchRef = useRef<WinCutInEntry[]>([]);
  const winBatchTimerRef = useRef<number | null>(null);
  const winAutoPausedRef = useRef<boolean>(false);
  const lastHumanDiscardAtRef = useRef<number>(0);
  const lastPromptKeyRef = useRef<string>("");

  const brands = useMemo(
    () => resolveTableBrands(snapshot?.seats ?? []),
    [snapshot?.seats]
  );

  // Observe ONLY the outer viewport stage (NEVER inner content height) -> 0 layout bounce / 0忽大忽小
  useEffect(() => {
    const stageEl = stageRef.current;
    if (!stageEl) return;

    const recalc = () => {
      const nextW = Math.max(320, Math.round(stageEl.clientWidth));
      const nextH = Math.max(240, Math.round(stageEl.clientHeight));
      setStageDims((prev) =>
        prev.w === nextW && prev.h === nextH ? prev : { w: nextW, h: nextH }
      );
    };

    recalc();
    const ro = new ResizeObserver(recalc);
    ro.observe(stageEl);
    window.addEventListener("resize", recalc);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", recalc);
    };
  }, [rightDrawer, cleanRecordMode, snapshot?.session_id, Boolean(snapshot?.state)]);

  // Clear selected discard tile & 3-click danger state when turn, pending actions, or deal-in toggle change
  useEffect(() => {
    setSelectedDiscardIdx(null);
    setDangerConfirmTile(null);
    setHoveredTileCode(null);
  }, [
    snapshot?.state?.turn_index,
    snapshot?.pending_human_action,
    snapshot?.cheat_permissions?.deal_in_warning,
  ]);

  // Trigger opening dice roll overlay once per newly created game session
  useEffect(() => {
    const sid = snapshot?.session_id ?? null;
    const dice = snapshot?.state?.dice;
    if (sid && dice && dice.length === 2 && seenDiceSessionRef.current !== sid) {
      seenDiceSessionRef.current = sid;
      lastSoundSeqRef.current = 0;
      lastWinSeqRef.current = 0;
      winAutoPausedRef.current = false;
      setLiveWinCutIn(null);
      if (skipDiceOverlayNext) {
        setSkipDiceOverlayNext(false);
        setDiceOverlayVisible(false);
      } else {
        setDiceOverlayVisible(true);
      }
    }
  }, [snapshot?.session_id, snapshot?.state?.dice, skipDiceOverlayNext, setSkipDiceOverlayNext]);

  // Trigger per-AI custom Win Cut-In animation on live "win" events (batching simultaneous multi-hu)
  useEffect(() => {
    if (!events.length || !snapshot?.seats?.length) return;
    const unseenWins = events.filter(
      (ev) => ev.seq > lastWinSeqRef.current && ev.event_type === "win"
    );
    if (!unseenWins.length) return;
    lastWinSeqRef.current = unseenWins[unseenWins.length - 1].seq;

    // Immediately pause simulation while win settlement animation plays so no other seat acts
    if (snapshot.status === "running" && !snapshot.pace.paused && !winAutoPausedRef.current) {
      winAutoPausedRef.current = true;
      sendCommand({ type: "pause" });
    }

    for (const ev of unseenWins) {
      const p = ev.payload ?? {};
      const wSeat = Number(p.winner_seat ?? ev.seat ?? 0);
      const fromSeat =
        p.from_seat !== null && p.from_seat !== undefined ? Number(p.from_seat) : null;
      const wBrand = brands[wSeat];
      if (!wBrand) continue;
      winBatchRef.current.push({
        winnerSeat: wSeat,
        brand: wBrand,
        winTile: String(p.win_tile ?? ""),
        winKind: String(p.win_kind ?? "dianpao"),
        fromSeat,
        fromBrand: fromSeat !== null ? brands[fromSeat] ?? null : null,
        totalFan: Number(p.total_fan ?? 0),
        multiplier: Number(p.multiplier ?? 1),
        points: Number(p.points ?? 0),
        callTransferAmount: Number(p.call_transfer_amount ?? 0),
        items: Array.isArray(p.items) ? (p.items as FanItem[]) : [],
      });
    }

    if (winBatchTimerRef.current !== null) {
      window.clearTimeout(winBatchTimerRef.current);
    }
    winBatchTimerRef.current = window.setTimeout(() => {
      const entries = winBatchRef.current;
      winBatchRef.current = [];
      winBatchTimerRef.current = null;
      if (entries.length > 0) {
        setLiveWinCutIn({
          id: `win-${Date.now()}-${entries.map((e) => e.winnerSeat).join("-")}`,
          entries,
        });
      }
    }, 60);
  }, [events, snapshot?.seats, snapshot?.status, snapshot?.pace.paused, brands, sendCommand]);

  useEffect(() => {
    return () => {
      if (winBatchTimerRef.current !== null) {
        window.clearTimeout(winBatchTimerRef.current);
      }
      if (winAutoPausedRef.current) {
        winAutoPausedRef.current = false;
        useGameStore.getState().sendCommand({ type: "resume" });
      }
    };
  }, []);

  // Play crisp Mahjong SFX for all incoming gameplay events without dropping rapid bursts
  useEffect(() => {
    if (!events.length) return;
    const unseen = events.filter((ev) => ev.seq > lastSoundSeqRef.current);
    if (!unseen.length) return;
    lastSoundSeqRef.current = unseen[unseen.length - 1].seq;

    // Limit burst playback to last 4 events so fast replay/reconnect never spams audio
    const batch = unseen.slice(-4);
    const timers: number[] = [];

    batch.forEach((ev, idx) => {
      const trigger = () => {
        const tile = typeof ev.payload?.tile === "string" ? ev.payload.tile : undefined;
        switch (ev.event_type) {
          case "discard": {
            const isOwnRecentEcho =
              ev.seat === snapshot?.human_seat &&
              Date.now() - lastHumanDiscardAtRef.current < 480;
            if (!isOwnRecentEcho) {
              audioManager.playTileDiscard(tile, ev.seat);
            }
            break;
          }
          case "draw":
            audioManager.playDraw();
            break;
          case "swap_three":
            audioManager.playSwapThree(ev.seat);
            break;
          case "ding_que":
            audioManager.playDingQue(ev.seat);
            break;
          case "peng":
            audioManager.playCall("peng", { seat: ev.seat });
            break;
          case "chi":
            audioManager.playCall("chi", { seat: ev.seat });
            break;
          case "gang_ming":
          case "gang_an":
          case "gang_bu":
            audioManager.playCall("gang", {
              gangKind: ev.event_type,
              seat: ev.seat,
            });
            break;
          case "win":
          case "rob_gang": {
            const wk =
              ev.event_type === "rob_gang" ? "rob_gang" : String(ev.payload?.win_kind ?? "");
            const isZimo =
              wk === "zimo" ||
              wk === "gang_shang_hua" ||
              wk === "haidi_zimo" ||
              wk === "tianhu" ||
              wk === "dihu";
            audioManager.playCall("hu", { isZimo, winKind: wk, seat: ev.seat });
            break;
          }
          default:
            break;
        }
      };

      if (idx === 0) {
        trigger();
      } else {
        timers.push(window.setTimeout(trigger, idx * 65));
      }
    });

    return () => {
      timers.forEach((id) => window.clearTimeout(id));
    };
  }, [events, snapshot?.human_seat]);

  // Subtle chime when an interactive Peng / Gang / Hu response window opens for the human player
  useEffect(() => {
    const pendingAct = snapshot?.pending_human_action;
    if (!pendingAct || !pendingAct.legal_actions?.length) {
      lastPromptKeyRef.current = "";
      return;
    }
    const callTypes = pendingAct.legal_actions
      .map((a) => a.action_type)
      .filter((t) =>
        t === "peng" || t === "chi" || t === "gang_ming" || t === "gang_an" || t === "gang_bu" || t === "hu"
      );
    if (!callTypes.length) return;
    const key = `${snapshot?.session_id}-${snapshot?.state?.turn_index}-${callTypes.join(",")}`;
    if (key !== lastPromptKeyRef.current) {
      lastPromptKeyRef.current = key;
      audioManager.playTurnPrompt();
    }
  }, [snapshot?.session_id, snapshot?.state?.turn_index, snapshot?.pending_human_action]);

  const handleCloseDiceOverlay = useCallback(() => {
    setDiceOverlayVisible(false);
  }, []);

  const latestChatBySeat = useMemo(() => {
    const map: Record<number, ChatMessage> = {};
    const list = snapshot?.state?.chat_history ?? [];
    const curTurn = snapshot?.state?.turn_index ?? 0;
    for (const c of list) {
      if (curTurn - c.turn <= 4) {
        map[c.seat] = c;
      }
    }
    return map;
  }, [snapshot?.state?.chat_history, snapshot?.state?.turn_index]);

  const lastDiscardSeat = useMemo(() => {
    for (let i = events.length - 1; i >= 0; i--) {
      const ev = events[i];
      if (ev.event_type === "discard") return ev.seat;
      if (ev.event_type === "peng" || ev.event_type === "chi" || ev.event_type === "gang_ming") {
        return null;
      }
    }
    return null;
  }, [events]);

  if (!snapshot || !snapshot.state) {
    return (
      <div className="hall-backdrop flex flex-1 flex-col items-center justify-center gap-4 text-[#6e5a42]">
        <p className="text-sm font-semibold tracking-wider">牌桌空席，请先前往主大厅入座开局。</p>
        <button
          type="button"
          onClick={() => setTab("lobby")}
          className="seal-button rounded-[3px] px-6 py-2 text-xs font-bold tracking-widest text-[#fffdf7] cursor-pointer"
        >
          返回主大厅
        </button>
      </div>
    );
  }

  const st = snapshot.state;
  const seatMap = Object.fromEntries(snapshot.seats.map((s) => [s.seat, s]));
  const showSettlement =
    Boolean(snapshot.settlement) && modalDismissedFor !== snapshot.session_id;

  const humanSeat = snapshot.human_seat;
  const bottomSeat = humanSeat ?? 0;
  const rightSeat = (bottomSeat + 1) % 4;
  const topSeat = (bottomSeat + 2) % 4;
  const leftSeat = (bottomSeat + 3) % 4;
  const seatOrder = { bottom: bottomSeat, right: rightSeat, top: topSeat, left: leftSeat };

  const pending = snapshot.pending_human_action;
  const legalActions = pending?.legal_actions ?? [];
  const isSwapPhase = legalActions.length > 0 && legalActions[0].action_type === "swap_three";
  const swapThreeMode = String(snapshot.rule_options?.swap_three_mode ?? "same_suit");
  const isPaused = snapshot.pace.paused;

  const discardIndexByTile: Record<string, number> = {};
  for (const act of legalActions) {
    if (act.action_type === "discard" && act.tiles[0]) {
      discardIndexByTile[act.tiles[0]] = act.index;
    }
  }

  const advisor = snapshot.advisor;
  const recommendedTile =
    advisor?.available && advisor.recommended_action_type === "discard"
      ? advisor.recommended_tiles[0]
      : null;

  // Standalone Deal-In Map from CheatVisionService (independent of AI Advisor!)
  const dealInWarningEnabled = Boolean(
    snapshot.cheat_permissions?.enabled && snapshot.cheat_permissions?.deal_in_warning
  );
  const dealInMap: Record<string, DealInTarget[]> = dealInWarningEnabled
    ? snapshot.cheat_overlay?.deal_in_map ?? {}
    : {};

  const toggleDrawer = (target: "cheat" | "chat") => {
    setRightDrawer((cur) => (cur === target ? "none" : target));
  };

  const handleHumanSubmit = (actionIndex: number, isDiscard = false) => {
    if (isPaused) return;
    const act = legalActions.find((a) => a.index === actionIndex);
    if (isDiscard || act?.action_type === "discard") {
      lastHumanDiscardAtRef.current = Date.now();
      audioManager.playTileDiscard(act?.tiles?.[0], humanSeat);
    } else if (act?.action_type === "pass") {
      audioManager.playPass();
    } else if (act?.action_type === "ding_que") {
      audioManager.playDingQue(humanSeat);
    } else if (act?.action_type === "swap_three") {
      audioManager.playSwapThree(humanSeat);
    } else {
      audioManager.playTileSelect();
    }
    setSwapSelectedIndices([]);
    setSelectedDiscardIdx(null);
    setDangerConfirmTile(null);
    submitHumanAction(actionIndex);
  };

  const handleToggleSwapTile = (hand: string[], tileIdx: number) => {
    if (isPaused) return;
    audioManager.playTileSelect();
    const tile = hand[tileIdx];
    const suit = tile.slice(-1);
    setSwapSelectedIndices((prev) => {
      if (prev.includes(tileIdx)) return prev.filter((i) => i !== tileIdx);
      if (swapThreeMode !== "any_suit" && prev.length > 0 && hand[prev[0]].slice(-1) !== suit) {
        return [tileIdx];
      }
      if (prev.length >= 3) return [...prev.slice(1), tileIdx];
      return [...prev, tileIdx];
    });
  };

  const handleConfirmSwap = (hand: string[]) => {
    if (swapSelectedIndices.length !== 3) return;
    const chosenSorted = swapSelectedIndices.map((i) => hand[i]).sort();
    const match = legalActions.find((act) => {
      if (act.action_type !== "swap_three") return false;
      const cand = [...act.tiles].sort();
      return cand.length === 3 && cand.every((t, idx) => t === chosenSorted[idx]);
    });
    if (match) handleHumanSubmit(match.index);
  };

  const getSeatHandInfo = (seatNum: number) => {
    const isHumanPanel = humanSeat === seatNum;
    const peekedHand =
      !isHumanPanel && snapshot.cheat_overlay?.enabled
        ? snapshot.cheat_overlay.opponent_hands[String(seatNum)]
        : undefined;
    const hand = peekedHand ?? st.hands[String(seatNum)] ?? [];
    const isPeeked = Boolean(peekedHand);
    const isConcealed = hand.length > 0 && hand[0] === "BACK";
    return { hand, isPeeked, isConcealed };
  };

  // Viewport-only responsive sizing tier (NEVER driven by inner table content height)
  const isCompactLayout = stageDims.w < 1260 || stageDims.h < 760;
  const isVeryCompact = stageDims.w < 1040 || stageDims.h < 680;
  const sideTileSize: "xs" | "sm" | "md" | "lg" = isVeryCompact
    ? "sm"
    : isCompactLayout
      ? "md"
      : "lg";
  const topTileSize: "xs" | "sm" | "md" | "lg" = isVeryCompact
    ? "sm"
    : isCompactLayout
      ? "md"
      : "lg";
  const bottomTileSize: "sm" | "md" | "lg" | "xl" = isVeryCompact
    ? "md"
    : isCompactLayout
      ? "lg"
      : "xl";

  const renderSideSeat = (seatNum: number, side: "west" | "east") => {
    const spec = seatMap[seatNum];
    const brand = brands[seatNum];
    const { hand, isPeeked, isConcealed } = getSeatHandInfo(seatNum);
    const melds = st.melds[String(seatNum)] ?? [];
    const dq = st.ding_que[String(seatNum)];
    const initialPts = Number(snapshot.rule_options?.initial_points ?? 100);

    return (
      <div
        className={`relative flex h-full w-full flex-col justify-center gap-2 px-1.5 ${
          side === "west" ? "items-start" : "items-end"
        }`}
      >
        {/* Floating Speech Bubble (absolute -> never shifts table height) */}
        <div
          className={`pointer-events-none absolute top-2 z-30 ${
            side === "west" ? "left-2" : "right-2"
          }`}
        >
          <SeatSpeechBubble message={latestChatBySeat[seatNum]} />
        </div>

        <PlayerPlaque
          spec={spec}
          brand={brand}
          windLabel={side === "west" ? "西" : "东"}
          score={st.scores[String(seatNum)] ?? initialPts}
          initialPoints={initialPts}
          isDealer={st.dealer_seat === seatNum}
          isCurrent={st.current_seat === seatNum && !st.finished}
          isWinner={st.winners.includes(seatNum)}
          isPeeked={isPeeked}
          dingQue={dq}
          compact
        />

        <SeatTenpaiBadge
          entry={snapshot.seat_tenpai?.[String(seatNum)]}
          compact
          hoveredTileCode={hoveredTileCode}
          onHoverTile={setHoveredTileCode}
        />

        {/* Side Hand: concealed uses custom AI tile back; revealed uses crisp grid with hover highlight */}
        {isConcealed ? (
          <div className="flex flex-col gap-[2px]">
            {hand.map((code, idx) => (
              <MahjongTile
                key={`${seatNum}-sh-${idx}`}
                code={code}
                orientation="side"
                tileBack={brand?.tileBack}
              />
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-3 gap-[2px]">
            {hand.map((code, idx) => {
              const isMissing = Boolean(dq && code.endsWith(dq));
              const isMatched = Boolean(hoveredTileCode && code === hoveredTileCode);
              return (
                <MahjongTile
                  key={`${seatNum}-sh-${idx}`}
                  code={code}
                  size={sideTileSize}
                  tileBack={brand?.tileBack}
                  peeked={isPeeked}
                  matchHighlight={isMatched ? (isPeeked ? "peeked" : "public") : "none"}
                  dimmed={isMissing}
                  missingBadge={isMissing}
                  onMouseEnter={() => setHoveredTileCode(code)}
                  onMouseLeave={() => setHoveredTileCode(null)}
                />
              );
            })}
          </div>
        )}

        <MeldStrip
          melds={melds}
          tileBack={brand?.tileBack}
          vertical
          tileSize="xxs"
          hoveredTileCode={hoveredTileCode}
          onHoverTile={setHoveredTileCode}
        />
      </div>
    );
  };

  // Rotated seats so local human always sits at Bottom regardless of seat 0..3
  const topInfo = getSeatHandInfo(topSeat);
  const topDq = st.ding_que[String(topSeat)];

  const bottomInfo = getSeatHandInfo(bottomSeat);
  const bottomDq = st.ding_que[String(bottomSeat)];
  const bottomIsHuman = humanSeat === bottomSeat;
  const bottomHasDrawnGap = bottomInfo.hand.length % 3 === 2;

  // Separate newly drawn tile to the far-right slot with special "新摸" highlight
  const bottomDisplayHand = (() => {
    const items = bottomInfo.hand.map((code, originalIdx) => ({
      code,
      originalIdx,
      isNewDraw: false,
    }));
    if (st.last_drawn_seat === bottomSeat && st.last_drawn_tile) {
      let foundIdx = -1;
      for (let i = items.length - 1; i >= 0; i--) {
        if (items[i].code === st.last_drawn_tile) {
          foundIdx = i;
          break;
        }
      }
      if (foundIdx >= 0) {
        const [drawnItem] = items.splice(foundIdx, 1);
        drawnItem.isNewDraw = true;
        items.push(drawnItem);
      }
    }
    return items;
  })();

  const selectedDiscardCode =
    bottomIsHuman &&
    !isSwapPhase &&
    selectedDiscardIdx !== null &&
    bottomDisplayHand[selectedDiscardIdx]
      ? bottomDisplayHand[selectedDiscardIdx].code
      : null;

  const selectedDangerTargets =
    selectedDiscardCode && dealInMap[selectedDiscardCode]?.length
      ? dealInMap[selectedDiscardCode]
      : null;
  const dangerConfirmArmed = Boolean(
    selectedDiscardCode && dangerConfirmTile === selectedDiscardCode && selectedDangerTargets
  );

  // Single unified 3-click safety guard for ALL discard entrypoints (hand tiles, ActionBar, CheatToolkitPanel)
  const handleGuardedAction = (actionIndex: number) => {
    if (isPaused) return;
    const act = legalActions.find((a) => a.index === actionIndex);
    if (!act) return;
    if (act.action_type === "discard" && act.tiles[0]) {
      const code = act.tiles[0];
      const isDanger = Boolean(dealInWarningEnabled && dealInMap[code]?.length);
      if (isDanger) {
        const idxInHand = bottomDisplayHand.findIndex((it) => it.code === code);
        if (selectedDiscardCode !== code) {
          // Click 1: select & warn
          audioManager.playTileSelect();
          if (idxInHand >= 0) setSelectedDiscardIdx(idxInHand);
          setDangerConfirmTile(null);
          return;
        }
        if (dangerConfirmTile !== code) {
          // Click 2: intercept & arm 3rd-click confirmation
          audioManager.playTurnPrompt();
          setDangerConfirmTile(code);
          return;
        }
        // Click 3: confirmed force-discard
      }
      handleHumanSubmit(actionIndex, true);
      return;
    }
    handleHumanSubmit(actionIndex, false);
  };

  const tenpaiHint = snapshot.tenpai_hint ?? null;
  const discardTenpaiMap = tenpaiHint?.discard_waits ?? {};
  const previewDiscardCode = selectedDiscardCode ?? hoveredTileCode;
  const previewWaits =
    previewDiscardCode && discardTenpaiMap[previewDiscardCode]
      ? discardTenpaiMap[previewDiscardCode]
      : null;
  const rawTenpaiWaits =
    previewWaits ?? (tenpaiHint?.is_tenpai ? tenpaiHint.waits : null);

  const hasAnyPeekedHand = Boolean(
    snapshot.cheat_overlay?.enabled &&
      Object.keys(snapshot.cheat_overlay.opponent_hands ?? {}).length > 0
  );
  const activeTenpaiWaits = rawTenpaiWaits
    ? rawTenpaiWaits.map((w) => {
        const peekedCopies = hasAnyPeekedHand
          ? countPeekedOpponentCopies(snapshot, w.tile, bottomSeat)
          : 0;
        return {
          ...w,
          remaining: Math.max(0, w.remaining - peekedCopies),
        };
      })
    : null;
  const activeTenpaiTotal = activeTenpaiWaits
    ? activeTenpaiWaits.reduce((sum, w) => sum + w.remaining, 0)
    : 0;

  const activeHoverStats = hoveredTileCode
    ? computeTileVisibilityStats(snapshot, hoveredTileCode, bottomSeat, brands)
    : null;
  const hoveredDangerTargets =
    hoveredTileCode && dealInMap[hoveredTileCode]?.length ? dealInMap[hoveredTileCode] : null;
  const activeDangerTargets = selectedDangerTargets ?? hoveredDangerTargets;
  const activeDangerCode = selectedDangerTargets
    ? selectedDiscardCode
    : hoveredDangerTargets
      ? hoveredTileCode
      : null;

  const peekOverlayTiles =
    snapshot.cheat_overlay?.next_draw_from_back &&
    (snapshot.cheat_overlay.back_wall_tiles?.length ?? 0) > 0
      ? snapshot.cheat_overlay.back_wall_tiles ?? []
      : snapshot.cheat_overlay?.next_wall_tiles ?? [];

  const initialPts = Number(snapshot.rule_options?.initial_points ?? 100);
  const topBrand = brands[topSeat];
  const bottomBrand = brands[bottomSeat];
  const activeWinCutIn = previewWinCutIn ?? liveWinCutIn;

  const sideColWidth = isVeryCompact ? "216px" : isCompactLayout ? "252px" : "304px";

  return (
    <div
      className={`hall-backdrop relative flex flex-col overflow-hidden ${
        cleanRecordMode ? "h-screen" : "h-[calc(100vh-3rem)]"
      }`}
    >
      {/* Compact Top Control Bar (hidden in Clean Recording Mode) */}
      {!cleanRecordMode && (
        <PaceControls
          rightDrawer={rightDrawer}
          onToggleDrawer={toggleDrawer}
          onShowSettlement={() => setModalDismissedFor(null)}
        />
      )}

      {/* Main Split Area: Full-Bleed Edge-to-Edge Table Stage + Optional Right Docked Drawer */}
      <div className="relative flex flex-1 min-h-0 overflow-hidden">
        <div
          ref={stageRef}
          className={`relative flex flex-1 min-w-0 h-full overflow-hidden ${
            cleanRecordMode ? "p-1" : "p-1.5"
          }`}
        >
          <div className="walnut-frame relative flex h-full w-full flex-1 rounded-[4px] p-2">
            <div
              className="mahjong-felt relative grid h-full w-full grid-rows-[auto_minmax(0,1fr)_auto] rounded-[2px] px-2.5 pt-2 pb-2 overflow-hidden"
              style={{
                gridTemplateColumns: `${sideColWidth} minmax(0, 1fr) ${sideColWidth}`,
              }}
            >
              {/* TOP: Opposite Seat */}
              <div className="relative col-span-3 row-start-1 flex flex-col items-center gap-1 pb-1">
                <div className="pointer-events-none absolute right-4 top-1 z-30">
                  <SeatSpeechBubble message={latestChatBySeat[topSeat]} />
                </div>
                <div className="flex flex-wrap items-center justify-center gap-2">
                  <PlayerPlaque
                    spec={seatMap[topSeat]}
                    brand={topBrand}
                    windLabel="北"
                    score={st.scores[String(topSeat)] ?? initialPts}
                    initialPoints={initialPts}
                    isDealer={st.dealer_seat === topSeat}
                    isCurrent={st.current_seat === topSeat && !st.finished}
                    isWinner={st.winners.includes(topSeat)}
                    isPeeked={topInfo.isPeeked}
                    dingQue={topDq}
                    compact={isCompactLayout}
                  />
                  <SeatTenpaiBadge
                    entry={snapshot.seat_tenpai?.[String(topSeat)]}
                    compact={isCompactLayout}
                    hoveredTileCode={hoveredTileCode}
                    onHoverTile={setHoveredTileCode}
                  />
                </div>
                <div className="flex flex-wrap items-center justify-center gap-2">
                  <MeldStrip
                    melds={st.melds[String(topSeat)] ?? []}
                    tileBack={topBrand?.tileBack}
                    tileSize="xxs"
                    hoveredTileCode={hoveredTileCode}
                    onHoverTile={setHoveredTileCode}
                  />
                  <div className="flex flex-nowrap justify-center gap-[2px]">
                    {topInfo.hand.map((code, idx) => {
                      const isMissing = Boolean(topDq && code !== "BACK" && code.endsWith(topDq));
                      const isMatched = Boolean(
                        hoveredTileCode && code !== "BACK" && code === hoveredTileCode
                      );
                      return (
                        <MahjongTile
                          key={`${topSeat}-h-${idx}`}
                          code={code}
                          size={topTileSize}
                          tileBack={topBrand?.tileBack}
                          peeked={topInfo.isPeeked}
                          matchHighlight={
                            isMatched ? (topInfo.isPeeked ? "peeked" : "public") : "none"
                          }
                          dimmed={isMissing}
                          missingBadge={isMissing}
                          onMouseEnter={code !== "BACK" ? () => setHoveredTileCode(code) : undefined}
                          onMouseLeave={code !== "BACK" ? () => setHoveredTileCode(null) : undefined}
                        />
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* LEFT: Previous Seat */}
              <div className="col-start-1 row-start-2 flex min-h-0 items-center justify-start overflow-hidden">
                {renderSideSeat(leftSeat, "west")}
              </div>

              {/* CENTER: 4-Side Tile Wall + Compass + Fixed-Slot 4 Discard Rivers */}
              <div className="col-start-2 row-start-2 flex min-h-0 min-w-0 items-center justify-center overflow-hidden">
                <CenterBoard
                  discards={st.discards}
                  wallRemaining={st.wall_remaining}
                  turnIndex={st.turn_index}
                  currentSeat={st.current_seat}
                  finished={st.finished}
                  winners={st.winners}
                  lastDiscardSeat={lastDiscardSeat}
                  seatOrder={seatOrder}
                  brands={brands}
                  peekNextTiles={peekOverlayTiles}
                  dice={st.dice}
                  hoveredTileCode={hoveredTileCode}
                  onHoverTile={setHoveredTileCode}
                  compact={isCompactLayout}
                />
              </div>

              {/* RIGHT: Next Seat */}
              <div className="col-start-3 row-start-2 flex min-h-0 items-center justify-end overflow-hidden">
                {renderSideSeat(rightSeat, "east")}
              </div>

              {/* BOTTOM: Main Perspective / Local Human — lifted upward for subtitle safe zone */}
              <div
                className={`relative col-span-3 row-start-3 flex flex-col items-center gap-1.5 pt-1 ${
                  isVeryCompact ? "pb-6" : isCompactLayout ? "pb-12" : "pb-[88px]"
                }`}
              >
                {/* Floating Info Stack (absolute -> NEVER shifts hand tiles or resizes table) */}
                <div className="pointer-events-none absolute bottom-full left-1/2 z-20 mb-1.5 flex -translate-x-1/2 flex-col items-center gap-1.5">
                  {/* Deal-In Danger Alert Banner (especially strong on Click 2 armed state) */}
                  {activeDangerTargets && activeDangerCode && (
                    <div
                      className={`flex items-center gap-2 whitespace-nowrap rounded-[4px] border-2 px-4 py-1.5 text-xs sm:text-sm font-black shadow-lg ${
                        dangerConfirmArmed
                          ? "border-[#fecaca] bg-[#b91c1c] text-white animate-pulse"
                          : "border-[#fca5a5] bg-[#fef2f2]/98 text-[#991b1b]"
                      }`}
                    >
                      <AlertTriangle className="h-4 w-4 shrink-0" />
                      <span>
                        {dangerConfirmArmed
                          ? `二次提醒：打出「${formatTileZh(activeDangerCode)}」将直接点炮给 ${activeDangerTargets
                              .map((t) => `${t.relation}(${t.name})`)
                              .join("、")}${activeDangerTargets.length > 1 ? "（一炮多响！）" : ""}！再点第 3 下强制打出`
                          : `点炮预警：打出「${formatTileZh(activeDangerCode)}」会点炮给 ${activeDangerTargets
                              .map((t) => `${t.relation}(${t.name})`)
                              .join("、")}${activeDangerTargets.length > 1 ? "（一炮多响）" : ""}`}
                      </span>
                    </div>
                  )}

                  {/* Hover Tile Remaining Count Bar (with Cheat Peek Breakdown!) */}
                  {activeHoverStats && (
                    <div className="gilt-panel flex flex-wrap items-center justify-center gap-2 whitespace-nowrap rounded-[4px] border-[#0284c7]/55 bg-[#fffdf7]/98 px-3.5 py-1.5 text-xs shadow-lg">
                      <span className="font-black text-[#2a1f14]">{activeHoverStats.tileZh}</span>
                      <span
                        className={`rounded-[2px] px-2 py-0.5 font-mono text-xs font-black text-white ${
                          activeHoverStats.effectiveRemaining === 0
                            ? "bg-[#dc2626]"
                            : activeHoverStats.effectiveRemaining === 1
                              ? "bg-[#d97706]"
                              : "bg-[#15803d]"
                        }`}
                      >
                        {activeHoverStats.allOpponentsPeeked
                          ? `牌山剩 ${activeHoverStats.effectiveRemaining} 张`
                          : activeHoverStats.hasAnyPeekedOpponent
                            ? `未见还剩 ${activeHoverStats.effectiveRemaining} 张（含透视）`
                            : `外面还剩 ${activeHoverStats.fairRemaining} 张`}
                        {activeHoverStats.effectiveRemaining === 0 ? " · 已绝张" : ""}
                      </span>
                      <span className="text-[11px] font-bold text-[#6e5a42]">
                        自己 {activeHoverStats.ownHandCount} · 牌河 {activeHoverStats.riverCount} · 副露{" "}
                        {activeHoverStats.meldCount}
                      </span>
                      {activeHoverStats.peekedSeats.length > 0 && (
                        <span className="inline-flex items-center gap-1 rounded-[2px] border border-[#d8b4fe] bg-[#f3e8ff] px-2 py-0.5 text-[11px] font-black text-[#7e22ce]">
                          <Eye className="h-3 w-3" />
                          透视对手手里：
                          {activeHoverStats.peekedSeats
                            .map((ps) => `${ps.relation}(${ps.name})×${ps.count}`)
                            .join("、")}
                        </span>
                      )}
                    </div>
                  )}

                  {/* Tenpai Wait Banner */}
                  {activeTenpaiWaits && activeTenpaiWaits.length > 0 && (
                    <div className="gilt-panel flex items-center justify-center gap-2.5 whitespace-nowrap rounded-[4px] border-[#16a34a]/60 bg-[#fffdf7]/98 px-3.5 py-1.5 text-xs shadow-lg">
                      <span className="inline-flex items-center gap-1.5 font-black tracking-wider text-[#146443]">
                        {previewWaits && previewDiscardCode ? <>打此牌可听 · 胡</> : <>已听牌 · 可胡</>}
                        <span className="rounded-[2px] bg-[#15803d] px-1.5 py-0.5 font-mono text-[11px] font-black text-white">
                          共剩 {activeTenpaiTotal} 张{hasAnyPeekedHand ? " · 含透视" : ""}
                        </span>
                      </span>
                      <div className="flex items-center gap-1.5">
                        {activeTenpaiWaits.map((w) => (
                          <div
                            key={w.tile}
                            className="flex items-center gap-1 rounded-[3px] border border-[#c7decb] bg-[#f2fbf5] px-1.5 py-0.5"
                          >
                            <MahjongTile code={w.tile} size="xxs" />
                            <div className="flex flex-col leading-tight">
                              <span className="text-[11px] font-black text-[#2a1f14]">{w.tile_zh}</span>
                              <span
                                className={`font-mono text-[10px] font-black ${
                                  w.remaining > 0 ? "text-[#15803d]" : "text-[#dc2626]"
                                }`}
                              >
                                剩 {w.remaining} 张
                              </span>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>

                {/* Fixed-height Action Bar slot only needed when human is seated */}
                {humanSeat !== null && (
                  <div className="flex h-[48px] items-center justify-center">
                    {pending && (
                      <HumanActionBar
                        legalActions={legalActions}
                        hand={st.hands[String(humanSeat)] ?? []}
                        advisor={advisor}
                        swapSelectedIndices={swapSelectedIndices}
                        swapThreeMode={swapThreeMode}
                        selectedDiscardCode={selectedDiscardCode}
                        selectedDangerTargets={selectedDangerTargets}
                        dangerConfirmArmed={dangerConfirmArmed}
                        paused={isPaused}
                        onSubmitAction={handleGuardedAction}
                        onConfirmDiscardSelected={() => {
                          if (selectedDiscardCode && selectedDiscardCode in discardIndexByTile) {
                            handleGuardedAction(discardIndexByTile[selectedDiscardCode]);
                          }
                        }}
                        onCancelDiscardSelected={() => {
                          setSelectedDiscardIdx(null);
                          setDangerConfirmTile(null);
                        }}
                        onConfirmSwap={() => handleConfirmSwap(st.hands[String(humanSeat)] ?? [])}
                        onClearSwap={() => setSwapSelectedIndices([])}
                      />
                    )}
                  </div>
                )}

                <div
                  className="relative flex max-w-full flex-nowrap items-end justify-center gap-2.5 rounded-[5px] border bg-[#0f4c34]/26 px-3 py-2 shadow-[0_8px_22px_rgba(8,40,27,0.22)]"
                  style={{
                    borderColor: bottomBrand ? `${bottomBrand.accent}88` : "rgba(245,223,166,0.4)",
                  }}
                >
                  <div className="pointer-events-none absolute -top-11 left-3 z-30">
                    <SeatSpeechBubble message={latestChatBySeat[bottomSeat]} />
                  </div>
                  {snapshot.seat_tenpai?.[String(bottomSeat)]?.is_tenpai && (
                    <div className="absolute -top-12 right-2 z-30">
                      <SeatTenpaiBadge
                        entry={snapshot.seat_tenpai?.[String(bottomSeat)]}
                        compact={isCompactLayout}
                        hoveredTileCode={hoveredTileCode}
                        onHoverTile={setHoveredTileCode}
                      />
                    </div>
                  )}
                  <div className="flex shrink-0 flex-col items-start gap-1">
                    <PlayerPlaque
                      spec={seatMap[bottomSeat]}
                      brand={bottomBrand}
                      windLabel="南"
                      score={st.scores[String(bottomSeat)] ?? initialPts}
                      initialPoints={initialPts}
                      isDealer={st.dealer_seat === bottomSeat}
                      isCurrent={st.current_seat === bottomSeat && !st.finished}
                      isWinner={st.winners.includes(bottomSeat)}
                      isPeeked={bottomInfo.isPeeked}
                      dingQue={bottomDq}
                      compact={isCompactLayout}
                    />
                  </div>

                  {/* Bottom Hand Tiles: safe tiles = 2 clicks; deal-in danger tiles = 3 clicks */}
                  <div className="flex flex-nowrap items-end justify-center gap-[2px] sm:gap-[3px]">
                    {bottomDisplayHand.map((item, displayIdx) => {
                      const { code, originalIdx, isNewDraw } = item;
                      const isMissing = Boolean(bottomDq && code !== "BACK" && code.endsWith(bottomDq));
                      const canDiscardThis = bottomIsHuman && !isPaused && code in discardIndexByTile;
                      const isSelectedForSwap =
                        bottomIsHuman && isSwapPhase && swapSelectedIndices.includes(originalIdx);
                      const isSelectedForDiscard =
                        bottomIsHuman && !isSwapPhase && selectedDiscardIdx === displayIdx;
                      const canTenpaiOnDiscard =
                        bottomIsHuman && canDiscardThis && Boolean(discardTenpaiMap[code]);
                      const isDealInDanger = Boolean(
                        bottomIsHuman && dealInWarningEnabled && canDiscardThis && dealInMap[code]?.length
                      );
                      const isThisArmedDanger = Boolean(
                        isSelectedForDiscard && isDealInDanger && dangerConfirmTile === code
                      );

                      let tileClick: (() => void) | undefined;
                      if (bottomIsHuman && !isPaused && isSwapPhase) {
                        tileClick = () => handleToggleSwapTile(bottomInfo.hand, originalIdx);
                      } else if (canDiscardThis) {
                        tileClick = () => {
                          if (selectedDiscardIdx === displayIdx) {
                            handleGuardedAction(discardIndexByTile[code]);
                          } else {
                            audioManager.playTileSelect();
                            setSelectedDiscardIdx(displayIdx);
                            setDangerConfirmTile(null);
                          }
                        };
                      }

                      let badge: {
                        text: string;
                        tone: "amber" | "rose" | "purple" | "emerald" | "cyan";
                      } | null = null;
                      if (isDealInDanger) {
                        badge = { text: isThisArmedDanger ? "确认!" : "炮!", tone: "rose" };
                      } else if (canTenpaiOnDiscard) {
                        badge = { text: "听", tone: "cyan" };
                      } else if (
                        bottomIsHuman &&
                        advisor?.available &&
                        recommendedTile === code &&
                        canDiscardThis
                      ) {
                        badge = { text: "荐", tone: "amber" };
                      }

                      const dimmed =
                        (isMissing && !canDiscardThis) ||
                        (bottomIsHuman && Object.keys(discardIndexByTile).length > 0 && !canDiscardThis);

                      const addDrawGap =
                        (isNewDraw || bottomHasDrawnGap) &&
                        displayIdx === bottomDisplayHand.length - 1;

                      const isMatchedOwn = Boolean(
                        hoveredTileCode && code !== "BACK" && code === hoveredTileCode
                      );

                      return (
                        <div
                          key={`${bottomSeat}-h-${originalIdx}-${isNewDraw ? "new" : "std"}`}
                          className={addDrawGap ? "ml-2.5 sm:ml-3.5" : ""}
                        >
                          <MahjongTile
                            code={code}
                            size={bottomTileSize}
                            tileBack={bottomBrand?.tileBack}
                            dimmed={dimmed}
                            isNewDraw={isNewDraw}
                            selected={isSelectedForSwap || isSelectedForDiscard}
                            dangerPulse={isThisArmedDanger}
                            matchHighlight={isMatchedOwn ? "public" : "none"}
                            highlighted={
                              !isSelectedForDiscard &&
                              bottomIsHuman &&
                              recommendedTile === code &&
                              canDiscardThis
                            }
                            missingBadge={isMissing}
                            badge={badge}
                            onClick={tileClick}
                            onMouseEnter={
                              code !== "BACK" ? () => setHoveredTileCode(code) : undefined
                            }
                            onMouseLeave={
                              code !== "BACK" ? () => setHoveredTileCode(null) : undefined
                            }
                          />
                        </div>
                      );
                    })}
                  </div>

                  <MeldStrip
                    melds={st.melds[String(bottomSeat)] ?? []}
                    tileBack={bottomBrand?.tileBack}
                    tileSize="xxs"
                    hoveredTileCode={hoveredTileCode}
                    onHoverTile={setHoveredTileCode}
                  />
                </div>
              </div>

              {/* Per-AI Signature Win Cut-In Animation Overlay (click anywhere to dismiss) */}
              <WinEffectOverlay
                payload={activeWinCutIn}
                cleanMode={cleanRecordMode}
                fastMode={snapshot.pace.delay_seconds <= 0.2}
                onDone={() => {
                  if (previewWinCutIn) {
                    triggerPreviewWinCutIn(null);
                  } else {
                    setLiveWinCutIn(null);
                    if (winAutoPausedRef.current) {
                      winAutoPausedRef.current = false;
                      if (snapshot.status === "running") {
                        sendCommand({ type: "resume" });
                      }
                    }
                  }
                }}
              />

              {/* Opening Dice Roll Animation Overlay */}
              {st.dice && st.dice.length === 2 && (
                <DiceRollOverlay
                  visible={diceOverlayVisible}
                  dice={[st.dice[0], st.dice[1]]}
                  dealerName={
                    brands[st.dealer_seat]?.shortName ??
                    seatMap[st.dealer_seat]?.name ??
                    `S${st.dealer_seat}`
                  }
                  openSeatLabel={
                    st.open_seat === bottomSeat
                      ? "本家"
                      : st.open_seat === rightSeat
                        ? "下家"
                        : st.open_seat === topSeat
                          ? "对家"
                          : "上家"
                  }
                  openStack={st.open_stack ?? Math.min(st.dice[0], st.dice[1])}
                  onComplete={handleCloseDiceOverlay}
                />
              )}
            </div>
          </div>
        </div>

        {/* Docked Side Panel on Desktop (lg:static) so it NEVER covers any tiles; overlay only on <lg mobile */}
        {rightDrawer !== "none" && (
          <aside className="absolute right-0 top-0 bottom-0 z-30 h-full w-full max-w-[356px] shrink-0 lg:static lg:w-[340px] xl:w-[360px]">
            {rightDrawer === "cheat" ? (
              <CheatToolkitPanel
                selectedDiscardCode={selectedDiscardCode}
                onSubmitAction={handleGuardedAction}
                onClose={() => setRightDrawer("none")}
              />
            ) : (
              <ChatAndLogPanel
                chats={st.chat_history}
                events={events}
                telemetry={snapshot.llm_telemetry}
                onClose={() => setRightDrawer("none")}
              />
            )}
          </aside>
        )}
      </div>

      {showSettlement && snapshot.settlement && (
        <SettlementModal
          sessionId={snapshot.session_id}
          settlement={snapshot.settlement}
          seats={snapshot.seats}
          hands={st.hands}
          melds={st.melds}
          humanSeat={humanSeat}
          replayFilename={snapshot.replay_filename}
          telemetry={snapshot.llm_telemetry}
          cleanMode={cleanRecordMode}
          onClose={() => setModalDismissedFor(snapshot.session_id)}
          onBackToLobby={() => setTab("lobby")}
          onOpenReplay={(filename) => {
            setSelectedReplayFile(filename);
            setTab("replay");
          }}
        />
      )}
    </div>
  );
};
