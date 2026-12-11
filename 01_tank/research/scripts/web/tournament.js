/**
 * Tank Trouble AI Arena — Multi-Format Tournament & Series Engine
 * Pure ES Module (zero DOM dependency — runs identically in Browser & Node.js)
 *
 * Implements F1–F6 tournament formats, clockwise seat rotation, deterministic seed chain,
 * dual scoring (F1 rank points / round + chicken-dinner bonus), 5-level tie-breaker,
 * 3 orthogonal modifiers, multi-stage auto-advancement, BO2 sudden death, KOTH streak tracking,
 * F4 cross-gen faction scoring, and F5 halftime Classic V1 <-> PowerUp V2 switching.
 */

export const TOURNAMENT_STORAGE_KEY = 'tank_trouble_tournament_v1';

export const POWERUP_POOL_PRESETS = Object.freeze({
  standard: {
    id: 'standard',
    label: '标准四武器 (L/F/H/SG)',
    pool: ['laser', 'frag', 'homing', 'shotgun'],
  },
  with_shield: {
    id: 'with_shield',
    label: '全五件含护盾 (+Shield)',
    pool: ['laser', 'frag', 'homing', 'shotgun', 'shield'],
  },
  laser_only: {
    id: 'laser_only',
    label: '纯激光狙击专场',
    pool: ['laser'],
  },
  frag_only: {
    id: 'frag_only',
    label: '纯破片爆破专场',
    pool: ['frag'],
  },
  homing_only: {
    id: 'homing_only',
    label: '纯追踪弹大逃杀',
    pool: ['homing'],
  },
  shotgun_only: {
    id: 'shotgun_only',
    label: '纯散弹巷战',
    pool: ['shotgun'],
  },
});

export const MAP_MODES = Object.freeze({
  wide: { id: 'wide', label: '标准宽图 (80px)', sequence: ['80'] },
  narrow: { id: 'narrow', label: '极窄地狱图 (40px)', sequence: ['40'] },
  alternate: { id: 'alternate', label: '宽窄交替 (80↔40)', sequence: ['80', '40'] },
  random_pool: { id: 'random_pool', label: '全尺寸随机池 (48/60/80/120)', sequence: ['48', '60', '80', '120'] },
});

export const END_MODES = Object.freeze({
  first_to: { id: 'first_to', label: '抢分制 (先到 X 分)' },
  fixed_rounds: { id: 'fixed_rounds', label: '定局制 (共 X 局 · 平局加赛)' },
});

export const ROUND_SCORING_MODES = Object.freeze({
  survival: { id: 'survival', label: '策略 A · 经典存活分 (+1)' },
  combat: { id: 'combat', label: '策略 B · 战斗积分 (杀+1 存+2 自-1)' },
});

export const SCORING_MODES = Object.freeze({
  cumulative: { id: 'cumulative', label: '直接累计每轮得分 (推荐)' },
  win_count: { id: 'win_count', label: '按胜轮数 (NBA大比分)' },
  f1_rank: { id: 'f1_rank', label: 'F1 名次分 (5/3/2/1)' },
  round_plus_bonus: { id: 'round_plus_bonus', label: '小分 + 吃鸡 (+2)' },
});

export const FORMAT_META = Object.freeze([
  {
    id: 'F1_tier_championship',
    code: 'F1',
    shortName: '档位锦标赛',
    name: '档位梯队锦标赛',
    tag: '4组→4强',
    desc: '顶级/旗舰/普通/国产 4 组 4P 轮换小组赛 → 4 强总决赛（支持直通版 / 败者组复活赛）',
  },
  {
    id: 'F2_faction_masters',
    code: 'F2',
    shortName: '四大家族',
    name: '四大家族族长争霸',
    tag: '族长会师',
    desc: 'GPT(3P) / Gemini(3P) / Claude(3P) / 国产(4P) 各自内战决出族长，会师 4 强总决赛',
  },
  {
    id: 'F3_1v1_duels',
    code: 'F3',
    shortName: '1v1 单挑赛',
    name: '1v1 淘汰杯 & 守擂车轮战',
    tag: '单挑/车轮',
    desc: '纯 1v1 消除第三方噪声：4 强 BO2 换先手淘汰杯（平分突然死亡抢3）或擂主一穿 N 车轮战',
  },
  {
    id: 'F4_cross_gen_clash',
    code: 'F4',
    shortName: '跨代对抗',
    name: '跨代巅峰对抗赛 (V1 vs V2)',
    tag: 'V1 vs V2',
    desc: '道具模式混选：Classic V1 纯枪法双王 vs PowerUp V2 道具双冠，同步统计阵营总分与个人 MVP',
  },
  {
    id: 'F5_dual_mode_ironman',
    code: 'F5',
    shortName: '双模铁人赛',
    name: '双模全能铁人赛',
    tag: '经典+道具',
    desc: '同 4 模型前 2 局 Classic V1 + 后 2 局 PowerUp V2，中场自动无感切脚本，经典分 + 道具分 = 总分',
  },
  {
    id: 'F6_quick_custom',
    code: 'F6',
    shortName: '快速系列赛',
    name: '自定义快速系列赛',
    tag: '1~4P自定',
    desc: '任选当前 1–4 车自由配置场次、抢分、座次轮换与自动连播的轻量万能沙盒',
  },
  {
    id: 'F7_doubao_civil_war',
    code: 'F7',
    shortName: '豆包内战',
    name: '豆包家族内战赛',
    tag: '4豆包内战',
    desc: 'Doubao Evo / 2.1 Pro / Turbo / Lite 四版本正面交锋：支持 4P 系列赛、双模铁人(V1→V2)或 1v1 族长淘汰杯',
  },
  {
    id: 'F8_doubao_gauntlet',
    code: 'F8',
    shortName: '豆包突围',
    name: '豆包突围外战挑战赛',
    tag: '3阶外战',
    desc: '3 阶段递进外战：豆包 4P 选拔前 2 → 联手突围国产双强 → 晋级前 2 终极挑战海外双王',
  },
]);

export const DOUBAO_FAMILY_MODELS = Object.freeze([
  'doubao_seed_evolving',
  'doubao_seed_2_1_pro',
  'doubao_seed_2_1_turbo',
  'doubao_seed_2_1_lite',
]);

export const DUAL_VERSION_MODELS = Object.freeze([
  'claude_fable_5_2',
  'gpt_6_2_astra',
  'gemini_4_carbon',
  'claude_opus_5_5_high',
  'gpt_6_2_sol',
  'gemini_4_neon',
  'claude_sonnet_5_5',
  'gpt_6_1_terra',
  'gemini_4_hydrogen',
  'ds_v4_pro',
  'ds_flash',
  'glm_5_3',
  'kimi_k3',
  'doubao_seed_2_1_pro',
  'doubao_seed_evolving',
  'doubao_seed_2_1_turbo',
  'doubao_seed_2_1_lite',
]);

export const ALL_STANDARD_MODELS = Object.freeze([
  ...DUAL_VERSION_MODELS,
  'qwen_3_8_max',
  'minimax_m3',
]);

export const MODEL_SHORT_LABELS = Object.freeze({
  claude_fable_5_2: 'Claude Fable',
  claude_opus_5_5_high: 'Claude Opus',
  claude_sonnet_5_5: 'Claude Sonnet',
  gpt_6_2_astra: 'GPT Astra',
  gpt_6_2_sol: 'GPT Sol',
  gpt_6_1_terra: 'GPT Terra',
  gemini_4_carbon: 'Gemini Carbon',
  gemini_4_neon: 'Gemini Neon',
  gemini_4_hydrogen: 'Gemini Hydro',
  ds_v4_pro: 'DS V4 Pro',
  ds_flash: 'DS Flash',
  glm_5_3: 'GLM 5.3',
  kimi_k3: 'Kimi K3',
  doubao_seed_2_1_pro: 'Doubao 2.1',
  doubao_seed_evolving: 'Doubao Evo',
  doubao_seed_2_1_turbo: 'Doubao Turbo',
  doubao_seed_2_1_lite: 'Doubao Lite',
  qwen_3_8_max: 'Qwen 3.8',
  minimax_m3: 'MiniMax M3',
  baseline_pu_collector: '道具基准',
  baseline_chaser: '追击基准',
  baseline_patrol: '巡逻基准',
});

export function formatModelLabel(modelKeyOrName) {
  const raw = String(modelKeyOrName || '');
  if (MODEL_SHORT_LABELS[raw]) return MODEL_SHORT_LABELS[raw];
  const stripped = raw.replace(/_4p(_pu)?$/i, '');
  if (MODEL_SHORT_LABELS[stripped]) return MODEL_SHORT_LABELS[stripped];
  if (/claude_fable/i.test(raw)) return 'Claude Fable';
  if (/claude_opus/i.test(raw)) return 'Claude Opus';
  if (/claude_sonnet/i.test(raw)) return 'Claude Sonnet';
  if (/gpt_6_2_astra/i.test(raw)) return 'GPT Astra';
  if (/gpt_6_2_sol/i.test(raw)) return 'GPT Sol';
  if (/gpt_6_1_terra/i.test(raw)) return 'GPT Terra';
  if (/gemini_4_carbon/i.test(raw)) return 'Gemini Carbon';
  if (/gemini_4_neon/i.test(raw)) return 'Gemini Neon';
  if (/gemini_4_hydrogen/i.test(raw)) return 'Gemini Hydro';
  if (/ds_v4_pro/i.test(raw)) return 'DS V4 Pro';
  if (/ds_flash|deepseek_flash/i.test(raw)) return 'DS Flash';
  if (/glm_5_3/i.test(raw)) return 'GLM 5.3';
  if (/kimi_k3/i.test(raw)) return 'Kimi K3';
  if (/doubao_seed_evolving/i.test(raw)) return 'Doubao Evo';
  if (/doubao_seed_2_1_turbo/i.test(raw)) return 'Doubao Turbo';
  if (/doubao_seed_2_1_lite/i.test(raw)) return 'Doubao Lite';
  if (/doubao/i.test(raw)) return 'Doubao 2.1';
  if (/qwen_3_8/i.test(raw)) return 'Qwen 3.8';
  if (/minimax_m3/i.test(raw)) return 'MiniMax M3';
  return raw.length > 14 ? raw.slice(0, 13) + '…' : raw;
}

/* ==================== Deterministic Helpers ==================== */

function hashString32(str) {
  let h = 2166136261 >>> 0;
  const s = String(str);
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619) >>> 0;
  }
  return h >>> 0;
}

/**
 * Derive deterministic match seed from baseSeed and 0-based global match index.
 * Match 1 (idx=0) -> baseSeed; Match k (idx=k-1) -> baseSeed + (k-1).
 */
export function deriveMatchSeed(baseSeed, globalMatchIndex = 0) {
  const raw = String(baseSeed ?? '20261130').trim() || '20261130';
  const offset = Math.max(0, Math.floor(Number(globalMatchIndex) || 0));
  if (/^\d+$/.test(raw)) {
    const num = parseInt(raw, 10);
    if (Number.isSafeInteger(num + offset)) {
      return String(num + offset);
    }
  }
  return offset === 0 ? raw : `${raw}_${offset + 1}`;
}

/**
 * Clockwise seat rotation: P1 -> P2 -> P3 -> P4 -> P1.
 * shift=0: [A,B,C,D]; shift=1: [D,A,B,C]; shift=2: [C,D,A,B]; shift=3: [B,C,D,A].
 */
export function rotateEntrants(entrants, shift = 0) {
  if (!Array.isArray(entrants)) return [];
  const n = entrants.length;
  if (n <= 1) return entrants.slice();
  const s = ((Math.floor(Number(shift) || 0) % n) + n) % n;
  if (s === 0) return entrants.slice();
  const out = new Array(n);
  for (let i = 0; i < n; i++) {
    out[(i + s) % n] = entrants[i];
  }
  return out;
}

/**
 * Resolve maze cell width (px) for a specific match based on mapMode / mapSequence.
 */
export function resolveMatchMapCell(config, stageMatchIndex = 0, globalMatchIndex = 0, matchSeed = '') {
  const mode = config?.mapMode || 'wide';
  if (mode === 'random_pool') {
    const pool = [48, 60, 80, 120];
    const h = hashString32(`${config?.baseSeed ?? '20261130'}:${globalMatchIndex}:${matchSeed}`);
    return pool[h % pool.length];
  }
  if (Array.isArray(config?.mapSequence) && config.mapSequence.length > 0) {
    const raw = config.mapSequence[stageMatchIndex % config.mapSequence.length];
    const n = parseInt(raw, 10);
    if (Number.isFinite(n) && n >= 20) return n;
  }
  const preset = MAP_MODES[mode] || MAP_MODES.wide;
  const raw = preset.sequence[stageMatchIndex % preset.sequence.length];
  return parseInt(raw, 10) || 80;
}

/**
 * Normalize entrant spec into standard object with unique participant key.
 */
export function normalizeEntrant(spec, fallbackRuleset = null) {
  if (typeof spec === 'string') {
    return {
      key: spec,
      modelKey: spec,
      id: null,
      ruleset: fallbackRuleset,
      team: null,
      label: formatModelLabel(spec),
    };
  }
  const modelKey = spec.modelKey || spec.id || 'baseline_chaser';
  return {
    key: spec.key || modelKey,
    modelKey,
    id: spec.id || null,
    ruleset: spec.ruleset || fallbackRuleset,
    team: spec.team || null,
    label: spec.label || formatModelLabel(spec.name || modelKey),
  };
}

function ensureUniqueEntrantKeys(entrants) {
  const counts = new Map();
  for (const e of entrants) {
    counts.set(e.key, (counts.get(e.key) || 0) + 1);
  }
  const seen = new Map();
  return entrants.map((e) => {
    if ((counts.get(e.key) || 0) <= 1) return e;
    const tag = e.team || e.ruleset;
    if (tag) {
      const candidate = `${e.key}@${tag}`;
      if (!seen.has(candidate)) {
        seen.set(candidate, 1);
        return { ...e, key: candidate, label: `${e.label} (${tag.toUpperCase()})` };
      }
    }
    const idx = (seen.get(e.key) || 0) + 1;
    seen.set(e.key, idx);
    return { ...e, key: `${e.key}#${idx}`, label: `${e.label} #${idx}` };
  });
}

/* ==================== Scoring & 5-Level Tie-Breaker ==================== */

export function getF1PointsTable(playerCount) {
  if (playerCount >= 4) return [5, 3, 2, 1];
  if (playerCount === 3) return [5, 3, 1];
  if (playerCount === 2) return [3, 0];
  return [1];
}

/**
 * Score a single completed match under either `f1_rank` or `round_plus_bonus`.
 * Single-match ranking: matchWinner -> roundScore desc -> kills desc -> suicides asc.
 * Tied players in f1_rank split pooled rank points equally (1v1 draw = 1 each).
 */
export function scoreSingleMatch(playerResults, scoringMode = 'f1_rank', winnerKey = null) {
  const n = playerResults.length;
  if (n === 0) return [];

  const decorated = playerResults.map((p, idx) => {
    const score = Number(p.score) || 0;
    const kills = Number(p.kills) || 0;
    const deaths = Number(p.deaths) || 0;
    const suicides = Number(p.suicides) || 0;
    const weaponKills = Number(p.weaponKills) || 0;
    const calls = Number(p.calls) || 0;
    const avgTimeMs = Number(p.avgTimeMs) || 0;
    const isMatchWinner = Boolean(
      (winnerKey != null && p.key === winnerKey) || p.isWinner
    );
    return {
      ...p,
      _origIdx: idx,
      score,
      kills,
      deaths,
      suicides,
      weaponKills,
      calls,
      avgTimeMs,
      isMatchWinner,
    };
  });

  // Sort by single-match ranking rule: winner flag -> score -> kills -> lower suicides
  const sorted = decorated.slice().sort((a, b) => {
    if (a.isMatchWinner !== b.isMatchWinner) return a.isMatchWinner ? -1 : 1;
    if (b.score !== a.score) return b.score - a.score;
    if (b.kills !== a.kills) return b.kills - a.kills;
    if (a.suicides !== b.suicides) return a.suicides - b.suicides;
    return a._origIdx - b._origIdx;
  });

  // Identify exact ties on (isMatchWinner, score, kills, suicides)
  const isSameMatchRank = (a, b) =>
    a.isMatchWinner === b.isMatchWinner &&
    a.score === b.score &&
    a.kills === b.kills &&
    a.suicides === b.suicides;

  const table = getF1PointsTable(n);
  const scoredByKey = new Map();

  let i = 0;
  while (i < sorted.length) {
    let j = i + 1;
    while (j < sorted.length && isSameMatchRank(sorted[i], sorted[j])) {
      j += 1;
    }
    const groupSize = j - i;
    const rank = i + 1;

    let f1Pts = 0;
    if (n === 2 && i === 0 && groupSize === 2) {
      // 1v1 exact draw -> 1 pt each per spec
      f1Pts = 1;
    } else {
      let sum = 0;
      for (let k = i; k < j; k++) sum += table[k] ?? 0;
      f1Pts = Math.round((sum / groupSize) * 100) / 100;
    }

    for (let k = i; k < j; k++) {
      const p = sorted[k];
      const earnedChicken =
        p.isMatchWinner || (winnerKey == null && rank === 1 && groupSize === 1);
      const bonusPts = p.score + (earnedChicken ? 2 : 0);
      let points = f1Pts;
      if (scoringMode === 'cumulative') {
        points = p.score;
      } else if (scoringMode === 'win_count') {
        points = earnedChicken ? 1 : 0;
      } else if (scoringMode === 'round_plus_bonus') {
        points = bonusPts;
      }

      scoredByKey.set(p.key, {
        key: p.key,
        modelKey: p.modelKey,
        id: p.id || null,
        name: p.name || p.modelKey,
        label: p.label || formatModelLabel(p.name || p.modelKey),
        ruleset: p.ruleset || 'classic',
        team: p.team || null,
        seat: p.seat ?? p._origIdx + 1,
        rank,
        tied: groupSize > 1,
        isMatchWinner: earnedChicken,
        score: p.score,
        points,
        f1Points: f1Pts,
        roundBonusPoints: bonusPts,
        kills: p.kills,
        deaths: p.deaths,
        suicides: p.suicides,
        weaponKills: p.weaponKills,
        calls: p.calls,
        avgTimeMs: p.avgTimeMs,
      });
    }
    i = j;
  }

  return sorted.map((p) => scoredByKey.get(p.key));
}

/**
 * 5-Level Tie-Breaker Comparator:
 * 1. Total Series Points (desc)
 * 2. Match Wins / Chicken Dinners (desc)
 * 3. Cumulative Round Wins / Small Score (desc)
 * 4. Total Valid Kills (desc)
 * 5. Lower Suicide Rate = suicides / deaths (asc)
 * 6. Lower Average Decision Time ms (asc)
 */
export function compareStandingsRows(a, b) {
  const EPS = 1e-9;
  if (Math.abs((b.points || 0) - (a.points || 0)) > EPS) {
    return (b.points || 0) - (a.points || 0);
  }
  if ((b.matchWins || 0) !== (a.matchWins || 0)) {
    return (b.matchWins || 0) - (a.matchWins || 0);
  }
  if ((b.roundWins || 0) !== (a.roundWins || 0)) {
    return (b.roundWins || 0) - (a.roundWins || 0);
  }
  if ((b.kills || 0) !== (a.kills || 0)) {
    return (b.kills || 0) - (a.kills || 0);
  }
  const srA = a.deaths > 0 ? a.suicides / a.deaths : 0;
  const srB = b.deaths > 0 ? b.suicides / b.deaths : 0;
  if (Math.abs(srA - srB) > EPS) {
    return srA - srB;
  }
  const msA = a.calls > 0 ? a.totalDecisionMs / a.calls : a.avgDecisionMs || 0;
  const msB = b.calls > 0 ? b.totalDecisionMs / b.calls : b.avgDecisionMs || 0;
  if (Math.abs(msA - msB) > EPS) {
    return msA - msB;
  }
  return String(a.key || '').localeCompare(String(b.key || ''));
}

/**
 * Aggregate standings rows from a list of entrants & settled match records.
 */
export function computeStandings(entrants, matchRecords = [], { byModelKey = false } = {}) {
  const rowsMap = new Map();

  const ensureRow = (item) => {
    const rowKey = byModelKey ? item.modelKey || item.key : item.key || item.modelKey;
    if (!rowsMap.has(rowKey)) {
      rowsMap.set(rowKey, {
        key: rowKey,
        modelKey: item.modelKey || rowKey,
        id: item.id || null,
        label: item.label || formatModelLabel(item.name || item.modelKey || rowKey),
        team: item.team || null,
        ruleset: item.ruleset || null,
        matchesPlayed: 0,
        points: 0,
        classicPoints: 0,
        powerupPoints: 0,
        matchWins: 0,
        roundWins: 0,
        kills: 0,
        deaths: 0,
        suicides: 0,
        weaponKills: 0,
        calls: 0,
        totalDecisionMs: 0,
        suicideRate: 0,
        avgDecisionMs: 0,
      });
    }
    return rowsMap.get(rowKey);
  };

  for (const e of entrants || []) {
    ensureRow(e);
  }

  for (const m of matchRecords || []) {
    const matchRuleset = m.ruleset === 'powerup' ? 'powerup' : 'classic';
    for (const p of m.players || []) {
      const row = ensureRow(p);
      row.matchesPlayed += 1;
      row.points = Math.round((row.points + (p.points || 0)) * 100) / 100;
      if (matchRuleset === 'powerup') {
        row.powerupPoints = Math.round((row.powerupPoints + (p.points || 0)) * 100) / 100;
      } else {
        row.classicPoints = Math.round((row.classicPoints + (p.points || 0)) * 100) / 100;
      }
      if (p.isMatchWinner) row.matchWins += 1;
      row.roundWins += p.score || 0;
      row.kills += p.kills || 0;
      row.deaths += p.deaths || 0;
      row.suicides += p.suicides || 0;
      row.weaponKills += p.weaponKills || 0;
      const calls = p.calls || 0;
      row.calls += calls;
      row.totalDecisionMs += (p.avgTimeMs || 0) * calls;
      if (p.team && !row.team) row.team = p.team;
    }
  }

  const rows = Array.from(rowsMap.values()).map((r) => ({
    ...r,
    suicideRate: r.deaths > 0 ? r.suicides / r.deaths : 0,
    avgDecisionMs: r.calls > 0 ? r.totalDecisionMs / r.calls : 0,
  }));

  rows.sort(compareStandingsRows);
  return rows.map((r, idx) => ({ ...r, rank: idx + 1 }));
}

/* ==================== Format Presets & Unified Schema Builders ==================== */

function resolvePaceFirstTo(pace, defaultFirstTo) {
  if (pace === 'default' || pace == null || pace === '') return defaultFirstTo;
  const n = parseInt(pace, 10);
  return Number.isFinite(n) && n >= 1 ? n : defaultFirstTo;
}

export function resolvePowerupPool(poolPresetOrArray) {
  if (Array.isArray(poolPresetOrArray) && poolPresetOrArray.length > 0) {
    return poolPresetOrArray.slice();
  }
  const preset = POWERUP_POOL_PRESETS[poolPresetOrArray] || POWERUP_POOL_PRESETS.standard;
  return preset.pool.slice();
}

/**
 * Build unified tournament config schema for F1–F6 with 3 orthogonal user controls:
 * 1. roundsPerStage: how many "轮" (sets/matches) each stage plays (1..20)
 * 2. endMode ('first_to' | 'fixed_rounds') + targetValue X: how each "轮" decides its winner
 * 3. roundScoring ('survival' | 'combat'): how each "局" (single tank battle) awards points
 */
export function buildFormatConfig(formatId, options = {}) {
  const cfg = buildFormatConfigCore(formatId, options);
  const endMode = options.endMode === 'fixed_rounds' ? 'fixed_rounds' : 'first_to';
  const roundScoring = options.roundScoring === 'combat' ? 'combat' : 'survival';

  const rawRounds = options.roundsPerStage != null && options.roundsPerStage !== ''
    ? parseInt(options.roundsPerStage, 10)
    : null;
  const overrideRounds = Number.isFinite(rawRounds) && rawRounds >= 1
    ? Math.min(20, Math.max(1, rawRounds))
    : null;

  const rawTarget = options.targetValue != null && options.targetValue !== ''
    ? parseInt(options.targetValue, 10)
    : null;
  const overrideTarget = Number.isFinite(rawTarget) && rawTarget >= 1
    ? Math.min(99, Math.max(1, rawTarget))
    : null;

  cfg.endMode = endMode;
  cfg.roundScoring = roundScoring;
  if (overrideTarget != null) {
    cfg.targetValue = overrideTarget;
    cfg.firstTo = overrideTarget;
  } else {
    cfg.targetValue = cfg.firstTo || 5;
  }
  if (overrideRounds != null) {
    cfg.roundsPerStage = overrideRounds;
  }

  for (const st of cfg.stages || []) {
    st.endMode = endMode;
    st.roundScoring = roundScoring;
    if (overrideTarget != null) {
      st.targetValue = overrideTarget;
      st.firstTo = overrideTarget;
    } else {
      st.targetValue = st.firstTo || cfg.targetValue || 5;
    }
    if (overrideRounds != null) {
      st.matches = overrideRounds;
      // Only enable BO2 sudden death when a 1v1 cup stage actually plays 2 rounds
      if (st.bo2SuddenDeath && overrideRounds !== 2) {
        st.bo2SuddenDeath = false;
      }
    }
  }

  // Keep F5 / F7-Ironman Halftime seat offset synced with upper half's round count
  if (
    (cfg.formatId === 'F5_dual_mode_ironman' ||
      (cfg.formatId === 'F7_doubao_civil_war' && cfg.f7SubMode === 'ironman')) &&
    cfg.stages.length >= 2
  ) {
    cfg.stages[1].seatOffset = cfg.stages[0].matches;
  }

  // Keep F6 title synced if overrides applied
  if (cfg.formatId === 'F6_quick_custom' && cfg.stages[0]) {
    const m = cfg.stages[0].matches;
    const tv = cfg.stages[0].targetValue;
    const pCnt = (cfg.stages[0].models || []).length;
    const endTxt = endMode === 'fixed_rounds' ? `每轮${tv}局` : `抢${tv}分`;
    cfg.name = `自定义快速系列赛 (${pCnt}P · ${m}轮)`;
    cfg.stages[0].shortTitle = `${m}轮系列赛`;
    cfg.stages[0].title = `🎮 自定义 ${pCnt}P 系列赛 (${m} 轮 · ${endTxt})`;
  }

  return cfg;
}

function buildFormatConfigCore(formatId, options = {}) {
  const baseSeed = String(options.baseSeed ?? '20261130').trim() || '20261130';
  const ruleset = options.ruleset === 'powerup' ? 'powerup' : 'classic';
  const validScoring = ['cumulative', 'win_count', 'f1_rank', 'round_plus_bonus'];
  const scoring = validScoring.includes(options.scoring) ? options.scoring : 'f1_rank';
  const pace = options.pace ?? 'default';
  const mapMode = MAP_MODES[options.mapMode] ? options.mapMode : 'wide';
  const mapSequence = Array.isArray(options.mapSequence)
    ? options.mapSequence.slice()
    : MAP_MODES[mapMode].sequence.slice();
  const powerupPool = resolvePowerupPool(options.powerupPool || options.powerupPoolPreset || 'standard');
  const rotateSeats = options.rotateSeats !== false;
  const autoAdvance = Boolean(options.autoAdvance);

  const chinaGroupModels =
    ruleset === 'powerup'
      ? ['ds_flash', 'glm_5_3', 'kimi_k3', 'doubao_seed_2_1_pro']
      : ['ds_flash', 'glm_5_3', 'kimi_k3', 'doubao_seed_2_1_pro'];

  // === F1: Tier Championship ===
  if (formatId === 'F1_tier_championship') {
    const f1Variant = options.f1Variant === 'wildcard' ? 'wildcard' : 'direct';
    const groupFt = resolvePaceFirstTo(pace, 8);
    const wildcardFt = resolvePaceFirstTo(pace, 5);
    const finalFt = resolvePaceFirstTo(pace, 8);

    const stages = [
      {
        stageId: 'group_top',
        shortTitle: 'A 顶级',
        title: '👑 A 组 · 顶级梯队',
        matches: 4,
        firstTo: groupFt,
        ruleset,
        models: ['claude_fable_5_2', 'gpt_6_2_astra', 'gemini_4_carbon', 'ds_v4_pro'],
        advanceTop: f1Variant === 'wildcard' ? 2 : 1,
      },
      {
        stageId: 'group_flagship',
        shortTitle: 'B 旗舰',
        title: '⭐ B 组 · 旗舰梯队',
        matches: 4,
        firstTo: groupFt,
        ruleset,
        models: ['claude_opus_5_5_high', 'gpt_6_2_sol', 'gemini_4_neon', 'ds_v4_pro'],
        advanceTop: f1Variant === 'wildcard' ? 2 : 1,
      },
      {
        stageId: 'group_standard',
        shortTitle: 'C 普通',
        title: '🔹 C 组 · 普通梯队',
        matches: 4,
        firstTo: groupFt,
        ruleset,
        models: ['claude_sonnet_5_5', 'gpt_6_1_terra', 'gemini_4_hydrogen', 'ds_flash'],
        advanceTop: f1Variant === 'wildcard' ? 2 : 1,
      },
      {
        stageId: 'group_china',
        shortTitle: 'D 国产',
        title: '🇨🇳 D 组 · 国产梯队',
        matches: 4,
        firstTo: groupFt,
        ruleset,
        models: chinaGroupModels,
        advanceTop: f1Variant === 'wildcard' ? 2 : 1,
      },
    ];

    if (f1Variant === 'wildcard') {
      stages.push({
        stageId: 'wildcard_playin',
        shortTitle: '复活赛',
        title: '🔥 败者组外卡复活赛',
        matches: 4,
        firstTo: wildcardFt,
        ruleset,
        modelsFromStages: ['group_top:2', 'group_flagship:2', 'group_standard:2', 'group_china:2'],
        advanceTop: 1,
      });
      stages.push({
        stageId: 'grand_final',
        shortTitle: '总决赛',
        title: '🏆 档位锦标赛总决赛',
        matches: 4,
        firstTo: finalFt,
        ruleset,
        modelsFromStages: [
          'top_winners:group_top,group_flagship,group_standard,group_china:3',
          'wildcard_playin:1',
        ],
        advanceTop: 1,
      });
    } else {
      stages.push({
        stageId: 'grand_final',
        shortTitle: '总决赛',
        title: '🏆 档位锦标赛总决赛',
        matches: 4,
        firstTo: finalFt,
        ruleset,
        modelsFromStages: ['group_top:1', 'group_flagship:1', 'group_standard:1', 'group_china:1'],
        advanceTop: 1,
      });
    }

    return {
      formatId,
      name: f1Variant === 'wildcard' ? '档位梯队锦标赛 (复活赛版)' : '档位梯队锦标赛 (直通版)',
      f1Variant,
      ruleset,
      allowCrossGen: false,
      scoring,
      firstTo: groupFt,
      pace,
      baseSeed,
      rotateSeats,
      mapMode,
      mapSequence,
      powerupPool,
      autoAdvance,
      stages,
    };
  }

  // === F2: Faction Masters ===
  if (formatId === 'F2_faction_masters') {
    const groupFt = resolvePaceFirstTo(pace, 5);
    const finalFt = resolvePaceFirstTo(pace, 8);
    const f2ChinaVariant = options.f2ChinaVariant === 'doubao_family' ? 'doubao_family' : 'china_mix';
    const dGroupModels = f2ChinaVariant === 'doubao_family' ? DOUBAO_FAMILY_MODELS.slice() : chinaGroupModels;
    const dShort = f2ChinaVariant === 'doubao_family' ? '🫘 豆包' : '🔵 国产';
    const dTitle = f2ChinaVariant === 'doubao_family' ? '🫘 豆包家族内战' : '🔵 国产阵营内战';
    return {
      formatId,
      f2ChinaVariant,
      name: f2ChinaVariant === 'doubao_family' ? '四大家族族长争霸 (豆包专场)' : '四大家族族长争霸',
      ruleset,
      allowCrossGen: false,
      scoring,
      firstTo: groupFt,
      pace,
      baseSeed,
      rotateSeats,
      mapMode,
      mapSequence,
      powerupPool,
      autoAdvance,
      stages: [
        {
          stageId: 'group_gpt',
          shortTitle: '🟢 GPT',
          title: '🟢 GPT 家族内战',
          matches: 3,
          firstTo: groupFt,
          ruleset,
          models: ['gpt_6_2_astra', 'gpt_6_2_sol', 'gpt_6_1_terra'],
          advanceTop: 1,
        },
        {
          stageId: 'group_gemini',
          shortTitle: '🟣 Gemini',
          title: '🟣 Gemini 家族内战',
          matches: 3,
          firstTo: groupFt,
          ruleset,
          models: ['gemini_4_carbon', 'gemini_4_neon', 'gemini_4_hydrogen'],
          advanceTop: 1,
        },
        {
          stageId: 'group_claude',
          shortTitle: '🟠 Claude',
          title: '🟠 Claude 家族内战',
          matches: 3,
          firstTo: groupFt,
          ruleset,
          models: ['claude_fable_5_2', 'claude_opus_5_5_high', 'claude_sonnet_5_5'],
          advanceTop: 1,
        },
        {
          stageId: 'group_china',
          shortTitle: dShort,
          title: dTitle,
          matches: 4,
          firstTo: groupFt,
          ruleset,
          models: dGroupModels,
          advanceTop: 1,
        },
        {
          stageId: 'grand_final',
          shortTitle: '🏆 总决赛',
          title: '🏆 四大家族总决赛',
          matches: 4,
          firstTo: finalFt,
          ruleset,
          modelsFromStages: ['group_gpt:1', 'group_gemini:1', 'group_claude:1', 'group_china:1'],
          advanceTop: 1,
        },
      ],
    };
  }

  // === F3: 1v1 Knockout Cup & King of the Hill ===
  if (formatId === 'F3_1v1_duels') {
    const f3SubMode = options.f3SubMode === 'koth' ? 'koth' : 'cup';
    const boutFt = resolvePaceFirstTo(pace, 5);
    const finalFt = resolvePaceFirstTo(pace, 8);

    if (f3SubMode === 'koth') {
      const defaultKing = ruleset === 'powerup' ? 'gpt_6_2_sol' : 'gemini_4_carbon';
      const defender = options.kothDefender || defaultKing;
      const defaultQueue = [
        'claude_sonnet_5_5',
        'doubao_seed_2_1_pro',
        'gpt_6_1_terra',
        'doubao_seed_evolving',
        'gemini_4_hydrogen',
        'kimi_k3',
        'ds_flash',
        'claude_fable_5_2',
        'gpt_6_2_astra',
        'gemini_4_carbon',
        'gpt_6_2_sol',
      ].filter((m) => m !== defender);
      const rawChallengers =
        Array.isArray(options.kothChallengers) && options.kothChallengers.length > 0
          ? options.kothChallengers.filter((m) => m && m !== defender)
          : defaultQueue.slice(0, Math.max(2, Math.min(6, Number(options.kothCount) || 5)));

      const stages = rawChallengers.map((challenger, idx) => {
        const stageId = `koth_bout_${idx + 1}`;
        const prevStageId = `koth_bout_${idx}`;
        return {
          stageId,
          shortTitle: `第${idx + 1}擂`,
          title: `⚔️ 车轮战第 ${idx + 1} 轮 · 挑战者 ${formatModelLabel(challenger)}`,
          matches: 2,
          firstTo: boutFt,
          ruleset,
          bo2SuddenDeath: true,
          kothBoutIndex: idx + 1,
          kothChallenger: challenger,
          ...(idx === 0
            ? { models: [defender, challenger] }
            : { modelsFromStages: [`${prevStageId}:1`], extraModels: [challenger] }),
          advanceTop: 1,
        };
      });

      return {
        formatId,
        f3SubMode: 'koth',
        name: `守擂车轮战 · ${formatModelLabel(defender)} 一穿${rawChallengers.length}`,
        ruleset,
        allowCrossGen: false,
        scoring: options.scoring || 'round_plus_bonus',
        firstTo: boutFt,
        pace,
        baseSeed,
        rotateSeats: true,
        mapMode,
        mapSequence,
        powerupPool,
        autoAdvance,
        kothConfig: {
          initialDefender: defender,
          challengers: rawChallengers,
        },
        stages,
      };
    }

    // F3-A: 4-player 1v1 Knockout Cup (BO2 swap first-seat + sudden death)
    const entrants =
      Array.isArray(options.cupEntrants) && options.cupEntrants.length === 4
        ? options.cupEntrants
        : ['claude_fable_5_2', 'ds_flash', 'gpt_6_2_sol', 'gemini_4_carbon'];

    return {
      formatId,
      f3SubMode: 'cup',
      name: '1v1 四强单挑淘汰杯',
      ruleset,
      allowCrossGen: false,
      scoring,
      firstTo: boutFt,
      pace,
      baseSeed,
      rotateSeats: true,
      mapMode,
      mapSequence,
      powerupPool,
      autoAdvance,
      stages: [
        {
          stageId: 'semi_1',
          shortTitle: '半决赛①',
          title: `⚔️ 半决赛 ① · ${formatModelLabel(entrants[0])} vs ${formatModelLabel(entrants[1])}`,
          matches: 2,
          firstTo: boutFt,
          ruleset,
          bo2SuddenDeath: true,
          models: [entrants[0], entrants[1]],
          advanceTop: 1,
        },
        {
          stageId: 'semi_2',
          shortTitle: '半决赛②',
          title: `⚔️ 半决赛 ② · ${formatModelLabel(entrants[2])} vs ${formatModelLabel(entrants[3])}`,
          matches: 2,
          firstTo: boutFt,
          ruleset,
          bo2SuddenDeath: true,
          models: [entrants[2], entrants[3]],
          advanceTop: 1,
        },
        {
          stageId: 'third_place',
          shortTitle: '季军战',
          title: '🥉 1v1 季军争夺战',
          matches: 2,
          firstTo: boutFt,
          ruleset,
          bo2SuddenDeath: true,
          modelsFromStages: ['semi_1:2', 'semi_2:2'],
          advanceTop: 1,
        },
        {
          stageId: 'grand_final',
          shortTitle: '🏆 决赛',
          title: '🏆 1v1 冠亚军总决赛',
          matches: 2,
          firstTo: finalFt,
          ruleset,
          bo2SuddenDeath: true,
          modelsFromStages: ['semi_1:1', 'semi_2:1'],
          advanceTop: 1,
        },
      ],
    };
  }

  // === F4: Cross-Gen Clash (V1 vs V2) ===
  if (formatId === 'F4_cross_gen_clash') {
    const ft = resolvePaceFirstTo(pace, 8);
    const v1Pair =
      Array.isArray(options.f4V1Pair) && options.f4V1Pair.length === 2
        ? options.f4V1Pair
        : ['gemini_4_carbon', 'gemini_4_neon'];
    const v2Pair =
      Array.isArray(options.f4V2Pair) && options.f4V2Pair.length === 2
        ? options.f4V2Pair
        : ['gpt_6_2_sol', 'gpt_6_2_astra'];

    const models = [
      { modelKey: v1Pair[0], ruleset: 'classic', team: 'V1' },
      { modelKey: v2Pair[0], ruleset: 'powerup', team: 'V2' },
      { modelKey: v1Pair[1], ruleset: 'classic', team: 'V1' },
      { modelKey: v2Pair[1], ruleset: 'powerup', team: 'V2' },
    ];

    return {
      formatId,
      name: '跨代巅峰对抗赛 (V1 vs V2)',
      ruleset: 'powerup',
      allowCrossGen: true,
      scoring,
      firstTo: ft,
      pace,
      baseSeed,
      rotateSeats,
      mapMode,
      mapSequence,
      powerupPool,
      autoAdvance,
      stages: [
        {
          stageId: 'cross_gen_series',
          shortTitle: 'V1 vs V2',
          title: '⚡ 跨代巅峰 4 局对抗 (V1 纯枪法 vs V2 道具)',
          matches: 4,
          firstTo: ft,
          ruleset: 'powerup',
          allowCrossGen: true,
          models,
          advanceTop: 1,
        },
      ],
    };
  }

  // === F5: Dual-Mode Ironman (Classic V1 -> PowerUp V2 halftime auto-switch) ===
  if (formatId === 'F5_dual_mode_ironman') {
    const ft = resolvePaceFirstTo(pace, 5);
    const ironmanModels =
      Array.isArray(options.f5Models) && options.f5Models.length >= 2
        ? options.f5Models.slice(0, 4)
        : ['gpt_6_2_sol', 'gpt_6_2_astra', 'gemini_4_neon', 'ds_flash'];

    return {
      formatId,
      name: '双模全能铁人赛',
      ruleset: 'hybrid',
      allowCrossGen: false,
      sharedLeaderboard: true,
      scoring,
      firstTo: ft,
      pace,
      baseSeed,
      rotateSeats,
      mapMode,
      mapSequence,
      powerupPool,
      autoAdvance,
      stages: [
        {
          stageId: 'half_classic',
          shortTitle: '上半场 V1',
          title: '⚔️ 上半场 · Classic V1 纯枪法 (1–2局)',
          matches: 2,
          firstTo: ft,
          ruleset: 'classic',
          seatOffset: 0,
          models: ironmanModels.map((m) => ({ modelKey: m, ruleset: 'classic' })),
          advanceTop: 1,
        },
        {
          stageId: 'half_powerup',
          shortTitle: '下半场 V2',
          title: '⚡ 下半场 · PowerUp V2 道具战 (3–4局)',
          matches: 2,
          firstTo: ft,
          ruleset: 'powerup',
          seatOffset: 2,
          halftimeSwitch: true,
          models: ironmanModels.map((m) => ({ modelKey: m, ruleset: 'powerup' })),
          advanceTop: 1,
        },
      ],
    };
  }

  // === F7: Doubao Family Civil War (4P Series / Dual-Mode Ironman / 1v1 Knockout Cup) ===
  if (formatId === 'F7_doubao_civil_war') {
    const f7SubMode =
      options.f7SubMode === 'cup'
        ? 'cup'
        : options.f7SubMode === 'ironman'
        ? 'ironman'
        : 'series';
    const ft = resolvePaceFirstTo(pace, 5);
    const finalFt = resolvePaceFirstTo(pace, 8);
    const family = DOUBAO_FAMILY_MODELS.slice();

    if (f7SubMode === 'cup') {
      return {
        formatId,
        f7SubMode: 'cup',
        name: '豆包家族 1v1 族长淘汰杯',
        ruleset,
        allowCrossGen: false,
        scoring,
        firstTo: ft,
        pace,
        baseSeed,
        rotateSeats: true,
        mapMode,
        mapSequence,
        powerupPool,
        autoAdvance,
        stages: [
          {
            stageId: 'semi_1',
            shortTitle: '半决赛①',
            title: `🫘 半决赛 ① · ${formatModelLabel(family[0])} vs ${formatModelLabel(family[3])}`,
            matches: 2,
            firstTo: ft,
            ruleset,
            bo2SuddenDeath: true,
            models: [family[0], family[3]],
            advanceTop: 1,
          },
          {
            stageId: 'semi_2',
            shortTitle: '半决赛②',
            title: `🫘 半决赛 ② · ${formatModelLabel(family[1])} vs ${formatModelLabel(family[2])}`,
            matches: 2,
            firstTo: ft,
            ruleset,
            bo2SuddenDeath: true,
            models: [family[1], family[2]],
            advanceTop: 1,
          },
          {
            stageId: 'third_place',
            shortTitle: '季军战',
            title: '🥉 豆包家族 1v1 季军战',
            matches: 2,
            firstTo: ft,
            ruleset,
            bo2SuddenDeath: true,
            modelsFromStages: ['semi_1:2', 'semi_2:2'],
            advanceTop: 1,
          },
          {
            stageId: 'grand_final',
            shortTitle: '🏆 族长战',
            title: '🏆 豆包家族族长总决赛',
            matches: 2,
            firstTo: finalFt,
            ruleset,
            bo2SuddenDeath: true,
            modelsFromStages: ['semi_1:1', 'semi_2:1'],
            advanceTop: 1,
          },
        ],
      };
    }

    if (f7SubMode === 'ironman') {
      return {
        formatId,
        f7SubMode: 'ironman',
        name: '豆包家族双模铁人内战 (V1→V2)',
        ruleset: 'hybrid',
        allowCrossGen: false,
        sharedLeaderboard: true,
        scoring,
        firstTo: ft,
        pace,
        baseSeed,
        rotateSeats,
        mapMode,
        mapSequence,
        powerupPool,
        autoAdvance,
        stages: [
          {
            stageId: 'half_classic',
            shortTitle: '上半场 V1',
            title: '⚔️ 上半场 · 豆包 4P Classic V1 纯枪法',
            matches: 2,
            firstTo: ft,
            ruleset: 'classic',
            seatOffset: 0,
            models: family.map((m) => ({ modelKey: m, ruleset: 'classic' })),
            advanceTop: 1,
          },
          {
            stageId: 'half_powerup',
            shortTitle: '下半场 V2',
            title: '⚡ 下半场 · 豆包 4P PowerUp V2 道具战',
            matches: 2,
            firstTo: ft,
            ruleset: 'powerup',
            seatOffset: 2,
            halftimeSwitch: true,
            models: family.map((m) => ({ modelKey: m, ruleset: 'powerup' })),
            advanceTop: 1,
          },
        ],
      };
    }

    return {
      formatId,
      f7SubMode: 'series',
      name: '豆包家族 4P 内战系列赛',
      ruleset,
      allowCrossGen: false,
      scoring,
      firstTo: ft,
      pace,
      baseSeed,
      rotateSeats,
      mapMode,
      mapSequence,
      powerupPool,
      autoAdvance,
      stages: [
        {
          stageId: 'doubao_civil_series',
          shortTitle: '豆包 4P 内战',
          title: '🫘 豆包家族全员 4P 大乱斗 (Evo / Pro / Turbo / Lite)',
          matches: 4,
          firstTo: ft,
          ruleset,
          models: family,
          advanceTop: 1,
        },
      ],
    };
  }

  // === F8: Doubao Gauntlet (3-Stage External Challenge: Trial -> China Breakout -> Apex Finals) ===
  if (formatId === 'F8_doubao_gauntlet') {
    const groupFt = resolvePaceFirstTo(pace, 5);
    const finalFt = resolvePaceFirstTo(pace, 8);
    const chinaRivals =
      Array.isArray(options.f8ChinaRivals) && options.f8ChinaRivals.length === 2
        ? options.f8ChinaRivals.slice()
        : ['ds_flash', 'glm_5_3'];
    const apexRivals =
      Array.isArray(options.f8ApexRivals) && options.f8ApexRivals.length === 2
        ? options.f8ApexRivals.slice()
        : ['gpt_6_2_sol', 'claude_fable_5_2'];

    return {
      formatId,
      name: '豆包突围外战挑战赛',
      ruleset,
      allowCrossGen: false,
      scoring,
      firstTo: groupFt,
      pace,
      baseSeed,
      rotateSeats,
      mapMode,
      mapSequence,
      powerupPool,
      autoAdvance,
      stages: [
        {
          stageId: 'doubao_trial',
          shortTitle: '🫘 豆包选拔',
          title: '🫘 第 1 阶段 · 豆包家族 4P 选拔赛 (前 2 出线)',
          matches: 4,
          firstTo: groupFt,
          ruleset,
          models: DOUBAO_FAMILY_MODELS.slice(),
          advanceTop: 2,
        },
        {
          stageId: 'china_breakout',
          shortTitle: '🇨🇳 国产突围',
          title: `🇨🇳 第 2 阶段 · 国产突围战 (迎战 ${formatModelLabel(chinaRivals[0])} & ${formatModelLabel(chinaRivals[1])})`,
          matches: 4,
          firstTo: groupFt,
          ruleset,
          modelsFromStages: ['doubao_trial:1', 'doubao_trial:2'],
          extraModels: chinaRivals,
          advanceTop: 2,
        },
        {
          stageId: 'apex_challenge',
          shortTitle: '🏆 巅峰总决',
          title: `🏆 第 3 阶段 · 巅峰外战总决赛 (迎战 ${formatModelLabel(apexRivals[0])} & ${formatModelLabel(apexRivals[1])})`,
          matches: 4,
          firstTo: finalFt,
          ruleset,
          modelsFromStages: ['china_breakout:1', 'china_breakout:2'],
          extraModels: apexRivals,
          advanceTop: 1,
        },
      ],
    };
  }

  // === F6: Quick Custom Series ===
  const customMatches = Math.max(1, Math.min(20, parseInt(options.customMatches, 10) || 4));
  const customFirstTo = resolvePaceFirstTo(
    options.customFirstTo ?? pace,
    5
  );
  const customModels =
    Array.isArray(options.customModels) && options.customModels.length > 0
      ? options.customModels.slice(0, 4)
      : ['ds_v4_pro', 'gemini_4_neon', 'claude_opus_5_5_high', 'gpt_6_2_sol'];

  return {
    formatId: 'F6_quick_custom',
    name: `自定义快速系列赛 (${customModels.length}P × ${customMatches}局)`,
    ruleset,
    allowCrossGen: Boolean(options.allowCrossGen),
    scoring,
    firstTo: customFirstTo,
    pace: String(customFirstTo),
    baseSeed,
    rotateSeats,
    mapMode,
    mapSequence,
    powerupPool,
    autoAdvance,
    stages: [
      {
        stageId: 'custom_series',
        shortTitle: `${customMatches}局系列赛`,
        title: `🎮 自定义 ${customModels.length}P 系列赛 (${customMatches} 局 · 抢 ${customFirstTo})`,
        matches: customMatches,
        firstTo: customFirstTo,
        ruleset,
        allowCrossGen: Boolean(options.allowCrossGen),
        models: customModels,
        advanceTop: 1,
      },
    ],
  };
}

/* ==================== Tournament Runtime State Machine ==================== */

function resolveDynamicStageEntrants(state, stage) {
  const resolved = [];
  const usedModelKeys = new Set();
  const notes = [];

  const stageById = new Map(state.stages.map((s) => [s.stageId, s]));

  const pushUnique = (entrant, note = null) => {
    const norm = normalizeEntrant(entrant, stage.ruleset);
    if (!usedModelKeys.has(norm.modelKey)) {
      usedModelKeys.add(norm.modelKey);
      resolved.push(norm);
      if (note) notes.push(note);
      return true;
    }
    return false;
  };

  // 1. Resolve modelsFromStages references
  if (Array.isArray(stage.modelsFromStages)) {
    for (const ref of stage.modelsFromStages) {
      if (typeof ref === 'string' && ref.startsWith('top_winners:')) {
        // Format: "top_winners:stageA,stageB,stageC,stageD:3"
        const parts = ref.split(':');
        const srcIds = (parts[1] || '').split(',').filter(Boolean);
        const takeCount = Math.max(1, parseInt(parts[2], 10) || 3);

        // Collect rank-1 (or next unique) winner from each group, then sort by 5-level tie-breaker
        const candidateRows = [];
        for (const sid of srcIds) {
          const src = stageById.get(sid);
          if (!src || !Array.isArray(src.standings) || src.standings.length === 0) continue;
          const winnerRow = src.standings.find((r) => !candidateRows.some((c) => c.modelKey === r.modelKey));
          if (winnerRow) {
            candidateRows.push({ ...winnerRow, _fromStage: src.shortTitle || sid });
          }
        }
        candidateRows.sort(compareStandingsRows);
        for (const row of candidateRows.slice(0, takeCount)) {
          pushUnique(
            { modelKey: row.modelKey, id: row.id, label: row.label },
            `${row._fromStage} 冠军 ${row.label} 晋级`
          );
        }
      } else if (typeof ref === 'string' && ref.includes(':')) {
        const [srcId, rankStr] = ref.split(':');
        const desiredRank = Math.max(1, parseInt(rankStr, 10) || 1);
        const src = stageById.get(srcId);
        if (!src || !Array.isArray(src.standings) || src.standings.length === 0) continue;

        let chosen = src.standings[desiredRank - 1] || src.standings[0];
        let fallbackApplied = false;
        if (chosen && usedModelKeys.has(chosen.modelKey)) {
          // Deduplicate across parallel groups: pick next highest non-qualified model from same group
          const alt = src.standings.find((r) => !usedModelKeys.has(r.modelKey));
          if (alt) {
            chosen = alt;
            fallbackApplied = true;
          }
        }
        if (chosen) {
          const suffix = fallbackApplied ? ` (顺延递补)` : '';
          pushUnique(
            { modelKey: chosen.modelKey, id: chosen.id, label: chosen.label },
            `${src.shortTitle || srcId} #${chosen.rank} ${chosen.label}${suffix}`
          );
        }
      }
    }
  }

  // 2. Append any static extraModels (e.g., KOTH challenger) or static models
  const staticList = stage.extraModels || (!stage.modelsFromStages ? stage.models : null) || [];
  for (const spec of staticList) {
    const norm = normalizeEntrant(spec, stage.ruleset);
    resolved.push(norm);
    usedModelKeys.add(norm.modelKey);
  }

  const finalEntrants = ensureUniqueEntrantKeys(resolved);
  return { entrants: finalEntrants, notes };
}

/**
 * Create a brand-new serializable tournament state from a config schema.
 */
export function createTournamentState(config) {
  const stages = (config.stages || []).map((st, idx) => {
    const hasStatic = Array.isArray(st.models) && st.models.length > 0 && !st.modelsFromStages;
    const entrants = hasStatic
      ? ensureUniqueEntrantKeys(st.models.map((m) => normalizeEntrant(m, st.ruleset || config.ruleset)))
      : [];
    return {
      stageIndex: idx,
      stageId: st.stageId || `stage_${idx + 1}`,
      shortTitle: st.shortTitle || `阶段${idx + 1}`,
      title: st.title || `阶段 ${idx + 1}`,
      matches: Math.max(1, Number(st.matches) || 1),
      scheduledMatches: Math.max(1, Number(st.matches) || 1),
      firstTo: Math.max(1, Number(st.targetValue ?? st.firstTo) || config.targetValue || config.firstTo || 5),
      endMode: st.endMode || config.endMode || 'first_to',
      targetValue: Math.max(1, Number(st.targetValue ?? st.firstTo) || config.targetValue || config.firstTo || 5),
      roundScoring: st.roundScoring || config.roundScoring || 'survival',
      ruleset: st.ruleset || (config.ruleset === 'hybrid' ? 'classic' : config.ruleset) || 'classic',
      allowCrossGen: st.allowCrossGen ?? Boolean(config.allowCrossGen),
      seatOffset: Number(st.seatOffset) || 0,
      advanceTop: Number(st.advanceTop) || 1,
      bo2SuddenDeath: Boolean(st.bo2SuddenDeath),
      suddenDeathAdded: false,
      halftimeSwitch: Boolean(st.halftimeSwitch),
      kothBoutIndex: st.kothBoutIndex || null,
      kothChallenger: st.kothChallenger || null,
      models: st.models ? st.models.slice() : null,
      modelsFromStages: st.modelsFromStages ? st.modelsFromStages.slice() : null,
      extraModels: st.extraModels ? st.extraModels.slice() : null,
      entrants,
      advancementNotes: [],
      matchRecords: [],
      standings: entrants.length > 0 ? computeStandings(entrants, []) : [],
      status: idx === 0 ? 'active' : 'pending', // 'pending' | 'active' | 'completed'
    };
  });

  const state = {
    version: 1,
    tournamentId: `t_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
    createdAt: new Date().toISOString(),
    config: {
      ...config,
      mapSequence: (config.mapSequence || ['80']).slice(),
      powerupPool: (config.powerupPool || ['laser', 'frag', 'homing', 'shotgun']).slice(),
    },
    status: 'running', // 'running' | 'between_matches' | 'completed' | 'stopped'
    currentStageIndex: 0,
    currentMatchIndexInStage: 0,
    globalMatchCount: 0,
    stages,
    koth:
      config.formatId === 'F3_1v1_duels' && config.f3SubMode === 'koth'
        ? {
            initialDefender: config.kothConfig?.initialDefender || stages[0]?.entrants?.[0]?.modelKey || null,
            currentKing: config.kothConfig?.initialDefender || stages[0]?.entrants?.[0]?.modelKey || null,
            currentStreak: 0,
            initialDefenderStreak: 0,
            maxStreak: 0,
            maxStreakHolder: config.kothConfig?.initialDefender || null,
            dethronedBy: null,
            bouts: [],
          }
        : null,
    lastEventNote: null,
    completedAt: null,
  };

  return state;
}

/**
 * Get the descriptor for the match currently pointed to by `(currentStageIndex, currentMatchIndexInStage)`.
 */
export function getCurrentMatchPlan(state) {
  if (!state || state.status === 'completed' || state.status === 'stopped') return null;
  const stage = state.stages[state.currentStageIndex];
  if (!stage) return null;

  const isSuddenDeath =
    Boolean(stage.suddenDeathAdded) &&
    state.currentMatchIndexInStage === stage.matches - 1;
  const endMode = isSuddenDeath ? 'first_to' : stage.endMode || state.config.endMode || 'first_to';
  const targetValue = isSuddenDeath ? 3 : stage.targetValue || stage.firstTo;
  const firstTo = targetValue;
  const roundScoring = stage.roundScoring || state.config.roundScoring || 'survival';

  const baseShift = stage.seatOffset || 0;
  const rotationSteps = state.config.rotateSeats
    ? baseShift + state.currentMatchIndexInStage
    : baseShift;
  const rotatedEntrants = rotateEntrants(stage.entrants, rotationSteps);

  const globalMatchIdx = state.globalMatchCount;
  const seed = deriveMatchSeed(state.config.baseSeed, globalMatchIdx);
  const cell = resolveMatchMapCell(
    state.config,
    state.currentMatchIndexInStage,
    globalMatchIdx,
    seed
  );

  return {
    stageIndex: state.currentStageIndex,
    totalStages: state.stages.length,
    stageId: stage.stageId,
    stageTitle: stage.title,
    stageShortTitle: stage.shortTitle,
    matchIndexInStage: state.currentMatchIndexInStage,
    matchesInStage: stage.matches,
    globalMatchNumber: globalMatchIdx + 1,
    isSuddenDeath,
    halftimeSwitch: Boolean(stage.halftimeSwitch && state.currentMatchIndexInStage === 0),
    ruleset: stage.ruleset,
    allowCrossGen: Boolean(stage.allowCrossGen),
    powerupPool:
      stage.ruleset === 'powerup' ? (state.config.powerupPool || ['laser', 'frag', 'homing', 'shotgun']).slice() : [],
    firstTo,
    endMode,
    targetValue,
    roundScoring,
    seed,
    cell,
    rotationSteps: stage.entrants.length > 0 ? rotationSteps % stage.entrants.length : 0,
    entrants: rotatedEntrants,
  };
}

/**
 * Settle the current match result, update standings, check sudden death / stage advancement / completion.
 * Transitions state to `'between_matches'` (ready for Next Match / auto-advance) or `'completed'`.
 */
export function recordTournamentMatchResult(state, matchSummary) {
  if (!state || state.status === 'completed' || state.status === 'stopped') {
    return { settled: false, reason: 'not_active' };
  }
  const plan = getCurrentMatchPlan(state);
  if (!plan) return { settled: false, reason: 'no_plan' };

  const stage = state.stages[state.currentStageIndex];

  // Match players from matchSummary aligned with plan.entrants by seat index
  const rawPlayers = (matchSummary.players || []).map((p, idx) => {
    const ent = plan.entrants[idx] || {};
    const stats = p.stats || {};
    const sb = p.sandbox || {};
    const wkMap = stats.weaponKillsByType || {};
    const weaponKills =
      (wkMap.laser || 0) + (wkMap.frag || 0) + (wkMap.homing || 0) + (wkMap.shotgun || 0);
    return {
      key: ent.key || p.modelKey || p.name || `p${idx + 1}`,
      modelKey: ent.modelKey || p.modelKey || p.name || `p${idx + 1}`,
      id: ent.id || p.id || null,
      name: p.name || ent.modelKey || `p${idx + 1}`,
      label: ent.label || formatModelLabel(p.name || ent.modelKey),
      ruleset: ent.ruleset || p.ruleset || plan.ruleset,
      team: ent.team || null,
      seat: idx + 1,
      score: Number(p.score) || 0,
      kills: Number(stats.kills) || 0,
      deaths: Number(stats.deaths) || 0,
      suicides: Number(stats.suicides) || 0,
      weaponKills,
      calls: Number(sb.calls) || 0,
      avgTimeMs: Number(sb.avgTimeMs) || 0,
      isWinner: Boolean(matchSummary.winnerId && p.id === matchSummary.winnerId),
    };
  });

  const winnerEntry = rawPlayers.find((p) => p.isWinner);
  const scoredPlayers = scoreSingleMatch(
    rawPlayers,
    state.config.scoring,
    winnerEntry ? winnerEntry.key : null
  );

  const matchRecord = {
    globalMatchNumber: plan.globalMatchNumber,
    stageIndex: plan.stageIndex,
    stageId: plan.stageId,
    matchIndexInStage: plan.matchIndexInStage,
    seed: String(matchSummary.seed ?? plan.seed),
    cell: Number(matchSummary.env?.cell ?? plan.cell) || 80,
    firstTo: plan.firstTo,
    ruleset: plan.ruleset,
    isSuddenDeath: plan.isSuddenDeath,
    rotationSteps: plan.rotationSteps,
    roundsPlayed: Array.isArray(matchSummary.rounds) ? matchSummary.rounds.length : 0,
    winnerKey: scoredPlayers.find((p) => p.isMatchWinner)?.key || null,
    winnerLabel: scoredPlayers.find((p) => p.isMatchWinner)?.label || null,
    settledAt: new Date().toISOString(),
    players: scoredPlayers,
  };

  stage.matchRecords.push(matchRecord);
  stage.standings = computeStandings(stage.entrants, stage.matchRecords);

  const events = [];
  let stageCompleted = false;
  let suddenDeathTriggered = false;

  // Check if this was the last scheduled match of the stage
  const isEndOfStage = stage.matchRecords.length >= stage.matches;

  if (isEndOfStage) {
    // Check F3 BO2 sudden death condition: 1:1 match wins AND equal roundWins
    if (
      stage.bo2SuddenDeath &&
      !stage.suddenDeathAdded &&
      stage.standings.length === 2 &&
      stage.standings[0].matchWins === stage.standings[1].matchWins &&
      stage.standings[0].roundWins === stage.standings[1].roundWins
    ) {
      stage.matches += 1;
      stage.suddenDeathAdded = true;
      suddenDeathTriggered = true;
      events.push(`⚡ ${stage.shortTitle} 比分与小分完全打平，触发第 3 局突然死亡决胜局（抢 3）！`);
    } else {
      stage.status = 'completed';
      stageCompleted = true;

      // Update KOTH streak metadata if F3-B
      if (state.koth && stage.kothBoutIndex) {
        const boutWinner = stage.standings[0];
        const prevKing = state.koth.currentKing;
        const challenger = stage.kothChallenger;
        const defended = boutWinner && boutWinner.modelKey === prevKing;

        if (defended) {
          state.koth.currentStreak += 1;
          if (prevKing === state.koth.initialDefender && !state.koth.dethronedBy) {
            state.koth.initialDefenderStreak += 1;
          }
        } else if (boutWinner) {
          if (prevKing === state.koth.initialDefender && !state.koth.dethronedBy) {
            state.koth.dethronedBy = boutWinner.modelKey;
          }
          state.koth.currentKing = boutWinner.modelKey;
          state.koth.currentStreak = 1;
        }
        if (state.koth.currentStreak > state.koth.maxStreak) {
          state.koth.maxStreak = state.koth.currentStreak;
          state.koth.maxStreakHolder = state.koth.currentKing;
        }
        state.koth.bouts.push({
          boutIndex: stage.kothBoutIndex,
          defender: prevKing,
          challenger,
          winner: boutWinner?.modelKey || null,
          defended,
          streakAfter: state.koth.currentStreak,
        });
        events.push(
          defended
            ? `👑 擂主 ${formatModelLabel(prevKing)} 守擂成功（${state.koth.currentStreak} 连胜）！`
            : `⚔️ ${formatModelLabel(boutWinner?.modelKey)} 攻擂成功，终结 ${formatModelLabel(prevKing)}！`
        );
      }

      // Resolve any downstream stages whose dependencies are now satisfied
      for (let i = state.currentStageIndex + 1; i < state.stages.length; i++) {
        const nextSt = state.stages[i];
        if (nextSt.entrants.length === 0 && nextSt.modelsFromStages) {
          const allDepsDone = checkStageDependenciesDone(state, nextSt);
          if (allDepsDone) {
            const { entrants, notes } = resolveDynamicStageEntrants(state, nextSt);
            nextSt.entrants = entrants;
            nextSt.advancementNotes = notes;
            nextSt.standings = computeStandings(entrants, []);
            if (notes.length > 0) {
              events.push(`🎯 ${nextSt.shortTitle} 席位确定：${entrants.map((e) => e.label).join(' vs ')}`);
            }
          }
        }
      }
    }
  }

  // Determine whether tournament is completely finished
  const hasMoreInStage = !stageCompleted;
  const hasNextStage = state.currentStageIndex + 1 < state.stages.length;

  if (!hasMoreInStage && !hasNextStage) {
    state.status = 'completed';
    state.completedAt = new Date().toISOString();
    const overall = getOverallStandings(state);
    const champ = overall[0];
    if (champ) {
      events.push(`🏆 ${state.config.name} 圆满完赛！总冠军：${champ.label}`);
    }
  } else {
    state.status = 'between_matches';
  }

  state.lastEventNote = events.length > 0 ? events.join(' | ') : null;

  return {
    settled: true,
    matchRecord,
    stageCompleted,
    suddenDeathTriggered,
    tournamentCompleted: state.status === 'completed',
    events,
  };
}

function checkStageDependenciesDone(state, stage) {
  if (!Array.isArray(stage.modelsFromStages)) return true;
  const stageById = new Map(state.stages.map((s) => [s.stageId, s]));
  for (const ref of stage.modelsFromStages) {
    if (typeof ref !== 'string') continue;
    if (ref.startsWith('top_winners:')) {
      const ids = (ref.split(':')[1] || '').split(',').filter(Boolean);
      for (const id of ids) {
        const st = stageById.get(id);
        if (!st || st.status !== 'completed') return false;
      }
    } else if (ref.includes(':')) {
      const id = ref.split(':')[0];
      const st = stageById.get(id);
      if (!st || st.status !== 'completed') return false;
    }
  }
  return true;
}

/**
 * Advance state pointer from `'between_matches'` to the next match and return its plan.
 */
export function advanceToNextMatch(state) {
  if (!state || state.status !== 'between_matches') return null;

  const curStage = state.stages[state.currentStageIndex];
  state.globalMatchCount += 1;

  if (curStage.status !== 'completed' && state.currentMatchIndexInStage + 1 < curStage.matches) {
    state.currentMatchIndexInStage += 1;
    state.status = 'running';
    return getCurrentMatchPlan(state);
  }

  // Move to next stage
  const nextIdx = state.currentStageIndex + 1;
  if (nextIdx >= state.stages.length) {
    state.status = 'completed';
    state.completedAt = new Date().toISOString();
    return null;
  }

  const nextStage = state.stages[nextIdx];
  if (nextStage.entrants.length === 0) {
    const { entrants, notes } = resolveDynamicStageEntrants(state, nextStage);
    nextStage.entrants = entrants;
    nextStage.advancementNotes = notes;
    nextStage.standings = computeStandings(entrants, []);
  }
  nextStage.status = 'active';
  state.currentStageIndex = nextIdx;
  state.currentMatchIndexInStage = 0;
  state.status = 'running';
  return getCurrentMatchPlan(state);
}

/**
 * Roll back the most recently settled match (if in `between_matches`) so user can re-run it cleanly.
 */
export function rollbackLastMatchForRerun(state) {
  if (!state) return null;
  if (state.status === 'running') {
    return getCurrentMatchPlan(state);
  }
  if (state.status !== 'between_matches' && state.status !== 'completed') {
    return null;
  }

  const stage = state.stages[state.currentStageIndex];
  if (!stage || stage.matchRecords.length === 0) return null;

  const wasCompleted = stage.status === 'completed';
  stage.matchRecords.pop();
  stage.standings = computeStandings(stage.entrants, stage.matchRecords);
  stage.status = 'active';
  state.status = 'running';
  state.completedAt = null;

  // If sudden death had been triggered by that match, revert it
  if (stage.suddenDeathAdded && stage.matchRecords.length < stage.scheduledMatches) {
    stage.matches = stage.scheduledMatches;
    stage.suddenDeathAdded = false;
  }

  // If rolling back a completed stage, clear downstream pending stages that had auto-resolved
  if (wasCompleted) {
    for (let i = state.currentStageIndex + 1; i < state.stages.length; i++) {
      const ds = state.stages[i];
      if (ds.modelsFromStages && ds.matchRecords.length === 0) {
        ds.entrants = [];
        ds.standings = [];
        ds.advancementNotes = [];
        ds.status = 'pending';
      }
    }
    // Roll back KOTH bout if needed
    if (state.koth && state.koth.bouts.length > 0) {
      const lastBout = state.koth.bouts[state.koth.bouts.length - 1];
      if (lastBout.boutIndex === stage.kothBoutIndex) {
        state.koth.bouts.pop();
        recomputeKothState(state);
      }
    }
  }

  return getCurrentMatchPlan(state);
}

function recomputeKothState(state) {
  if (!state.koth) return;
  const initDef = state.koth.initialDefender;
  let curKing = initDef;
  let curStreak = 0;
  let initStreak = 0;
  let maxStreak = 0;
  let maxHolder = initDef;
  let dethronedBy = null;

  for (const b of state.koth.bouts) {
    if (b.winner === curKing) {
      curStreak += 1;
      if (curKing === initDef && !dethronedBy) initStreak += 1;
    } else if (b.winner) {
      if (curKing === initDef && !dethronedBy) dethronedBy = b.winner;
      curKing = b.winner;
      curStreak = 1;
    }
    if (curStreak > maxStreak) {
      maxStreak = curStreak;
      maxHolder = curKing;
    }
  }

  state.koth.currentKing = curKing;
  state.koth.currentStreak = curStreak;
  state.koth.initialDefenderStreak = initStreak;
  state.koth.maxStreak = maxStreak;
  state.koth.maxStreakHolder = maxHolder;
  state.koth.dethronedBy = dethronedBy;
}

/* ==================== Derived Views & Reports ==================== */

/**
 * Compute F5 Ironman unified standings across Classic V1 & PowerUp V2 halves.
 */
export function getIronmanStandings(state) {
  if (!state) return [];
  const allMatches = state.stages.flatMap((s) => s.matchRecords || []);
  const baseEntrants = (state.stages[0]?.entrants || []).map((e) => ({
    ...e,
    key: e.modelKey,
  }));
  return computeStandings(baseEntrants, allMatches, { byModelKey: true });
}

/**
 * Compute F4 Cross-Gen Faction scoreboard (V1 vs V2) + Individual MVP.
 */
export function getF4CrossGenSummary(state) {
  if (!state || state.config?.formatId !== 'F4_cross_gen_clash') return null;
  const stage = state.stages[0];
  if (!stage) return null;

  const standings = stage.standings || [];
  const factions = {
    V1: { team: 'V1', label: '⚔️ V1 纯枪法阵营', points: 0, roundWins: 0, kills: 0, matchWins: 0, members: [] },
    V2: { team: 'V2', label: '⚡ V2 道具阵营', points: 0, roundWins: 0, kills: 0, matchWins: 0, members: [] },
  };

  for (const r of standings) {
    const t = r.team === 'V1' ? factions.V1 : r.team === 'V2' ? factions.V2 : null;
    if (!t) continue;
    t.points = Math.round((t.points + (r.points || 0)) * 100) / 100;
    t.roundWins += r.roundWins || 0;
    t.kills += r.kills || 0;
    t.matchWins += r.matchWins || 0;
    t.members.push(r.label);
  }

  const mvp = standings.length > 0 ? standings[0] : null;
  const weaponKing =
    standings.slice().sort((a, b) => (b.weaponKills || 0) - (a.weaponKills || 0) || (b.kills || 0) - (a.kills || 0))[0] ||
    null;

  let leader = 'TIE';
  if (factions.V1.points > factions.V2.points) leader = 'V1';
  else if (factions.V2.points > factions.V1.points) leader = 'V2';
  else if (factions.V1.roundWins > factions.V2.roundWins) leader = 'V1';
  else if (factions.V2.roundWins > factions.V1.roundWins) leader = 'V2';

  return {
    v1: factions.V1,
    v2: factions.V2,
    leader,
    mvp,
    weaponKing,
  };
}

/**
 * Return the primary standings table for display (shared leaderboard for F5, else current/final stage).
 */
export function getOverallStandings(state, stageIndex = null) {
  if (!state) return [];
  if (state.config?.sharedLeaderboard) {
    return getIronmanStandings(state);
  }
  const idx = stageIndex != null ? stageIndex : state.currentStageIndex;
  const stage = state.stages[idx] || state.stages[state.stages.length - 1];
  return stage?.standings || [];
}

/**
 * Build complete JSON report for export.
 */
export function buildTournamentExportReport(state) {
  if (!state) return null;
  const totalMatchesPlayed = state.stages.reduce((acc, s) => acc + (s.matchRecords?.length || 0), 0);
  const overall = getOverallStandings(state, state.stages.length - 1);

  return {
    schemaVersion: 'tank_tournament_report_v1',
    exportedAt: new Date().toISOString(),
    tournamentId: state.tournamentId,
    createdAt: state.createdAt,
    completedAt: state.completedAt,
    status: state.status,
    config: state.config,
    summary: {
      totalStages: state.stages.length,
      totalMatchesPlayed,
      champion: state.status === 'completed' && overall[0] ? overall[0] : null,
      f4CrossGen: getF4CrossGenSummary(state),
      f5IronmanStandings: state.config?.sharedLeaderboard ? getIronmanStandings(state) : null,
      f3Koth: state.koth || null,
    },
    stages: state.stages.map((s) => ({
      stageId: s.stageId,
      title: s.title,
      ruleset: s.ruleset,
      status: s.status,
      matchesScheduled: s.scheduledMatches,
      matchesPlayed: s.matchRecords.length,
      suddenDeathAdded: s.suddenDeathAdded,
      advancementNotes: s.advancementNotes,
      standings: s.standings,
      matches: s.matchRecords,
    })),
  };
}
