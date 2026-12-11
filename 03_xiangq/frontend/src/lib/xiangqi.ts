export const STANDARD_INITIAL_FEN =
  "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1";

export const PIECE_LABELS: Record<number, string> = {
  1: "帅",
  2: "仕",
  3: "相",
  4: "马",
  5: "车",
  6: "炮",
  7: "兵",
  8: "暗",
  [-1]: "将",
  [-2]: "士",
  [-3]: "象",
  [-4]: "马",
  [-5]: "车",
  [-6]: "炮",
  [-7]: "卒",
  [-8]: "暗",
};

const FEN_CHAR_TO_PIECE: Record<string, number> = {
  K: 1,
  A: 2,
  B: 3,
  N: 4,
  R: 5,
  C: 6,
  P: 7,
  k: -1,
  a: -2,
  b: -3,
  n: -4,
  r: -5,
  c: -6,
  p: -7,
};

export function parseFenToSquares(fen: string): number[] {
  const squares = new Array<number>(90).fill(0);
  const placement = (fen || STANDARD_INITIAL_FEN).trim().split(/\s+/)[0];
  const rows = placement.split("/");
  for (let r = 0; r < Math.min(10, rows.length); r++) {
    let c = 0;
    for (const ch of rows[r]) {
      if (ch >= "1" && ch <= "9") {
        c += Number(ch);
      } else if (ch in FEN_CHAR_TO_PIECE) {
        if (c < 9) {
          squares[r * 9 + c] = FEN_CHAR_TO_PIECE[ch];
        }
        c += 1;
      }
    }
  }
  return squares;
}

export function sqToRowCol(sq: number): [number, number] {
  return [Math.floor(sq / 9), sq % 9];
}

export function rowColToSq(row: number, col: number): number {
  return row * 9 + col;
}

export function sqToUcci(sq: number): string {
  const [row, col] = sqToRowCol(sq);
  return `${String.fromCharCode(97 + col)}${9 - row}`;
}

export function ucciToSq(ucciSquare: string): number {
  const col = ucciSquare.charCodeAt(0) - 97;
  const row = 9 - Number(ucciSquare[1]);
  return row * 9 + col;
}

export function parseUcciMove(ucci: string): { fromSq: number; toSq: number } | null {
  if (!ucci || ucci.length !== 4) return null;
  const fromSq = ucciToSq(ucci.slice(0, 2));
  const toSq = ucciToSq(ucci.slice(2, 4));
  if (fromSq < 0 || fromSq >= 90 || toSq < 0 || toSq >= 90) return null;
  return { fromSq, toSq };
}

export function buildLegalTargetsMap(legalMovesUcci: string[]): Map<number, Set<number>> {
  const map = new Map<number, Set<number>>();
  for (const ucci of legalMovesUcci) {
    const parsed = parseUcciMove(ucci);
    if (!parsed) continue;
    let set = map.get(parsed.fromSq);
    if (!set) {
      set = new Set<number>();
      map.set(parsed.fromSq, set);
    }
    set.add(parsed.toSq);
  }
  return map;
}

export function evalCpToRedPercent(evalCp: number): number {
  // Smooth logistic mapping so ±500cp maps cleanly to ~82%/18%
  const clamped = Math.max(-2500, Math.min(2500, evalCp || 0));
  const prob = 1 / (1 + Math.exp(-clamped / 320));
  return Math.max(4, Math.min(96, Math.round(prob * 100)));
}

export function formatEvalCp(evalCp: number): string {
  if (Math.abs(evalCp) >= 9000) {
    return evalCp > 0 ? "+绝杀" : "-绝杀";
  }
  const pawns = (evalCp / 100).toFixed(1);
  return evalCp > 0 ? `+${pawns}` : pawns;
}

export function reasonCodeToLabel(code: string): string {
  const map: Record<string, string> = {
    CHECKMATE: "绝杀将死",
    STALEMATE_LOSS: "困毙判负",
    PERPETUAL_CHECK_LOSS: "单方长将判负",
    PERPETUAL_CHASE_LOSS: "单方长捉判负",
    NATURAL_LIMIT_DRAW: "自然限着和棋",
    INSUFFICIENT_MATERIAL_DRAW: "双方无进攻子力和棋",
    REPETITION_DRAW: "三次重复不变作和",
    MAX_PLIES_DRAW: "超长步限和棋",
    ILLEGAL_MOVE_LOSS: "非法着法判负",
    TIMEOUT_LOSS: "超时判负",
    STRATEGY_ERROR_LOSS: "策略异常判负",
    RESIGNATION: "认输",
    AGREED_DRAW: "协议和棋",
  };
  return map[code] ?? code;
}

import { audioManager } from "./audioManager";

// Unified SFX + 3-role Doubao TTS voice bridge (red_player / black_player / announcer)
class XiangqiAudioSynth {
  playMove(isCapture = false, side?: "RED" | "BLACK"): void {
    audioManager.playSfx(isCapture ? "capture" : "move");
    if (isCapture) {
      const role = side === "BLACK" ? "black_player" : "red_player";
      void audioManager.playVoice("capture", role);
    }
  }

  playCheck(side?: "RED" | "BLACK"): void {
    audioManager.playSfx("check");
    const role = side === "BLACK" ? "black_player" : "red_player";
    void audioManager.playVoice("check", role);
  }

  playGameEnd(winner?: string | null, reasonCode?: string | null): void {
    audioManager.playSfx("checkmate");
    if (reasonCode === "CHECKMATE") {
      void audioManager.playVoice("checkmate", "announcer");
    } else if (reasonCode === "STALEMATE_LOSS") {
      void audioManager.playVoice("stalemate", "announcer");
    } else if (reasonCode === "PERPETUAL_CHECK_LOSS") {
      void audioManager.playVoice("perpetual_check", "announcer");
    } else if (winner === "RED") {
      void audioManager.playVoice("red_win", "announcer");
    } else if (winner === "BLACK") {
      void audioManager.playVoice("black_win", "announcer");
    } else {
      void audioManager.playVoice("draw", "announcer");
    }
  }

  playGameStart(): void {
    audioManager.playSfx("select");
    void audioManager.playVoice("game_start", "announcer");
  }
}

export const xiangqiSfx = new XiangqiAudioSynth();
