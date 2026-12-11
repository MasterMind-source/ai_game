/**
 * Deterministic PRNG (Mulberry32) with seed hashing and utility helpers.
 * Pure ES Module — identical output in Browser and Node.js.
 */

export function hashSeed(input) {
  if (typeof input === 'number' && Number.isFinite(input)) {
    return (input >>> 0) || 0x9e3779b9;
  }
  if (typeof input === 'string') {
    const trimmed = input.trim();
    if (/^\d+$/.test(trimmed)) {
      const n = Number(trimmed);
      if (Number.isSafeInteger(n) && n >= 0 && n <= 0xffffffff) {
        return (n >>> 0) || 0x9e3779b9;
      }
    }
  }
  const str = String(input ?? 'tank-trouble');
  let h = 2166136261 >>> 0;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0) || 0x9e3779b9;
}

export class PRNG {
  constructor(seed = 1) {
    this.initialSeed = hashSeed(seed);
    this._state = this.initialSeed;
  }

  /** Returns float in [0, 1) */
  next() {
    let t = (this._state += 0x6d2b79f5);
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }

  /** Returns integer in [min, max] inclusive */
  int(min, max) {
    return min + Math.floor(this.next() * (max - min + 1));
  }

  /** Returns float in [min, max) */
  float(min, max) {
    return min + this.next() * (max - min);
  }

  /** Picks one random element from non-empty array */
  pick(arr) {
    return arr[Math.floor(this.next() * arr.length)];
  }

  /** In-place Fisher-Yates shuffle */
  shuffle(arr) {
    for (let i = arr.length - 1; i > 0; i--) {
      const j = Math.floor(this.next() * (i + 1));
      const tmp = arr[i];
      arr[i] = arr[j];
      arr[j] = tmp;
    }
    return arr;
  }

  /** Derive a deterministic child PRNG from salt */
  fork(salt) {
    const mixed = hashSeed(`${this.initialSeed}:${salt}:${this._state}`);
    return new PRNG(mixed);
  }
}

export function createPRNG(seed) {
  return new PRNG(seed);
}
