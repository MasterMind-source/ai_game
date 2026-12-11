/**
 * Audio manager for BGM (Kokushi Musou), Web Audio API synthesized physical Mahjong SFX
 * (tile select, discard slam, draw slide, swap-three cascade, ding-que stamp, dice, chimes),
 * and pre-generated Chinese Mahjong MP3 voice packs (Sichuan dialect, Mandarin female/male, mixed 4-seat).
 */

export type VoicePackId = "sichuan" | "mandarin_f" | "mandarin_m";
export type VoicePackMode = VoicePackId | "mixed";

const BGM_TRACK_URL = "/audio/bgm/Kokushi_Musou/mp3/Kokushi_Musou_loop.mp3";
const MIXED_SEAT_PACKS: readonly VoicePackId[] = [
  "sichuan",
  "mandarin_f",
  "mandarin_m",
  "sichuan",
];
const PRELOAD_CALL_KEYS = [
  "peng",
  "chi",
  "gang",
  "gang_ming",
  "gang_an",
  "gang_bu",
  "hu",
  "zimo",
  "swap_three",
  "ding_que",
];
const VALID_TILE_KEY_RE = /^([1-9][WTB]|EW|SW|WW|NW|RD|GD|WD)$/;

class AudioManager {
  private bgmEl: HTMLAudioElement | null = null;
  private audioCtx: AudioContext | null = null;
  private masterGain: GainNode | null = null;
  private voiceGain: GainNode | null = null;
  private voiceBuffers = new Map<string, AudioBuffer>();
  private voiceInflight = new Map<string, Promise<AudioBuffer | null>>();
  private currentVoiceSource: AudioBufferSourceNode | null = null;

  private bgmEnabled = true;
  private sfxEnabled = true;
  private voiceEnabled = true;
  private voicePack: VoicePackMode = "sichuan";
  private bgmVolume = 0.3;
  private sfxVolume = 0.9;
  private unlockAttached = false;

  private ensureBgmElement(): HTMLAudioElement {
    if (!this.bgmEl) {
      const audio = new Audio(BGM_TRACK_URL);
      audio.loop = true;
      audio.preload = "auto";
      audio.volume = this.bgmVolume;
      this.bgmEl = audio;
    }
    return this.bgmEl;
  }

  private ensureAudioContext(): { ctx: AudioContext; out: AudioNode; voiceOut: AudioNode } | null {
    if (typeof window === "undefined") return null;
    if (!this.audioCtx) {
      const Ctx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!Ctx) return null;
      const ctx = new Ctx();
      const compressor = ctx.createDynamicsCompressor();
      compressor.threshold.setValueAtTime(-12, ctx.currentTime);
      compressor.knee.setValueAtTime(16, ctx.currentTime);
      compressor.ratio.setValueAtTime(6, ctx.currentTime);
      compressor.attack.setValueAtTime(0.002, ctx.currentTime);
      compressor.release.setValueAtTime(0.12, ctx.currentTime);

      const gain = ctx.createGain();
      gain.gain.setValueAtTime(this.sfxVolume, ctx.currentTime);
      gain.connect(compressor);

      const vGain = ctx.createGain();
      vGain.gain.setValueAtTime(Math.min(1.25, this.sfxVolume * 1.15), ctx.currentTime);
      vGain.connect(compressor);

      compressor.connect(ctx.destination);

      this.audioCtx = ctx;
      this.masterGain = gain;
      this.voiceGain = vGain;
    }
    if (this.masterGain && this.audioCtx) {
      this.masterGain.gain.setValueAtTime(this.sfxVolume, this.audioCtx.currentTime);
    }
    if (this.voiceGain && this.audioCtx) {
      this.voiceGain.gain.setValueAtTime(
        Math.min(1.25, this.sfxVolume * 1.15),
        this.audioCtx.currentTime
      );
    }
    return {
      ctx: this.audioCtx,
      out: this.masterGain ?? this.audioCtx.destination,
      voiceOut: this.voiceGain ?? this.audioCtx.destination,
    };
  }

  private runWithCtx(
    fn: (ctx: AudioContext, out: AudioNode, voiceOut: AudioNode, now: number) => void
  ) {
    if (!this.sfxEnabled) return;
    const bundle = this.ensureAudioContext();
    if (!bundle) return;
    const { ctx, out, voiceOut } = bundle;
    if (ctx.state === "suspended") {
      ctx
        .resume()
        .then(() => {
          if (ctx.state === "running") {
            fn(ctx, out, voiceOut, ctx.currentTime + 0.005);
          }
        })
        .catch(() => {});
      return;
    }
    fn(ctx, out, voiceOut, ctx.currentTime + 0.003);
  }

  private attachGestureUnlock() {
    if (this.unlockAttached || typeof window === "undefined") return;
    this.unlockAttached = true;
    const unlock = () => {
      this.unlockAttached = false;
      window.removeEventListener("pointerdown", unlock);
      window.removeEventListener("keydown", unlock);
      const bundle = this.ensureAudioContext();
      if (bundle && bundle.ctx.state === "suspended") {
        bundle.ctx.resume().catch(() => {});
      }
      if (this.bgmEnabled) {
        this.playBgmNow();
      }
      if (this.sfxEnabled && this.voiceEnabled) {
        this.preloadVoiceClips();
      }
    };
    window.addEventListener("pointerdown", unlock, { passive: true });
    window.addEventListener("keydown", unlock, { passive: true });
  }

  private playBgmNow() {
    const el = this.ensureBgmElement();
    el.volume = this.bgmVolume;
    const promise = el.play();
    if (promise && typeof promise.catch === "function") {
      promise.catch(() => {
        this.attachGestureUnlock();
      });
    }
  }

  private resolvePack(seat?: number | null): VoicePackId {
    if (this.voicePack === "mixed") {
      const idx = typeof seat === "number" && seat >= 0 ? seat % MIXED_SEAT_PACKS.length : 0;
      return MIXED_SEAT_PACKS[idx];
    }
    return this.voicePack;
  }

  private loadVoiceBuffer(pack: VoicePackId, key: string): Promise<AudioBuffer | null> {
    const cacheKey = `${pack}/${key}`;
    const cached = this.voiceBuffers.get(cacheKey);
    if (cached) return Promise.resolve(cached);

    const existing = this.voiceInflight.get(cacheKey);
    if (existing) return existing;

    const bundle = this.ensureAudioContext();
    if (!bundle) return Promise.resolve(null);

    const url = `/audio/voice/${pack}/${key}.mp3`;
    const promise = fetch(url)
      .then((resp) => {
        if (!resp.ok) return null;
        return resp.arrayBuffer();
      })
      .then((arr) => {
        if (!arr) return null;
        return bundle.ctx.decodeAudioData(arr.slice(0));
      })
      .then((buf) => {
        if (buf) {
          this.voiceBuffers.set(cacheKey, buf);
        }
        return buf;
      })
      .catch(() => null)
      .finally(() => {
        this.voiceInflight.delete(cacheKey);
      });

    this.voiceInflight.set(cacheKey, promise);
    return promise;
  }

  private preloadVoiceClips() {
    const packs: VoicePackId[] =
      this.voicePack === "mixed" ? ["sichuan", "mandarin_f", "mandarin_m"] : [this.voicePack];
    for (const pack of packs) {
      for (const key of PRELOAD_CALL_KEYS) {
        void this.loadVoiceBuffer(pack, key);
      }
    }
  }

  /** Play a pre-generated MP3 voice clip through Web Audio with optional stagger and overlap guard */
  playVoiceClip(
    key: string,
    opts?: { seat?: number | null; delaySec?: number; interrupt?: boolean }
  ) {
    if (!this.sfxEnabled || !this.voiceEnabled || !key) return;
    const pack = this.resolvePack(opts?.seat);
    const delaySec = opts?.delaySec ?? 0;
    const interrupt = opts?.interrupt ?? true;

    void this.loadVoiceBuffer(pack, key).then((buf) => {
      if (!buf || !this.sfxEnabled || !this.voiceEnabled) return;
      this.runWithCtx((ctx, _out, voiceOut, now) => {
        if (interrupt && this.currentVoiceSource) {
          try {
            this.currentVoiceSource.stop();
          } catch {
            // ignore already-stopped node
          }
          this.currentVoiceSource = null;
        }
        const src = ctx.createBufferSource();
        src.buffer = buf;
        src.connect(voiceOut);
        if (interrupt) {
          this.currentVoiceSource = src;
          src.onended = () => {
            if (this.currentVoiceSource === src) {
              this.currentVoiceSource = null;
            }
          };
        }
        src.start(now + delaySec);
      });
    });
  }

  configure(opts: {
    bgmEnabled: boolean;
    sfxEnabled: boolean;
    voiceEnabled?: boolean;
    voicePack?: VoicePackMode;
    bgmVolume?: number;
    sfxVolume?: number;
  }) {
    this.bgmEnabled = opts.bgmEnabled;
    this.sfxEnabled = opts.sfxEnabled;
    if (typeof opts.voiceEnabled === "boolean") {
      this.voiceEnabled = opts.voiceEnabled;
    }
    if (opts.voicePack) {
      this.voicePack = opts.voicePack;
    }
    if (typeof opts.bgmVolume === "number") {
      this.bgmVolume = Math.max(0, Math.min(1, opts.bgmVolume));
    }
    if (typeof opts.sfxVolume === "number") {
      this.sfxVolume = Math.max(0, Math.min(1, opts.sfxVolume));
      if (this.masterGain && this.audioCtx) {
        this.masterGain.gain.setValueAtTime(this.sfxVolume, this.audioCtx.currentTime);
      }
      if (this.voiceGain && this.audioCtx) {
        this.voiceGain.gain.setValueAtTime(
          Math.min(1.25, this.sfxVolume * 1.15),
          this.audioCtx.currentTime
        );
      }
    }
    this.attachGestureUnlock();
    if (this.bgmEnabled) {
      this.playBgmNow();
    } else if (this.bgmEl) {
      this.bgmEl.pause();
    }
  }

  setBgmEnabled(enabled: boolean) {
    this.bgmEnabled = enabled;
    if (enabled) {
      this.playBgmNow();
    } else if (this.bgmEl) {
      this.bgmEl.pause();
    }
  }

  setBgmVolume(volume: number) {
    this.bgmVolume = Math.max(0, Math.min(1, volume));
    if (this.bgmEl) {
      this.bgmEl.volume = this.bgmVolume;
    }
  }

  setSfxEnabled(enabled: boolean) {
    this.sfxEnabled = enabled;
  }

  setSfxVolume(volume: number) {
    this.sfxVolume = Math.max(0, Math.min(1, volume));
    if (this.masterGain && this.audioCtx) {
      this.masterGain.gain.setValueAtTime(this.sfxVolume, this.audioCtx.currentTime);
    }
    if (this.voiceGain && this.audioCtx) {
      this.voiceGain.gain.setValueAtTime(
        Math.min(1.25, this.sfxVolume * 1.15),
        this.audioCtx.currentTime
      );
    }
  }

  setVoiceEnabled(enabled: boolean) {
    this.voiceEnabled = enabled;
    if (!enabled && this.currentVoiceSource) {
      try {
        this.currentVoiceSource.stop();
      } catch {
        // ignore
      }
      this.currentVoiceSource = null;
    } else if (enabled && this.sfxEnabled) {
      this.preloadVoiceClips();
    }
  }

  setVoicePack(pack: VoicePackMode) {
    this.voicePack = pack;
    if (this.sfxEnabled && this.voiceEnabled) {
      this.preloadVoiceClips();
    }
  }

  private jitter(base: number, pct = 0.045): number {
    return base * (1 + (Math.random() * 2 - 1) * pct);
  }

  private playNoiseBurst(
    ctx: AudioContext,
    out: AudioNode,
    startTime: number,
    duration: number,
    freq: number,
    q: number,
    gainVal: number,
    decayRatio = 0.2
  ) {
    const bufLen = Math.max(1, Math.floor(ctx.sampleRate * duration));
    const buffer = ctx.createBuffer(1, bufLen, ctx.sampleRate);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < bufLen; i++) {
      data[i] = (Math.random() * 2 - 1) * Math.exp(-i / (bufLen * decayRatio));
    }
    const src = ctx.createBufferSource();
    src.buffer = buffer;

    const filter = ctx.createBiquadFilter();
    filter.type = "bandpass";
    filter.frequency.setValueAtTime(freq, startTime);
    filter.Q.setValueAtTime(q, startTime);

    const g = ctx.createGain();
    g.gain.setValueAtTime(Math.max(0.001, gainVal), startTime);
    g.gain.exponentialRampToValueAtTime(0.001, startTime + duration);

    src.connect(filter);
    filter.connect(g);
    g.connect(out);
    src.start(startTime);
  }

  /** Synthesize one physical ceramic/ivory mahjong tile strike at a scheduled time */
  private scheduleTileClack(
    ctx: AudioContext,
    out: AudioNode,
    t: number,
    intensity = 1.0,
    bright = false
  ) {
    this.playNoiseBurst(
      ctx,
      out,
      t,
      0.045,
      this.jitter(bright ? 3100 : 2150, 0.05),
      2.6,
      0.92 * intensity,
      0.16
    );
    this.playNoiseBurst(
      ctx,
      out,
      t,
      0.025,
      this.jitter(bright ? 4800 : 3900, 0.05),
      4.0,
      0.58 * intensity,
      0.14
    );

    const body = ctx.createOscillator();
    const bodyGain = ctx.createGain();
    body.type = "triangle";
    body.frequency.setValueAtTime(this.jitter(bright ? 1420 : 1080, 0.04), t);
    body.frequency.exponentialRampToValueAtTime(bright ? 620 : 410, t + 0.032);
    bodyGain.gain.setValueAtTime(0.32 * intensity, t);
    bodyGain.gain.exponentialRampToValueAtTime(0.001, t + 0.038);
    body.connect(bodyGain);
    bodyGain.connect(out);
    body.start(t);
    body.stop(t + 0.042);

    const thud = ctx.createOscillator();
    const thudGain = ctx.createGain();
    thud.type = "sine";
    thud.frequency.setValueAtTime(this.jitter(bright ? 260 : 310, 0.04), t);
    thud.frequency.exponentialRampToValueAtTime(84, t + 0.072);
    thudGain.gain.setValueAtTime((bright ? 0.28 : 0.62) * intensity, t);
    thudGain.gain.exponentialRampToValueAtTime(0.001, t + 0.082);
    thud.connect(thudGain);
    thudGain.connect(out);
    thud.start(t);
    thud.stop(t + 0.088);
  }

  /** Crisp, tactile ivory click when selecting/lifting a tile */
  playTileSelect() {
    this.runWithCtx((ctx, out, _voiceOut, now) => {
      this.scheduleTileClack(ctx, out, now, 0.62, true);
    });
  }

  /** Weighty Mahjong tile slam onto wooden felt ("啪!") + optional spoken tile callout ("三万!") */
  playTileDiscard(tileCode?: string, seat?: number | null) {
    this.runWithCtx((ctx, out, _voiceOut, now) => {
      this.scheduleTileClack(ctx, out, now, 1.0, false);
    });
    if (tileCode && VALID_TILE_KEY_RE.test(tileCode)) {
      this.playVoiceClip(tileCode, { seat, delaySec: 0.03, interrupt: true });
    }
  }

  /** Generic tile clack alias */
  playTileClick(pitchShift = 1.0) {
    if (pitchShift >= 1.15) {
      this.playTileSelect();
    } else {
      this.playTileDiscard();
    }
  }

  /** Soft tile draw slide & light set-down ("沙哒") */
  playDraw() {
    this.runWithCtx((ctx, out, _voiceOut, now) => {
      this.playNoiseBurst(ctx, out, now, 0.055, this.jitter(3200, 0.06), 1.8, 0.28, 0.42);
      this.playNoiseBurst(ctx, out, now + 0.032, 0.028, this.jitter(2100, 0.05), 3.4, 0.36, 0.18);
    });
  }

  /** Cascading 3-tile shuffle sound + voice callout for Sichuan Swap-Three ("换三张") */
  playSwapThree(seat?: number | null) {
    this.runWithCtx((ctx, out, _voiceOut, now) => {
      [0, 0.055, 0.11, 0.175, 0.23].forEach((offset, idx) => {
        this.scheduleTileClack(ctx, out, now + offset, 0.52 + idx * 0.08, idx < 3);
      });
    });
    this.playVoiceClip("swap_three", { seat, delaySec: 0.05, interrupt: true });
  }

  /** Crisp wooden seal stamp sound + voice callout for Ding-Que ("定缺") */
  playDingQue(seat?: number | null) {
    this.runWithCtx((ctx, out, _voiceOut, now) => {
      this.playNoiseBurst(ctx, out, now, 0.04, 1500, 2.5, 0.65, 0.2);
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(523.25, now);
      osc.frequency.exponentialRampToValueAtTime(392.0, now + 0.14);
      g.gain.setValueAtTime(0.32, now);
      g.gain.exponentialRampToValueAtTime(0.001, now + 0.18);
      osc.connect(g);
      g.connect(out);
      osc.start(now);
      osc.stop(now + 0.2);
    });
    this.playVoiceClip("ding_que", { seat, delaySec: 0.02, interrupt: true });
  }

  /** Light muted tap when passing an optional call */
  playPass() {
    this.runWithCtx((ctx, out, _voiceOut, now) => {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(360, now);
      osc.frequency.exponentialRampToValueAtTime(240, now + 0.07);
      g.gain.setValueAtTime(0.18, now);
      g.gain.exponentialRampToValueAtTime(0.001, now + 0.08);
      osc.connect(g);
      g.connect(out);
      osc.start(now);
      osc.stop(now + 0.09);
    });
  }

  /** Gentle jade chime when a Peng/Gang/Hu prompt opens for the human player */
  playTurnPrompt() {
    this.runWithCtx((ctx, out, _voiceOut, now) => {
      [659.25, 880.0].forEach((freq, i) => {
        const t = now + i * 0.075;
        const osc = ctx.createOscillator();
        const g = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(freq, t);
        g.gain.setValueAtTime(0.18, t);
        g.gain.exponentialRampToValueAtTime(0.001, t + 0.24);
        osc.connect(g);
        g.connect(out);
        osc.start(t);
        osc.stop(t + 0.26);
      });
    });
  }

  /** Realistic multi-bounce ivory dice roll on wood/felt */
  playDiceRoll() {
    this.runWithCtx((ctx, out, _voiceOut, now) => {
      const bounces = [0, 0.068, 0.132, 0.21, 0.3, 0.405, 0.53, 0.68, 0.86];
      bounces.forEach((offset, idx) => {
        const t = now + offset;
        const intensity = Math.max(0.28, 0.8 - idx * 0.055);
        const freq = 1650 + ((idx * 347) % 1050);
        this.playNoiseBurst(ctx, out, t, 0.034, freq, 4.6, intensity, 0.2);
      });
    });
  }

  /** Distinct impactful sounds + real MP3 Chinese callout for Peng, Gang, Chi, and Hu */
  playCall(
    type: "peng" | "chi" | "gang" | "hu",
    opts?: {
      isZimo?: boolean;
      gangKind?: "gang_ming" | "gang_an" | "gang_bu";
      winKind?: string;
      seat?: number | null;
    }
  ) {
    let voiceKey: string = type;
    if (type === "hu") {
      const wk = opts?.winKind ?? "";
      if (wk === "gang_shang_hua") voiceKey = "gang_shang_hua";
      else if (wk === "qiang_gang_hu" || wk === "rob_gang") voiceKey = "rob_gang";
      else if (wk === "haidi_zimo" || wk === "haidi_pao") voiceKey = "haidi";
      else if (opts?.isZimo || wk === "zimo") voiceKey = "zimo";
      else voiceKey = "hu";
    } else if (type === "gang" && opts?.gangKind) {
      voiceKey = opts.gangKind;
    }
    this.playVoiceClip(voiceKey, { seat: opts?.seat, delaySec: 0.015, interrupt: true });

    this.runWithCtx((ctx, out, _voiceOut, now) => {
      if (type === "hu") {
        this.scheduleTileClack(ctx, out, now, 1.1, false);
        const notes = [523.25, 587.33, 659.25, 783.99, 880.0, 1046.5];
        notes.forEach((freq, i) => {
          const t = now + 0.04 + i * 0.06;
          const osc = ctx.createOscillator();
          const g = ctx.createGain();
          osc.type = "triangle";
          osc.frequency.setValueAtTime(freq, t);
          g.gain.setValueAtTime(0.3, t);
          g.gain.exponentialRampToValueAtTime(0.001, t + 0.58);
          osc.connect(g);
          g.connect(out);
          osc.start(t);
          osc.stop(t + 0.6);
        });
        return;
      }

      if (type === "peng") {
        this.scheduleTileClack(ctx, out, now, 1.0, false);
        this.scheduleTileClack(ctx, out, now + 0.075, 0.92, true);
        [440, 587.33].forEach((f, i) => {
          const t = now + i * 0.075;
          const osc = ctx.createOscillator();
          const g = ctx.createGain();
          osc.type = "triangle";
          osc.frequency.setValueAtTime(f, t);
          g.gain.setValueAtTime(0.28, t);
          g.gain.exponentialRampToValueAtTime(0.001, t + 0.25);
          osc.connect(g);
          g.connect(out);
          osc.start(t);
          osc.stop(t + 0.27);
        });
        return;
      }

      if (type === "gang") {
        [0, 0.055, 0.11].forEach((offset, idx) => {
          this.scheduleTileClack(ctx, out, now + offset, 0.95, idx === 2);
        });
        [261.63, 392.0, 523.25].forEach((f) => {
          const osc = ctx.createOscillator();
          const g = ctx.createGain();
          osc.type = "sawtooth";
          const lp = ctx.createBiquadFilter();
          lp.type = "lowpass";
          lp.frequency.setValueAtTime(1450, now + 0.06);
          lp.frequency.exponentialRampToValueAtTime(420, now + 0.52);
          osc.frequency.setValueAtTime(f, now + 0.06);
          g.gain.setValueAtTime(0.18, now + 0.06);
          g.gain.exponentialRampToValueAtTime(0.001, now + 0.55);
          osc.connect(lp);
          lp.connect(g);
          g.connect(out);
          osc.start(now + 0.06);
          osc.stop(now + 0.58);
        });
        return;
      }

      this.scheduleTileClack(ctx, out, now, 0.8, true);
      this.scheduleTileClack(ctx, out, now + 0.06, 0.72, true);
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(523.25, now);
      osc.frequency.exponentialRampToValueAtTime(659.25, now + 0.16);
      g.gain.setValueAtTime(0.22, now);
      g.gain.exponentialRampToValueAtTime(0.001, now + 0.22);
      osc.connect(g);
      g.connect(out);
      osc.start(now);
      osc.stop(now + 0.24);
    });
  }

  /** Settlement reveal sound effect (win / loss / exhaustive draw) */
  playSettlement(outcome: "win" | "loss" | "draw") {
    this.runWithCtx((ctx, out, _voiceOut, now) => {
      if (outcome === "win") {
        const melody = [523.25, 659.25, 783.99, 1046.5];
        melody.forEach((f, idx) => {
          const t = now + idx * 0.085;
          const osc = ctx.createOscillator();
          const g = ctx.createGain();
          osc.type = "triangle";
          osc.frequency.setValueAtTime(f, t);
          g.gain.setValueAtTime(0.3, t);
          g.gain.exponentialRampToValueAtTime(0.001, t + 0.65);
          osc.connect(g);
          g.connect(out);
          osc.start(t);
          osc.stop(t + 0.68);
        });
      } else if (outcome === "loss") {
        [440, 392, 329.63].forEach((f, idx) => {
          const t = now + idx * 0.13;
          const osc = ctx.createOscillator();
          const g = ctx.createGain();
          osc.type = "sine";
          osc.frequency.setValueAtTime(f, t);
          g.gain.setValueAtTime(0.25, t);
          g.gain.exponentialRampToValueAtTime(0.001, t + 0.45);
          osc.connect(g);
          g.connect(out);
          osc.start(t);
          osc.stop(t + 0.48);
        });
      } else {
        [440, 440].forEach((f, idx) => {
          const t = now + idx * 0.16;
          const osc = ctx.createOscillator();
          const g = ctx.createGain();
          osc.type = "triangle";
          osc.frequency.setValueAtTime(f, t);
          g.gain.setValueAtTime(0.22, t);
          g.gain.exponentialRampToValueAtTime(0.001, t + 0.32);
          osc.connect(g);
          g.connect(out);
          osc.start(t);
          osc.stop(t + 0.35);
        });
      }
    });
  }
}

export const audioManager = new AudioManager();
