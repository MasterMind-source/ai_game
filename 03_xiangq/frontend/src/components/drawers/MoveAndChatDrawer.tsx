import React, { useState } from "react";
import { BookOpen, MessageSquare, RotateCcw, X } from "lucide-react";
import { formatEvalCp } from "../../lib/xiangqi";
import type { ChatMessage, MoveRecord, ThemeMode } from "../../types/xiangqi";

interface MoveAndChatDrawerProps {
  moves: MoveRecord[];
  chatMessages: ChatMessage[];
  inspectPly: number | null;
  onInspectPly: (ply: number | null) => void;
  onClose: () => void;
  theme: ThemeMode;
}

export const MoveAndChatDrawer: React.FC<MoveAndChatDrawerProps> = ({
  moves,
  chatMessages,
  inspectPly,
  onInspectPly,
  onClose,
  theme,
}) => {
  const [tab, setTab] = useState<"moves" | "chat">("moves");
  const isObsidian = theme === "obsidian";

  // Pair moves into Red / Black turns
  const pairs: Array<{ round: number; red?: MoveRecord; black?: MoveRecord }> = [];
  for (const mv of moves) {
    if (mv.side === "RED") {
      pairs.push({ round: pairs.length + 1, red: mv });
    } else {
      const last = pairs[pairs.length - 1];
      if (last && !last.black) {
        last.black = mv;
      } else {
        pairs.push({ round: pairs.length + 1, black: mv });
      }
    }
  }

  return (
    <aside
      className={`flex h-full w-72 shrink-0 flex-col border-l text-xs lg:w-80 ${
        isObsidian
          ? "border-[#d4a853]/25 bg-[#150f0b]/96 text-[#efe2c6]"
          : "border-[#b88d44]/40 bg-[#f9f2e4]/96 text-[#2d1e12]"
      }`}
    >
      <div className="flex items-center justify-between border-b border-current/15 px-3 py-2">
        <div className="flex items-center gap-1">
          <button
            onClick={() => setTab("moves")}
            className={`inline-flex items-center gap-1 rounded-[2px] px-2.5 py-1 font-semibold ${
              tab === "moves"
                ? "bg-[#d4a853]/20 text-[#b47c18]"
                : "opacity-65 hover:opacity-100"
            }`}
          >
            <BookOpen className="h-3.5 w-3.5" />
            中文棋谱 ({moves.length})
          </button>
          <button
            onClick={() => setTab("chat")}
            className={`inline-flex items-center gap-1 rounded-[2px] px-2.5 py-1 font-semibold ${
              tab === "chat"
                ? "bg-[#d4a853]/20 text-[#b47c18]"
                : "opacity-65 hover:opacity-100"
            }`}
          >
            <MessageSquare className="h-3.5 w-3.5" />
            棋桌发言 ({chatMessages.length})
          </button>
        </div>

        <button onClick={onClose} className="rounded-[2px] p-1 opacity-70 hover:opacity-100">
          <X className="h-3.5 w-3.5" />
        </button>
      </div>

      {inspectPly !== null && (
        <div className="flex items-center justify-between border-b border-[#d4a853]/35 bg-[#d4a853]/15 px-3 py-1.5 text-[11px]">
          <span>正在查看历史第 {inspectPly} 步局面</span>
          <button
            onClick={() => onInspectPly(null)}
            className="inline-flex items-center gap-1 font-semibold underline"
          >
            <RotateCcw className="h-3 w-3" />
            回到最新
          </button>
        </div>
      )}

      {tab === "moves" ? (
        <div className="flex-1 overflow-y-auto p-2">
          {pairs.length === 0 ? (
            <div className="py-12 text-center opacity-50">对局尚未落子</div>
          ) : (
            <div className="space-y-1">
              {pairs.map((row) => (
                <div
                  key={row.round}
                  className="grid grid-cols-[32px_1fr_1fr] items-center gap-1 rounded-[2px] px-1 py-0.5 hover:bg-[#d4a853]/10"
                >
                  <span className="font-mono text-[11px] opacity-50">{row.round}.</span>
                  {row.red ? (
                    <button
                      onClick={() => onInspectPly(row.red!.ply === moves[moves.length - 1]?.ply ? null : row.red!.ply)}
                      className={`flex items-center justify-between rounded-[2px] px-2 py-1 text-left ${
                        inspectPly === row.red.ply
                          ? "bg-[#b91c1c] text-[#fff8e7]"
                          : "hover:bg-[#b91c1c]/15"
                      }`}
                    >
                      <span className="font-semibold">{row.red.chinese}</span>
                      <span className="font-mono text-[10px] opacity-65">
                        {row.red.elapsed_ms > 0 ? `${Math.round(row.red.elapsed_ms)}ms` : ""}
                      </span>
                    </button>
                  ) : (
                    <span className="px-2 opacity-30">—</span>
                  )}

                  {row.black ? (
                    <button
                      onClick={() => onInspectPly(row.black!.ply === moves[moves.length - 1]?.ply ? null : row.black!.ply)}
                      className={`flex items-center justify-between rounded-[2px] px-2 py-1 text-left ${
                        inspectPly === row.black.ply
                          ? "bg-[#1f3a32] text-[#e6f7f0]"
                          : "hover:bg-emerald-700/15"
                      }`}
                    >
                      <span className="font-semibold">{row.black.chinese}</span>
                      <span className="font-mono text-[10px] opacity-65">
                        {row.black.elapsed_ms > 0 ? `${Math.round(row.black.elapsed_ms)}ms` : ""}
                      </span>
                    </button>
                  ) : (
                    <span className="px-2 opacity-30">—</span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="flex-1 space-y-2 overflow-y-auto p-3">
          {chatMessages.length === 0 ? (
            <div className="py-12 text-center opacity-55">
              暂无棋桌发言
              <p className="mt-1 text-[11px] opacity-75">仅实时 LLM 模式开启发言开关后可产生棋桌对话</p>
            </div>
          ) : (
            chatMessages.map((msg, idx) => (
              <div
                key={`${msg.ply}-${idx}`}
                className="rounded-[2px] border border-current/15 p-2"
              >
                <div className="mb-1 flex items-center justify-between text-[11px] opacity-75">
                  <span className={msg.side === "RED" ? "font-bold text-red-500" : "font-bold text-emerald-500"}>
                    {msg.name}（{msg.side === "RED" ? "红" : "黑"}）
                  </span>
                  <span className="font-mono">第 {msg.ply} 步</span>
                </div>
                <p className="leading-relaxed">{msg.text}</p>
              </div>
            ))
          )}
        </div>
      )}

      {/* Footer telemetry summary of latest / inspected move */}
      {moves.length > 0 && (() => {
        const activeMove =
          inspectPly !== null ? moves.find((m) => m.ply === inspectPly) : moves[moves.length - 1];
        if (!activeMove) return null;
        return (
          <div className="border-t border-current/15 px-3 py-2 font-mono text-[11px] opacity-80">
            <div className="flex items-center justify-between">
              <span>
                {activeMove.chinese} ({activeMove.ucci})
              </span>
              <span>局势 {formatEvalCp(activeMove.eval_cp)}</span>
            </div>
            {(activeMove.search_depth || activeMove.nodes_searched) && (
              <div className="mt-0.5 opacity-70">
                深度 D{activeMove.search_depth ?? "-"} · 节点 {activeMove.nodes_searched ?? "-"}
              </div>
            )}
          </div>
        );
      })()}
    </aside>
  );
};
