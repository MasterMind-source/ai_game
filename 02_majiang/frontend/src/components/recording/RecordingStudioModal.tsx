import React, { useEffect, useState } from "react";
import { Clapperboard, Eye, Loader2, Play, Sparkles, Video, X } from "lucide-react";
import { api } from "../../services/api";
import { useGameStore } from "../../stores/gameStore";
import type { ArenaHighlightItem, SeatSpec } from "../../types/majiang";
import { BrandLogo, resolveBrandProfile } from "../../utils/aiBranding";
import type { WinCutInPayload } from "../table/WinEffectOverlay";

const PREVIEW_MODELS = [
  "claude_sonnet_5_5",
  "ds_v4_pro",
  "claude_fable_5_2",
  "minimax_m3",
  "gemini_4_neon",
  "gemini_4_carbon",
  "gpt_6_1_sol",
  "glm_5_3",
  "kimi_k3",
  "qwen_3_8_max",
  "claude_opus_5_5",
];

export const RecordingStudioModal: React.FC = () => {
  const {
    recordingStudioOpen,
    setRecordingStudioOpen,
    cleanRecordMode,
    setCleanRecordMode,
    setSkipDiceOverlayNext,
    startSession,
    setPerspective,
    triggerPreviewWinCutIn,
    snapshot,
  } = useGameStore();

  const [highlights, setHighlights] = useState<ArenaHighlightItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [launchingRank, setLaunchingRank] = useState<number | null>(null);
  const [delaySeconds, setDelaySeconds] = useState<number>(0.4);
  const [skipDice, setSkipDice] = useState<boolean>(true);
  const [autoClean, setAutoClean] = useState<boolean>(false);
  const [previewModel, setPreviewModel] = useState<string>("claude_sonnet_5_5");
  const [previewMode, setPreviewMode] = useState<"normal" | "dramatic" | "multi">("dramatic");

  useEffect(() => {
    if (!recordingStudioOpen) return;
    setLoading(true);
    api
      .listArenaHighlights()
      .then((res) => setHighlights(res.highlights ?? []))
      .catch(() => setHighlights([]))
      .finally(() => setLoading(false));
  }, [recordingStudioOpen]);

  if (!recordingStudioOpen) return null;

  const handleLaunchHighlight = async (hl: ArenaHighlightItem) => {
    setLaunchingRank(hl.rank);
    try {
      const seats: SeatSpec[] = [0, 1, 2, 3].map((seatIdx) => {
        const stratId = hl.seat_strategies[seatIdx] ?? `sichuan_v1:${hl.seats[seatIdx]}`;
        const prof = resolveBrandProfile(
          {
            seat: seatIdx,
            name: hl.seats[seatIdx] ?? `AI-${seatIdx}`,
            kind: "scripted_ai",
            strategy_id: stratId,
            chat_enabled: false,
          },
          seatIdx
        );
        return {
          seat: seatIdx,
          name: prof.shortName,
          kind: "scripted_ai",
          strategy_id: stratId,
          chat_enabled: false,
        };
      });

      if (skipDice) setSkipDiceOverlayNext(true);
      await startSession({
        rule_id: "sichuan_blood",
        pace_mode: "slow",
        delay_seconds: delaySeconds,
        start_paused: false,
        allow_cheats: false,
        seats,
        seed: hl.seed,
        dealer_seat: hl.dealer_seat,
        save_replay: false,
      });
      setPerspective("god");
      if (autoClean) setCleanRecordMode(true);
      setRecordingStudioOpen(false);
    } finally {
      setLaunchingRank(null);
    }
  };

  const handlePreviewFx = () => {
    const primaryBrand = resolveBrandProfile(
      {
        seat: 0,
        name: previewModel,
        kind: "scripted_ai",
        strategy_id: `sichuan_v1:${previewModel}`,
        chat_enabled: false,
      },
      0
    );
    const oppBrand = resolveBrandProfile(
      {
        seat: 1,
        name: "gemini_4_carbon",
        kind: "scripted_ai",
        strategy_id: "sichuan_v1:gemini_4_carbon",
        chat_enabled: false,
      },
      1
    );
    const secondWinner = resolveBrandProfile(
      {
        seat: 2,
        name: "ds_v4_pro",
        kind: "scripted_ai",
        strategy_id: "sichuan_v1:ds_v4_pro",
        chat_enabled: false,
      },
      2
    );

    const payload: WinCutInPayload =
      previewMode === "multi"
        ? {
            id: `preview-${Date.now()}`,
            entries: [
              {
                winnerSeat: 0,
                brand: primaryBrand,
                winTile: "5W",
                winKind: "dianpao",
                fromSeat: 1,
                fromBrand: oppBrand,
                totalFan: 4,
                multiplier: 16,
                points: 16,
                items: [
                  { name: "清一色", fan: 2 },
                  { name: "对对胡", fan: 1 },
                  { name: "根x1", fan: 1 },
                ],
              },
              {
                winnerSeat: 2,
                brand: secondWinner,
                winTile: "5W",
                winKind: "dianpao",
                fromSeat: 1,
                fromBrand: oppBrand,
                totalFan: 3,
                multiplier: 8,
                points: 8,
                items: [
                  { name: "七对", fan: 2 },
                  { name: "根x1", fan: 1 },
                ],
              },
            ],
          }
        : previewMode === "dramatic"
          ? {
              id: `preview-${Date.now()}`,
              entries: [
                {
                  winnerSeat: 0,
                  brand: primaryBrand,
                  winTile: "9B",
                  winKind: "zimo",
                  fromSeat: null,
                  fromBrand: null,
                  totalFan: 5,
                  multiplier: 16,
                  points: 48,
                  callTransferAmount: 4,
                  items: [
                    { name: "清一色", fan: 2 },
                    { name: "龙七对", fan: 2 },
                    { name: "自摸加番", fan: 1 },
                  ],
                },
              ],
            }
          : {
              id: `preview-${Date.now()}`,
              entries: [
                {
                  winnerSeat: 0,
                  brand: primaryBrand,
                  winTile: "3T",
                  winKind: "dianpao",
                  fromSeat: 1,
                  fromBrand: oppBrand,
                  totalFan: 1,
                  multiplier: 2,
                  points: 2,
                  items: [{ name: "对对胡", fan: 1 }],
                },
              ],
            };

    triggerPreviewWinCutIn(payload);
    setRecordingStudioOpen(false);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#18120c]/55 p-4 backdrop-blur-[2px]">
      <div className="gilt-panel max-h-[90vh] w-full max-w-4xl overflow-y-auto rounded-[8px] shadow-[0_24px_64px_rgba(24,18,12,0.4)]">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#e2d3b8] bg-[#2a1f14] px-5 py-3.5 text-[#fffdf7]">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-[5px] bg-[#c82323] text-[#fde68a]">
              <Clapperboard className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-base font-black tracking-wider">录制专项工具箱（视频制作专用）</h3>
              <p className="text-[11px] text-[#d6c29f]">
                独立于正常对局功能：纯净录屏模式 · 总决赛 Top 10 名场面直通车 · 各家 AI 胡牌大招预览
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setRecordingStudioOpen(false)}
            className="rounded-full p-1 text-[#d6c29f] hover:bg-white/10 hover:text-white cursor-pointer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="space-y-5 p-5">
          {/* Section 1: Clean Recording Toggle + Effect Previewer */}
          <div className="grid gap-4 md:grid-cols-2">
            <div className="rounded-[6px] border border-[#dfcea9] bg-[#faf4e8] p-4 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 text-sm font-black text-[#2a1f14]">
                  <Video className="h-4 w-4 text-[#c82323]" />
                  纯净录屏模式
                </span>
                <button
                  type="button"
                  onClick={() => setCleanRecordMode(!cleanRecordMode)}
                  className={`rounded-[4px] px-3 py-1 text-xs font-black transition cursor-pointer ${
                    cleanRecordMode
                      ? "bg-[#15803d] text-white"
                      : "border border-[#d6c29f] bg-white text-[#5c4934] hover:border-[#b8832a]"
                  }`}
                >
                  {cleanRecordMode ? "已开启（按 Esc 退出）" : "一键开启"}
                </button>
              </div>
              <p className="text-xs leading-relaxed text-[#6e5a42]">
                隐藏顶部导航栏、速度控制条及结算工具按钮，只保留完整牌桌与特效，方便 OBS / 浏览器 16:9 无裁切直录。随时按 <kbd className="rounded border border-[#d6c29f] bg-white px-1 font-mono text-[10px]">Esc</kbd> 恢复界面。
              </p>
            </div>

            <div className="rounded-[6px] border border-[#dfcea9] bg-[#faf4e8] p-4 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-1.5 text-sm font-black text-[#2a1f14]">
                  <Sparkles className="h-4 w-4 text-[#b87b1e]" />
                  各家 AI 胡牌特效试看
                </span>
                <span className="text-[11px] font-bold text-[#7c6448]">
                  {snapshot?.state ? "将在当前牌桌播放" : "请先进入牌桌页"}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={previewModel}
                  onChange={(e) => setPreviewModel(e.target.value)}
                  className="rounded-[4px] border border-[#d6c29f] bg-white px-2 py-1 text-xs font-bold text-[#2a1f14]"
                >
                  {PREVIEW_MODELS.map((m) => {
                    const p = resolveBrandProfile(
                      { seat: 0, name: m, kind: "scripted_ai", strategy_id: `sichuan_v1:${m}`, chat_enabled: false },
                      0
                    );
                    return (
                      <option key={m} value={m}>
                        {p.shortName}
                      </option>
                    );
                  })}
                </select>
                <select
                  value={previewMode}
                  onChange={(e) => setPreviewMode(e.target.value as "normal" | "dramatic" | "multi")}
                  className="rounded-[4px] border border-[#d6c29f] bg-white px-2 py-1 text-xs font-bold text-[#2a1f14]"
                >
                  <option value="dramatic">高燃大番自摸</option>
                  <option value="normal">普通平胡</option>
                  <option value="multi">一炮多响双人同框</option>
                </select>
                <button
                  type="button"
                  disabled={!snapshot?.state}
                  onClick={handlePreviewFx}
                  className="inline-flex items-center gap-1 rounded-[4px] bg-[#1b6e4e] px-3 py-1 text-xs font-black text-white hover:bg-[#14583e] disabled:opacity-45 cursor-pointer"
                >
                  <Eye className="h-3.5 w-3.5" />
                  立即试放
                </button>
              </div>
            </div>
          </div>

          {/* Section 2: Finals Top 10 Highlights Launcher */}
          <div className="rounded-[6px] border border-[#dfcea9] bg-[#faf4e8] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e2d3b8] pb-2.5">
              <div>
                <h4 className="text-sm font-black text-[#8a5713]">
                  总决赛 Top 10 名场面直通车（上帝全明牌精确复现）
                </h4>
                <p className="text-[11px] text-[#7c6448]">
                  自动按精确牌山 Seed + 庄家 + 四强策略重演，可直接录制作开局混剪素材
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-3 text-xs font-bold text-[#5c4934]">
                <label className="inline-flex items-center gap-1">
                  <span>节奏</span>
                  <select
                    value={delaySeconds}
                    onChange={(e) => setDelaySeconds(Number(e.target.value))}
                    className="rounded border border-[#d6c29f] bg-white px-1.5 py-0.5 font-mono text-xs"
                  >
                    <option value={0.18}>0.18s 极速</option>
                    <option value={0.4}>0.40s 紧凑</option>
                    <option value={0.75}>0.75s 慢放</option>
                    <option value={1.2}>1.20s 解说</option>
                  </select>
                </label>
                <label className="inline-flex items-center gap-1 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={skipDice}
                    onChange={(e) => setSkipDice(e.target.checked)}
                    className="accent-[#1b6e4e]"
                  />
                  跳过开局骰子
                </label>
                <label className="inline-flex items-center gap-1 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={autoClean}
                    onChange={(e) => setAutoClean(e.target.checked)}
                    className="accent-[#1b6e4e]"
                  />
                  开局即纯净录屏
                </label>
              </div>
            </div>

            {loading ? (
              <div className="flex items-center justify-center py-8 text-xs font-bold text-[#7c6448]">
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                正在读取总决赛高光索引…
              </div>
            ) : highlights.length === 0 ? (
              <div className="py-6 text-center text-xs text-[#7c6448]">
                暂未检测到 <code>data/replays/arena_finals_highlights/index.json</code>
              </div>
            ) : (
              <div className="grid gap-2.5 sm:grid-cols-2">
                {highlights.map((hl) => {
                  const isLaunching = launchingRank === hl.rank;
                  return (
                    <div
                      key={hl.rank}
                      className="flex flex-col justify-between gap-2 rounded-[5px] border border-[#dfd0b3] bg-white p-3 shadow-xs hover:border-[#c79a4b] transition"
                    >
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 text-xs font-black text-[#2a1f14]">
                            <span className="rounded-[2px] bg-[#c82323] px-1.5 py-0.5 font-mono text-[10px] text-white">
                              #{hl.rank}
                            </span>
                            <span>Seed {hl.seed}</span>
                            <span className="font-mono text-[11px] text-[#9a6318]">
                              张力 {hl.drama_score.toFixed(0)}
                            </span>
                          </span>
                          <span className="text-[11px] font-mono text-[#7c6448]">
                            {hl.total_turns}巡
                          </span>
                        </div>

                        <div className="flex flex-wrap gap-1">
                          {hl.reasons.map((rs, i) => (
                            <span
                              key={i}
                              className="rounded-[2px] border border-[#f2dca8] bg-[#fef8eb] px-1.5 py-[1px] text-[10px] font-black text-[#9a5b0c]"
                            >
                              {rs}
                            </span>
                          ))}
                        </div>

                        <div className="flex flex-wrap gap-1.5 pt-0.5">
                          {hl.seats.map((sName, si) => {
                            const b = resolveBrandProfile(
                              {
                                seat: si,
                                name: sName,
                                kind: "scripted_ai",
                                strategy_id: hl.seat_strategies[si],
                                chat_enabled: false,
                              },
                              si
                            );
                            const delta = hl.score_deltas[String(si)] ?? 0;
                            return (
                              <span
                                key={si}
                                className="inline-flex items-center gap-1 rounded-[3px] border border-[#ece0cb] bg-[#faf7f0] px-1.5 py-0.5 text-[10px] font-bold text-[#2a1f14]"
                              >
                                <span
                                  className="inline-flex h-3.5 w-3.5 items-center justify-center rounded-[2px]"
                                  style={{ background: b.tileBack.bg }}
                                >
                                  <BrandLogo family={b.family} size={10} color="#ffffff" />
                                </span>
                                <span>{b.tierBadge}</span>
                                <span
                                  className={`font-mono font-black ${
                                    delta > 0
                                      ? "text-[#15803d]"
                                      : delta < 0
                                        ? "text-[#dc2626]"
                                        : "text-[#6b563c]"
                                  }`}
                                >
                                  {delta >= 0 ? `+${delta}` : delta}
                                </span>
                              </span>
                            );
                          })}
                        </div>
                      </div>

                      <button
                        type="button"
                        disabled={launchingRank !== null}
                        onClick={() => handleLaunchHighlight(hl)}
                        className="inline-flex w-full items-center justify-center gap-1.5 rounded-[4px] border border-[#155d41] bg-[#1b6e4e] px-3 py-1.5 text-xs font-black text-white hover:bg-[#14583e] disabled:opacity-50 cursor-pointer"
                      >
                        {isLaunching ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Play className="h-3.5 w-3.5" />
                        )}
                        一键重演此高光局
                      </button>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
