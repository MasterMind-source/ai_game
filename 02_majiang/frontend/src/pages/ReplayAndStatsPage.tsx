import React, { useEffect, useState } from "react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
  Legend,
} from "recharts";
import {
  BarChart3,
  ChevronLeft,
  ChevronRight,
  Film,
  Pause,
  Play,
  RefreshCw,
} from "lucide-react";
import { api } from "../services/api";
import { useGameStore } from "../stores/gameStore";
import type { BatchReport, ReplayBundle, ReplayListItem } from "../types/majiang";

export const ReplayAndStatsPage: React.FC = () => {
  const { meta, selectedReplayFile, setSelectedReplayFile } = useGameStore();
  const [subTab, setSubTab] = useState<"replay" | "stats">("replay");

  const [replays, setReplays] = useState<ReplayListItem[]>([]);
  const [bundle, setBundle] = useState<ReplayBundle | null>(null);
  const [cursor, setCursor] = useState<number>(0);
  const [playing, setPlaying] = useState<boolean>(false);

  const [batchRule, setBatchRule] = useState<string>(meta?.default_rule_id ?? "sichuan_blood");
  const [batchRounds, setBatchRounds] = useState<number>(30);
  const [batchRunning, setBatchRunning] = useState<boolean>(false);
  const [batchReport, setBatchReport] = useState<BatchReport | null>(null);
  const [batchError, setBatchError] = useState<string | null>(null);

  const loadReplayList = async () => {
    try {
      const { replays: list } = await api.listReplays();
      setReplays(list);
      if (selectedReplayFile) {
        openReplay(selectedReplayFile);
      } else if (list.length > 0 && !bundle) {
        openReplay(list[0].filename);
      }
    } catch {
      // ignore initial load error
    }
  };

  const openReplay = async (filename: string) => {
    setSelectedReplayFile(filename);
    setPlaying(false);
    try {
      const data = await api.getReplay(filename);
      setBundle(data);
      setCursor(0);
    } catch {
      setBundle(null);
    }
  };

  useEffect(() => {
    loadReplayList();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!playing || !bundle) return;
    if (cursor >= bundle.events.length - 1) {
      setPlaying(false);
      return;
    }
    const timer = window.setTimeout(() => {
      setCursor((c) => Math.min(c + 1, bundle.events.length - 1));
    }, 320);
    return () => window.clearTimeout(timer);
  }, [playing, cursor, bundle]);

  const handleRunBatch = async () => {
    setBatchRunning(true);
    setBatchError(null);
    try {
      const res = await api.runBatch({
        rule_id: batchRule,
        seat_strategies: [
          "greedy_shanten",
          "balanced_defensive",
          "random_valid",
          "random_valid",
        ],
        num_rounds: batchRounds,
        base_seed: 42,
        rotate_seats: true,
        export_report: true,
      });
      setBatchReport(res.report);
    } catch (err) {
      setBatchError(err instanceof Error ? err.message : "批量模拟失败");
    } finally {
      setBatchRunning(false);
    }
  };

  const chartData = batchReport
    ? Object.entries(batchReport.by_strategy).map(([sid, m]) => ({
        strategy: sid,
        胡牌率: Number((m.win_rate * 100).toFixed(1)),
        点炮率: Number((m.deal_in_rate * 100).toFixed(1)),
        场均净分: m.avg_score,
      }))
    : [];

  return (
    <div className="hall-backdrop flex-1">
      <div className="mx-auto max-w-6xl space-y-4 p-5">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setSubTab("replay")}
            className={`inline-flex items-center gap-1.5 rounded-[3px] border px-4 py-2 text-xs font-bold tracking-wider transition cursor-pointer ${
              subTab === "replay"
                ? "border-[#155d41] bg-[#1b6e4e] text-white shadow-sm"
                : "border-[#dac7a5] bg-white text-[#5c4934] hover:border-[#b8832a]"
            }`}
          >
            <Film className="h-3.5 w-3.5" />
            录像回放 (JSONL)
          </button>
          <button
            type="button"
            onClick={() => setSubTab("stats")}
            className={`inline-flex items-center gap-1.5 rounded-[3px] border px-4 py-2 text-xs font-bold tracking-wider transition cursor-pointer ${
              subTab === "stats"
                ? "border-[#155d41] bg-[#1b6e4e] text-white shadow-sm"
                : "border-[#dac7a5] bg-white text-[#5c4934] hover:border-[#b8832a]"
            }`}
          >
            <BarChart3 className="h-3.5 w-3.5" />
            批量策略统计
          </button>
        </div>

        {subTab === "replay" ? (
          <div className="grid gap-4 lg:grid-cols-[270px_1fr]">
            <div className="gilt-panel rounded-[5px] p-4">
              <div className="mb-3 flex items-center justify-between border-b border-[#e2d3b8] pb-2">
                <span className="text-xs font-black text-[#8a5713]">历史录像 ({replays.length})</span>
                <button
                  type="button"
                  onClick={loadReplayList}
                  className="p-1 text-[#7c6448] hover:text-[#2a1f14] cursor-pointer"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                </button>
              </div>
              <div className="max-h-[520px] space-y-1.5 overflow-y-auto">
                {replays.map((r) => (
                  <button
                    key={r.filename}
                    type="button"
                    onClick={() => openReplay(r.filename)}
                    className={`w-full rounded-[3px] border p-2.5 text-left text-xs transition cursor-pointer ${
                      selectedReplayFile === r.filename
                        ? "border-[#c79a4b] bg-[#fdf3dc] text-[#2a1f14]"
                        : "border-[#e0d1b5] bg-white text-[#4a3928] hover:border-[#b8832a]"
                    }`}
                  >
                    <div className="truncate font-mono font-semibold">{r.filename}</div>
                    <div className="mt-0.5 text-[11px] text-[#7c6448]">
                      {String(r.header.display_name ?? r.header.rule_id ?? "麻将对局")} ·{" "}
                      {(r.size_bytes / 1024).toFixed(1)} KB
                    </div>
                  </button>
                ))}
                {replays.length === 0 && (
                  <div className="py-10 text-center text-xs text-[#826c50]">暂无回放记录</div>
                )}
              </div>
            </div>

            <div className="gilt-panel rounded-[5px] p-5 space-y-4">
              {bundle ? (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e2d3b8] pb-3">
                    <div>
                      <h3 className="font-black text-[#2a1f14]">
                        {String(bundle.header.display_name ?? bundle.header.rule_id ?? selectedReplayFile)}
                      </h3>
                      <p className="text-xs text-[#7c6448]">
                        共 {bundle.events.length} 条事件 · {bundle.settlements.length} 条结算
                      </p>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setCursor((c) => Math.max(0, c - 1))}
                        className="rounded-[3px] border border-[#d6c29f] bg-white p-1.5 text-[#5c4934] hover:border-[#b8832a] cursor-pointer"
                      >
                        <ChevronLeft className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setPlaying((p) => !p)}
                        className="inline-flex items-center gap-1 rounded-[3px] border border-[#155d41] bg-[#1b6e4e] px-3 py-1.5 text-xs font-bold text-white hover:bg-[#14583e] cursor-pointer"
                      >
                        {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                        {playing ? "暂停" : "播放"}
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          setCursor((c) => Math.min(bundle.events.length - 1, c + 1))
                        }
                        className="rounded-[3px] border border-[#d6c29f] bg-white p-1.5 text-[#5c4934] hover:border-[#b8832a] cursor-pointer"
                      >
                        <ChevronRight className="h-4 w-4" />
                      </button>
                    </div>
                  </div>

                  <div className="flex items-center gap-3 text-xs text-[#7c6448]">
                    <span className="font-mono font-bold text-[#1b6e4e]">
                      {cursor + 1} / {Math.max(1, bundle.events.length)}
                    </span>
                    <input
                      type="range"
                      min={0}
                      max={Math.max(0, bundle.events.length - 1)}
                      value={cursor}
                      onChange={(e) => {
                        setPlaying(false);
                        setCursor(Number(e.target.value));
                      }}
                      className="flex-1 accent-[#1b6e4e]"
                    />
                  </div>

                  <div className="max-h-[340px] space-y-1 overflow-y-auto rounded-[4px] border border-[#e0d1b5] bg-[#faf4e8] p-3 font-mono text-xs">
                    {bundle.events.slice(Math.max(0, cursor - 15), cursor + 1).map((ev) => (
                      <div
                        key={ev.seq}
                        className={`rounded-[3px] px-2.5 py-1.5 ${
                          ev.seq === bundle.events[cursor]?.seq
                            ? "border border-[#c79a4b] bg-white text-[#2a1f14] shadow-xs"
                            : "text-[#6e5a42]"
                        }`}
                      >
                        <span className="mr-2 text-[#9a8466]">#{ev.seq}</span>
                        <span className="mr-2 font-bold text-[#1b6e4e]">[{ev.event_type}]</span>
                        <span>
                          {ev.seat !== null ? `S${ev.seat} ` : ""}
                          {JSON.stringify(ev.payload)}
                        </span>
                      </div>
                    ))}
                  </div>

                  {bundle.settlements.length > 0 && (
                    <div className="rounded-[4px] border border-[#dfcea9] bg-[#fef7e4] p-3 text-xs text-[#2a1f14]">
                      <div className="font-black text-[#8a5713]">结算摘要</div>
                      <div className="mt-1 font-mono text-[11px] text-[#5c4934]">
                        胡牌席位：{JSON.stringify(bundle.settlements[0].winners)} · 得分变动：
                        {JSON.stringify(bundle.settlements[0].score_deltas)}
                      </div>
                    </div>
                  )}
                </>
              ) : (
                <div className="py-16 text-center text-sm text-[#826c50]">
                  请从左侧选择录像文件。
                </div>
              )}
            </div>
          </div>
        ) : (
          <div className="gilt-panel rounded-[5px] p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#e2d3b8] pb-4">
              <div className="flex flex-wrap items-center gap-2.5 text-xs">
                <select
                  value={batchRule}
                  onChange={(e) => setBatchRule(e.target.value)}
                  className="rounded-[3px] border border-[#d6c29f] bg-white px-3 py-2 text-[#2a1f14]"
                >
                  {(meta?.rules ?? []).map((r) => (
                    <option key={r.rule_id} value={r.rule_id}>
                      {r.display_name} ({r.rule_id})
                    </option>
                  ))}
                </select>

                <select
                  value={batchRounds}
                  onChange={(e) => setBatchRounds(Number(e.target.value))}
                  className="rounded-[3px] border border-[#d6c29f] bg-white px-3 py-2 text-[#2a1f14]"
                >
                  <option value={20}>20 局快速对比</option>
                  <option value={50}>50 局标准对比</option>
                  <option value={100}>100 局深度对比</option>
                </select>
              </div>

              <button
                type="button"
                disabled={batchRunning}
                onClick={handleRunBatch}
                className="seal-button rounded-[3px] px-5 py-2 text-xs font-bold tracking-wider text-white disabled:opacity-50 cursor-pointer"
              >
                {batchRunning ? "模拟计算中…" : "跑批量策略对比"}
              </button>
            </div>

            {batchError && (
              <div className="rounded-[3px] border border-[#fca5a5] bg-[#fef2f2] p-3 text-xs text-[#b91c1c]">
                {batchError}
              </div>
            )}

            {batchReport ? (
              <div className="space-y-5">
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
                  <div className="rounded-[4px] border border-[#e0d1b5] bg-white p-3">
                    <div className="text-[#7c6448]">耗时 / 局均</div>
                    <div className="mt-1 font-mono text-lg font-black text-[#15803d]">
                      {batchReport.elapsed_seconds}s ({batchReport.ms_per_round}ms)
                    </div>
                  </div>
                  <div className="rounded-[4px] border border-[#e0d1b5] bg-white p-3">
                    <div className="text-[#7c6448]">总胡牌人次</div>
                    <div className="mt-1 font-mono text-lg font-black text-[#b87b1e]">
                      {batchReport.summary.total_wins} (均 {batchReport.summary.avg_wins_per_round})
                    </div>
                  </div>
                  <div className="rounded-[4px] border border-[#e0d1b5] bg-white p-3">
                    <div className="text-[#7c6448]">无胡流局</div>
                    <div className="mt-1 font-mono text-lg font-black text-[#2a1f14]">
                      {batchReport.summary.zero_win_draws} 局
                    </div>
                  </div>
                  <div className="rounded-[4px] border border-[#e0d1b5] bg-white p-3">
                    <div className="text-[#7c6448]">总开杠</div>
                    <div className="mt-1 font-mono text-lg font-black text-[#0369a1]">
                      {batchReport.summary.total_gangs}
                    </div>
                  </div>
                </div>

                <div className="h-72 w-full rounded-[4px] border border-[#e0d1b5] bg-white p-4">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e8dcc4" />
                      <XAxis dataKey="strategy" stroke="#6e5a42" fontSize={12} />
                      <YAxis stroke="#6e5a42" fontSize={12} />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#fffdf7",
                          borderColor: "#c79a4b",
                          borderRadius: "4px",
                          fontSize: "12px",
                          color: "#2a1f14",
                        }}
                      />
                      <Legend wrapperStyle={{ fontSize: "12px" }} />
                      <Bar dataKey="胡牌率" fill="#1b6e4e" radius={[2, 2, 0, 0]} />
                      <Bar dataKey="点炮率" fill="#c82323" radius={[2, 2, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            ) : (
              <div className="py-12 text-center text-sm text-[#826c50]">
                点击右上角按钮即可在后端高速运行策略对比模拟，并导出 JSON/Markdown 战报。
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
