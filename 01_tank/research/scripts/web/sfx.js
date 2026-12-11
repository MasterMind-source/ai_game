/**
 * Procedural Web Audio SFX Engine for Tank Trouble AI Arena.
 * Zero external audio files — crisp, non-clipping retro-arcade synthesis:
 *   1. fire           — punchy cannon pop + brief barrel snap
 *   2. bounce         — metallic ricochet ping (scales slightly with bounce count)
 *   3. explode        — layered tank destruction boom + debris crackle
 *   4. move           — subtle continuous tank engine/tread hum modulated by live tank speeds
 *   5. pickup_collect — bright ascending dual-note arcade chime
 *   6. laser_fire     — high-frequency pulse sweep + electric shimmer
 *   7. frag_explode   — deep two-stage blast + shrapnel crackle
 *   8. homing_lock    — crisp dual radar lock-on ping
 *   9. shotgun_fire   — heavy wide-band boom + muzzle blast
 *  10. shield_block   — crystalline energy shield shatter
 */

export class TankSfxEngine {
  constructor({ arenaWidth = 720, volume = 0.7 } = {}) {
    this.arenaWidth = arenaWidth;
    this.volume = volume;
    this.muted = false;
    this.ctx = null;
    this.masterGain = null;
    this.compressor = null;
    this.noiseBuffer = null;

    // Continuous engine/tread nodes
    this.engineOsc = null;
    this.engineSubOsc = null;
    this.engineLfo = null;
    this.engineLfoGain = null;
    this.engineFilter = null;
    this.engineGain = null;
    this.engineStarted = false;

    // Rate-limit timestamps (ms) so 4P chaos stays crisp instead of buzzing
    this.lastFireMs = 0;
    this.lastBounceMs = 0;
    this.lastExplodeMs = 0;
    this.lastPickupMs = 0;
    this.lastLaserMs = 0;
    this.lastFragMs = 0;
    this.lastHomingLockMs = 0;
    this.lastShotgunMs = 0;
    this.lastShieldBlockMs = 0;
    this.bounceCountWindow = 0;
    this.bounceWindowStart = 0;
  }

  _ensureContext() {
    if (this.ctx) {
      if (this.ctx.state === 'suspended') {
        this.ctx.resume().catch(() => {});
      }
      return true;
    }
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return false;

    this.ctx = new AudioCtx();
    this.compressor = this.ctx.createDynamicsCompressor();
    this.compressor.threshold.value = -14;
    this.compressor.knee.value = 18;
    this.compressor.ratio.value = 6;
    this.compressor.attack.value = 0.003;
    this.compressor.release.value = 0.14;

    this.masterGain = this.ctx.createGain();
    this.masterGain.gain.value = this.muted ? 0 : this.volume;

    this.compressor.connect(this.masterGain);
    this.masterGain.connect(this.ctx.destination);

    // Pre-generate 1.2s white noise buffer for cannon snaps & explosions
    const sr = this.ctx.sampleRate;
    const len = Math.floor(sr * 1.2);
    this.noiseBuffer = this.ctx.createBuffer(1, len, sr);
    const data = this.noiseBuffer.getChannelData(0);
    for (let i = 0; i < len; i++) {
      data[i] = Math.random() * 2 - 1;
    }

    return true;
  }

  unlock() {
    this._ensureContext();
  }

  setMuted(muted) {
    this.muted = Boolean(muted);
    if (this.masterGain && this.ctx) {
      const now = this.ctx.currentTime;
      this.masterGain.gain.cancelScheduledValues(now);
      this.masterGain.gain.setTargetAtTime(this.muted ? 0 : this.volume, now, 0.02);
    }
    if (this.muted) this.stopEngine();
  }

  setVolume(vol) {
    this.volume = Math.max(0, Math.min(1, Number(vol) || 0));
    if (this.masterGain && this.ctx && !this.muted) {
      const now = this.ctx.currentTime;
      this.masterGain.gain.cancelScheduledValues(now);
      this.masterGain.gain.setTargetAtTime(this.volume, now, 0.02);
    }
  }

  _panForX(x) {
    if (!Number.isFinite(x) || !this.arenaWidth) return 0;
    const norm = (x / this.arenaWidth) * 2 - 1;
    return Math.max(-0.7, Math.min(0.7, norm * 0.7));
  }

  _makeOut(x) {
    if (typeof this.ctx.createStereoPanner === 'function') {
      const panner = this.ctx.createStereoPanner();
      panner.pan.value = this._panForX(x);
      panner.connect(this.compressor);
      return panner;
    }
    return this.compressor;
  }

  /**
   * 1. Bullet fire: crisp arcade cannon thump + brief muzzle crack
   */
  playFire(x = 360) {
    if (this.muted) return;
    const nowMs = performance.now();
    if (nowMs - this.lastFireMs < 24) return;
    this.lastFireMs = nowMs;

    if (!this._ensureContext() || this.ctx.state !== 'running') return;

    const t = this.ctx.currentTime;
    const out = this._makeOut(x);
    const jitter = 0.94 + Math.random() * 0.12;

    // Punchy low-mid body sweep
    const osc = this.ctx.createOscillator();
    const oscGain = this.ctx.createGain();
    osc.type = 'triangle';
    osc.frequency.setValueAtTime(245 * jitter, t);
    osc.frequency.exponentialRampToValueAtTime(64 * jitter, t + 0.085);

    oscGain.gain.setValueAtTime(0.001, t);
    oscGain.gain.linearRampToValueAtTime(0.28, t + 0.004);
    oscGain.gain.exponentialRampToValueAtTime(0.001, t + 0.095);

    osc.connect(oscGain);
    oscGain.connect(out);
    osc.start(t);
    osc.stop(t + 0.1);

    // Brief filtered muzzle pop
    const noise = this.ctx.createBufferSource();
    noise.buffer = this.noiseBuffer;
    const bp = this.ctx.createBiquadFilter();
    bp.type = 'bandpass';
    bp.frequency.setValueAtTime(1450 * jitter, t);
    bp.Q.value = 1.6;

    const nGain = this.ctx.createGain();
    nGain.gain.setValueAtTime(0.001, t);
    nGain.gain.linearRampToValueAtTime(0.16, t + 0.003);
    nGain.gain.exponentialRampToValueAtTime(0.001, t + 0.042);

    noise.connect(bp);
    bp.connect(nGain);
    nGain.connect(out);
    noise.start(t, Math.random() * 0.5, 0.05);
  }

  /**
   * 2. Bullet ricochet / wall bounce: short crisp arcade ping
   */
  playBounce(x = 360, bounces = 1) {
    if (this.muted) return;
    const nowMs = performance.now();
    if (nowMs - this.bounceWindowStart > 250) {
      this.bounceWindowStart = nowMs;
      this.bounceCountWindow = 0;
    }
    if (nowMs - this.lastBounceMs < 26 || this.bounceCountWindow >= 6) return;
    this.lastBounceMs = nowMs;
    this.bounceCountWindow += 1;

    if (!this._ensureContext() || this.ctx.state !== 'running') return;

    const t = this.ctx.currentTime;
    const out = this._makeOut(x);
    const step = Math.min(bounces, 8);
    const baseFreq = (560 + step * 48) * (0.96 + Math.random() * 0.08);

    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(baseFreq, t);
    osc.frequency.exponentialRampToValueAtTime(baseFreq * 1.42, t + 0.022);
    osc.frequency.exponentialRampToValueAtTime(baseFreq * 0.88, t + 0.065);

    gain.gain.setValueAtTime(0.001, t);
    gain.gain.linearRampToValueAtTime(0.13, t + 0.003);
    gain.gain.exponentialRampToValueAtTime(0.001, t + 0.07);

    osc.connect(gain);
    gain.connect(out);
    osc.start(t);
    osc.stop(t + 0.075);

    // Subtle metallic click harmonic
    const overtone = this.ctx.createOscillator();
    const oGain = this.ctx.createGain();
    overtone.type = 'triangle';
    overtone.frequency.setValueAtTime(baseFreq * 2.15, t);
    oGain.gain.setValueAtTime(0.001, t);
    oGain.gain.linearRampToValueAtTime(0.05, t + 0.002);
    oGain.gain.exponentialRampToValueAtTime(0.001, t + 0.03);

    overtone.connect(oGain);
    oGain.connect(out);
    overtone.start(t);
    overtone.stop(t + 0.035);
  }

  /**
   * 3. Tank destroyed: layered sub-bass thump + low-passed explosion roar + crackle
   */
  playExplosion(x = 360, isSuicide = false) {
    if (this.muted) return;
    const nowMs = performance.now();
    if (nowMs - this.lastExplodeMs < 35) return;
    this.lastExplodeMs = nowMs;

    if (!this._ensureContext() || this.ctx.state !== 'running') return;

    const t = this.ctx.currentTime;
    const out = this._makeOut(x);

    // Sub-bass boom
    const sub = this.ctx.createOscillator();
    const subGain = this.ctx.createGain();
    sub.type = 'sine';
    sub.frequency.setValueAtTime(isSuicide ? 115 : 140, t);
    sub.frequency.exponentialRampToValueAtTime(30, t + 0.28);

    subGain.gain.setValueAtTime(0.001, t);
    subGain.gain.linearRampToValueAtTime(0.45, t + 0.008);
    subGain.gain.exponentialRampToValueAtTime(0.001, t + 0.34);

    sub.connect(subGain);
    subGain.connect(out);
    sub.start(t);
    sub.stop(t + 0.36);

    // Low-pass swept noise blast
    const blast = this.ctx.createBufferSource();
    blast.buffer = this.noiseBuffer;
    const lp = this.ctx.createBiquadFilter();
    lp.type = 'lowpass';
    lp.frequency.setValueAtTime(1650, t);
    lp.frequency.exponentialRampToValueAtTime(130, t + 0.42);
    lp.Q.value = 1.2;

    const bGain = this.ctx.createGain();
    bGain.gain.setValueAtTime(0.001, t);
    bGain.gain.linearRampToValueAtTime(0.36, t + 0.01);
    bGain.gain.exponentialRampToValueAtTime(0.001, t + 0.45);

    blast.connect(lp);
    lp.connect(bGain);
    bGain.connect(out);
    blast.start(t, 0, 0.48);

    // High-mid metallic debris crackle
    const debris = this.ctx.createBufferSource();
    debris.buffer = this.noiseBuffer;
    const hp = this.ctx.createBiquadFilter();
    hp.type = 'bandpass';
    hp.frequency.setValueAtTime(2400, t + 0.02);
    hp.frequency.exponentialRampToValueAtTime(750, t + 0.22);
    hp.Q.value = 2.0;

    const dGain = this.ctx.createGain();
    dGain.gain.setValueAtTime(0.001, t + 0.015);
    dGain.gain.linearRampToValueAtTime(0.14, t + 0.03);
    dGain.gain.exponentialRampToValueAtTime(0.001, t + 0.24);

    debris.connect(hp);
    hp.connect(dGain);
    dGain.connect(out);
    debris.start(t + 0.015, 0.35, 0.26);
  }

  /**
   * 5. Powerup collected: bright ascending dual-note retro arcade chime
   */
  playPickup(x = 360) {
    if (this.muted) return;
    const nowMs = performance.now();
    if (nowMs - this.lastPickupMs < 35) return;
    this.lastPickupMs = nowMs;

    if (!this._ensureContext() || this.ctx.state !== 'running') return;

    const t = this.ctx.currentTime;
    const out = this._makeOut(x);

    // Note 1: 587Hz -> 622Hz
    const osc1 = this.ctx.createOscillator();
    const g1 = this.ctx.createGain();
    osc1.type = 'triangle';
    osc1.frequency.setValueAtTime(587, t);
    osc1.frequency.exponentialRampToValueAtTime(622, t + 0.065);
    g1.gain.setValueAtTime(0.001, t);
    g1.gain.linearRampToValueAtTime(0.20, t + 0.006);
    g1.gain.exponentialRampToValueAtTime(0.001, t + 0.075);
    osc1.connect(g1);
    g1.connect(out);
    osc1.start(t);
    osc1.stop(t + 0.08);

    // Note 2: 880Hz -> 1175Hz
    const osc2 = this.ctx.createOscillator();
    const g2 = this.ctx.createGain();
    osc2.type = 'triangle';
    osc2.frequency.setValueAtTime(880, t + 0.062);
    osc2.frequency.exponentialRampToValueAtTime(1175, t + 0.165);
    g2.gain.setValueAtTime(0.001, t + 0.062);
    g2.gain.linearRampToValueAtTime(0.24, t + 0.07);
    g2.gain.exponentialRampToValueAtTime(0.001, t + 0.185);
    osc2.connect(g2);
    g2.connect(out);
    osc2.start(t + 0.062);
    osc2.stop(t + 0.195);

    // High octave sparkle
    const shim = this.ctx.createOscillator();
    const gs = this.ctx.createGain();
    shim.type = 'sine';
    shim.frequency.setValueAtTime(1760, t + 0.065);
    gs.gain.setValueAtTime(0.001, t + 0.065);
    gs.gain.linearRampToValueAtTime(0.09, t + 0.075);
    gs.gain.exponentialRampToValueAtTime(0.001, t + 0.175);
    shim.connect(gs);
    gs.connect(out);
    shim.start(t + 0.065);
    shim.stop(t + 0.185);
  }

  /**
   * 6. Reflected laser fire: high-frequency sci-fi pulse sweep + electric shimmer
   */
  playLaser(x = 360) {
    if (this.muted) return;
    const nowMs = performance.now();
    if (nowMs - this.lastLaserMs < 45) return;
    this.lastLaserMs = nowMs;

    if (!this._ensureContext() || this.ctx.state !== 'running') return;

    const t = this.ctx.currentTime;
    const out = this._makeOut(x);

    // Swept sawtooth energy beam
    const osc = this.ctx.createOscillator();
    const bp = this.ctx.createBiquadFilter();
    const gain = this.ctx.createGain();
    osc.type = 'sawtooth';
    osc.frequency.setValueAtTime(2350, t);
    osc.frequency.exponentialRampToValueAtTime(340, t + 0.22);
    bp.type = 'bandpass';
    bp.frequency.setValueAtTime(2600, t);
    bp.frequency.exponentialRampToValueAtTime(600, t + 0.22);
    bp.Q.value = 1.4;
    gain.gain.setValueAtTime(0.001, t);
    gain.gain.linearRampToValueAtTime(0.24, t + 0.005);
    gain.gain.exponentialRampToValueAtTime(0.001, t + 0.235);
    osc.connect(bp);
    bp.connect(gain);
    gain.connect(out);
    osc.start(t);
    osc.stop(t + 0.245);

    // High piercing sine whistle
    const hi = this.ctx.createOscillator();
    const hGain = this.ctx.createGain();
    hi.type = 'sine';
    hi.frequency.setValueAtTime(3400, t);
    hi.frequency.exponentialRampToValueAtTime(820, t + 0.155);
    hGain.gain.setValueAtTime(0.001, t);
    hGain.gain.linearRampToValueAtTime(0.14, t + 0.004);
    hGain.gain.exponentialRampToValueAtTime(0.001, t + 0.165);
    hi.connect(hGain);
    hGain.connect(out);
    hi.start(t);
    hi.stop(t + 0.175);

    // Brief electric arc crack
    const arc = this.ctx.createBufferSource();
    arc.buffer = this.noiseBuffer;
    const hp = this.ctx.createBiquadFilter();
    hp.type = 'bandpass';
    hp.frequency.setValueAtTime(2800, t);
    hp.Q.value = 2.2;
    const aGain = this.ctx.createGain();
    aGain.gain.setValueAtTime(0.001, t);
    aGain.gain.linearRampToValueAtTime(0.14, t + 0.003);
    aGain.gain.exponentialRampToValueAtTime(0.001, t + 0.06);
    arc.connect(hp);
    hp.connect(aGain);
    aGain.connect(out);
    arc.start(t, Math.random() * 0.4, 0.07);
  }

  /**
   * 7. Frag Bomb detonation: deep two-stage blast + sharp shrapnel burst
   */
  playFragExplode(x = 360) {
    if (this.muted) return;
    const nowMs = performance.now();
    if (nowMs - this.lastFragMs < 40) return;
    this.lastFragMs = nowMs;

    if (!this._ensureContext() || this.ctx.state !== 'running') return;

    const t = this.ctx.currentTime;
    const out = this._makeOut(x);

    // Sub punch
    const sub = this.ctx.createOscillator();
    const sGain = this.ctx.createGain();
    sub.type = 'sine';
    sub.frequency.setValueAtTime(165, t);
    sub.frequency.exponentialRampToValueAtTime(36, t + 0.24);
    sGain.gain.setValueAtTime(0.001, t);
    sGain.gain.linearRampToValueAtTime(0.38, t + 0.006);
    sGain.gain.exponentialRampToValueAtTime(0.001, t + 0.28);
    sub.connect(sGain);
    sGain.connect(out);
    sub.start(t);
    sub.stop(t + 0.30);

    // Low-passed detonation roar
    const blast = this.ctx.createBufferSource();
    blast.buffer = this.noiseBuffer;
    const lp = this.ctx.createBiquadFilter();
    lp.type = 'lowpass';
    lp.frequency.setValueAtTime(1800, t);
    lp.frequency.exponentialRampToValueAtTime(180, t + 0.32);
    lp.Q.value = 1.3;
    const bGain = this.ctx.createGain();
    bGain.gain.setValueAtTime(0.001, t);
    bGain.gain.linearRampToValueAtTime(0.34, t + 0.008);
    bGain.gain.exponentialRampToValueAtTime(0.001, t + 0.34);
    blast.connect(lp);
    lp.connect(bGain);
    bGain.connect(out);
    blast.start(t, 0.1, 0.36);

    // Delayed shrapnel metallic scatter
    const shrap = this.ctx.createBufferSource();
    shrap.buffer = this.noiseBuffer;
    const bp = this.ctx.createBiquadFilter();
    bp.type = 'bandpass';
    bp.frequency.setValueAtTime(3000, t + 0.025);
    bp.frequency.exponentialRampToValueAtTime(1100, t + 0.23);
    bp.Q.value = 2.4;
    const nGain = this.ctx.createGain();
    nGain.gain.setValueAtTime(0.001, t + 0.025);
    nGain.gain.linearRampToValueAtTime(0.20, t + 0.036);
    nGain.gain.exponentialRampToValueAtTime(0.001, t + 0.24);
    shrap.connect(bp);
    bp.connect(nGain);
    nGain.connect(out);
    shrap.start(t + 0.025, 0.4, 0.25);
  }

  /**
   * 8. Homing missile lock-on: crisp dual radar beep
   */
  playHomingLock(x = 360) {
    if (this.muted) return;
    const nowMs = performance.now();
    if (nowMs - this.lastHomingLockMs < 60) return;
    this.lastHomingLockMs = nowMs;

    if (!this._ensureContext() || this.ctx.state !== 'running') return;

    const t = this.ctx.currentTime;
    const out = this._makeOut(x);

    const playBlip = (startOffset, freq, dur, amp) => {
      const osc = this.ctx.createOscillator();
      const g = this.ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(freq, t + startOffset);
      g.gain.setValueAtTime(0.001, t + startOffset);
      g.gain.linearRampToValueAtTime(amp, t + startOffset + 0.004);
      g.gain.exponentialRampToValueAtTime(0.001, t + startOffset + dur);
      osc.connect(g);
      g.connect(out);
      osc.start(t + startOffset);
      osc.stop(t + startOffset + dur + 0.01);

      const ov = this.ctx.createOscillator();
      const og = this.ctx.createGain();
      ov.type = 'square';
      ov.frequency.setValueAtTime(freq * 2, t + startOffset);
      og.gain.setValueAtTime(0.001, t + startOffset);
      og.gain.linearRampToValueAtTime(amp * 0.22, t + startOffset + 0.003);
      og.gain.exponentialRampToValueAtTime(0.001, t + startOffset + dur * 0.7);
      ov.connect(og);
      og.connect(out);
      ov.start(t + startOffset);
      ov.stop(t + startOffset + dur);
    };

    playBlip(0, 1260, 0.048, 0.16);
    playBlip(0.062, 1680, 0.068, 0.19);
  }

  /**
   * 9. Shotgun fire: heavy wide-band boom + punchy bass + muzzle snap
   */
  playShotgun(x = 360) {
    if (this.muted) return;
    const nowMs = performance.now();
    if (nowMs - this.lastShotgunMs < 40) return;
    this.lastShotgunMs = nowMs;

    if (!this._ensureContext() || this.ctx.state !== 'running') return;

    const t = this.ctx.currentTime;
    const out = this._makeOut(x);

    // Heavy cannon punch
    const osc = this.ctx.createOscillator();
    const g = this.ctx.createGain();
    osc.type = 'triangle';
    osc.frequency.setValueAtTime(175, t);
    osc.frequency.exponentialRampToValueAtTime(42, t + 0.145);
    g.gain.setValueAtTime(0.001, t);
    g.gain.linearRampToValueAtTime(0.38, t + 0.005);
    g.gain.exponentialRampToValueAtTime(0.001, t + 0.165);
    osc.connect(g);
    g.connect(out);
    osc.start(t);
    osc.stop(t + 0.175);

    // Wide-band blast noise
    const blast = this.ctx.createBufferSource();
    blast.buffer = this.noiseBuffer;
    const lp = this.ctx.createBiquadFilter();
    lp.type = 'lowpass';
    lp.frequency.setValueAtTime(2400, t);
    lp.frequency.exponentialRampToValueAtTime(260, t + 0.195);
    lp.Q.value = 1.0;
    const bGain = this.ctx.createGain();
    bGain.gain.setValueAtTime(0.001, t);
    bGain.gain.linearRampToValueAtTime(0.34, t + 0.004);
    bGain.gain.exponentialRampToValueAtTime(0.001, t + 0.21);
    blast.connect(lp);
    lp.connect(bGain);
    bGain.connect(out);
    blast.start(t, Math.random() * 0.3, 0.22);

    // Crisp scatter snap
    const snap = this.ctx.createBufferSource();
    snap.buffer = this.noiseBuffer;
    const bp = this.ctx.createBiquadFilter();
    bp.type = 'bandpass';
    bp.frequency.setValueAtTime(1900, t);
    bp.Q.value = 1.4;
    const sGain = this.ctx.createGain();
    sGain.gain.setValueAtTime(0.001, t);
    sGain.gain.linearRampToValueAtTime(0.20, t + 0.003);
    sGain.gain.exponentialRampToValueAtTime(0.001, t + 0.055);
    snap.connect(bp);
    bp.connect(sGain);
    sGain.connect(out);
    snap.start(t, Math.random() * 0.5, 0.065);
  }

  /**
   * 10. Shield block: crystalline energy shield shatter
   */
  playShieldBlock(x = 360) {
    if (this.muted) return;
    const nowMs = performance.now();
    if (nowMs - this.lastShieldBlockMs < 40) return;
    this.lastShieldBlockMs = nowMs;

    if (!this._ensureContext() || this.ctx.state !== 'running') return;

    const t = this.ctx.currentTime;
    const out = this._makeOut(x);

    const partials = [
      { type: 'sine', f0: 1920, f1: 1560, amp: 0.14, dur: 0.23 },
      { type: 'triangle', f0: 2680, f1: 2120, amp: 0.11, dur: 0.19 },
      { type: 'sine', f0: 3480, f1: 2900, amp: 0.08, dur: 0.15 },
    ];
    for (const p of partials) {
      const osc = this.ctx.createOscillator();
      const g = this.ctx.createGain();
      osc.type = p.type;
      osc.frequency.setValueAtTime(p.f0, t);
      osc.frequency.exponentialRampToValueAtTime(p.f1, t + p.dur);
      g.gain.setValueAtTime(0.001, t);
      g.gain.linearRampToValueAtTime(p.amp, t + 0.004);
      g.gain.exponentialRampToValueAtTime(0.001, t + p.dur);
      osc.connect(g);
      g.connect(out);
      osc.start(t);
      osc.stop(t + p.dur + 0.01);
    }

    // High-frequency glass sparkle noise
    const spark = this.ctx.createBufferSource();
    spark.buffer = this.noiseBuffer;
    const hp = this.ctx.createBiquadFilter();
    hp.type = 'highpass';
    hp.frequency.setValueAtTime(2600, t);
    const sGain = this.ctx.createGain();
    sGain.gain.setValueAtTime(0.001, t);
    sGain.gain.linearRampToValueAtTime(0.16, t + 0.005);
    sGain.gain.exponentialRampToValueAtTime(0.001, t + 0.18);
    spark.connect(hp);
    hp.connect(sGain);
    sGain.connect(out);
    spark.start(t, Math.random() * 0.4, 0.2);
  }

  /**
   * 4. Tank movement: subtle continuous tread/engine hum modulated by live tank motion
   * @param {number} intensity 0..1 normalized combined tank speed/throttle
   */
  updateEngine(intensity) {
    if (this.muted || !Number.isFinite(intensity) || intensity <= 0.01) {
      this.stopEngine();
      return;
    }
    if (!this._ensureContext() || this.ctx.state !== 'running') return;

    const t = this.ctx.currentTime;
    if (!this.engineStarted) {
      this.engineOsc = this.ctx.createOscillator();
      this.engineOsc.type = 'sawtooth';
      this.engineOsc.frequency.value = 54;

      this.engineSubOsc = this.ctx.createOscillator();
      this.engineSubOsc.type = 'triangle';
      this.engineSubOsc.frequency.value = 27;

      // Subtle tread clatter LFO modulating filter cutoff
      this.engineLfo = this.ctx.createOscillator();
      this.engineLfo.type = 'sine';
      this.engineLfo.frequency.value = 14;
      this.engineLfoGain = this.ctx.createGain();
      this.engineLfoGain.gain.value = 22;

      this.engineFilter = this.ctx.createBiquadFilter();
      this.engineFilter.type = 'lowpass';
      this.engineFilter.frequency.value = 165;
      this.engineFilter.Q.value = 1.4;

      this.engineGain = this.ctx.createGain();
      this.engineGain.gain.value = 0.0001;

      this.engineLfo.connect(this.engineLfoGain);
      this.engineLfoGain.connect(this.engineFilter.frequency);

      this.engineOsc.connect(this.engineFilter);
      this.engineSubOsc.connect(this.engineFilter);
      this.engineFilter.connect(this.engineGain);
      this.engineGain.connect(this.compressor);

      this.engineOsc.start(t);
      this.engineSubOsc.start(t);
      this.engineLfo.start(t);
      this.engineStarted = true;
    }

    const clamped = Math.max(0, Math.min(1, intensity));
    const targetFreq = 48 + clamped * 28;
    const targetFilter = 125 + clamped * 120;
    const targetLfo = 10 + clamped * 13;
    const targetGain = 0.012 + clamped * 0.045; // Deliberately subtle bed underneath SFX

    this.engineOsc.frequency.setTargetAtTime(targetFreq, t, 0.05);
    this.engineSubOsc.frequency.setTargetAtTime(targetFreq * 0.5, t, 0.05);
    this.engineFilter.frequency.setTargetAtTime(targetFilter, t, 0.05);
    this.engineLfo.frequency.setTargetAtTime(targetLfo, t, 0.05);
    this.engineGain.gain.setTargetAtTime(targetGain, t, 0.06);
  }

  stopEngine() {
    if (!this.engineStarted || !this.engineGain || !this.ctx) return;
    const t = this.ctx.currentTime;
    this.engineGain.gain.cancelScheduledValues(t);
    this.engineGain.gain.setTargetAtTime(0.0001, t, 0.05);
  }
}
