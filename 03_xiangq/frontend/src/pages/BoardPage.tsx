import React, { useEffect, useMemo, useState } from "react";
import { Compass, Flag, Minimize2, Undo2 } from "lucide-react";
import { EvalBar } from "../components/board/EvalBar";
import { PlayerBanner } from "../components/board/PlayerBanner";
import { XiangqiBoard } from "../components/board/XiangqiBoard";
import { TopBar } from "../components/controls/TopBar";
import { AdvisorAndAuditDrawer } from "../components/drawers/AdvisorAndAuditDrawer";
import { MoveAndChatDrawer } from "../components/drawers/MoveAndChatDrawer";
import { SettlementModal } from "../components/settlement/SettlementModal";
import { parseFenToSquares } from "../lib/xiangqi";
import { useTournamentStore } from "../store/useTournamentStore";
import { useXiangqiStore } from "../store/useXiangqiStore";

export const BoardPage: React.FC = () => {
  const {
    session,
    meta,
    theme,
    muted,
    flipped,
    wsConnected,
    thinkingSide,
    inspectPly,
    broadcastMode,
    advisorLoading,
    advisorSuggestion,
    showAdvisorArrow,
    setTheme,
    toggleMuted,
    toggleFlipped,
    setBroadcastMode,
    setInspectPly,
    setShowAdvisorArrow,
    leaveSession,
    createAndJoinSession,
    submitMove,
    undoMove,
    resignGame,
    pauseSession,
    resumeSession,
    stepOnce,
    setPaceDelay,
    askAdvisor,
    setActivePage,
    loadReplay,
  } = useXiangqiStore();

  const [selectedSq, setSelectedSq] = useState<number | null>(null);
  const [showMoveDrawer, setShowMoveDrawer] = useState<boolean>(true);
  const [showAdvisorDrawer, setShowAdvisorDrawer] = useState<boolean>(false);
  const [hideSettlementModal, setHideSettlementModal] = useState<boolean>(false);

  const {
    activeLiveMatchId,
    recordMatchOutcome,
    clearActiveLiveMatch,
  } = useTournamentStore();

  // Auto-write live tournament match result back into the bracket when finished
  useEffect(() => {
    if (!activeLiveMatchId || !session?.settlement) return;
    const sett = session.settlement;
    recordMatchOutcome(
      activeLiveMatchId,
      sett.winner === "RED" || sett.winner === "BLACK" ? sett.winner : "DRAW",
      sett.reason_code,
      sett.total_plies,
      sett.replay_id ?? null,
    );
  }, [activeLiveMatchId, session?.settlement, recordMatchOutcome]);

  const handleLeaveBoard = async () => {
    const returnToTournament = Boolean(activeLiveMatchId);
    await leaveSession();
    if (returnToTournament) {
      clearActiveLiveMatch();
      setActivePage("tournament");
    }
  };

  const isObsidian = theme === "obsidian";

  const inspectedRecord = useMemo(() => {
    if (!session || inspectPly === null) return null;
    return session.moves_history.find((m) => m.ply === inspectPly) ?? null;
  }, [session, inspectPly]);

  const displayedSquares = useMemo(() => {
    if (!session) return new Array<number>(90).fill(0);
    if (inspectedRecord) {
      return parseFenToSquares(inspectedRecord.fen_after);
    }
    return session.squares;
  }, [session, inspectedRecord]);

  const displayedLastMove = useMemo(() => {
    if (!session) return null;
    if (inspectedRecord) {
      return {
        ucci: inspectedRecord.ucci,
        chinese: inspectedRecord.chinese,
        from_sq: inspectedRecord.from_sq,
        to_sq: inspectedRecord.to_sq,
        captured: inspectedRecord.captured,
      };
    }
    return session.last_move;
  }, [session, inspectedRecord]);

  if (!session) {
    return (
      <div
        className={`flex min-h-screen items-center justify-center ${
          isObsidian ? "hall-backdrop-obsidian" : "hall-backdrop-paper"
        }`}
      >
        <button
          onClick={() => setActivePage("lobby")}
          className="seal-button rounded-[2px] px-5 py-2 text-sm font-bold"
        >
          返回主大厅
        </button>
      </div>
    );
  }

  const ruleLabel =
    meta?.rules.find((r) => r.rule_id === session.rule_id)?.display_name ?? session.rule_id;

  const isHumanTurn =
    inspectPly === null &&
    session.status !== "finished" &&
    !session.pace.paused &&
    ((session.side_to_move === "RED" && session.red.kind === "human") ||
      (session.side_to_move === "BLACK" && session.black.kind === "human"));

  const hasHumanSeat = session.red.kind === "human" || session.black.kind === "human";
  const humanSide = session.red.kind === "human" ? "RED" : "BLACK";

  const topSeat = flipped ? session.red : session.black;
  const bottomSeat = flipped ? session.black : session.red;
  const topCaptured = flipped ? session.captured_by_red : session.captured_by_black;
  const bottomCaptured = flipped ? session.captured_by_black : session.captured_by_red;

  const latestChatBySide = (side: "RED" | "BLACK") => {
    for (let i = session.chat_messages.length - 1; i >= 0; i--) {
      const m = session.chat_messages[i];
      if (m.side === side && session.ply - m.ply <= 2) return m;
    }
    return null;
  };

  const statusBanner = useMemo(() => {
    if (inspectPly !== null) return null;
    if (session.settlement) {
      if (session.settlement.reason_code === "CHECKMATE") return "绝 杀";
      if (session.settlement.reason_code === "STALEMATE_LOSS") return "困 毙";
      if (session.settlement.winner === "DRAW") return "和 棋";
      return session.settlement.winner === "RED" ? "红 胜" : "黑 胜";
    }
    if (session.in_check) return "将 军";
    return null;
  }, [session.settlement, session.in_check, inspectPly]);

  const handleRematch = async () => {
    setHideSettlementModal(false);
    await createAndJoinSession({
      rule_id: session.rule_id,
      rule_overrides: session.resolved_options,
      mode: session.mode,
      red: {
        side: "RED",
        name: session.red.name,
        kind: session.red.kind,
        strategy_id: session.red.strategy_id,
        chat_enabled: session.red.chat_enabled,
        move_time_budget_ms: session.red.move_time_budget_ms,
      },
      black: {
        side: "BLACK",
        name: session.black.name,
        kind: session.black.kind,
        strategy_id: session.black.strategy_id,
        chat_enabled: session.black.chat_enabled,
        move_time_budget_ms: session.black.move_time_budget_ms,
      },
      pace: session.pace,
      allow_cheats: session.allow_cheats,
    });
  };

  return (
    <div
      className={`flex h-screen flex-col overflow-hidden ${
        isObsidian ? "hall-backdrop-obsidian" : "hall-backdrop-paper"
      }`}
    >
      {!broadcastMode && (
        <TopBar
          ruleLabel={ruleLabel}
          ply={session.ply}
          noCapturePlies={session.no_capture_plies}
          status={session.status}
          pace={session.pace}
          theme={theme}
          muted={muted}
          wsConnected={wsConnected}
          broadcastMode={broadcastMode}
          showMoveDrawer={showMoveDrawer}
          showAdvisorDrawer={showAdvisorDrawer}
          backLabel={activeLiveMatchId ? "返回锦标赛" : "大厅"}
          onBackToLobby={() => void handleLeaveBoard()}
          onPause={pauseSession}
          onResume={resumeSession}
          onStepOnce={stepOnce}
          onDelayChange={setPaceDelay}
          onFlipBoard={toggleFlipped}
          onToggleTheme={() => setTheme(isObsidian ? "paper" : "obsidian")}
          onToggleMuted={toggleMuted}
          onToggleBroadcast={() => setBroadcastMode(true)}
          onToggleMoveDrawer={() => {
            setShowMoveDrawer((v) => !v);
            if (!showMoveDrawer) setShowAdvisorDrawer(false);
          }}
          onToggleAdvisorDrawer={() => {
            setShowAdvisorDrawer((v) => !v);
            if (!showAdvisorDrawer) setShowMoveDrawer(false);
          }}
        />
      )}

      {/* Clean 1080p Broadcast Mode floating exit trigger */}
      {broadcastMode && (
        <button
          onClick={() => setBroadcastMode(false)}
          className="fixed right-4 top-4 z-30 inline-flex items-center gap-1.5 rounded-[2px] border border-[#d4a853]/50 bg-black/70 px-3 py-1.5 text-xs text-[#f3ead8] opacity-35 hover:opacity-100"
        >
          <Minimize2 className="h-3.5 w-3.5" />
          退出纯净录屏
        </button>
      )}

      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* Left Role Column: Both AI / Human Player Banners & Controls */}
        <aside
          className={`flex w-[240px] shrink-0 flex-col justify-between gap-3 border-r p-3 xl:w-[276px] ${
            isObsidian
              ? "border-[#d4a853]/20 bg-[#140e0a]/85"
              : "border-[#b88d44]/35 bg-[#f4e8d2]/85"
          }`}
        >
          {/* Top Seat Banner */}
          <div className="space-y-2">
            <div className="text-[10px] font-bold tracking-widest opacity-55">
              {topSeat.side === "RED" ? "先手 · 红方阵营" : "后手 · 黑方阵营"}
            </div>
            <PlayerBanner
              seat={topSeat}
              isTurn={session.status !== "finished" && session.side_to_move === topSeat.side}
              isThinking={thinkingSide === topSeat.side}
              capturedPieces={topCaptured}
              latestChat={latestChatBySide(topSeat.side)}
              theme={theme}
            />
          </div>

          {/* Center Match Status & Latest Move Callout */}
          <div
            className={`rounded-[3px] border p-3 text-center ${
              isObsidian
                ? "border-[#d4a853]/30 bg-[#1d140e]/90"
                : "border-[#b88d44]/40 bg-[#fbf3e4]/90"
            }`}
          >
            <div className="text-[10px] tracking-widest opacity-60">
              {session.status === "finished"
                ? "对局已结束"
                : session.side_to_move === "RED"
                  ? "红方行棋"
                  : "黑方行棋"}
              {" · "}第 {session.ply} 步
            </div>
            {displayedLastMove ? (
              <>
                <div className="mt-1 text-2xl font-bold tracking-widest">
                  {displayedLastMove.chinese}
                </div>
                <div className="mt-0.5 font-mono text-[11px] opacity-60">
                  {displayedLastMove.ucci}
                </div>
              </>
            ) : (
              <div className="mt-1 text-sm font-semibold opacity-70">等待开局落子</div>
            )}

            {!broadcastMode && hasHumanSeat && session.status !== "finished" && (
              <div className="mt-3 space-y-2 border-t border-current/15 pt-2.5 text-xs">
                <div className="text-[11px] opacity-80">
                  {isHumanTurn ? (
                    <span className="font-bold text-[#c92424]">轮到你行棋</span>
                  ) : (
                    <span>等待对手回应…</span>
                  )}
                </div>
                <div className="flex flex-wrap items-center justify-center gap-1.5">
                  {session.allow_cheats && (
                    <button
                      onClick={() => {
                        setShowAdvisorDrawer(true);
                        setShowMoveDrawer(false);
                        askAdvisor();
                      }}
                      disabled={!isHumanTurn || advisorLoading}
                      className="inline-flex items-center gap-1 rounded-[2px] border border-emerald-600/50 bg-emerald-600/12 px-2 py-1 text-[11px] font-semibold text-emerald-500 hover:bg-emerald-600/20 disabled:opacity-40"
                    >
                      <Compass className="h-3 w-3" />
                      军师
                    </button>
                  )}
                  <button
                    onClick={() => undoMove(2)}
                    disabled={session.ply < 1}
                    className="inline-flex items-center gap-1 rounded-[2px] border border-current/25 px-2 py-1 text-[11px] hover:bg-[#d4a853]/15 disabled:opacity-40"
                  >
                    <Undo2 className="h-3 w-3" />
                    悔棋
                  </button>
                  <button
                    onClick={() => {
                      if (window.confirm("确认认输结束本局？")) {
                        resignGame(humanSide);
                      }
                    }}
                    className="inline-flex items-center gap-1 rounded-[2px] border border-red-700/40 px-2 py-1 text-[11px] text-red-500 hover:bg-red-700/12"
                  >
                    <Flag className="h-3 w-3" />
                    认输
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Bottom Seat Banner */}
          <div className="space-y-2">
            <div className="text-[10px] font-bold tracking-widest opacity-55">
              {bottomSeat.side === "RED" ? "先手 · 红方阵营" : "后手 · 黑方阵营"}
            </div>
            <PlayerBanner
              seat={bottomSeat}
              isTurn={session.status !== "finished" && session.side_to_move === bottomSeat.side}
              isThinking={thinkingSide === bottomSeat.side}
              capturedPieces={bottomCaptured}
              latestChat={latestChatBySide(bottomSeat.side)}
              theme={theme}
            />
          </div>
        </aside>

        {/* Center Full-Height Non-Distorted Chess Arena */}
        <main className="flex min-h-0 min-w-0 flex-1 items-center justify-center overflow-hidden px-4 py-2">
          <div className="flex h-full max-h-[calc(100vh-56px)] items-stretch justify-center gap-4">
            <div className="flex h-full w-9 shrink-0 justify-center py-1">
              <EvalBar
                evalCp={inspectedRecord ? inspectedRecord.eval_cp : session.eval_cp}
                flipped={flipped}
                theme={theme}
              />
            </div>

            <div className="aspect-[9/10] h-full max-h-[calc(100vh-60px)] max-w-full">
              <XiangqiBoard
                squares={displayedSquares}
                sideToMove={session.side_to_move}
                legalMovesUcci={isHumanTurn ? session.legal_moves_ucci : []}
                interactive={isHumanTurn}
                flipped={flipped}
                theme={theme}
                inCheck={inspectPly === null ? session.in_check : inspectedRecord?.in_check ?? false}
                lastMove={displayedLastMove}
                advisorBestUcci={
                  showAdvisorArrow && inspectPly === null
                    ? advisorSuggestion?.best_ucci ?? null
                    : null
                }
                selectedSq={selectedSq}
                onSelectSq={setSelectedSq}
                onSubmitMove={submitMove}
                statusBanner={statusBanner}
              />
            </div>
          </div>
        </main>

        {/* Collapsible Right Drawers */}
        {!broadcastMode && showMoveDrawer && (
          <MoveAndChatDrawer
            moves={session.moves_history}
            chatMessages={session.chat_messages}
            inspectPly={inspectPly}
            onInspectPly={setInspectPly}
            onClose={() => setShowMoveDrawer(false)}
            theme={theme}
          />
        )}

        {!broadcastMode && showAdvisorDrawer && (
          <AdvisorAndAuditDrawer
            allowCheats={session.allow_cheats}
            cheated={session.cheated}
            canAskAdvisor={session.allow_cheats && session.status !== "finished" && inspectPly === null}
            loading={advisorLoading}
            suggestion={advisorSuggestion}
            showArrow={showAdvisorArrow}
            onToggleArrow={setShowAdvisorArrow}
            onAskAdvisor={() => askAdvisor()}
            onAdoptMove={isHumanTurn ? submitMove : undefined}
            onClose={() => setShowAdvisorDrawer(false)}
            theme={theme}
          />
        )}
      </div>

      {/* Settlement Modal */}
      {session.settlement && !hideSettlementModal && !broadcastMode && (
        <SettlementModal
          settlement={session.settlement}
          redName={session.red.name}
          blackName={session.black.name}
          theme={theme}
          isTournamentMatch={Boolean(activeLiveMatchId)}
          onRematch={handleRematch}
          onOpenReplay={async (replayId) => {
            await loadReplay(replayId);
            setActivePage("replays");
          }}
          onBackToLobby={() => void handleLeaveBoard()}
          onClose={() => {
            if (activeLiveMatchId) {
              void handleLeaveBoard();
            } else {
              setHideSettlementModal(true);
            }
          }}
        />
      )}
    </div>
  );
};
