import React, { useEffect } from "react";
import { AlertTriangle, X } from "lucide-react";
import { BoardPage } from "./pages/BoardPage";
import { LobbyPage } from "./pages/LobbyPage";
import { ReplayAndStatsPage } from "./pages/ReplayAndStatsPage";
import { TournamentPage } from "./pages/TournamentPage";
import { useXiangqiStore } from "./store/useXiangqiStore";

export const App: React.FC = () => {
  const { activePage, setActivePage, errorBanner, clearError, fetchMeta } = useXiangqiStore();

  useEffect(() => {
    fetchMeta();
    const params = new URLSearchParams(window.location.search);
    if (params.get("broadcast") === "1" || params.get("replay")) {
      setActivePage("replays");
    }
  }, [fetchMeta, setActivePage]);

  return (
    <div className="relative min-h-screen">
      {errorBanner && (
        <div className="fixed bottom-4 left-1/2 z-50 flex max-w-lg -translate-x-1/2 items-center gap-2 rounded-[2px] border border-[#e4ba67] bg-[#8f1616] px-4 py-2 text-xs text-[#fff8e7] shadow-xl">
          <AlertTriangle className="h-4 w-4 shrink-0 text-[#f5c451]" />
          <span className="truncate">{errorBanner}</span>
          <button onClick={clearError} className="ml-2 opacity-80 hover:opacity-100">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {activePage === "lobby" && <LobbyPage />}
      {activePage === "board" && <BoardPage />}
      {activePage === "replays" && <ReplayAndStatsPage />}
      {activePage === "tournament" && <TournamentPage />}
    </div>
  );
};

export default App;
