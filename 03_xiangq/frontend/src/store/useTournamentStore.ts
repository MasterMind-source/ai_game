import { create } from "zustand";
import type { TournamentFormatId } from "../data/tournamentFormats";

export type BracketMatchStatus = "pending" | "ready" | "running" | "completed";

export interface BracketMatch {
  id: string;
  title: string;
  round: number;
  conference: "left" | "right" | "finals" | "series";
  red: string | null;
  black: string | null;
  status: BracketMatchStatus;
  winnerSide: "RED" | "BLACK" | "DRAW" | null;
  winnerStrategyId: string | null;
  reasonCode: string | null;
  totalPlies: number | null;
  replayId: string | null;
  nextMatchId?: string;
  nextSlot?: "red" | "black";
  isFinals?: boolean;
}

interface TournamentStoreState {
  formatId: TournamentFormatId;
  matches: BracketMatch[];
  customSeeds: string[]; // 8 seats for M6_custom_8
  activeLiveMatchId: string | null;
  simulatingMatchId: string | null;
  simulatingAll: boolean;
  speedMs: number;
  budgetMs: number;
  error: string | null;

  setSpeedMs: (ms: number) => void;
  setBudgetMs: (ms: number) => void;
  selectFormat: (formatId: TournamentFormatId, rankedPool: string[]) => void;
  resetBracket: (rankedPool: string[]) => void;
  setCustomSeed: (index: number, strategyId: string) => void;
  fillCustomFromTop8: (rankedPool: string[]) => void;
  shuffleCustomSeeds: () => void;
  markMatchRunning: (matchId: string) => void;
  recordMatchOutcome: (
    matchId: string,
    winnerSide: "RED" | "BLACK" | "DRAW",
    reasonCode: string,
    totalPlies: number,
    replayId?: string | null,
  ) => void;
  clearActiveLiveMatch: () => void;
  simulateMatch: (matchId: string) => Promise<void>;
  simulateAllRemaining: () => Promise<void>;
}

const DEFAULT_CUSTOM_8 = [
  "gemini_4_neon",
  "gpt_6_2_astra",
  "claude_opus_5_5",
  "gemini_4_hydrogen",
  "glm_5_3",
  "ds_flash",
  "doubao_seed_2_1_turbo",
  "qwen_3_8_max",
];

function pick(pool: string[], idx: number, fallback = "baseline_ab_d3"): string {
  return pool[idx] ?? pool[0] ?? fallback;
}

function pickPref(pool: string[], pref: string, fbIdx: number): string {
  return pool.includes(pref) ? pref : pick(pool, fbIdx);
}

function build8PlayerBracket(
  seeds: string[],
  labels: { qf1: string; qf2: string; qf3: string; qf4: string; sf1: string; sf2: string; fin: string },
): BracketMatch[] {
  const s = (i: number) => seeds[i] ?? "baseline_ab_d3";
  return [
    {
      id: "qf1", title: labels.qf1, round: 1, conference: "left",
      red: s(0), black: s(7), status: "ready",
      winnerSide: null, winnerStrategyId: null, reasonCode: null, totalPlies: null, replayId: null,
      nextMatchId: "sf1", nextSlot: "red",
    },
    {
      id: "qf2", title: labels.qf2, round: 1, conference: "left",
      red: s(3), black: s(4), status: "ready",
      winnerSide: null, winnerStrategyId: null, reasonCode: null, totalPlies: null, replayId: null,
      nextMatchId: "sf1", nextSlot: "black",
    },
    {
      id: "sf1", title: labels.sf1, round: 2, conference: "left",
      red: null, black: null, status: "pending",
      winnerSide: null, winnerStrategyId: null, reasonCode: null, totalPlies: null, replayId: null,
      nextMatchId: "finals", nextSlot: "red",
    },
    {
      id: "finals", title: labels.fin, round: 3, conference: "finals",
      red: null, black: null, status: "pending",
      winnerSide: null, winnerStrategyId: null, reasonCode: null, totalPlies: null, replayId: null,
      isFinals: true,
    },
    {
      id: "sf2", title: labels.sf2, round: 2, conference: "right",
      red: null, black: null, status: "pending",
      winnerSide: null, winnerStrategyId: null, reasonCode: null, totalPlies: null, replayId: null,
      nextMatchId: "finals", nextSlot: "black",
    },
    {
      id: "qf3", title: labels.qf3, round: 1, conference: "right",
      red: s(1), black: s(6), status: "ready",
      winnerSide: null, winnerStrategyId: null, reasonCode: null, totalPlies: null, replayId: null,
      nextMatchId: "sf2", nextSlot: "red",
    },
    {
      id: "qf4", title: labels.qf4, round: 1, conference: "right",
      red: s(2), black: s(5), status: "ready",
      winnerSide: null, winnerStrategyId: null, reasonCode: null, totalPlies: null, replayId: null,
      nextMatchId: "sf2", nextSlot: "black",
    },
  ];
}

function buildMatchesForFormat(
  formatId: TournamentFormatId,
  pool: string[],
  customSeeds: string[],
): BracketMatch[] {
  if (formatId === "M1_playoff_championship") {
    const seeds = Array.from({ length: 8 }, (_, i) => pick(pool, i));
    return build8PlayerBracket(seeds, {
      qf1: "1/4决赛 A · 1v8", qf2: "1/4决赛 B · 4v5",
      qf3: "1/4决赛 C · 2v7", qf4: "1/4决赛 D · 3v6",
      sf1: "上半区决赛", sf2: "下半区决赛", fin: "象弈总决赛",
    });
  }

  if (formatId === "M2_family_masters") {
    // 8 distinct families: 4 overseas on left, 4 domestic on right (ordered so seeds[0,7,3,4] are overseas, [1,6,2,5] domestic)
    const ov = [
      pickPref(pool, "gemini_4_neon", 0),
      pickPref(pool, "gpt_6_2_astra", 1),
      pickPref(pool, "claude_opus_5_5", 2),
      pickPref(pool, "gpt_6_2_sol", 3),
    ];
    const dm = [
      pickPref(pool, "glm_5_3", 4),
      pickPref(pool, "ds_flash", 5),
      pickPref(pool, "doubao_seed_2_1_turbo", 6),
      pickPref(pool, "qwen_3_8_max", 7),
    ];
    // Slot order for build8PlayerBracket: left=[0,7,3,4], right=[1,6,2,5]
    const seeds = [ov[0], dm[0], dm[2], ov[2], ov[3], dm[3], dm[1], ov[1]];
    return build8PlayerBracket(seeds, {
      qf1: "海外厂牌 #1", qf2: "海外厂牌 #2",
      qf3: "国产厂牌 #1", qf4: "国产厂牌 #2",
      sf1: "海外厂牌冠军战", sf2: "国产厂牌冠军战", fin: "最强厂牌总决赛",
    });
  }

  if (formatId === "M3_east_west_derby") {
    const ov = [
      pickPref(pool, "gemini_4_neon", 0),
      pickPref(pool, "gemini_4_hydrogen", 1),
      pickPref(pool, "gpt_6_2_astra", 2),
      pickPref(pool, "gpt_6_2_sol", 3),
    ];
    const dm = [
      pickPref(pool, "glm_5_3", 4),
      pickPref(pool, "ds_flash", 5),
      pickPref(pool, "doubao_seed_2_1_turbo", 6),
      pickPref(pool, "ds_v4_pro", 7),
    ];
    const seeds = [ov[0], dm[0], dm[1], ov[1], ov[2], dm[2], dm[3], ov[3]];
    return build8PlayerBracket(seeds, {
      qf1: "海外半区 1v4", qf2: "海外半区 2v3",
      qf3: "国产半区 1v4", qf4: "国产半区 2v3",
      sf1: "海外阵营决赛", sf2: "国产阵营决赛", fin: "中外巅峰总决赛",
    });
  }

  if (formatId === "M4_darkhorse_cup") {
    const mid = [
      pickPref(pool, "ds_flash", 4),
      pickPref(pool, "doubao_seed_2_1_turbo", 5),
      pickPref(pool, "ds_v4_pro", 6),
      pickPref(pool, "claude_opus_5_5", 7),
      pickPref(pool, "gpt_6_1_terra", 8),
      pickPref(pool, "qwen_3_8_max", 9),
      pickPref(pool, "doubao_seed_2_1_pro", 10),
      "baseline_ab_d3",
    ];
    return build8PlayerBracket(mid, {
      qf1: "黑马 A 组", qf2: "黑马 B 组",
      qf3: "黑马 C 组", qf4: "黑马 D 组",
      sf1: "黑马上半区决赛", sf2: "黑马下半区决赛", fin: "年度黑马总决赛",
    });
  }

  if (formatId === "M5_boss_raid") {
    const boss = pick(pool, 0);
    return [1, 2, 3, 4].map((idx) => ({
      id: `boss_${idx}`,
      title: `第 ${idx} 关 · 攻擂挑战`,
      round: 1,
      conference: "series" as const,
      red: pick(pool, idx),
      black: boss,
      status: "ready" as const,
      winnerSide: null,
      winnerStrategyId: null,
      reasonCode: null,
      totalPlies: null,
      replayId: null,
    }));
  }

  if (formatId === "M6_custom_8") {
    const seeds = Array.from({ length: 8 }, (_, i) => customSeeds[i] ?? pick(pool, i));
    return build8PlayerBracket(seeds, {
      qf1: "自选 1/4 A", qf2: "自选 1/4 B",
      qf3: "自选 1/4 C", qf4: "自选 1/4 D",
      sf1: "自选上半区决赛", sf2: "自选下半区决赛", fin: "自选八强总决赛",
    });
  }

  return [];
}

function advanceBracket(
  matches: BracketMatch[],
  matchId: string,
  winnerSide: "RED" | "BLACK" | "DRAW",
  reasonCode: string,
  totalPlies: number,
  replayId?: string | null,
): BracketMatch[] {
  const next = matches.map((m) => ({ ...m }));
  const target = next.find((m) => m.id === matchId);
  if (!target) return next;
  const winnerStrategyId = winnerSide === "BLACK" ? target.black : target.red;
  target.status = "completed";
  target.winnerSide = winnerSide;
  target.winnerStrategyId = winnerStrategyId;
  target.reasonCode = reasonCode;
  target.totalPlies = totalPlies;
  if (replayId !== undefined) target.replayId = replayId;

  if (target.nextMatchId && target.nextSlot && winnerStrategyId) {
    const downstream = next.find((m) => m.id === target.nextMatchId);
    if (downstream) {
      downstream[target.nextSlot] = winnerStrategyId;
      if (downstream.red && downstream.black && downstream.status === "pending") {
        downstream.status = "ready";
      }
    }
  }
  return next;
}

export const useTournamentStore = create<TournamentStoreState>((set, get) => ({
  formatId: "M1_playoff_championship",
  matches: [],
  customSeeds: [...DEFAULT_CUSTOM_8],
  activeLiveMatchId: null,
  simulatingMatchId: null,
  simulatingAll: false,
  speedMs: 500,
  budgetMs: 80,
  error: null,

  setSpeedMs: (ms) => set({ speedMs: ms }),
  setBudgetMs: (ms) => set({ budgetMs: ms }),

  selectFormat: (formatId, rankedPool) => {
    const { customSeeds } = get();
    set({
      formatId,
      matches: buildMatchesForFormat(formatId, rankedPool, customSeeds),
      activeLiveMatchId: null,
      error: null,
    });
  },

  resetBracket: (rankedPool) => {
    const { formatId, customSeeds } = get();
    set({
      matches: buildMatchesForFormat(formatId, rankedPool, customSeeds),
      activeLiveMatchId: null,
      error: null,
    });
  },

  setCustomSeed: (index, strategyId) => {
    const nextSeeds = [...get().customSeeds];
    nextSeeds[index] = strategyId;
    set({
      customSeeds: nextSeeds,
      matches:
        get().formatId === "M6_custom_8"
          ? buildMatchesForFormat("M6_custom_8", nextSeeds, nextSeeds)
          : get().matches,
      activeLiveMatchId: null,
      error: null,
    });
  },

  fillCustomFromTop8: (rankedPool) => {
    const nextSeeds = Array.from({ length: 8 }, (_, i) => pick(rankedPool, i));
    set({
      customSeeds: nextSeeds,
      matches:
        get().formatId === "M6_custom_8"
          ? buildMatchesForFormat("M6_custom_8", nextSeeds, nextSeeds)
          : get().matches,
      activeLiveMatchId: null,
      error: null,
    });
  },

  shuffleCustomSeeds: () => {
    const arr = [...get().customSeeds];
    for (let i = arr.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [arr[i], arr[j]] = [arr[j], arr[i]];
    }
    set({
      customSeeds: arr,
      matches:
        get().formatId === "M6_custom_8"
          ? buildMatchesForFormat("M6_custom_8", arr, arr)
          : get().matches,
      activeLiveMatchId: null,
      error: null,
    });
  },

  markMatchRunning: (matchId) =>
    set((state) => ({
      activeLiveMatchId: matchId,
      matches: state.matches.map((m) => (m.id === matchId ? { ...m, status: "running" } : m)),
    })),

  recordMatchOutcome: (matchId, winnerSide, reasonCode, totalPlies, replayId) =>
    set((state) => ({
      matches: advanceBracket(
        state.matches,
        matchId,
        winnerSide,
        reasonCode,
        totalPlies,
        replayId,
      ),
    })),

  clearActiveLiveMatch: () => set({ activeLiveMatchId: null }),

  simulateMatch: async (matchId) => {
    const state = get();
    const match = state.matches.find((m) => m.id === matchId);
    if (!match || !match.red || !match.black) return;
    set({ simulatingMatchId: matchId, error: null });
    try {
      const resp = await fetch("/api/tournament/simulate-match", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          red_strategy_id: match.red,
          black_strategy_id: match.black,
          budget_ms: state.budgetMs,
          max_plies: 120,
          seed: 1000 + match.round * 100 + state.matches.indexOf(match),
        }),
      });
      if (!resp.ok) {
        throw new Error(`模拟请求失败 (${resp.status})`);
      }
      const data = (await resp.json()) as {
        winner: "RED" | "BLACK" | "DRAW";
        reason_code: string;
        total_plies: number;
        replay_id?: string | null;
      };
      set((s) => ({
        matches: advanceBracket(
          s.matches,
          matchId,
          data.winner,
          data.reason_code,
          data.total_plies,
          data.replay_id ?? null,
        ),
      }));
    } catch (err) {
      set({ error: err instanceof Error ? err.message : "快速模拟失败" });
    } finally {
      set({ simulatingMatchId: null });
    }
  },

  simulateAllRemaining: async () => {
    set({ simulatingAll: true, error: null });
    try {
      for (let guard = 0; guard < 16; guard++) {
        const nextReady = get().matches.find((m) => m.status === "ready");
        if (!nextReady) break;
        await get().simulateMatch(nextReady.id);
      }
    } finally {
      set({ simulatingAll: false });
    }
  },
}));
