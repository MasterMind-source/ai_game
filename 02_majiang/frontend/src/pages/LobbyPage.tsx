import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Bookmark,
  Bot,
  Brain,
  Cpu,
  Eye,
  Gamepad2,
  MessageSquare,
  RotateCcw,
  Save,
  Settings2,
  SlidersHorizontal,
  Trash2,
  Trophy,
  User,
  X,
} from "lucide-react";
import {
  ModelFamilySelector,
  inferFamilyMeta,
  type FamilyOptionItem,
} from "../components/common/ModelFamilySelector";
import { TOURNAMENT_FORMATS } from "../data/tournamentFormats";
import { useGameStore } from "../stores/gameStore";
import { useTournamentStore } from "../stores/tournamentStore";
import type {
  AdvisorEngine,
  AdvisorInitConfig,
  AdvisorTriggerMode,
  ControllerKind,
  PromptMode,
  RuleOptionField,
  SeatSpec,
  StrategyItemMeta,
  UserMatchPreset,
} from "../types/majiang";

const SEAT_DIR = ["南 · 庄家", "东 · 下家", "北 · 对家", "西 · 上家"];
const USER_PRESETS_STORAGE_KEY = "majiang_user_match_presets_v1";
const USER_PRESET_SCHEMA_VERSION = 1 as const;

const VALID_CONTROLLER_KINDS: ReadonlySet<ControllerKind> = new Set([
  "human",
  "scripted_ai",
  "realtime_llm",
]);
const VALID_PROMPT_MODES: ReadonlySet<PromptMode> = new Set(["none", "preset"]);
const VALID_CONTEXT_MODES: ReadonlySet<string> = new Set(["structured_context", "math_assisted"]);
const VALID_ADVISOR_ENGINES: ReadonlySet<AdvisorEngine> = new Set([
  "local_algo",
  "strategy_algo",
  "llm",
  "hybrid",
]);
const VALID_ADVISOR_TRIGGERS: ReadonlySet<AdvisorTriggerMode> = new Set(["always_on", "on_demand"]);

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function asOptionalTrimmedString(v: unknown, maxLen: number): string | null {
  if (typeof v !== "string") return null;
  const trimmed = v.trim();
  return trimmed ? trimmed.slice(0, maxLen) : null;
}

function normalizeAdvisorConfig(raw: unknown): AdvisorInitConfig {
  const def = makeDefaultAdvisorConfig();
  if (!isPlainObject(raw)) return def;
  const engine =
    typeof raw.advisor_engine === "string" &&
    VALID_ADVISOR_ENGINES.has(raw.advisor_engine as AdvisorEngine)
      ? (raw.advisor_engine as AdvisorEngine)
      : def.advisor_engine;
  const promptMode =
    typeof raw.advisor_prompt_mode === "string" &&
    VALID_PROMPT_MODES.has(raw.advisor_prompt_mode as PromptMode)
      ? (raw.advisor_prompt_mode as PromptMode)
      : def.advisor_prompt_mode;
  const triggerMode =
    typeof raw.advisor_trigger_mode === "string" &&
    VALID_ADVISOR_TRIGGERS.has(raw.advisor_trigger_mode as AdvisorTriggerMode)
      ? (raw.advisor_trigger_mode as AdvisorTriggerMode)
      : def.advisor_trigger_mode;
  return {
    decision_advisor: Boolean(raw.decision_advisor),
    advisor_omniscient: Boolean(raw.advisor_omniscient),
    advisor_engine: engine === "strategy_algo" ? "local_algo" : engine,
    advisor_strategy_id: asOptionalTrimmedString(raw.advisor_strategy_id, 128) ?? def.advisor_strategy_id,
    advisor_profile: asOptionalTrimmedString(raw.advisor_profile, 64),
    advisor_prompt_mode: promptMode,
    advisor_preset_id: asOptionalTrimmedString(raw.advisor_preset_id, 64),
    advisor_prompt_override: asOptionalTrimmedString(raw.advisor_prompt_override, 2000),
    advisor_trigger_mode: triggerMode,
    deal_in_warning: Boolean(raw.deal_in_warning),
  };
}

function normalizeSeatsList(rawSeats: unknown): SeatSpec[] | null {
  if (!Array.isArray(rawSeats) || rawSeats.length !== 4) return null;
  const normalized: SeatSpec[] = [];
  const seenSeatIds = new Set<number>();
  let humanCount = 0;

  for (let i = 0; i < 4; i++) {
    const item = rawSeats[i];
    if (!isPlainObject(item)) return null;
    const rawSeatNum = typeof item.seat === "number" && Number.isInteger(item.seat) ? item.seat : i;
    if (rawSeatNum < 0 || rawSeatNum > 3 || seenSeatIds.has(rawSeatNum)) return null;
    seenSeatIds.add(rawSeatNum);

    let kind: ControllerKind =
      typeof item.kind === "string" && VALID_CONTROLLER_KINDS.has(item.kind as ControllerKind)
        ? (item.kind as ControllerKind)
        : "scripted_ai";
    if (kind === "human") {
      humanCount += 1;
      if (humanCount > 1) {
        kind = "scripted_ai";
      }
    }

    const fallbackName = kind === "human" ? "master" : `AI-${rawSeatNum + 1}`;
    const name = asOptionalTrimmedString(item.name, 40) ?? fallbackName;
    const promptMode: PromptMode =
      typeof item.prompt_mode === "string" && VALID_PROMPT_MODES.has(item.prompt_mode as PromptMode)
        ? (item.prompt_mode as PromptMode)
        : "none";
    const contextMode =
      typeof item.context_mode === "string" && VALID_CONTEXT_MODES.has(item.context_mode)
        ? (item.context_mode as SeatSpec["context_mode"])
        : "structured_context";

    const customUtterances = Array.isArray(item.custom_utterances)
      ? item.custom_utterances
          .filter((u): u is string => typeof u === "string" && u.trim().length > 0)
          .map((u) => u.trim().slice(0, 120))
          .slice(0, 50)
      : undefined;
    const cooldownRaw = item.chat_cooldown_turns;
    const cooldown =
      typeof cooldownRaw === "number" && Number.isFinite(cooldownRaw)
        ? Math.max(0, Math.min(20, Math.round(cooldownRaw)))
        : null;

    normalized.push({
      seat: rawSeatNum,
      name,
      kind,
      preset_id: asOptionalTrimmedString(item.preset_id, 64),
      strategy_id: asOptionalTrimmedString(item.strategy_id, 64),
      llm_profile: asOptionalTrimmedString(item.llm_profile, 64),
      prompt_mode: promptMode,
      decision_preset_id: asOptionalTrimmedString(item.decision_preset_id, 64),
      context_mode: contextMode,
      decision_prompt_override: asOptionalTrimmedString(item.decision_prompt_override, 4000),
      chat_enabled: kind === "realtime_llm" ? Boolean(item.chat_enabled) : false,
      ignore_table_chat: Boolean(item.ignore_table_chat),
      persona_id: asOptionalTrimmedString(item.persona_id, 64),
      chat_style_override: asOptionalTrimmedString(item.chat_style_override, 500),
      speech_bank_id: asOptionalTrimmedString(item.speech_bank_id, 64),
      ...(customUtterances && customUtterances.length > 0
        ? { custom_utterances: customUtterances }
        : {}),
      chat_cooldown_turns: cooldown,
    });
  }

  normalized.sort((a, b) => a.seat - b.seat);
  return normalized;
}

function normalizeUserMatchPreset(raw: unknown): UserMatchPreset | null {
  if (!isPlainObject(raw)) return null;
  // Backward-compatible with unversioned v1 data; reject unknown future schema versions
  if (raw.schemaVersion !== undefined && raw.schemaVersion !== USER_PRESET_SCHEMA_VERSION) {
    return null;
  }
  const id = asOptionalTrimmedString(raw.id, 64);
  const name = asOptionalTrimmedString(raw.name, 60);
  if (!id || !name) return null;

  const seats = normalizeSeatsList(raw.seats);
  if (!seats) return null;

  const ruleId = asOptionalTrimmedString(raw.ruleId, 64) ?? "sichuan_blood";
  const ruleOverrides = isPlainObject(raw.ruleOverrides) ? raw.ruleOverrides : {};
  const matchPreset: "human_vs_ai" | "full_ai" =
    raw.matchPreset === "full_ai" || raw.matchPreset === "human_vs_ai"
      ? raw.matchPreset
      : seats.some((s) => s.kind === "human")
        ? "human_vs_ai"
        : "full_ai";
  const delayRaw = typeof raw.delaySeconds === "number" ? raw.delaySeconds : Number(raw.delaySeconds);
  const delaySeconds = Number.isFinite(delayRaw)
    ? Math.max(0, Math.min(10, Math.round(delayRaw * 10) / 10))
    : 0.6;

  return {
    schemaVersion: USER_PRESET_SCHEMA_VERSION,
    id,
    name,
    savedAt: typeof raw.savedAt === "string" ? raw.savedAt.slice(0, 40) : "",
    ruleId,
    ruleOverrides,
    matchPreset,
    delaySeconds,
    startPaused: Boolean(raw.startPaused),
    allowCheats: Boolean(raw.allowCheats),
    advisorConfig: normalizeAdvisorConfig(raw.advisorConfig),
    seats,
  };
}

function loadSavedMatchPresets(): UserMatchPreset[] {
  try {
    const raw = window.localStorage.getItem(USER_PRESETS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const valid: UserMatchPreset[] = [];
    for (const item of parsed) {
      const clean = normalizeUserMatchPreset(item);
      if (clean) valid.push(clean);
      if (valid.length >= 12) break;
    }
    return valid;
  } catch {
    return [];
  }
}

function persistSavedMatchPresets(items: UserMatchPreset[]): void {
  try {
    window.localStorage.setItem(USER_PRESETS_STORAGE_KEY, JSON.stringify(items));
  } catch {
    // ignore storage quota error
  }
}

function makeDefaultAdvisorConfig(): AdvisorInitConfig {
  return {
    decision_advisor: false,
    advisor_omniscient: false,
    advisor_engine: "local_algo",
    advisor_strategy_id: "sichuan_v1:claude_sonnet_5_5",
    advisor_profile: null,
    advisor_prompt_mode: "none",
    advisor_preset_id: null,
    advisor_prompt_override: null,
    advisor_trigger_mode: "on_demand",
    deal_in_warning: false,
  };
}

function makeDefaultSeats(
  mode: "human_vs_ai" | "full_ai",
  aiDefaults?: Record<string, unknown>
): SeatSpec[] {
  const humanName =
    typeof aiDefaults?.default_human_name === "string"
      ? aiDefaults.default_human_name
      : "master";
  const aiNames = Array.isArray(aiDefaults?.default_ai_names)
    ? (aiDefaults.default_ai_names as string[])
    : ["AI-1", "AI-2", "AI-3", "AI-4"];

  const baseAi = (seat: number, name: string): SeatSpec => ({
    seat,
    name,
    kind: "scripted_ai",
    prompt_mode: "none",
    decision_preset_id: null,
    context_mode: "structured_context",
    chat_enabled: false,
    ignore_table_chat: false,
  });

  if (mode === "human_vs_ai") {
    return [
      { seat: 0, name: humanName, kind: "human", chat_enabled: false },
      baseAi(1, aiNames[0] ?? "AI-1"),
      baseAi(2, aiNames[1] ?? "AI-2"),
      baseAi(3, aiNames[2] ?? "AI-3"),
    ];
  }
  return [
    baseAi(0, aiNames[0] ?? "AI-1"),
    baseAi(1, aiNames[1] ?? "AI-2"),
    baseAi(2, aiNames[2] ?? "AI-3"),
    baseAi(3, aiNames[3] ?? "AI-4"),
  ];
}

function getNestedValue(obj: Record<string, unknown>, dottedKey: string): unknown {
  const parts = dottedKey.split(".");
  let cur: unknown = obj;
  for (const p of parts) {
    if (cur && typeof cur === "object" && p in (cur as Record<string, unknown>)) {
      cur = (cur as Record<string, unknown>)[p];
    } else {
      return undefined;
    }
  }
  return cur;
}

function setNestedValue(
  obj: Record<string, unknown>,
  dottedKey: string,
  value: unknown
): Record<string, unknown> {
  const parts = dottedKey.split(".");
  const clone: Record<string, unknown> = structuredClone(obj);
  let cur = clone;
  for (let i = 0; i < parts.length - 1; i++) {
    const p = parts[i];
    if (!cur[p] || typeof cur[p] !== "object") {
      cur[p] = {};
    }
    cur = cur[p] as Record<string, unknown>;
  }
  cur[parts[parts.length - 1]] = value;
  return clone;
}

export const LobbyPage: React.FC = () => {
  const { meta, startSession, setLlmHubOpen, error, clearError } = useGameStore();
  const [matchPreset, setMatchPreset] = useState<"human_vs_ai" | "full_ai">("human_vs_ai");
  const [ruleId, setRuleId] = useState<string>(meta?.default_rule_id ?? "sichuan_blood");
  const [ruleOverrides, setRuleOverrides] = useState<Record<string, unknown>>({});
  const [delaySeconds, setDelaySeconds] = useState<number>(0.6);
  const [startPaused, setStartPaused] = useState<boolean>(false);
  const [allowCheats, setAllowCheats] = useState<boolean>(true);
  const [advisorConfig, setAdvisorConfig] = useState<AdvisorInitConfig>(makeDefaultAdvisorConfig);
  const [seedInput, setSeedInput] = useState<string>("");
  const [seats, setSeats] = useState<SeatSpec[]>(() =>
    makeDefaultSeats("human_vs_ai", meta?.ai_defaults)
  );
  const [seatsCustomized, setSeatsCustomized] = useState<boolean>(false);

  // Saved user match presets ("我的对局预设存档")
  const [savedPresets, setSavedPresets] = useState<UserMatchPreset[]>(loadSavedMatchPresets);
  const [presetNameInput, setPresetNameInput] = useState<string>("");
  const [presetNotice, setPresetNotice] = useState<string | null>(null);
  const noticeTimerRef = useRef<number | null>(null);

  const flashPresetNotice = (text: string, durationMs = 3000) => {
    if (noticeTimerRef.current !== null) {
      window.clearTimeout(noticeTimerRef.current);
    }
    setPresetNotice(text);
    noticeTimerRef.current = window.setTimeout(() => {
      setPresetNotice(null);
      noticeTimerRef.current = null;
    }, durationMs);
  };

  useEffect(() => {
    return () => {
      if (noticeTimerRef.current !== null) {
        window.clearTimeout(noticeTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (meta?.ai_defaults && !seatsCustomized) {
      setSeats(makeDefaultSeats(matchPreset, meta.ai_defaults));
    }
  }, [meta?.ai_defaults, matchPreset, seatsCustomized]);

  const [configOpen, setConfigOpen] = useState<boolean>(false);
  const [drawerTab, setDrawerTab] = useState<"seats" | "rules">("seats");
  const [activeSeatTab, setActiveSeatTab] = useState<number>(0);
  const [launching, setLaunching] = useState<boolean>(false);

  const hasHuman = seats.some((s) => s.kind === "human");
  const llmConnected = Boolean(meta?.llm_status?.connected);
  const configuredProfiles = (meta?.llm_profiles ?? []).filter(
    (p) => !p.is_mock && p.api_key_configured
  );

  const strategyFamilyItems = useMemo<FamilyOptionItem[]>(() => {
    const rawItems: StrategyItemMeta[] =
      meta?.strategy_items && meta.strategy_items.length > 0
        ? meta.strategy_items
        : (meta?.strategies ?? []).map((st) => ({
            strategy_id: st,
            label: st,
            source: "builtin",
          }));
    return rawItems.map((st) => {
      const fb = inferFamilyMeta(st.strategy_id);
      return {
        value: st.strategy_id,
        label: st.model_label || st.label,
        familyId: st.family_id || fb.familyId,
        familyLabel: st.family_label || fb.familyLabel,
        badge: st.tier_note,
      };
    });
  }, [meta?.strategy_items, meta?.strategies]);

  const llmFamilyItems = useMemo<FamilyOptionItem[]>(() => {
    return (meta?.llm_profiles ?? []).map((p) => {
      const fb = inferFamilyMeta(`${p.profile_id} ${p.provider ?? ""} ${p.model}`);
      const isMock = Boolean(p.is_mock);
      const badge = isMock
        ? "离线Mock"
        : p.api_key_configured
          ? `${p.profile_id} · 已就绪`
          : `${p.profile_id} · 未配Key`;
      return {
        value: p.profile_id,
        label: p.display_model || p.model,
        familyId: p.family_id || (isMock ? "mock" : fb.familyId),
        familyLabel: p.family_label || (isMock ? "离线模拟" : fb.familyLabel),
        badge,
      };
    });
  }, [meta?.llm_profiles]);

  const realLlmFamilyItems = useMemo(
    () => llmFamilyItems.filter((x) => x.familyId !== "mock"),
    [llmFamilyItems]
  );

  const activeRuleMeta = (meta?.rules ?? []).find((r) => r.rule_id === ruleId);
  const optionGroups = meta?.rule_option_schemas?.[ruleId] ?? [];

  const overrideCount = useMemo(() => {
    let count = 0;
    for (const g of optionGroups) {
      for (const f of g.fields) {
        const val = getNestedValue(ruleOverrides, f.key);
        if (val !== undefined && val !== f.default) {
          count += 1;
        }
      }
    }
    return count;
  }, [optionGroups, ruleOverrides]);

  const applyPreset = (mode: "human_vs_ai" | "full_ai") => {
    setMatchPreset(mode);
    setSeatsCustomized(false);
    setSeats(makeDefaultSeats(mode, meta?.ai_defaults));
    if (mode === "human_vs_ai") {
      setAllowCheats(true);
      setStartPaused(false);
      setDelaySeconds(0.5);
    } else {
      setAllowCheats(false);
      setDelaySeconds(0.8);
    }
  };

  const handleSaveUserPreset = () => {
    const cleanName = presetNameInput.trim() || `我的配置 ${savedPresets.length + 1}`;
    const item: UserMatchPreset = {
      schemaVersion: USER_PRESET_SCHEMA_VERSION,
      id: `${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
      name: cleanName,
      savedAt: new Date().toLocaleString("zh-CN", { hour12: false }),
      ruleId,
      ruleOverrides: structuredClone(ruleOverrides),
      matchPreset,
      delaySeconds,
      startPaused,
      allowCheats,
      advisorConfig: { ...advisorConfig },
      seats: structuredClone(seats),
    };
    const next = [item, ...savedPresets].slice(0, 12);
    setSavedPresets(next);
    persistSavedMatchPresets(next);
    setPresetNameInput("");
    flashPresetNotice(`已保存预设「${cleanName}」`);
  };

  const handleLoadUserPreset = (preset: UserMatchPreset) => {
    const degradations: string[] = [];
    let resolvedRuleId = preset.ruleId;
    let resolvedRuleOverrides = structuredClone(preset.ruleOverrides ?? {});
    const resolvedAdvisor: AdvisorInitConfig = {
      ...makeDefaultAdvisorConfig(),
      ...(preset.advisorConfig ?? {}),
    };
    let resolvedSeats: SeatSpec[] = structuredClone(preset.seats);

    if (meta) {
      const validRuleIds = new Set(meta.rules.map((r) => r.rule_id));
      const validStrategies = new Set(meta.strategies);
      const validProfiles = new Set(meta.llm_profiles.map((p) => p.profile_id));
      const validDecisionPresets = new Set((meta.decision_presets ?? []).map((p) => p.preset_id));
      const validAdvisorPresets = new Set((meta.advisor_presets ?? []).map((p) => p.preset_id));
      const validAiPresets = new Set((meta.ai_presets ?? []).map((p) => p.preset_id));
      const validPersonas = new Set(meta.personas.map((p) => p.persona_id));
      const validSpeechBanks = new Set((meta.speech_banks ?? []).map((b) => b.bank_id));

      if (!validRuleIds.has(resolvedRuleId)) {
        const fallbackRule = meta.default_rule_id || meta.rules[0]?.rule_id || "sichuan_blood";
        degradations.push(`玩法「${resolvedRuleId}」已不存在，已回退为 ${fallbackRule}`);
        resolvedRuleId = fallbackRule;
        resolvedRuleOverrides = {};
      }

      const fallbackLlmProfile = configuredProfiles[0]?.profile_id ?? "mock_demo";
      resolvedSeats = resolvedSeats.map((seat) => {
        const nextSeat = { ...seat };
        if (nextSeat.preset_id && !validAiPresets.has(nextSeat.preset_id)) {
          degradations.push(`${nextSeat.name} 席位预设「${nextSeat.preset_id}」已失效，已清除`);
          nextSeat.preset_id = null;
        }
        if (nextSeat.strategy_id && !validStrategies.has(nextSeat.strategy_id)) {
          degradations.push(`${nextSeat.name} 策略「${nextSeat.strategy_id}」已不存在，已回退默认策略`);
          nextSeat.strategy_id = null;
        }
        if (nextSeat.llm_profile && !validProfiles.has(nextSeat.llm_profile)) {
          degradations.push(
            `${nextSeat.name} 模型配置「${nextSeat.llm_profile}」已不存在，已回退为 ${fallbackLlmProfile}`
          );
          nextSeat.llm_profile = fallbackLlmProfile;
        }
        if (nextSeat.decision_preset_id && !validDecisionPresets.has(nextSeat.decision_preset_id)) {
          degradations.push(
            `${nextSeat.name} 决策提示词「${nextSeat.decision_preset_id}」已不存在，已回退无预设`
          );
          nextSeat.decision_preset_id = null;
          if (nextSeat.prompt_mode === "preset" && !nextSeat.decision_prompt_override) {
            nextSeat.prompt_mode = "none";
          }
        }
        if (nextSeat.persona_id && !validPersonas.has(nextSeat.persona_id)) {
          nextSeat.persona_id = null;
        }
        if (nextSeat.speech_bank_id && !validSpeechBanks.has(nextSeat.speech_bank_id)) {
          nextSeat.speech_bank_id = null;
        }
        if (nextSeat.kind !== "realtime_llm") {
          nextSeat.chat_enabled = false;
        }
        return nextSeat;
      });

      if (resolvedAdvisor.advisor_profile && !validProfiles.has(resolvedAdvisor.advisor_profile)) {
        const advFallback = configuredProfiles[0]?.profile_id ?? null;
        degradations.push(
          `军师模型「${resolvedAdvisor.advisor_profile}」已不存在，已回退${advFallback ? `为 ${advFallback}` : "本地算法"}`
        );
        resolvedAdvisor.advisor_profile = advFallback;
        if (!advFallback && resolvedAdvisor.advisor_engine !== "local_algo") {
          resolvedAdvisor.advisor_engine = "local_algo";
        }
      }
      if (
        resolvedAdvisor.advisor_preset_id &&
        !validAdvisorPresets.has(resolvedAdvisor.advisor_preset_id)
      ) {
        degradations.push(`军师提示词「${resolvedAdvisor.advisor_preset_id}」已不存在，已回退无预设`);
        resolvedAdvisor.advisor_preset_id = null;
        if (
          resolvedAdvisor.advisor_prompt_mode === "preset" &&
          !resolvedAdvisor.advisor_prompt_override
        ) {
          resolvedAdvisor.advisor_prompt_mode = "none";
        }
      }
    }

    setRuleId(resolvedRuleId);
    setRuleOverrides(resolvedRuleOverrides);
    setMatchPreset(preset.matchPreset);
    setDelaySeconds(preset.delaySeconds);
    setStartPaused(preset.startPaused);
    setAllowCheats(preset.allowCheats);
    setAdvisorConfig(resolvedAdvisor);
    setSeats(resolvedSeats);
    setSeatsCustomized(true);

    if (degradations.length > 0) {
      flashPresetNotice(
        `已加载预设「${preset.name}」（部分失效项已自动回退：${degradations.slice(0, 3).join("；")}${degradations.length > 3 ? ` 等 ${degradations.length} 项` : ""}）`,
        5500
      );
    } else {
      flashPresetNotice(`已加载预设「${preset.name}」`);
    }
  };

  const handleDeleteUserPreset = (id: string) => {
    const next = savedPresets.filter((p) => p.id !== id);
    setSavedPresets(next);
    persistSavedMatchPresets(next);
  };

  const updateSeat = (index: number, patch: Partial<SeatSpec>) => {
    setSeatsCustomized(true);
    setSeats((prev) =>
      prev.map((s, idx) => {
        if (idx !== index) return s;
        const next = { ...s, ...patch };
        if (next.kind !== "realtime_llm") {
          next.chat_enabled = false;
        }
        if (
          patch.kind === "realtime_llm" &&
          !next.llm_profile &&
          configuredProfiles.length > 0
        ) {
          next.llm_profile = configuredProfiles[0].profile_id;
        }
        if (next.kind === "human" && !patch.name) {
          const defaultHuman =
            typeof meta?.ai_defaults?.default_human_name === "string"
              ? meta.ai_defaults.default_human_name
              : "master";
          next.name = defaultHuman;
        }
        return next;
      })
    );
  };

  const getOptionValue = (field: RuleOptionField) => {
    const overridden = getNestedValue(ruleOverrides, field.key);
    if (overridden !== undefined) return overridden;
    const fromRule = activeRuleMeta?.options
      ? getNestedValue(activeRuleMeta.options, field.key)
      : undefined;
    return fromRule !== undefined ? fromRule : field.default;
  };

  const isFieldDisabled = (field: RuleOptionField) => {
    if (!field.depends_on) return false;
    const depField = optionGroups
      .flatMap((g) => g.fields)
      .find((f) => f.key === field.depends_on);
    const depVal = depField
      ? getOptionValue(depField)
      : getNestedValue(ruleOverrides, field.depends_on);
    return !Boolean(depVal);
  };

  const handleLaunch = async () => {
    setLaunching(true);
    clearError();
    try {
      useTournamentStore.getState().clearActiveLiveMatch();
      const parsedSeed = seedInput.trim() ? Number(seedInput.trim()) : null;
      await startSession({
        rule_id: ruleId,
        rule_overrides: ruleOverrides,
        pace_mode: "slow",
        delay_seconds: delaySeconds,
        start_paused: hasHuman ? false : startPaused,
        allow_cheats: hasHuman ? allowCheats : false,
        advisor_config: hasHuman && allowCheats ? advisorConfig : null,
        seats,
        seed: Number.isFinite(parsedSeed) ? parsedSeed : null,
        dealer_seat: 0,
        save_replay: true,
      });
    } finally {
      setLaunching(false);
    }
  };

  const seatRoleSummary = (s: SeatSpec) => {
    if (s.kind === "human") return "本地手操";
    if (s.preset_id) return `预设 · ${s.preset_id}`;
    if (s.kind === "scripted_ai") {
      return s.strategy_id ? `策略 · ${s.strategy_id}` : "默认策略 AI";
    }
    const base = s.llm_profile ? `${s.llm_profile}` : "默认实时LLM";
    const pTag = s.prompt_mode === "preset" ? "预设词" : "裸打";
    const cTag = s.chat_enabled ? "发言开" : s.ignore_table_chat ? "静默屏蔽" : "静默";
    return `${base} · ${pTag} · ${cTag}`;
  };

  const editingSeat = seats[activeSeatTab];

  return (
    <div className="hall-backdrop relative flex flex-1 flex-col items-center justify-center px-4 py-6 overflow-hidden">
      <div className="pointer-events-none absolute inset-5 border border-[#c9a96e]/35" />
      <div className="pointer-events-none absolute inset-7 border border-[#c9a96e]/20" />

      <div className="relative z-10 w-full max-w-3xl space-y-5">
        {/* Title Plaque */}
        <div className="flex flex-col items-center text-center">
          <div className="gilt-panel border-y-2 border-y-[#c79a4b] px-10 py-4 rounded-[4px]">
            <div className="text-[11px] font-bold tracking-[0.45em] text-[#9a6b25]">
              AI MAHJONG PARLOR
            </div>
            <h1 className="mt-1 text-3xl sm:text-4xl font-black tracking-[0.22em] text-[#2c1f14]">
              master_雀 弈 坊
            </h1>
            <div className="mt-1.5 text-xs font-semibold tracking-[0.18em] text-[#1b6e4e]">
              {activeRuleMeta?.display_name ?? "四川血战到底（108张万条筒）"}
            </div>
          </div>
        </div>

        {error && (
          <div className="rounded-[3px] border border-[#dc2626]/50 bg-[#fef2f2] px-4 py-2.5 text-center text-xs font-semibold text-[#b91c1c] shadow-sm">
            {error}
          </div>
        )}

        {/* AI Connectivity Status Bar with direct Model Hub entry */}
        {meta && (
          <div
            className={`flex flex-wrap items-center justify-between gap-2.5 rounded-[4px] border px-4 py-2.5 text-xs shadow-sm ${
              llmConnected
                ? "border-[#1b8a5a]/40 bg-[#edf9f2] text-[#14532d]"
                : "border-[#d99b38]/45 bg-[#fef8e8] text-[#784b0f]"
            }`}
          >
            <div className="flex items-center gap-2">
              {llmConnected ? (
                <Cpu className="h-4 w-4 shrink-0 text-[#15803d]" />
              ) : (
                <AlertTriangle className="h-4 w-4 shrink-0 text-[#d97706]" />
              )}
              <span>
                {llmConnected ? (
                  <>
                    <strong className="text-[#146443]">大模型 AI 已就绪：</strong>
                    可用配置{" "}
                    <code className="rounded bg-white/80 px-1 py-0.5 font-mono text-[#1b6e4e] border border-[#bbf7d0]">
                      {meta.llm_status?.configured_profiles.join(" / ")}
                    </code>
                    （新开局默认中性策略不消耗 Token，可按席位或军师按需启用）
                  </>
                ) : (
                  <>
                    <strong className="text-[#9a5b0c]">当前未接入外部大模型 AI：</strong>
                    默认由本地规则与牌效算法运行，点击右侧接入 API 或导入本机 .env 即刻启用。
                  </>
                )}
              </span>
            </div>
            <button
              type="button"
              onClick={() => setLlmHubOpen(true)}
              className="inline-flex items-center gap-1 rounded-[3px] border border-[#c79a4b] bg-white px-2.5 py-1 text-[11px] font-bold text-[#7c4f12] hover:bg-[#fdf3dc] cursor-pointer shadow-xs"
            >
              <Cpu className="h-3.5 w-3.5" />
              AI 模型接入中心
            </button>
          </div>
        )}

        {/* Tournament Formats Shortcut Strip */}
        <div className="gilt-panel rounded-[5px] p-4 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Trophy className="h-4 w-4 text-[#c98817]" />
              <span className="text-xs font-black tracking-wider text-[#2c1f14]">
                赛制锦标赛 · 快捷开赛（NBA 季后赛视觉对阵图 + 可调速慢模拟观战）
              </span>
            </div>
            <button
              type="button"
              onClick={() => useGameStore.getState().setTab("tournament")}
              className="text-[11px] font-black text-[#1b6e4e] hover:underline cursor-pointer"
            >
              进入完整锦标赛中心 →
            </button>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
            {TOURNAMENT_FORMATS.map((fmt) => (
              <button
                key={fmt.id}
                type="button"
                onClick={() => {
                  useTournamentStore.getState().selectFormat(fmt.id);
                  useGameStore.getState().setTab("tournament");
                }}
                className="group rounded-[4px] border border-[#dcc9a8] bg-[#fffdf8] px-2.5 py-2 text-left hover:border-[#1b6e4e] hover:bg-[#eefaf3] transition cursor-pointer"
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="rounded bg-[#f2e8d5] px-1.5 py-0.2 font-mono text-[10px] font-black text-[#6d583e] group-hover:bg-[#1b6e4e] group-hover:text-white transition">
                    {fmt.code}
                  </span>
                  <span className="truncate text-[9px] font-bold text-[#8a6a3d]">
                    {fmt.tag}
                  </span>
                </div>
                <div className="mt-1 truncate text-xs font-black text-[#2a1f14]">
                  {fmt.shortName}
                </div>
              </button>
            ))}
          </div>
        </div>

        {/* Main Compact Selection Box */}
        <div className="gilt-panel p-5 space-y-5 rounded-[5px]">
          {/* Row 1: Gameplay & Match Mode */}
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-[11px] font-bold tracking-widest text-[#7c6448]">
                <span>玩法装配</span>
                {optionGroups.length > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      setDrawerTab("rules");
                      setConfigOpen(true);
                    }}
                    className="inline-flex items-center gap-1 font-bold text-[#1b6e4e] hover:text-[#124d36] cursor-pointer"
                  >
                    <SlidersHorizontal className="h-3 w-3" />
                    细项装配{overrideCount > 0 ? ` (${overrideCount})` : ""}
                  </button>
                )}
              </div>
              <div className="grid grid-cols-2 gap-1.5">
                {(meta?.rules ?? [
                  { rule_id: "sichuan_blood", display_name: "四川血战到底", is_default: true },
                  { rule_id: "standard_simple", display_name: "大众推倒胡", is_default: false },
                ]).map((r) => {
                  const active = ruleId === r.rule_id;
                  const shortName = r.display_name.split("（")[0];
                  return (
                    <button
                      key={r.rule_id}
                      type="button"
                      onClick={() => {
                        setRuleId(r.rule_id);
                        setRuleOverrides({});
                      }}
                      className={`rounded-[3px] border px-3 py-2.5 text-xs font-bold tracking-wider transition cursor-pointer ${
                        active
                          ? "border-[#155d41] bg-[#1b6e4e] text-[#fffdf7] shadow-sm"
                          : "border-[#dac7a5] bg-white text-[#5c4934] hover:border-[#b8832a] hover:bg-[#fdf8ee]"
                      }`}
                    >
                      {shortName}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="space-y-1.5">
              <div className="text-[11px] font-bold tracking-widest text-[#7c6448]">对局模式</div>
              <div className="grid grid-cols-2 gap-1.5">
                <button
                  type="button"
                  onClick={() => applyPreset("human_vs_ai")}
                  className={`inline-flex items-center justify-center gap-1.5 rounded-[3px] border px-3 py-2.5 text-xs font-bold tracking-wider transition cursor-pointer ${
                    matchPreset === "human_vs_ai"
                      ? "border-[#155d41] bg-[#1b6e4e] text-[#fffdf7] shadow-sm"
                      : "border-[#dac7a5] bg-white text-[#5c4934] hover:border-[#b8832a] hover:bg-[#fdf8ee]"
                  }`}
                >
                  <Gamepad2 className="h-3.5 w-3.5" />
                  单人 + 3 AI
                </button>
                <button
                  type="button"
                  onClick={() => applyPreset("full_ai")}
                  className={`inline-flex items-center justify-center gap-1.5 rounded-[3px] border px-3 py-2.5 text-xs font-bold tracking-wider transition cursor-pointer ${
                    matchPreset === "full_ai"
                      ? "border-[#155d41] bg-[#1b6e4e] text-[#fffdf7] shadow-sm"
                      : "border-[#dac7a5] bg-white text-[#5c4934] hover:border-[#b8832a] hover:bg-[#fdf8ee]"
                  }`}
                >
                  <Bot className="h-3.5 w-3.5" />
                  4 AI 慢模拟
                </button>
              </div>
            </div>
          </div>

          {/* Row 2: 4 Compact Neutral Seat Plaques */}
          <div className="space-y-2">
            <div className="flex items-center justify-between text-[11px] font-bold tracking-widest text-[#7c6448]">
              <span>四方牌座（默认中性设置，点击任意席位配置模型/提示词/发言干扰）</span>
              <button
                type="button"
                onClick={() => {
                  setDrawerTab("seats");
                  setConfigOpen(true);
                }}
                className="inline-flex items-center gap-1 font-bold text-[#9a6318] hover:text-[#6e450e] cursor-pointer"
              >
                <Settings2 className="h-3.5 w-3.5" />
                席位配置
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {seats.map((s, idx) => (
                <button
                  key={s.seat}
                  type="button"
                  onClick={() => {
                    setActiveSeatTab(idx);
                    setDrawerTab("seats");
                    setConfigOpen(true);
                  }}
                  className={`group rounded-[4px] border p-2.5 text-left transition cursor-pointer shadow-xs ${
                    s.kind === "human"
                      ? "border-[#c79a4b] bg-[#fef7e4] hover:border-[#b07d24]"
                      : s.kind === "realtime_llm"
                        ? "border-[#1b8a5a]/50 bg-[#edf9f2] hover:border-[#15803d]"
                        : "border-[#dac7a5] bg-white hover:border-[#b8832a] hover:bg-[#fdf8ee]"
                  }`}
                >
                  <div className="flex items-center justify-between text-[10px] font-semibold text-[#826c50]">
                    <span>{SEAT_DIR[idx]}</span>
                    {s.kind === "human" ? (
                      <User className="h-3 w-3 text-[#b87b1e]" />
                    ) : s.chat_enabled ? (
                      <MessageSquare className="h-3 w-3 text-[#1b6e4e]" />
                    ) : (
                      <Bot className="h-3 w-3 text-[#8e785a]" />
                    )}
                  </div>
                  <div className="mt-1 truncate text-sm font-black text-[#2a1f14] group-hover:text-[#1b6e4e]">
                    {s.name}
                  </div>
                  <div className="mt-0.5 truncate text-[10px] font-medium text-[#6e5a42]">
                    {seatRoleSummary(s)}
                  </div>
                </button>
              ))}
            </div>
          </div>

          {/* Row 3: Quick Inline Bar + Optional Initial AI Advisor Mode */}
          <div className="space-y-3 border-t border-[#e2d3b8] pt-3.5 text-xs text-[#4a3928]">
            <div className="flex flex-wrap items-center justify-between gap-4">
              {hasHuman ? (
                <label className="inline-flex items-center gap-2 cursor-pointer font-bold text-[#8a5713]">
                  <input
                    type="checkbox"
                    checked={allowCheats}
                    onChange={(e) => setAllowCheats(e.target.checked)}
                    className="accent-[#c82323]"
                  />
                  <Eye className="h-3.5 w-3.5" />
                  <span>开启人工作弊与 AI 军师</span>
                </label>
              ) : (
                <label className="inline-flex items-center gap-2 cursor-pointer font-semibold">
                  <input
                    type="checkbox"
                    checked={startPaused}
                    onChange={(e) => setStartPaused(e.target.checked)}
                    className="accent-[#1b6e4e]"
                  />
                  <span>暂停起步（单步观战）</span>
                </label>
              )}

              <div className="flex items-center gap-2">
                <span className="font-semibold text-[#7c6448]">步速</span>
                <input
                  type="range"
                  min={0.1}
                  max={2.5}
                  step={0.1}
                  value={delaySeconds}
                  onChange={(e) => setDelaySeconds(Number(e.target.value))}
                  className="w-24 accent-[#1b6e4e]"
                />
                <span className="w-8 font-mono font-bold text-[#1b6e4e]">{delaySeconds.toFixed(1)}s</span>
              </div>

              <div className="flex items-center gap-1.5">
                <span className="font-semibold text-[#7c6448]">Seed</span>
                <input
                  type="number"
                  placeholder="随机"
                  value={seedInput}
                  onChange={(e) => setSeedInput(e.target.value)}
                  className="w-20 rounded-[3px] border border-[#d6c29f] bg-white px-2 py-0.5 font-mono text-xs text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                />
              </div>
            </div>

            {hasHuman && allowCheats && (
              <div className="space-y-2 rounded-[3px] border border-[#e0cfa9] bg-[#faf4e8] px-3 py-2.5 text-[11px]">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1 font-bold text-[#8a5713]">
                    <Brain className="h-3.5 w-3.5" />
                    军师默认模式（二级家族选择）
                  </span>
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="inline-flex rounded-[3px] border border-[#d6c29f] bg-white p-0.5">
                      <button
                        type="button"
                        onClick={() =>
                          setAdvisorConfig((prev) => ({
                            ...prev,
                            advisor_engine: "local_algo",
                          }))
                        }
                        className={`rounded-[2px] px-2 py-0.5 text-[11px] font-bold cursor-pointer ${
                          advisorConfig.advisor_engine === "local_algo" ||
                          advisorConfig.advisor_engine === "strategy_algo"
                            ? "bg-[#1b6e4e] text-white"
                            : "text-[#5c4934]"
                        }`}
                      >
                        策略算法（零延迟）
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setAdvisorConfig((prev) => ({
                            ...prev,
                            advisor_engine: prev.advisor_engine === "llm" ? "llm" : "hybrid",
                            advisor_profile:
                              prev.advisor_profile || configuredProfiles[0]?.profile_id || null,
                          }))
                        }
                        className={`rounded-[2px] px-2 py-0.5 text-[11px] font-bold cursor-pointer ${
                          advisorConfig.advisor_engine === "llm" ||
                          advisorConfig.advisor_engine === "hybrid"
                            ? "bg-[#1b6e4e] text-white"
                            : "text-[#5c4934]"
                        }`}
                      >
                        实时大模型
                      </button>
                    </div>

                    <select
                      value={advisorConfig.advisor_trigger_mode}
                      onChange={(e) =>
                        setAdvisorConfig((prev) => ({
                          ...prev,
                          advisor_trigger_mode: e.target.value as AdvisorTriggerMode,
                          decision_advisor:
                            e.target.value === "always_on" ? true : prev.decision_advisor,
                        }))
                      }
                      className="rounded-[3px] border border-[#d6c29f] bg-white px-2 py-1 text-[#2a1f14]"
                    >
                      <option value="on_demand">按需请教</option>
                      <option value="always_on">每步自动提示</option>
                    </select>

                    <label className="inline-flex items-center gap-1 font-bold text-[#b91c1c] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={Boolean(advisorConfig.deal_in_warning)}
                        onChange={(e) =>
                          setAdvisorConfig((prev) => ({
                            ...prev,
                            deal_in_warning: e.target.checked,
                          }))
                        }
                        className="accent-[#dc2626]"
                      />
                      点炮提醒
                    </label>
                  </div>
                </div>

                {advisorConfig.advisor_engine === "local_algo" ||
                advisorConfig.advisor_engine === "strategy_algo" ? (
                  <ModelFamilySelector
                    items={strategyFamilyItems}
                    value={advisorConfig.advisor_strategy_id ?? "sichuan_v1:claude_sonnet_5_5"}
                    onChange={(val) =>
                      setAdvisorConfig((prev) => ({
                        ...prev,
                        advisor_strategy_id: val || null,
                      }))
                    }
                    familyAriaLabel="选择军师策略家族"
                    itemAriaLabel="选择具体军师策略"
                  />
                ) : (
                  <div className="space-y-1.5">
                    <ModelFamilySelector
                      items={realLlmFamilyItems}
                      value={advisorConfig.advisor_profile ?? ""}
                      onChange={(val) =>
                        setAdvisorConfig((prev) => ({
                          ...prev,
                          advisor_profile: val || null,
                        }))
                      }
                      emptyOptionLabel="自动选用已接入模型"
                      familyAriaLabel="选择实时军师模型家族"
                      itemAriaLabel="选择具体实时军师模型"
                    />
                    <label className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-[#5c4934] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={advisorConfig.advisor_engine === "hybrid"}
                        onChange={(e) =>
                          setAdvisorConfig((prev) => ({
                            ...prev,
                            advisor_engine: e.target.checked ? "hybrid" : "llm",
                          }))
                        }
                        className="accent-[#1b6e4e]"
                      />
                      附带策略算法参考（混合解牌，更稳更准）
                    </label>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Row 4: "我的对局预设存档" (Save / One-Click Load / Delete) */}
          <div className="space-y-2 border-t border-[#e2d3b8] pt-3.5 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-[11px] font-bold tracking-wider text-[#7c6448]">
                <Bookmark className="h-3.5 w-3.5 text-[#b87b1e]" />
                我的对局预设存档（保存玩法细项 + 4 席位 + 军师模式）
              </span>
              <div className="flex items-center gap-1.5">
                <input
                  placeholder="输入预设名（如：ww心理战局）"
                  value={presetNameInput}
                  onChange={(e) => setPresetNameInput(e.target.value)}
                  className="w-44 rounded-[3px] border border-[#d6c29f] bg-white px-2 py-1 text-[11px] text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                />
                <button
                  type="button"
                  onClick={handleSaveUserPreset}
                  className="inline-flex items-center gap-1 rounded-[3px] border border-[#c79a4b] bg-[#fdf3dc] px-2.5 py-1 text-[11px] font-bold text-[#8a5713] hover:bg-[#fae7be] cursor-pointer"
                >
                  <Save className="h-3 w-3" />
                  存为预设
                </button>
              </div>
            </div>

            {presetNotice && (
              <div className="text-[11px] font-bold text-[#15803d]">{presetNotice}</div>
            )}

            {savedPresets.length > 0 ? (
              <div className="flex flex-wrap gap-1.5">
                {savedPresets.map((item) => (
                  <div
                    key={item.id}
                    className="inline-flex items-center gap-1 rounded-[3px] border border-[#dac7a5] bg-[#faf4e8] pl-2.5 pr-1 py-1 text-[11px]"
                  >
                    <button
                      type="button"
                      onClick={() => handleLoadUserPreset(item)}
                      title={`一键加载 · 保存于 ${item.savedAt}`}
                      className="font-bold text-[#2a1f14] hover:text-[#1b6e4e] cursor-pointer"
                    >
                      {item.name}
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteUserPreset(item.id)}
                      title="删除此预设"
                      className="p-0.5 text-[#8e785a] hover:text-[#dc2626] cursor-pointer"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-[11px] text-[#8a7558]">
                暂无存档：调整好规则细项、AI 席位与军师模式后点击「存为预设」，下次可一键复现。
              </div>
            )}
          </div>
        </div>

        {/* Center Cinnabar Seal Start Button */}
        <div className="flex justify-center">
          <button
            type="button"
            disabled={launching}
            onClick={handleLaunch}
            className="seal-button min-w-[230px] rounded-[4px] px-10 py-3.5 text-base font-black tracking-[0.35em] text-[#fffdf7] transition active:translate-y-0.5 disabled:opacity-50 cursor-pointer"
          >
            {launching ? "入 座 中…" : hasHuman ? "开 始 打 牌" : "开 始 观 战"}
          </button>
        </div>
      </div>

      {/* Right Slide-Over Dual-Tab Configuration Drawer */}
      {configOpen && (
        <div className="fixed inset-0 z-50 flex justify-end bg-[#2b2118]/35 backdrop-blur-[2px]">
          <div className="flex h-full w-full max-w-lg flex-col border-l border-[#d4be96] bg-[#fffcf6] shadow-2xl">
            <div className="flex items-center justify-between border-b border-[#e2d3b8] bg-[#faf4e8] px-5 py-3">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setDrawerTab("seats")}
                  className={`rounded-[3px] border px-3 py-1 text-xs font-bold transition cursor-pointer ${
                    drawerTab === "seats"
                      ? "border-[#c79a4b] bg-[#fdf3dc] text-[#8a5713]"
                      : "border-transparent text-[#7c6448] hover:text-[#2a1f14]"
                  }`}
                >
                  席位与 AI 插槽
                </button>
                {optionGroups.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setDrawerTab("rules")}
                    className={`rounded-[3px] border px-3 py-1 text-xs font-bold transition cursor-pointer ${
                      drawerTab === "rules"
                        ? "border-[#155d41] bg-[#1b6e4e] text-white"
                        : "border-transparent text-[#7c6448] hover:text-[#2a1f14]"
                    }`}
                  >
                    规则细项装配{overrideCount > 0 ? ` (${overrideCount})` : ""}
                  </button>
                )}
              </div>
              <button
                type="button"
                onClick={() => setConfigOpen(false)}
                className="p-1 text-[#7c6448] hover:text-[#2a1f14] cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {drawerTab === "seats" ? (
              <>
                <div className="grid grid-cols-4 border-b border-[#e2d3b8] bg-[#faf4e8]/60">
                  {seats.map((s, idx) => (
                    <button
                      key={s.seat}
                      type="button"
                      onClick={() => setActiveSeatTab(idx)}
                      className={`py-2 text-xs font-bold transition cursor-pointer ${
                        activeSeatTab === idx
                          ? "border-b-2 border-[#1b6e4e] bg-white text-[#1b6e4e]"
                          : "text-[#7c6448] hover:text-[#2a1f14]"
                      }`}
                    >
                      Seat {s.seat}
                    </button>
                  ))}
                </div>

                <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
                  <div className="flex items-center justify-between text-[11px] text-[#7c6448]">
                    <span>
                      当前席位：<strong className="text-[#2a1f14]">{SEAT_DIR[activeSeatTab]}</strong>
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        updateSeat(activeSeatTab, {
                          preset_id: null,
                          strategy_id: null,
                          llm_profile: null,
                          prompt_mode: "none",
                          decision_preset_id: null,
                          context_mode: "structured_context",
                          decision_prompt_override: null,
                          chat_enabled: false,
                          ignore_table_chat: false,
                          persona_id: null,
                          chat_style_override: null,
                          speech_bank_id: null,
                          custom_utterances: [],
                          chat_cooldown_turns: null,
                        })
                      }
                      className="inline-flex items-center gap-1 font-semibold text-[#826c50] hover:text-[#9a6318] cursor-pointer"
                    >
                      <RotateCcw className="h-3 w-3" />
                      重置为默认
                    </button>
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <label className="block space-y-1">
                      <span className="font-semibold text-[#5c4934]">席位昵称</span>
                      <input
                        value={editingSeat.name}
                        onChange={(e) => updateSeat(activeSeatTab, { name: e.target.value })}
                        className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                      />
                    </label>

                    <label className="block space-y-1">
                      <span className="font-semibold text-[#5c4934]">控制类型</span>
                      <select
                        value={editingSeat.kind}
                        onChange={(e) =>
                          updateSeat(activeSeatTab, { kind: e.target.value as ControllerKind })
                        }
                        className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 text-[#2a1f14]"
                      >
                        <option value="human">本地人工玩家</option>
                        <option value="scripted_ai">提前编写策略 AI（离线静默）</option>
                        <option value="realtime_llm">实时 LLM 决策 AI</option>
                      </select>
                    </label>
                  </div>

                  {editingSeat.kind !== "human" && (
                    <label className="block space-y-1">
                      <span className="font-semibold text-[#5c4934]">
                        外部命名预设（configs/ai_presets/*.yaml，默认无预设）
                      </span>
                      <select
                        value={editingSeat.preset_id ?? ""}
                        onChange={(e) =>
                          updateSeat(activeSeatTab, {
                            preset_id: e.target.value || null,
                          })
                        }
                        className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 text-[#2a1f14]"
                      >
                        <option value="">无预设（跟随默认设置）</option>
                        {(meta?.ai_presets ?? []).map((p) => (
                          <option key={p.preset_id} value={p.preset_id}>
                            {p.name} ({p.preset_id})
                          </option>
                        ))}
                      </select>
                    </label>
                  )}

                  {editingSeat.kind === "scripted_ai" && (
                    <div className="space-y-1.5">
                      <span className="block font-semibold text-[#5c4934]">
                        策略脚本（先选家族 → 再选具体模型，留空用默认）
                      </span>
                      <ModelFamilySelector
                        items={strategyFamilyItems}
                        value={editingSeat.strategy_id ?? ""}
                        onChange={(val) =>
                          updateSeat(activeSeatTab, {
                            strategy_id: val || null,
                          })
                        }
                        emptyOptionLabel="默认策略 (ai_defaults.yaml)"
                        familyAriaLabel="选择席位策略家族"
                        itemAriaLabel="选择席位具体策略"
                      />
                    </div>
                  )}

                  {editingSeat.kind === "realtime_llm" && (
                    <>
                      {/* Model Profile */}
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-[#5c4934]">
                            实时模型配置（先选家族 → 再选具体模型）
                          </span>
                          <button
                            type="button"
                            onClick={() => setLlmHubOpen(true)}
                            className="inline-flex items-center gap-1 text-[11px] font-bold text-[#1b6e4e] hover:text-[#124d36] cursor-pointer"
                          >
                            <Cpu className="h-3 w-3" />
                            管理 / 测通模型
                          </button>
                        </div>
                        <ModelFamilySelector
                          items={llmFamilyItems}
                          value={editingSeat.llm_profile ?? ""}
                          onChange={(val) =>
                            updateSeat(activeSeatTab, {
                              llm_profile: val || null,
                            })
                          }
                          emptyOptionLabel="默认模型 (ai_defaults.yaml)"
                          familyAriaLabel="选择席位实时模型家族"
                          itemAriaLabel="选择席位具体实时模型"
                        />
                      </div>

                      {/* Dimension 1: Strategy Prompt Mode (none vs preset) */}
                      <div className="rounded-[4px] border border-[#dfcea9] bg-[#faf4e8] p-3 space-y-2.5">
                        <div className="flex items-center justify-between">
                          <span className="font-bold text-[#2a1f14]">维度一 · 策略提示词模式</span>
                          <span className="rounded-[2px] bg-[#eaf8f1] border border-[#bbf7d0] px-1.5 py-0.5 text-[10px] font-bold text-[#15803d]">
                            L2 结构化公平态势
                          </span>
                        </div>
                        <div className="grid grid-cols-2 gap-1.5">
                          {(
                            [
                              { id: "none", label: "无预设提示词（裸打）" },
                              { id: "preset", label: "预设提示词（热加载）" },
                            ] as Array<{ id: PromptMode; label: string }>
                          ).map((m) => {
                            const active = (editingSeat.prompt_mode ?? "none") === m.id;
                            return (
                              <button
                                key={m.id}
                                type="button"
                                onClick={() =>
                                  updateSeat(activeSeatTab, {
                                    prompt_mode: m.id,
                                    decision_preset_id:
                                      m.id === "preset"
                                        ? editingSeat.decision_preset_id ||
                                          meta?.decision_presets?.[0]?.preset_id ||
                                          null
                                        : null,
                                  })
                                }
                                className={`rounded-[3px] border py-1.5 text-[11px] font-bold transition cursor-pointer ${
                                  active
                                    ? "border-[#155d41] bg-[#1b6e4e] text-white"
                                    : "border-[#d6c29f] bg-white text-[#5c4934] hover:border-[#b8832a]"
                                }`}
                              >
                                {m.label}
                              </button>
                            );
                          })}
                        </div>

                        {(editingSeat.prompt_mode ?? "none") === "preset" && (
                          <label className="block space-y-1">
                            <span className="font-semibold text-[#5c4934]">
                              选择策略预设（prompt/decision_presets/*.md）
                            </span>
                            <select
                              value={editingSeat.decision_preset_id ?? ""}
                              onChange={(e) =>
                                updateSeat(activeSeatTab, {
                                  decision_preset_id: e.target.value || null,
                                })
                              }
                              className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 text-[#2a1f14]"
                            >
                              <option value="">不加载外置文件（仅用下方自定义）</option>
                              {(meta?.decision_presets ?? []).map((dp) => (
                                <option key={dp.preset_id} value={dp.preset_id}>
                                  {dp.name} ({dp.filename})
                                </option>
                              ))}
                            </select>
                          </label>
                        )}

                        <label className="block space-y-1">
                          <span className="font-semibold text-[#5c4934]">
                            本席位自定义决策指令（可选，留空为纯基准）
                          </span>
                          <textarea
                            rows={2}
                            placeholder="例如：偏好做清一色/对对胡，中后盘注重防守防点炮…"
                            value={editingSeat.decision_prompt_override ?? ""}
                            onChange={(e) =>
                              updateSeat(activeSeatTab, {
                                decision_prompt_override: e.target.value || null,
                              })
                            }
                            className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                          />
                        </label>
                      </div>

                      {/* Dimension 2: Speech & Interference Slot */}
                      <div className="rounded-[4px] border border-[#dfcea9] bg-[#faf4e8] p-3.5 space-y-3">
                        <div className="font-bold text-[#2a1f14]">维度二 · 发言干扰与抗干扰</div>
                        <label className="flex items-center justify-between text-[#2a1f14] cursor-pointer">
                          <span className="inline-flex items-center gap-1.5 font-semibold">
                            <MessageSquare className="h-3.5 w-3.5 text-[#b87b1e]" />
                            允许本席位发言干扰（chat_enabled）
                          </span>
                          <input
                            type="checkbox"
                            checked={editingSeat.chat_enabled}
                            onChange={(e) =>
                              updateSeat(activeSeatTab, { chat_enabled: e.target.checked })
                            }
                            className="accent-[#1b6e4e]"
                          />
                        </label>

                        <label className="flex items-center justify-between text-[#5c4934] cursor-pointer">
                          <span>屏蔽他家牌桌发言（不受心理战干扰）</span>
                          <input
                            type="checkbox"
                            checked={Boolean(editingSeat.ignore_table_chat)}
                            onChange={(e) =>
                              updateSeat(activeSeatTab, { ignore_table_chat: e.target.checked })
                            }
                            className="accent-[#1b6e4e]"
                          />
                        </label>

                        {editingSeat.chat_enabled && (
                          <div className="space-y-3 border-t border-[#e2d3b8] pt-3">
                            <div className="grid grid-cols-2 gap-2">
                              <label className="block space-y-1">
                                <span className="font-semibold text-[#5c4934]">外部人设（可选）</span>
                                <select
                                  value={editingSeat.persona_id ?? ""}
                                  onChange={(e) =>
                                    updateSeat(activeSeatTab, {
                                      persona_id: e.target.value || null,
                                    })
                                  }
                                  className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2 py-1.5 text-[#2a1f14]"
                                >
                                  <option value="">无特定人设（默认中性）</option>
                                  {(meta?.personas ?? []).map((per) => (
                                    <option key={per.persona_id} value={per.persona_id}>
                                      {per.name} ({per.persona_id})
                                    </option>
                                  ))}
                                </select>
                              </label>

                              <label className="block space-y-1">
                                <span className="font-semibold text-[#5c4934]">外部发言库</span>
                                <select
                                  value={editingSeat.speech_bank_id ?? ""}
                                  onChange={(e) =>
                                    updateSeat(activeSeatTab, {
                                      speech_bank_id: e.target.value || null,
                                    })
                                  }
                                  className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2 py-1.5 text-[#2a1f14]"
                                >
                                  <option value="">默认中性库 (default)</option>
                                  {(meta?.speech_banks ?? []).map((b) => (
                                    <option key={b.bank_id} value={b.bank_id}>
                                      {b.name} ({b.bank_id})
                                    </option>
                                  ))}
                                </select>
                              </label>
                            </div>

                            <label className="block space-y-1">
                              <span className="font-semibold text-[#5c4934]">自定义发言风格指令（覆盖人设）</span>
                              <input
                                placeholder="例如：简短幽默、爱虚张声势、不超过25字"
                                value={editingSeat.chat_style_override ?? ""}
                                onChange={(e) =>
                                  updateSeat(activeSeatTab, {
                                    chat_style_override: e.target.value || null,
                                  })
                                }
                                className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                              />
                            </label>

                            <label className="block space-y-1">
                              <span className="font-semibold text-[#5c4934]">
                                本席位自定义发言内容（每行一句，最高优先级热替换）
                              </span>
                              <textarea
                                rows={3}
                                placeholder={"每行输入一句自定义台词，留空则走外部发言库或模型自由发挥"}
                                value={(editingSeat.custom_utterances ?? []).join("\n")}
                                onChange={(e) => {
                                  const lines = e.target.value
                                    .split("\n")
                                    .map((x) => x.trim())
                                    .filter(Boolean);
                                  updateSeat(activeSeatTab, { custom_utterances: lines });
                                }}
                                className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 font-mono text-[11px] text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                              />
                            </label>
                          </div>
                        )}
                      </div>
                    </>
                  )}
                </div>
              </>
            ) : (
              /* Tab 2: Dynamic Granular Rule Assembly Panel */
              <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
                <div className="flex items-center justify-between border-b border-[#e2d3b8] pb-2.5">
                  <span className="text-[11px] text-[#7c6448]">
                    每一项均可独立开关装配，开局实时生效并写入回放头
                  </span>
                  <button
                    type="button"
                    onClick={() => setRuleOverrides({})}
                    className="inline-flex items-center gap-1 font-bold text-[#9a6318] hover:text-[#6e450e] cursor-pointer"
                  >
                    <RotateCcw className="h-3 w-3" />
                    恢复默认
                  </button>
                </div>

                {optionGroups.map((group) => (
                  <div
                    key={group.group_id}
                    className="rounded-[4px] border border-[#dfcea9] bg-[#faf4e8] p-3.5 space-y-2.5"
                  >
                    <div className="border-b border-[#e2d3b8] pb-1.5 text-xs font-black tracking-wider text-[#1b6e4e]">
                      {group.title}
                    </div>
                    <div className="space-y-2">
                      {group.fields.map((field) => {
                        const val = getOptionValue(field);
                        const disabled = isFieldDisabled(field);
                        return (
                          <div
                            key={field.key}
                            className={`flex items-center justify-between gap-3 ${
                              disabled ? "opacity-40" : ""
                            }`}
                          >
                            <span className="font-medium text-[#2a1f14]">{field.label}</span>
                            {field.type === "boolean" ? (
                              <input
                                type="checkbox"
                                disabled={disabled}
                                checked={Boolean(val)}
                                onChange={(e) =>
                                  setRuleOverrides((prev) =>
                                    setNestedValue(prev, field.key, e.target.checked)
                                  )
                                }
                                className="accent-[#1b6e4e] cursor-pointer"
                              />
                            ) : field.type === "select" ? (
                              <select
                                disabled={disabled}
                                value={String(val)}
                                onChange={(e) => {
                                  const raw = e.target.value;
                                  const isNum = typeof field.default === "number";
                                  setRuleOverrides((prev) =>
                                    setNestedValue(
                                      prev,
                                      field.key,
                                      isNum ? Number(raw) : raw
                                    )
                                  );
                                }}
                                className="rounded-[3px] border border-[#d6c29f] bg-white px-2 py-1 text-[11px] text-[#2a1f14]"
                              >
                                {(field.options ?? []).map((opt) => (
                                  <option key={String(opt.value)} value={String(opt.value)}>
                                    {opt.label}
                                  </option>
                                ))}
                              </select>
                            ) : (
                              <input
                                type="number"
                                disabled={disabled}
                                min={field.min}
                                max={field.max}
                                value={Number(val)}
                                onChange={(e) =>
                                  setRuleOverrides((prev) =>
                                    setNestedValue(prev, field.key, Number(e.target.value))
                                  )
                                }
                                className="w-20 rounded-[3px] border border-[#d6c29f] bg-white px-2 py-1 text-right font-mono text-[11px] text-[#2a1f14]"
                              />
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="border-t border-[#e2d3b8] bg-[#faf4e8] p-4">
              <button
                type="button"
                onClick={() => setConfigOpen(false)}
                className="w-full rounded-[3px] border border-[#155d41] bg-[#1b6e4e] py-2 text-xs font-bold tracking-widest text-white hover:bg-[#14583e] cursor-pointer"
              >
                完 成 配 置
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
