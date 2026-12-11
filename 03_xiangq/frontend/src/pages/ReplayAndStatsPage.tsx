import React, { useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Copy,
  Film,
  Moon,
  Pause,
  Play,
  RefreshCw,
  Sun,
  Trophy,
} from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { EvalBar } from "../components/board/EvalBar";
import { XiangqiBoard } from "../components/board/XiangqiBoard";
import { parseFenToSquares, reasonCodeToLabel } from "../lib/xiangqi";
import { useXiangqiStore } from "../store/useXiangqiStore";
import type { MoveRecord } from "../types/xiangqi";

export const ReplayAndStatsPage: React.FC = () => {
  const {
    theme,
    setTheme,
    setActivePage,
    replays,
    activeReplay,
    arenaSummary,
    fetchReplaysAndArena,
    loadReplay,
  } = useXiangqiStore();

  const searchParams = useMemo(() => new URLSearchParams(window.location.search), []);
  const isBroadcast = searchParams.get("broadcast") === "1";
  const replayParam = searchParams.get("replay");
  const autoPlayParam = searchParams.get("autoplay") === "1";
  const stepMs = Math.max(200, Number(searchParams.get("stepMs") || 650));

  const [tab, setTab] = useState<"replays" | "arena">("replays");
  const [stepIdx, setStepIdx] = useState<number>(0);
  const [playing, setPlaying] = useState<boolean>(false);
  const [flipped, setFlipped] = useState<boolean>(false);
  const [copiedPgn, setCopiedPgn] = useState<boolean>(false);

  const isObsidian = theme === "obsidian";

  useEffect(() => {
    const themeParam = searchParams.get("theme");
    if (themeParam === "obsidian" || themeParam === "paper") {
      setTheme(themeParam);
    }
    fetchReplaysAndArena();
    if (replayParam) {
      loadReplay(replayParam);
    }
  }, [fetchReplaysAndArena, loadReplay, replayParam, searchParams, setTheme]);

  const moveEvents = useMemo<MoveRecord[]>(() => {
    if (!activeReplay) return [];
    const list: MoveRecord[] = [];
    for (const ev of activeReplay.events) {
      if (ev.type === "move_applied" && ev.payload.move_record) {
        list.push(ev.payload.move_record as MoveRecord);
      }
    }
    return list;
  }, [activeReplay]);

  useEffect(() => {
    if (autoPlayParam && activeReplay) {
      setStepIdx(0);
      setPlaying(true);
    } else {
      setStepIdx(moveEvents.length);
      setPlaying(false);
    }
  }, [activeReplay, activeReplay?.header.replay_id, autoPlayParam, moveEvents.length]);

  useEffect(() => {
    if (!playing) return;
    if (stepIdx >= moveEvents.length) {
      setPlaying(false);
      return;
    }
    const t = window.setTimeout(() => setStepIdx((s) => s + 1), stepMs);
  return () => window.clearTimeout(t);
  }, [playing, stepIdx, moveEvents.length, stepMs]);

  const currentMove = stepIdx > 0 ? moveEvents[stepIdx - 1] : null;
  const currentSquares = useMemo(() => {
    if (!activeReplay) return parseFenToSquares("");
    if (!currentMove) return parseFenToSquares(activeReplay.header.initial_fen);
    return parseFenToSquares(currentMove.fen_after);
  }, [activeReplay, currentMove]);

  const evalChartData = useMemo(
    () =>
      moveEvents.map((m) => ({
        ply: m.ply,
        evalCp: Math.max(-1500, Math.min(1500, m.eval_cp ?? 0)),
        chinese: m.chinese,
      })),
    [moveEvents],
  );

  const handleCopyPgn = () => {
    if (!activeReplay?.pgn) return;
    navigator.clipboard?.writeText(activeReplay.pgn).catch(() => {});
    setCopiedPgn(true);
    window.setTimeout(() => setCopiedPgn(false), 1800);
  };

  if (isBroadcast) {
    const isDone = Boolean(activeReplay) && stepIdx >= moveEvents.length;
    const redName = String(activeReplay?.header.red?.name ?? "红方");
    const blackName = String(activeReplay?.header.black?.name ?? "黑方");
    return (
      <div
        data-broadcast-ready={activeReplay ? "true" : "false"}
        data-replay-done={isDone ? "true" : "false"}
        data-step-idx={stepIdx}
        data-total-steps={moveEvents.length}
        className={`flex h-screen w-screen items-center justify-center overflow-hidden p-8 ${
          isObsidian ? "hall-backdrop-obsidian text-[#f5ead6]" : "hall-backdrop-paper text-[#2a1c11]"
        }`}
      >
        <div className="flex h-full max-w-[1680px] items-center gap-8">
          <div className="h-[88vh] w-7 shrink-0">
            <EvalBar evalCp={currentMove?.eval_cp ?? 0} flipped={flipped} theme={theme} />
          </div>
          <div className="flex h-[90vh] flex-col items-center justify-center">
            <div className="mb-3 flex w-full items-center justify-between px-2 text-sm font-semibold">
              <span className="rounded-[2px] border border-[#d4a853]/40 bg-[#1a130e]/85 px-3 py-1 text-[#e8decb]">
                黑方 · {blackName}
              </span>
              <span className="rounded-[2px] border border-[#d4a853]/50 bg-[#1a130e]/85 px-3 py-1 font-mono text-xs text-[#d4a853]">
                {currentMove
                  ? `第 ${currentMove.ply} 步 · ${currentMove.chinese}`
                  : `开局 · ${stepIdx}/${moveEvents.length}`}
              </span>
              <span className="rounded-[2px] border border-[#c9372c]/50 bg-[#8f1616]/85 px-3 py-1 text-[#fff8e7]">
                红方 · {redName}
              </span>
            </div>
            <div className="aspect-[9/10] h-[82vh]">
              <XiangqiBoard
                squares={currentSquares}
                sideToMove={currentMove?.side === "RED" ? "BLACK" : "RED"}
                legalMovesUcci={[]}
                interactive={false}
                flipped={flipped}
                theme={theme}
                inCheck={Boolean(currentMove?.in_check)}
                lastMove={
                  currentMove
                    ? {
                        ucci: currentMove.ucci,
                        chinese: currentMove.chinese,
                        from_sq: currentMove.from_sq,
                        to_sq: currentMove.to_sq,
                        captured: currentMove.captured,
                      }
                    : null
                }
                selectedSq={null}
                onSelectSq={() => {}}
                onSubmitMove={() => {}}
              />
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      className={`flex min-h-screen flex-col ${
        isObsidian ? "hall-backdrop-obsidian" : "hall-backdrop-paper"
      }`}
    >
      <header
        className={`flex h-12 items-center justify-between border-b px-4 text-xs ${
          isObsidian
            ? "border-[#d4a853]/25 bg-[#150f0b]/95"
            : "border-[#b88d44]/40 bg-[#f6ecd8]/95"
        }`}
      >
        <div className="flex items-center gap-3">
          <button
            onClick={() => setActivePage("lobby")}
            className="inline-flex items-center gap-1 rounded-[2px] border border-current/20 px-2.5 py-1 hover:bg-[#d4a853]/15"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            返回大厅
          </button>

          <div className="flex items-center gap-1">
            <button
              onClick={() => setTab("replays")}
              className={`inline-flex items-center gap-1 rounded-[2px] px-3 py-1.5 font-semibold ${
                tab === "replays" ? "bg-[#d4a853]/20 text-[#b47c18]" : "opacity-70 hover:opacity-100"
              }`}
            >
              <Film className="h-3.5 w-3.5" />
              棋谱复盘 ({replays.length})
            </button>
            <button
              onClick={() => setTab("arena")}
              className={`inline-flex items-center gap-1 rounded-[2px] px-3 py-1.5 font-semibold ${
                tab === "arena" ? "bg-[#d4a853]/20 text-[#b47c18]" : "opacity-70 hover:opacity-100"
              }`}
            >
              <Trophy className="h-3.5 w-3.5" />
              多模型天梯榜
            </button>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => fetchReplaysAndArena()}
            className="rounded-[2px] border border-current/20 p-1.5 hover:bg-[#d4a853]/15"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
          <button
            onClick={() => setTheme(isObsidian ? "paper" : "obsidian")}
            className="rounded-[2px] border border-current/20 p-1.5 hover:bg-[#d4a853]/15"
          >
            {isObsidian ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
          </button>
        </div>
      </header>

      {tab === "replays" ? (
        <div className="mx-auto grid w-full max-w-6xl flex-1 gap-4 p-4 lg:grid-cols-[280px_1fr]">
          {/* Replay List */}
          <div
            className={`flex max-h-[82vh] flex-col rounded-[3px] p-3 text-xs ${
              isObsidian ? "gilt-plaque-obsidian" : "gilt-plaque-paper"
            }`}
          >
            <div className="mb-2 border-b border-current/15 pb-2 font-bold">
              历史对局 JSONL 录像
            </div>
            <div className="flex-1 space-y-1.5 overflow-y-auto">
              {replays.length === 0 ? (
                <div className="py-12 text-center opacity-55">暂无对局录像，完成一局后将自动归档</div>
              ) : (
                replays.map((rp) => {
                  const active = activeReplay?.header.replay_id === rp.replay_id;
                return (
                    <button
                      key={rp.replay_id}
                      onClick={() => loadReplay(rp.replay_id)}
                      className={`w-full rounded-[2px] border p-2 text-left transition-colors ${
                        active
                          ? "border-[#d4a853] bg-[#d4a853]/18"
                          : "border-current/15 hover:border-[#d4a853]/60"
                      }`}
                    >
                      <div className="flex items-center justify-between font-semibold">
                        <span className="truncate">
                          {rp.red_name} vs {rp.black_name}
                        </span>
                        <span className="ml-1 shrink-0 font-mono text-[10px] opacity-65">
                          {rp.total_plies}步
                        </span>
                      </div>
                      <div className="mt-1 flex items-center justify-between text-[10px] opacity-65">
                        <span>{rp.reason_code ? reasonCodeToLabel(rp.reason_code) : rp.rule_id}</span>
                        <span>{rp.winner ?? "—"}</span>
                      </div>
                    </button>
                  );
                })
              )}
            </div>
          </div>

          {/* Replay Player & Eval Curve */}
          <div
            className={`flex flex-col gap-4 rounded-[3px] p-4 ${
              isObsidian ? "gilt-plaque-obsidian" : "gilt-plaque-paper"
            }`}
          >
            {!activeReplay ? (
              <div className="flex flex-1 items-center justify-center py-24 text-sm opacity-55">
                请从左侧选择一盘录像开始复盘
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-current/15 pb-2 text-xs">
                  <div>
                    <span className="font-bold">
                      {String(activeReplay.header.red?.name ?? "红方")} vs{" "}
                      {String(activeReplay.header.black?.name ?? "黑方")}
                    </span>
                    <span className="ml-2 font-mono opacity-60">{activeReplay.header.replay_id}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => setFlipped((v) => !v)}
                      className="rounded-[2px] border border-current/20 px-2 py-1 hover:bg-[#d4a853]/15"
                    >
                      翻转视角
                    </button>
                    <button
                      onClick={handleCopyPgn}
                      className="inline-flex items-center gap-1 rounded-[2px] border border-current/20 px-2 py-1 hover:bg-[#d4a853]/15"
                    >
                      <Copy className="h-3 w-3" />
                      {copiedPgn ? "已复制 PGN" : "复制 PGN"}
                    </button>
                  </div>
                </div>

                <div className="grid gap-4 md:grid-cols-[auto_1fr] md:items-start">
                  <div className="flex items-stretch justify-center gap-2">
                    <EvalBar
                      evalCp={currentMove?.eval_cp ?? 0}
                      flipped={flipped}
                      theme={theme}
                    />
                    <div className="w-[380px] sm:w-[440px]">
                      <XiangqiBoard
                        squares={currentSquares}
                        sideToMove={currentMove?.side === "RED" ? "BLACK" : "RED"}
                        legalMovesUcci={[]}
                        interactive={false}
                        flipped={flipped}
                        theme={theme}
                        inCheck={Boolean(currentMove?.in_check)}
                        lastMove={
                          currentMove
                            ? {
                                ucci: currentMove.ucci,
                                chinese: currentMove.chinese,
                                from_sq: currentMove.from_sq,
                                to_sq: currentMove.to_sq,
                                captured: currentMove.captured,
                              }
                            : null
                        }
                        selectedSq={null}
                        onSelectSq={() => {}}
                        onSubmitMove={() => {}}
                        compact
                      />
                    </div>
                  </div>

                  {/* Scrubber + Eval Chart */}
                  <div className="flex flex-col gap-3 text-xs">
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => setStepIdx((s) => Math.max(0, s - 1))}
                        className="rounded-[2px] border border-current/20 p-1.5 hover:bg-[#d4a853]/15"
                      >
                        <ChevronLeft className="h-4 w-4" />
                      </button>
                      <button
                        onClick={() => {
                          if (stepIdx >= moveEvents.length) setStepIdx(0);
                          setPlaying((p) => !p);
                        }}
                        className="seal-button inline-flex items-center gap-1 rounded-[2px] px-3 py-1.5 font-semibold"
                      >
                        {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                        {playing ? "暂停" : "自动回放"}
                      </button>
                      <button
                        onClick={() => setStepIdx((s) => Math.min(moveEvents.length, s + 1))}
                        className="rounded-[2px] border border-current/20 p-1.5 hover:bg-[#d4a853]/15"
                      >
                        <ChevronRight className="h-4 w-4" />
                      </button>
                      <span className="ml-auto font-mono">
                        步数 {stepIdx} / {moveEvents.length}
                        {currentMove ? ` · ${currentMove.chinese}` : " · 初始局面"}
                      </span>
                    </div>

                    <input
                      type="range"
                      min={0}
                      max={moveEvents.length}
                      value={stepIdx}
                      onChange={(e) => {
                        setPlaying(false);
                        setStepIdx(Number(e.target.value));
                      }}
                      className="w-full accent-[#b91c1c]"
                    />

                    {/* Recharts Eval Curve */}
                    <div className="h-48 w-full rounded-[2px] border border-current/15 p-2">
                      <div className="mb-1 text-[11px] font-semibold opacity-70">局势评估走势（红方视角 cp）</div>
                      <ResponsiveContainer width="100%" height="88%">
                        <LineChart data={evalChartData}>
                          <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                          <XAxis dataKey="ply" tick={{ fontSize: 10 }} />
                          <YAxis domain={[-1200, 1200]} tick={{ fontSize: 10 }} width={36} />
                          <ReferenceLine y={0} stroke="#d4a853" strokeDasharray="4 4" />
                          <Tooltip />
                          <Line
                            type="monotone"
                            dataKey="evalCp"
                            stroke="#c92424"
                            strokeWidth={2}
                            dot={false}
                          />
                        </LineChart>
                      </ResponsiveContainer>
                    </div>
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      ) : (
        <div className="mx-auto w-full max-w-5xl flex-1 p-4">
          <div
            className={`rounded-[3px] p-5 text-xs ${
              isObsidian ? "gilt-plaque-obsidian" : "gilt-plaque-paper"
            }`}
          >
            <div className="mb-4 flex items-center justify-between border-b border-current/15 pb-3">
              <div>
                <h2 className="text-base font-bold">多大模型中国象棋策略天梯总榜</h2>
                <p className="mt-0.5 opacity-65">
                  Phase 6 批量模拟完成后自动汇聚 BayesElo、胜率、耗时与代码技术画像
                </p>
              </div>
              {arenaSummary?.updated_at && (
                <span className="font-mono opacity-60">更新：{arenaSummary.updated_at}</span>
              )}
            </div>

            {!arenaSummary || !arenaSummary.available || arenaSummary.leaderboard.length === 0 ? (
              <div className="py-16 text-center opacity-60">
                暂无正式多模型天梯战报（完成 Phase 5–6 策略生成与大样本模拟后自动呈现）
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="border-b border-current/20 text-[11px] opacity-75">
                      <th className="py-2 pr-3">排名</th>
                      <th className="py-2 pr-3">模型策略</th>
                      <th className="py-2 pr-3">ELO (±CI95)</th>
                      <th className="py-2 pr-3">盘数 (胜/和/负)</th>
                      <th className="py-2 pr-3">积分胜率</th>
                      <th className="py-2 pr-3">均步耗时</th>
                    </tr>
                  </thead>
                  <tbody>
                    {arenaSummary.leaderboard.map((row) => (
                      <tr key={row.strategy_id} className="border-b border-current/10">
                        <td className="py-2 pr-3 font-mono font-bold">#{row.rank}</td>
                        <td className="py-2 pr-3 font-semibold">{row.display_name}</td>
                        <td className="py-2 pr-3 font-mono font-bold text-[#c92424]">
                          {Math.round(row.elo)}
                          {row.ci95 ? ` ±${Math.round(row.ci95)}` : ""}
                        </td>
                        <td className="py-2 pr-3 font-mono">
                          {row.games} ({row.wins}/{row.draws}/{row.losses})
                        </td>
                        <td className="py-2 pr-3 font-mono">{(row.win_rate * 100).toFixed(1)}%</td>
                        <td className="py-2 pr-3 font-mono">{row.avg_ms.toFixed(1)} ms</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
