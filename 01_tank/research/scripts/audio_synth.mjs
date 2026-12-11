/**
 * Offline 48kHz Stereo WAV Synthesizer for Tank Trouble AI Arena recordings.
 * Mirrors the exact 10 procedural SFX in web/sfx.js (fire, bounce, explosion, tank movement hum,
 * plus 6 powerup SFX: pickup_collect, laser_fire, frag_explode, homing_lock, shotgun_fire, shield_block)
 * so recorded MP4 videos get crisp, frame-synced arcade audio without requiring pulseaudio.
 */

import fs from 'node:fs/promises';

const SAMPLE_RATE = 48000;

function makeRng(seed = 1337) {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 0xffffffff;
  };
}

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

function panGains(x, arenaWidth = 720) {
  const norm = clamp((Number.isFinite(x) ? x / arenaWidth : 0.5) * 2 - 1, -1, 1) * 0.65;
  const angle = (norm + 1) * (Math.PI / 4);
  return [Math.cos(angle), Math.sin(angle)];
}

function addFire(left, right, startSample, x, rng, arenaWidth) {
  const [gL, gR] = panGains(x, arenaWidth);
  const jitter = 0.94 + rng() * 0.12;
  const durSamples = Math.floor(0.105 * SAMPLE_RATE);
  let phase = 0;
  let lp = 0;
  let hp = 0;
  let prevNoise = 0;

  for (let i = 0; i < durSamples; i++) {
    const idx = startSample + i;
    if (idx < 0 || idx >= left.length) continue;
    const t = i / SAMPLE_RATE;

    // Pitch-swept triangle body (245Hz -> 64Hz)
    const freq = (245 * jitter) * Math.pow(64 / 245, clamp(t / 0.085, 0, 1));
    phase += (freq / SAMPLE_RATE) * 2 * Math.PI;
    const tri = (2 / Math.PI) * Math.asin(Math.sin(phase));
    const envBody = t < 0.004 ? t / 0.004 : Math.exp(-(t - 0.004) * 42);

    // Bandpassed muzzle snap noise
    const n = rng() * 2 - 1;
    hp = 0.72 * (hp + n - prevNoise);
    prevNoise = n;
    lp += 0.28 * (hp - lp);
    const envNoise = t < 0.003 ? t / 0.003 : Math.exp(-(t - 0.003) * 95);

    const sample = tri * envBody * 0.28 + lp * envNoise * 0.22;
    left[idx] += sample * gL;
    right[idx] += sample * gR;
  }
}

function addBounce(left, right, startSample, x, bounces, rng, arenaWidth) {
  const [gL, gR] = panGains(x, arenaWidth);
  const step = Math.min(bounces || 1, 8);
  const baseFreq = (560 + step * 48) * (0.96 + rng() * 0.08);
  const durSamples = Math.floor(0.075 * SAMPLE_RATE);
  let p1 = 0;
  let p2 = 0;

  for (let i = 0; i < durSamples; i++) {
    const idx = startSample + i;
    if (idx < 0 || idx >= left.length) continue;
    const t = i / SAMPLE_RATE;

    const f1 = t < 0.022
      ? baseFreq * Math.pow(1.42, t / 0.022)
      : baseFreq * 1.42 * Math.pow(0.88 / 1.42, clamp((t - 0.022) / 0.043, 0, 1));
    p1 += (f1 / SAMPLE_RATE) * 2 * Math.PI;
    p2 += ((baseFreq * 2.15) / SAMPLE_RATE) * 2 * Math.PI;

    const env1 = t < 0.003 ? t / 0.003 : Math.exp(-(t - 0.003) * 58);
    const env2 = t < 0.002 ? t / 0.002 : Math.exp(-(t - 0.002) * 120);
    const tri2 = (2 / Math.PI) * Math.asin(Math.sin(p2));

    const sample = Math.sin(p1) * env1 * 0.14 + tri2 * env2 * 0.05;
    left[idx] += sample * gL;
    right[idx] += sample * gR;
  }
}

function addExplosion(left, right, startSample, x, isSuicide, rng, arenaWidth) {
  const [gL, gR] = panGains(x, arenaWidth);
  const durSamples = Math.floor(0.48 * SAMPLE_RATE);
  let subPhase = 0;
  let lpBlast = 0;
  let lpDebris = 0;
  let hpDebris = 0;
  let prevN = 0;
  const fStart = isSuicide ? 115 : 140;

  for (let i = 0; i < durSamples; i++) {
    const idx = startSample + i;
    if (idx < 0 || idx >= left.length) continue;
    const t = i / SAMPLE_RATE;

    // Sub-bass boom
    const fSub = fStart * Math.pow(30 / fStart, clamp(t / 0.28, 0, 1));
    subPhase += (fSub / SAMPLE_RATE) * 2 * Math.PI;
    const envSub = t < 0.008 ? t / 0.008 : Math.exp(-(t - 0.008) * 11.5);

    // Swept low-pass noise roar
    const n = rng() * 2 - 1;
    const cutoff = 1650 * Math.pow(130 / 1650, clamp(t / 0.42, 0, 1));
    const alpha = clamp((2 * Math.PI * cutoff) / (2 * Math.PI * cutoff + SAMPLE_RATE), 0.005, 0.5);
    lpBlast += alpha * (n - lpBlast);
    const envBlast = t < 0.01 ? t / 0.01 : Math.exp(-(t - 0.01) * 8.5);

    // Debris crackle
    const n2 = rng() * 2 - 1;
    hpDebris = 0.8 * (hpDebris + n2 - prevN);
    prevN = n2;
    lpDebris += 0.32 * (hpDebris - lpDebris);
    const td = Math.max(0, t - 0.015);
    const envDebris = t < 0.015 ? 0 : (td < 0.015 ? td / 0.015 : Math.exp(-(td - 0.015) * 18));

    const sample =
      Math.sin(subPhase) * envSub * 0.46 +
      lpBlast * envBlast * 0.44 +
      lpDebris * envDebris * 0.18;

    left[idx] += sample * gL;
    right[idx] += sample * gR;
  }
}

function addPickup(left, right, startSample, x, arenaWidth) {
  const [gL, gR] = panGains(x, arenaWidth);
  const durSamples = Math.floor(0.195 * SAMPLE_RATE);
  let p1 = 0;
  let p2 = 0;
  let ps = 0;

  for (let i = 0; i < durSamples; i++) {
    const idx = startSample + i;
    if (idx < 0 || idx >= left.length) continue;
    const t = i / SAMPLE_RATE;
    let sample = 0;

    // Note 1: 587Hz -> 622Hz
    if (t < 0.08) {
      const f1 = 587 * Math.pow(622 / 587, clamp(t / 0.065, 0, 1));
      p1 += (f1 / SAMPLE_RATE) * 2 * Math.PI;
      const tri1 = (2 / Math.PI) * Math.asin(Math.sin(p1));
      const e1 = t < 0.006 ? t / 0.006 : Math.exp(-(t - 0.006) * 58);
      sample += tri1 * e1 * 0.20;
    }

    // Note 2: 880Hz -> 1175Hz + 1760Hz sparkle
    if (t >= 0.062) {
      const t2 = t - 0.062;
      const f2 = 880 * Math.pow(1175 / 880, clamp(t2 / 0.103, 0, 1));
      p2 += (f2 / SAMPLE_RATE) * 2 * Math.PI;
      ps += (1760 / SAMPLE_RATE) * 2 * Math.PI;
      const tri2 = (2 / Math.PI) * Math.asin(Math.sin(p2));
      const e2 = t2 < 0.008 ? t2 / 0.008 : Math.exp(-(t2 - 0.008) * 32);
      const es = t2 < 0.01 ? t2 / 0.01 : Math.exp(-(t2 - 0.01) * 38);
      sample += tri2 * e2 * 0.24 + Math.sin(ps) * es * 0.09;
    }

    left[idx] += sample * gL;
    right[idx] += sample * gR;
  }
}

function addLaser(left, right, startSample, x, rng, arenaWidth) {
  const [gL, gR] = panGains(x, arenaWidth);
  const durSamples = Math.floor(0.245 * SAMPLE_RATE);
  let sawPhase = 0;
  let hiPhase = 0;
  let lpSaw = 0;
  let hpArc = 0;
  let lpArc = 0;
  let prevN = 0;

  for (let i = 0; i < durSamples; i++) {
    const idx = startSample + i;
    if (idx < 0 || idx >= left.length) continue;
    const t = i / SAMPLE_RATE;

    // Swept sawtooth beam 2350Hz -> 340Hz
    const fSaw = 2350 * Math.pow(340 / 2350, clamp(t / 0.22, 0, 1));
    sawPhase = (sawPhase + fSaw / SAMPLE_RATE) % 1;
    const rawSaw = sawPhase * 2 - 1;
    const cutoff = 2600 * Math.pow(600 / 2600, clamp(t / 0.22, 0, 1));
    const alpha = clamp((2 * Math.PI * cutoff) / (2 * Math.PI * cutoff + SAMPLE_RATE), 0.02, 0.65);
    lpSaw += alpha * (rawSaw - lpSaw);
    const eSaw = t < 0.005 ? t / 0.005 : Math.exp(-(t - 0.005) * 18);

    // High sine whistle 3400Hz -> 820Hz
    let hiSample = 0;
    if (t < 0.175) {
      const fHi = 3400 * Math.pow(820 / 3400, clamp(t / 0.155, 0, 1));
      hiPhase += (fHi / SAMPLE_RATE) * 2 * Math.PI;
      const eHi = t < 0.004 ? t / 0.004 : Math.exp(-(t - 0.004) * 28);
      hiSample = Math.sin(hiPhase) * eHi * 0.14;
    }

    // Brief electric arc crack
    let arcSample = 0;
    if (t < 0.07) {
      const n = rng() * 2 - 1;
      hpArc = 0.82 * (hpArc + n - prevN);
      prevN = n;
      lpArc += 0.35 * (hpArc - lpArc);
      const eArc = t < 0.003 ? t / 0.003 : Math.exp(-(t - 0.003) * 68);
      arcSample = lpArc * eArc * 0.18;
    }

    const sample = lpSaw * eSaw * 0.26 + hiSample + arcSample;
    left[idx] += sample * gL;
    right[idx] += sample * gR;
  }
}

function addFragExplode(left, right, startSample, x, rng, arenaWidth) {
  const [gL, gR] = panGains(x, arenaWidth);
  const durSamples = Math.floor(0.36 * SAMPLE_RATE);
  let subPhase = 0;
  let lpBlast = 0;
  let hpShrap = 0;
  let lpShrap = 0;
  let prevN = 0;

  for (let i = 0; i < durSamples; i++) {
    const idx = startSample + i;
    if (idx < 0 || idx >= left.length) continue;
    const t = i / SAMPLE_RATE;

    // Sub punch 165Hz -> 36Hz
    const fSub = 165 * Math.pow(36 / 165, clamp(t / 0.24, 0, 1));
    subPhase += (fSub / SAMPLE_RATE) * 2 * Math.PI;
    const eSub = t < 0.006 ? t / 0.006 : Math.exp(-(t - 0.006) * 14.5);

    // Swept low-pass roar
    const n1 = rng() * 2 - 1;
    const cutoff = 1800 * Math.pow(180 / 1800, clamp(t / 0.32, 0, 1));
    const alpha = clamp((2 * Math.PI * cutoff) / (2 * Math.PI * cutoff + SAMPLE_RATE), 0.008, 0.5);
    lpBlast += alpha * (n1 - lpBlast);
    const eBlast = t < 0.008 ? t / 0.008 : Math.exp(-(t - 0.008) * 11.5);

    // Delayed shrapnel metallic scatter
    let shrapSample = 0;
    if (t >= 0.025 && t < 0.27) {
      const ts = t - 0.025;
      const n2 = rng() * 2 - 1;
      hpShrap = 0.84 * (hpShrap + n2 - prevN);
      prevN = n2;
      lpShrap += 0.34 * (hpShrap - lpShrap);
      const eShrap = ts < 0.011 ? ts / 0.011 : Math.exp(-(ts - 0.011) * 19);
      shrapSample = lpShrap * eShrap * 0.24;
    }

    const sample = Math.sin(subPhase) * eSub * 0.38 + lpBlast * eBlast * 0.40 + shrapSample;
    left[idx] += sample * gL;
    right[idx] += sample * gR;
  }
}

function addHomingLock(left, right, startSample, x, arenaWidth) {
  const [gL, gR] = panGains(x, arenaWidth);
  const durSamples = Math.floor(0.14 * SAMPLE_RATE);
  let p1 = 0;
  let p2 = 0;

  for (let i = 0; i < durSamples; i++) {
    const idx = startSample + i;
    if (idx < 0 || idx >= left.length) continue;
    const t = i / SAMPLE_RATE;
    let sample = 0;

    if (t < 0.055) {
      p1 += (1260 / SAMPLE_RATE) * 2 * Math.PI;
      const e = t < 0.004 ? t / 0.004 : Math.exp(-(t - 0.004) * 72);
      const sq = Math.sin(p1 * 2) >= 0 ? 1 : -1;
      sample += (Math.sin(p1) * 0.16 + sq * 0.032) * e;
    }
    if (t >= 0.062) {
      const t2 = t - 0.062;
      p2 += (1680 / SAMPLE_RATE) * 2 * Math.PI;
      const e = t2 < 0.004 ? t2 / 0.004 : Math.exp(-(t2 - 0.004) * 56);
      const sq = Math.sin(p2 * 2) >= 0 ? 1 : -1;
      sample += (Math.sin(p2) * 0.19 + sq * 0.038) * e;
    }

    left[idx] += sample * gL;
    right[idx] += sample * gR;
  }
}

function addShotgun(left, right, startSample, x, rng, arenaWidth) {
  const [gL, gR] = panGains(x, arenaWidth);
  const durSamples = Math.floor(0.22 * SAMPLE_RATE);
  let phase = 0;
  let lpBlast = 0;
  let hpSnap = 0;
  let lpSnap = 0;
  let prevN = 0;

  for (let i = 0; i < durSamples; i++) {
    const idx = startSample + i;
    if (idx < 0 || idx >= left.length) continue;
    const t = i / SAMPLE_RATE;

    // Heavy bass thump 175Hz -> 42Hz
    const freq = 175 * Math.pow(42 / 175, clamp(t / 0.145, 0, 1));
    phase += (freq / SAMPLE_RATE) * 2 * Math.PI;
    const tri = (2 / Math.PI) * Math.asin(Math.sin(phase));
    const eBass = t < 0.005 ? t / 0.005 : Math.exp(-(t - 0.005) * 24);

    // Wide-band blast noise
    const n1 = rng() * 2 - 1;
    const cutoff = 2400 * Math.pow(260 / 2400, clamp(t / 0.195, 0, 1));
    const alpha = clamp((2 * Math.PI * cutoff) / (2 * Math.PI * cutoff + SAMPLE_RATE), 0.01, 0.55);
    lpBlast += alpha * (n1 - lpBlast);
    const eBlast = t < 0.004 ? t / 0.004 : Math.exp(-(t - 0.004) * 19);

    // Crisp muzzle scatter snap
    let snapSample = 0;
    if (t < 0.065) {
      const n2 = rng() * 2 - 1;
      hpSnap = 0.76 * (hpSnap + n2 - prevN);
      prevN = n2;
      lpSnap += 0.30 * (hpSnap - lpSnap);
      const eSnap = t < 0.003 ? t / 0.003 : Math.exp(-(t - 0.003) * 76);
      snapSample = lpSnap * eSnap * 0.24;
    }

    const sample = tri * eBass * 0.38 + lpBlast * eBlast * 0.38 + snapSample;
    left[idx] += sample * gL;
    right[idx] += sample * gR;
  }
}

function addShieldBlock(left, right, startSample, x, rng, arenaWidth) {
  const [gL, gR] = panGains(x, arenaWidth);
  const durSamples = Math.floor(0.24 * SAMPLE_RATE);
  let p1 = 0;
  let p2 = 0;
  let p3 = 0;
  let hpSpark = 0;
  let prevN = 0;

  for (let i = 0; i < durSamples; i++) {
    const idx = startSample + i;
    if (idx < 0 || idx >= left.length) continue;
    const t = i / SAMPLE_RATE;

    const f1 = 1920 * Math.pow(1560 / 1920, clamp(t / 0.23, 0, 1));
    const f2 = 2680 * Math.pow(2120 / 2680, clamp(t / 0.19, 0, 1));
    const f3 = 3480 * Math.pow(2900 / 3480, clamp(t / 0.15, 0, 1));
    p1 += (f1 / SAMPLE_RATE) * 2 * Math.PI;
    p2 += (f2 / SAMPLE_RATE) * 2 * Math.PI;
    p3 += (f3 / SAMPLE_RATE) * 2 * Math.PI;

    const e1 = t < 0.004 ? t / 0.004 : Math.exp(-(t - 0.004) * 18);
    const e2 = t < 0.004 ? t / 0.004 : Math.exp(-(t - 0.004) * 22);
    const e3 = t < 0.004 ? t / 0.004 : Math.exp(-(t - 0.004) * 28);
    const tri2 = (2 / Math.PI) * Math.asin(Math.sin(p2));

    // Highpass glass sparkle
    const n = rng() * 2 - 1;
    hpSpark = 0.86 * (hpSpark + n - prevN);
    prevN = n;
    const eSpark = t < 0.005 ? t / 0.005 : Math.exp(-(t - 0.005) * 24);

    const sample =
      Math.sin(p1) * e1 * 0.14 +
      tri2 * e2 * 0.11 +
      Math.sin(p3) * e3 * 0.08 +
      hpSpark * eSpark * 0.14;
    left[idx] += sample * gL;
    right[idx] += sample * gR;
  }
}

function addEngineBed(left, right, moveSamples, totalSamples) {
  if (!moveSamples || moveSamples.length === 0) return;

  // Sort samples by time
  const sorted = moveSamples.slice().sort((a, b) => a.t - b.t);
  let segIdx = 0;
  let phase = 0;
  let subPhase = 0;
  let lfoPhase = 0;
  let lp = 0;
  let smoothIntensity = 0;

  for (let i = 0; i < totalSamples; i++) {
    const t = i / SAMPLE_RATE;
    while (segIdx + 1 < sorted.length && sorted[segIdx + 1].t <= t) {
      segIdx += 1;
    }
    const cur = sorted[segIdx];
    const dtFromSample = Math.abs(t - cur.t);
    const targetIntensity = dtFromSample <= 0.16 ? clamp(cur.v || 0, 0, 1) : 0;
    smoothIntensity += (targetIntensity - smoothIntensity) * 0.0009;

    if (smoothIntensity < 0.003) continue;

    const freq = 48 + smoothIntensity * 28;
    const lfoFreq = 10 + smoothIntensity * 13;
    phase = (phase + freq / SAMPLE_RATE) % 1;
    subPhase = (subPhase + (freq * 0.5) / SAMPLE_RATE) % 1;
    lfoPhase += (lfoFreq / SAMPLE_RATE) * 2 * Math.PI;

    const saw = phase * 2 - 1;
    const tri = Math.abs(subPhase * 4 - 2) - 1;
    const raw = saw * 0.65 + tri * 0.35;

    const cutoff = clamp(125 + smoothIntensity * 120 + Math.sin(lfoPhase) * 22, 60, 400);
    const alpha = (2 * Math.PI * cutoff) / (2 * Math.PI * cutoff + SAMPLE_RATE);
    lp += alpha * (raw - lp);

    const gain = (0.012 + smoothIntensity * 0.042);
    const s = lp * gain;
    left[i] += s;
    right[i] += s;
  }
}

/**
 * Render an audio event log into a 16-bit 48kHz stereo WAV file.
 * @param {object} opts
 * @param {Array<{type:string, t:number, x?:number, bounces?:number, isSuicide?:boolean}>} opts.events
 * @param {Array<{t:number, v:number}>} opts.moveSamples
 * @param {number} opts.durationSec
 * @param {string} opts.outPath
 * @param {number} [opts.masterVolume=0.78]
 * @param {number} [opts.arenaWidth=720]
 */
export async function renderMatchAudioWav({
  events = [],
  moveSamples = [],
  durationSec,
  outPath,
  masterVolume = 0.78,
  arenaWidth = 720,
}) {
  const totalSamples = Math.max(SAMPLE_RATE, Math.ceil(durationSec * SAMPLE_RATE));
  const left = new Float32Array(totalSamples);
  const right = new Float32Array(totalSamples);
  const rng = makeRng(20261129);

  // Render continuous tank movement bed first
  addEngineBed(left, right, moveSamples, totalSamples);

  // Rate-limit overlapping events identically to web/sfx.js
  let lastFireT = -1;
  let lastBounceT = -1;
  let bounceWinStart = -1;
  let bounceWinCount = 0;
  let lastExplodeT = -1;
  let lastPickupT = -1;
  let lastLaserT = -1;
  let lastFragT = -1;
  let lastHomingLockT = -1;
  let lastShotgunT = -1;
  let lastShieldBlockT = -1;

  const sortedEvents = events.slice().sort((a, b) => a.t - b.t);
  for (const ev of sortedEvents) {
    if (!Number.isFinite(ev.t) || ev.t < 0 || ev.t > durationSec) continue;
    const startSample = Math.floor(ev.t * SAMPLE_RATE);

    if (ev.type === 'fire') {
      if (ev.t - lastFireT < 0.024) continue;
      lastFireT = ev.t;
      addFire(left, right, startSample, ev.x, rng, arenaWidth);
    } else if (ev.type === 'bounce') {
      if (ev.t - bounceWinStart > 0.25) {
        bounceWinStart = ev.t;
        bounceWinCount = 0;
      }
      if (ev.t - lastBounceT < 0.026 || bounceWinCount >= 6) continue;
      lastBounceT = ev.t;
      bounceWinCount += 1;
      addBounce(left, right, startSample, ev.x, ev.bounces, rng, arenaWidth);
    } else if (ev.type === 'kill' || ev.type === 'suicide') {
      if (ev.t - lastExplodeT < 0.035) continue;
      lastExplodeT = ev.t;
      addExplosion(left, right, startSample, ev.x, ev.type === 'suicide' || ev.isSuicide, rng, arenaWidth);
    } else if (ev.type === 'pickup_collect') {
      if (ev.t - lastPickupT < 0.035) continue;
      lastPickupT = ev.t;
      addPickup(left, right, startSample, ev.x, arenaWidth);
    } else if (ev.type === 'laser_fire' || ev.type === 'laser_beam') {
      if (ev.t - lastLaserT < 0.045) continue;
      lastLaserT = ev.t;
      addLaser(left, right, startSample, ev.x, rng, arenaWidth);
    } else if (ev.type === 'frag_explode') {
      if (ev.t - lastFragT < 0.040) continue;
      lastFragT = ev.t;
      addFragExplode(left, right, startSample, ev.x, rng, arenaWidth);
    } else if (ev.type === 'homing_lock') {
      if (ev.t - lastHomingLockT < 0.060) continue;
      lastHomingLockT = ev.t;
      addHomingLock(left, right, startSample, ev.x, arenaWidth);
    } else if (ev.type === 'shotgun_fire') {
      if (ev.t - lastShotgunT < 0.040) continue;
      lastShotgunT = ev.t;
      addShotgun(left, right, startSample, ev.x, rng, arenaWidth);
    } else if (ev.type === 'shield_block') {
      if (ev.t - lastShieldBlockT < 0.040) continue;
      lastShieldBlockT = ev.t;
      addShieldBlock(left, right, startSample, ev.x, rng, arenaWidth);
    }
  }

  // Soft tanh limiter + 16-bit PCM WAV encoding
  const dataByteLen = totalSamples * 4; // 2 channels * 2 bytes
  const buf = Buffer.alloc(44 + dataByteLen);
  buf.write('RIFF', 0);
  buf.writeUInt32LE(36 + dataByteLen, 4);
  buf.write('WAVE', 8);
  buf.write('fmt ', 12);
  buf.writeUInt32LE(16, 16);        // PCM chunk size
  buf.writeUInt16LE(1, 20);         // PCM format
  buf.writeUInt16LE(2, 22);         // Stereo
  buf.writeUInt32LE(SAMPLE_RATE, 24);
  buf.writeUInt32LE(SAMPLE_RATE * 4, 28);
  buf.writeUInt16LE(4, 32);
  buf.writeUInt16LE(16, 34);
  buf.write('data', 36);
  buf.writeUInt32LE(dataByteLen, 40);

  let offset = 44;
  for (let i = 0; i < totalSamples; i++) {
    const l = Math.tanh(left[i] * masterVolume * 1.15);
    const r = Math.tanh(right[i] * masterVolume * 1.15);
    buf.writeInt16LE(Math.round(clamp(l, -1, 1) * 32767), offset);
    buf.writeInt16LE(Math.round(clamp(r, -1, 1) * 32767), offset + 2);
    offset += 4;
  }

  await fs.writeFile(outPath, buf);
  return {
    outPath,
    sampleRate: SAMPLE_RATE,
    durationSec: totalSamples / SAMPLE_RATE,
    eventCount: sortedEvents.length,
    moveSampleCount: moveSamples.length,
  };
}
