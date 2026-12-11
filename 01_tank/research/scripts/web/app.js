/**
 * Tank Trouble AI Arena — Pure AI Benchmark Visualizer & Interactive Simulation Workbench
 * Zero-build native ES Module importing directly from ../engine/*.js
 */

import {
  TankTroubleMatch,
  PHYSICS_CONSTANTS,
  COLOR_META,
  DEFAULT_POWERUP_CONFIG,
  VALID_POWERUP_TYPES,
} from '../engine/physics.js';
import { createSandbox } from '../engine/sandbox.js';
import { TankSfxEngine } from './sfx.js';
import {
  TOURNAMENT_STORAGE_KEY,
  FORMAT_META,
  DUAL_VERSION_MODELS,
  ALL_STANDARD_MODELS,
  formatModelLabel,
  buildFormatConfig,
  createTournamentState,
  getCurrentMatchPlan,
  recordTournamentMatchResult,
  advanceToNextMatch,
  rollbackLastMatchForRerun,
  getF4CrossGenSummary,
  getIronmanStandings,
  getOverallStandings,
  buildTournamentExportReport,
} from './tournament.js';
import { renderBracketBoardHtml } from './bracket_ui.js';

const TIER_GROUPS = [
  { key: 'top', label: '👑 顶级模型' },
  { key: 'flagship', label: '⭐ 旗舰模型' },
  { key: 'standard', label: '🔹 普通模型' },
  { key: 'china', label: '🇨🇳 国产模型' },
  { key: 'doubao', label: '🫘 豆包家族（国产）' },
  { key: 'baseline', label: '🧪 基准测试' },
  { key: 'custom', label: '📂 自定义导入' },
];

const POWERUP_META = Object.freeze({
  laser: { id: 'laser', emoji: '⚡', icon: '🔫', name: '反射激光', short: '激光', color: '#22d3ee', accent: '#f43f5e' },
  frag: { id: 'frag', emoji: '💣', icon: '💣', name: '子母破片弹', short: '破片', color: '#f97316', accent: '#fef08a' },
  homing: { id: 'homing', emoji: '🎯', icon: '🎯', name: '追踪导弹', short: '追踪', color: '#f43f5e', accent: '#fecdd3' },
  shotgun: { id: 'shotgun', emoji: '💥', icon: '💥', name: '五连散弹', short: '散弹', color: '#eab308', accent: '#fef9c3' },
  shield: { id: 'shield', emoji: '🛡️', icon: '🛡️', name: '一次性护盾', short: '护盾', color: '#38bdf8', accent: '#e0f2fe' },
});

const BUILTIN_AIS = [
  // === Classic V1 ===
  // 顶级模型
  { id: 'claude_fable_5_2_4p', modelKey: 'claude_fable_5_2', name: 'claude_fable_5_2_4p', tier: 'top', ruleset: 'classic', url: '../ais/claude_fable_5_2_4p.js', optional: true },
  { id: 'gpt_6_2_astra_4p', modelKey: 'gpt_6_2_astra', name: 'gpt_6_2_astra_4p', tier: 'top', ruleset: 'classic', url: '../ais/gpt_6_2_astra_4p.js', optional: true },
  { id: 'gemini_4_carbon_4p', modelKey: 'gemini_4_carbon', name: 'gemini_4_carbon_4p', tier: 'top', ruleset: 'classic', url: '../ais/gemini_4_carbon_4p.js', optional: true },
  // 旗舰模型
  { id: 'claude_opus_5_5_high_4p', modelKey: 'claude_opus_5_5_high', name: 'claude_opus_5_5_high_4p', tier: 'flagship', ruleset: 'classic', url: '../ais/claude_opus_5_5_high_4p.js', optional: true },
  { id: 'gpt_6_2_sol_4p', modelKey: 'gpt_6_2_sol', name: 'gpt_6_2_sol_4p', tier: 'flagship', ruleset: 'classic', url: '../ais/gpt_6_2_sol_4p.js', optional: true },
  { id: 'gemini_4_neon_4p', modelKey: 'gemini_4_neon', name: 'gemini_4_neon_4p', tier: 'flagship', ruleset: 'classic', url: '../ais/gemini_4_neon_4p.js', optional: true },
  // 普通模型
  { id: 'claude_sonnet_5_5_4p', modelKey: 'claude_sonnet_5_5', name: 'claude_sonnet_5_5_4p', tier: 'standard', ruleset: 'classic', url: '../ais/claude_sonnet_5_5_4p.js', optional: true },
  { id: 'gpt_6_1_terra_4p', modelKey: 'gpt_6_1_terra', name: 'gpt_6_1_terra_4p', tier: 'standard', ruleset: 'classic', url: '../ais/gpt_6_1_terra_4p.js', optional: true },
  { id: 'gemini_4_hydrogen_4p', modelKey: 'gemini_4_hydrogen', name: 'gemini_4_hydrogen_4p', tier: 'standard', ruleset: 'classic', url: '../ais/gemini_4_hydrogen_4p.js', optional: true },
  // 国产模型
  { id: 'ds_v4_pro_4p', modelKey: 'ds_v4_pro', name: 'ds_v4_pro_4p', tier: 'china', ruleset: 'classic', url: '../ais/ds_v4_pro_4p.js', optional: true },
  { id: 'ds_flash_4p', modelKey: 'ds_flash', name: 'ds_flash_4p', tier: 'china', ruleset: 'classic', url: '../ais/ds_flash_4p.js', optional: true },
  { id: 'glm_5_3_4p', modelKey: 'glm_5_3', name: 'glm_5_3_4p', tier: 'china', ruleset: 'classic', url: '../ais/glm_5_3_4p.js', optional: true },
  { id: 'kimi_k3_4p', modelKey: 'kimi_k3', name: 'kimi_k3_4p', tier: 'china', ruleset: 'classic', url: '../ais/kimi_k3_4p.js', optional: true },
  { id: 'qwen_3_8_max_4p', modelKey: 'qwen_3_8_max', name: 'qwen_3_8_max_4p', tier: 'china', ruleset: 'classic', url: '../ais/qwen_3_8_max_4p.js', optional: true },
  { id: 'minimax_m3_4p', modelKey: 'minimax_m3', name: 'minimax_m3_4p', tier: 'china', ruleset: 'classic', url: '../ais/minimax_m3_4p.js', optional: true },
  // 豆包家族（国产）
  { id: 'doubao_seed_evolving_4p', modelKey: 'doubao_seed_evolving', name: 'doubao_seed_evolving_4p', tier: 'doubao', ruleset: 'classic', url: '../ais/doubao_seed_evolving_4p.js', optional: true },
  { id: 'doubao_seed_2_1_pro_4p', modelKey: 'doubao_seed_2_1_pro', name: 'doubao_seed_2_1_pro_4p', tier: 'doubao', ruleset: 'classic', url: '../ais/doubao_seed_2_1_pro_4p.js', optional: true },
  { id: 'doubao_seed_2_1_turbo_4p', modelKey: 'doubao_seed_2_1_turbo', name: 'doubao_seed_2_1_turbo_4p', tier: 'doubao', ruleset: 'classic', url: '../ais/doubao_seed_2_1_turbo_4p.js', optional: true },
  { id: 'doubao_seed_2_1_lite_4p', modelKey: 'doubao_seed_2_1_lite', name: 'doubao_seed_2_1_lite_4p', tier: 'doubao', ruleset: 'classic', url: '../ais/doubao_seed_2_1_lite_4p.js', optional: true },

  // === PowerUp V2 (optional: silently skipped until generated) ===
  // 顶级模型
  { id: 'claude_fable_5_2_4p_pu', modelKey: 'claude_fable_5_2', name: 'claude_fable_5_2_4p_pu', tier: 'top', ruleset: 'powerup', url: '../ais_powerup/claude_fable_5_2_4p_pu.js', optional: true },
  { id: 'gpt_6_2_astra_4p_pu', modelKey: 'gpt_6_2_astra', name: 'gpt_6_2_astra_4p_pu', tier: 'top', ruleset: 'powerup', url: '../ais_powerup/gpt_6_2_astra_4p_pu.js', optional: true },
  { id: 'gemini_4_carbon_4p_pu', modelKey: 'gemini_4_carbon', name: 'gemini_4_carbon_4p_pu', tier: 'top', ruleset: 'powerup', url: '../ais_powerup/gemini_4_carbon_4p_pu.js', optional: true },
  // 旗舰模型
  { id: 'claude_opus_5_5_high_4p_pu', modelKey: 'claude_opus_5_5_high', name: 'claude_opus_5_5_high_4p_pu', tier: 'flagship', ruleset: 'powerup', url: '../ais_powerup/claude_opus_5_5_high_4p_pu.js', optional: true },
  { id: 'gpt_6_2_sol_4p_pu', modelKey: 'gpt_6_2_sol', name: 'gpt_6_2_sol_4p_pu', tier: 'flagship', ruleset: 'powerup', url: '../ais_powerup/gpt_6_2_sol_4p_pu.js', optional: true },
  { id: 'gemini_4_neon_4p_pu', modelKey: 'gemini_4_neon', name: 'gemini_4_neon_4p_pu', tier: 'flagship', ruleset: 'powerup', url: '../ais_powerup/gemini_4_neon_4p_pu.js', optional: true },
  // 普通模型
  { id: 'claude_sonnet_5_5_4p_pu', modelKey: 'claude_sonnet_5_5', name: 'claude_sonnet_5_5_4p_pu', tier: 'standard', ruleset: 'powerup', url: '../ais_powerup/claude_sonnet_5_5_4p_pu.js', optional: true },
  { id: 'gpt_6_1_terra_4p_pu', modelKey: 'gpt_6_1_terra', name: 'gpt_6_1_terra_4p_pu', tier: 'standard', ruleset: 'powerup', url: '../ais_powerup/gpt_6_1_terra_4p_pu.js', optional: true },
  { id: 'gemini_4_hydrogen_4p_pu', modelKey: 'gemini_4_hydrogen', name: 'gemini_4_hydrogen_4p_pu', tier: 'standard', ruleset: 'powerup', url: '../ais_powerup/gemini_4_hydrogen_4p_pu.js', optional: true },
  // 国产模型
  { id: 'ds_v4_pro_4p_pu', modelKey: 'ds_v4_pro', name: 'ds_v4_pro_4p_pu', tier: 'china', ruleset: 'powerup', url: '../ais_powerup/ds_v4_pro_4p_pu.js', optional: true },
  { id: 'ds_flash_4p_pu', modelKey: 'ds_flash', name: 'ds_flash_4p_pu', tier: 'china', ruleset: 'powerup', url: '../ais_powerup/ds_flash_4p_pu.js', optional: true },
  { id: 'glm_5_3_4p_pu', modelKey: 'glm_5_3', name: 'glm_5_3_4p_pu', tier: 'china', ruleset: 'powerup', url: '../ais_powerup/glm_5_3_4p_pu.js', optional: true },
  { id: 'kimi_k3_4p_pu', modelKey: 'kimi_k3', name: 'kimi_k3_4p_pu', tier: 'china', ruleset: 'powerup', url: '../ais_powerup/kimi_k3_4p_pu.js', optional: true },
  { id: 'qwen_3_8_max_4p_pu', modelKey: 'qwen_3_8_max', name: 'qwen_3_8_max_4p_pu', tier: 'china', ruleset: 'powerup', url: '../ais_powerup/qwen_3_8_max_4p_pu.js', optional: true },
  { id: 'minimax_m3_4p_pu', modelKey: 'minimax_m3', name: 'minimax_m3_4p_pu', tier: 'china', ruleset: 'powerup', url: '../ais_powerup/minimax_m3_4p_pu.js', optional: true },
  // 豆包家族（国产）
  { id: 'doubao_seed_evolving_4p_pu', modelKey: 'doubao_seed_evolving', name: 'doubao_seed_evolving_4p_pu', tier: 'doubao', ruleset: 'powerup', url: '../ais_powerup/doubao_seed_evolving_4p_pu.js', optional: true },
  { id: 'doubao_seed_2_1_pro_4p_pu', modelKey: 'doubao_seed_2_1_pro', name: 'doubao_seed_2_1_pro_4p_pu', tier: 'doubao', ruleset: 'powerup', url: '../ais_powerup/doubao_seed_2_1_pro_4p_pu.js', optional: true },
  { id: 'doubao_seed_2_1_turbo_4p_pu', modelKey: 'doubao_seed_2_1_turbo', name: 'doubao_seed_2_1_turbo_4p_pu', tier: 'doubao', ruleset: 'powerup', url: '../ais_powerup/doubao_seed_2_1_turbo_4p_pu.js', optional: true },
  { id: 'doubao_seed_2_1_lite_4p_pu', modelKey: 'doubao_seed_2_1_lite', name: 'doubao_seed_2_1_lite_4p_pu', tier: 'doubao', ruleset: 'powerup', url: '../ais_powerup/doubao_seed_2_1_lite_4p_pu.js', optional: true },

  // === 基准测试 ===
  { id: 'baseline_chaser', modelKey: 'baseline_chaser', name: 'baseline_chaser', tier: 'baseline', ruleset: 'any', url: '../ais/baseline_chaser.js' },
  { id: 'baseline_patrol', modelKey: 'baseline_patrol', name: 'baseline_patrol', tier: 'baseline', ruleset: 'any', url: '../ais/baseline_patrol.js' },
  { id: 'baseline_pu_collector', modelKey: 'baseline_pu_collector', name: 'baseline_pu_collector', tier: 'baseline', ruleset: 'powerup', url: '../ais_powerup/baseline_pu_collector.js', optional: true },
];

const LEDGER_STORAGE_KEY = 'tank_trouble_ai_ledger_v1';

// Friendly short labels for broadcast HUD & canvas tags (select options preserve exact filenames)
function formatHudName(rawName) {
  const s = String(rawName || '');
  if (/claude_fable/i.test(s)) return 'Claude Fable';
  if (/claude_opus/i.test(s)) return 'Claude Opus';
  if (/claude_sonnet/i.test(s)) return 'Claude Sonnet';
  if (/gpt_6_2_astra/i.test(s)) return 'GPT Astra';
  if (/gpt_6_2_sol/i.test(s)) return 'GPT Sol';
  if (/gpt_6_1_terra/i.test(s)) return 'GPT Terra';
  if (/gemini_4_carbon/i.test(s)) return 'Gemini Carbon';
  if (/gemini_4_neon/i.test(s)) return 'Gemini Neon';
  if (/gemini_4_hydrogen/i.test(s)) return 'Gemini Hydro';
  if (/ds_v4_pro/i.test(s)) return 'DS V4 Pro';
  if (/ds_flash|deepseek_flash/i.test(s)) return 'DS Flash';
  if (/glm_5_3/i.test(s)) return 'GLM 5.3';
  if (/kimi_k3/i.test(s)) return 'Kimi K3';
  if (/qwen_3_8/i.test(s)) return 'Qwen 3.8';
  if (/minimax_m3/i.test(s)) return 'MiniMax M3';
  if (/doubao_seed_evolving/i.test(s)) return 'Doubao Evo';
  if (/doubao_seed_2_1_turbo/i.test(s)) return 'Doubao Turbo';
  if (/doubao_seed_2_1_lite/i.test(s)) return 'Doubao Lite';
  if (/doubao/i.test(s)) return 'Doubao 2.1';
  if (/baseline_pu_collector|pu_collector/i.test(s)) return '道具基准';
  if (/baseline_chaser/i.test(s)) return '追击基准';
  if (/baseline_patrol/i.test(s)) return '巡逻基准';
  return s.length > 12 ? s.slice(0, 11) + '…' : s;
}

function formatCanvasTag(rawName) {
  const s = String(rawName || '');
  if (/fable/i.test(s)) return 'Fable';
  if (/opus/i.test(s)) return 'Opus';
  if (/sonnet/i.test(s)) return 'Sonnet';
  if (/astra/i.test(s)) return 'Astra';
  if (/sol/i.test(s)) return 'Sol';
  if (/terra/i.test(s)) return 'Terra';
  if (/carbon/i.test(s)) return 'Carbon';
  if (/neon/i.test(s)) return 'Neon';
  if (/hydrogen/i.test(s)) return 'Hydro';
  if (/ds_v4_pro/i.test(s)) return 'DS-Pro';
  if (/ds_flash|deepseek_flash/i.test(s)) return 'DS-F';
  if (/glm/i.test(s)) return 'GLM';
  if (/kimi/i.test(s)) return 'Kimi';
  if (/qwen/i.test(s)) return 'Qwen';
  if (/minimax/i.test(s)) return 'MiniM';
  if (/doubao_seed_evolving/i.test(s)) return 'DB-Evo';
  if (/doubao_seed_2_1_turbo/i.test(s)) return 'DB-Trb';
  if (/doubao_seed_2_1_lite/i.test(s)) return 'DB-Lt';
  if (/doubao/i.test(s)) return 'Doubao';
  if (/pu_collector/i.test(s)) return 'PU-Base';
  if (/chaser/i.test(s)) return 'Chaser';
  if (/patrol/i.test(s)) return 'Patrol';
  return s.slice(0, 6);
}

function lightenHex(hex, ratio = 0.48) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || ''));
  if (!m) return hex || '#cbd5e1';
  const num = parseInt(m[1], 16);
  const r = Math.min(255, Math.round(((num >> 16) & 255) + (255 - ((num >> 16) & 255)) * ratio));
  const g = Math.min(255, Math.round(((num >> 8) & 255) + (255 - ((num >> 8) & 255)) * ratio));
  const b = Math.min(255, Math.round((num & 255) + (255 - (num & 255)) * ratio));
  return `#${((1 << 24) | (r << 16) | (g << 8) | b).toString(16).slice(1)}`;
}

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

// Pure AI registry (no human entries in comparison)
const aiRegistry = new Map();

// UI DOM refs
const canvas = document.getElementById('arena-canvas');
const ctx = canvas.getContext('2d');
const bannerEl = document.getElementById('round-banner');
const killToastEl = document.getElementById('kill-toast');

const pillEls = [1, 2, 3, 4].map((i) => document.getElementById(`pill-p${i}`));
const hudAliveDots = [1, 2, 3, 4].map((i) => document.getElementById(`hud-p${i}-alive`));
const hudNames = [1, 2, 3, 4].map((i) => document.getElementById(`hud-p${i}-name`));
const hudScores = [1, 2, 3, 4].map((i) => document.getElementById(`hud-p${i}-score`));
const hudRound = document.getElementById('hud-round');
const hudFrame = document.getElementById('hud-frame');
const hudFirstTo = document.getElementById('hud-first-to');
const hudEndChip = document.getElementById('hud-end-chip');
const hudTimeLeft = document.getElementById('hud-time-left');
const hudTimerFill = document.getElementById('hud-timer-fill');

const selAiCount = document.getElementById('sel-ai-count');
const selPlayers = [1, 2, 3, 4].map((i) => document.getElementById(`sel-p${i}`));
const colorPickers = [1, 2, 3, 4].map((i) => document.getElementById(`col-p${i}`));
const selMap = document.getElementById('sel-map');
const inpSeed = document.getElementById('inp-seed');
const inpFirstTo = document.getElementById('inp-first-to');
const lblFreeTarget = document.getElementById('lbl-free-target');
const selFreeEndMode = document.getElementById('sel-free-end-mode');
const selFreeRoundScoring = document.getElementById('sel-free-round-scoring');
const chkDebug = document.getElementById('chk-debug');
const chkLabels = document.getElementById('chk-labels');
const chkBigLabels = document.getElementById('chk-big-labels');
const displayParams = new URLSearchParams(window.location.search);
let bigLabelsMode = displayParams.get('bigLabels') === '1';
if (chkBigLabels) {
  chkBigLabels.checked = bigLabelsMode;
  chkBigLabels.addEventListener('change', () => {
    bigLabelsMode = chkBigLabels.checked;
    if (typeof render === 'function') render();
  });
}
window.__setBigLabels = (flag) => {
  bigLabelsMode = Boolean(flag);
  if (chkBigLabels) chkBigLabels.checked = bigLabelsMode;
  if (typeof render === 'function') render();
};

const themeRoot = document.documentElement;
const btnThemeToggle = document.getElementById('btn-theme-toggle');
const btnFsTheme = document.getElementById('btn-fs-theme');
const THEME_STORAGE_KEY = 'tank_arena_theme';

function isTheme(theme) {
  return theme === 'dark' || theme === 'light';
}

function getInitialTheme() {
  const requested = displayParams.get('theme');
  if (isTheme(requested)) return requested;
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    if (isTheme(saved)) return saved;
  } catch {
    // Storage may be unavailable in private or embedded contexts.
  }
  return 'dark';
}

function setTheme(theme, persist = true) {
  if (!isTheme(theme)) return;
  themeRoot.dataset.theme = theme;
  if (persist) {
    try {
      localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // The toggle still works for the current page.
    }
  }

  const nextLabel = theme === 'dark' ? '浅色' : '深色';
  const icon = theme === 'dark' ? '☀' : '☾';
  const action = `切换到${nextLabel}主题`;
  for (const button of [btnThemeToggle, btnFsTheme]) {
    button.title = `${action} (T)`;
    button.setAttribute('aria-label', action);
    button.textContent = button === btnFsTheme ? icon : `${icon} ${nextLabel}`;
  }
}

function toggleTheme() {
  setTheme(themeRoot.dataset.theme === 'dark' ? 'light' : 'dark');
}

setTheme(getInitialTheme(), false);
btnThemeToggle.addEventListener('click', toggleTheme);
btnFsTheme.addEventListener('click', toggleTheme);
window.__setTheme = (theme) => setTheme(theme);
window.__getTheme = () => themeRoot.dataset.theme;

const btnToggleSidebar = document.getElementById('btn-toggle-sidebar');
const SIDEBAR_STORAGE_KEY = 'tank_arena_sidebar_collapsed';

function setSidebarCollapsed(collapsed, persist = true) {
  const next = Boolean(collapsed);
  document.body.classList.toggle('sidebar-collapsed', next);
  if (persist) {
    try {
      localStorage.setItem(SIDEBAR_STORAGE_KEY, next ? '1' : '0');
    } catch {
      // Ignore storage failures in restricted contexts.
    }
  }
  if (btnToggleSidebar) {
    btnToggleSidebar.textContent = next ? '◫ 展开侧栏' : '◫ 收起侧栏';
    btnToggleSidebar.title = next
      ? '展开右侧配置栏 (快捷键 S)'
      : '收起右侧配置栏，让战场占据全宽 (快捷键 S)';
  }
  requestAnimationFrame(() => {
    window.dispatchEvent(new Event('resize'));
    if (typeof render === 'function') render();
  });
}

function toggleSidebar() {
  setSidebarCollapsed(!document.body.classList.contains('sidebar-collapsed'));
}

(() => {
  const param = displayParams.get('hideSidebar') || displayParams.get('compact');
  let initial = param === '1';
  if (param == null) {
    try {
      initial = localStorage.getItem(SIDEBAR_STORAGE_KEY) === '1';
    } catch {
      initial = false;
    }
  }
  setSidebarCollapsed(initial, false);
})();
if (btnToggleSidebar) btnToggleSidebar.addEventListener('click', toggleSidebar);
window.__setSidebarCollapsed = (flag) => setSidebarCollapsed(flag);

const cardEls = [1, 2, 3, 4].map((i) => document.getElementById(`card-p${i}`));
const cardScores = [1, 2, 3, 4].map((i) => document.getElementById(`card-score-p${i}`));
const barEls = [1, 2, 3, 4].map((i) => document.getElementById(`bar-p${i}`));
const statsEls = [1, 2, 3, 4].map((i) => document.getElementById(`stats-p${i}`));
const playerTagEls = [1, 2, 3, 4].map((i) => document.getElementById(`tag-p${i}`));
const verBadges = [1, 2, 3, 4].map((i) => document.getElementById(`ver-p${i}`));
const weaponBars = [1, 2, 3, 4].map((i) => document.getElementById(`weapon-p${i}`));
const eventLogEl = document.getElementById('event-log');
const btnSidebarLedger = document.getElementById('btn-sidebar-ledger');

// Sidebar Mode Tabs & Tournament Center DOM refs
const tabFreeConfig = document.getElementById('tab-free-config');
const tabTournamentCenter = document.getElementById('tab-tournament-center');
const tTabLiveDot = document.getElementById('t-tab-live-dot');
const configDetailsEl = document.getElementById('config-details');
const tournamentSetupCard = document.getElementById('tournament-setup-card');
const tournamentLiveCard = document.getElementById('tournament-live-card');
const tFormatGrid = document.getElementById('t-format-grid');
const tFormatDesc = document.getElementById('t-format-desc');
const tFormatSpecific = document.getElementById('t-format-specific');
const tRoundsPerStageInp = document.getElementById('t-rounds-per-stage');
const tTotalRoundsBadge = document.getElementById('t-total-rounds-badge');
const tScoringSel = document.getElementById('t-scoring');
const lblTSeriesScoring = document.getElementById('lbl-t-series-scoring');
const tEndModeSel = document.getElementById('t-end-mode');
const tTargetValueInp = document.getElementById('t-target-value');
const lblTTargetValue = document.getElementById('lbl-t-target-value');
const tRoundScoringSel = document.getElementById('t-round-scoring');
const tMapModeSel = document.getElementById('t-map-mode');
const tPuPoolSel = document.getElementById('t-pu-pool');
const tPuPoolField = document.getElementById('t-pu-pool-field');
const tBaseSeedInp = document.getElementById('t-base-seed');
const btnTRandSeed = document.getElementById('btn-t-rand-seed');
const chkTRotate = document.getElementById('chk-t-rotate');
const chkTAuto = document.getElementById('chk-t-auto');
const btnTStart = document.getElementById('btn-t-start');
const btnTDefaults = document.getElementById('btn-t-defaults');
const btnTToggleSetup = document.getElementById('btn-t-toggle-setup');
const tLiveStatusEl = document.getElementById('t-live-status');
const tLiveTitleEl = document.getElementById('t-live-title');
const tLiveMetaEl = document.getElementById('t-live-meta');
const tStagePillsEl = document.getElementById('t-stage-pills');
const tBracketPanelEl = document.getElementById('t-bracket-panel');
const tSpecialBannerEl = document.getElementById('t-special-banner');
const tStandingsWrapEl = document.getElementById('t-standings-wrap');
const btnTNext = document.getElementById('btn-t-next');
const btnTRerun = document.getElementById('btn-t-rerun');
const btnTExport = document.getElementById('btn-t-export');
const btnTStop = document.getElementById('btn-t-stop');
const btnTReset = document.getElementById('btn-t-reset');
const chkTLiveAuto = document.getElementById('chk-t-live-auto');
const tLiveNoteEl = document.getElementById('t-live-note');

// NBA Playoff-Style Bracket & Finale Modal refs
const btnOpenBracket = document.getElementById('btn-open-bracket');
const btnTLiveBracket = document.getElementById('btn-t-live-bracket');
const btnTPreviewBracket = document.getElementById('btn-t-preview-bracket');
const bracketModal = document.getElementById('bracket-modal');
const bracketBackdrop = document.getElementById('bracket-backdrop');
const bracketModePill = document.getElementById('bracket-mode-pill');
const bracketModalTitle = document.getElementById('bracket-modal-title');
const bracketModalMeta = document.getElementById('bracket-modal-meta');
const bracketModalBody = document.getElementById('bracket-modal-body');
const bracketFooterHint = document.getElementById('bracket-footer-hint');
const btnBracketClose = document.getElementById('btn-bracket-close');
const btnBracketDismiss = document.getElementById('btn-bracket-dismiss');
const btnBracketStart = document.getElementById('btn-bracket-start');
const btnBracketNext = document.getElementById('btn-bracket-next');
const btnBracketExport = document.getElementById('btn-bracket-export');
const btnBracketRematch = document.getElementById('btn-bracket-rematch');

// Ruleset & PowerUp UI refs
const rulesetBadge = document.getElementById('ruleset-badge');
const btnRulesetClassic = document.getElementById('btn-ruleset-classic');
const btnRulesetPowerup = document.getElementById('btn-ruleset-powerup');
const powerupPoolGroup = document.getElementById('powerup-pool-group');
const puCheckboxes = Array.from(document.querySelectorAll('#powerup-pool-group input[type="checkbox"]'));
const chkCrossGen = document.getElementById('chk-cross-gen');
const ledgerTabsEl = document.getElementById('ledger-tabs');

const btnPlay = document.getElementById('btn-play');
const btnStep1 = document.getElementById('btn-step1');
const btnStep4 = document.getElementById('btn-step4');
const btnNextRound = document.getElementById('btn-next-round');
const btnRestart = document.getElementById('btn-restart');
const btnSeedPrev = document.getElementById('btn-seed-prev');
const btnSeedNext = document.getElementById('btn-seed-next');
const btnRandSeed = document.getElementById('btn-rand-seed');
const btnExport = document.getElementById('btn-export');
const btnClearLog = document.getElementById('btn-clear-log');
const inpLoadAi = document.getElementById('inp-load-ai');
const btnSfxMute = document.getElementById('btn-sfx-mute');
const inpSfxVol = document.getElementById('inp-sfx-vol');

// Fullscreen Stage refs
const arenaStage = document.getElementById('arena-stage');
const btnFullscreen = document.getElementById('btn-fullscreen');
const btnFsPlay = document.getElementById('btn-fs-play');
const btnFsToggleStats = document.getElementById('btn-fs-toggle-stats');
const btnFsExit = document.getElementById('btn-fs-exit');
const fsPillsEl = document.getElementById('fs-pills');
const fsRoundLabel = document.getElementById('fs-round-label');
const fsTimerFill = document.getElementById('fs-timer-fill');
const fsTimeLeft = document.getElementById('fs-time-left');

// Hidden Scoreboard Drawer refs
const btnLedger = document.getElementById('btn-ledger');
const ledgerCountBadge = document.getElementById('ledger-count-badge');
const ledgerDrawer = document.getElementById('ledger-drawer');
const ledgerBackdrop = document.getElementById('ledger-backdrop');
const ledgerMetaSummary = document.getElementById('ledger-meta-summary');
const ledgerStandingsWrap = document.getElementById('ledger-standings-wrap');
const ledgerLiveMatch = document.getElementById('ledger-live-match');
const ledgerMatchList = document.getElementById('ledger-match-list');
const chkAutoRecord = document.getElementById('chk-auto-record');
const btnRecordNow = document.getElementById('btn-record-now');
const btnLedgerExport = document.getElementById('btn-ledger-export');
const btnLedgerReset = document.getElementById('btn-ledger-reset');
const btnLedgerClose = document.getElementById('btn-ledger-close');
const btnToggleLiveDetail = document.getElementById('btn-toggle-live-detail');
const btnExpandAllMatches = document.getElementById('btn-expand-all-matches');

// Modal refs
const modal = document.getElementById('code-modal');
const modalTitle = document.getElementById('modal-title');
const modalAiName = document.getElementById('modal-ai-name');
const modalCode = document.getElementById('modal-code');
const modalError = document.getElementById('modal-error');
let modalEditingSlot = null;

// Per-slot user custom color overrides (null = auto brand color)
const customSlotColors = [null, null, null, null];

// Web Audio SFX + Timestamped Audio Event Log (for MP4 recorder muxing)
const sfx = new TankSfxEngine({ arenaWidth: PHYSICS_CONSTANTS.WIDTH, volume: 0.7 });
const audioLog = {
  events: [],
  moveSamples: [],
  lastMoveSampleWallMs: 0,
};
window.__tankAudioLog = audioLog;
window.__getMatchSummary = () => (match ? match.getMatchSummary() : null);
window.__getArenaRect = () => {
  const r = canvas.getBoundingClientRect();
  return { x: Math.round(r.left), y: Math.round(r.top), width: Math.round(r.width), height: Math.round(r.height) };
};

// Session Scoreboard Ledger (persisted in localStorage)
let ledger = loadLedger();
let currentMatchRecorded = false;
let liveDetailExpanded = false;
let expandedMatchIds = new Set();
let ledgerFilterTab = 'classic'; // 'all' | 'classic' | 'powerup'

// Dual-mode Ruleset state
let activeRuleset = 'classic'; // 'classic' | 'powerup'
let allowCrossGen = false;

function normalizeMatchRecord(m) {
  if (!m || typeof m !== 'object') return m;
  return {
    ...m,
    ruleset: m.ruleset === 'powerup' ? 'powerup' : 'classic',
    powerupPool: Array.isArray(m.powerupPool) ? m.powerupPool : [],
    crossGen: Boolean(m.crossGen),
  };
}

function loadLedger() {
  try {
    const raw = localStorage.getItem(LEDGER_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && Array.isArray(parsed.matches)) {
        return { matches: parsed.matches.map(normalizeMatchRecord) };
      }
    }
  } catch {}
  return { matches: [] };
}

function saveLedger() {
  try {
    localStorage.setItem(LEDGER_STORAGE_KEY, JSON.stringify(ledger));
  } catch {}
}

// Simulation & visual FX state
let match = null;
let activePlayerMeta = []; // [{ shortName, canvasTag, ruleset, isCompatV1 }]
let playing = false;
let isArenaFullscreen = false;
let fsShowStats = true;
let speed = 1;
let accumulator = 0;
let lastRafTime = 0;
let autoNextRoundTimer = 0;
let explosions = [];
let muzzleFlashes = [];
let bounceSparks = [];
let fragShockwaves = [];
let shieldShatters = [];
let laserSparks = [];
let bulletTrails = new Map();
let killToastTimer = null;

function getAiCount() {
  const n = parseInt(selAiCount?.value, 10);
  return Math.max(1, Math.min(4, Number.isFinite(n) ? n : 2));
}

function getMazeCell() {
  const val = String(selMap?.value || '80');
  if (val === 'wide') return 80;
  if (val === 'narrow') return 40;
  const n = parseInt(val, 10);
  return Number.isFinite(n) && n >= 20 ? n : 80;
}

function syncAiCountLayout() {
  const count = getAiCount();
  document.body.dataset.aiCount = String(count);
}

function logAudioEvent(ev) {
  audioLog.events.push({ ...ev, wallMs: Date.now() });
}

function logMoveSample(intensity) {
  const now = Date.now();
  if (now - audioLog.lastMoveSampleWallMs >= 50) {
    audioLog.lastMoveSampleWallMs = now;
    audioLog.moveSamples.push({ wallMs: now, v: Number(intensity.toFixed(3)) });
  }
}

function computeTankMotionIntensity() {
  if (!match || match.roundOver || match.matchOver) return 0;
  let sum = 0;
  let aliveCount = 0;
  const vmax = match.env?.vmax || 2.4;
  for (const t of match.tanks) {
    if (!t.alive) continue;
    aliveCount += 1;
    const spd = Math.hypot(t.vx || 0, t.vy || 0);
    const velRatio = Math.min(1, spd / vmax);
    const throttleBoost = t.lastAction && (t.lastAction.forward || t.lastAction.backward) ? 0.18 : 0;
    const turnBoost = t.lastAction && (t.lastAction.left || t.lastAction.right) ? 0.08 : 0;
    sum += Math.min(1, velRatio + throttleBoost + turnBoost);
  }
  if (aliveCount === 0) return 0;
  return Math.min(1, (sum / aliveCount) * (0.7 + 0.15 * Math.min(aliveCount, 4)));
}

function syncPlayerColors() {
  if (!match) return;
  const rootStyle = document.documentElement.style;
  for (let i = 0; i < match.players.length; i++) {
    const color = match.players[i].color;
    const meta = COLOR_META[color.toLowerCase()];
    const tagColor = meta ? meta.tagColor : lightenHex(color, 0.5);
    rootStyle.setProperty(`--p${i + 1}`, color);
    rootStyle.setProperty(`--p${i + 1}-tag`, tagColor);
    if (colorPickers[i]) colorPickers[i].value = color;
    if (playerTagEls[i]) {
      playerTagEls[i].textContent = meta ? `AI ${i + 1} · ${meta.label}` : `AI ${i + 1}`;
    }
  }
}

function applyLiveSlotColor(slotIdx, hexColor) {
  customSlotColors[slotIdx] = hexColor;
  if (match && match.players[slotIdx]) {
    match.players[slotIdx].color = hexColor;
    if (match.tanks[slotIdx]) match.tanks[slotIdx].color = hexColor;
    syncPlayerColors();
    render();
    if (!ledgerDrawer.classList.contains('hidden')) renderLedgerDrawer();
  }
}

function showKillToast(text) {
  if (!killToastEl) return;
  killToastEl.textContent = text;
  killToastEl.classList.remove('hidden');
  if (killToastTimer) clearTimeout(killToastTimer);
  killToastTimer = setTimeout(() => {
    killToastEl.classList.add('hidden');
  }, 2200);
}

// Keyboard shortcuts (pure AI control ergonomics)
window.addEventListener('keydown', (e) => {
  if (e.code === 'Escape') {
    if (bracketModal && !bracketModal.classList.contains('hidden')) {
      closeBracketModal();
      return;
    }
    if (!ledgerDrawer.classList.contains('hidden')) {
      closeLedgerDrawer();
      return;
    }
    if (!modal.classList.contains('hidden')) {
      modal.classList.add('hidden');
      return;
    }
    if (isArenaFullscreen) {
      exitArenaFullscreen();
      return;
    }
  }
  if (
    document.activeElement &&
    ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)
  ) {
    return;
  }
  if (e.repeat) return;
  if (e.code === 'Space') {
    e.preventDefault();
    btnPlay.click();
  } else if (e.code === 'KeyR') {
    btnRestart.click();
  } else if (e.code === 'KeyN') {
    btnNextRound.click();
  } else if (e.code === 'KeyM' && btnSfxMute) {
    btnSfxMute.click();
  } else if (e.code === 'KeyL') {
    toggleLedgerDrawer();
  } else if (e.code === 'KeyB') {
    toggleBracketModal();
  } else if (e.code === 'KeyF') {
    toggleArenaFullscreen();
  } else if (e.code === 'KeyT' && !e.ctrlKey && !e.altKey && !e.metaKey) {
    toggleTheme();
  } else if (e.code === 'KeyS' && !e.ctrlKey && !e.altKey && !e.metaKey) {
    toggleSidebar();
  } else if (e.code === 'KeyH' && isArenaFullscreen) {
    setFsShowStats(!fsShowStats);
  } else if (e.code === 'Period') {
    btnStep1.click();
  } else if (e.code === 'BracketRight') {
    btnStep4.click();
  }
});

function setFsShowStats(show) {
  fsShowStats = Boolean(show);
  document.body.classList.toggle('fs-hide-stats', !fsShowStats);
  if (btnFsToggleStats) {
    btnFsToggleStats.textContent = fsShowStats ? '📊 隐藏战绩' : '📊 显示战绩';
  }
}

function enterArenaFullscreen() {
  isArenaFullscreen = true;
  document.body.classList.add('arena-fullscreen');
  setFsShowStats(fsShowStats);
  if (btnFullscreen) btnFullscreen.textContent = '⛶ 退出全屏';
  if (arenaStage && typeof arenaStage.requestFullscreen === 'function' && !document.fullscreenElement) {
    arenaStage.requestFullscreen().catch(() => {
      // Fallback gracefully to CSS full-viewport theater mode
    });
  }
  updateHUD();
  render();
}

function exitArenaFullscreen() {
  isArenaFullscreen = false;
  document.body.classList.remove('arena-fullscreen');
  if (btnFullscreen) btnFullscreen.textContent = '⛶ 全屏';
  if (document.fullscreenElement && typeof document.exitFullscreen === 'function') {
    document.exitFullscreen().catch(() => {});
  }
  updateHUD();
  render();
}

function toggleArenaFullscreen() {
  if (isArenaFullscreen) exitArenaFullscreen();
  else enterArenaFullscreen();
}

document.addEventListener('fullscreenchange', () => {
  if (!document.fullscreenElement && isArenaFullscreen) {
    isArenaFullscreen = false;
    document.body.classList.remove('arena-fullscreen');
    if (btnFullscreen) btnFullscreen.textContent = '⛶ 全屏';
  }
});

// Setup crisp responsive HiDPI canvas scaling with strict 3:2 uniform scale
let lastCanvasScale = 0;
function setupCanvasHiDPI() {
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  const cssScale = rect.width > 0 ? rect.width / PHYSICS_CONSTANTS.WIDTH : 1;
  const scale = Math.min(3.5, Math.max(dpr, cssScale * dpr));
  if (Math.abs(scale - lastCanvasScale) < 0.05 && canvas.width > 0) return;
  lastCanvasScale = scale;
  canvas.width = Math.round(PHYSICS_CONSTANTS.WIDTH * scale);
  canvas.height = Math.round(PHYSICS_CONSTANTS.HEIGHT * scale);
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  if (match && typeof render === 'function') render();
}
setupCanvasHiDPI();
if (typeof ResizeObserver !== 'undefined') {
  const arenaRo = new ResizeObserver(() => {
    setupCanvasHiDPI();
  });
  arenaRo.observe(canvas);
}
window.addEventListener('resize', setupCanvasHiDPI);

function addLog(text, cls = '') {
  const li = document.createElement('li');
  if (cls) li.className = cls;
  li.textContent = text;
  eventLogEl.prepend(li);
  while (eventLogEl.children.length > 80) {
    eventLogEl.removeChild(eventLogEl.lastChild);
  }
}

function getSelectedPowerupPool() {
  const pool = [];
  for (const cb of puCheckboxes) {
    if (cb.checked && VALID_POWERUP_TYPES.includes(cb.value)) {
      pool.push(cb.value);
    }
  }
  return pool.length > 0 ? pool : DEFAULT_POWERUP_CONFIG.pool.slice();
}

function setSelectedPowerupPool(poolList) {
  const valid = new Set(
    (poolList || [])
      .map((s) => String(s || '').trim().toLowerCase())
      .filter((k) => VALID_POWERUP_TYPES.includes(k))
  );
  if (valid.size === 0) {
    DEFAULT_POWERUP_CONFIG.pool.forEach((k) => valid.add(k));
  }
  for (const cb of puCheckboxes) {
    cb.checked = valid.has(cb.value);
    cb.closest('.pu-chip')?.classList.toggle('active', cb.checked);
  }
}

function updateRulesetUI() {
  const isPu = activeRuleset === 'powerup';
  document.body.dataset.ruleset = activeRuleset;
  btnRulesetClassic?.classList.toggle('active', !isPu);
  btnRulesetPowerup?.classList.toggle('active', isPu);
  powerupPoolGroup?.classList.toggle('hidden', !isPu);
  if (chkCrossGen) chkCrossGen.checked = allowCrossGen;
  if (rulesetBadge) {
    rulesetBadge.textContent = isPu ? '60Hz · 15Hz AI · ⚡道具战' : '60Hz · 15Hz AI · 经典无道具';
    rulesetBadge.classList.toggle('powerup-active', isPu);
  }
  for (const cb of puCheckboxes) {
    cb.closest('.pu-chip')?.classList.toggle('active', cb.checked);
  }
}

function pickBestId(...candidates) {
  for (const id of candidates) {
    if (aiRegistry.has(id)) return id;
  }
  return 'baseline_chaser';
}

function pickModelForRuleset(modelKey, targetRuleset, fallbackModelKeys = []) {
  const keys = [modelKey, ...fallbackModelKeys].filter(Boolean);
  // 1. Try exact ruleset match
  for (const key of keys) {
    for (const entry of aiRegistry.values()) {
      if (entry.modelKey === key && entry.ruleset === targetRuleset) {
        return entry.id;
      }
    }
  }
  // 2. If powerup mode has no V2 for this model, try baseline_pu_collector only if key itself is baseline
  if (targetRuleset === 'powerup' && (modelKey === 'baseline_chaser' || modelKey === 'baseline_pu_collector')) {
    if (aiRegistry.has('baseline_pu_collector')) return 'baseline_pu_collector';
  }
  // 3. Fallback to universal or classic version (compat V1 run)
  for (const key of keys) {
    for (const entry of aiRegistry.values()) {
      if (entry.modelKey === key && (entry.ruleset === 'any' || entry.ruleset === 'classic')) {
        return entry.id;
      }
    }
  }
  return targetRuleset === 'powerup' && aiRegistry.has('baseline_pu_collector')
    ? 'baseline_pu_collector'
    : pickBestId('baseline_chaser', 'baseline_patrol');
}

function mapSlotToRuleset(currentId, targetRuleset, crossGen, usedIds = new Set()) {
  const cur = aiRegistry.get(currentId);
  if (!cur) {
    const fallback =
      targetRuleset === 'powerup' && aiRegistry.has('baseline_pu_collector')
        ? 'baseline_pu_collector'
        : 'baseline_chaser';
    return { id: fallback, status: 'default' };
  }

  // Already matches target ruleset
  if (cur.ruleset === targetRuleset) {
    return { id: cur.id, status: 'matched' };
  }

  // Priority 1: Exact same modelKey in targetRuleset
  if (cur.modelKey) {
    for (const entry of aiRegistry.values()) {
      if (entry.modelKey === cur.modelKey && entry.ruleset === targetRuleset) {
        return { id: entry.id, status: 'matched', fromName: cur.name, toName: entry.name };
      }
    }
  }

  // Priority 2: Baseline mapping & universal scripts (ruleset === 'any')
  if (targetRuleset === 'powerup' && cur.modelKey === 'baseline_chaser' && aiRegistry.has('baseline_pu_collector')) {
    return { id: 'baseline_pu_collector', status: 'matched', fromName: cur.name, toName: 'baseline_pu_collector' };
  }
  if (targetRuleset === 'classic' && cur.modelKey === 'baseline_pu_collector' && aiRegistry.has('baseline_chaser')) {
    return { id: 'baseline_chaser', status: 'matched', fromName: cur.name, toName: 'baseline_chaser' };
  }
  if (cur.ruleset === 'any') {
    return { id: cur.id, status: 'universal' };
  }

  // Priority 3: Cross-gen allowed -> keep as-is
  if (crossGen) {
    return { id: cur.id, status: 'cross_gen' };
  }

  // Priority 4: Same-tier fallback in targetRuleset
  const sameTierCandidates = Array.from(aiRegistry.values()).filter(
    (e) => e.tier === cur.tier && e.ruleset === targetRuleset
  );
  if (sameTierCandidates.length > 0) {
    const unused = sameTierCandidates.find((e) => !usedIds.has(e.id));
    const chosen = unused || sameTierCandidates[0];
    return { id: chosen.id, status: 'tier_fallback', fromName: cur.name, toName: chosen.name };
  }

  // Priority 5: Smooth degradation — keep original V1 script in compat mode (if switching to powerup)
  // or fall back to classic equivalent/baseline when switching to classic
  if (targetRuleset === 'powerup') {
    return { id: cur.id, status: 'v1_compat', fromName: cur.name };
  }
  const classicFallback = pickBestId('ds_v4_pro_4p', 'baseline_chaser');
  return { id: classicFallback, status: 'fallback', fromName: cur.name, toName: classicFallback };
}

function getDefaultSlotIds(ruleset) {
  if (ruleset === 'powerup') {
    const v2Models = Array.from(aiRegistry.values()).filter(
      (e) => e.ruleset === 'powerup' && e.tier !== 'baseline'
    );
    if (v2Models.length >= 2) {
      return [
        pickModelForRuleset('ds_v4_pro', 'powerup', ['claude_fable_5_2', 'baseline_pu_collector']),
        pickModelForRuleset('gemini_4_neon', 'powerup', ['gemini_4_carbon', 'baseline_pu_collector']),
        pickModelForRuleset('claude_opus_5_5_high', 'powerup', ['claude_fable_5_2', 'baseline_pu_collector']),
        pickModelForRuleset('gpt_6_2_sol', 'powerup', ['gpt_6_2_astra', 'baseline_pu_collector']),
      ];
    }
    const basePu = aiRegistry.has('baseline_pu_collector') ? 'baseline_pu_collector' : 'baseline_chaser';
    return [basePu, basePu, basePu, basePu];
  }
  return [
    pickBestId('ds_v4_pro_4p', 'ds_flash_4p', 'baseline_chaser'),
    pickBestId('gemini_4_neon_4p', 'gemini_4_carbon_4p', 'baseline_patrol'),
    pickBestId('claude_opus_5_5_high_4p', 'claude_fable_5_2_4p', 'baseline_chaser'),
    pickBestId('gpt_6_2_sol_4p', 'gpt_6_2_astra_4p', 'baseline_patrol'),
  ];
}

function setSpeed(newSpeed) {
  speed = Number(newSpeed) || 1;
  document.querySelectorAll('.btn-speed').forEach((b) => {
    b.classList.toggle('active', Number(b.dataset.speed) === speed);
  });
  document.querySelectorAll('.t-spd-btn').forEach((b) => {
    b.classList.toggle('active', Number(b.dataset.tSpeed) === speed);
  });
  accumulator = 0;
}

function populateSelects(keepSelection = true, forcedKeepIds = []) {
  const defaults = getDefaultSlotIds(activeRuleset);
  const prev = selPlayers.map((sel, idx) => (keepSelection && sel?.value ? sel.value : defaults[idx]));
  const forcedSet = new Set(forcedKeepIds.filter((id) => aiRegistry.has(id)));
  const allEntries = Array.from(aiRegistry.values());

  for (const sel of selPlayers) {
    if (!sel) continue;
    sel.innerHTML = '';

    if (allowCrossGen) {
      // Cross-gen mode: show V2 groups first, then V1 groups, then universal/custom
      const sections = [
        { ruleset: 'powerup', prefix: '⚡ V2 · ', tag: ' [V2]' },
        { ruleset: 'classic', prefix: '⚔️ V1 · ', tag: ' [V1]' },
      ];
      for (const sec of sections) {
        for (const grp of TIER_GROUPS) {
          const members = allEntries.filter(
            (e) => (e.tier || 'custom') === grp.key && e.ruleset === sec.ruleset
          );
          if (members.length === 0) continue;
          const og = document.createElement('optgroup');
          og.label = `${sec.prefix}${grp.label}`;
          for (const entry of members) {
            const opt = document.createElement('option');
            opt.value = entry.id;
            opt.textContent = `${entry.name}${sec.tag}`;
            og.appendChild(opt);
          }
          sel.appendChild(og);
        }
      }
      // Universal ('any') entries
      const anyMembers = allEntries.filter((e) => e.ruleset === 'any');
      if (anyMembers.length > 0) {
        const og = document.createElement('optgroup');
        og.label = '🌐 通用 · 🧪 基准测试';
        for (const entry of anyMembers) {
          const opt = document.createElement('option');
          opt.value = entry.id;
          opt.textContent = `${entry.name} [通用]`;
          og.appendChild(opt);
        }
        sel.appendChild(og);
      }
    } else {
      // Normal single-ruleset mode: exact entry.name labels for clean UI & record_match.mjs compatibility
      const allowed = allEntries.filter(
        (e) => e.ruleset === activeRuleset || e.ruleset === 'any'
      );
      for (const grp of TIER_GROUPS) {
        const members = allowed.filter((e) => (e.tier || 'custom') === grp.key);
        if (members.length === 0) continue;
        const og = document.createElement('optgroup');
        og.label = grp.label;
        for (const entry of members) {
          const opt = document.createElement('option');
          opt.value = entry.id;
          opt.textContent = entry.name;
          og.appendChild(opt);
        }
        sel.appendChild(og);
      }

      // Include any V1-compat retained scripts if needed
      const compatMembers = allEntries.filter(
        (e) => forcedSet.has(e.id) && e.ruleset !== activeRuleset && e.ruleset !== 'any'
      );
      if (compatMembers.length > 0) {
        const og = document.createElement('optgroup');
        og.label = '⚠ V1 兼容运行（待生成 V2）';
        for (const entry of compatMembers) {
          const opt = document.createElement('option');
          opt.value = entry.id;
          opt.textContent = entry.name;
          og.appendChild(opt);
        }
        sel.appendChild(og);
      }
    }
  }

  selPlayers.forEach((sel, idx) => {
    if (!sel) return;
    const validValues = new Set(Array.from(sel.options).map((o) => o.value));
    if (validValues.has(prev[idx])) {
      sel.value = prev[idx];
    } else if (validValues.has(defaults[idx])) {
      sel.value = defaults[idx];
    } else if (sel.options.length > 0) {
      sel.value = sel.options[0].value;
    }
  });
}

function setRuleset(newRuleset, { autoMap = true, rebuild = true } = {}) {
  const target = newRuleset === 'powerup' ? 'powerup' : 'classic';
  const changed = target !== activeRuleset;
  activeRuleset = target;
  ledgerFilterTab = target;
  updateRulesetUI();

  const mappedIds = [];
  const forcedKeepIds = [];
  const logNotices = [];
  const usedIds = new Set();

  if (autoMap) {
    const slotCount = getAiCount();
    for (let i = 0; i < 4; i++) {
      const curId = selPlayers[i]?.value;
      const res = mapSlotToRuleset(curId, target, allowCrossGen, usedIds);
      mappedIds[i] = res.id;
      usedIds.add(res.id);
      if (res.status === 'v1_compat') {
        forcedKeepIds.push(res.id);
        if (i < slotCount) {
          logNotices.push(`AI ${i + 1} (${formatHudName(res.fromName)}) 暂无 V2 脚本，已挂 ⚠ V1 兼容运行`);
        }
      } else if (res.status === 'tier_fallback' && i < slotCount) {
        logNotices.push(`AI ${i + 1} (${formatHudName(res.fromName)}) 回退至同梯队 ${formatHudName(res.toName)}`);
      }
    }
    populateSelects(false, forcedKeepIds);
    for (let i = 0; i < 4; i++) {
      if (selPlayers[i] && mappedIds[i]) {
        const hasOpt = Array.from(selPlayers[i].options).some((o) => o.value === mappedIds[i]);
        if (hasOpt) selPlayers[i].value = mappedIds[i];
      }
    }
  } else {
    populateSelects(true);
  }

  if (rebuild) {
    playing = false;
    updatePlayButton();
    createNewMatch();
    if (changed) {
      for (const msg of logNotices) {
        addLog(`[赛制切换] ${msg}`, 'round');
      }
    }
  }
}

function updateSlotVersionBadges() {
  for (let i = 0; i < 4; i++) {
    const badge = verBadges[i];
    if (!badge) continue;
    const entry = aiRegistry.get(selPlayers[i]?.value);
    if (!entry) {
      badge.textContent = 'V1';
      badge.className = 'ver-badge v1';
      continue;
    }
    const isCompat = activeRuleset === 'powerup' && entry.ruleset === 'classic' && !allowCrossGen;
    if (isCompat) {
      badge.textContent = '⚠ V1 兼容';
      badge.className = 'ver-badge compat';
      badge.title = '该模型尚未生成 V2 道具脚本，当前以 V1 经典逻辑兼容运行';
    } else if (entry.ruleset === 'powerup') {
      badge.textContent = 'V2';
      badge.className = 'ver-badge v2';
      badge.title = 'PowerUp V2 道具赛道算法';
    } else if (entry.ruleset === 'any') {
      badge.textContent = '通用';
      badge.className = 'ver-badge any';
      badge.title = '通用基准脚本';
    } else {
      badge.textContent = 'V1';
      badge.className = 'ver-badge v1';
      badge.title = 'Classic V1 经典赛道算法';
    }
  }
}

function buildSandboxFromEntry(entry) {
  return createSandbox({
    name: entry.name,
    source: entry.source,
    timeoutMs: 50,
    maxTimeouts: 3,
    useVm: false,
  });
}

function createNewMatch() {
  syncAiCountLayout();
  updateRulesetUI();
  updateSlotVersionBadges();
  const slotCount = getAiCount();
  const activeEntries = [];
  for (let i = 0; i < slotCount; i++) {
    const entry = aiRegistry.get(selPlayers[i]?.value);
    if (!entry) return;
    activeEntries.push(entry);
  }

  const cell = getMazeCell();
  const wide = cell >= 60;
  const targetValue = Math.max(1, parseInt(inpFirstTo.value, 10) || 8);
  const endMode = selFreeEndMode?.value === 'fixed_rounds' ? 'fixed_rounds' : 'first_to';
  const roundScoring = selFreeRoundScoring?.value === 'combat' ? 'combat' : 'survival';
  const seed = inpSeed.value.trim() || '20261129';
  const isPowerup = activeRuleset === 'powerup';
  const pool = isPowerup ? getSelectedPowerupPool() : [];

  activePlayerMeta = activeEntries.map((entry) => ({
    shortName: formatHudName(entry.name),
    canvasTag: formatCanvasTag(entry.name),
    ruleset: entry.ruleset || 'classic',
    isCompatV1: isPowerup && entry.ruleset === 'classic' && !allowCrossGen,
  }));

  const players = activeEntries.map((entry, idx) => ({
    id: `p${idx + 1}`,
    name: entry.name,
    color: customSlotColors[idx] || undefined,
    sandbox: buildSandboxFromEntry(entry),
  }));

  match = new TankTroubleMatch({
    players,
    env: { cell, wide },
    powerups: isPowerup ? { enabled: true, pool } : { enabled: false },
    firstTo: targetValue,
    endMode,
    targetValue,
    roundScoring,
    seed,
  });

  currentMatchRecorded = false;
  explosions = [];
  muzzleFlashes = [];
  bounceSparks = [];
  fragShockwaves = [];
  shieldShatters = [];
  laserSparks = [];
  bulletTrails.clear();
  autoNextRoundTimer = 0;
  sfx.stopEngine();
  audioLog.events.length = 0;
  audioLog.moveSamples.length = 0;
  audioLog.lastMoveSampleWallMs = 0;
  syncPlayerColors();
  bannerEl.classList.add('hidden');
  if (killToastEl) killToastEl.classList.add('hidden');
  eventLogEl.innerHTML = '';

  const rosterLabel = activePlayerMeta.map((m) => m.shortName).join(' vs ');
  const cols = Math.floor(match.width / cell);
  const rows = Math.floor(match.height / cell);
  const modeInfo = isPowerup
    ? `⚡道具战 [${pool.map((k) => POWERUP_META[k]?.short || k).join('/')}]`
    : '⚔️经典无道具';
  addLog(
    `[开局 ${slotCount}P · ${modeInfo}] ${rosterLabel} | 迷宫 ${cell}px (${cols}×${rows}) | Seed=${match.baseSeed}`,
    'round'
  );

  players.forEach((p, idx) => {
    if (p.sandbox.stats.compileError) {
      addLog(`[编译错误] AI ${idx + 1} ${p.name}: ${p.sandbox.stats.compileError}`, 'error');
    }
  });

  updateHUD();
  render();
  if (!ledgerDrawer.classList.contains('hidden')) renderLedgerDrawer();
}

/* ==================== Hidden Scoreboard Ledger ==================== */
function sumWeaponMap(obj) {
  if (!obj || typeof obj !== 'object') return 0;
  return (obj.laser || 0) + (obj.frag || 0) + (obj.homing || 0) + (obj.shotgun || 0);
}

function isCurrentRosterCrossGen() {
  const rulesets = new Set(
    activePlayerMeta.map((m) => m.ruleset).filter((r) => r === 'classic' || r === 'powerup')
  );
  return rulesets.size > 1;
}

function buildMatchSnapshot(isManual = false) {
  if (!match) return null;
  const summary = match.getMatchSummary();
  const winnerObj = summary.players.find((p) => p.id === summary.winnerId);
  const totalFrames = (summary.rounds || []).reduce((acc, r) => acc + (r.frames || 0), 0);
  const isPu = Boolean(match.powerupsCfg?.enabled);
  return {
    recordId: `m_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
    recordedAt: new Date().toLocaleTimeString('zh-CN', { hour12: false }),
    manual: isManual,
    completed: Boolean(match.matchOver),
    ruleset: isPu ? 'powerup' : 'classic',
    powerupPool: isPu ? (match.powerupsCfg?.pool || []).slice() : [],
    crossGen: isCurrentRosterCrossGen(),
    aiCount: summary.players.length,
    cell: summary.env?.cell || 80,
    cols: Math.floor((match.width || 720) / (summary.env?.cell || 80)),
    rows: Math.floor((match.height || 480) / (summary.env?.cell || 80)),
    seed: summary.seed ?? match.baseSeed,
    firstTo: summary.firstTo,
    roundsPlayed: (summary.rounds || []).length,
    totalFrames,
    winnerId: summary.winnerId,
    winnerName: winnerObj ? winnerObj.name : null,
    players: summary.players.map((p, idx) => ({
      id: p.id,
      seat: idx + 1,
      name: p.name,
      shortName: formatHudName(p.name),
      ruleset: activePlayerMeta[idx]?.ruleset || 'classic',
      color: match.players[idx]?.color || '#64748b',
      score: p.score,
      stats: { ...p.stats },
      sandbox: { ...(p.sandbox || {}) },
    })),
    rounds: (summary.rounds || []).map((r) => ({
      round: r.round,
      winnerId: r.winnerId,
      winnerName: r.winnerId ? (summary.players.find((p) => p.id === r.winnerId)?.name || r.winnerId) : null,
      reason: r.reason,
      frames: r.frames,
    })),
  };
}

function getFilteredLedgerMatches(tab = ledgerFilterTab) {
  if (tab === 'all') return ledger.matches;
  return ledger.matches.filter((m) => (m.ruleset === 'powerup' ? 'powerup' : 'classic') === tab);
}

function recordMatchToLedger(isManual = false) {
  const snap = buildMatchSnapshot(isManual);
  if (!snap) return false;
  if (snap.roundsPlayed === 0 && snap.players.every((p) => p.score === 0 && p.stats.kills === 0)) {
    return false;
  }
  ledger.matches.unshift(snap);
  saveLedger();
  updateLedgerBadge();
  if (!ledgerDrawer.classList.contains('hidden')) renderLedgerDrawer();
  return true;
}

function computeAggregatedStandings(matchesList = getFilteredLedgerMatches()) {
  const map = new Map();
  let totalRounds = 0;
  for (const m of matchesList) {
    totalRounds += m.roundsPlayed || 0;
    for (const p of m.players) {
      if (!map.has(p.name)) {
        map.set(p.name, {
          name: p.name,
          shortName: formatHudName(p.name),
          color: p.color,
          matches: 0,
          matchesWon: 0,
          points: 0,
          roundsPlayed: 0,
          kills: 0,
          bankShots: 0,
          deaths: 0,
          suicides: 0,
          shots: 0,
          hitsEnemy: 0,
          pickups: 0,
          weaponKills: 0,
          shieldBlocks: 0,
          calls: 0,
          totalMs: 0,
        });
      }
      const row = map.get(p.name);
      row.color = p.color;
      row.matches += 1;
      if (m.winnerId && p.id === m.winnerId) row.matchesWon += 1;
      row.points += p.score || 0;
      row.roundsPlayed += p.stats?.roundsPlayed || m.roundsPlayed || 0;
      row.kills += p.stats?.kills || 0;
      row.bankShots += p.stats?.bankShotKills || 0;
      row.deaths += p.stats?.deaths || 0;
      row.suicides += p.stats?.suicides || 0;
      row.shots += p.stats?.shotsFired || 0;
      row.hitsEnemy += p.stats?.hitsEnemy || 0;
      row.pickups += p.stats?.pickupsCollected || 0;
      row.weaponKills += sumWeaponMap(p.stats?.weaponKillsByType);
      row.shieldBlocks += p.stats?.shieldBlocks || 0;
      const calls = p.sandbox?.calls || 0;
      row.calls += calls;
      row.totalMs += (p.sandbox?.avgTimeMs || 0) * calls;
    }
  }
  const rows = Array.from(map.values()).sort(
    (a, b) => b.matchesWon - a.matchesWon || b.points - a.points || b.kills - a.kills
  );
  return { rows, totalMatches: matchesList.length, totalRounds };
}

function renderPlayerDetailTable(players, showPowerups = false) {
  let html = `<div class="table-wrap"><table class="data-table">
    <thead><tr>
      <th>席位</th><th>AI 算法</th><th>得分</th><th>击杀(折射)</th>${showPowerups ? '<th>拾取/技杀</th>' : ''}<th>自杀</th><th>命中率</th><th>开火</th><th>空弹%</th><th>移动px</th><th>均/峰ms</th><th>TO/E</th>
    </tr></thead><tbody>`;
  for (const p of players) {
    const s = p.stats || {};
    const sb = p.sandbox || {};
    const hitRate = s.shotsFired > 0 ? ((s.hitsEnemy / s.shotsFired) * 100).toFixed(1) + '%' : '0.0%';
    const emptyPct = s.aliveFrames > 0 ? ((s.emptyAmmoFrames / s.aliveFrames) * 100).toFixed(0) + '%' : '0%';
    const avgMs = (sb.avgTimeMs || 0).toFixed(2);
    const maxMs = (sb.maxTimeMs || 0).toFixed(1);
    const puCell = showPowerups
      ? `<td>${s.pickupsCollected || 0} / ${sumWeaponMap(s.weaponKillsByType)}</td>`
      : '';
    html += `<tr>
      <td>AI ${p.seat}</td>
      <td><span class="dot-inline" style="background:${escapeHtml(p.color)}"></span>${escapeHtml(p.shortName)}</td>
      <td><strong>${p.score}</strong></td>
      <td>${s.kills || 0}(${s.bankShotKills || 0})</td>
      ${puCell}
      <td>${s.suicides || 0}</td>
      <td>${hitRate}</td>
      <td>${s.shotsFired || 0}</td>
      <td>${emptyPct}</td>
      <td>${Math.round(s.distanceMoved || 0)}</td>
      <td>${avgMs} / ${maxMs}</td>
      <td>${sb.timeoutCount || 0}/${sb.errorCount || 0}</td>
    </tr>`;
  }
  html += '</tbody></table></div>';
  return html;
}

function renderRoundChips(rounds) {
  if (!rounds || rounds.length === 0) {
    return '<div class="empty-hint">暂无已完成回合</div>';
  }
  const reasonTxt = { elimination: '击毁', mutual_kill: '同归', timeout: '超时' };
  let html = '<div class="round-chips">';
  for (const r of rounds) {
    const sec = ((r.frames || 0) / PHYSICS_CONSTANTS.FPS).toFixed(1);
    const winLabel = r.winnerName ? formatHudName(r.winnerName) : '平局';
    const cls = r.winnerName ? 'round-chip' : 'round-chip draw';
    html += `<span class="${cls}">R${r.round} · ${escapeHtml(winLabel)} (${reasonTxt[r.reason] || r.reason}, ${sec}s)</span>`;
  }
  html += '</div>';
  return html;
}

function updateLedgerBadge() {
  if (ledgerCountBadge) ledgerCountBadge.textContent = String(ledger.matches.length);
}

function renderLedgerDrawer() {
  const filteredMatches = getFilteredLedgerMatches(ledgerFilterTab);
  const classicCount = getFilteredLedgerMatches('classic').length;
  const powerupCount = getFilteredLedgerMatches('powerup').length;
  const showPuCols = ledgerFilterTab === 'powerup' || (ledgerFilterTab === 'all' && powerupCount > 0);

  if (ledgerTabsEl) {
    for (const btn of ledgerTabsEl.querySelectorAll('.ledger-tab')) {
      const tab = btn.dataset.ledgerTab;
      btn.classList.toggle('active', tab === ledgerFilterTab);
      if (tab === 'all') btn.textContent = `📋 全部赛制 (${ledger.matches.length})`;
      else if (tab === 'classic') btn.textContent = `⚔️ 经典无道具 (${classicCount})`;
      else if (tab === 'powerup') btn.textContent = `⚡ 道具战 (${powerupCount})`;
    }
  }

  const { rows, totalMatches, totalRounds } = computeAggregatedStandings(filteredMatches);
  const tabLabelMap = { all: '全部赛制', classic: '经典无道具', powerup: '道具战' };
  if (ledgerMetaSummary) {
    ledgerMetaSummary.textContent = `${tabLabelMap[ledgerFilterTab] || '全部'}：${totalMatches} 局 · 共 ${totalRounds} 回合（总计 ${ledger.matches.length} 局，本地持久化）`;
  }
  updateLedgerBadge();

  // 1. Cumulative standings
  if (rows.length === 0) {
    ledgerStandingsWrap.innerHTML = '<div class="empty-hint">当前筛选赛制暂无已记录积分。跑完一整局将自动记入，或点击上方「+ 记入当前局」随时存档当前比分。</div>';
  } else {
    let html = `<table class="data-table">
      <thead><tr>
        <th>#</th><th>AI 算法</th><th>胜局/场次</th><th>累计积分</th><th>局胜率</th><th>回合胜率</th><th>总击杀(折射)</th>${showPuCols ? '<th>拾取/技杀(占比)</th>' : ''}<th>自杀(率)</th><th>命中率</th><th>均耗ms</th>
      </tr></thead><tbody>`;
    rows.forEach((r, idx) => {
      const mwr = r.matches > 0 ? ((r.matchesWon / r.matches) * 100).toFixed(0) + '%' : '0%';
      const rwr = r.roundsPlayed > 0 ? ((r.points / r.roundsPlayed) * 100).toFixed(1) + '%' : '0.0%';
      const sr = r.deaths > 0 ? ((r.suicides / r.deaths) * 100).toFixed(1) + '%' : '0.0%';
      const hr = r.shots > 0 ? ((r.hitsEnemy / r.shots) * 100).toFixed(1) + '%' : '0.0%';
      const avgMs = r.calls > 0 ? (r.totalMs / r.calls).toFixed(2) : '0.00';
      const wkPct = r.kills > 0 ? ((r.weaponKills / r.kills) * 100).toFixed(0) + '%' : '0%';
      const puCell = showPuCols ? `<td>${r.pickups} / ${r.weaponKills} (${wkPct})</td>` : '';
      html += `<tr>
        <td><strong>#${idx + 1}</strong></td>
        <td title="${escapeHtml(r.name)}"><span class="dot-inline" style="background:${escapeHtml(r.color)}"></span>${escapeHtml(r.shortName)}</td>
        <td><strong>${r.matchesWon}</strong> / ${r.matches}</td>
        <td><strong>${r.points}</strong></td>
        <td>${mwr}</td>
        <td>${rwr}</td>
        <td>${r.kills}(${r.bankShots})</td>
        ${puCell}
        <td>${r.suicides}(${sr})</td>
        <td>${hr}</td>
        <td>${avgMs}</td>
      </tr>`;
    });
    html += '</tbody></table>';
    ledgerStandingsWrap.innerHTML = html;
  }

  // 2. Current live match snapshot
  const liveSnap = buildMatchSnapshot(false);
  if (liveSnap) {
    const isLivePu = liveSnap.ruleset === 'powerup';
    const liveBadge = `<span class="ruleset-pill-mini ${isLivePu ? 'powerup' : ''}">${isLivePu ? '⚡道具战' : '⚔️经典'}</span>`;
    const liveMeta = `<div class="match-item-meta" style="margin-bottom:6px;">
      ${liveBadge} 当前进行中：${liveSnap.aiCount}P · 迷宫 ${liveSnap.cell}px (${liveSnap.cols}×${liveSnap.rows}) · Seed=${liveSnap.seed} · 已完结 ${liveSnap.roundsPlayed} 回合（当前 Round ${match.round} F${match.frame}）
    </div>`;
    ledgerLiveMatch.innerHTML =
      liveMeta +
      renderPlayerDetailTable(liveSnap.players, isLivePu) +
      (liveDetailExpanded ? `<div style="margin-top:8px;">${renderRoundChips(liveSnap.rounds)}</div>` : '');
  } else {
    ledgerLiveMatch.innerHTML = '<div class="empty-hint">尚未初始化对局</div>';
  }
  if (btnToggleLiveDetail) {
    btnToggleLiveDetail.textContent = liveDetailExpanded ? '收起逐回合 ▴' : '展开逐回合 ▾';
  }

  // 3. Recorded match history accordion
  if (filteredMatches.length === 0) {
    ledgerMatchList.innerHTML = '<div class="empty-hint">当前筛选赛制暂无历史对局记录</div>';
  } else {
    let html = '';
    filteredMatches.forEach((m, idx) => {
      const num = filteredMatches.length - idx;
      const expanded = expandedMatchIds.has(m.recordId);
      const durSec = ((m.totalFrames || 0) / PHYSICS_CONSTANTS.FPS).toFixed(1);
      const isPu = m.ruleset === 'powerup';
      const rulesetBadgeHtml = `<span class="ruleset-pill-mini ${isPu ? 'powerup' : ''}">${isPu ? '⚡道具' : '⚔️经典'}${m.crossGen ? '·混选' : ''}</span>`;
      const scorePills = m.players
        .map((p) => {
          const isWin = m.winnerId && p.id === m.winnerId;
          return `<span class="mini-score ${isWin ? 'winner' : ''}">
            <span class="dot-inline" style="background:${escapeHtml(p.color)};margin-right:2px;"></span>${escapeHtml(p.shortName)} ${p.score}
          </span>`;
        })
        .join('');
      const tagText = m.completed ? '' : ' [手动存档]';
      html += `<div class="match-item" data-record-id="${escapeHtml(m.recordId)}">
        <div class="match-item-head" data-toggle-match="${escapeHtml(m.recordId)}">
          <div>
            <div class="match-item-title">
              ${rulesetBadgeHtml}
              <span>#${num} · ${m.aiCount}P · 迷宫 ${m.cell}px (${m.cols}×${m.rows})${tagText}</span>
              <span class="match-item-meta">Seed=${m.seed} · ${m.roundsPlayed}回合 · ${durSec}s · ${escapeHtml(m.recordedAt || '')}</span>
            </div>
          </div>
          <div class="match-item-scores">
            ${scorePills}
            <span class="btn btn-xs">${expanded ? '收起 ▴' : '详情 ▾'}</span>
          </div>
        </div>
        <div class="match-item-body ${expanded ? '' : 'hidden'}">
          ${renderPlayerDetailTable(m.players, isPu)}
          <div>
            <div class="match-item-meta" style="margin-bottom:4px;">逐回合时间线（共 ${m.rounds.length} 回合）</div>
            ${renderRoundChips(m.rounds)}
          </div>
        </div>
      </div>`;
    });
    ledgerMatchList.innerHTML = html;
  }

  const allExpanded = filteredMatches.length > 0 && filteredMatches.every((m) => expandedMatchIds.has(m.recordId));
  if (btnExpandAllMatches) {
    btnExpandAllMatches.textContent = allExpanded ? '全部收起' : '全部展开';
  }
}

function openLedgerDrawer() {
  ledgerFilterTab = activeRuleset;
  renderLedgerDrawer();
  ledgerDrawer.classList.remove('hidden');
}

function closeLedgerDrawer() {
  ledgerDrawer.classList.add('hidden');
}

function toggleLedgerDrawer() {
  if (ledgerDrawer.classList.contains('hidden')) openLedgerDrawer();
  else closeLedgerDrawer();
}

/* ==================== Visual FX & Physics Events ==================== */
function spawnExplosion(x, y, color) {
  const particles = [];
  for (let i = 0; i < 22; i++) {
    const angle = (Math.PI * 2 * i) / 22 + (Math.random() - 0.5) * 0.3;
    const spd = 1.2 + Math.random() * 3.4;
    particles.push({
      x,
      y,
      vx: Math.cos(angle) * spd,
      vy: Math.sin(angle) * spd,
      r: 2 + Math.random() * 3.5,
      life: 24 + Math.floor(Math.random() * 18),
      maxLife: 42,
      color: i % 3 === 0 ? '#fbbf24' : color,
    });
  }
  explosions.push({ x, y, ringR: 6, life: 20, particles });
}

function spawnMuzzleFlash(x, y, color, opts = null) {
  if (opts && opts.kind === 'shotgun') {
    muzzleFlashes.push({
      x,
      y,
      color: '#facc15',
      kind: 'shotgun',
      angle: opts.angle || 0,
      life: 7,
      maxLife: 7,
    });
    return;
  }
  muzzleFlashes.push({ x, y, color, kind: 'normal', life: 6, maxLife: 6 });
}

function spawnBounceSpark(x, y) {
  bounceSparks.push({ x, y, life: 8, maxLife: 8 });
}

function spawnFragShockwave(x, y) {
  const sparks = [];
  for (let i = 0; i < 12; i++) {
    const ang = (Math.PI * 2 * i) / 12 + (Math.random() - 0.5) * 0.2;
    const spd = 2.4 + Math.random() * 2.6;
    sparks.push({
      x,
      y,
      vx: Math.cos(ang) * spd,
      vy: Math.sin(ang) * spd,
      life: 14 + Math.floor(Math.random() * 6),
      maxLife: 20,
    });
  }
  fragShockwaves.push({ x, y, r: 4, maxR: 38, life: 16, maxLife: 16, sparks });
}

function spawnShieldShatter(x, y) {
  const shards = [];
  for (let i = 0; i < 10; i++) {
    const ang = (Math.PI * 2 * i) / 10 + (Math.random() - 0.5) * 0.25;
    const spd = 1.6 + Math.random() * 2.4;
    shards.push({
      x: x + Math.cos(ang) * 10,
      y: y + Math.sin(ang) * 10,
      vx: Math.cos(ang) * spd,
      vy: Math.sin(ang) * spd,
      rot: ang,
      size: 3 + Math.random() * 2.5,
      life: 18 + Math.floor(Math.random() * 8),
      maxLife: 26,
    });
  }
  shieldShatters.push({ x, y, r: 12, life: 18, maxLife: 18, shards });
}

function spawnLaserSparks(points) {
  if (!Array.isArray(points) || points.length < 3) return;
  for (let i = 1; i < points.length - 1; i++) {
    const pt = points[i];
    laserSparks.push({ x: pt.x, y: pt.y, life: 12, maxLife: 12 });
  }
}

function formatWeaponKillText(ev, killerShort, victimShort) {
  const wk = ev.weaponKind || 'normal';
  const bounceTag = ev.bounces > 0 ? ` [${ev.bounces}次折射]` : '';
  if (wk === 'laser') {
    return {
      toast: `⚡ 反射激光瞬杀！${killerShort} → ${victimShort}`,
      log: `[F${ev.frame}] ⚡ 反射激光瞬杀！${killerShort} → ${victimShort}${bounceTag}`,
    };
  }
  if (wk === 'frag' || wk === 'shrapnel') {
    return {
      toast: `💣 破片弹炸毁！${killerShort} → ${victimShort}`,
      log: `[F${ev.frame}] 💣 破片弹炸毁！${killerShort} → ${victimShort}`,
    };
  }
  if (wk === 'homing') {
    return {
      toast: `🎯 追踪导弹击杀！${killerShort} → ${victimShort}`,
      log: `[F${ev.frame}] 🎯 追踪导弹击杀！${killerShort} → ${victimShort}`,
    };
  }
  if (wk === 'shotgun') {
    return {
      toast: `💥 五连散弹轰杀！${killerShort} → ${victimShort}`,
      log: `[F${ev.frame}] 💥 五连散弹轰杀！${killerShort} → ${victimShort}${bounceTag}`,
    };
  }
  return {
    toast: ev.bounces > 0 ? `🎯 ${killerShort} ${ev.bounces}次折射击杀 ${victimShort}` : `💥 ${killerShort} 击毁 ${victimShort}`,
    log: `[F${ev.frame}] 💥 ${killerShort} 击毁 ${victimShort}${bounceTag}`,
  };
}

function formatWeaponSuicideText(ev, victimShort) {
  const wk = ev.weaponKind || 'normal';
  if (wk === 'laser') {
    return {
      toast: `⚡ ${victimShort} 反射激光反弹自杀！`,
      log: `[F${ev.frame}] ⚡ ${victimShort} 反射激光反弹自杀 (${ev.bounces}次)`,
    };
  }
  if (wk === 'frag' || wk === 'shrapnel') {
    return {
      toast: `💣 ${victimShort} 破片弹炸死自己！`,
      log: `[F${ev.frame}] 💣 ${victimShort} 破片弹炸死自己！`,
    };
  }
  if (wk === 'homing') {
    return {
      toast: `🎯 ${victimShort} 追踪导弹回头咬死自己！`,
      log: `[F${ev.frame}] 🎯 ${victimShort} 追踪导弹回头咬死自己！`,
    };
  }
  if (wk === 'shotgun') {
    return {
      toast: `💥 ${victimShort} 散弹反弹自杀！`,
      log: `[F${ev.frame}] 💥 ${victimShort} 散弹反弹自杀 (${ev.bounces}次)`,
    };
  }
  return {
    toast: `💀 ${victimShort} 反弹自杀 (${ev.bounces}次)`,
    log: `[F${ev.frame}] 💀 ${victimShort} 弹道反弹自杀 (${ev.bounces}次)`,
  };
}

function handleEvents(events) {
  const allowLiveSfx = speed < 8;
  for (const ev of events) {
    if (ev.type === 'fire') {
      const ownerTank = match.tanks.find((t) => t.id === ev.ownerId);
      if (ev.weaponKind === 'shotgun') {
        spawnMuzzleFlash(ev.x, ev.y, ownerTank?.color || '#facc15', {
          kind: 'shotgun',
          angle: ownerTank?.angle || 0,
        });
        if (allowLiveSfx) sfx.playShotgun(ev.x);
        logAudioEvent({ type: 'shotgun_fire', x: ev.x, y: ev.y, round: match.round });
      } else {
        spawnMuzzleFlash(ev.x, ev.y, ownerTank?.color || '#fbbf24');
        if (allowLiveSfx) sfx.playFire(ev.x);
        logAudioEvent({ type: 'fire', x: ev.x, y: ev.y, round: match.round });
      }
    } else if (ev.type === 'pickup_collect') {
      if (allowLiveSfx) sfx.playPickup(ev.x);
      logAudioEvent({ type: 'pickup_collect', x: ev.x, y: ev.y, round: match.round, playerName: ev.playerName, pickupType: ev.pickupType });
      const ownerTank = match.tanks.find((t) => t.id === ev.playerId);
      const colorLabel = ownerTank ? (COLOR_META[ownerTank.color?.toLowerCase()]?.label || '') : '';
      const shortName = formatHudName(ev.playerName);
      const pm = POWERUP_META[ev.pickupType] || { emoji: '⚡', name: ev.pickupType };
      const who = colorLabel ? `${colorLabel}(${shortName})` : shortName;
      addLog(`[F${ev.frame}] ${who} 拾取 ${pm.emoji}${pm.name}`, 'pickup');
    } else if (ev.type === 'laser_beam') {
      spawnLaserSparks(ev.points);
      const lx = ev.points?.[0]?.x ?? 360;
      const ly = ev.points?.[0]?.y ?? 240;
      if (allowLiveSfx) sfx.playLaser(lx);
      logAudioEvent({ type: 'laser_fire', x: lx, y: ly, round: match.round });
    } else if (ev.type === 'frag_explode') {
      spawnFragShockwave(ev.x, ev.y);
      if (allowLiveSfx) sfx.playFragExplode(ev.x);
      logAudioEvent({ type: 'frag_explode', x: ev.x, y: ev.y, round: match.round });
    } else if (ev.type === 'homing_lock') {
      if (allowLiveSfx) sfx.playHomingLock(ev.x);
      logAudioEvent({ type: 'homing_lock', x: ev.x, y: ev.y, round: match.round });
    } else if (ev.type === 'shield_block') {
      spawnShieldShatter(ev.x, ev.y);
      if (allowLiveSfx) sfx.playShieldBlock(ev.x);
      logAudioEvent({ type: 'shield_block', x: ev.x, y: ev.y, round: match.round });
      const victimShort = formatHudName(ev.victimName);
      const wkName = POWERUP_META[ev.weaponKind]?.name || (ev.weaponKind === 'shrapnel' ? '破片' : '炮弹');
      showKillToast(`🛡️ ${victimShort} 护盾抵挡 ${wkName}！`);
      addLog(`[F${ev.frame}] 🛡️ ${victimShort} 护盾挡下 ${wkName}（触发短暂无敌）`, 'shield');
    } else if (ev.type === 'bounce') {
      spawnBounceSpark(ev.x, ev.y);
      if (allowLiveSfx) sfx.playBounce(ev.x, ev.bounces);
      logAudioEvent({ type: 'bounce', x: ev.x, y: ev.y, bounces: ev.bounces, round: match.round });
    } else if (ev.type === 'kill') {
      const victimTank = match.tanks.find((t) => t.id === ev.victimId);
      spawnExplosion(ev.x, ev.y, victimTank?.color || '#ef4444');
      if (allowLiveSfx) sfx.playExplosion(ev.x, false);
      logAudioEvent({
        type: 'kill', x: ev.x, y: ev.y, round: match.round, isSuicide: false,
        killerName: ev.killerName, victimName: ev.victimName, weaponKind: ev.weaponKind || 'normal', bounces: ev.bounces || 0,
      });
      const killerShort = formatHudName(ev.killerName);
      const victimShort = formatHudName(ev.victimName);
      const msg = formatWeaponKillText(ev, killerShort, victimShort);
      showKillToast(msg.toast);
      addLog(msg.log, 'kill');
    } else if (ev.type === 'suicide') {
      const victimTank = match.tanks.find((t) => t.id === ev.victimId);
      spawnExplosion(ev.x, ev.y, victimTank?.color || '#f59e0b');
      if (allowLiveSfx) sfx.playExplosion(ev.x, true);
      logAudioEvent({
        type: 'suicide', x: ev.x, y: ev.y, round: match.round, isSuicide: true,
        victimName: ev.victimName, weaponKind: ev.weaponKind || 'normal', bounces: ev.bounces || 0,
      });
      const victimShort = formatHudName(ev.victimName);
      const msg = formatWeaponSuicideText(ev, victimShort);
      showKillToast(msg.toast);
      addLog(msg.log, 'suicide');
    } else if (ev.type === 'ai_timeout') {
      addLog(
        `[F${ev.frame}] ⏱ ${formatHudName(ev.playerName)} 超时 ${ev.elapsedMs.toFixed(1)}ms${ev.tripped ? ' [已熔断]' : ''}`,
        'error'
      );
    } else if (ev.type === 'ai_error') {
      addLog(
        `[F${ev.frame}] ⚠ ${formatHudName(ev.playerName)} 异常: ${ev.error}${ev.tripped ? ' [已熔断]' : ''}`,
        'error'
      );
    } else if (ev.type === 'round_end') {
      const reasonMap = {
        elimination: '击毁胜出',
        mutual_kill: '全灭 / 同归于尽（不计分）',
        timeout: '45秒超时（平局）',
      };
      const winShort = ev.winnerName ? formatHudName(ev.winnerName) : null;
      const title = winShort ? `${winShort} 拿下第 ${ev.round} 回合` : `第 ${ev.round} 回合结束`;
      addLog(`[R${ev.round}] 🏁 ${title} — ${reasonMap[ev.reason] || ev.reason} (${ev.frame}f)`, 'round');
      if (!match.matchOver) {
        bannerEl.innerHTML = `<h2>${title}</h2><p>${reasonMap[ev.reason] || ev.reason} · 即将开始下一回合...</p>`;
        bannerEl.classList.remove('hidden');
        autoNextRoundTimer = speed >= 8 ? 12 : 70;
      }
      if (!ledgerDrawer.classList.contains('hidden')) renderLedgerDrawer();
    } else if (ev.type === 'match_end') {
      playing = false;
      updatePlayButton();
      const scoreSummary = match.players.map((p) => p.score).join(' : ');
      const winShort = formatHudName(ev.winnerName);
      bannerEl.innerHTML = `<h2>🏆 ${winShort} 赢得比赛！</h2><p>最终比分 ${scoreSummary}（共 ${match.round} 回合）</p>`;
      bannerEl.classList.remove('hidden');
      addLog(
        `[MATCH OVER] 🏆 Winner: ${ev.winnerName} (${match.players.map((p) => p.score).join('-')})`,
        'round'
      );
      if (chkAutoRecord?.checked && !currentMatchRecorded) {
        currentMatchRecorded = true;
        if (recordMatchToLedger(false)) {
          addLog(`[积分榜] 已自动记入本局战绩（累计 ${ledger.matches.length} 局）`, 'round');
        }
      }
      onTournamentMatchEnded();
    }
  }
}

function stepOnce() {
  if (!match || match.matchOver) return;
  if (match.roundOver) {
    match.startNextRound();
    bulletTrails.clear();
    muzzleFlashes = [];
    bounceSparks = [];
    fragShockwaves = [];
    shieldShatters = [];
    laserSparks = [];
    bannerEl.classList.add('hidden');
    autoNextRoundTimer = 0;
    addLog(`[ROUND ${match.round}] 新迷宫生成 (Seed=${match.currentRoundSeed})`, 'round');
    return;
  }
  const events = match.stepFrame();
  handleEvents(events);

  const activeIds = new Set();
  for (const b of match.bullets) {
    activeIds.add(b.id);
    let trail = bulletTrails.get(b.id);
    if (!trail) {
      trail = [];
      bulletTrails.set(b.id, trail);
    }
    trail.push({ x: b.x, y: b.y });
    const maxLen = b.kind === 'homing' ? 12 : b.kind === 'shotgun' || b.kind === 'shrapnel' ? 5 : 8;
    if (trail.length > maxLen) trail.shift();
  }
  for (const id of bulletTrails.keys()) {
    if (!activeIds.has(id)) bulletTrails.delete(id);
  }
}

function updateFx() {
  for (let i = explosions.length - 1; i >= 0; i--) {
    const ex = explosions[i];
    ex.ringR += 1.6;
    ex.life -= 1;
    let aliveP = 0;
    for (const p of ex.particles) {
      if (p.life > 0) {
        p.x += p.vx;
        p.y += p.vy;
        p.vx *= 0.94;
        p.vy *= 0.94;
        p.life -= 1;
        aliveP += 1;
      }
    }
    if (ex.life <= 0 && aliveP === 0) explosions.splice(i, 1);
  }
  for (let i = muzzleFlashes.length - 1; i >= 0; i--) {
    muzzleFlashes[i].life -= 1;
    if (muzzleFlashes[i].life <= 0) muzzleFlashes.splice(i, 1);
  }
  for (let i = bounceSparks.length - 1; i >= 0; i--) {
    bounceSparks[i].life -= 1;
    if (bounceSparks[i].life <= 0) bounceSparks.splice(i, 1);
  }
  for (let i = fragShockwaves.length - 1; i >= 0; i--) {
    const sw = fragShockwaves[i];
    sw.life -= 1;
    sw.r = 4 + (1 - Math.max(0, sw.life) / sw.maxLife) * sw.maxR;
    let aliveS = 0;
    for (const s of sw.sparks) {
      if (s.life > 0) {
        s.x += s.vx;
        s.y += s.vy;
        s.vx *= 0.9;
        s.vy *= 0.9;
        s.life -= 1;
        aliveS += 1;
      }
    }
    if (sw.life <= 0 && aliveS === 0) fragShockwaves.splice(i, 1);
  }
  for (let i = shieldShatters.length - 1; i >= 0; i--) {
    const sh = shieldShatters[i];
    sh.life -= 1;
    sh.r += 1.3;
    let aliveSh = 0;
    for (const p of sh.shards) {
      if (p.life > 0) {
        p.x += p.vx;
        p.y += p.vy;
        p.vx *= 0.92;
        p.vy *= 0.92;
        p.rot += 0.18;
        p.life -= 1;
        aliveSh += 1;
      }
    }
    if (sh.life <= 0 && aliveSh === 0) shieldShatters.splice(i, 1);
  }
  for (let i = laserSparks.length - 1; i >= 0; i--) {
    laserSparks[i].life -= 1;
    if (laserSparks[i].life <= 0) laserSparks.splice(i, 1);
  }
}

function renderAmmoPipsHtml(remaining, bmax) {
  let html = '<span class="ammo-pips">';
  for (let i = 0; i < bmax; i++) {
    html += `<span class="ammo-pip ${i < remaining ? 'ready' : 'empty'}"></span>`;
  }
  html += '</span>';
  return html;
}

function renderWeaponBar(el, tank, meta) {
  if (!el) return;
  const isPu = Boolean(match?.powerupsCfg?.enabled);
  el.classList.toggle('hidden', !isPu);
  if (!isPu) return;

  let leftHtml = '';
  if (!tank.alive) {
    leftHtml = '<span class="weapon-pill normal">武器：已阵亡</span>';
  } else if (tank.weapon) {
    const w = tank.weapon;
    const pm = POWERUP_META[w.type] || { emoji: '⚡', short: w.type };
    const stateTag = w.type === 'frag' && w.armed ? '飞行中·待爆' : `${w.ammo || 1}`;
    leftHtml = `<span class="weapon-pill ${escapeHtml(w.type)}">${pm.emoji} ${pm.short} [${stateTag}]</span>`;
  } else {
    leftHtml = '<span class="weapon-pill normal">武器：普通弹</span>';
  }

  let rightParts = [];
  if (tank.alive && tank.shield > 0) {
    const sec = (tank.shield / PHYSICS_CONSTANTS.FPS).toFixed(1);
    rightParts.push(`<span class="shield-pill">🛡️ ${sec}s</span>`);
  }
  if (meta?.isCompatV1) {
    rightParts.push('<span class="compat-warn-tag" title="经典 V1 脚本不含道具逻辑">⚠ V1兼容</span>');
  }
  el.innerHTML = `<span class="weapon-bar-left">${leftHtml}</span><span>${rightParts.join(' ')}</span>`;
}

function renderPlayerStats(el, player, tank) {
  if (!el) return;
  const sb = player.sandbox.getStats();
  const s = player.stats;
  const activeBullets = match.bullets.filter((b) => b.owner === player.id && b.countsTowardBmax !== false).length;
  const remainBullets = Math.max(0, match.env.bmax - activeBullets);
  const hitRate = s.shotsFired > 0 ? ((s.hitsEnemy / s.shotsFired) * 100).toFixed(1) + '%' : '0.0%';
  const statusCls = sb.tripped ? 'danger' : !tank.alive ? 'danger' : sb.timeoutCount > 0 || sb.errorCount > 0 ? 'warn' : 'ok';
  const statusTxt = sb.tripped ? '熔断' : tank.alive ? '存活' : '已阵亡';
  const ammoHtml = renderAmmoPipsHtml(remainBullets, match.env.bmax);
  const isPu = Boolean(match.powerupsCfg?.enabled);
  const specialKills = sumWeaponMap(s.weaponKillsByType);

  if (getAiCount() >= 3) {
    const fourthBox = isPu
      ? `<div class="metric-box"><span class="k">道具 · 技杀</span><span class="v">${s.pickupsCollected || 0} · ${specialKills}${s.shieldBlocks > 0 ? ` · 🛡️${s.shieldBlocks}` : ''}</span></div>`
      : `<div class="metric-box"><span class="k">命中 · ms</span><span class="v ${sb.timeoutCount + sb.errorCount > 0 ? 'warn' : ''}">${hitRate} · ${sb.avgTimeMs.toFixed(1)}</span></div>`;
    el.innerHTML = `
      <div class="metric-box"><span class="k">状态</span><span class="v ${statusCls}">${statusTxt}</span></div>
      <div class="metric-box"><span class="k">余弹 (${remainBullets}/${match.env.bmax})</span><span class="v">${ammoHtml}</span></div>
      <div class="metric-box"><span class="k">击杀(折射)/自杀</span><span class="v">${s.kills}(${s.bankShotKills}) / ${s.suicides}</span></div>
      ${fourthBox}
    `;
    return;
  }

  if (isPu) {
    el.innerHTML = `
      <div class="metric-box"><span class="k">状态</span><span class="v ${statusCls}">${statusTxt}</span></div>
      <div class="metric-box"><span class="k">剩余弹药 (${remainBullets}/${match.env.bmax})</span><span class="v">${ammoHtml}</span></div>
      <div class="metric-box"><span class="k">击杀(折射) / 自杀</span><span class="v">${s.kills}(${s.bankShotKills}) / ${s.suicides}</span></div>
      <div class="metric-box"><span class="k">道具拾取 / 技杀</span><span class="v">${s.pickupsCollected || 0} / ${specialKills}${s.shieldBlocks > 0 ? ` (🛡️${s.shieldBlocks})` : ''}</span></div>
      <div class="metric-box"><span class="k">命中 · 均ms</span><span class="v">${hitRate} · ${sb.avgTimeMs.toFixed(1)}</span></div>
      <div class="metric-box"><span class="k">超时 / 报错</span><span class="v ${sb.timeoutCount + sb.errorCount > 0 ? 'warn' : ''}">${sb.timeoutCount} / ${sb.errorCount}</span></div>
    `;
    return;
  }

  el.innerHTML = `
    <div class="metric-box"><span class="k">状态</span><span class="v ${statusCls}">${statusTxt}</span></div>
    <div class="metric-box"><span class="k">剩余弹药 (${remainBullets}/${match.env.bmax})</span><span class="v">${ammoHtml}</span></div>
    <div class="metric-box"><span class="k">击杀(折射) / 自杀</span><span class="v">${s.kills}(${s.bankShotKills}) / ${s.suicides}</span></div>
    <div class="metric-box"><span class="k">命中率</span><span class="v">${hitRate}</span></div>
    <div class="metric-box"><span class="k">平均 / 峰值 ms</span><span class="v">${sb.avgTimeMs.toFixed(2)} / ${sb.maxTimeMs.toFixed(1)}</span></div>
    <div class="metric-box"><span class="k">超时 / 报错</span><span class="v ${sb.timeoutCount + sb.errorCount > 0 ? 'warn' : ''}">${sb.timeoutCount} / ${sb.errorCount}</span></div>
  `;
}

function updateHUD() {
  if (!match) return;
  const maxScore = Math.max(0, ...match.players.map((p) => p.score));
  const isPu = Boolean(match.powerupsCfg?.enabled);
  for (let i = 0; i < match.players.length; i++) {
    const p = match.players[i];
    const t = match.tanks[i];
    const meta = activePlayerMeta[i];
    if (hudNames[i]) {
      hudNames[i].textContent = meta?.shortName || formatHudName(p.name);
      hudNames[i].title = p.name;
    }
    if (hudScores[i]) hudScores[i].textContent = String(p.score);
    if (cardScores[i]) {
      cardScores[i].textContent = String(p.score);
      cardScores[i].classList.toggle('leading', maxScore > 0 && p.score === maxScore);
    }
    if (pillEls[i]) {
      pillEls[i].classList.toggle('dead', !t.alive);
      pillEls[i].classList.toggle('leading', maxScore > 0 && p.score === maxScore);
    }
    if (hudAliveDots[i]) {
      hudAliveDots[i].classList.toggle('alive', t.alive);
      hudAliveDots[i].classList.toggle('dead', !t.alive);
    }
    if (cardEls[i]) {
      cardEls[i].classList.toggle('dead', !t.alive);
    }
    if (barEls[i]) {
      const denom = match.endMode === 'fixed_rounds' ? Math.max(1, maxScore, match.targetValue) : Math.max(1, match.targetValue);
      const pct = Math.min(100, (p.score / denom) * 100);
      barEls[i].style.width = `${pct.toFixed(1)}%`;
    }
    if (weaponBars[i]) renderWeaponBar(weaponBars[i], t, meta);
    if (statsEls[i]) renderPlayerStats(statsEls[i], p, t);
  }
  hudRound.textContent = String(match.round);
  hudFrame.textContent = String(match.frame);
  if (hudEndChip) {
    hudEndChip.classList.toggle('overtime', Boolean(match.isOvertime));
    const scTag = match.roundScoring === 'combat' ? ' · 战斗分' : '';
    if (match.isOvertime) {
      hudEndChip.innerHTML = `⚡ 加赛 +<span id="hud-first-to">${match.overtimeRounds || 1}</span>`;
    } else if (match.endMode === 'fixed_rounds') {
      hudEndChip.innerHTML = `共 <span id="hud-first-to">${match.targetValue}</span> 局${scTag}`;
    } else {
      hudEndChip.innerHTML = `抢 <span id="hud-first-to">${match.targetValue}</span> 分${scTag}`;
    }
  } else if (hudFirstTo) {
    hudFirstTo.textContent = String(match.targetValue || match.firstTo);
  }

  const remainFrames = Math.max(0, match.maxRoundFrames - match.frame);
  const remainSec = remainFrames / PHYSICS_CONSTANTS.FPS;
  const ratio = remainFrames / Math.max(1, match.maxRoundFrames);
  if (hudTimeLeft) hudTimeLeft.textContent = `${remainSec.toFixed(1)}s`;
  if (hudTimerFill) {
    hudTimerFill.style.width = `${(ratio * 100).toFixed(1)}%`;
    hudTimerFill.classList.toggle('danger', remainSec <= 5);
    hudTimerFill.classList.toggle('warn', remainSec > 5 && remainSec <= 12);
  }

  // Sync fullscreen floating scoreboard HUD
  if (fsPillsEl && isArenaFullscreen) {
    fsPillsEl.innerHTML = match.players
      .map((p, idx) => {
        const t = match.tanks[idx];
        const meta = activePlayerMeta[idx];
        const name = meta?.shortName || formatHudName(p.name);
        const cls = ['fs-pill', !t.alive ? 'dead' : '', maxScore > 0 && p.score === maxScore ? 'leading' : '']
          .filter(Boolean)
          .join(' ');
        const dotCls = t.alive ? 'alive' : 'dead';
        let weaponIcons = '';
        if (t.alive) {
          if (t.weapon && POWERUP_META[t.weapon.type]) weaponIcons += POWERUP_META[t.weapon.type].emoji;
          if (t.shield > 0) weaponIcons += '🛡️';
        }
        const weaponChip = weaponIcons ? `<span class="fs-weapon">${weaponIcons}</span>` : '';
        return `<span class="${cls}">
          <span class="fs-swatch" style="background:${escapeHtml(p.color)}"></span>
          <span class="status-dot ${dotCls}"></span>
          <span class="fs-name">${escapeHtml(name)}</span>
          <strong class="fs-score">${p.score}</strong>
          <span class="fs-k">${p.stats.kills}杀</span>
          ${weaponChip}
        </span>`;
      })
      .join('');
  }
  if (fsRoundLabel) {
    fsRoundLabel.textContent = `${isPu ? '⚡' : ''}R${match.round} · 抢${match.firstTo}`;
  }
  if (fsTimeLeft) fsTimeLeft.textContent = `${remainSec.toFixed(1)}s`;
  if (fsTimerFill) {
    fsTimerFill.style.width = `${(ratio * 100).toFixed(1)}%`;
    fsTimerFill.classList.toggle('danger', remainSec <= 5);
    fsTimerFill.classList.toggle('warn', remainSec > 5 && remainSec <= 12);
  }
}

function drawRoundedRect(x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + w - r, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx.lineTo(x + w, y + h - r);
  ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  ctx.lineTo(x + r, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - r);
  ctx.lineTo(x, y + r);
  ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.closePath();
}

/* ==================== PowerUp Canvas Renderers ==================== */
function drawPickupIcon(type) {
  ctx.save();
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  if (type === 'laser') {
    // Stylized bouncing lightning bolt / reflected beam
    ctx.beginPath();
    ctx.moveTo(-4.8, 3.8);
    ctx.lineTo(-0.5, -4.5);
    ctx.lineTo(1.2, -0.5);
    ctx.lineTo(5.0, -4.2);
    ctx.lineTo(1.2, 4.6);
    ctx.lineTo(-0.8, 0.8);
    ctx.closePath();
    ctx.fillStyle = '#ffffff';
    ctx.fill();
    ctx.strokeStyle = '#f43f5e';
    ctx.lineWidth = 1;
    ctx.stroke();
  } else if (type === 'frag') {
    // Octagonal bomb + glowing fuse spark
    ctx.beginPath();
    for (let i = 0; i < 8; i++) {
      const a = (Math.PI * 2 * i) / 8 + Math.PI / 8;
      const rx = Math.cos(a) * 5.2;
      const ry = Math.sin(a) * 5.2 + 1.1;
      if (i === 0) ctx.moveTo(rx, ry);
      else ctx.lineTo(rx, ry);
    }
    ctx.closePath();
    ctx.fillStyle = '#1e293b';
    ctx.fill();
    ctx.strokeStyle = '#fef08a';
    ctx.lineWidth = 1.2;
    ctx.stroke();
    // Fuse stem + spark
    ctx.beginPath();
    ctx.moveTo(0, -4.1);
    ctx.quadraticCurveTo(1.6, -6.4, 3.8, -6.2);
    ctx.strokeStyle = '#fde68a';
    ctx.lineWidth = 1.4;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(4.2, -6.2, 1.8, 0, Math.PI * 2);
    ctx.fillStyle = '#fef08a';
    ctx.fill();
  } else if (type === 'homing') {
    // Crosshair reticle + mini missile
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.9)';
    ctx.lineWidth = 1.1;
    ctx.beginPath();
    ctx.arc(0, 0, 5.2, 0, Math.PI * 2);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-7, 0); ctx.lineTo(-3.6, 0);
    ctx.moveTo(3.6, 0); ctx.lineTo(7, 0);
    ctx.moveTo(0, -7); ctx.lineTo(0, -3.6);
    ctx.moveTo(0, 3.6); ctx.lineTo(0, 7);
    ctx.stroke();
    // Mini missile dart inside
    ctx.rotate(-Math.PI / 4);
    ctx.fillStyle = '#ffffff';
    ctx.beginPath();
    ctx.moveTo(4.5, 0);
    ctx.lineTo(-2.8, -2.2);
    ctx.lineTo(-1.5, 0);
    ctx.lineTo(-2.8, 2.2);
    ctx.closePath();
    ctx.fill();
  } else if (type === 'shotgun') {
    // 3-way spread fan + pellets
    ctx.strokeStyle = '#ffffff';
    ctx.lineWidth = 1.6;
    const angles = [-0.46, 0, 0.46];
    for (const a of angles) {
      ctx.beginPath();
      ctx.moveTo(-5.2, 0);
      ctx.lineTo(-5.2 + Math.cos(a) * 8.5, Math.sin(a) * 8.5);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(-5.2 + Math.cos(a) * 10.2, Math.sin(a) * 10.2, 1.4, 0, Math.PI * 2);
      ctx.fillStyle = '#fef9c3';
      ctx.fill();
    }
  } else if (type === 'shield') {
    // Hexagonal energy shield
    ctx.beginPath();
    ctx.moveTo(0, -5.8);
    ctx.lineTo(5.0, -3.2);
    ctx.lineTo(4.6, 1.8);
    ctx.lineTo(0, 6.0);
    ctx.lineTo(-4.6, 1.8);
    ctx.lineTo(-5.0, -3.2);
    ctx.closePath();
    ctx.fillStyle = 'rgba(224, 242, 254, 0.92)';
    ctx.fill();
    ctx.strokeStyle = '#0284c7';
    ctx.lineWidth = 1.3;
    ctx.stroke();
  }
  ctx.restore();
}

function drawPickups() {
  if (!match?.pickups || match.pickups.length === 0) return;
  const R = match.powerupsCfg?.pickupR || 11;
  const maxLife = match.powerupsCfg?.pickupLife || 900;
  const frame = match.frame || 0;

  for (const p of match.pickups) {
    const meta = POWERUP_META[p.type] || { color: '#f59e0b', accent: '#fef3c7' };
    const lifeRatio = Math.max(0, Math.min(1, p.life / maxLife));
    const blinkAlpha = p.life <= 180 ? 0.42 + 0.58 * (0.5 + 0.5 * Math.sin(frame * 0.36)) : 1;
    const pulse = Math.sin(frame * 0.1 + p.id * 1.7);

    ctx.save();
    ctx.globalAlpha = blinkAlpha;
    ctx.translate(p.x, p.y);

    // Breathing outer aura ring
    ctx.beginPath();
    ctx.arc(0, 0, R + 3.2 + pulse * 1.8, 0, Math.PI * 2);
    ctx.strokeStyle = meta.color;
    ctx.globalAlpha = blinkAlpha * (0.28 + 0.16 * pulse);
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.globalAlpha = blinkAlpha;

    // Soft glowing disc background (radius 11px)
    const grad = ctx.createRadialGradient(0, 0, 2, 0, 0, R);
    if (p.type === 'laser') {
      grad.addColorStop(0, '#0891b2');
      grad.addColorStop(1, '#9f1239');
    } else if (p.type === 'frag') {
      grad.addColorStop(0, '#f59e0b');
      grad.addColorStop(1, '#c2410c');
    } else if (p.type === 'homing') {
      grad.addColorStop(0, '#f43f5e');
      grad.addColorStop(1, '#881337');
    } else if (p.type === 'shotgun') {
      grad.addColorStop(0, '#eab308');
      grad.addColorStop(1, '#854d0e');
    } else {
      grad.addColorStop(0, '#38bdf8');
      grad.addColorStop(1, '#0369a1');
    }

    ctx.beginPath();
    ctx.arc(0, 0, R, 0, Math.PI * 2);
    ctx.fillStyle = grad;
    ctx.fill();
    ctx.strokeStyle = '#0f172a';
    ctx.lineWidth = 1.6;
    ctx.stroke();

    // Remaining lifetime arc ring
    ctx.beginPath();
    ctx.arc(0, 0, R + 2.2, -Math.PI / 2, -Math.PI / 2 + lifeRatio * Math.PI * 2);
    ctx.strokeStyle = p.life <= 180 ? '#ef4444' : meta.accent;
    ctx.lineWidth = 1.8;
    ctx.stroke();

    // Vector icon
    drawPickupIcon(p.type);
    ctx.restore();
  }
}

function rayWallSimple(ox, oy, dx, dy, wall) {
  const minX = wall.x;
  const maxX = wall.x + wall.w;
  const minY = wall.y;
  const maxY = wall.y + wall.h;
  let txMin, txMax;
  if (Math.abs(dx) < 1e-9) {
    if (ox <= minX || ox >= maxX) return null;
    txMin = -Infinity; txMax = Infinity;
  } else {
    const t1 = (minX - ox) / dx;
    const t2 = (maxX - ox) / dx;
    txMin = Math.min(t1, t2); txMax = Math.max(t1, t2);
  }
  let tyMin, tyMax;
  if (Math.abs(dy) < 1e-9) {
    if (oy <= minY || oy >= maxY) return null;
    tyMin = -Infinity; tyMax = Infinity;
  } else {
    const t1 = (minY - oy) / dy;
    const t2 = (maxY - oy) / dy;
    tyMin = Math.min(t1, t2); tyMax = Math.max(t1, t2);
  }
  const tEnter = Math.max(txMin, tyMin);
  const tExit = Math.min(txMax, tyMax);
  if (tEnter > tExit || tExit <= 0 || tEnter < 0 || tEnter > 1) return null;
  return { t: tEnter, hitX: txMin >= tyMin - 1e-6, hitY: tyMin >= txMin - 1e-6 };
}

function drawLaserAimGuides() {
  if (!match?.powerupsCfg?.enabled) return;
  const walls = match.maze.walls;
  for (const t of match.tanks) {
    if (!t.alive || !t.weapon || t.weapon.type !== 'laser') continue;
    let ox = t.x + Math.cos(t.angle) * PHYSICS_CONSTANTS.BARREL_LEN;
    let oy = t.y + Math.sin(t.angle) * PHYSICS_CONSTANTS.BARREL_LEN;
    let dirX = Math.cos(t.angle);
    let dirY = Math.sin(t.angle);
    let rem = 230;
    const pts = [{ x: ox, y: oy }];

    for (let seg = 0; seg < 2 && rem > 4; seg++) {
      const dx = dirX * rem;
      const dy = dirY * rem;
      let best = null;
      for (let i = 0; i < walls.length; i++) {
        const hit = rayWallSimple(ox, oy, dx, dy, walls[i]);
        if (hit && (!best || hit.t < best.t)) best = hit;
      }
      const tw = best ? best.t : 1;
      const nx = ox + dx * tw;
      const ny = oy + dy * tw;
      pts.push({ x: nx, y: ny });
      rem -= rem * tw;
      if (!best) break;
      if (best.hitX) dirX = -dirX;
      if (best.hitY) dirY = -dirY;
      ox = nx + dirX * 0.5;
      oy = ny + dirY * 0.5;
    }

    ctx.save();
    ctx.setLineDash([4, 5]);
    ctx.beginPath();
    ctx.moveTo(pts[0].x, pts[0].y);
    for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].x, pts[i].y);
    ctx.strokeStyle = 'rgba(244, 63, 94, 0.24)';
    ctx.lineWidth = 1.2;
    ctx.stroke();
    ctx.restore();
  }
}

function drawLaserBeams() {
  if (!match?.laserBeams || match.laserBeams.length === 0) return;
  for (const beam of match.laserBeams) {
    const pts = beam.points;
    if (!pts || pts.length < 2) continue;
    const ratio = Math.max(0, Math.min(1, beam.ttl / Math.max(1, beam.maxTtl)));

    ctx.save();
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';

    const tracePath = () => {
      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].x, pts[i].y);
    };

    // Outer neon glow
    tracePath();
    ctx.strokeStyle = `rgba(244, 63, 94, ${(0.36 * ratio).toFixed(3)})`;
    ctx.lineWidth = 2.5 + 9.5 * ratio;
    ctx.stroke();

    // Mid high-energy cyan-red sheath
    tracePath();
    ctx.strokeStyle = `rgba(34, 211, 238, ${(0.82 * ratio).toFixed(3)})`;
    ctx.lineWidth = 1.2 + 4.2 * ratio;
    ctx.stroke();

    // Pure white core
    tracePath();
    ctx.strokeStyle = `rgba(255, 255, 255, ${(0.95 * ratio).toFixed(3)})`;
    ctx.lineWidth = 0.6 + 1.8 * ratio;
    ctx.stroke();

    // Reflection vertex electric starbursts
    for (let i = 1; i < pts.length - 1; i++) {
      const v = pts[i];
      ctx.beginPath();
      ctx.arc(v.x, v.y, 2.5 + 4.5 * ratio, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(255, 255, 255, ${(0.85 * ratio).toFixed(3)})`;
      ctx.fill();
      ctx.strokeStyle = `rgba(34, 211, 238, ${(0.8 * ratio).toFixed(3)})`;
      ctx.lineWidth = 1.4;
      ctx.stroke();
    }
    ctx.restore();
  }
}

function drawTankBarrel(t) {
  const wType = t.weapon?.type || null;
  const barrelLen = PHYSICS_CONSTANTS.BARREL_LEN;

  if (wType === 'laser') {
    // Sleek cyan-crimson laser emitter rails
    ctx.fillStyle = '#0f172a';
    ctx.fillRect(2, -2.8, barrelLen - 1, 5.6);
    ctx.fillStyle = '#22d3ee';
    ctx.fillRect(2, -2.0, barrelLen - 2, 1.1);
    ctx.fillRect(2, 0.9, barrelLen - 2, 1.1);
    ctx.fillStyle = '#f43f5e';
    ctx.fillRect(3, -0.7, barrelLen - 2, 1.4);
    ctx.beginPath();
    ctx.arc(barrelLen + 0.5, 0, 2.0, 0, Math.PI * 2);
    ctx.fillStyle = '#fef2f2';
    ctx.fill();
    return;
  }

  if (wType === 'frag') {
    // Heavy mortar tube + orange-gold polygonal grenade warhead (or armed pulse ring)
    ctx.fillStyle = '#1e293b';
    ctx.fillRect(2, -2.8, barrelLen - 2, 5.6);
    ctx.fillStyle = '#f97316';
    ctx.fillRect(2, -1.4, barrelLen - 3, 2.8);
    if (!t.weapon.armed) {
      ctx.beginPath();
      ctx.arc(barrelLen + 1.2, 0, 3.3, 0, Math.PI * 2);
      ctx.fillStyle = '#f97316';
      ctx.fill();
      ctx.strokeStyle = '#fef08a';
      ctx.lineWidth = 1.1;
      ctx.stroke();
    } else {
      const p = 0.5 + 0.5 * Math.sin((match.frame || 0) * 0.45);
      ctx.beginPath();
      ctx.arc(barrelLen, 0, 2.6 + p * 1.4, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(251, 146, 60, ${(0.55 + 0.4 * p).toFixed(2)})`;
      ctx.lineWidth = 1.4;
      ctx.stroke();
    }
    return;
  }

  if (wType === 'homing') {
    // Launcher rail + red/white guided missile warhead
    ctx.fillStyle = '#1e293b';
    ctx.fillRect(2, -2.4, barrelLen - 3, 4.8);
    // Missile body
    ctx.fillStyle = '#f8fafc';
    ctx.fillRect(5, -2.0, 6.5, 4.0);
    // Red nose cone
    ctx.beginPath();
    ctx.moveTo(15.2, 0);
    ctx.lineTo(11.2, -2.3);
    ctx.lineTo(11.2, 2.3);
    ctx.closePath();
    ctx.fillStyle = '#ef4444';
    ctx.fill();
    // Tiny tail fins
    ctx.fillStyle = '#ef4444';
    ctx.fillRect(4.2, -3.0, 2.2, 1.2);
    ctx.fillRect(4.2, 1.8, 2.2, 1.2);
    return;
  }

  if (wType === 'shotgun') {
    // Wide flared blunderbuss / shotgun muzzle
    ctx.fillStyle = '#1e293b';
    ctx.beginPath();
    ctx.moveTo(2, -2.4);
    ctx.lineTo(barrelLen + 1, -4.4);
    ctx.lineTo(barrelLen + 1, 4.4);
    ctx.lineTo(2, 2.4);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = '#eab308';
    ctx.fillRect(2.5, -1.5, barrelLen - 4, 3.0);
    ctx.strokeStyle = '#fef08a';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(barrelLen + 0.6, -4.0);
    ctx.lineTo(barrelLen + 0.6, 4.0);
    ctx.stroke();
    return;
  }

  // Default Classic barrel
  ctx.fillStyle = '#1e293b';
  ctx.fillRect(2, -2.2, barrelLen - 2, 4.4);
  ctx.fillStyle = t.color;
  ctx.fillRect(2, -1.2, barrelLen - 3, 2.4);
}

function render() {
  if (!match) return;
  const W = match.width;
  const H = match.height;
  const cell = match.env.cell;
  const debug = chkDebug.checked;
  const showLabels = chkLabels ? chkLabels.checked : true;
  const frame = match.frame || 0;
  const homingArmAge = match.powerupsCfg?.homingArmAge ?? 36;

  // Floor
  ctx.fillStyle = '#eef2f6';
  ctx.fillRect(0, 0, W, H);

  // Subtle cell grid
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.22)';
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = cell; x < W; x += cell) {
    ctx.moveTo(x + 0.5, 0);
    ctx.lineTo(x + 0.5, H);
  }
  for (let y = cell; y < H; y += cell) {
    ctx.moveTo(0, y + 0.5);
    ctx.lineTo(W, y + 0.5);
  }
  ctx.stroke();

  // Walls
  ctx.fillStyle = '#334155';
  for (const w of match.maze.walls) {
    ctx.fillRect(w.x, w.y, w.w, w.h);
  }

  // Ground powerup pickups
  drawPickups();

  // Optional faint laser aim preview for tanks currently holding a laser
  drawLaserAimGuides();

  // Bounce sparks
  for (const sp of bounceSparks) {
    const a = sp.life / sp.maxLife;
    ctx.beginPath();
    ctx.arc(sp.x, sp.y, 3 + (1 - a) * 6, 0, Math.PI * 2);
    ctx.strokeStyle = `rgba(250, 204, 21, ${a * 0.85})`;
    ctx.lineWidth = 1.6;
    ctx.stroke();
  }

  // Laser reflection residual sparks
  for (const ls of laserSparks) {
    const a = ls.life / ls.maxLife;
    ctx.save();
    ctx.translate(ls.x, ls.y);
    ctx.strokeStyle = `rgba(34, 211, 238, ${a * 0.9})`;
    ctx.lineWidth = 1.4;
    for (let k = 0; k < 6; k++) {
      const ang = (Math.PI * 2 * k) / 6 + a * 0.6;
      const r1 = 2;
      const r2 = 5 + (1 - a) * 8;
      ctx.beginPath();
      ctx.moveTo(Math.cos(ang) * r1, Math.sin(ang) * r1);
      ctx.lineTo(Math.cos(ang) * r2, Math.sin(ang) * r2);
      ctx.stroke();
    }
    ctx.restore();
  }

  // Bullet trails + bullets (normal, frag, shrapnel, homing, shotgun)
  for (const b of match.bullets) {
    const ownerTank = match.tanks.find((t) => t.id === b.owner);
    const color = ownerTank ? ownerTank.color : '#0f172a';
    const trail = bulletTrails.get(b.id);
    const kind = b.kind || 'normal';

    if (trail && trail.length > 1) {
      ctx.beginPath();
      ctx.moveTo(trail[0].x, trail[0].y);
      for (let i = 1; i < trail.length; i++) {
        ctx.lineTo(trail[i].x, trail[i].y);
      }
      if (kind === 'shrapnel') {
        ctx.strokeStyle = 'rgba(249, 115, 22, 0.55)';
        ctx.lineWidth = 2.2;
      } else if (kind === 'shotgun') {
        ctx.strokeStyle = 'rgba(250, 204, 21, 0.58)';
        ctx.lineWidth = 2.1;
      } else if (kind === 'homing') {
        const locked = b.age >= homingArmAge && Boolean(b.targetId);
        ctx.strokeStyle = locked ? 'rgba(239, 68, 68, 0.45)' : 'rgba(148, 163, 184, 0.45)';
        ctx.lineWidth = locked ? 2.6 : 2.2;
      } else if (kind === 'frag') {
        ctx.strokeStyle = 'rgba(234, 88, 12, 0.35)';
        ctx.lineWidth = 2.6;
      } else {
        ctx.strokeStyle = 'rgba(15, 23, 42, 0.18)';
        ctx.lineWidth = 2;
      }
      ctx.stroke();
    }

    if (kind === 'frag') {
      const r = b.r || 4;
      const pulse = 0.5 + 0.5 * Math.sin(frame * 0.42 + b.id);
      ctx.beginPath();
      ctx.arc(b.x, b.y, r + 2.2 + pulse * 2.4, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(249, 115, 22, ${(0.4 + 0.45 * pulse).toFixed(2)})`;
      ctx.lineWidth = 1.5;
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(b.x, b.y, r, 0, Math.PI * 2);
      ctx.fillStyle = '#1e293b';
      ctx.fill();
      ctx.strokeStyle = '#f97316';
      ctx.lineWidth = 1.3;
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(b.x, b.y, 1.8, 0, Math.PI * 2);
      ctx.fillStyle = pulse > 0.5 ? '#fef08a' : '#fb923c';
      ctx.fill();
    } else if (kind === 'shrapnel') {
      const ang = Math.atan2(b.vy, b.vx);
      ctx.save();
      ctx.translate(b.x, b.y);
      ctx.rotate(ang);
      ctx.beginPath();
      ctx.moveTo(3.8, 0);
      ctx.lineTo(-2.5, -1.9);
      ctx.lineTo(-1.4, 0);
      ctx.lineTo(-2.5, 1.9);
      ctx.closePath();
      ctx.fillStyle = '#f97316';
      ctx.fill();
      ctx.strokeStyle = '#fef08a';
      ctx.lineWidth = 0.8;
      ctx.stroke();
      ctx.restore();
    } else if (kind === 'homing') {
      const locked = b.age >= homingArmAge && Boolean(b.targetId);
      const ang = Math.atan2(b.vy, b.vx);
      // Faint dashed lock-on line & triangular reticle around locked target
      if (locked) {
        const targetTank = match.tanks.find((t) => t.id === b.targetId && t.alive);
        if (targetTank) {
          ctx.save();
          ctx.setLineDash([3, 4]);
          ctx.beginPath();
          ctx.moveTo(b.x, b.y);
          ctx.lineTo(targetTank.x, targetTank.y);
          ctx.strokeStyle = 'rgba(239, 68, 68, 0.28)';
          ctx.lineWidth = 1.1;
          ctx.stroke();
          ctx.setLineDash([]);
          // Rotating triangular lock-on reticle around target tank
          const retR = (match.env?.tankR || 9) + 6;
          const rot = frame * 0.06;
          ctx.translate(targetTank.x, targetTank.y);
          ctx.rotate(rot);
          ctx.strokeStyle = 'rgba(239, 68, 68, 0.72)';
          ctx.lineWidth = 1.4;
          for (let k = 0; k < 3; k++) {
            const a = (Math.PI * 2 * k) / 3;
            ctx.beginPath();
            ctx.arc(0, 0, retR, a - 0.35, a + 0.35);
            ctx.stroke();
          }
          ctx.restore();
        }
      }

      // Finned mini missile silhouette
      ctx.save();
      ctx.translate(b.x, b.y);
      ctx.rotate(ang);
      // Fins
      ctx.fillStyle = locked ? '#ef4444' : '#64748b';
      ctx.beginPath();
      ctx.moveTo(-4.8, -3.6);
      ctx.lineTo(-1.2, -1.6);
      ctx.lineTo(-4.8, 0);
      ctx.lineTo(-1.2, 1.6);
      ctx.lineTo(-4.8, 3.6);
      ctx.closePath();
      ctx.fill();
      // Fuselage
      ctx.fillStyle = '#f8fafc';
      ctx.strokeStyle = '#0f172a';
      ctx.lineWidth = 0.9;
      ctx.fillRect(-3.6, -1.8, 6.2, 3.6);
      ctx.strokeRect(-3.6, -1.8, 6.2, 3.6);
      // Nose cone (red blinking once locked)
      const flashRed = locked && Math.floor(frame / 4) % 2 === 0;
      ctx.beginPath();
      ctx.moveTo(6.2, 0);
      ctx.lineTo(2.4, -2.1);
      ctx.lineTo(2.4, 2.1);
      ctx.closePath();
      ctx.fillStyle = locked ? (flashRed ? '#fef08a' : '#ef4444') : '#94a3b8';
      ctx.fill();
      ctx.restore();
    } else if (kind === 'shotgun') {
      ctx.beginPath();
      ctx.arc(b.x, b.y, b.r || 2.5, 0, Math.PI * 2);
      ctx.fillStyle = '#78350f';
      ctx.fill();
      ctx.beginPath();
      ctx.arc(b.x, b.y, 1.7, 0, Math.PI * 2);
      ctx.fillStyle = '#fde047';
      ctx.fill();
    } else {
      ctx.beginPath();
      ctx.arc(b.x, b.y, PHYSICS_CONSTANTS.BULLET_HIT_R, 0, Math.PI * 2);
      ctx.fillStyle = '#0f172a';
      ctx.fill();

      ctx.beginPath();
      ctx.arc(b.x, b.y, 1.7, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
    }

    if (debug) {
      const safeFrames = b.selfSafe ?? match.env.selfSafe;
      if (b.age < safeFrames) {
        ctx.beginPath();
        ctx.arc(b.x, b.y, 6, 0, Math.PI * 2);
        ctx.strokeStyle = 'rgba(16, 185, 129, 0.7)';
        ctx.lineWidth = 1;
        ctx.stroke();
      }
      ctx.beginPath();
      ctx.moveTo(b.x, b.y);
      ctx.lineTo(b.x + b.vx * 5, b.y + b.vy * 5);
      ctx.strokeStyle = 'rgba(239, 68, 68, 0.65)';
      ctx.lineWidth = 1;
      ctx.stroke();
    }
  }

  // Instantaneous reflected laser beams (14-frame decay)
  drawLaserBeams();

  // Muzzle flashes (normal circular & shotgun wide fan)
  for (const fl of muzzleFlashes) {
    const a = fl.life / fl.maxLife;
    if (fl.kind === 'shotgun') {
      ctx.save();
      ctx.translate(fl.x, fl.y);
      ctx.rotate(fl.angle || 0);
      const len = 10 + (1 - a) * 14;
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.arc(0, 0, len, -0.32, 0.32);
      ctx.closePath();
      ctx.fillStyle = `rgba(250, 204, 21, ${(a * 0.72).toFixed(3)})`;
      ctx.fill();
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.arc(0, 0, len * 0.58, -0.22, 0.22);
      ctx.closePath();
      ctx.fillStyle = `rgba(255, 255, 255, ${(a * 0.85).toFixed(3)})`;
      ctx.fill();
      ctx.restore();
    } else {
      ctx.beginPath();
      ctx.arc(fl.x, fl.y, 3.5 + (1 - a) * 4, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(251, 191, 36, ${a * 0.85})`;
      ctx.fill();
    }
  }

  // Tanks
  for (let idx = 0; idx < match.tanks.length; idx++) {
    const t = match.tanks[idx];
    if (!t.alive) {
      ctx.save();
      ctx.translate(t.x, t.y);
      ctx.fillStyle = 'rgba(15, 23, 42, 0.16)';
      ctx.beginPath();
      ctx.arc(0, 0, 10, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = 'rgba(15, 23, 42, 0.35)';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(-5, -5);
      ctx.lineTo(5, 5);
      ctx.moveTo(5, -5);
      ctx.lineTo(-5, 5);
      ctx.stroke();
      ctx.restore();
      continue;
    }

    const invulnBlink = t.invulnFrames > 0 && Math.floor(t.invulnFrames / 3) % 2 === 0;

    ctx.save();
    ctx.translate(t.x, t.y);
    if (invulnBlink) ctx.globalAlpha = 0.55;
    ctx.rotate(t.angle);

    ctx.fillStyle = 'rgba(15, 23, 42, 0.18)';
    ctx.fillRect(-10, -7, 22, 16);

    ctx.fillStyle = '#1e293b';
    ctx.fillRect(-11, -8, 22, 3);
    ctx.fillRect(-11, 5, 22, 3);

    ctx.fillStyle = t.color;
    ctx.fillRect(-11, -6, 22, 12);
    ctx.strokeStyle = invulnBlink ? '#38bdf8' : '#0f172a';
    ctx.lineWidth = invulnBlink ? 1.8 : 1.2;
    ctx.strokeRect(-11, -8, 22, 16);

    // Differentiated weapon barrel
    drawTankBarrel(t);

    ctx.beginPath();
    ctx.arc(0, 0, 5.2, 0, Math.PI * 2);
    ctx.fillStyle = t.color;
    ctx.fill();
    ctx.strokeStyle = '#0f172a';
    ctx.lineWidth = 1.2;
    ctx.stroke();

    ctx.restore();

    // Active Shield energy dome aura
    if (t.shield > 0) {
      const shieldMax = match.powerupsCfg?.shieldDuration || 600;
      const sRatio = Math.max(0, Math.min(1, t.shield / shieldMax));
      const pulseSpd = t.shield < 120 ? 0.36 : 0.14;
      const pulse = 0.5 + 0.5 * Math.sin(frame * pulseSpd + idx);
      const shieldR = (match.env?.tankR || 9) + 5.5 + pulse * 1.2;
      ctx.save();
      ctx.beginPath();
      ctx.arc(t.x, t.y, shieldR, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(56, 189, 248, ${(0.12 + 0.08 * pulse).toFixed(3)})`;
      ctx.fill();
      ctx.strokeStyle = `rgba(56, 189, 248, ${(0.58 + 0.34 * pulse).toFixed(3)})`;
      ctx.lineWidth = 1.8;
      ctx.stroke();
      // Remaining shield timer arc
      ctx.beginPath();
      ctx.arc(t.x, t.y, shieldR + 2.2, -Math.PI / 2, -Math.PI / 2 + sRatio * Math.PI * 2);
      ctx.strokeStyle = 'rgba(186, 230, 253, 0.85)';
      ctx.lineWidth = 1.3;
      ctx.stroke();
      ctx.restore();
    }

    // Invulnerability brief halo right after shield break
    if (t.invulnFrames > 0) {
      ctx.save();
      ctx.beginPath();
      ctx.arc(t.x, t.y, (match.env?.tankR || 9) + 4, 0, Math.PI * 2);
      ctx.strokeStyle = invulnBlink ? 'rgba(255, 255, 255, 0.9)' : 'rgba(56, 189, 248, 0.75)';
      ctx.lineWidth = 1.6;
      ctx.setLineDash([3, 3]);
      ctx.stroke();
      ctx.restore();
    }

    if (debug) {
      ctx.beginPath();
      ctx.arc(t.x, t.y, match.env.tankR, 0, Math.PI * 2);
      ctx.strokeStyle = 'rgba(16, 185, 129, 0.85)';
      ctx.lineWidth = 1.2;
      ctx.stroke();

      ctx.beginPath();
      ctx.moveTo(t.x, t.y);
      ctx.lineTo(t.x + t.vx * 12, t.y + t.vy * 12);
      ctx.strokeStyle = '#f59e0b';
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }
  }

  // On-canvas overhead tank labels, weapon icon & live ammo pips (2 modes: standard vs bold video/mobile)
  if (showLabels) {
    const isBig = Boolean(bigLabelsMode);
    ctx.font = isBig
      ? '900 15.5px "Noto Sans", "DejaVu Sans", "Liberation Sans", Arial, sans-serif'
      : '700 9.5px ui-monospace, SFMono-Regular, Menlo, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';

    for (let idx = 0; idx < match.tanks.length; idx++) {
      const t = match.tanks[idx];
      if (!t.alive) continue;
      const meta = activePlayerMeta[idx];
      const baseTag = meta?.canvasTag || `AI${idx + 1}`;
      let wSuffix = '';
      if (t.weapon && POWERUP_META[t.weapon.type]) wSuffix += POWERUP_META[t.weapon.type].emoji;
      if (t.shield > 0) wSuffix += '🛡';
      const tag = wSuffix ? `${baseTag} ${wSuffix}` : baseTag;
      const activeBullets = match.bullets.filter((b) => b.owner === t.id && b.countsTowardBmax !== false).length;
      const remain = Math.max(0, match.env.bmax - activeBullets);

      const textW = ctx.measureText(tag).width;
      const pillW = isBig ? Math.max(54, textW + 18) : Math.max(30, textW + 10);
      const pillH = isBig ? 23 : 14;
      const placeBelow = t.y < (isBig ? 46 : 36);
      const ly = placeBelow ? t.y + (isBig ? 25 : 19) : t.y - (isBig ? 28 : 23);
      const lx = Math.max(pillW / 2 + 6, Math.min(W - pillW / 2 - 6, t.x));

      drawRoundedRect(lx - pillW / 2, ly - pillH / 2, pillW, pillH, isBig ? 6 : 4);
      ctx.fillStyle = isBig ? 'rgba(7, 11, 20, 0.94)' : 'rgba(15, 23, 42, 0.82)';
      ctx.fill();
      ctx.strokeStyle = t.weapon ? (POWERUP_META[t.weapon.type]?.color || t.color) : t.color;
      ctx.lineWidth = isBig ? (t.weapon ? 2.6 : 2.2) : (t.weapon ? 1.3 : 1);
      ctx.stroke();

      ctx.fillStyle = '#ffffff';
      if (isBig) {
        ctx.lineWidth = 0.6;
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.35)';
        ctx.strokeText(tag, lx, ly + 0.5);
      }
      ctx.fillText(tag, lx, ly + 0.5);

      const bmax = match.env.bmax;
      const dotGap = isBig ? 6.5 : 4.5;
      const startX = lx - ((bmax - 1) * dotGap) / 2;
      const dotY = ly + pillH / 2 + (isBig ? 5.0 : 3.5);
      for (let d = 0; d < bmax; d++) {
        ctx.beginPath();
        ctx.arc(startX + d * dotGap, dotY, isBig ? 2.2 : 1.5, 0, Math.PI * 2);
        ctx.fillStyle = d < remain ? t.color : 'rgba(100, 116, 139, 0.35)';
        ctx.fill();
      }
    }
  }

  // Frag Bomb shockwaves
  for (const sw of fragShockwaves) {
    if (sw.life > 0) {
      const a = sw.life / sw.maxLife;
      ctx.beginPath();
      ctx.arc(sw.x, sw.y, sw.r, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(255, 237, 213, ${(a * 0.9).toFixed(3)})`;
      ctx.lineWidth = 3 * a + 1;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(sw.x, sw.y, sw.r * 0.72, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(249, 115, 22, ${(a * 0.85).toFixed(3)})`;
      ctx.lineWidth = 2;
      ctx.stroke();
    }
    for (const s of sw.sparks) {
      if (s.life <= 0) continue;
      const a = s.life / s.maxLife;
      ctx.strokeStyle = `rgba(254, 240, 138, ${a.toFixed(3)})`;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(s.x, s.y);
      ctx.lineTo(s.x - s.vx * 2.2, s.y - s.vy * 2.2);
      ctx.stroke();
    }
  }

  // Shield shatter ripples & crystal shards
  for (const sh of shieldShatters) {
    if (sh.life > 0) {
      const a = sh.life / sh.maxLife;
      ctx.beginPath();
      ctx.arc(sh.x, sh.y, sh.r, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(56, 189, 248, ${(a * 0.85).toFixed(3)})`;
      ctx.lineWidth = 2.4 * a + 0.6;
      ctx.stroke();
    }
    for (const p of sh.shards) {
      if (p.life <= 0) continue;
      const a = p.life / p.maxLife;
      ctx.save();
      ctx.translate(p.x, p.y);
      ctx.rotate(p.rot);
      ctx.globalAlpha = a;
      ctx.fillStyle = '#bae6fd';
      ctx.strokeStyle = '#0284c7';
      ctx.lineWidth = 0.8;
      ctx.beginPath();
      ctx.moveTo(p.size, 0);
      ctx.lineTo(0, -p.size * 0.6);
      ctx.lineTo(-p.size, 0);
      ctx.lineTo(0, p.size * 0.6);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    }
  }

  // Explosions
  for (const ex of explosions) {
    if (ex.life > 0) {
      ctx.beginPath();
      ctx.arc(ex.x, ex.y, ex.ringR, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(249, 115, 22, ${(ex.life / 20) * 0.7})`;
      ctx.lineWidth = 2.5;
      ctx.stroke();
    }
    for (const p of ex.particles) {
      if (p.life <= 0) continue;
      ctx.globalAlpha = Math.max(0, p.life / p.maxLife);
      ctx.fillStyle = p.color;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }
}

function updatePlayButton() {
  const txt = playing ? '⏸ 暂停' : '▶ 开始';
  btnPlay.textContent = txt;
  if (btnFsPlay) btnFsPlay.textContent = txt;
}

function tickRaf(now) {
  requestAnimationFrame(tickRaf);
  if (!lastRafTime) lastRafTime = now;
  const dt = Math.min(100, now - lastRafTime);
  lastRafTime = now;

  if (playing && match && !match.matchOver) {
    if (match.roundOver) {
      sfx.stopEngine();
      logMoveSample(0);
      updateFx();
      if (autoNextRoundTimer > 0) {
        autoNextRoundTimer -= 1;
        if (autoNextRoundTimer <= 0) {
          stepOnce();
        }
      }
      updateHUD();
      render();
      return;
    }

    const frameDuration = 1000 / PHYSICS_CONSTANTS.FPS;
    accumulator += dt * speed;
    let steps = 0;
    const maxStepsPerRaf = speed >= 30 ? 45 : Math.ceil(speed * 2) + 2;

    while (accumulator >= frameDuration && steps < maxStepsPerRaf) {
      accumulator -= frameDuration;
      stepOnce();
      updateFx();
      steps += 1;
      if (match.roundOver || match.matchOver) {
        accumulator = 0;
        break;
      }
    }

    const motion = computeTankMotionIntensity();
    if (speed < 8 && !match.roundOver && !match.matchOver) {
      sfx.updateEngine(motion);
      logMoveSample(motion);
    } else {
      sfx.stopEngine();
      logMoveSample(0);
    }

    if (steps > 0) {
      updateHUD();
      render();
    }
  } else {
    sfx.stopEngine();
    if (
      explosions.length > 0 ||
      muzzleFlashes.length > 0 ||
      bounceSparks.length > 0 ||
      fragShockwaves.length > 0 ||
      shieldShatters.length > 0 ||
      laserSparks.length > 0
    ) {
      updateFx();
      render();
    }
  }
}

/* ==================== Event Wiring ==================== */
btnPlay.addEventListener('click', () => {
  sfx.unlock();
  if (tournamentState && tournamentState.status === 'between_matches' && match?.matchOver) {
    handleTournamentNextMatch();
    return;
  }
  if (!match || match.matchOver) {
    createNewMatch();
  }
  playing = !playing;
  if (!playing) sfx.stopEngine();
  accumulator = 0;
  updatePlayButton();
});

btnSfxMute?.addEventListener('click', () => {
  sfx.unlock();
  sfx.setMuted(!sfx.muted);
  btnSfxMute.textContent = sfx.muted ? '🔇' : '🔊';
});

btnFullscreen?.addEventListener('click', toggleArenaFullscreen);
btnFsExit?.addEventListener('click', exitArenaFullscreen);
btnFsToggleStats?.addEventListener('click', () => setFsShowStats(!fsShowStats));
btnFsPlay?.addEventListener('click', () => btnPlay.click());

inpSfxVol?.addEventListener('input', () => {
  sfx.unlock();
  const vol = Number(inpSfxVol.value) / 100;
  sfx.setVolume(vol);
  if (vol > 0 && sfx.muted) {
    sfx.setMuted(false);
    if (btnSfxMute) btnSfxMute.textContent = '🔊';
  }
});

btnStep1.addEventListener('click', () => {
  playing = false;
  updatePlayButton();
  stepOnce();
  updateFx();
  updateHUD();
  render();
});

btnStep4.addEventListener('click', () => {
  playing = false;
  updatePlayButton();
  for (let i = 0; i < 4; i++) {
    stepOnce();
    updateFx();
    if (match.roundOver || match.matchOver) break;
  }
  updateHUD();
  render();
});

btnNextRound.addEventListener('click', () => {
  if (!match || match.matchOver) return;
  match.startNextRound();
  bulletTrails.clear();
  muzzleFlashes = [];
  bounceSparks = [];
  fragShockwaves = [];
  shieldShatters = [];
  laserSparks = [];
  bannerEl.classList.add('hidden');
  autoNextRoundTimer = 0;
  addLog(`[ROUND ${match.round}] 手动切换至下一回合 (Seed=${match.currentRoundSeed})`, 'round');
  updateHUD();
  render();
});

btnRestart.addEventListener('click', () => {
  playing = false;
  updatePlayButton();
  createNewMatch();
});

function stepSeed(delta) {
  const raw = inpSeed.value.trim();
  const num = parseInt(raw, 10);
  inpSeed.value = Number.isFinite(num) ? String(Math.max(1, num + delta)) : String(20261129 + delta);
  playing = false;
  updatePlayButton();
  createNewMatch();
}

btnSeedPrev?.addEventListener('click', () => stepSeed(-1));
btnSeedNext?.addEventListener('click', () => stepSeed(1));
btnRandSeed?.addEventListener('click', () => {
  inpSeed.value = String(Math.floor(10000000 + Math.random() * 89999999));
  playing = false;
  updatePlayButton();
  createNewMatch();
});

btnClearLog.addEventListener('click', () => {
  eventLogEl.innerHTML = '';
});

btnExport.addEventListener('click', () => {
  if (!match) return;
  const summary = match.getMatchSummary();
  const blob = new Blob([JSON.stringify(summary, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `tank_match_seed${match.baseSeed}.json`;
  a.click();
  URL.revokeObjectURL(url);
});

for (const btn of document.querySelectorAll('.btn-speed')) {
  btn.addEventListener('click', () => setSpeed(btn.dataset.speed));
}

// Per-AI live color pickers
colorPickers.forEach((picker, idx) => {
  picker?.addEventListener('input', () => {
    applyLiveSlotColor(idx, picker.value);
  });
});

// Ruleset switcher, powerup pool chips, and cross-gen toggle
btnRulesetClassic?.addEventListener('click', () => setRuleset('classic', { autoMap: true, rebuild: true }));
btnRulesetPowerup?.addEventListener('click', () => setRuleset('powerup', { autoMap: true, rebuild: true }));

for (const cb of puCheckboxes) {
  cb.addEventListener('change', () => {
    // Guarantee at least 1 powerup stays enabled in the pool
    const checkedCount = puCheckboxes.filter((c) => c.checked).length;
    if (checkedCount === 0) {
      cb.checked = true;
      showKillToast('道具池至少需要保留 1 种道具');
      return;
    }
    updateRulesetUI();
    playing = false;
    updatePlayButton();
    createNewMatch();
  });
}

chkCrossGen?.addEventListener('change', () => {
  allowCrossGen = Boolean(chkCrossGen.checked);
  const currentIds = selPlayers.map((s) => s?.value).filter(Boolean);
  if (!allowCrossGen) {
    // Re-align slots to activeRuleset when leaving cross-gen mode
    setRuleset(activeRuleset, { autoMap: true, rebuild: true });
  } else {
    populateSelects(true, currentIds);
    updateSlotVersionBadges();
    playing = false;
    updatePlayButton();
    createNewMatch();
  }
});

// Tier Quick Presets (dynamic by activeRuleset & modelKey)
function applyTierPreset(aiCount, modelSpecs) {
  playing = false;
  updatePlayButton();
  selAiCount.value = String(aiCount);
  selMap.value = '80';
  customSlotColors.fill(null);
  const chosenIds = modelSpecs.map(([primary, ...fallbacks]) =>
    pickModelForRuleset(primary, activeRuleset, fallbacks)
  );
  populateSelects(false, chosenIds);
  for (let i = 0; i < chosenIds.length; i++) {
    if (selPlayers[i]) selPlayers[i].value = chosenIds[i];
  }
  createNewMatch();
}

document.getElementById('preset-top-3p')?.addEventListener('click', () => {
  applyTierPreset(3, [
    ['claude_fable_5_2', 'claude_opus_5_5_high', 'baseline_chaser'],
    ['gpt_6_2_astra', 'gpt_6_2_sol', 'baseline_patrol'],
    ['gemini_4_carbon', 'gemini_4_neon', 'baseline_chaser'],
  ]);
});

document.getElementById('preset-4p-full')?.addEventListener('click', () => {
  applyTierPreset(4, [
    ['ds_v4_pro', 'ds_flash', 'baseline_chaser'],
    ['gemini_4_neon', 'gemini_4_carbon', 'baseline_patrol'],
    ['claude_opus_5_5_high', 'claude_fable_5_2', 'baseline_chaser'],
    ['gpt_6_2_sol', 'gpt_6_2_astra', 'baseline_patrol'],
  ]);
});

document.getElementById('preset-std-3p')?.addEventListener('click', () => {
  applyTierPreset(3, [
    ['claude_sonnet_5_5', 'claude_opus_5_5_high', 'baseline_chaser'],
    ['gpt_6_1_terra', 'gpt_6_2_sol', 'baseline_patrol'],
    ['gemini_4_hydrogen', 'gemini_4_neon', 'baseline_chaser'],
  ]);
});

document.getElementById('preset-china-4p')?.addEventListener('click', () => {
  applyTierPreset(4, [
    ['ds_flash', 'ds_v4_pro', 'baseline_chaser'],
    ['glm_5_3', 'ds_v4_pro', 'baseline_patrol'],
    ['kimi_k3', 'minimax_m3', 'baseline_chaser'],
    ['doubao_seed_2_1_pro', 'doubao_seed_evolving', 'qwen_3_8_max', 'baseline_patrol'],
  ]);
});

document.getElementById('preset-doubao-4p')?.addEventListener('click', () => {
  applyTierPreset(4, [
    ['doubao_seed_evolving', 'doubao_seed_2_1_pro', 'baseline_chaser'],
    ['doubao_seed_2_1_pro', 'doubao_seed_evolving', 'baseline_patrol'],
    ['doubao_seed_2_1_turbo', 'doubao_seed_2_1_lite', 'baseline_chaser'],
    ['doubao_seed_2_1_lite', 'doubao_seed_2_1_turbo', 'baseline_patrol'],
  ]);
});

document.getElementById('btn-rotate-seats')?.addEventListener('click', () => {
  playing = false;
  updatePlayButton();
  const count = getAiCount();
  if (count <= 1) return;
  const vals = [];
  const cols = [];
  for (let i = 0; i < count; i++) {
    vals.push(selPlayers[i].value);
    cols.push(customSlotColors[i]);
  }
  for (let i = 0; i < count; i++) {
    selPlayers[i].value = vals[(i + 1) % count];
    customSlotColors[i] = cols[(i + 1) % count];
  }
  createNewMatch();
});

document.getElementById('btn-reset-colors')?.addEventListener('click', () => {
  customSlotColors.fill(null);
  playing = false;
  updatePlayButton();
  createNewMatch();
});

// Changing AI algorithm / count / maze / seed / firstTo rebuilds match cleanly
selPlayers.forEach((sel, idx) => {
  sel?.addEventListener('change', () => {
    // Auto-reset color to new brand unless user wants to re-pick
    customSlotColors[idx] = null;
    playing = false;
    updatePlayButton();
    createNewMatch();
  });
});

for (const el of [selAiCount, selMap, inpSeed, inpFirstTo, selFreeEndMode, selFreeRoundScoring].filter(Boolean)) {
  el.addEventListener('change', () => {
    if (lblFreeTarget && selFreeEndMode) {
      lblFreeTarget.textContent = selFreeEndMode.value === 'fixed_rounds' ? '一共几局' : '抢到几分';
    }
    playing = false;
    updatePlayButton();
    createNewMatch();
  });
}

chkDebug.addEventListener('change', render);
chkLabels?.addEventListener('change', render);

// Hidden Scoreboard Drawer events
btnLedger?.addEventListener('click', toggleLedgerDrawer);
btnSidebarLedger?.addEventListener('click', toggleLedgerDrawer);
btnLedgerClose?.addEventListener('click', closeLedgerDrawer);
ledgerBackdrop?.addEventListener('click', closeLedgerDrawer);

ledgerTabsEl?.addEventListener('click', (e) => {
  const btn = e.target.closest('.ledger-tab');
  if (!btn) return;
  const tab = btn.dataset.ledgerTab;
  if (tab === 'all' || tab === 'classic' || tab === 'powerup') {
    ledgerFilterTab = tab;
    renderLedgerDrawer();
  }
});

btnRecordNow?.addEventListener('click', () => {
  if (recordMatchToLedger(true)) {
    addLog(`[积分榜] 已手动记入当前局数据（累计 ${ledger.matches.length} 局）`, 'round');
  } else {
    showKillToast('当前对局尚无有效回合或击杀数据');
  }
});

btnLedgerReset?.addEventListener('click', () => {
  ledger = { matches: [] };
  expandedMatchIds.clear();
  currentMatchRecorded = false;
  saveLedger();
  renderLedgerDrawer();
  addLog('[积分榜] 已清空全部累计积分与历史对局记录', 'round');
});

btnLedgerExport?.addEventListener('click', () => {
  const payload = {
    exportedAt: new Date().toISOString(),
    filterTab: ledgerFilterTab,
    standings: computeAggregatedStandings(getFilteredLedgerMatches(ledgerFilterTab)),
    standingsByRuleset: {
      classic: computeAggregatedStandings(getFilteredLedgerMatches('classic')),
      powerup: computeAggregatedStandings(getFilteredLedgerMatches('powerup')),
    },
    matches: ledger.matches,
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `tank_arena_ledger_${ledger.matches.length}m.json`;
  a.click();
  URL.revokeObjectURL(url);
});

btnToggleLiveDetail?.addEventListener('click', () => {
  liveDetailExpanded = !liveDetailExpanded;
  renderLedgerDrawer();
});

btnExpandAllMatches?.addEventListener('click', () => {
  const filtered = getFilteredLedgerMatches(ledgerFilterTab);
  const allExpanded = filtered.length > 0 && filtered.every((m) => expandedMatchIds.has(m.recordId));
  if (allExpanded) filtered.forEach((m) => expandedMatchIds.delete(m.recordId));
  else filtered.forEach((m) => expandedMatchIds.add(m.recordId));
  renderLedgerDrawer();
});

ledgerMatchList?.addEventListener('click', (e) => {
  const head = e.target.closest('[data-toggle-match]');
  if (!head) return;
  const rid = head.dataset.toggleMatch;
  if (expandedMatchIds.has(rid)) expandedMatchIds.delete(rid);
  else expandedMatchIds.add(rid);
  renderLedgerDrawer();
});

// Import local AI .js files
inpLoadAi.addEventListener('change', async (e) => {
  const files = Array.from(e.target.files || []);
  const loadedIds = [];
  for (const file of files) {
    const source = await file.text();
    const cleanName = file.name.replace(/\.(m?js|txt)$/i, '');
    const id = `custom_${cleanName}_${Date.now().toString(36)}_${loadedIds.length}`;
    aiRegistry.set(id, {
      id,
      modelKey: cleanName,
      name: cleanName,
      tier: 'custom',
      ruleset: activeRuleset,
      source,
    });
    loadedIds.push(id);
    addLog(`[导入 AI] 已载入脚本 (${activeRuleset === 'powerup' ? 'V2' : 'V1'}): ${file.name}`, 'round');
  }
  if (loadedIds.length > 0) {
    populateSelects(true, loadedIds);
    const count = getAiCount();
    if (loadedIds.length >= count) {
      for (let i = 0; i < count; i++) {
        selPlayers[i].value = loadedIds[i];
        customSlotColors[i] = null;
      }
    } else {
      selPlayers[0].value = loadedIds[loadedIds.length - 1];
      customSlotColors[0] = null;
    }
    createNewMatch();
  }
  inpLoadAi.value = '';
});

// Inline AI Code Editor Modal
function openCodeModal(slotIdx) {
  modalEditingSlot = slotIdx;
  const sel = selPlayers[slotIdx];
  const entry = aiRegistry.get(sel?.value);
  if (!entry) return;
  const slotColor = match?.players?.[slotIdx]?.color;
  const colorLabel = (slotColor && COLOR_META[slotColor.toLowerCase()]?.label) || `AI ${slotIdx + 1}`;
  modalTitle.textContent = `查看 / 编辑 AI ${slotIdx + 1} · ${colorLabel} 代码`;
  modalAiName.value = entry.name;
  modalCode.value = entry.source;
  modalError.classList.add('hidden');
  modal.classList.remove('hidden');
}

[0, 1, 2, 3].forEach((idx) => {
  document.getElementById(`btn-edit-p${idx + 1}`)?.addEventListener('click', () => openCodeModal(idx));
});
document.getElementById('btn-modal-close').addEventListener('click', () => modal.classList.add('hidden'));
document.getElementById('btn-modal-cancel').addEventListener('click', () => modal.classList.add('hidden'));

document.getElementById('btn-modal-apply').addEventListener('click', () => {
  const name = modalAiName.value.trim() || `custom_ai_${Date.now()}`;
  const source = modalCode.value;
  const testSb = createSandbox({ name, source, useVm: false });
  if (testSb.stats.compileError) {
    modalError.textContent = `编译失败: ${testSb.stats.compileError}`;
    modalError.classList.remove('hidden');
    return;
  }
  const id = `edited_${name}`;
  const prevEntry = aiRegistry.get(selPlayers[modalEditingSlot]?.value);
  aiRegistry.set(id, {
    id,
    modelKey: prevEntry?.modelKey || name,
    name,
    tier: 'custom',
    ruleset: prevEntry?.ruleset || activeRuleset,
    source,
  });
  populateSelects(true, [id]);
  if (selPlayers[modalEditingSlot]) {
    selPlayers[modalEditingSlot].value = id;
    customSlotColors[modalEditingSlot] = null;
  }
  modal.classList.add('hidden');
  playing = false;
  updatePlayButton();
  createNewMatch();
});

/* ==================== Tournament Center Controller (F1–F6) ==================== */
let sidebarTab = 'free'; // 'free' | 'tournament'
let selectedFormatId = 'F1_tier_championship';
let tournamentState = null;
let tournamentMatchSettledKey = null;
let tournamentInspectedStageIdx = null;
let tournamentSetupExpanded = true;
let autoAdvanceTimerId = null;
let autoAdvanceDeadline = 0;

function createDefaultTournamentOptions() {
  return {
    ruleset: activeRuleset === 'powerup' ? 'powerup' : 'classic',
    f1Variant: 'direct',
    f2ChinaVariant: 'china_mix',
    f3SubMode: 'cup',
    cupEntrants: ['claude_fable_5_2', 'ds_flash', 'gpt_6_2_sol', 'gemini_4_carbon'],
    kothDefender: 'gpt_6_2_sol',
    kothCount: 5,
    f4V1Pair: ['gemini_4_carbon', 'gemini_4_neon'],
    f4V2Pair: ['gpt_6_2_sol', 'gpt_6_2_astra'],
    f5Models: ['gpt_6_2_sol', 'gpt_6_2_astra', 'gemini_4_neon', 'ds_flash'],
    f7SubMode: 'series',
    f8ChinaRivals: ['ds_flash', 'glm_5_3'],
    f8ApexRivals: ['gpt_6_2_sol', 'claude_fable_5_2'],
    customMatches: 4,
    customFirstTo: 5,
  };
}

let tournamentOpts = createDefaultTournamentOptions();

window.__getTournamentState = () => tournamentState;

function saveTournamentState() {
  try {
    if (!tournamentState) {
      localStorage.removeItem(TOURNAMENT_STORAGE_KEY);
    } else {
      localStorage.setItem(TOURNAMENT_STORAGE_KEY, JSON.stringify(tournamentState));
    }
  } catch {}
}

function loadSavedTournamentState() {
  try {
    const raw = localStorage.getItem(TOURNAMENT_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed && parsed.version === 1 && Array.isArray(parsed.stages) && parsed.config) {
      return parsed;
    }
  } catch {}
  return null;
}

function clearAutoAdvanceCountdown() {
  if (autoAdvanceTimerId) {
    clearInterval(autoAdvanceTimerId);
    autoAdvanceTimerId = null;
  }
  autoAdvanceDeadline = 0;
}

function setSidebarTab(tab) {
  sidebarTab = tab === 'tournament' ? 'tournament' : 'free';
  const isTournament = sidebarTab === 'tournament';
  tabFreeConfig?.classList.toggle('active', !isTournament);
  tabFreeConfig?.setAttribute('aria-selected', String(!isTournament));
  tabTournamentCenter?.classList.toggle('active', isTournament);
  tabTournamentCenter?.setAttribute('aria-selected', String(isTournament));

  configDetailsEl?.classList.toggle('hidden', isTournament);
  const showSetup = isTournament && (!tournamentState || tournamentSetupExpanded);
  tournamentSetupCard?.classList.toggle('hidden', !showSetup);

  if (isTournament && selectedFormatId === 'F6_quick_custom') {
    renderTournamentSpecificControls();
  }
}

function getAvailableModelKeys(rulesetFilter = 'all') {
  const keys = [];
  const seen = new Set();
  const baseList = rulesetFilter === 'dual' ? DUAL_VERSION_MODELS : ALL_STANDARD_MODELS;
  for (const k of baseList) {
    if (seen.has(k)) continue;
    const hasClassic = Array.from(aiRegistry.values()).some((e) => e.modelKey === k && e.ruleset === 'classic');
    const hasPu = Array.from(aiRegistry.values()).some((e) => e.modelKey === k && e.ruleset === 'powerup');
    if (rulesetFilter === 'dual' && !(hasClassic && hasPu)) continue;
    if (rulesetFilter === 'powerup' && !hasPu && !hasClassic) continue;
    if (rulesetFilter === 'classic' && !hasClassic) continue;
    seen.add(k);
    keys.push(k);
  }
  return keys.length > 0 ? keys : ['baseline_chaser', 'baseline_patrol'];
}

function buildModelOptionsHtml(modelKeys, selectedKey) {
  return modelKeys
    .map(
      (k) =>
        `<option value="${escapeHtml(k)}" ${k === selectedKey ? 'selected' : ''}>${escapeHtml(formatModelLabel(k))}</option>`
    )
    .join('');
}

function renderFormatGrid() {
  if (!tFormatGrid) return;
  tFormatGrid.innerHTML = FORMAT_META.map(
    (fmt) => `
      <button type="button" class="t-format-btn ${fmt.id === selectedFormatId ? 'active' : ''}" data-format-id="${fmt.id}">
        <div class="t-format-btn-top">
          <span class="t-format-code">${fmt.code}</span>
          <span class="t-format-tag">${escapeHtml(fmt.tag)}</span>
        </div>
        <div class="t-format-name">${escapeHtml(fmt.shortName)}</div>
      </button>
    `
  ).join('');
  const meta = FORMAT_META.find((f) => f.id === selectedFormatId) || FORMAT_META[0];
  if (tFormatDesc) tFormatDesc.textContent = meta.desc;
}

function updateTournamentModifierVisibility() {
  const isF4 = selectedFormatId === 'F4_cross_gen_clash';
  const isF5 = selectedFormatId === 'F5_dual_mode_ironman';
  const isF7Ironman = selectedFormatId === 'F7_doubao_civil_war' && tournamentOpts.f7SubMode === 'ironman';
  const usesPowerup = isF4 || isF5 || isF7Ironman || tournamentOpts.ruleset === 'powerup';

  if (tPuPoolField) {
    tPuPoolField.style.display = usesPowerup ? '' : 'none';
  }
  if (lblTTargetValue && tEndModeSel) {
    lblTTargetValue.textContent =
      tEndModeSel.value === 'fixed_rounds' ? '一共几局 (X)' : '抢到几分 (X)';
  }
  const rps = Math.max(1, parseInt(tRoundsPerStageInp?.value, 10) || 1);
  if (lblTSeriesScoring) {
    lblTSeriesScoring.textContent = rps <= 1 ? '单轮直算 (多轮汇总)' : '多轮汇总方式';
  }
  if (tScoringSel) {
    tScoringSel.disabled = rps <= 1;
  }
  if (tTotalRoundsBadge) {
    const previewCfg = buildCurrentTournamentConfigFromUI();
    const totalR = (previewCfg.stages || []).reduce((acc, s) => acc + (s.matches || 1), 0);
    tTotalRoundsBadge.textContent = `整届共 ${totalR} 轮`;
  }
}

function renderTournamentSpecificControls() {
  if (!tFormatSpecific) return;
  const fmt = selectedFormatId;
  const rs = tournamentOpts.ruleset;
  const allKeys = getAvailableModelKeys(rs === 'powerup' ? 'powerup' : 'classic');
  const dualKeys = getAvailableModelKeys('dual');
  const classicKeys = getAvailableModelKeys('classic');
  const v2Keys = getAvailableModelKeys('dual'); // all V2 models also exist in V1

  let html = '';

  if (fmt === 'F1_tier_championship') {
    html = `
      <div class="t-spec-row">
        <div class="field">
          <label for="t-opt-ruleset">参赛赛道</label>
          <select id="t-opt-ruleset">
            <option value="classic" ${rs === 'classic' ? 'selected' : ''}>⚔️ 经典无道具 (V1)</option>
            <option value="powerup" ${rs === 'powerup' ? 'selected' : ''}>⚡ 道具战 (V2)</option>
          </select>
        </div>
        <div class="field">
          <label for="t-opt-f1-variant">晋级树模式</label>
          <select id="t-opt-f1-variant">
            <option value="direct" ${tournamentOpts.f1Variant === 'direct' ? 'selected' : ''}>标准直通版 (5阶段)</option>
            <option value="wildcard" ${tournamentOpts.f1Variant === 'wildcard' ? 'selected' : ''}>败者组复活赛 (6阶段)</option>
          </select>
        </div>
      </div>
      <div class="t-spec-hint">
        <span>A顶级 / B旗舰 / C普通 / D国产（每组 4P×4局）→ 4强总决赛</span>
      </div>
    `;
  } else if (fmt === 'F2_faction_masters') {
    const isDbFam = tournamentOpts.f2ChinaVariant === 'doubao_family';
    html = `
      <div class="t-spec-row">
        <div class="field">
          <label for="t-opt-ruleset">参赛赛道</label>
          <select id="t-opt-ruleset">
            <option value="classic" ${rs === 'classic' ? 'selected' : ''}>⚔️ 经典无道具 (V1)</option>
            <option value="powerup" ${rs === 'powerup' ? 'selected' : ''}>⚡ 道具战 (V2)</option>
          </select>
        </div>
        <div class="field">
          <label for="t-opt-f2-china">D 组阵营</label>
          <select id="t-opt-f2-china">
            <option value="china_mix" ${!isDbFam ? 'selected' : ''}>🇨🇳 国产联队 (含 Doubao 2.1)</option>
            <option value="doubao_family" ${isDbFam ? 'selected' : ''}>🫘 豆包家族 (Evo/Pro/Turbo/Lite)</option>
          </select>
        </div>
      </div>
      <div class="t-spec-hint">
        <span>🟢 GPT(3P) · 🟣 Gemini(3P) · 🟠 Claude(3P) · ${isDbFam ? '🫘 豆包家族(4P)' : '🔵 国产联队(4P)'} → 族长总决赛</span>
      </div>
    `;
  } else if (fmt === 'F3_1v1_duels') {
    const sub = tournamentOpts.f3SubMode;
    html = `
      <div class="t-spec-row">
        <div class="field">
          <label for="t-opt-ruleset">参赛赛道</label>
          <select id="t-opt-ruleset">
            <option value="classic" ${rs === 'classic' ? 'selected' : ''}>⚔️ 经典无道具 (V1)</option>
            <option value="powerup" ${rs === 'powerup' ? 'selected' : ''}>⚡ 道具战 (V2)</option>
          </select>
        </div>
        <div class="field">
          <label for="t-opt-f3-sub">1v1 子模式</label>
          <select id="t-opt-f3-sub">
            <option value="cup" ${sub === 'cup' ? 'selected' : ''}>🏆 4强淘汰杯 (BO2换先手)</option>
            <option value="koth" ${sub === 'koth' ? 'selected' : ''}>👑 守擂车轮战 (一穿N)</option>
          </select>
        </div>
      </div>
    `;
    if (sub === 'cup') {
      const e = tournamentOpts.cupEntrants;
      html += `
        <div class="t-spec-row">
          <div class="field"><label>半决赛① P1</label><select data-cup-idx="0">${buildModelOptionsHtml(allKeys, e[0])}</select></div>
          <div class="field"><label>半决赛① P2</label><select data-cup-idx="1">${buildModelOptionsHtml(allKeys, e[1])}</select></div>
        </div>
        <div class="t-spec-row">
          <div class="field"><label>半决赛② P1</label><select data-cup-idx="2">${buildModelOptionsHtml(allKeys, e[2])}</select></div>
          <div class="field"><label>半决赛② P2</label><select data-cup-idx="3">${buildModelOptionsHtml(allKeys, e[3])}</select></div>
        </div>
      `;
    } else {
      html += `
        <div class="t-spec-row">
          <div class="field">
            <label for="t-opt-koth-king">初始擂主</label>
            <select id="t-opt-koth-king">${buildModelOptionsHtml(allKeys, tournamentOpts.kothDefender)}</select>
          </div>
          <div class="field">
            <label for="t-opt-koth-count">挑战者队列人数</label>
            <select id="t-opt-koth-count">
              ${[3, 4, 5, 6].map((n) => `<option value="${n}" ${tournamentOpts.kothCount === n ? 'selected' : ''}>一穿 ${n} 挑战 (${n} 轮)</option>`).join('')}
            </select>
          </div>
        </div>
      `;
    }
  } else if (fmt === 'F4_cross_gen_clash') {
    const v1 = tournamentOpts.f4V1Pair;
    const v2 = tournamentOpts.f4V2Pair;
    html = `
      <div class="t-spec-hint" style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
        <span>⚡ 道具模式 V1/V2 混选 · 座次对称轮换</span>
        <button type="button" class="btn btn-xs btn-ghost" id="btn-f4-doubao">🫘 豆包跨代</button>
      </div>
      <div class="t-spec-row">
        <div class="field"><label>⚔️ V1 纯枪法 #1</label><select data-f4-v1="0">${buildModelOptionsHtml(classicKeys, v1[0])}</select></div>
        <div class="field"><label>⚔️ V1 纯枪法 #2</label><select data-f4-v1="1">${buildModelOptionsHtml(classicKeys, v1[1])}</select></div>
      </div>
      <div class="t-spec-row">
        <div class="field"><label>⚡ V2 道具专家 #1</label><select data-f4-v2="0">${buildModelOptionsHtml(v2Keys, v2[0])}</select></div>
        <div class="field"><label>⚡ V2 道具专家 #2</label><select data-f4-v2="1">${buildModelOptionsHtml(v2Keys, v2[1])}</select></div>
      </div>
    `;
  } else if (fmt === 'F5_dual_mode_ironman') {
    const m = tournamentOpts.f5Models;
    html = `
      <div class="t-spec-hint" style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
        <span>上半场 Classic V1 → 中场自动切 PowerUp V2</span>
        <button type="button" class="btn btn-xs btn-ghost" id="btn-f5-doubao">🫘 豆包四车</button>
      </div>
      <div class="t-spec-row">
        <div class="field"><label>铁人 1 号位</label><select data-f5-idx="0">${buildModelOptionsHtml(dualKeys, m[0])}</select></div>
        <div class="field"><label>铁人 2 号位</label><select data-f5-idx="1">${buildModelOptionsHtml(dualKeys, m[1])}</select></div>
      </div>
      <div class="t-spec-row">
        <div class="field"><label>铁人 3 号位</label><select data-f5-idx="2">${buildModelOptionsHtml(dualKeys, m[2])}</select></div>
        <div class="field"><label>铁人 4 号位</label><select data-f5-idx="3">${buildModelOptionsHtml(dualKeys, m[3])}</select></div>
      </div>
    `;
  } else if (fmt === 'F7_doubao_civil_war') {
    const sub = tournamentOpts.f7SubMode || 'series';
    const isIronman = sub === 'ironman';
    html = `
      <div class="t-spec-row ${isIronman ? 'single' : ''}">
        <div class="field">
          <label for="t-opt-f7-sub">豆包内战赛制</label>
          <select id="t-opt-f7-sub">
            <option value="series" ${sub === 'series' ? 'selected' : ''}>🫘 4P 全员大乱斗 (1阶段)</option>
            <option value="ironman" ${sub === 'ironman' ? 'selected' : ''}>🔥 双模铁人内战 (V1→V2)</option>
            <option value="cup" ${sub === 'cup' ? 'selected' : ''}>🏆 1v1 族长淘汰杯 (4阶段)</option>
          </select>
        </div>
        ${
          isIronman
            ? ''
            : `<div class="field">
                <label for="t-opt-ruleset">参赛赛道</label>
                <select id="t-opt-ruleset">
                  <option value="classic" ${rs === 'classic' ? 'selected' : ''}>⚔️ 经典无道具 (V1)</option>
                  <option value="powerup" ${rs === 'powerup' ? 'selected' : ''}>⚡ 道具战 (V2)</option>
                </select>
              </div>`
        }
      </div>
      <div class="t-spec-hint">
        <span>🫘 固定阵容：Doubao Evo · Doubao 2.1 Pro · Doubao Turbo · Doubao Lite</span>
      </div>
    `;
  } else if (fmt === 'F8_doubao_gauntlet') {
    const cr = tournamentOpts.f8ChinaRivals || ['ds_flash', 'glm_5_3'];
    const ar = tournamentOpts.f8ApexRivals || ['gpt_6_2_sol', 'claude_fable_5_2'];
    html = `
      <div class="t-spec-row single">
        <div class="field">
          <label for="t-opt-ruleset">参赛赛道</label>
          <select id="t-opt-ruleset">
            <option value="classic" ${rs === 'classic' ? 'selected' : ''}>⚔️ 经典无道具 (V1)</option>
            <option value="powerup" ${rs === 'powerup' ? 'selected' : ''}>⚡ 道具战 (V2)</option>
          </select>
        </div>
      </div>
      <div class="t-spec-row">
        <div class="field"><label>🇨🇳 第2关守关 #1</label><select data-f8-china="0">${buildModelOptionsHtml(allKeys, cr[0])}</select></div>
        <div class="field"><label>🇨🇳 第2关守关 #2</label><select data-f8-china="1">${buildModelOptionsHtml(allKeys, cr[1])}</select></div>
      </div>
      <div class="t-spec-row">
        <div class="field"><label>👑 第3关巅峰 #1</label><select data-f8-apex="0">${buildModelOptionsHtml(allKeys, ar[0])}</select></div>
        <div class="field"><label>👑 第3关巅峰 #2</label><select data-f8-apex="1">${buildModelOptionsHtml(allKeys, ar[1])}</select></div>
      </div>
      <div class="t-spec-hint">
        <span>🫘 豆包4P选拔(前2) → 🇨🇳 国产突围(前2) → 🏆 终极巅峰外战</span>
      </div>
    `;
  } else if (fmt === 'F6_quick_custom') {
    const curCount = getAiCount();
    const curNames = [];
    for (let i = 0; i < curCount; i++) {
      const entry = aiRegistry.get(selPlayers[i]?.value);
      curNames.push(entry ? formatHudName(entry.name) : `AI ${i + 1}`);
    }
    html = `
      <div class="t-spec-row single">
        <div class="field">
          <label for="t-opt-ruleset">参赛赛道</label>
          <select id="t-opt-ruleset">
            <option value="classic" ${rs === 'classic' ? 'selected' : ''}>⚔️ 经典无道具 (V1)</option>
            <option value="powerup" ${rs === 'powerup' ? 'selected' : ''}>⚡ 道具战 (V2)</option>
          </select>
        </div>
      </div>
      <div class="t-spec-hint">
        <span>当前阵容 (${curCount}P)：${escapeHtml(curNames.join(' vs '))}（轮数/胜负方式/积分策略在下方直接设置）</span>
      </div>
    `;
  }

  tFormatSpecific.innerHTML = html;
  updateTournamentModifierVisibility();

  // Wire dynamic control listeners
  tFormatSpecific.querySelector('#t-opt-ruleset')?.addEventListener('change', (e) => {
    tournamentOpts.ruleset = e.target.value === 'powerup' ? 'powerup' : 'classic';
    if (selectedFormatId === 'F3_1v1_duels') {
      tournamentOpts.kothDefender = tournamentOpts.ruleset === 'powerup' ? 'gpt_6_2_sol' : 'gemini_4_carbon';
    }
    renderTournamentSpecificControls();
  });
  tFormatSpecific.querySelector('#t-opt-f1-variant')?.addEventListener('change', (e) => {
    tournamentOpts.f1Variant = e.target.value === 'wildcard' ? 'wildcard' : 'direct';
    updateTournamentModifierVisibility();
  });
  tFormatSpecific.querySelector('#t-opt-f2-china')?.addEventListener('change', (e) => {
    tournamentOpts.f2ChinaVariant = e.target.value === 'doubao_family' ? 'doubao_family' : 'china_mix';
    renderTournamentSpecificControls();
  });
  tFormatSpecific.querySelector('#t-opt-f3-sub')?.addEventListener('change', (e) => {
    tournamentOpts.f3SubMode = e.target.value === 'koth' ? 'koth' : 'cup';
    renderTournamentSpecificControls();
  });
  tFormatSpecific.querySelector('#btn-f4-doubao')?.addEventListener('click', () => {
    tournamentOpts.f4V1Pair = ['doubao_seed_evolving', 'doubao_seed_2_1_pro'];
    tournamentOpts.f4V2Pair = ['doubao_seed_evolving', 'doubao_seed_2_1_pro'];
    renderTournamentSpecificControls();
  });
  tFormatSpecific.querySelector('#btn-f5-doubao')?.addEventListener('click', () => {
    tournamentOpts.f5Models = ['doubao_seed_evolving', 'doubao_seed_2_1_pro', 'doubao_seed_2_1_turbo', 'doubao_seed_2_1_lite'];
    renderTournamentSpecificControls();
  });
  tFormatSpecific.querySelector('#t-opt-f7-sub')?.addEventListener('change', (e) => {
    tournamentOpts.f7SubMode = e.target.value;
    renderTournamentSpecificControls();
  });
  tFormatSpecific.querySelectorAll('[data-f8-china]').forEach((el) => {
    el.addEventListener('change', () => {
      tournamentOpts.f8ChinaRivals[parseInt(el.dataset.f8China, 10)] = el.value;
    });
  });
  tFormatSpecific.querySelectorAll('[data-f8-apex]').forEach((el) => {
    el.addEventListener('change', () => {
      tournamentOpts.f8ApexRivals[parseInt(el.dataset.f8Apex, 10)] = el.value;
    });
  });
  tFormatSpecific.querySelectorAll('[data-cup-idx]').forEach((el) => {
    el.addEventListener('change', () => {
      const idx = parseInt(el.dataset.cupIdx, 10);
      tournamentOpts.cupEntrants[idx] = el.value;
    });
  });
  tFormatSpecific.querySelector('#t-opt-koth-king')?.addEventListener('change', (e) => {
    tournamentOpts.kothDefender = e.target.value;
  });
  tFormatSpecific.querySelector('#t-opt-koth-count')?.addEventListener('change', (e) => {
    tournamentOpts.kothCount = parseInt(e.target.value, 10) || 5;
  });
  tFormatSpecific.querySelectorAll('[data-f4-v1]').forEach((el) => {
    el.addEventListener('change', () => {
      tournamentOpts.f4V1Pair[parseInt(el.dataset.f4V1, 10)] = el.value;
    });
  });
  tFormatSpecific.querySelectorAll('[data-f4-v2]').forEach((el) => {
    el.addEventListener('change', () => {
      tournamentOpts.f4V2Pair[parseInt(el.dataset.f4V2, 10)] = el.value;
    });
  });
  tFormatSpecific.querySelectorAll('[data-f5-idx]').forEach((el) => {
    el.addEventListener('change', () => {
      tournamentOpts.f5Models[parseInt(el.dataset.f5Idx, 10)] = el.value;
    });
  });
  tFormatSpecific.querySelector('#t-opt-f6-matches')?.addEventListener('change', (e) => {
    tournamentOpts.customMatches = parseInt(e.target.value, 10) || 4;
  });
  tFormatSpecific.querySelector('#t-opt-f6-ft')?.addEventListener('change', (e) => {
    tournamentOpts.customFirstTo = parseInt(e.target.value, 10) || 5;
  });
}

function resolveEntrantToRegistryId(entrant, matchRuleset) {
  // Exact ID match (for F6 custom/imported scripts when ruleset matches or cross-gen allowed)
  if (entrant.id && aiRegistry.has(entrant.id)) {
    const entry = aiRegistry.get(entrant.id);
    if (entry.tier === 'custom' || entry.ruleset === 'any' || entry.ruleset === (entrant.ruleset || matchRuleset)) {
      return entry.id;
    }
  }
  const targetRuleset = entrant.ruleset || matchRuleset || 'classic';
  return pickModelForRuleset(entrant.modelKey, targetRuleset, ['baseline_chaser']);
}

function loadTournamentMatch(plan, { autoPlay = true } = {}) {
  if (!plan || !tournamentState) return;
  clearAutoAdvanceCountdown();

  activeRuleset = plan.ruleset === 'powerup' ? 'powerup' : 'classic';
  ledgerFilterTab = activeRuleset;
  allowCrossGen = Boolean(plan.allowCrossGen);

  if (activeRuleset === 'powerup' && Array.isArray(plan.powerupPool) && plan.powerupPool.length > 0) {
    setSelectedPowerupPool(plan.powerupPool);
  }

  selAiCount.value = String(Math.max(1, Math.min(4, plan.entrants.length)));
  if (Array.from(selMap.options).some((o) => o.value === String(plan.cell))) {
    selMap.value = String(plan.cell);
  } else {
    selMap.value = plan.cell <= 44 ? '40' : '80';
  }
  inpSeed.value = String(plan.seed);
  inpFirstTo.value = String(plan.targetValue || plan.firstTo);
  if (selFreeEndMode) selFreeEndMode.value = plan.endMode || 'first_to';
  if (lblFreeTarget) lblFreeTarget.textContent = plan.endMode === 'fixed_rounds' ? '一共几局' : '抢到几分';
  if (selFreeRoundScoring) selFreeRoundScoring.value = plan.roundScoring || 'survival';
  customSlotColors.fill(null);

  const chosenIds = plan.entrants.map((ent) => resolveEntrantToRegistryId(ent, plan.ruleset));
  updateRulesetUI();
  populateSelects(false, chosenIds);
  for (let i = 0; i < chosenIds.length; i++) {
    if (selPlayers[i]) selPlayers[i].value = chosenIds[i];
  }

  createNewMatch();
  tournamentMatchSettledKey = null;

  if (plan.halftimeSwitch) {
    addLog(
      `[中场换模] ⚔️ Classic V1 → ⚡ PowerUp V2！同 4 模型已按 modelKey 自动切换为道具版脚本`,
      'pickup'
    );
  }
  if (plan.isSuddenDeath) {
    addLog(`[⚡ 突然死亡] BO2 打平，开启抢 3 分加赛轮！`, 'kill');
  }
  const endDesc = plan.endMode === 'fixed_rounds' ? `共${plan.targetValue}局(平加赛)` : `抢${plan.targetValue || plan.firstTo}分`;
  const scDesc = plan.roundScoring === 'combat' ? '战斗分' : '存活分';
  addLog(
    `[赛制 · ${plan.stageShortTitle}] 阶段 ${plan.stageIndex + 1}/${plan.totalStages} · 第 ${plan.matchIndexInStage + 1}/${plan.matchesInStage} 轮 | ${endDesc} · ${scDesc} | Seed=${plan.seed} | ${plan.cell}px | 座次+${plan.rotationSteps}`,
    'round'
  );

  renderTournamentLiveCard();

  if (autoPlay) {
    playing = true;
    accumulator = 0;
    updatePlayButton();
  } else {
    playing = false;
    updatePlayButton();
  }
}

function buildStandingsTableHtml(rows, { isIronman = false, advanceTop = 1, showTeam = false } = {}) {
  if (!rows || rows.length === 0) {
    return '<div class="empty-hint" style="padding:6px;">等待上一阶段晋级名单...</div>';
  }
  if (isIronman) {
    return `
      <table class="t-table">
        <thead>
          <tr><th>#</th><th>模型</th><th>经典</th><th>道具</th><th>总分</th><th>吃鸡</th></tr>
        </thead>
        <tbody>
          ${rows
            .map(
              (r, idx) => `
            <tr class="${idx === 0 ? 'leader qualify' : ''}">
              <td><strong>${r.rank}</strong></td>
              <td title="${escapeHtml(r.modelKey)}">${escapeHtml(r.label)}</td>
              <td>${r.classicPoints}</td>
              <td>${r.powerupPoints}</td>
              <td class="t-pts">${r.points}</td>
              <td>${r.matchWins}</td>
            </tr>
          `
            )
            .join('')}
        </tbody>
      </table>
    `;
  }

  return `
    <table class="t-table">
      <thead>
        <tr><th>#</th><th>模型</th><th>积分</th><th>吃鸡</th><th>小分</th><th>击杀</th></tr>
      </thead>
      <tbody>
        ${rows
          .map((r, idx) => {
            const cls = [idx === 0 ? 'leader' : '', idx < advanceTop ? 'qualify' : '']
              .filter(Boolean)
              .join(' ');
            const teamChip =
              showTeam && r.team
                ? `<span class="t-team-chip ${r.team.toLowerCase()}">${escapeHtml(r.team)}</span>`
                : '';
            return `
              <tr class="${cls}">
                <td><strong>${r.rank}</strong></td>
                <td title="${escapeHtml(r.modelKey)}">${escapeHtml(r.label)}${teamChip}</td>
                <td class="t-pts">${r.points}</td>
                <td>${r.matchWins}</td>
                <td>${r.roundWins}</td>
                <td>${r.kills}</td>
              </tr>
            `;
          })
          .join('')}
      </tbody>
    </table>
  `;
}

function renderTournamentLiveCard() {
  const hasActive = Boolean(tournamentState);
  tournamentLiveCard?.classList.toggle('hidden', !hasActive);
  tTabLiveDot?.classList.toggle(
    'hidden',
    !hasActive || tournamentState.status === 'completed' || tournamentState.status === 'stopped'
  );

  if (!hasActive) {
    if (sidebarTab === 'tournament') {
      tournamentSetupCard?.classList.remove('hidden');
    }
    return;
  }

  const st = tournamentState;
  const plan = getCurrentMatchPlan(st);
  const curStage = st.stages[st.currentStageIndex] || st.stages[st.stages.length - 1];

  // Status badge & title
  if (tLiveTitleEl) tLiveTitleEl.textContent = st.config.name;
  if (tLiveStatusEl) {
    if (st.status === 'completed') {
      tLiveStatusEl.textContent = '🏆 已完赛';
      tLiveStatusEl.className = 't-status-pill completed';
    } else if (st.status === 'between_matches') {
      tLiveStatusEl.textContent = '单局完赛';
      tLiveStatusEl.className = 't-status-pill waiting';
    } else if (st.status === 'stopped') {
      tLiveStatusEl.textContent = '已终止';
      tLiveStatusEl.className = 't-status-pill stopped';
    } else {
      tLiveStatusEl.textContent = '进行中';
      tLiveStatusEl.className = 't-status-pill';
    }
  }

  // Meta progress line
  if (tLiveMetaEl) {
    if (st.status === 'completed') {
      const totalM = st.stages.reduce((a, s) => a + s.matchRecords.length, 0);
      const champ = getOverallStandings(st, st.stages.length - 1)[0];
      tLiveMetaEl.textContent = `全部 ${st.stages.length} 阶段共 ${totalM} 轮已完成 · 总冠军：${champ ? champ.label : '-'}`;
    } else if (plan) {
      const rotTxt = st.config.rotateSeats ? `🔄 座次+${plan.rotationSteps}` : '固定座次';
      const modeTxt = plan.ruleset === 'powerup' ? '⚡道具' : '⚔️经典';
      const endTxt = plan.endMode === 'fixed_rounds' ? `共${plan.targetValue}局` : `抢${plan.targetValue || plan.firstTo}分`;
      const scTxt = plan.roundScoring === 'combat' ? '战斗分' : '存活分';
      const sdTxt = plan.isSuddenDeath ? ' · ⚡加赛轮' : '';
      tLiveMetaEl.textContent = `阶段 ${plan.stageIndex + 1}/${plan.totalStages} (${plan.stageShortTitle}) · 第 ${plan.matchIndexInStage + 1}/${plan.matchesInStage} 轮 · ${modeTxt} · ${endTxt} · ${scTxt} · Seed ${plan.seed} · ${rotTxt}${sdTxt}`;
    } else {
      tLiveMetaEl.textContent = `系列赛已暂停（共 ${st.stages.length} 阶段）`;
    }
  }

  // Stage progression pills
  if (tStagePillsEl) {
    tStagePillsEl.innerHTML = st.stages
      .map((s, idx) => {
        const icon = s.status === 'completed' ? '✓' : idx === st.currentStageIndex && st.status !== 'completed' ? '●' : '○';
        const cls = [
          't-stage-pill',
          s.status === 'completed' ? 'completed' : '',
          idx === st.currentStageIndex && st.status !== 'completed' ? 'active' : '',
          tournamentInspectedStageIdx === idx ? 'inspecting' : '',
        ]
          .filter(Boolean)
          .join(' ');
        return `<button type="button" class="${cls}" data-inspect-stage="${idx}" title="点击查看 ${escapeHtml(s.title)} 积分与晋级">${icon} ${escapeHtml(s.shortTitle)} (${s.matchRecords.length}/${s.matches})</button>`;
      })
      .join('');
  }

  // Inline Stage Bracket / Detail panel (when a stage pill is clicked)
  if (tBracketPanelEl) {
    if (tournamentInspectedStageIdx != null && st.stages[tournamentInspectedStageIdx]) {
      const insp = st.stages[tournamentInspectedStageIdx];
      const notesHtml =
        insp.advancementNotes && insp.advancementNotes.length > 0
          ? `<div class="t-bracket-notes">晋级来源：${escapeHtml(insp.advancementNotes.join(' · '))}</div>`
          : insp.modelsFromStages
            ? `<div class="t-bracket-notes">晋级席位：等待前置小组赛完赛自动填入</div>`
            : '';
      tBracketPanelEl.innerHTML = `
        <div class="t-bracket-head">
          <span>${escapeHtml(insp.title)} (${insp.matchRecords.length}/${insp.matches} 局)</span>
          <button type="button" class="btn btn-xs" id="btn-t-close-bracket">收起</button>
        </div>
        ${notesHtml}
        ${buildStandingsTableHtml(insp.standings, {
          advanceTop: insp.advanceTop,
          showTeam: st.config.formatId === 'F4_cross_gen_clash',
        })}
      `;
      tBracketPanelEl.classList.remove('hidden');
      tBracketPanelEl.querySelector('#btn-t-close-bracket')?.addEventListener('click', () => {
        tournamentInspectedStageIdx = null;
        renderTournamentLiveCard();
      });
    } else {
      tBracketPanelEl.classList.add('hidden');
    }
  }

  // Special format banner (F3-B KOTH / F4 Cross-Gen / F5 Ironman)
  if (tSpecialBannerEl) {
    if (st.koth) {
      const kingLabel = formatModelLabel(st.koth.currentKing);
      const dethroneTxt = st.koth.dethronedBy
        ? ` · ⚔ 终结者：${formatModelLabel(st.koth.dethronedBy)}（原擂主 ${st.koth.initialDefenderStreak} 连胜）`
        : '';
      tSpecialBannerEl.innerHTML = `
        <div>👑 当前擂主：<strong>${escapeHtml(kingLabel)}</strong> · 连胜 <strong>${st.koth.currentStreak}</strong> 轮${escapeHtml(dethroneTxt)}</div>
      `;
      tSpecialBannerEl.classList.remove('hidden');
    } else if (st.config.formatId === 'F4_cross_gen_clash') {
      const f4 = getF4CrossGenSummary(st);
      if (f4) {
        const mvpTxt = f4.mvp ? `🌟 MVP: ${f4.mvp.label} (${f4.mvp.points}分)` : '';
        const wkTxt = f4.weaponKing && f4.weaponKing.weaponKills > 0 ? ` · 🔫 道具杀王: ${f4.weaponKing.label} (${f4.weaponKing.weaponKills})` : '';
        tSpecialBannerEl.innerHTML = `
          <div class="t-faction-bar">
            <span class="t-faction-v1">⚔️ V1 阵营 ${f4.v1.points} 分</span>
            <span>VS</span>
            <span class="t-faction-v2">⚡ V2 阵营 ${f4.v2.points} 分</span>
          </div>
          <div style="font-size:10px;color:var(--muted);">${escapeHtml(mvpTxt + wkTxt)}</div>
        `;
        tSpecialBannerEl.classList.remove('hidden');
      }
    } else if (st.config.formatId === 'F5_dual_mode_ironman') {
      const halfTxt =
        st.status === 'completed'
          ? '🏆 双模铁人赛圆满完赛（经典 V1 + 道具 V2 全 4 局总计）'
          : st.currentStageIndex === 0
            ? '⚔️ 上半场 Classic V1 进行中（第 3 局自动无感切换 PowerUp V2）'
            : '⚡ 下半场 PowerUp V2 进行中（已自动按 modelKey 切换为 V2 脚本）';
      tSpecialBannerEl.innerHTML = `<div>${halfTxt}</div>`;
      tSpecialBannerEl.classList.remove('hidden');
    } else {
      tSpecialBannerEl.classList.add('hidden');
    }
  }

  // Primary live standings table (avoid duplicate table when inspecting the same current stage)
  if (tStandingsWrapEl) {
    const isIronman = Boolean(st.config.sharedLeaderboard);
    const hideDuplicate =
      !isIronman &&
      tournamentInspectedStageIdx != null &&
      tournamentInspectedStageIdx === st.currentStageIndex;
    tStandingsWrapEl.classList.toggle('hidden', hideDuplicate);
    if (!hideDuplicate) {
      const rows = isIronman ? getIronmanStandings(st) : curStage?.standings || [];
      tStandingsWrapEl.innerHTML = buildStandingsTableHtml(rows, {
        isIronman,
        advanceTop: isIronman ? 1 : curStage?.advanceTop || 1,
        showTeam: st.config.formatId === 'F4_cross_gen_clash',
      });
    }
  }

  // Action buttons state
  if (btnTNext) {
    const canNext = st.status === 'between_matches';
    btnTNext.disabled = !canNext;
    if (!autoAdvanceTimerId) {
      btnTNext.textContent = canNext ? '▶ 下一轮' : st.status === 'completed' ? '🏆 已完赛' : '▶ 下一轮';
    }
  }
  if (btnTRerun) {
    btnTRerun.disabled = st.status === 'stopped';
  }
  if (btnTStop) {
    btnTStop.disabled = st.status === 'completed' || st.status === 'stopped';
  }
  if (chkTLiveAuto) {
    chkTLiveAuto.checked = Boolean(st.config.autoAdvance);
  }
  if (tLiveNoteEl) {
    tLiveNoteEl.textContent = st.lastEventNote || '';
    tLiveNoteEl.title = st.lastEventNote || '';
  }

  // Sync setup panel visibility
  if (sidebarTab === 'tournament') {
    tournamentSetupCard?.classList.toggle('hidden', !tournamentSetupExpanded);
  }
  if (btnTToggleSetup) {
    btnTToggleSetup.textContent = tournamentSetupExpanded && sidebarTab === 'tournament' ? '收起配置' : '⚙ 赛制配置';
  }
  // Sync quick speed active highlight
  document.querySelectorAll('.t-spd-btn').forEach((b) => {
    b.classList.toggle('active', Number(b.dataset.tSpeed) === speed);
  });

  // Sync NBA Bracket / Championship Finale buttons
  const isCompleted = st.status === 'completed';
  if (btnTLiveBracket) {
    btnTLiveBracket.textContent = isCompleted ? '🏆 最终赛果' : '🗺️ 对阵图';
    btnTLiveBracket.classList.toggle('pulse-gold', isCompleted);
  }
  if (btnOpenBracket) {
    btnOpenBracket.textContent = isCompleted ? '🏆 最终赛果' : '🗺️ 对阵图';
    btnOpenBracket.classList.toggle('pulse-gold', isCompleted);
  }
  refreshBracketModalIfOpen();
}

function startAutoAdvanceCountdown() {
  clearAutoAdvanceCountdown();
  if (!tournamentState || tournamentState.status !== 'between_matches') return;

  const delayMs = speed >= 30 ? 300 : 2000;
  autoAdvanceDeadline = Date.now() + delayMs;

  const tickCountdown = () => {
    if (!tournamentState || tournamentState.status !== 'between_matches' || !tournamentState.config.autoAdvance) {
      clearAutoAdvanceCountdown();
      renderTournamentLiveCard();
      return;
    }
    const leftMs = autoAdvanceDeadline - Date.now();
    if (leftMs <= 0) {
      clearAutoAdvanceCountdown();
      handleTournamentNextMatch();
      return;
    }
    if (btnTNext) {
      const sec = Math.max(0.1, leftMs / 1000).toFixed(1);
      btnTNext.textContent = `▶ 下一轮 (${sec}s)`;
    }
  };

  tickCountdown();
  autoAdvanceTimerId = setInterval(tickCountdown, 100);
}

function onTournamentMatchEnded() {
  if (!tournamentState || tournamentState.status !== 'running' || !match) return;
  const matchKey = `${tournamentState.tournamentId}_${tournamentState.currentStageIndex}_${tournamentState.currentMatchIndexInStage}_${tournamentState.globalMatchCount}`;
  if (tournamentMatchSettledKey === matchKey) return;
  tournamentMatchSettledKey = matchKey;

  const summary = match.getMatchSummary();
  const res = recordTournamentMatchResult(tournamentState, summary);
  if (!res.settled) return;

  saveTournamentState();

  for (const evText of res.events || []) {
    addLog(`[赛制进展] ${evText}`, 'round');
  }

  // Enrich match-end banner while keeping "赢得比赛" text intact
  const scoreSummary = match.players.map((p) => p.score).join(' : ');
  const winObj = match.players.find((p) => p.id === summary.winnerId);
  const winShort = winObj ? formatHudName(winObj.name) : '平局';
  if (res.tournamentCompleted) {
    const champ = getOverallStandings(tournamentState, tournamentState.stages.length - 1)[0];
    bannerEl.innerHTML = `<h2>🏆 ${escapeHtml(champ ? champ.label : winShort)} 赢得比赛 · 夺得总冠军！</h2><p>${escapeHtml(tournamentState.config.name)} 圆满完赛 · 末局比分 ${scoreSummary} · 按 B 或点击「🏆 最终赛果」查看完整对阵图</p>`;
  } else if (res.suddenDeathTriggered) {
    bannerEl.innerHTML = `<h2>⚡ ${escapeHtml(winShort)} 赢得比赛 · 触发突然死亡抢 3！</h2><p>BO2 积分打平 · 请点击「▶ 下一轮」进入加赛轮</p>`;
  } else if (res.stageCompleted) {
    bannerEl.innerHTML = `<h2>🏆 ${escapeHtml(winShort)} 赢得比赛 · 本阶段完赛！</h2><p>晋级名单已自动生成 · 点击「▶ 下一轮」进入下一阶段</p>`;
  } else {
    bannerEl.innerHTML = `<h2>🏆 ${escapeHtml(winShort)} 赢得比赛！</h2><p>本轮已结算 (${scoreSummary}) · 点击「▶ 下一轮」继续轮换开战</p>`;
  }
  bannerEl.classList.remove('hidden');

  renderTournamentLiveCard();

  if (res.tournamentCompleted) {
    if (finaleModalTimerId) clearTimeout(finaleModalTimerId);
    finaleModalTimerId = setTimeout(() => {
      finaleModalTimerId = null;
      if (tournamentState && tournamentState.status === 'completed') {
        openBracketModal({ preview: false });
      }
    }, 850);
  } else if (tournamentState.config.autoAdvance) {
    startAutoAdvanceCountdown();
  }
}

function handleTournamentNextMatch() {
  clearAutoAdvanceCountdown();
  if (!tournamentState || tournamentState.status !== 'between_matches') return;
  const nextPlan = advanceToNextMatch(tournamentState);
  saveTournamentState();
  if (!nextPlan) {
    renderTournamentLiveCard();
    return;
  }
  tournamentInspectedStageIdx = null;
  loadTournamentMatch(nextPlan, { autoPlay: true });
}

let bracketModalPreviewMode = false;
let finaleModalTimerId = null;

function buildCurrentTournamentConfigFromUI() {
  const roundsPerStage = Math.max(1, Math.min(20, parseInt(tRoundsPerStageInp?.value, 10) || 1));
  const endMode = tEndModeSel?.value === 'fixed_rounds' ? 'fixed_rounds' : 'first_to';
  const targetValue = Math.max(1, Math.min(99, parseInt(tTargetValueInp?.value, 10) || 5));
  const roundScoring = tRoundScoringSel?.value === 'combat' ? 'combat' : 'survival';
  const scoring = roundsPerStage <= 1 ? 'cumulative' : (tScoringSel?.value || 'cumulative');
  const mapMode = tMapModeSel?.value || 'wide';
  const powerupPoolPreset = tPuPoolSel?.value || 'standard';
  const baseSeed = tBaseSeedInp?.value?.trim() || '20261130';
  const rotateSeats = chkTRotate ? chkTRotate.checked : true;
  const autoAdvance = chkTAuto ? chkTAuto.checked : false;

  // Gather current slot models for F6
  let customModels = null;
  if (selectedFormatId === 'F6_quick_custom') {
    const count = getAiCount();
    customModels = [];
    for (let i = 0; i < count; i++) {
      const entry = aiRegistry.get(selPlayers[i]?.value);
      if (entry) {
        customModels.push({
          modelKey: entry.modelKey || entry.name,
          id: entry.id,
          ruleset: allowCrossGen ? entry.ruleset : tournamentOpts.ruleset,
          label: formatHudName(entry.name),
        });
      }
    }
  }

  return buildFormatConfig(selectedFormatId, {
    ruleset: tournamentOpts.ruleset,
    f1Variant: tournamentOpts.f1Variant,
    f2ChinaVariant: tournamentOpts.f2ChinaVariant,
    f3SubMode: tournamentOpts.f3SubMode,
    cupEntrants: tournamentOpts.cupEntrants.slice(),
    kothDefender: tournamentOpts.kothDefender,
    kothCount: tournamentOpts.kothCount,
    f4V1Pair: tournamentOpts.f4V1Pair.slice(),
    f4V2Pair: tournamentOpts.f4V2Pair.slice(),
    f5Models: tournamentOpts.f5Models.slice(),
    f7SubMode: tournamentOpts.f7SubMode,
    f8ChinaRivals: tournamentOpts.f8ChinaRivals.slice(),
    f8ApexRivals: tournamentOpts.f8ApexRivals.slice(),
    customMatches: roundsPerStage,
    customFirstTo: targetValue,
    customModels,
    allowCrossGen: selectedFormatId === 'F6_quick_custom' ? allowCrossGen : undefined,
    roundsPerStage,
    endMode,
    targetValue,
    roundScoring,
    scoring,
    mapMode,
    powerupPoolPreset,
    baseSeed,
    rotateSeats,
    autoAdvance,
  });
}

function exportTournamentReportJson() {
  if (!tournamentState) return;
  const report = buildTournamentExportReport(tournamentState);
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `tank_tournament_${tournamentState.config.formatId}_seed${tournamentState.config.baseSeed}.json`;
  a.click();
  URL.revokeObjectURL(url);
}

function renderBracketModalContent() {
  if (!bracketModal || !bracketModalBody) return;
  const usePreview = bracketModalPreviewMode || !tournamentState;
  const state = usePreview ? createTournamentState(buildCurrentTournamentConfigFromUI()) : tournamentState;
  const isCompleted = !usePreview && state.status === 'completed';
  const isBetween = !usePreview && state.status === 'between_matches';

  if (bracketModePill) {
    if (usePreview) {
      bracketModePill.textContent = 'PREVIEW · 赛前预览';
      bracketModePill.className = 'bk-mode-pill';
    } else if (isCompleted) {
      bracketModePill.textContent = '🏆 FINAL · 圆满完赛';
      bracketModePill.className = 'bk-mode-pill completed';
    } else if (state.status === 'stopped') {
      bracketModePill.textContent = '已终止';
      bracketModePill.className = 'bk-mode-pill';
    } else {
      bracketModePill.textContent = '● LIVE · 激战中';
      bracketModePill.className = 'bk-mode-pill live';
    }
  }

  if (bracketModalTitle) {
    bracketModalTitle.textContent = isCompleted
      ? `🏆 ${state.config.name} · 最终赛果与晋级对阵图`
      : `🏟️ ${state.config.name} · 对阵图`;
  }

  if (bracketModalMeta) {
    const modeLabel =
      state.config.formatId === 'F5_dual_mode_ironman'
        ? '经典+道具双模'
        : state.config.ruleset === 'powerup'
          ? '⚡ 道具战 (V2)'
          : '⚔️ 经典无道具 (V1)';
    const tv = state.config.targetValue || state.config.firstTo || 5;
    const endLabel = state.config.endMode === 'fixed_rounds' ? `每轮${tv}局(平加赛)` : `每轮抢${tv}分`;
    const rScoreLabel = state.config.roundScoring === 'combat' ? 'B·战斗分' : 'A·存活分';
    const totalScheduled = state.stages.reduce((acc, s) => acc + s.matches, 0);
    const totalDone = state.stages.reduce((acc, s) => acc + s.matchRecords.length, 0);
    bracketModalMeta.textContent = `${modeLabel} · ${endLabel} · ${rScoreLabel} · Seed ${state.config.baseSeed} · 进度 ${usePreview ? `共 ${totalScheduled} 轮` : `${totalDone}/${totalScheduled} 轮`}`;
  }

  bracketModalBody.innerHTML = renderBracketBoardHtml(state, { isPreview: usePreview });

  if (bracketFooterHint) {
    bracketFooterHint.textContent = usePreview
      ? '赛前预览模式 · 确认对阵无误后点击右侧「🚀 按此对阵图开赛」即可一键启动'
      : isCompleted
        ? '🏆 整届赛事已完赛 · 可导出完整 JSON 赛报或换新种子再来一届'
        : '实时同步赛况 · 快捷键 B 随时打开或关闭对阵图';
  }

  btnBracketStart?.classList.toggle('hidden', !usePreview);
  btnBracketNext?.classList.toggle('hidden', usePreview || !isBetween);
  btnBracketExport?.classList.toggle('hidden', usePreview);
  btnBracketRematch?.classList.toggle('hidden', usePreview || !isCompleted);
}

function openBracketModal({ preview = false } = {}) {
  if (!bracketModal) return;
  bracketModalPreviewMode = Boolean(preview || !tournamentState);
  renderBracketModalContent();
  bracketModal.classList.remove('hidden');
}

function closeBracketModal() {
  bracketModal?.classList.add('hidden');
}

function toggleBracketModal() {
  if (!bracketModal) return;
  if (!bracketModal.classList.contains('hidden')) {
    closeBracketModal();
  } else {
    openBracketModal({ preview: !tournamentState });
  }
}

function refreshBracketModalIfOpen() {
  if (bracketModal && !bracketModal.classList.contains('hidden')) {
    renderBracketModalContent();
  }
}

function startNewTournamentFromUI() {
  clearAutoAdvanceCountdown();
  if (finaleModalTimerId) {
    clearTimeout(finaleModalTimerId);
    finaleModalTimerId = null;
  }
  const config = buildCurrentTournamentConfigFromUI();
  tournamentState = createTournamentState(config);
  tournamentInspectedStageIdx = null;
  tournamentSetupExpanded = false;
  bracketModalPreviewMode = false;
  closeBracketModal();
  saveTournamentState();

  const firstPlan = getCurrentMatchPlan(tournamentState);
  loadTournamentMatch(firstPlan, { autoPlay: true });
}

function wireTournamentUIEvents() {
  tabFreeConfig?.addEventListener('click', () => setSidebarTab('free'));
  tabTournamentCenter?.addEventListener('click', () => setSidebarTab('tournament'));

  tFormatGrid?.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-format-id]');
    if (!btn) return;
    selectedFormatId = btn.dataset.formatId;
    renderFormatGrid();
    renderTournamentSpecificControls();
  });

  for (const el of [tRoundsPerStageInp, tEndModeSel, tTargetValueInp, tRoundScoringSel, tScoringSel].filter(Boolean)) {
    el.addEventListener('input', updateTournamentModifierVisibility);
    el.addEventListener('change', updateTournamentModifierVisibility);
  }

  btnTRandSeed?.addEventListener('click', () => {
    if (tBaseSeedInp) {
      tBaseSeedInp.value = String(Math.floor(10000000 + Math.random() * 89999999));
    }
  });

  btnTDefaults?.addEventListener('click', () => {
    tournamentOpts = createDefaultTournamentOptions();
    if (tRoundsPerStageInp) tRoundsPerStageInp.value = '1';
    if (tEndModeSel) tEndModeSel.value = 'first_to';
    if (tTargetValueInp) tTargetValueInp.value = '5';
    if (tRoundScoringSel) tRoundScoringSel.value = 'survival';
    if (tScoringSel) tScoringSel.value = 'cumulative';
    if (tMapModeSel) tMapModeSel.value = 'wide';
    if (tPuPoolSel) tPuPoolSel.value = 'standard';
    if (tBaseSeedInp) tBaseSeedInp.value = '20261130';
    if (chkTRotate) chkTRotate.checked = true;
    if (chkTAuto) chkTAuto.checked = false;
    renderFormatGrid();
    renderTournamentSpecificControls();
  });

  btnTStart?.addEventListener('click', startNewTournamentFromUI);
  btnTPreviewBracket?.addEventListener('click', () => openBracketModal({ preview: true }));
  btnTLiveBracket?.addEventListener('click', () => openBracketModal({ preview: false }));
  btnOpenBracket?.addEventListener('click', () => {
    if (!tournamentState && sidebarTab !== 'tournament') {
      setSidebarTab('tournament');
    }
    openBracketModal({ preview: !tournamentState });
  });

  btnBracketClose?.addEventListener('click', closeBracketModal);
  btnBracketDismiss?.addEventListener('click', closeBracketModal);
  bracketBackdrop?.addEventListener('click', closeBracketModal);
  btnBracketStart?.addEventListener('click', () => {
    startNewTournamentFromUI();
  });
  btnBracketNext?.addEventListener('click', () => {
    closeBracketModal();
    handleTournamentNextMatch();
  });
  btnBracketExport?.addEventListener('click', exportTournamentReportJson);
  btnBracketRematch?.addEventListener('click', () => {
    if (tBaseSeedInp) {
      tBaseSeedInp.value = String(Math.floor(10000000 + Math.random() * 89999999));
    }
    startNewTournamentFromUI();
  });

  btnTToggleSetup?.addEventListener('click', () => {
    if (sidebarTab !== 'tournament') {
      tournamentSetupExpanded = true;
      setSidebarTab('tournament');
    } else {
      tournamentSetupExpanded = !tournamentSetupExpanded;
      tournamentSetupCard?.classList.toggle('hidden', !tournamentSetupExpanded);
    }
    renderTournamentLiveCard();
  });

  tStagePillsEl?.addEventListener('click', (e) => {
    const pill = e.target.closest('[data-inspect-stage]');
    if (!pill) return;
    const idx = parseInt(pill.dataset.inspectStage, 10);
    tournamentInspectedStageIdx = tournamentInspectedStageIdx === idx ? null : idx;
    renderTournamentLiveCard();
  });

  btnTNext?.addEventListener('click', handleTournamentNextMatch);

  document.querySelectorAll('.t-spd-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      setSpeed(btn.dataset.tSpeed);
    });
  });

  btnTRerun?.addEventListener('click', () => {
    if (!tournamentState) return;
    clearAutoAdvanceCountdown();
    const rerunPlan = rollbackLastMatchForRerun(tournamentState);
    if (!rerunPlan) return;
    saveTournamentState();
    addLog(`[赛制重跑] 已重置本局，准备重打 Seed=${rerunPlan.seed}`, 'round');
    loadTournamentMatch(rerunPlan, { autoPlay: true });
  });

  btnTExport?.addEventListener('click', exportTournamentReportJson);

  btnTStop?.addEventListener('click', () => {
    if (!tournamentState) return;
    clearAutoAdvanceCountdown();
    playing = false;
    updatePlayButton();
    tournamentState.status = 'stopped';
    saveTournamentState();
    addLog(`[赛制终止] 已手动终止「${tournamentState.config.name}」`, 'round');
    renderTournamentLiveCard();
  });

  btnTReset?.addEventListener('click', () => {
    clearAutoAdvanceCountdown();
    if (finaleModalTimerId) {
      clearTimeout(finaleModalTimerId);
      finaleModalTimerId = null;
    }
    playing = false;
    updatePlayButton();
    tournamentState = null;
    tournamentMatchSettledKey = null;
    tournamentInspectedStageIdx = null;
    tournamentSetupExpanded = true;
    closeBracketModal();
    if (btnOpenBracket) {
      btnOpenBracket.textContent = '🗺️ 对阵图';
      btnOpenBracket.classList.remove('pulse-gold');
    }
    saveTournamentState();
    renderTournamentLiveCard();
    addLog('[赛制重置] 已清除当前系列赛进度', 'round');
  });

  chkTLiveAuto?.addEventListener('change', () => {
    if (!tournamentState) return;
    tournamentState.config.autoAdvance = Boolean(chkTLiveAuto.checked);
    saveTournamentState();
    if (tournamentState.config.autoAdvance && tournamentState.status === 'between_matches') {
      startAutoAdvanceCountdown();
    } else {
      clearAutoAdvanceCountdown();
      renderTournamentLiveCard();
    }
  });
}

// Boot: load built-in AIs & apply URL params
async function boot() {
  const params = new URLSearchParams(window.location.search);
  const urlAisParam = params.get('ais');
  const requestedUrlIds = urlAisParam
    ? urlAisParam.split(',').map((s) => s.trim()).filter(Boolean)
    : [];
  const hasExplicitUrlMatchParams = Boolean(
    params.get('seed') ||
      params.get('map') ||
      params.get('cell') ||
      params.get('mode') ||
      params.get('ais') ||
      params.get('powerups') ||
      params.get('ruleset') ||
      params.get('firstTo') ||
      params.get('players')
  );

  // Read optional powerup manifest to avoid HTTP 404 console noise for not-yet-generated V2 scripts
  let powerupManifestFiles = null;
  try {
    const mfResp = await fetch('../ais_powerup/manifest.json');
    if (mfResp.ok) {
      const mf = await mfResp.json();
      if (mf && Array.isArray(mf.files)) {
        powerupManifestFiles = new Set(mf.files.map((f) => String(f)));
      }
    }
  } catch {}

  for (const item of BUILTIN_AIS) {
    if (item.url.startsWith('../ais_powerup/') && powerupManifestFiles) {
      const fileName = item.url.split('/').pop();
      const explicitlyRequested =
        requestedUrlIds.includes(item.id) || requestedUrlIds.includes(item.name);
      if (!powerupManifestFiles.has(fileName) && !explicitlyRequested) {
        continue;
      }
    }
    try {
      const resp = await fetch(item.url);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const source = await resp.text();
      aiRegistry.set(item.id, {
        id: item.id,
        modelKey: item.modelKey || item.id,
        name: item.name,
        tier: item.tier || 'custom',
        ruleset: item.ruleset || 'classic',
        source,
      });
    } catch (err) {
      if (!item.optional) {
        addLog(`[BOOT WARN] 无法加载 ${item.url}: ${err.message}`, 'error');
      }
    }
  }

  // Parse URL ruleset / powerup pool / cross-gen params before initial select population
  const powerupsParam = params.get('powerups');
  const rulesetParam = params.get('ruleset');
  if (
    rulesetParam === 'powerup' ||
    powerupsParam === '1' ||
    powerupsParam === 'true'
  ) {
    activeRuleset = 'powerup';
    ledgerFilterTab = 'powerup';
  }
  const poolParam = params.get('pool');
  if (poolParam) {
    setSelectedPowerupPool(poolParam.split(','));
  }
  const crossGenParam = params.get('allowCrossGen');
  if (crossGenParam === '1' || crossGenParam === 'true') {
    allowCrossGen = true;
  }

  updateRulesetUI();
  populateSelects(false);
  updateLedgerBadge();

  const pCountParam = parseInt(params.get('players') || params.get('aisCount') || '', 10);
  if (Number.isFinite(pCountParam) && pCountParam >= 1 && pCountParam <= 4) {
    selAiCount.value = String(pCountParam);
  } else if (params.get('mode') === 'ffa') {
    selAiCount.value = '4';
  } else if (requestedUrlIds.length >= 1 && requestedUrlIds.length <= 4) {
    selAiCount.value = String(requestedUrlIds.length);
  }
  if (params.get('seed')) inpSeed.value = params.get('seed');

  const mapParam = params.get('cell') || params.get('map');
  if (mapParam === 'wide') selMap.value = '80';
  else if (mapParam === 'narrow') selMap.value = '40';
  else if (mapParam && Array.from(selMap.options).some((o) => o.value === String(mapParam))) {
    selMap.value = String(mapParam);
  }

  if (params.get('firstTo')) {
    const ft = parseInt(params.get('firstTo'), 10);
    if (Number.isFinite(ft) && ft >= 1) inpFirstTo.value = String(ft);
  }

  // Optional direct slot assignment via ?ais=id1,id2,...
  if (requestedUrlIds.length > 0) {
    const resolvedIds = [];
    for (const token of requestedUrlIds.slice(0, 4)) {
      let found = aiRegistry.get(token);
      if (!found) {
        found = Array.from(aiRegistry.values()).find((e) => e.name === token);
      }
      if (found) resolvedIds.push(found.id);
    }
    if (resolvedIds.length > 0) {
      populateSelects(true, resolvedIds);
      for (let i = 0; i < resolvedIds.length; i++) {
        if (selPlayers[i]) selPlayers[i].value = resolvedIds[i];
      }
    }
  }

  // Initialize Tournament Center UI
  tournamentOpts = createDefaultTournamentOptions();
  renderFormatGrid();
  renderTournamentSpecificControls();
  wireTournamentUIEvents();

  // Restore persisted tournament only if not launched with explicit URL match overrides
  const savedTournament = !hasExplicitUrlMatchParams ? loadSavedTournamentState() : null;
  if (savedTournament) {
    tournamentState = savedTournament;
    tournamentSetupExpanded = false;
    setSidebarTab('tournament');
    const plan = getCurrentMatchPlan(tournamentState);
    if (plan && tournamentState.status === 'running') {
      loadTournamentMatch(plan, { autoPlay: false });
      addLog(`[进度恢复] 已恢复系列赛「${tournamentState.config.name}」，点击 ▶ 开始继续`, 'round');
    } else {
      createNewMatch();
      renderTournamentLiveCard();
      addLog(`[进度恢复] 已恢复系列赛「${tournamentState.config.name}」`, 'round');
    }
  } else {
    setSidebarTab('free');
    createNewMatch();
    renderTournamentLiveCard();
  }

  requestAnimationFrame(tickRaf);
}

boot();
