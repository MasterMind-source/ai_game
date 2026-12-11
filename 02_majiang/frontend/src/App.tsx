import React, { Suspense, lazy, useEffect } from "react";
import { Clapperboard, Cpu, Film, Home, Mic, MicOff, Music, Trophy, Tv, Volume2, VolumeX } from "lucide-react";
import { LLMHubModal } from "./components/llm/LLMHubModal";
import { RecordingStudioModal } from "./components/recording/RecordingStudioModal";
import { LobbyPage } from "./pages/LobbyPage";
import type { VoicePackMode } from "./services/audioManager";
import { useAudioStore } from "./stores/audioStore";
import { useGameStore } from "./stores/gameStore";
import { useTournamentStore } from "./stores/tournamentStore";

const TournamentPage = lazy(() =>
  import("./pages/TournamentPage").then((m) => ({ default: m.TournamentPage }))
);
const TablePage = lazy(() =>
  import("./pages/TablePage").then((m) => ({ default: m.TablePage }))
);
const ReplayAndStatsPage = lazy(() =>
  import("./pages/ReplayAndStatsPage").then((m) => ({
    default: m.ReplayAndStatsPage,
  }))
);

export const App: React.FC = () => {
  const {
    tab,
    setTab,
    setLlmHubOpen,
    setRecordingStudioOpen,
    cleanRecordMode,
    setCleanRecordMode,
    loadMeta,
    snapshot,
    meta,
  } = useGameStore();
  const {
    bgmEnabled,
    sfxEnabled,
    voiceEnabled,
    voicePack,
    bgmVolume,
    sfxVolume,
    initAudio,
    toggleBgm,
    setBgmVolume,
    toggleSfx,
    setSfxVolume,
    toggleVoice,
    setVoicePack,
  } = useAudioStore();

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  useEffect(() => {
    initAudio();
  }, [initAudio]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "F9") {
        e.preventDefault();
        setCleanRecordMode(!cleanRecordMode);
      } else if (e.key === "Escape" && cleanRecordMode) {
        setCleanRecordMode(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [cleanRecordMode, setCleanRecordMode]);

  // Sync live table settlements into active tournament & optionally auto-advance
  const activeLiveMatch = useTournamentStore((s) => s.activeLiveMatch);
  const autoAdvance = useTournamentStore((s) => s.autoAdvance);
  useEffect(() => {
    if (!snapshot || snapshot.status !== "finished" || !snapshot.settlement) return;
    const tStore = useTournamentStore.getState();
    const live = tStore.activeLiveMatch;
    if (!live || live.isReplayWatch) return;
    if (live.sessionId && live.sessionId !== snapshot.session_id) return;

    if (!live.recorded) {
      tStore.recordLiveSettlement(snapshot);
    }

    if (!autoAdvance) return;
    const timer = window.setTimeout(async () => {
      const latest = useTournamentStore.getState();
      if (!latest.autoAdvance || !latest.activeLiveMatch) return;
      if (latest.activeLiveMatch.sessionId !== snapshot.session_id) return;
      const moved = await latest.advanceToNextLiveRound();
      if (!moved) {
        // All stages finished -> return to bracket to show Championship Hero!
        useGameStore.getState().setTab("tournament");
      }
    }, 2600);

    return () => window.clearTimeout(timer);
  }, [snapshot, activeLiveMatch?.sessionId, activeLiveMatch?.recorded, autoAdvance]);

  const llmConnected = Boolean(meta?.llm_status?.connected);

  return (
    <div className="min-h-screen bg-[#f6f0e4] text-[#2b2118] flex flex-col">
      {!cleanRecordMode && (
      <header className="sticky top-0 z-40 h-12 border-b border-[#d6c29f] bg-[#fffcf6]/95 shadow-[0_2px_10px_rgba(79,56,28,0.06)] backdrop-blur">
        <div className="flex h-full w-full items-center justify-between px-4">
          <button
            type="button"
            onClick={() => setTab("lobby")}
            className="flex items-center gap-2.5 cursor-pointer group"
          >
            <div className="flex h-7 w-7 items-center justify-center rounded-[3px] border border-[#e6be6a] bg-[#c82323] text-sm font-black text-[#fffdf7] shadow-sm">
              麻
            </div>
            <div className="flex items-baseline gap-2">
              <span className="text-base font-black tracking-wider text-[#2c1f14] group-hover:text-[#1b6e4e] transition">
                master_雀弈坊
              </span>
              <span className="hidden lg:inline text-[11px] font-medium tracking-widest text-[#826c50]">
                AI 模拟 · 明轩牌馆
              </span>
            </div>
          </button>

          <div className="flex h-full items-center gap-2.5">
            {/* Global BGM, SFX Volume & Voice Callout Controls */}
            <div className="flex items-center gap-1.5">
              <div className="inline-flex items-center gap-1.5 rounded-[3px] border border-[#dcc9a8] bg-[#faf4e8] px-2 py-0.5">
                <button
                  type="button"
                  onClick={toggleBgm}
                  title={bgmEnabled ? "关闭背景音乐 (Kokushi Musou)" : "开启背景音乐 (Kokushi Musou)"}
                  className={`inline-flex items-center gap-1 text-[11px] font-bold transition cursor-pointer ${
                    bgmEnabled
                      ? "text-[#1b6e4e] hover:text-[#13533a]"
                      : "text-[#9c876c] hover:text-[#5c4934]"
                  }`}
                >
                  <Music className="h-3.5 w-3.5" />
                  <span className="hidden xl:inline">BGM</span>
                </button>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={5}
                  value={Math.round(bgmVolume * 100)}
                  onChange={(e) => setBgmVolume(Number(e.target.value) / 100)}
                  title={`BGM 音量：${Math.round(bgmVolume * 100)}%`}
                  aria-label="BGM 音量"
                  className="w-12 sm:w-14 accent-[#1b6e4e] cursor-pointer"
                />
              </div>

              <div className="inline-flex items-center gap-1.5 rounded-[3px] border border-[#dcc9a8] bg-[#faf4e8] px-2 py-0.5">
                <button
                  type="button"
                  onClick={toggleSfx}
                  title={sfxEnabled ? "关闭牌桌音效（打牌/碰/杠/胡）" : "开启牌桌音效（点击试听）"}
                  className={`inline-flex items-center gap-1 text-[11px] font-bold transition cursor-pointer ${
                    sfxEnabled
                      ? "text-[#9a6318] hover:text-[#784b0f]"
                      : "text-[#9c876c] hover:text-[#5c4934]"
                  }`}
                >
                  {sfxEnabled ? <Volume2 className="h-3.5 w-3.5" /> : <VolumeX className="h-3.5 w-3.5" />}
                  <span className="hidden sm:inline">音效</span>
                </button>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={5}
                  value={Math.round(sfxVolume * 100)}
                  onChange={(e) => setSfxVolume(Number(e.target.value) / 100)}
                  title={`牌桌音效音量：${Math.round(sfxVolume * 100)}%`}
                  aria-label="牌桌音效音量"
                  className="w-12 sm:w-14 accent-[#b87b1e] cursor-pointer"
                />
              </div>

              <div
                className={`inline-flex items-center gap-1 rounded-[3px] border px-2 py-0.5 transition ${
                  voiceEnabled && sfxEnabled
                    ? "border-[#c79a4b] bg-[#fdf3dc]"
                    : "border-[#dcc9a8] bg-[#faf4e8]"
                }`}
              >
                <button
                  type="button"
                  onClick={toggleVoice}
                  title={voiceEnabled ? "关闭报牌与碰/杠/胡人声" : "开启报牌与碰/杠/胡人声（点击试听）"}
                  className={`inline-flex items-center gap-1 text-[11px] font-bold transition cursor-pointer ${
                    voiceEnabled && sfxEnabled
                      ? "text-[#8a5713] hover:text-[#663f0b]"
                      : "text-[#9c876c] hover:text-[#5c4934]"
                  }`}
                >
                  {voiceEnabled && sfxEnabled ? (
                    <Mic className="h-3.5 w-3.5" />
                  ) : (
                    <MicOff className="h-3.5 w-3.5" />
                  )}
                  <span className="hidden lg:inline">人声</span>
                </button>
                <select
                  value={voicePack}
                  disabled={!voiceEnabled || !sfxEnabled}
                  onChange={(e) => setVoicePack(e.target.value as VoicePackMode)}
                  title="切换麻将语音包（切换即试听）"
                  aria-label="麻将语音包"
                  className="bg-transparent text-[11px] font-bold text-[#7c4f12] focus:outline-none disabled:opacity-45 cursor-pointer"
                >
                  <option value="sichuan">川味</option>
                  <option value="mandarin_f">女声</option>
                  <option value="mandarin_m">男声</option>
                  <option value="mixed">混声</option>
                </select>
              </div>

              {meta && (
                <button
                  type="button"
                  onClick={() => setLlmHubOpen(true)}
                  title={
                    llmConnected
                      ? "点击打开 AI 模型接入中心（管理模型配置与一键测通）"
                      : "未配置外部大模型 API，点击打开 AI 模型接入中心"
                  }
                  className={`inline-flex items-center gap-1.5 rounded-[3px] border px-2.5 py-1 text-[11px] font-bold transition cursor-pointer ${
                    llmConnected
                      ? "border-[#1b8a5a]/45 bg-[#eaf8f1] text-[#146443] hover:border-[#1b8a5a]"
                      : "border-[#d4943a]/55 bg-[#fef6e4] text-[#9a5b0c] hover:border-[#b87414]"
                  }`}
                >
                  <Cpu className="h-3.5 w-3.5" />
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      llmConnected ? "bg-[#16a34a]" : "bg-[#d97706]"
                    }`}
                  />
                  <span className="hidden lg:inline">
                    {llmConnected
                      ? `AI 模型中心 (${meta.llm_status?.configured_profiles.length ?? 0})`
                      : "接入 AI 模型"}
                  </span>
                </button>
              )}

              <button
                type="button"
                onClick={() => setRecordingStudioOpen(true)}
                title="打开视频录制专项工具箱（纯净录屏、高光直通车、胡牌特效预览）"
                className="inline-flex items-center gap-1.5 rounded-[3px] border border-[#d6c29f] bg-[#faf4e8] px-2 py-1 text-[11px] font-bold text-[#6e5a42] hover:border-[#c82323] hover:text-[#c82323] transition cursor-pointer"
              >
                <Clapperboard className="h-3.5 w-3.5" />
                <span className="hidden xl:inline">录制专项</span>
              </button>
            </div>

            <nav className="flex h-full items-center gap-1">
              {[
                { id: "lobby" as const, label: "主大厅", icon: Home },
                { id: "tournament" as const, label: "锦标赛", icon: Trophy },
                { id: "table" as const, label: "牌桌", icon: Tv },
                { id: "replay" as const, label: "录像与战绩", icon: Film },
              ].map(({ id, label, icon: Icon }) => {
                const active = tab === id;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setTab(id)}
                    className={`relative flex h-full items-center gap-1.5 px-3 text-xs font-bold tracking-wide transition cursor-pointer ${
                      active
                        ? "text-[#1b6e4e]"
                        : "text-[#7a654b] hover:text-[#2b2118]"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    <span>{label}</span>
                    {id === "table" && snapshot && snapshot.status === "running" && (
                      <span className="h-1.5 w-1.5 rounded-full bg-[#d97706] animate-pulse" />
                    )}
                    {active && (
                      <span className="absolute bottom-0 left-2 right-2 h-[2.5px] rounded-t bg-[#1b6e4e]" />
                    )}
                  </button>
                );
              })}
            </nav>
          </div>
        </div>
      </header>
      )}

      {cleanRecordMode && (
        <button
          type="button"
          onClick={() => setCleanRecordMode(false)}
          className="fixed right-3 top-3 z-[60] rounded-full bg-black/35 px-3 py-1 text-[11px] font-bold text-white/75 opacity-20 backdrop-blur hover:opacity-100 transition cursor-pointer"
        >
          退出纯净录屏 (Esc)
        </button>
      )}

      <main className="flex-1 flex flex-col">
        {tab === "lobby" && <LobbyPage />}
        <Suspense
          fallback={
            <div className="hall-backdrop flex flex-1 items-center justify-center text-xs font-semibold text-[#7a654b]">
              正在加载界面…
            </div>
          }
        >
          {tab === "tournament" && <TournamentPage />}
          {tab === "table" && <TablePage />}
          {tab === "replay" && <ReplayAndStatsPage />}
        </Suspense>
      </main>
      <LLMHubModal />
      <RecordingStudioModal />
    </div>
  );
};

export default App;
