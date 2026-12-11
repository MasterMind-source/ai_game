import type { SessionSnapshot } from "../types/majiang";
import type { AIBrandProfile } from "./aiBranding";

const SUIT_ZH: Record<string, string> = { W: "万", T: "条", B: "筒" };
const NUM_ZH = ["", "一", "二", "三", "四", "五", "六", "七", "八", "九"];
const HONOR_ZH: Record<string, string> = {
  EW: "东风",
  SW: "南风",
  WW: "西风",
  NW: "北风",
  RD: "红中",
  GD: "发财",
  WD: "白板",
};

export function formatTileZh(code: string): string {
  if (HONOR_ZH[code]) return HONOR_ZH[code];
  if (code.length === 2 && SUIT_ZH[code[1]]) {
    const n = Number(code[0]);
    return `${NUM_ZH[n] ?? code[0]}${SUIT_ZH[code[1]]}`;
  }
  return code;
}

export interface PeekedSeatTileCount {
  seat: number;
  relation: string;
  name: string;
  count: number;
}

export interface TileVisibilityStats {
  code: string;
  tileZh: string;
  ownHandCount: number;
  riverCount: number;
  meldCount: number;
  fairVisible: number;
  fairRemaining: number;
  peekedSeats: PeekedSeatTileCount[];
  peekedTotal: number;
  hasAnyPeekedOpponent: boolean;
  allOpponentsPeeked: boolean;
  effectiveRemaining: number;
}

export function seatRelationLabel(viewerSeat: number, targetSeat: number): string {
  const diff = (targetSeat - viewerSeat + 4) % 4;
  if (diff === 0) return "本家";
  if (diff === 1) return "下家";
  if (diff === 2) return "对家";
  return "上家";
}

/**
 * Compute remaining count for a given tile code strictly respecting fair vs cheat-peek visibility.
 * - Fair baseline: own hand + all discard rivers + visible melds (opponent concealed gang is BACK).
 * - If cheat opponent-hand peek (or god-view spectator) exposes opponent hands, those visible
 *   opponent hand tiles are additionally counted and broken down by seat.
 */
export function computeTileVisibilityStats(
  snapshot: SessionSnapshot,
  tileCode: string,
  viewerSeat: number,
  brands?: Record<number, AIBrandProfile>
): TileVisibilityStats {
  const st = snapshot.state;
  const tileZh = formatTileZh(tileCode);
  if (!st || tileCode === "BACK") {
    return {
      code: tileCode,
      tileZh,
      ownHandCount: 0,
      riverCount: 0,
      meldCount: 0,
      fairVisible: 0,
      fairRemaining: 4,
      peekedSeats: [],
      peekedTotal: 0,
      hasAnyPeekedOpponent: false,
      allOpponentsPeeked: false,
      effectiveRemaining: 4,
    };
  }

  let ownHandCount = 0;
  for (const t of st.hands[String(viewerSeat)] ?? []) {
    if (t === tileCode) ownHandCount += 1;
  }

  let riverCount = 0;
  for (const ds of Object.values(st.discards ?? {})) {
    for (const t of ds) {
      if (t === tileCode) riverCount += 1;
    }
  }

  let meldCount = 0;
  for (const ms of Object.values(st.melds ?? {})) {
    for (const m of ms) {
      for (const t of m.tiles ?? []) {
        if (t !== "BACK" && t === tileCode) meldCount += 1;
      }
    }
  }

  const fairVisible = ownHandCount + riverCount + meldCount;
  const fairRemaining = Math.max(0, 4 - fairVisible);

  const seatNameMap = Object.fromEntries(
    snapshot.seats.map((s) => [s.seat, brands?.[s.seat]?.shortName ?? s.name])
  );

  const peekedSeats: PeekedSeatTileCount[] = [];
  let visibleOpponentSeatCount = 0;

  for (let s = 0; s < 4; s++) {
    if (s === viewerSeat) continue;
    const cheatHand = snapshot.cheat_overlay?.enabled
      ? snapshot.cheat_overlay.opponent_hands?.[String(s)]
      : undefined;
    const stateHand = st.hands[String(s)];
    const exposedHand =
      cheatHand ??
      (stateHand && stateHand.length > 0 && stateHand[0] !== "BACK" ? stateHand : undefined);

    if (exposedHand) {
      visibleOpponentSeatCount += 1;
      let cnt = 0;
      for (const t of exposedHand) {
        if (t === tileCode) cnt += 1;
      }
      if (cnt > 0) {
        peekedSeats.push({
          seat: s,
          relation: seatRelationLabel(viewerSeat, s),
          name: seatNameMap[s] ?? `玩家${s}`,
          count: cnt,
        });
      }
    }
  }

  const peekedTotal = peekedSeats.reduce((sum, item) => sum + item.count, 0);
  const effectiveRemaining = Math.max(0, fairRemaining - peekedTotal);

  return {
    code: tileCode,
    tileZh,
    ownHandCount,
    riverCount,
    meldCount,
    fairVisible,
    fairRemaining,
    peekedSeats,
    peekedTotal,
    hasAnyPeekedOpponent: visibleOpponentSeatCount > 0,
    allOpponentsPeeked: visibleOpponentSeatCount >= 3,
    effectiveRemaining,
  };
}

/** Count how many copies of `tileCode` are currently exposed in opponent hands (peeked or god view). */
export function countPeekedOpponentCopies(
  snapshot: SessionSnapshot,
  tileCode: string,
  viewerSeat: number
): number {
  const st = snapshot.state;
  if (!st || tileCode === "BACK") return 0;
  let total = 0;
  for (let s = 0; s < 4; s++) {
    if (s === viewerSeat) continue;
    const cheatHand = snapshot.cheat_overlay?.enabled
      ? snapshot.cheat_overlay.opponent_hands?.[String(s)]
      : undefined;
    const stateHand = st.hands[String(s)];
    const exposedHand =
      cheatHand ??
      (stateHand && stateHand.length > 0 && stateHand[0] !== "BACK" ? stateHand : undefined);
    if (!exposedHand) continue;
    for (const t of exposedHand) {
      if (t === tileCode) total += 1;
    }
  }
  return total;
}
