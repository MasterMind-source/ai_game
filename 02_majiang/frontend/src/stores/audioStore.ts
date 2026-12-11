import { create } from "zustand";
import { audioManager, type VoicePackMode } from "../services/audioManager";

const STORAGE_KEY = "majiang_audio_prefs_v3";
const VALID_PACKS: ReadonlySet<VoicePackMode> = new Set([
  "sichuan",
  "mandarin_f",
  "mandarin_m",
  "mixed",
]);

interface SavedAudioPrefs {
  bgmEnabled: boolean;
  sfxEnabled: boolean;
  voiceEnabled: boolean;
  voicePack: VoicePackMode;
  bgmVolume: number;
  sfxVolume: number;
}

const DEFAULT_PREFS: SavedAudioPrefs = {
  bgmEnabled: true,
  sfxEnabled: true,
  voiceEnabled: true,
  voicePack: "sichuan",
  bgmVolume: 0.3,
  sfxVolume: 0.9,
};

function clamp01(v: unknown, fallback: number): number {
  return typeof v === "number" && Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : fallback;
}

function loadInitialPrefs(): SavedAudioPrefs {
  try {
    const raw =
      window.localStorage.getItem(STORAGE_KEY) ??
      window.localStorage.getItem("majiang_audio_prefs_v2") ??
      window.localStorage.getItem("majiang_audio_prefs_v1");
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<SavedAudioPrefs>;
      const pack =
        typeof parsed.voicePack === "string" && VALID_PACKS.has(parsed.voicePack as VoicePackMode)
          ? (parsed.voicePack as VoicePackMode)
          : DEFAULT_PREFS.voicePack;
      return {
        bgmEnabled:
          typeof parsed.bgmEnabled === "boolean" ? parsed.bgmEnabled : DEFAULT_PREFS.bgmEnabled,
        sfxEnabled:
          typeof parsed.sfxEnabled === "boolean" ? parsed.sfxEnabled : DEFAULT_PREFS.sfxEnabled,
        voiceEnabled:
          typeof parsed.voiceEnabled === "boolean"
            ? parsed.voiceEnabled
            : DEFAULT_PREFS.voiceEnabled,
        voicePack: pack,
        bgmVolume: clamp01(parsed.bgmVolume, DEFAULT_PREFS.bgmVolume),
        sfxVolume: clamp01(parsed.sfxVolume, DEFAULT_PREFS.sfxVolume),
      };
    }
  } catch {
    // ignore storage errors
  }
  return { ...DEFAULT_PREFS };
}

function persistPrefs(prefs: SavedAudioPrefs) {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs));
  } catch {
    // ignore storage errors
  }
}

interface AudioStore {
  bgmEnabled: boolean;
  sfxEnabled: boolean;
  voiceEnabled: boolean;
  voicePack: VoicePackMode;
  bgmVolume: number;
  sfxVolume: number;
  initialized: boolean;
  initAudio: () => void;
  toggleBgm: () => void;
  setBgmVolume: (volume: number) => void;
  toggleSfx: () => void;
  setSfxVolume: (volume: number) => void;
  toggleVoice: () => void;
  setVoicePack: (pack: VoicePackMode) => void;
}

const initial = typeof window !== "undefined" ? loadInitialPrefs() : { ...DEFAULT_PREFS };

export const useAudioStore = create<AudioStore>((set, get) => {
  const save = (patch: Partial<SavedAudioPrefs>) => {
    const st = get();
    const next: SavedAudioPrefs = {
      bgmEnabled: patch.bgmEnabled ?? st.bgmEnabled,
      sfxEnabled: patch.sfxEnabled ?? st.sfxEnabled,
      voiceEnabled: patch.voiceEnabled ?? st.voiceEnabled,
      voicePack: patch.voicePack ?? st.voicePack,
      bgmVolume: patch.bgmVolume ?? st.bgmVolume,
      sfxVolume: patch.sfxVolume ?? st.sfxVolume,
    };
    persistPrefs(next);
  };

  return {
    bgmEnabled: initial.bgmEnabled,
    sfxEnabled: initial.sfxEnabled,
    voiceEnabled: initial.voiceEnabled,
    voicePack: initial.voicePack,
    bgmVolume: initial.bgmVolume,
    sfxVolume: initial.sfxVolume,
    initialized: false,

    initAudio: () => {
      if (get().initialized) return;
      const { bgmEnabled, sfxEnabled, voiceEnabled, voicePack, bgmVolume, sfxVolume } = get();
      audioManager.configure({
        bgmEnabled,
        sfxEnabled,
        voiceEnabled,
        voicePack,
        bgmVolume,
        sfxVolume,
      });
      set({ initialized: true });
    },

    toggleBgm: () => {
      const next = !get().bgmEnabled;
      audioManager.setBgmEnabled(next);
      save({ bgmEnabled: next });
      set({ bgmEnabled: next, initialized: true });
    },

    setBgmVolume: (volume: number) => {
      const clamped = Math.max(0, Math.min(1, volume));
      audioManager.setBgmVolume(clamped);
      save({ bgmVolume: clamped });
      set({ bgmVolume: clamped, initialized: true });
    },

    toggleSfx: () => {
      const next = !get().sfxEnabled;
      audioManager.setSfxEnabled(next);
      save({ sfxEnabled: next });
      if (next) {
        audioManager.playTileDiscard("1T", 0);
      }
      set({ sfxEnabled: next, initialized: true });
    },

    setSfxVolume: (volume: number) => {
      const clamped = Math.max(0, Math.min(1, volume));
      audioManager.setSfxVolume(clamped);
      save({ sfxVolume: clamped });
      set({ sfxVolume: clamped, initialized: true });
    },

    toggleVoice: () => {
      const next = !get().voiceEnabled;
      audioManager.setVoiceEnabled(next);
      save({ voiceEnabled: next });
      if (next && get().sfxEnabled) {
        audioManager.playCall("peng", { seat: 0 });
      }
      set({ voiceEnabled: next, initialized: true });
    },

    setVoicePack: (pack: VoicePackMode) => {
      audioManager.setVoicePack(pack);
      save({ voicePack: pack });
      if (get().sfxEnabled && get().voiceEnabled) {
        audioManager.playCall("peng", { seat: 0 });
      }
      set({ voicePack: pack, initialized: true });
    },
  };
});
