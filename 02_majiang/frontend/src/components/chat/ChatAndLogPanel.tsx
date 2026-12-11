import React, { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Activity, AlertTriangle, MessageSquare, ScrollText, X } from "lucide-react";
import { useGameStore } from "../../stores/gameStore";
import type { ChatMessage, GameEventRecord, LLMTelemetry } from "../../types/majiang";

export const SeatSpeechBubble: React.FC<{ message?: ChatMessage | null }> = ({ message }) => (
  <AnimatePresence>
    {message && (
      <motion.div
        key={`${message.seat}-${message.turn}-${message.text}`}
        initial={{ opacity: 0, y: 6, scale: 0.94 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: -4, scale: 0.94 }}
        transition={{ duration: 0.2 }}
        className="pointer-events-none z-20 max-w-[240px] rounded-[4px] border border-[#d4a853] bg-[#fffdf7]/96 px-3 py-1.5 text-sm font-bold leading-snug text-[#2a1f14] shadow-lg"
      >
        {message.text}
      </motion.div>
    )}
  </AnimatePresence>
);

function formatEventText(ev: GameEventRecord): string {
  const seatTag = ev.seat !== null && ev.seat !== undefined ? `S${ev.seat}` : "桌台";
  const p = ev.payload ?? {};
  switch (ev.event_type) {
    case "round_start":
      return `开局：${String(p.display_name ?? p.rule_id)}（Seed ${String(p.seed)}）`;
    case "dice_roll": {
      const diceArr = Array.isArray(p.dice) ? p.dice : [];
      return `庄家掷骰：${diceArr.join(" + ")} = ${String(p.sum ?? "")} 点（S${String(p.open_seat ?? 0)} 开门留 ${String(p.open_stack ?? 0)} 墩）`;
    }
    case "deal":
      return `发牌完成，余牌 ${String(p.wall_remaining)} 张`;
    case "swap_three":
      return `换三张完成（${String(p.direction)}）`;
    case "ding_que":
      return `定缺：${JSON.stringify(p.ding_que)}`;
    case "draw":
      return `${seatTag} 摸 ${String(p.tile ?? "")}${p.from_back ? "(补)" : ""}`;
    case "discard":
      return `${seatTag} 打 ${String(p.tile ?? "")}${p.reasoning ? ` · ${String(p.reasoning)}` : ""}`;
    case "peng":
      return `${seatTag} 碰 ${String(p.tile ?? "")} ← S${String(p.from_seat)}`;
    case "chi":
      return `${seatTag} 吃 ${JSON.stringify(p.tiles)}`;
    case "gang_ming":
      return `${seatTag} 明杠 ${String(p.tile ?? "")}`;
    case "gang_an":
      return `${seatTag} 暗杠 ${String(p.tile ?? "")}`;
    case "gang_bu":
      return `${seatTag} 补杠 ${String(p.tile ?? "")}`;
    case "rob_gang":
      return `★ ${seatTag} 抢杠胡 ${String(p.tile ?? "")} ← S${String(p.from_seat)}`;
    case "win":
      return `★ ${seatTag} 胡牌！${String(p.win_kind)} ${String(p.win_tile ?? "")}（+${String(p.points)}）`;
    case "chat":
      return `「${String(p.name ?? seatTag)}」${String(p.text ?? "")}`;
    case "cheat_used":
      return `[审计] 启用人工作弊/辅助`;
    case "exhaustive_draw":
      return `流局结算（花猪：${JSON.stringify(p.flower_pigs ?? [])}）`;
    case "round_end":
      return `本局终了`;
    default:
      return `${seatTag} ${ev.event_type}`;
  }
}

export const ChatAndLogPanel: React.FC<{
  chats: ChatMessage[];
  events: GameEventRecord[];
  telemetry?: LLMTelemetry | null;
  onClose?: () => void;
}> = ({ chats, events, telemetry = null, onClose }) => {
  const [mode, setMode] = useState<"chat" | "events" | "telemetry">("chat");
  const llmConnected = useGameStore((s) => Boolean(s.meta?.llm_status?.connected));

  return (
    <div className="flex h-full flex-col border-l border-[#d8c4a0] bg-[#fffcf6] shadow-xl">
      <div className="flex items-center justify-between border-b border-[#e2d3b8] bg-[#faf4e8] px-2.5 py-2">
        <div className="flex flex-1 gap-1">
          <button
            type="button"
            onClick={() => setMode("chat")}
            className={`flex-1 inline-flex items-center justify-center gap-1 rounded-[3px] py-1.5 text-[11px] font-bold transition cursor-pointer ${
              mode === "chat"
                ? "border border-[#c79a4b] bg-[#fdf3dc] text-[#8a5713]"
                : "text-[#7c6448] hover:text-[#2a1f14]"
            }`}
          >
            <MessageSquare className="h-3 w-3" />
            发言 ({chats.length})
          </button>
          <button
            type="button"
            onClick={() => setMode("events")}
            className={`flex-1 inline-flex items-center justify-center gap-1 rounded-[3px] py-1.5 text-[11px] font-bold transition cursor-pointer ${
              mode === "events"
                ? "border border-[#c79a4b] bg-[#fdf3dc] text-[#8a5713]"
                : "text-[#7c6448] hover:text-[#2a1f14]"
            }`}
          >
            <ScrollText className="h-3 w-3" />
            日志 ({events.length})
          </button>
          <button
            type="button"
            onClick={() => setMode("telemetry")}
            className={`flex-1 inline-flex items-center justify-center gap-1 rounded-[3px] py-1.5 text-[11px] font-bold transition cursor-pointer ${
              mode === "telemetry"
                ? "border border-[#155d41] bg-[#1b6e4e] text-white"
                : "text-[#7c6448] hover:text-[#2a1f14]"
            }`}
          >
            <Activity className="h-3 w-3" />
            遥测
          </button>
        </div>
        {onClose && (
          <button
            type="button"
            onClick={onClose}
            className="ml-1.5 p-1 text-[#7c6448] hover:text-[#2a1f14] cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-2 text-sm">
        {mode === "chat" ? (
          chats.length === 0 ? (
            <div className="space-y-3 py-8 text-center text-[#826c50] font-bold">
              {!llmConnected && (
                <div className="mx-1 flex items-start gap-2 rounded-[4px] border border-[#d99b38]/50 bg-[#fef8e8] p-2.5 text-left text-xs leading-relaxed text-[#784b0f]">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#d97706]" />
                  <div>
                    <div className="font-black text-[#9a5b0c]">当前未接入外部大模型 AI</div>
                    <p className="mt-0.5 font-medium text-[#784b0f]/90">
                      在顶栏打开「AI 模型接入中心」配置 API，并在大厅将席位设为「实时 LLM」且开启发言，即可看到实时博弈对话。
                    </p>
                  </div>
                </div>
              )}
              <div>暂无桌台发言</div>
            </div>
          ) : (
            [...chats].reverse().map((c, idx) => (
              <div
                key={`${c.seat}-${c.turn}-${idx}`}
                className="rounded-[4px] border border-[#e0d1b5] bg-[#faf4e8] p-2.5"
              >
                <div className="mb-1 flex items-center justify-between text-xs">
                  <span className="font-black text-[#9a5b0c]">
                    S{c.seat} · {c.name}
                  </span>
                  <span className="font-mono font-bold text-[#826c50]">T{c.turn}</span>
                </div>
                <p className="font-semibold text-[#2a1f14] leading-relaxed">{c.text}</p>
              </div>
            ))
          )
        ) : mode === "events" ? (
          [...events].reverse().map((ev) => (
            <div
              key={ev.seq}
              className="border-b border-[#ece0cb] py-1.5 text-xs font-bold text-[#3b2e20]"
            >
              <span className="mr-1.5 font-mono text-[11px] font-bold text-[#8a7558]">#{ev.seq}</span>
              <span>{formatEventText(ev)}</span>
            </div>
          ))
        ) : (
          <div className="space-y-3 text-xs">
            {telemetry ? (
              <>
                <div className="grid grid-cols-3 gap-1.5 rounded-[4px] border border-[#dfcea9] bg-[#faf4e8] p-2.5 text-center">
                  <div>
                    <div className="text-[10px] text-[#7c6448]">总调用</div>
                    <div className="font-mono text-base font-black text-[#9a6318]">
                      {telemetry.totals.llm_calls}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-[#7c6448]">兜底次数</div>
                    <div className="font-mono text-base font-black text-[#dc2626]">
                      {telemetry.totals.fallbacks}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-[#7c6448]">总 Tokens</div>
                    <div className="font-mono text-base font-black text-[#15803d]">
                      {telemetry.totals.total_tokens}
                    </div>
                  </div>
                </div>

                {telemetry.seats.length > 0 && (
                  <div className="space-y-2">
                    <div className="text-[11px] font-bold text-[#7c6448]">实时 LLM 席位遥测</div>
                    {telemetry.seats.map((st) => (
                      <div
                        key={st.seat}
                        className="rounded-[4px] border border-[#e0d1b5] bg-white p-2.5 space-y-1"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-bold text-[#2a1f14]">
                            S{st.seat} · {st.name}
                          </span>
                          <span className="font-mono text-[10px] text-[#9a6318]">{st.model}</span>
                        </div>
                        <div className="grid grid-cols-2 gap-1 font-mono text-[11px] text-[#5c4934]">
                          <span>调用：{st.llm_calls} 次</span>
                          <span>均耗：{st.avg_latency_ms}ms</span>
                          <span>兜底：{st.fallbacks} 次</span>
                          <span>Tokens：{st.prompt_tokens}+{st.completion_tokens}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                <div className="rounded-[4px] border border-[#d8b4fe] bg-[#faf5ff] p-2.5 space-y-1">
                  <div className="font-bold text-[#7e22ce]">AI 军师遥测</div>
                  <div className="grid grid-cols-2 gap-1 font-mono text-[11px] text-[#5c4934]">
                    <span>总分析：{telemetry.advisor.calls} 次</span>
                    <span>LLM 调用：{telemetry.advisor.llm_calls} 次</span>
                    <span>均耗：{telemetry.advisor.avg_latency_ms}ms</span>
                    <span>自动取消：{telemetry.advisor.cancelled} 次</span>
                    <span>兜底：{telemetry.advisor.fallbacks} 次</span>
                    <span>
                      Tokens：{telemetry.advisor.prompt_tokens}+{telemetry.advisor.completion_tokens}
                    </span>
                  </div>
                </div>
              </>
            ) : (
              <div className="py-8 text-center text-[#826c50]">暂无遥测数据</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
