/**
 * AI Execution Sandbox — Browser & Node.js dual-compatible ES Module.
 *
 * Responsibilities:
 * - Compile synchronous `function ai(state)` scripts with isolated top-level `let/const` state
 * - Deep-copy `state` before every call so AI mutations cannot leak to engine or opponents
 * - Enforce 50ms decision budget with timeout counter & circuit breaker (熔断)
 * - Catch compile/runtime exceptions safely and track decision latency telemetry
 * - In Node.js, optionally use `node:vm` hard timeout so infinite loops cannot hang batch runs
 */

let nodeVm = null;
if (typeof process !== 'undefined' && process.versions && process.versions.node) {
  try {
    nodeVm = await import('node:vm');
  } catch {
    nodeVm = null;
  }
}

export const NEUTRAL_ACTION = Object.freeze({
  forward: false,
  backward: false,
  left: false,
  right: false,
  fire: false,
});

export const DEFAULT_SANDBOX_OPTIONS = Object.freeze({
  timeoutMs: 50,
  hardTimeoutMs: 250,
  maxTimeouts: 3,
  maxErrors: 10,
  useVm: true,
});

function nowMs() {
  if (typeof performance !== 'undefined' && typeof performance.now === 'function') {
    return performance.now();
  }
  return Date.now();
}

function clonePowerupParams(pu) {
  if (!pu || typeof pu !== 'object') return null;
  const copy = { ...pu };
  if (Array.isArray(pu.pool)) copy.pool = pu.pool.slice();
  if (Array.isArray(pu.shotgunSpread)) copy.shotgunSpread = pu.shotgunSpread.slice();
  return copy;
}

function cloneWeapon(w, includeProjectileMeta) {
  if (!w || typeof w !== 'object') return null;
  if (includeProjectileMeta) {
    return {
      type: w.type,
      ammo: w.ammo,
      armed: Boolean(w.armed),
      projectileId: w.projectileId ?? null,
      armAge: w.armAge ?? 0,
    };
  }
  return {
    type: w.type,
    ammo: w.ammo,
    armed: Boolean(w.armed),
  };
}

/**
 * Fast specialized deep clone for Tank Trouble `state` protocol.
 * Guarantees zero shared mutable references with engine internals.
 */
export function cloneState(state) {
  if (!state || typeof state !== 'object') return state;
  const envCopy = { ...state.env };
  envCopy.powerupsEnabled = Boolean(state.env?.powerupsEnabled);
  envCopy.powerups = clonePowerupParams(state.env?.powerups);

  return {
    frame: state.frame,
    round: state.round,
    firstTo: state.firstTo,
    arena: {
      width: state.arena.width,
      height: state.arena.height,
      cell: state.arena.cell,
      walls: state.arena.walls.map((w) => ({ x: w.x, y: w.y, w: w.w, h: w.h })),
    },
    env: envCopy,
    you: {
      id: state.you.id,
      x: state.you.x,
      y: state.you.y,
      angle: state.you.angle,
      vx: state.you.vx,
      vy: state.you.vy,
      alive: state.you.alive,
      bullets: state.you.bullets,
      weapon: cloneWeapon(state.you.weapon, true),
      shield: state.you.shield ?? 0,
    },
    tanks: state.tanks.map((t) => ({
      id: t.id,
      name: t.name,
      x: t.x,
      y: t.y,
      angle: t.angle,
      alive: t.alive,
      isYou: t.isYou,
      weapon: cloneWeapon(t.weapon, false),
      shield: t.shield ?? 0,
    })),
    bullets: state.bullets.map((b) => ({
      id: b.id,
      owner: b.owner,
      kind: b.kind ?? 'normal',
      x: b.x,
      y: b.y,
      vx: b.vx,
      vy: b.vy,
      age: b.age ?? 0,
      life: b.life ?? 0,
      r: b.r ?? 3,
      targetId: b.targetId ?? null,
    })),
    pickups: Array.isArray(state.pickups)
      ? state.pickups.map((p) => ({
          id: p.id,
          type: p.type,
          x: p.x,
          y: p.y,
          life: p.life,
        }))
      : [],
  };
}

export function normalizeAction(raw) {
  if (!raw || typeof raw !== 'object') {
    return {
      forward: false,
      backward: false,
      left: false,
      right: false,
      fire: false,
    };
  }
  return {
    forward: Boolean(raw.up ?? raw.forward),
    backward: Boolean(raw.down ?? raw.backward),
    left: Boolean(raw.left),
    right: Boolean(raw.right),
    fire: Boolean(raw.fire),
  };
}

function sanitizeSource(code) {
  // Allow scripts that write `export [default] function ai(state)` or `export const ai = ...`
  return String(code ?? '').replace(
    /^\s*export\s+(default\s+)?(?=(?:async\s+)?function\s+ai\b|(?:const|let|var)\s+ai\b)/m,
    ''
  );
}

export class AISandbox {
  /**
   * @param {object} config
   * @param {string} config.name
   * @param {string} [config.source]        JS source defining `function ai(state)`
   * @param {Function} [config.fn]          Optional direct JS function (e.g. human controller)
   * @param {number} [config.timeoutMs=50]
   * @param {number} [config.hardTimeoutMs=150]
   * @param {number} [config.maxTimeouts=5]
   * @param {number} [config.maxErrors=10]
   * @param {boolean} [config.useVm=true]   Use node:vm in Node.js for hard infinite-loop guard
   */
  constructor(config = {}) {
    this.name = config.name ?? 'unnamed_ai';
    this.source = config.source ?? null;
    this.directFn = typeof config.fn === 'function' ? config.fn : null;
    this.timeoutMs = config.timeoutMs ?? DEFAULT_SANDBOX_OPTIONS.timeoutMs;
    this.hardTimeoutMs = config.hardTimeoutMs ?? Math.max(this.timeoutMs * 5, DEFAULT_SANDBOX_OPTIONS.hardTimeoutMs);
    this.maxTimeouts = config.maxTimeouts ?? DEFAULT_SANDBOX_OPTIONS.maxTimeouts;
    this.maxErrors = config.maxErrors ?? DEFAULT_SANDBOX_OPTIONS.maxErrors;
    this.useVm = (config.useVm ?? DEFAULT_SANDBOX_OPTIONS.useVm) && Boolean(nodeVm);

    this._fn = null;
    this._vmCtx = null;
    this._vmInvokeScript = null;

    this._initStats();
    this.compile();
  }

  _initStats() {
    this.stats = {
      calls: 0,
      totalTimeMs: 0,
      maxTimeMs: 0,
      minTimeMs: Infinity,
      timeoutCount: 0,
      roundTimeoutCount: 0,
      consecutiveTimeouts: 0,
      errorCount: 0,
      roundErrorCount: 0,
      skippedCalls: 0,
      tripped: false,
      tripReason: null,
      lastError: null,
      compileError: null,
    };
  }

  /**
   * Reset transient per-round timeout/error breaker at the start of a new round,
   * so a momentary host jitter in one round cannot freeze all remaining rounds.
   * Compile errors remain permanently tripped; cumulative counters are preserved.
   */
  onRoundStart() {
    this.stats.roundTimeoutCount = 0;
    this.stats.roundErrorCount = 0;
    this.stats.consecutiveTimeouts = 0;
    if (this.stats.tripped && this.stats.tripReason !== 'compile_error') {
      this.stats.tripped = false;
      this.stats.tripReason = null;
    }
  }

  /** Compile (or re-compile) the AI script into a fresh closure scope */
  compile() {
    this._fn = null;
    this._vmCtx = null;
    this._vmInvokeScript = null;

    if (this.directFn) {
      this._fn = this.directFn;
      return true;
    }

    const cleaned = sanitizeSource(this.source);
    const wrapped = [
      '"use strict";',
      cleaned,
      ';if (typeof ai !== "function") { throw new Error("AI script must define function ai(state)"); }',
      'ai;',
    ].join('\n');

    try {
      if (this.useVm && nodeVm) {
        // Keep VM context's native ECMAScript intrinsics (Math, Array, Map, Set, TypedArrays, etc.)
        // intact so `instanceof` works accurately and host prototypes cannot be polluted.
        // Node.js host globals (process, require, Buffer, setTimeout, fetch) are absent by default.
        const sandboxGlobals = {
          console: {
            log: () => {},
            warn: () => {},
            error: () => {},
          },
          __state: null,
          __aiFn: null,
        };
        const ctx = nodeVm.createContext(sandboxGlobals);
        const initScript = new nodeVm.Script(
          `__aiFn = (function(){\n"use strict";\n${cleaned}\n;if (typeof ai !== "function") { throw new Error("AI script must define function ai(state)"); }\nreturn ai;\n})();`,
          { filename: `${this.name}.js` }
        );
        initScript.runInContext(ctx, { timeout: Math.max(this.hardTimeoutMs, 200) });
        this._vmCtx = ctx;
        this._vmInvokeScript = new nodeVm.Script('__aiFn(__state)', {
          filename: `${this.name}:invoke.js`,
        });
      } else {
        // Browser or direct V8 Function compilation with isolated closure
        const factory = new Function(
          `"use strict";\n${cleaned}\n;if (typeof ai !== "function") { throw new Error("AI script must define function ai(state)"); }\nreturn ai;`
        );
        this._fn = factory();
      }
      return true;
    } catch (err) {
      const msg = err && err.message ? err.message : String(err);
      this.stats.compileError = msg;
      this.stats.lastError = msg;
      this.stats.errorCount += 1;
      this.stats.tripped = true;
      this.stats.tripReason = 'compile_error';
      return false;
    }
  }

  /** Reset memory closure and all stats for a brand-new match */
  reset() {
    this._initStats();
    return this.compile();
  }

  /**
   * Execute AI decision with deep-copy isolation, timing, timeout & error circuit breaker.
   * @param {object} rawState
   * @returns {{
   *   action: {forward:boolean, backward:boolean, left:boolean, right:boolean, fire:boolean},
   *   elapsedMs: number,
   *   timedOut: boolean,
   *   errored: boolean,
   *   error: string|null,
   *   tripped: boolean,
   *   skipped: boolean
   * }}
   */
  decide(rawState) {
    if (this.stats.tripped) {
      this.stats.skippedCalls += 1;
      return {
        action: normalizeAction(null),
        elapsedMs: 0,
        timedOut: false,
        errored: false,
        error: null,
        tripped: true,
        skipped: true,
      };
    }

    const isolatedState = cloneState(rawState);
    const t0 = nowMs();
    let result = null;
    let errored = false;
    let timedOut = false;
    let errorMsg = null;

    let action = normalizeAction(null);
    try {
      if (this._vmCtx && this._vmInvokeScript) {
        this._vmCtx.__state = isolatedState;
        result = this._vmInvokeScript.runInContext(this._vmCtx, {
          timeout: this.hardTimeoutMs,
        });
        this._vmCtx.__state = null;
      } else if (this._fn) {
        result = this._fn(isolatedState);
      } else {
        throw new Error('AI not compiled');
      }

      // Validate return value: reject Promise/thenable, null, undefined, primitives, arrays, functions
      if (
        result !== null &&
        (typeof result === 'object' || typeof result === 'function') &&
        typeof result.then === 'function'
      ) {
        try {
          result.then(() => {}, () => {});
        } catch {
          // ignore
        }
        errored = true;
        errorMsg = 'Invalid return value: Promise/thenable is not allowed (ai must be synchronous)';
      } else if (
        result === null ||
        result === undefined ||
        typeof result !== 'object' ||
        Array.isArray(result)
      ) {
        const gotType = result === null ? 'null' : Array.isArray(result) ? 'Array' : typeof result;
        errored = true;
        errorMsg = `Invalid return value: expected action object, got ${gotType}`;
      } else {
        action = normalizeAction(result);
      }
    } catch (err) {
      const isVmTimeout =
        err &&
        (err.code === 'ERR_SCRIPT_EXECUTION_TIMEOUT' ||
          /Script execution timed out/i.test(String(err.message || '')));
      if (isVmTimeout) {
        timedOut = true;
        errorMsg = `Hard timeout (>${this.hardTimeoutMs}ms)`;
      } else {
        errored = true;
        errorMsg = err && err.message ? err.message : String(err);
      }
      if (this._vmCtx) this._vmCtx.__state = null;
    }

    const elapsedMs = nowMs() - t0;
    this.stats.calls += 1;
    this.stats.totalTimeMs += elapsedMs;
    if (elapsedMs > this.stats.maxTimeMs) this.stats.maxTimeMs = elapsedMs;
    if (elapsedMs < this.stats.minTimeMs) this.stats.minTimeMs = elapsedMs;

    if (!errored && elapsedMs > this.timeoutMs) {
      timedOut = true;
    }

    if (timedOut) {
      this.stats.timeoutCount += 1;
      this.stats.roundTimeoutCount += 1;
      this.stats.consecutiveTimeouts += 1;
      this.stats.lastError =
        errorMsg || `Decision timeout (${elapsedMs.toFixed(2)}ms > ${this.timeoutMs}ms)`;
      const isHardVmTimeout = Boolean(errorMsg && errorMsg.startsWith('Hard timeout'));
      const dropAction = isHardVmTimeout || this.stats.consecutiveTimeouts >= 3;
      if (isHardVmTimeout && this.stats.roundTimeoutCount >= this.maxTimeouts) {
        this.stats.tripped = true;
        this.stats.tripReason = 'timeout_circuit_breaker';
      }
      return {
        action: dropAction ? normalizeAction(null) : action,
        elapsedMs,
        timedOut: true,
        errored: false,
        error: this.stats.lastError,
        tripped: this.stats.tripped,
        skipped: false,
      };
    }

    if (errored) {
      this.stats.errorCount += 1;
      this.stats.roundErrorCount += 1;
      this.stats.lastError = errorMsg;
      if (this.stats.roundErrorCount >= this.maxErrors) {
        this.stats.tripped = true;
        this.stats.tripReason = 'error_circuit_breaker';
      }
      return {
        action: normalizeAction(null),
        elapsedMs,
        timedOut: false,
        errored: true,
        error: errorMsg,
        tripped: this.stats.tripped,
        skipped: false,
      };
    }

    this.stats.consecutiveTimeouts = 0;
    return {
      action,
      elapsedMs,
      timedOut: false,
      errored: false,
      error: null,
      tripped: false,
      skipped: false,
    };
  }

  getStats() {
    const { calls, totalTimeMs, minTimeMs } = this.stats;
    return {
      ...this.stats,
      minTimeMs: calls > 0 ? minTimeMs : 0,
      avgTimeMs: calls > 0 ? totalTimeMs / calls : 0,
    };
  }
}

export function createSandbox(config) {
  return new AISandbox(config);
}
