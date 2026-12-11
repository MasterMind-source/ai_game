import React, { useState } from "react";
import {
  ArrowLeft,
  ArrowUpDown,
  BookOpen,
  Compass,
  Mic,
  MicOff,
  Moon,
  Music,
  Pause,
  Play,
  SkipForward,
  Sun,
  Video,
  Volume2,
  VolumeX,
} from "lucide-react";
import { audioManager } from "../../lib/audioManager";
import type { PaceState, SessionStatus, ThemeMode } from "../../types/xiangqi";

interface TopBarProps {
  ruleLabel: string;
  ply: number;
  noCapturePlies: number;
  status: SessionStatus;
  pace: PaceState;
  theme: ThemeMode;
  muted: boolean;
  wsConnected: boolean;
  broadcastMode: boolean;
  showMoveDrawer: boolean;
  showAdvisorDrawer: boolean;
  backLabel?: string;
  onBackToLobby: () => void;
  onPause: () => void;
  onResume: () => void;
  onStepOnce: () => void;
  onDelayChange: (ms: number) => void;
  onFlipBoard: () => void;
  onToggleTheme: () => void;
  onToggleMuted: () => void;
  onToggleBroadcast: () => void;
  onToggleMoveDrawer: () => void;
  onToggleAdvisorDrawer: () => void;
}

export const TopBar: React.FC<TopBarProps> = ({
  ruleLabel,
  ply,
  noCapturePlies,
  status,
  pace,
  theme,
  muted,
  wsConnected,
  broadcastMode,
  showMoveDrawer,
  showAdvisorDrawer,
  backLabel = "大厅",
  onBackToLobby,
  onPause,
  onResume,
  onStepOnce,
  onDelayChange,
  onFlipBoard,
  onToggleTheme,
  onToggleMuted,
  onToggleBroadcast,
  onToggleMoveDrawer,
  onToggleAdvisorDrawer,
}) => {
  const isObsidian = theme === "obsidian";
  const [bgmOn, setBgmOn] = useState<boolean>(audioManager.bgmEnabled);
  const [voiceOn, setVoiceOn] = useState<boolean>(audioManager.voiceEnabled);

  const handleToggleBgm = () => {
    const next = !bgmOn;
    setBgmOn(next);
    audioManager.setBgmEnabled(next);
  };

  const handleToggleVoice = () => {
    const next = !voiceOn;
    setVoiceOn(next);
    audioManager.setVoiceEnabled(next);
  };

  return (
    <header
      className={`flex h-11 shrink-0 items-center justify-between gap-2 border-b px-3 text-xs ${
        isObsidian
          ? "border-[#d4a853]/25 bg-[#150f0b]/95 text-[#f0e3c8]"
          : "border-[#b88d44]/40 bg-[#f6ecd8]/95 text-[#342314]"
      }`}
    >
      {/* Left: Back & Rule Info */}
      <div className="flex items-center gap-2.5">
        <button
          onClick={onBackToLobby}
          className={`inline-flex items-center gap-1 rounded-[2px] border px-2 py-1 font-medium hover:bg-[#d4a853]/15 ${
            backLabel === "返回锦标赛"
              ? "border-[#d4a853]/65 bg-[#d4a853]/18 font-bold text-[#d4a853]"
              : "border-current/20"
          }`}
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          {backLabel}
        </button>

        <span className="hidden font-bold tracking-wider sm:inline">{ruleLabel}</span>

        <span className="rounded-[2px] border border-current/15 px-1.5 py-0.5 font-mono text-[11px] opacity-80">
          第 {Math.ceil(Math.max(1, ply) / 2)} 回合 · {ply} 步
        </span>

        <span
          className="hidden rounded-[2px] border border-current/15 px-1.5 py-0.5 font-mono text-[11px] opacity-70 md:inline"
          title="连续无吃子半回合数（默认 120 步自然限着和棋）"
        >
          限着 {noCapturePlies}/120
        </span>

        <span
          className={`h-2 w-2 rounded-full ${wsConnected ? "bg-emerald-500" : "bg-amber-500"}`}
          title={wsConnected ? "实时连接正常" : "重连中"}
        />
      </div>

      {/* Center: Slow Spectate Pace Controls */}
      <div className="flex items-center gap-1.5">
        {status !== "finished" && (
          <>
            {pace.paused ? (
              <button
                onClick={onResume}
                className="inline-flex items-center gap-1 rounded-[2px] border border-[#d4a853]/50 bg-[#d4a853]/15 px-2 py-1 font-medium hover:bg-[#d4a853]/25"
              >
                <Play className="h-3 w-3" />
                继续
              </button>
            ) : (
              <button
                onClick={onPause}
                className="inline-flex items-center gap-1 rounded-[2px] border border-current/20 px-2 py-1 hover:bg-[#d4a853]/15"
              >
                <Pause className="h-3 w-3" />
                暂停
              </button>
            )}

            <button
              onClick={onStepOnce}
              disabled={!pace.paused}
              className="inline-flex items-center gap-1 rounded-[2px] border border-current/20 px-2 py-1 hover:bg-[#d4a853]/15 disabled:opacity-40"
              title="暂停状态下推进单步"
            >
              <SkipForward className="h-3 w-3" />
              单步
            </button>

            <div className="hidden items-center gap-1.5 pl-1 lg:flex">
              <span className="opacity-70">步速</span>
              <input
                type="range"
                min={100}
                max={2500}
                step={100}
                value={pace.delay_ms}
                onChange={(e) => onDelayChange(Number(e.target.value))}
                className="h-1 w-20 accent-[#c92424]"
              />
              <span className="w-10 font-mono text-[11px] opacity-80">
                {(pace.delay_ms / 1000).toFixed(1)}s
              </span>
            </div>
          </>
        )}
      </div>

      {/* Right: Board View & Drawers */}
      <div className="flex items-center gap-1.5">
        <button
          onClick={onFlipBoard}
          className="inline-flex items-center gap-1 rounded-[2px] border border-current/20 px-2 py-1 hover:bg-[#d4a853]/15"
          title="翻转红黑视角"
        >
          <ArrowUpDown className="h-3.5 w-3.5" />
          <span className="hidden sm:inline">翻转</span>
        </button>

        <button
          onClick={onToggleAdvisorDrawer}
          className={`inline-flex items-center gap-1 rounded-[2px] border px-2 py-1 ${
            showAdvisorDrawer
              ? "border-[#d4a853] bg-[#d4a853]/20 font-semibold"
              : "border-current/20 hover:bg-[#d4a853]/15"
          }`}
        >
          <Compass className="h-3.5 w-3.5" />
          <span className="hidden md:inline">军师</span>
        </button>

        <button
          onClick={onToggleMoveDrawer}
          className={`inline-flex items-center gap-1 rounded-[2px] border px-2 py-1 ${
            showMoveDrawer
              ? "border-[#d4a853] bg-[#d4a853]/20 font-semibold"
              : "border-current/20 hover:bg-[#d4a853]/15"
          }`}
        >
          <BookOpen className="h-3.5 w-3.5" />
          <span className="hidden md:inline">棋谱</span>
        </button>

        <button
          onClick={onToggleBroadcast}
          className={`inline-flex items-center gap-1 rounded-[2px] border px-2 py-1 ${
            broadcastMode
              ? "border-[#dc2626] bg-[#dc2626]/20 font-semibold text-red-400"
              : "border-current/20 hover:bg-[#d4a853]/15"
          }`}
          title="1080p 纯净播控/录屏模式"
        >
          <Video className="h-3.5 w-3.5" />
          <span className="hidden xl:inline">纯净录屏</span>
        </button>

        <button
          onClick={handleToggleBgm}
          className={`inline-flex items-center gap-1 rounded-[2px] border px-1.5 py-1 ${
            bgmOn
              ? "border-[#d4a853]/60 bg-[#d4a853]/18 text-[#d4a853]"
              : "border-current/20 opacity-60 hover:opacity-100"
          }`}
          title={bgmOn ? "关闭背景音乐 (Sakura Sunrise)" : "开启背景音乐 (Sakura Sunrise)"}
        >
          <Music className="h-3.5 w-3.5" />
          <span className="hidden xl:inline">BGM</span>
        </button>

        <button
          onClick={handleToggleVoice}
          className={`inline-flex items-center gap-1 rounded-[2px] border px-1.5 py-1 ${
            voiceOn
              ? "border-[#d4a853]/60 bg-[#d4a853]/18 text-[#d4a853]"
              : "border-current/20 opacity-60 hover:opacity-100"
          }`}
          title={voiceOn ? "关闭国风语音播报" : "开启国风语音播报"}
        >
          {voiceOn ? <Mic className="h-3.5 w-3.5" /> : <MicOff className="h-3.5 w-3.5" />}
          <span className="hidden xl:inline">语音</span>
        </button>

        <button
          onClick={onToggleMuted}
          className="rounded-[2px] border border-current/20 p-1 hover:bg-[#d4a853]/15"
          title={muted ? "取消静音" : "静音"}
        >
          {muted ? <VolumeX className="h-3.5 w-3.5" /> : <Volume2 className="h-3.5 w-3.5" />}
        </button>

        <button
          onClick={onToggleTheme}
          className="rounded-[2px] border border-current/20 p-1 hover:bg-[#d4a853]/15"
          title={isObsidian ? "切换宣纸雅木主题" : "切换玄铁鎏金竞技主题"}
        >
          {isObsidian ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
        </button>
      </div>
    </header>
  );
};
