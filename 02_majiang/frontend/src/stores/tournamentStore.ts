import { create } from "zustand";
import {
  getStrategyMeta,
  getTournamentFormat,
  type StageSlotRef,
  type StageTemplate,
  type TournamentFormatId,
} from "../data/tournamentFormats";
import { api } from "../services/api";
import type { CreateSessionPayload, SeatSpec, SessionSnapshot } from "../types/majiang";
import { useGameStore } from "./gameStore";

export type CustomRuleVariant = "standard" | "uncapped" | "single_win";

export interface StageEntrant {
  slotKey: string;
  strategyId: string;
  label: string;
  short: string;
  brandColor: string;
  faction: "海外" | "国产" | "基线";
  isBossClone?: boolean;
}

export interface StageRoundRecord {
  roundIndex: number;
  seed: number;
  dealerSeat: number;
  /** Length 4: slotKey seated at seat 0..3 for this round */
  seatSlotKeys: string[];
  /** Length 4: strategyId seated at seat 0..3 for this round */
  seatStrategies: string[];
  /** Length 4: score delta for seat 0..3 */
  scoreDeltas: number[];
  /** Winning seats (0..3) */
  winners: number[];
  gangCount: number;
  totalTurns: number;
  isDraw: boolean;
  source: "live" | "batch";
}

export interface StageStandingRow {
  rank: number;
  slotKey: string;
  strategyId: string;
  label: string;
  short: string;
  brandColor: string;
  faction: "海外" | "国产" | "基线";
  isBossClone?: boolean;
  roundsPlayed: number;
  netScore: number;
  avgScore: number;
  wins: number;
  roundTopCount: number;
  maxRoundDelta: number;
}

export interface TournamentStageState {
  stageId: string;
  title: string;
  shortTitle: string;
  zone: "left" | "right" | "center" | "grid";
  isFinals?: boolean;
  isBossStage?: boolean;
  advanceTop: number;
  ruleId: string;
  ruleTag: string;
  ruleOverrides?: Record<string, unknown>;
  seedOffset: number;
  fromStages?: StageSlotRef[];
  entrants: StageEntrant[];
  status: "pending" | "ready" | "running" | "completed";
  roundRecords: StageRoundRecord[];
  standings: StageStandingRow[];
}

export interface ActiveLiveMatch {
  stageId: string;
  stageTitle: string;
  roundIndex: number;
  totalRounds: number;
  sessionId: string | null;
  isReplayWatch: boolean;
  seatSlotKeys: string[];
  seatStrategies: string[];
  seed: number;
  dealerSeat: number;
  recorded: boolean;
}

interface TournamentStore {
  formatId: TournamentFormatId;
  roundsPerStage: number;
  baseSeed: number;
  rotateSeats: boolean;
  aiDelaySeconds: number;
  autoAdvance: boolean;
  customStrategies: [string, string, string, string];
  customRuleVariant: CustomRuleVariant;

  stages: TournamentStageState[];
  tournamentStatus: "idle" | "running" | "completed";
  activeLiveMatch: ActiveLiveMatch | null;
  batchLoadingStageId: string | null;
  batchRunningAll: boolean;
  error: string | null;

  selectFormat: (formatId: TournamentFormatId) => void;
  setRoundsPerStage: (rounds: number) => void;
  setBaseSeed: (seed: number) => void;
  setRotateSeats: (rotate: boolean) => void;
  setAiDelaySeconds: (delay: number) => void;
  setAutoAdvance: (auto: boolean) => void;
  setCustomStrategy: (seatIdx: number, strategyId: string) => void;
  setCustomRuleVariant: (variant: CustomRuleVariant) => void;
  resetTournament: () => void;
  clearError: () => void;

  startLiveStageRound: (
    stageId: string,
    roundIndex?: number,
    isReplayWatch?: boolean
  ) => Promise<void>;
  startOrContinueLiveTournament: () => Promise<void>;
  recordLiveSettlement: (snapshot: SessionSnapshot) => void;
  advanceToNextLiveRound: () => Promise<boolean>;
  clearActiveLiveMatch: () => void;

  fastSimulateStage: (stageId: string) => Promise<void>;
  fastSimulateAll: () => Promise<void>;
}

function getCustomRuleOverrides(variant: CustomRuleVariant): {
  ruleTag: string;
  ruleOverrides?: Record<string, unknown>;
} {
  if (variant === "uncapped") {
    return {
      ruleTag: "无封顶 · 杠钱翻倍",
      ruleOverrides: {
        max_fan: 0,
        dian_gang_points: 4,
        gua_feng_points: 2,
        xia_yu_points: 4,
      },
    };
  }
  if (variant === "single_win") {
    return {
      ruleTag: "一胡即止速决",
      ruleOverrides: {
        blood_battle_mode: "single_win",
      },
    };
  }
  return {
    ruleTag: "标准血战到底",
    ruleOverrides: undefined,
  };
}

function buildEntrantsFromStrategies(
  strategies: string[],
  isBossStage?: boolean
): StageEntrant[] {
  const counts = new Map<string, number>();
  return strategies.map((sid, idx) => {
    const meta = getStrategyMeta(sid);
    const seen = (counts.get(sid) ?? 0) + 1;
    counts.set(sid, seen);
    const isBossClone = Boolean(isBossStage && idx > 0);
    const suffix = isBossClone ? ` 魔王#${idx}` : seen > 1 ? ` #${seen}` : "";
    return {
      slotKey: `slot_${idx}`,
      strategyId: sid,
      label: `${meta.label}${suffix}`,
      short: `${meta.short}${isBossClone ? `#${idx}` : seen > 1 ? `#${seen}` : ""}`,
      brandColor: meta.brandColor,
      faction: meta.faction,
      isBossClone,
    };
  });
}

function computeStandings(
  entrants: StageEntrant[],
  records: StageRoundRecord[]
): StageStandingRow[] {
  const acc = new Map<
    string,
    {
      entrant: StageEntrant;
      roundsPlayed: number;
      netScore: number;
      wins: number;
      roundTopCount: number;
      maxRoundDelta: number;
    }
  >();

  for (const e of entrants) {
    acc.set(e.slotKey, {
      entrant: e,
      roundsPlayed: 0,
      netScore: 0,
      wins: 0,
      roundTopCount: 0,
      maxRoundDelta: -9999,
    });
  }

  for (const rec of records) {
    const maxDelta = Math.max(...rec.scoreDeltas);
    for (let seat = 0; seat < 4; seat++) {
      const sk = rec.seatSlotKeys[seat];
      const bucket = acc.get(sk);
      if (!bucket) continue;
      const delta = rec.scoreDeltas[seat] ?? 0;
      bucket.roundsPlayed += 1;
      bucket.netScore += delta;
      if (rec.winners.includes(seat)) {
        bucket.wins += 1;
      }
      if (delta === maxDelta && maxDelta > 0) {
        bucket.roundTopCount += 1;
      }
      if (delta > bucket.maxRoundDelta) {
        bucket.maxRoundDelta = delta;
      }
    }
  }

  const rows: StageStandingRow[] = Array.from(acc.values()).map((b) => ({
    rank: 1,
    slotKey: b.entrant.slotKey,
    strategyId: b.entrant.strategyId,
    label: b.entrant.label,
    short: b.entrant.short,
    brandColor: b.entrant.brandColor,
    faction: b.entrant.faction,
    isBossClone: b.entrant.isBossClone,
    roundsPlayed: b.roundsPlayed,
    netScore: b.netScore,
    avgScore: b.roundsPlayed > 0 ? Number((b.netScore / b.roundsPlayed).toFixed(2)) : 0,
    wins: b.wins,
    roundTopCount: b.roundTopCount,
    maxRoundDelta: b.roundsPlayed > 0 ? b.maxRoundDelta : 0,
  }));

  rows.sort(
    (a, b) =>
      b.netScore - a.netScore ||
      b.roundTopCount - a.roundTopCount ||
      b.wins - a.wins ||
      b.maxRoundDelta - a.maxRoundDelta
  );

  rows.forEach((r, idx) => {
    r.rank = idx + 1;
  });

  return rows;
}

function buildInitialStages(
  formatId: TournamentFormatId,
  customStrategies: [string, string, string, string],
  customRuleVariant: CustomRuleVariant
): TournamentStageState[] {
  const fmt = getTournamentFormat(formatId);
  const customRule = getCustomRuleOverrides(customRuleVariant);

  return fmt.stages.map((tpl: StageTemplate) => {
    const isCustomMain = formatId === "M7_custom_series" && tpl.stageId === "custom_main";
    const strategies = isCustomMain
      ? [...customStrategies]
      : tpl.initialStrategies
        ? [...tpl.initialStrategies]
        : null;

    const entrants = strategies ? buildEntrantsFromStrategies(strategies, tpl.isBossStage) : [];
    const status: TournamentStageState["status"] = entrants.length === 4 ? "ready" : "pending";

    return {
      stageId: tpl.stageId,
      title: tpl.title,
      shortTitle: tpl.shortTitle,
      zone: tpl.zone,
      isFinals: tpl.isFinals,
      isBossStage: tpl.isBossStage,
      advanceTop: tpl.advanceTop,
      ruleId: tpl.ruleId,
      ruleTag: isCustomMain ? customRule.ruleTag : tpl.ruleTag,
      ruleOverrides: isCustomMain ? customRule.ruleOverrides : tpl.ruleOverrides,
      seedOffset: tpl.seedOffset,
      fromStages: tpl.fromStages,
      entrants,
      status,
      roundRecords: [],
      standings: entrants.length === 4 ? computeStandings(entrants, []) : [],
    };
  });
}

function resolveDownstreamStages(
  stages: TournamentStageState[],
  roundsPerStage: number
): { stages: TournamentStageState[]; tournamentStatus: "idle" | "running" | "completed" } {
  const byId = new Map(stages.map((s) => [s.stageId, s]));

  const updated = stages.map((st) => {
    if (!st.fromStages || st.fromStages.length === 0) return st;
    if (st.roundRecords.length > 0) return st; // already started

    const resolvedStrategies: string[] = [];
    for (const ref of st.fromStages) {
      const upstream = byId.get(ref.stageId);
      if (!upstream || upstream.status !== "completed") {
        return st; // still waiting
      }
      const row = upstream.standings[ref.rank - 1];
      if (!row) return st;
      resolvedStrategies.push(row.strategyId);
    }

    if (resolvedStrategies.length === 4) {
      const entrants = buildEntrantsFromStrategies(resolvedStrategies, st.isBossStage);
      return {
        ...st,
        entrants,
        standings: computeStandings(entrants, []),
        status: "ready" as const,
      };
    }
    return st;
  });

  const allCompleted =
    updated.length > 0 &&
    updated.every((s) => s.status === "completed" && s.roundRecords.length >= roundsPerStage);
  const anyStarted = updated.some((s) => s.roundRecords.length > 0);

  return {
    stages: updated,
    tournamentStatus: allCompleted ? "completed" : anyStarted ? "running" : "idle",
  };
}

function getRoundSeating(
  entrants: StageEntrant[],
  roundIndex: number,
  rotateSeats: boolean
): { seatSlotKeys: string[]; seatStrategies: string[]; seatLabels: string[] } {
  const shift = rotateSeats ? roundIndex % 4 : 0;
  const seatSlotKeys: string[] = [];
  const seatStrategies: string[] = [];
  const seatLabels: string[] = [];
  for (let s = 0; s < 4; s++) {
    const idx = (s - shift + 4) % 4;
    const e = entrants[idx];
    seatSlotKeys.push(e.slotKey);
    seatStrategies.push(e.strategyId);
    seatLabels.push(e.short);
  }
  return { seatSlotKeys, seatStrategies, seatLabels };
}

const DEFAULT_CUSTOM_STRATEGIES: [string, string, string, string] = [
  "sichuan_v1:claude_sonnet_5_5",
  "sichuan_v1:gpt_6_2_astra",
  "sichuan_v1:ds_v4_pro",
  "sichuan_v1:minimax_m3",
];

export const useTournamentStore = create<TournamentStore>((set, get) => ({
  formatId: "M1_playoff_championship",
  roundsPerStage: 4,
  baseSeed: 2026,
  rotateSeats: true,
  aiDelaySeconds: 0.35,
  autoAdvance: true,
  customStrategies: [...DEFAULT_CUSTOM_STRATEGIES],
  customRuleVariant: "standard",

  stages: buildInitialStages("M1_playoff_championship", DEFAULT_CUSTOM_STRATEGIES, "standard"),
  tournamentStatus: "idle",
  activeLiveMatch: null,
  batchLoadingStageId: null,
  batchRunningAll: false,
  error: null,

  selectFormat: (formatId) => {
    const fmt = getTournamentFormat(formatId);
    const { customStrategies, customRuleVariant } = get();
    set({
      formatId,
      roundsPerStage: fmt.defaultRoundsPerStage,
      stages: buildInitialStages(formatId, customStrategies, customRuleVariant),
      tournamentStatus: "idle",
      activeLiveMatch: null,
      error: null,
    });
  },

  setRoundsPerStage: (rounds) => {
    const clamped = Math.max(1, Math.min(24, Math.round(rounds)));
    const { formatId, customStrategies, customRuleVariant, tournamentStatus } = get();
    if (tournamentStatus === "idle") {
      set({
        roundsPerStage: clamped,
        stages: buildInitialStages(formatId, customStrategies, customRuleVariant),
      });
    } else {
      set({ roundsPerStage: clamped });
    }
  },

  setBaseSeed: (seed) => {
    set({ baseSeed: Number.isFinite(seed) ? Math.max(1, Math.round(seed)) : 2026 });
  },

  setRotateSeats: (rotate) => set({ rotateSeats: rotate }),

  setAiDelaySeconds: (delay) => {
    const clamped = Math.max(0.05, Math.min(2.5, Number(delay.toFixed(2))));
    set({ aiDelaySeconds: clamped });
    // Live sync to currently running table if any
    const gs = useGameStore.getState();
    if (gs.sessionId && gs.snapshot && gs.snapshot.status === "running") {
      gs.sendCommand({ type: "set_delay", delay_seconds: clamped });
    }
  },

  setAutoAdvance: (auto) => set({ autoAdvance: auto }),

  setCustomStrategy: (seatIdx, strategyId) => {
    const { customStrategies, formatId, customRuleVariant } = get();
    const next = [...customStrategies] as [string, string, string, string];
    next[seatIdx] = strategyId;
    set({
      customStrategies: next,
      ...(formatId === "M7_custom_series"
        ? {
            stages: buildInitialStages(formatId, next, customRuleVariant),
            tournamentStatus: "idle",
            activeLiveMatch: null,
          }
        : {}),
    });
  },

  setCustomRuleVariant: (variant) => {
    const { formatId, customStrategies } = get();
    set({
      customRuleVariant: variant,
      ...(formatId === "M7_custom_series"
        ? {
            stages: buildInitialStages(formatId, customStrategies, variant),
            tournamentStatus: "idle",
            activeLiveMatch: null,
          }
        : {}),
    });
  },

  resetTournament: () => {
    const { formatId, customStrategies, customRuleVariant } = get();
    set({
      stages: buildInitialStages(formatId, customStrategies, customRuleVariant),
      tournamentStatus: "idle",
      activeLiveMatch: null,
      batchLoadingStageId: null,
      batchRunningAll: false,
      error: null,
    });
  },

  clearError: () => set({ error: null }),

  clearActiveLiveMatch: () => set({ activeLiveMatch: null }),

  startLiveStageRound: async (stageId, requestedRoundIndex, isReplayWatch = false) => {
    const state = get();
    const stage = state.stages.find((s) => s.stageId === stageId);
    if (!stage) return;
    if (stage.entrants.length < 4) {
      set({ error: `「${stage.title}」尚有晋级席位待定，请先完成上游小组赛。` });
      return;
    }

    const roundIndex =
      requestedRoundIndex !== undefined
        ? requestedRoundIndex
        : Math.min(stage.roundRecords.length, state.roundsPerStage - 1);

    const existingRec = stage.roundRecords.find((r) => r.roundIndex === roundIndex);
    const effectiveReplayWatch = isReplayWatch || Boolean(existingRec);

    const { seatSlotKeys, seatStrategies, seatLabels } = existingRec
      ? {
          seatSlotKeys: existingRec.seatSlotKeys,
          seatStrategies: existingRec.seatStrategies,
          seatLabels: existingRec.seatStrategies.map((sid) => getStrategyMeta(sid).short),
        }
      : getRoundSeating(stage.entrants, roundIndex, state.rotateSeats);

    const seed = existingRec ? existingRec.seed : state.baseSeed + stage.seedOffset + roundIndex;
    const dealerSeat = existingRec ? existingRec.dealerSeat : roundIndex % 4;

    const seats: SeatSpec[] = [0, 1, 2, 3].map((seat) => ({
      seat,
      name: seatLabels[seat],
      kind: "scripted_ai",
      strategy_id: seatStrategies[seat],
      chat_enabled: false,
      ignore_table_chat: true,
    }));

    const payload: CreateSessionPayload = {
      rule_id: stage.ruleId,
      rule_overrides: stage.ruleOverrides ?? {},
      pace_mode: "slow",
      delay_seconds: state.aiDelaySeconds,
      start_paused: false,
      allow_cheats: false,
      seats,
      seed,
      dealer_seat: dealerSeat,
      save_replay: true,
    };

    // Mark stage running if it's a live scoring round
    if (!effectiveReplayWatch) {
      set((prev) => ({
        error: null,
        tournamentStatus: "running",
        stages: prev.stages.map((s) =>
          s.stageId === stageId && s.status === "ready" ? { ...s, status: "running" } : s
        ),
        activeLiveMatch: {
          stageId,
          stageTitle: stage.title,
          roundIndex,
          totalRounds: prev.roundsPerStage,
          sessionId: null,
          isReplayWatch: false,
          seatSlotKeys,
          seatStrategies,
          seed,
          dealerSeat,
          recorded: false,
        },
      }));
    } else {
      set({
        error: null,
        activeLiveMatch: {
          stageId,
          stageTitle: stage.title,
          roundIndex,
          totalRounds: state.roundsPerStage,
          sessionId: null,
          isReplayWatch: true,
          seatSlotKeys,
          seatStrategies,
          seed,
          dealerSeat,
          recorded: true,
        },
      });
    }

    const gs = useGameStore.getState();
    // Skip dice overlay for brisk tournament viewing
    gs.setSkipDiceOverlayNext(true);
    await gs.startSession(payload);
    const updatedGs = useGameStore.getState();
    if (updatedGs.sessionId) {
      updatedGs.setPerspective("god");
      set((prev) => ({
        activeLiveMatch: prev.activeLiveMatch
          ? { ...prev.activeLiveMatch, sessionId: updatedGs.sessionId }
          : null,
      }));
    }
  },

  startOrContinueLiveTournament: async () => {
    const state = get();
    const target = state.stages.find(
      (s) =>
        (s.status === "ready" || s.status === "running") &&
        s.roundRecords.length < state.roundsPerStage
    );
    if (!target) {
      // If everything is completed, watch finals round 0 as replay
      const finals = state.stages[state.stages.length - 1];
      if (finals && finals.entrants.length === 4) {
        await get().startLiveStageRound(finals.stageId, 0, true);
      }
      return;
    }
    await get().startLiveStageRound(target.stageId, target.roundRecords.length, false);
  },

  recordLiveSettlement: (snapshot) => {
    const state = get();
    const live = state.activeLiveMatch;
    if (!live || live.isReplayWatch || live.recorded) return;
    if (live.sessionId && snapshot.session_id !== live.sessionId) return;
    if (snapshot.status !== "finished" || !snapshot.settlement) return;

    const settlement = snapshot.settlement;
    const scoreDeltas: number[] = [0, 1, 2, 3].map((s) =>
      Number(settlement.score_deltas[String(s)] ?? settlement.score_deltas[s as unknown as string] ?? 0)
    );

    const newRecord: StageRoundRecord = {
      roundIndex: live.roundIndex,
      seed: live.seed,
      dealerSeat: live.dealerSeat,
      seatSlotKeys: live.seatSlotKeys,
      seatStrategies: live.seatStrategies,
      scoreDeltas,
      winners: settlement.winners ?? [],
      gangCount: settlement.gang_records?.length ?? 0,
      totalTurns: settlement.total_turns ?? 0,
      isDraw: Boolean(settlement.is_draw),
      source: "live",
    };

    const nextStages = state.stages.map((st) => {
      if (st.stageId !== live.stageId) return st;
      if (st.roundRecords.some((r) => r.roundIndex === live.roundIndex)) return st;
      const records = [...st.roundRecords, newRecord].sort((a, b) => a.roundIndex - b.roundIndex);
      const standings = computeStandings(st.entrants, records);
      const completed = records.length >= state.roundsPerStage;
      return {
        ...st,
        roundRecords: records,
        standings,
        status: completed ? ("completed" as const) : ("running" as const),
      };
    });

    const resolved = resolveDownstreamStages(nextStages, state.roundsPerStage);
    set({
      stages: resolved.stages,
      tournamentStatus: resolved.tournamentStatus,
      activeLiveMatch: { ...live, recorded: true },
    });
  },

  advanceToNextLiveRound: async () => {
    const state = get();
    // Prefer staying in current stage if it still has rounds left
    if (state.activeLiveMatch) {
      const cur = state.stages.find((s) => s.stageId === state.activeLiveMatch?.stageId);
      if (cur && cur.roundRecords.length < state.roundsPerStage) {
        await get().startLiveStageRound(cur.stageId, cur.roundRecords.length, false);
        return true;
      }
    }
    const nextStage = state.stages.find(
      (s) =>
        (s.status === "ready" || s.status === "running") &&
        s.roundRecords.length < state.roundsPerStage
    );
    if (nextStage) {
      await get().startLiveStageRound(nextStage.stageId, nextStage.roundRecords.length, false);
      return true;
    }
    return false;
  },

  fastSimulateStage: async (stageId) => {
    const state = get();
    const stage = state.stages.find((s) => s.stageId === stageId);
    if (!stage || stage.entrants.length < 4) return;
    if (stage.status === "completed") return;

    set({ batchLoadingStageId: stageId, error: null });
    try {
      const res = await api.runBatch({
        rule_id: stage.ruleId,
        rule_overrides: stage.ruleOverrides ?? {},
        seat_strategies: stage.entrants.map((e) => e.strategyId),
        num_rounds: state.roundsPerStage,
        base_seed: state.baseSeed + stage.seedOffset,
        rotate_seats: state.rotateSeats,
        export_report: false,
      });

      const roundResults = res.report.round_results ?? [];
      const records: StageRoundRecord[] = roundResults.map((rr) => {
        const seating = getRoundSeating(stage.entrants, rr.round_index, state.rotateSeats);
        return {
          roundIndex: rr.round_index,
          seed: rr.seed,
          dealerSeat: rr.dealer_seat,
          seatSlotKeys: seating.seatSlotKeys,
          seatStrategies: rr.seat_strategies,
          scoreDeltas: rr.score_deltas,
          winners: rr.winners,
          gangCount: rr.gang_count,
          totalTurns: rr.total_turns,
          isDraw: rr.is_draw,
          source: "batch",
        };
      });

      set((prev) => {
        const nextStages = prev.stages.map((st) => {
          if (st.stageId !== stageId) return st;
          const standings = computeStandings(st.entrants, records);
          return {
            ...st,
            roundRecords: records,
            standings,
            status: "completed" as const,
          };
        });
        const resolved = resolveDownstreamStages(nextStages, prev.roundsPerStage);
        return {
          stages: resolved.stages,
          tournamentStatus: resolved.tournamentStatus,
          batchLoadingStageId: null,
        };
      });
    } catch (err) {
      set({
        batchLoadingStageId: null,
        error: err instanceof Error ? err.message : String(err),
      });
    }
  },

  fastSimulateAll: async () => {
    set({ batchRunningAll: true, error: null });
    try {
      // Loop until no ready/running stages remain (supports multi-tier dependencies)
      for (let guard = 0; guard < 12; guard++) {
        const state = get();
        const readyStage = state.stages.find(
          (s) =>
            (s.status === "ready" || s.status === "running") &&
            s.entrants.length === 4 &&
            s.roundRecords.length < state.roundsPerStage
        );
        if (!readyStage) break;
        await get().fastSimulateStage(readyStage.stageId);
        if (get().error) break;
      }
    } finally {
      set({ batchRunningAll: false, batchLoadingStageId: null });
    }
  },
}));
