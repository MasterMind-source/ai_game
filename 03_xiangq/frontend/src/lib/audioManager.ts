/**
 * Unified Audio Manager for master_象弈坊:
 * 1. Looping Chinese-style BGM (/audio/bgm/sakura_sunrise.mp3) with auto-unlock on first gesture
 * 2. Layered Web Audio API physical rosewood chess SFX with DynamicsCompressor
 * 3. Pre-generated Volcengine Doubao TTS 2.0 Xiangqi voice packs (guofeng_f / guofeng_m / mixed)
 */

export type XiangqiVoiceRole = "red_player" | "black_player" | "announcer";
export type XiangqiVoicePack = "three_roles" | "red_player" | "black_player" | "announcer";
export type XiangqiVoiceKey =
  | "game_start"
  | "capture"
  | "check"
  | "checkmate"
  | "stalemate"
  | "red_win"
  | "black_win"
  | "draw"
  | "perpetual_check"
  | "undo"
  | "rook_capture"
  | "cannon_capture"
  | "horse_capture";

const BGM_URL = "/audio/bgm/sakura_sunrise.mp3";
const STORAGE_KEY = "xiangqi_audio_prefs_v1";

interface AudioPrefs {
  bgmEnabled: boolean;
  sfxEnabled: boolean;
  voiceEnabled: boolean;
  voicePack: XiangqiVoicePack;
  bgmVolume: number;
}

class XiangqiAudioManager {
  private bgmEl: HTMLAudioElement | null = null;
  private ctx: AudioContext | null = null;
  private sfxGain: GainNode | null = null;
  private voiceGain: GainNode | null = null;
  private voiceCache = new Map<string, AudioBuffer>();
  private activeVoice: AudioBufferSourceNode | null = null;
  private unlockBound = false;

  public bgmEnabled = true;
  public sfxEnabled = true;
  public voiceEnabled = true;
  public voicePack: XiangqiVoicePack = "three_roles";
  public bgmVolume = 0.28;

  constructor() {
    this.loadPrefs();
    this.bindUnlockOnce();
  }

  private loadPrefs() {
    if (typeof window === "undefined") return;
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw) as Partial<AudioPrefs>;
      if (typeof parsed.bgmEnabled === "boolean") this.bgmEnabled = parsed.bgmEnabled;
      if (typeof parsed.sfxEnabled === "boolean") this.sfxEnabled = parsed.sfxEnabled;
      if (typeof parsed.voiceEnabled === "boolean") this.voiceEnabled = parsed.voiceEnabled;
      if (parsed.voicePack) this.voicePack = parsed.voicePack;
      if (typeof parsed.bgmVolume === "number") this.bgmVolume = parsed.bgmVolume;
    } catch {
      // ignore storage errors
    }
  }

  private savePrefs() {
    if (typeof window === "undefined") return;
    try {
      const data: AudioPrefs = {
        bgmEnabled: this.bgmEnabled,
        sfxEnabled: this.sfxEnabled,
        voiceEnabled: this.voiceEnabled,
        voicePack: this.voicePack,
        bgmVolume: this.bgmVolume,
      };
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
    } catch {
      // ignore
    }
  }

  private bindUnlockOnce() {
    if (typeof window === "undefined" || this.unlockBound) return;
    this.unlockBound = true;
    const unlock = () => {
      if (this.bgmEnabled) {
        this.playBgm();
      }
      this.ensureCtx();
      window.removeEventListener("pointerdown", unlock);
      window.removeEventListener("keydown", unlock);
    };
    window.addEventListener("pointerdown", unlock, { passive: true });
    window.addEventListener("keydown", unlock, { passive: true });
  }

  private ensureBgm(): HTMLAudioElement | null {
    if (typeof window === "undefined") return null;
    if (!this.bgmEl) {
      const el = new Audio(BGM_URL);
      el.loop = true;
      el.preload = "auto";
      el.volume = this.bgmVolume;
      this.bgmEl = el;
    }
    return this.bgmEl;
  }

  private ensureCtx(): { ctx: AudioContext; sfxOut: AudioNode; voiceOut: AudioNode } | null {
    if (typeof window === "undefined") return null;
    if (!this.ctx) {
      const Ctx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!Ctx) return null;
      const ctx = new Ctx();
      const comp = ctx.createDynamicsCompressor();
      comp.threshold.setValueAtTime(-12, ctx.currentTime);
      comp.ratio.setValueAtTime(5, ctx.currentTime);
      comp.connect(ctx.destination);

      const sg = ctx.createGain();
      sg.gain.setValueAtTime(0.9, ctx.currentTime);
      sg.connect(comp);

      const vg = ctx.createGain();
      vg.gain.setValueAtTime(1.1, ctx.currentTime);
      vg.connect(comp);

      this.ctx = ctx;
      this.sfxGain = sg;
      this.voiceGain = vg;
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    return {
      ctx: this.ctx,
      sfxOut: this.sfxGain ?? this.ctx.destination,
      voiceOut: this.voiceGain ?? this.ctx.destination,
    };
  }

  public playBgm() {
    const el = this.ensureBgm();
    if (!el || !this.bgmEnabled) return;
    el.volume = this.bgmVolume;
    if (el.paused) {
      el.play().catch(() => {
        // browser autoplay policy: will play on next user gesture
      });
    }
  }

  public pauseBgm() {
    if (this.bgmEl && !this.bgmEl.paused) {
      this.bgmEl.pause();
    }
  }

  public setBgmEnabled(enabled: boolean) {
    this.bgmEnabled = enabled;
    this.savePrefs();
    if (enabled) this.playBgm();
    else this.pauseBgm();
  }

  public setBgmVolume(vol: number) {
    this.bgmVolume = Math.max(0, Math.min(1, vol));
    if (this.bgmEl) this.bgmEl.volume = this.bgmVolume;
    this.savePrefs();
  }

  public setSfxEnabled(enabled: boolean) {
    this.sfxEnabled = enabled;
    this.savePrefs();
  }

  public setVoiceEnabled(enabled: boolean) {
    this.voiceEnabled = enabled;
    this.savePrefs();
  }

  public setVoicePack(pack: XiangqiVoicePack) {
    this.voicePack = pack;
    this.savePrefs();
  }

  /** Layered physical wooden chess clack / slam / gong SFX */
  public playSfx(kind: "select" | "move" | "capture" | "check" | "checkmate" | "undo") {
    if (!this.sfxEnabled) return;
    const bundle = this.ensureCtx();
    if (!bundle) return;
    const { ctx, sfxOut } = bundle;
    const now = ctx.currentTime;

    const addWoodClick = (freq: number, dur: number, peak: number, offset = 0) => {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(freq, now + offset);
      osc.frequency.exponentialRampToValueAtTime(Math.max(45, freq * 0.28), now + offset + dur);
      g.gain.setValueAtTime(0.001, now + offset);
      g.gain.linearRampToValueAtTime(peak, now + offset + 0.006);
      g.gain.exponentialRampToValueAtTime(0.0008, now + offset + dur);
      osc.connect(g);
      g.connect(sfxOut);
      osc.start(now + offset);
      osc.stop(now + offset + dur + 0.01);
    };

    if (kind === "select") {
      addWoodClick(640, 0.045, 0.16);
      return;
    }
    if (kind === "undo") {
      addWoodClick(380, 0.07, 0.16);
      addWoodClick(260, 0.09, 0.12, 0.05);
      return;
    }
    if (kind === "move") {
      // Crisp rosewood piece drop: high transient + resonant body
      addWoodClick(420, 0.065, 0.32);
      addWoodClick(165, 0.11, 0.24, 0.004);
      return;
    }
    if (kind === "capture") {
      // Heavy double-piece clack + low thud
      addWoodClick(540, 0.05, 0.42);
      addWoodClick(140, 0.16, 0.48, 0.005);
      addWoodClick(290, 0.09, 0.28, 0.025);
      return;
    }
    if (kind === "check") {
      // Resonant bronze gong chime
      addWoodClick(520, 0.06, 0.34);
      [587.3, 880.0, 1174.6].forEach((f, i) => {
        const osc = ctx.createOscillator();
        const g = ctx.createGain();
        osc.type = i === 0 ? "sawtooth" : "sine";
        osc.frequency.setValueAtTime(f, now + 0.02);
        g.gain.setValueAtTime(0.001, now + 0.02);
        g.gain.linearRampToValueAtTime(0.14 / (i + 1), now + 0.04);
        g.gain.exponentialRampToValueAtTime(0.0008, now + 0.48);
        osc.connect(g);
        g.connect(sfxOut);
        osc.start(now + 0.02);
        osc.stop(now + 0.5);
      });
      return;
    }
    if (kind === "checkmate") {
      // Grand pentatonic guzheng/gong cadence
      [261.6, 329.6, 392.0, 523.25].forEach((f, idx) => {
        const osc = ctx.createOscillator();
        const g = ctx.createGain();
        osc.type = "triangle";
        osc.frequency.setValueAtTime(f, now + idx * 0.09);
        g.gain.setValueAtTime(0.001, now + idx * 0.09);
        g.gain.linearRampToValueAtTime(0.24, now + idx * 0.09 + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0008, now + idx * 0.09 + 0.65);
        osc.connect(g);
        g.connect(sfxOut);
        osc.start(now + idx * 0.09);
        osc.stop(now + idx * 0.09 + 0.68);
      });
    }
  }

  /**
   * Play pre-synthesized Doubao TTS Chinese voice clip with 3 distinct roles:
   * - red_player: Red side moves / captures / checks
   * - black_player: Black side moves / captures / checks
   * - announcer: Match start, checkmate, stalemate, winner & draw reports
   */
  public async playVoice(key: XiangqiVoiceKey, role: XiangqiVoiceRole = "announcer") {
    if (!this.voiceEnabled) return;
    const bundle = this.ensureCtx();
    if (!bundle) return;
    const pack: XiangqiVoiceRole =
      this.voicePack === "three_roles" ? role : this.voicePack;
    const cacheKey = `${pack}:${key}`;
    let buffer = this.voiceCache.get(cacheKey);
    if (!buffer) {
      try {
        const resp = await fetch(`/audio/voice/${pack}/${key}.mp3`);
        if (!resp.ok) return;
        const arr = await resp.arrayBuffer();
        buffer = await bundle.ctx.decodeAudioData(arr);
        this.voiceCache.set(cacheKey, buffer);
      } catch {
        return;
      }
    }
    try {
      if (this.activeVoice) {
        try {
          this.activeVoice.stop();
        } catch {
          // ignore
        }
      }
      const src = bundle.ctx.createBufferSource();
      src.buffer = buffer;
      src.connect(bundle.voiceOut);
      this.activeVoice = src;
      src.start(0);
    } catch {
      // ignore playback error
    }
  }
}

export const audioManager = new XiangqiAudioManager();
