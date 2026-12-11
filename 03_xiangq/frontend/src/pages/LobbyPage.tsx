import React, { useMemo, useState } from "react";
import {
  Bookmark,
  Bot,
  Film,
  Moon,
  Music,
  RefreshCw,
  Save,
  Sliders,
  Sun,
  Swords,
  Trash2,
  Trophy,
  User,
} from "lucide-react";
import { RuleOptionsDrawer } from "../components/lobby/RuleOptionsDrawer";
import { SeatConfigDrawer } from "../components/lobby/SeatConfigDrawer";
import { audioManager } from "../lib/audioManager";
import { STANDARD_INITIAL_FEN, xiangqiSfx } from "../lib/xiangqi";
import { useXiangqiStore } from "../store/useXiangqiStore";
import type { SavedLobbyPreset, SeatConfig, SessionMode } from "../types/xiangqi";

export const LobbyPage: React.FC = () => {
  const {
    meta,
    metaLoading,
    backendOnline,
    theme,
    setTheme,
    setActivePage,
    fetchMeta,
    createAndJoinSession,
    savedPresets,
    savePreset,
    deletePreset,
  } = useXiangqiStore();

  const [mode, setMode] = useState<SessionMode>("human_vs_ai");
  const [ruleId, setRuleId] = useState<string>("standard_xiangqi");
  const [ruleOverrides, setRuleOverrides] = useState<Record<string, unknown>>({});
  const [allowCheats, setAllowCheats] = useState<boolean>(true);
  const [delayMs, setDelayMs] = useState<number>(600);
  const [seedInput, setSeedInput] = useState<string>("");
  const [fenSource, setFenSource] = useState<"standard" | "opening" | "tactic" | "custom">("standard");
  const [selectedOpeningId, setSelectedOpeningId] = useState<string>("");
  const [selectedTacticId, setSelectedTacticId] = useState<string>("");
  const [customFen, setCustomFen] = useState<string>(STANDARD_INITIAL_FEN);

  const [redSeat, setRedSeat] = useState<SeatConfig>({
    side: "RED",
    name: "master",
    kind: "human",
    strategy_id: null,
    chat_enabled: false,
    move_time_budget_ms: 100,
  });

  const [blackSeat, setBlackSeat] = useState<SeatConfig>({
    side: "BLACK",
    name: "AB-D3 标尺",
    kind: "scripted_ai",
    strategy_id: "baseline_ab_d3",
    chat_enabled: false,
    move_time_budget_ms: 100,
  });

  const [editingSide, setEditingSide] = useState<"RED" | "BLACK" | null>(null);
  const [showRuleDrawer, setShowRuleDrawer] = useState<boolean>(false);
  const [starting, setStarting] = useState<boolean>(false);
  const [bgmOn, setBgmOn] = useState<boolean>(audioManager.bgmEnabled);

  const isObsidian = theme === "obsidian";
  const strategies = meta?.strategies ?? [
    { strategy_id: "baseline_ab_d3", display_name: "AlphaBeta-D3 标尺", is_builtin: true },
    { strategy_id: "baseline_greedy", display_name: "子力贪心标尺", is_builtin: true },
    { strategy_id: "baseline_random", display_name: "随机合法标尺", is_builtin: true },
  ];

  const rules = meta?.rules ?? [
    {
      rule_id: "standard_xiangqi",
      display_name: "国标中国象棋",
      description: "标准 32 子、飞将与困毙判负、单方长将判负、120 半回合自然限着",
      default_options: {},
    },
    {
      rule_id: "endgame_tactics",
      display_name: "残局杀法考场",
      description: "精选古谱与实战杀法题库，检验算杀深度与残局基本功",
      default_options: {},
    },
    {
      rule_id: "handicap_xiangqi",
      display_name: "让子不对称局",
      description: "支持让单马 / 让双马 / 让单车等不对称攻防测试",
      default_options: {},
    },
  ];

  const resolvedFen = useMemo(() => {
    if (fenSource === "opening") {
      const found = meta?.openings.find((o) => o.id === selectedOpeningId);
      return found?.fen ?? STANDARD_INITIAL_FEN;
    }
    if (fenSource === "tactic") {
      const found = meta?.tactics.find((t) => t.id === selectedTacticId);
      return found?.fen ?? STANDARD_INITIAL_FEN;
    }
    if (fenSource === "custom") {
      return customFen.trim() || STANDARD_INITIAL_FEN;
    }
    return STANDARD_INITIAL_FEN;
  }, [fenSource, selectedOpeningId, selectedTacticId, customFen, meta]);

  const handleModeSwitch = (nextMode: SessionMode) => {
    setMode(nextMode);
    if (nextMode === "human_vs_ai") {
      setRedSeat({
        side: "RED",
        name: "master",
        kind: "human",
        strategy_id: null,
        chat_enabled: false,
        move_time_budget_ms: 100,
      });
      setBlackSeat((prev) =>
        prev.kind === "human"
          ? {
              side: "BLACK",
              name: "AlphaBeta-D3 标尺",
              kind: "scripted_ai",
              strategy_id: "baseline_ab_d3",
              chat_enabled: false,
              move_time_budget_ms: 100,
            }
          : prev,
      );
      setAllowCheats(true);
    } else {
      setRedSeat({
        side: "RED",
        name: "AlphaBeta-D3 标尺",
        kind: "scripted_ai",
        strategy_id: "baseline_ab_d3",
        chat_enabled: false,
        move_time_budget_ms: 100,
      });
      setBlackSeat({
        side: "BLACK",
        name: "子力贪心标尺",
        kind: "scripted_ai",
        strategy_id: "baseline_greedy",
        chat_enabled: false,
        move_time_budget_ms: 100,
      });
      setAllowCheats(false);
    }
  };

  const handleRuleSelect = (nextRuleId: string) => {
    setRuleId(nextRuleId);
    if (nextRuleId === "endgame_tactics" && meta?.tactics && meta.tactics.length > 0) {
      setFenSource("tactic");
      setSelectedTacticId(meta.tactics[0].id);
    } else if (nextRuleId === "standard_xiangqi" && fenSource === "tactic") {
      setFenSource("standard");
    }
  };

  const handleStart = async () => {
    setStarting(true);
    xiangqiSfx.playGameStart();
    try {
      const parsedSeed = seedInput.trim() ? Number(seedInput.trim()) : null;
      await createAndJoinSession({
        rule_id: ruleId,
        rule_overrides: ruleOverrides,
        mode,
        red: redSeat,
        black: blackSeat,
        pace: { mode: "slow", delay_ms: delayMs, paused: false },
        seed: Number.isFinite(parsedSeed) ? parsedSeed : null,
        initial_fen: fenSource === "standard" ? null : resolvedFen,
        allow_cheats: allowCheats,
      });
    } finally {
      setStarting(false);
    }
  };

  const handleSaveCurrentPreset = () => {
    const label = window.prompt("为当前对局配置命名：", `${redSeat.name} vs ${blackSeat.name}`);
    if (!label?.trim()) return;
    savePreset({
      name: label.trim(),
      mode,
      rule_id: ruleId,
      rule_overrides: ruleOverrides,
      red: redSeat,
      black: blackSeat,
      delay_ms: delayMs,
      allow_cheats: allowCheats,
      initial_fen: resolvedFen,
    });
  };

  const applyPreset = (p: SavedLobbyPreset) => {
    setMode(p.mode);
    setRuleId(p.rule_id);
    setRuleOverrides(p.rule_overrides);
    setRedSeat(p.red);
    setBlackSeat(p.black);
    setDelayMs(p.delay_ms);
    setAllowCheats(p.allow_cheats);
    if (p.initial_fen && p.initial_fen !== STANDARD_INITIAL_FEN) {
      setFenSource("custom");
      setCustomFen(p.initial_fen);
    } else {
      setFenSource("standard");
    }
  };

  return (
    <div
      className={`flex min-h-screen flex-col ${
        isObsidian ? "hall-backdrop-obsidian" : "hall-backdrop-paper"
      }`}
    >
      {/* Top Minimal Hall Nav */}
      <header
        className={`flex h-12 items-center justify-between border-b px-5 text-xs ${
          isObsidian
            ? "border-[#d4a853]/25 bg-[#150f0b]/90"
            : "border-[#b88d44]/40 bg-[#f7eedc]/90"
        }`}
      >
        <div className="flex items-center gap-3">
          <span className="flex h-7 w-7 items-center justify-center rounded-[2px] border border-[#e4ba67] bg-[#a51818] text-sm font-bold text-[#fff8e7]">
            象
          </span>
          <span className="text-sm font-bold tracking-[0.2em]">master_象弈坊</span>
          <span
            className={`inline-flex items-center gap-1 rounded-[2px] border px-1.5 py-0.5 text-[10px] ${
              backendOnline
                ? "border-emerald-600/40 bg-emerald-600/10 text-emerald-600"
                : "border-amber-600/40 bg-amber-600/10 text-amber-600"
            }`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${backendOnline ? "bg-emerald-500" : "bg-amber-500"}`} />
            {backendOnline ? "引擎在线" : "等待后端"}
          </span>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => setActivePage("tournament")}
            className="inline-flex items-center gap-1.5 rounded-[2px] border border-[#d4a853]/55 bg-[#d4a853]/15 px-2.5 py-1.5 font-semibold text-[#d4a853] hover:bg-[#d4a853]/25"
          >
            <Trophy className="h-3.5 w-3.5" />
            多赛制锦标赛
          </button>

          <button
            onClick={() => setActivePage("replays")}
            className="inline-flex items-center gap-1.5 rounded-[2px] border border-current/20 px-2.5 py-1.5 font-medium hover:bg-[#d4a853]/15"
          >
            <Film className="h-3.5 w-3.5" />
            录像与天梯
          </button>

          <button
            onClick={() => {
              const next = !bgmOn;
              setBgmOn(next);
              audioManager.setBgmEnabled(next);
            }}
            className={`inline-flex items-center gap-1 rounded-[2px] border px-2 py-1.5 font-medium ${
              bgmOn
                ? "border-[#d4a853]/55 bg-[#d4a853]/15 text-[#d4a853]"
                : "border-current/20 opacity-65 hover:opacity-100"
            }`}
            title={bgmOn ? "关闭背景音乐" : "开启背景音乐"}
          >
            <Music className="h-3.5 w-3.5" />
            BGM
          </button>

          <button
            onClick={() => setShowRuleDrawer(true)}
            className="inline-flex items-center gap-1.5 rounded-[2px] border border-current/20 px-2.5 py-1.5 font-medium hover:bg-[#d4a853]/15"
          >
            <Sliders className="h-3.5 w-3.5" />
            规则装配
            {Object.keys(ruleOverrides).length > 0 && (
              <span className="rounded-[2px] bg-[#b91c1c] px-1 text-[10px] text-white">
                {Object.keys(ruleOverrides).length}
              </span>
            )}
          </button>

          <button
            onClick={() => fetchMeta()}
            className="rounded-[2px] border border-current/20 p-1.5 hover:bg-[#d4a853]/15"
            title="刷新策略与题库"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${metaLoading ? "animate-spin" : ""}`} />
          </button>

          <button
            onClick={() => setTheme(isObsidian ? "paper" : "obsidian")}
            className="rounded-[2px] border border-current/20 p-1.5 hover:bg-[#d4a853]/15"
            title={isObsidian ? "切换宣纸雅木" : "切换玄铁鎏金"}
          >
            {isObsidian ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          </button>
        </div>
      </header>

      {/* Main One-Screen Centered Hall */}
      <main className="mx-auto flex w-full max-w-4xl flex-1 flex-col items-center justify-center px-4 py-6">
        {/* Title Plaque */}
        <div className="mb-6 text-center">
          <div className="inline-block border-y border-[#d4a853]/65 px-8 py-2">
            <h1 className="text-2xl font-bold tracking-[0.35em] sm:text-3xl">master_象弈坊</h1>
          </div>
          <p className="mt-2 text-xs tracking-[0.2em] opacity-70">
            楚河汉界 · 多大模型代码策略竞技场与人机对弈平台
          </p>
        </div>

        {/* Core Configuration Plaque */}
        <div
          className={`w-full space-y-5 rounded-[3px] p-5 sm:p-6 ${
            isObsidian ? "gilt-plaque-obsidian" : "gilt-plaque-paper"
          }`}
        >
          {/* Row 1: Mode & Ruleset */}
          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <div className="mb-1.5 text-[11px] font-bold tracking-wider opacity-70">对局模式</div>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <button
                  onClick={() => handleModeSwitch("human_vs_ai")}
                  className={`flex items-center justify-center gap-1.5 rounded-[2px] border py-2.5 font-semibold ${
                    mode === "human_vs_ai"
                      ? "border-[#c92424] bg-[#c92424]/15 text-[#c92424]"
                      : "border-current/20 opacity-75 hover:opacity-100"
                  }`}
                >
                  <User className="h-4 w-4" />
                  人机实战
                </button>
                <button
                  onClick={() => handleModeSwitch("ai_vs_ai")}
                  className={`flex items-center justify-center gap-1.5 rounded-[2px] border py-2.5 font-semibold ${
                    mode === "ai_vs_ai"
                      ? "border-[#d4a853] bg-[#d4a853]/20 text-[#b47c18]"
                      : "border-current/20 opacity-75 hover:opacity-100"
                  }`}
                >
                  <Bot className="h-4 w-4" />
                  双 AI 慢模拟观战
                </button>
              </div>
            </div>

            <div>
              <div className="mb-1.5 text-[11px] font-bold tracking-wider opacity-70">玩法预设</div>
              <div className="grid grid-cols-3 gap-1.5 text-xs">
                {rules.map((r) => (
                  <button
                    key={r.rule_id}
                    onClick={() => handleRuleSelect(r.rule_id)}
                    className={`truncate rounded-[2px] border px-2 py-2.5 font-semibold ${
                      ruleId === r.rule_id
                        ? "border-[#d4a853] bg-[#d4a853]/20"
                        : "border-current/20 opacity-75 hover:opacity-100"
                    }`}
                    title={r.description}
                  >
                    {r.display_name}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Row 2: Red vs Black Compact Seat Strip */}
          <div>
            <div className="mb-1.5 flex items-center justify-between text-[11px] font-bold tracking-wider opacity-70">
              <span>红黑双席配置（点击名牌精调策略 / 思考预算）</span>
              <span className="font-normal opacity-75">已注册策略：{strategies.length} 个</span>
            </div>

            <div className="grid gap-3 sm:grid-cols-[1fr_auto_1fr] sm:items-center">
              {[
                { seat: redSeat, side: "RED" as const, tag: "红方 · 先手" },
                { seat: blackSeat, side: "BLACK" as const, tag: "黑方 · 后手" },
              ].map((item, idx) => (
                <React.Fragment key={item.side}>
                  <button
                    onClick={() => setEditingSide(item.side)}
                    className={`flex items-center justify-between rounded-[2px] border px-3.5 py-3 text-left transition-colors hover:border-[#d4a853] ${
                      item.side === "RED"
                        ? "border-red-700/35 bg-red-700/5"
                        : "border-emerald-700/35 bg-emerald-700/5"
                    }`}
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <span
                        className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-[2px] border text-base font-bold ${
                          item.side === "RED"
                            ? "border-[#e4ba67] bg-[#a51818] text-[#fff8e7]"
                            : "border-[#94a89e] bg-[#1c2824] text-[#d9efe6]"
                        }`}
                      >
                        {item.side === "RED" ? "帅" : "将"}
                      </span>
                      <div className="min-w-0">
                        <div className="text-[10px] opacity-65">{item.tag}</div>
                        <div className="truncate text-sm font-bold">{item.seat.name}</div>
                        <div className="truncate font-mono text-[11px] opacity-65">
                          {item.seat.kind === "human"
                            ? "本地人类操作"
                            : `${item.seat.strategy_id ?? "未选策略"} · ${item.seat.move_time_budget_ms}ms`}
                        </div>
                      </div>
                    </div>
                    <span className="shrink-0 text-[11px] font-semibold text-[#b47c18]">调整</span>
                  </button>
                  {idx === 0 && (
                    <div className="hidden items-center justify-center sm:flex">
                      <Swords className="h-5 w-5 text-[#d4a853]" />
                    </div>
                  )}
                </React.Fragment>
              ))}
            </div>
          </div>

          {/* Row 3: Opening / Tactics / Custom FEN Selector */}
          <div className="space-y-2 border-t border-current/12 pt-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-[11px] font-bold tracking-wider opacity-70">开局局面 / 残局考题</span>
              <div className="flex flex-wrap gap-1.5">
                {(
                  [
                    { id: "standard", label: "标准开局" },
                    { id: "opening", label: `均势开局库 (${meta?.openings.length ?? 0})` },
                    { id: "tactic", label: `杀法残局 (${meta?.tactics.length ?? 0})` },
                    { id: "custom", label: "自定义 FEN" },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.id}
                    onClick={() => {
                      setFenSource(opt.id);
                      if (opt.id === "opening" && !selectedOpeningId && meta?.openings[0]) {
                        setSelectedOpeningId(meta.openings[0].id);
                      }
                      if (opt.id === "tactic" && !selectedTacticId && meta?.tactics[0]) {
                        setSelectedTacticId(meta.tactics[0].id);
                      }
                    }}
                    className={`rounded-[2px] border px-2 py-1 text-[11px] ${
                      fenSource === opt.id
                        ? "border-[#d4a853] bg-[#d4a853]/20 font-semibold"
                        : "border-current/20 opacity-70 hover:opacity-100"
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {fenSource === "opening" && meta?.openings && meta.openings.length > 0 && (
              <select
                value={selectedOpeningId}
                onChange={(e) => setSelectedOpeningId(e.target.value)}
                className={`w-full rounded-[2px] border border-current/25 px-2.5 py-1.5 ${
                  isObsidian ? "bg-[#221811]" : "bg-[#fffaf0]"
                }`}
              >
                {meta.openings.map((op) => (
                  <option key={op.id} value={op.id}>
                    [{op.category ?? "开局"}] {op.name}
                    {typeof op.eval_cp === "number" ? ` (初始估分 ${op.eval_cp >= 0 ? "+" : ""}${op.eval_cp}cp)` : ""}
                  </option>
                ))}
              </select>
            )}

            {fenSource === "tactic" && meta?.tactics && meta.tactics.length > 0 && (
              <select
                value={selectedTacticId}
                onChange={(e) => setSelectedTacticId(e.target.value)}
                className={`w-full rounded-[2px] border border-current/25 px-2.5 py-1.5 ${
                  isObsidian ? "bg-[#221811]" : "bg-[#fffaf0]"
                }`}
              >
                {meta.tactics.map((tc) => (
                  <option key={tc.id} value={tc.id}>
                    [{tc.difficulty ?? "杀法"}] {tc.name}
                    {tc.description ? ` — ${tc.description}` : ""}
                  </option>
                ))}
              </select>
            )}

            {fenSource === "custom" && (
              <input
                type="text"
                value={customFen}
                onChange={(e) => setCustomFen(e.target.value)}
                placeholder="输入中国象棋标准 FEN 字符串..."
                className="w-full rounded-[2px] border border-current/25 bg-transparent px-2.5 py-1.5 font-mono text-[11px]"
              />
            )}
          </div>

          {/* Row 4: Quick Options + Presets + Primary Seal CTA */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-current/12 pt-4 text-xs">
            <div className="flex flex-wrap items-center gap-4">
              <label className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={allowCheats}
                  onChange={(e) => setAllowCheats(e.target.checked)}
                  className="accent-[#b91c1c]"
                />
                <span>允许军师/辅助（记入审计）</span>
              </label>

              <div className="flex items-center gap-1.5">
                <span className="opacity-70">步速</span>
                <input
                  type="range"
                  min={100}
                  max={2000}
                  step={100}
                  value={delayMs}
                  onChange={(e) => setDelayMs(Number(e.target.value))}
                  className="w-20 accent-[#b91c1c]"
                />
                <span className="font-mono text-[11px]">{(delayMs / 1000).toFixed(1)}s</span>
              </div>

              <div className="flex items-center gap-1.5">
                <span className="opacity-70">Seed</span>
                <input
                  type="text"
                  value={seedInput}
                  onChange={(e) => setSeedInput(e.target.value)}
                  placeholder="随机"
                  className="w-20 rounded-[2px] border border-current/25 bg-transparent px-2 py-0.5 font-mono text-[11px]"
                />
              </div>
            </div>

            <div className="flex items-center gap-2">
              <button
                onClick={handleSaveCurrentPreset}
                className="inline-flex items-center gap-1 rounded-[2px] border border-current/25 px-2.5 py-2 text-xs hover:bg-[#d4a853]/15"
              >
                <Save className="h-3.5 w-3.5" />
                存为预设
              </button>

              <button
                onClick={handleStart}
                disabled={starting || !backendOnline}
                className="seal-button rounded-[2px] px-7 py-2 text-sm font-bold tracking-[0.25em]"
              >
                {starting ? "开局中…" : mode === "human_vs_ai" ? "开局对弈" : "开始观战"}
              </button>
            </div>
          </div>

          {/* Saved Presets Strip */}
          {savedPresets.length > 0 && (
            <div className="border-t border-current/12 pt-3 text-xs">
              <div className="mb-1.5 flex items-center gap-1 text-[11px] font-semibold opacity-65">
                <Bookmark className="h-3 w-3" />
                我的对局预设存档
              </div>
              <div className="flex flex-wrap gap-1.5">
                {savedPresets.map((p) => (
                  <div
                    key={p.id}
                    className="inline-flex items-center gap-1 rounded-[2px] border border-current/20 px-2 py-1 text-[11px]"
                  >
                    <button onClick={() => applyPreset(p)} className="hover:text-[#b47c18]">
                      {p.name}
                    </button>
                    <button
                      onClick={() => deletePreset(p.id)}
                      className="opacity-50 hover:text-red-500 hover:opacity-100"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </main>

      {/* Slide-out Seat Config Drawer */}
      {editingSide && (
        <SeatConfigDrawer
          seat={editingSide === "RED" ? redSeat : blackSeat}
          strategies={strategies}
          theme={theme}
          onChange={(next) => (editingSide === "RED" ? setRedSeat(next) : setBlackSeat(next))}
          onClose={() => setEditingSide(null)}
        />
      )}

      {/* Slide-out Rule Options Drawer */}
      {showRuleDrawer && (
        <RuleOptionsDrawer
          schema={meta?.rule_options_schema ?? []}
          overrides={ruleOverrides}
          theme={theme}
          onChange={setRuleOverrides}
          onReset={() => setRuleOverrides({})}
          onClose={() => setShowRuleDrawer(false)}
        />
      )}
    </div>
  );
};
