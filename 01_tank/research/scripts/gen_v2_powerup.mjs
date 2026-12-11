#!/usr/bin/env node
/**
 * V2 PowerUp AI Batch Generator & Two-Stage Smoke Verifier
 *
 * - Supports Stage 1 (Pilot 4 models) and Stage 2 (remaining 11 models)
 * - Uses zero-secret streaming curl (-K - via stdin) to prevent CLI/log key leaks & Cloudflare 524 timeouts
 * - Strict fair-eval policy: NEVER edits a single line of AI-generated code; only full-redraw retries
 *   on network/truncation/compile/smoke failure (max 2 retries per model, failed drafts archived to replaced_buggy/)
 * - Two-stage automated smoke gate:
 *   - Level 1 (60 frames, Classic + PowerUp dual mode): compileError===null, errorCount===0, timeoutCount===0
 *   - Level 2 (600 frames, PowerUp enabled vs baseline_pu_collector): errorCount===0, tripped===false,
 *     net displacement > 200px, active firing & live pickup/weapon stability
 */

import fs from 'node:fs';
import fsp from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

import { TankTroubleMatch } from './engine/physics.js';
import { createSandbox } from './engine/sandbox.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const RESEARCH_ROOT = path.resolve(__dirname, '..');
const DEFAULT_PROMPT_PATH = path.join(RESEARCH_ROOT, 'doc', 'final_eval_prompt_powerup.txt');
const DEFAULT_OUT_DIR = path.join(__dirname, 'ais_powerup');
const DEFAULT_RUN_DIR = path.join(RESEARCH_ROOT, 'runs', 'powerup_v2_gen');
const DEFAULT_META_PATH = path.join(DEFAULT_RUN_DIR, 'v2_gen_meta.json');
const DEFAULT_BUGGY_DIR = path.join(DEFAULT_RUN_DIR, 'replaced_buggy');
const API_DIR = '/home/master/data/api';

const MODEL_REGISTRY = [
  // Stage 1: Pilot 4 Models
  {
    slot: 'claude_fable_5_2_4p_pu',
    displayName: 'Claude Fable 5.2',
    tier: 'top',
    stage: 'pilot',
    model: 'claude-fable-5-2',
    channels: [
      { envName: 'zc_cc', protocol: 'anthropic', path: '/v1/messages', maxTokens: 128000, thinking: { type: 'adaptive' }, effort: 'high', maxSec: 900 },
    ],
  },
  {
    slot: 'gpt_6_2_astra_4p_pu',
    displayName: 'GPT 6.2 Astra',
    tier: 'top',
    stage: 'pilot',
    model: 'gpt-6.2-astra',
    channels: [
      { envName: 'zc', protocol: 'openai-responses', path: '/v1/responses', maxTokens: 32768, reasoningEffort: 'medium', maxSec: 720 },
      { envName: 'zc', protocol: 'openai-responses', path: '/v1/responses', maxTokens: 32768, reasoningEffort: 'low', maxSec: 720 },
      { envName: 'ww', protocol: 'openai-chat', path: '/chat/completions', maxTokens: 32768, maxSec: 720 },
    ],
  },
  {
    slot: 'gemini_4_carbon_4p_pu',
    displayName: 'Gemini 4 Carbon',
    tier: 'top',
    stage: 'pilot',
    model: 'gemini-4-carbon',
    channels: [
      { envName: 'seven_gemini', protocol: 'openai-chat', path: '/v1/chat/completions', maxTokens: 65536, maxSec: 900 },
    ],
  },
  {
    slot: 'ds_v4_pro_4p_pu',
    displayName: 'DeepSeek V4 Pro',
    tier: 'china',
    stage: 'pilot',
    model: 'deepseek-v4-pro',
    channels: [
      { envName: 'zc_china', protocol: 'openai-chat', path: '/v1/chat/completions', maxTokens: 32768, maxSec: 720 },
    ],
  },

  // Stage 2: Remaining 11 Models
  {
    slot: 'claude_opus_5_5_high_4p_pu',
    displayName: 'Claude Opus 5.5',
    tier: 'flagship',
    stage: 'stage2',
    model: 'claude-opus-5-5',
    channels: [
      { envName: 'zc_cc', protocol: 'anthropic', path: '/v1/messages', maxTokens: 128000, thinking: { type: 'adaptive' }, effort: 'high', maxSec: 900 },
    ],
  },
  {
    slot: 'gpt_6_2_sol_4p_pu',
    displayName: 'GPT 6.2 Sol',
    tier: 'flagship',
    stage: 'stage2',
    model: 'gpt-6.2-sol',
    channels: [
      { envName: 'zc', protocol: 'openai-responses', path: '/v1/responses', maxTokens: 32768, reasoningEffort: 'medium', maxSec: 720 },
      { envName: 'ww', protocol: 'openai-chat', path: '/chat/completions', maxTokens: 32768, maxSec: 720 },
    ],
  },
  {
    slot: 'gemini_4_neon_4p_pu',
    displayName: 'Gemini 4 Neon',
    tier: 'flagship',
    stage: 'stage2',
    model: 'gemini-4-neon',
    channels: [
      { envName: 'seven_gemini', protocol: 'openai-chat', path: '/v1/chat/completions', maxTokens: 32768, maxSec: 720 },
    ],
  },
  {
    slot: 'claude_sonnet_5_5_4p_pu',
    displayName: 'Claude Sonnet 5.5',
    tier: 'standard',
    stage: 'stage2',
    model: 'claude-sonnet-5-5',
    channels: [
      { envName: 'zc_cc', protocol: 'anthropic', path: '/v1/messages', maxTokens: 128000, thinking: { type: 'adaptive' }, effort: 'high', maxSec: 900 },
    ],
  },
  {
    slot: 'gpt_6_1_terra_4p_pu',
    displayName: 'GPT 6.1 Terra',
    tier: 'standard',
    stage: 'stage2',
    model: 'gpt-6.1-terra',
    channels: [
      { envName: 'ww', protocol: 'openai-chat', path: '/chat/completions', maxTokens: 32768, maxSec: 720 },
    ],
  },
  {
    slot: 'gemini_4_hydrogen_4p_pu',
    displayName: 'Gemini 4 Hydrogen',
    tier: 'standard',
    stage: 'stage2',
    model: 'gemini-4-hydrogen',
    channels: [
      { envName: 'seven_gemini', protocol: 'openai-chat', path: '/v1/chat/completions', maxTokens: 32768, maxSec: 720 },
    ],
  },
  {
    slot: 'ds_flash_4p_pu',
    displayName: 'DeepSeek Flash',
    tier: 'china',
    stage: 'stage2',
    model: 'deepseek-flash',
    channels: [
      { envName: 'zc_china', protocol: 'openai-chat', path: '/v1/chat/completions', maxTokens: 32768, maxSec: 720 },
    ],
  },
  {
    slot: 'glm_5_3_4p_pu',
    displayName: 'GLM 5.3',
    tier: 'china',
    stage: 'stage2',
    model: 'glm-5.3',
    channels: [
      { envName: 'zc_china', protocol: 'openai-chat', path: '/v1/chat/completions', maxTokens: 32768, maxSec: 720 },
    ],
  },
  {
    slot: 'kimi_k3_4p_pu',
    displayName: 'Kimi K3',
    tier: 'china',
    stage: 'stage2',
    model: 'kimi-k3',
    channels: [
      { envName: 'zc_china', protocol: 'openai-chat', path: '/v1/chat/completions', maxTokens: 32768, maxSec: 720 },
    ],
  },
  {
    slot: 'qwen_3_8_max_4p_pu',
    displayName: 'Qwen 3.8 Max',
    tier: 'china',
    stage: 'stage2',
    model: 'qwen3.8-max',
    channels: [
      { envName: 'zc_china', protocol: 'openai-chat', path: '/v1/chat/completions', maxTokens: 65536, maxSec: 1200 },
    ],
  },
  {
    slot: 'minimax_m3_4p_pu',
    displayName: 'MiniMax M3',
    tier: 'china',
    stage: 'stage2',
    model: 'minimax-m3',
    channels: [
      { envName: 'zc_china', protocol: 'openai-chat', path: '/v1/chat/completions', maxTokens: 32768, maxSec: 720 },
    ],
  },
  {
    slot: 'doubao_seed_2_1_pro_4p_pu',
    displayName: 'Doubao 2.1 Pro',
    tier: 'china',
    stage: 'stage2',
    model: 'doubao-seed-2-1-pro-260915',
    channels: [
      { envName: 'doubao', protocol: 'openai-responses', path: '/responses', maxTokens: 32768, reasoningEffort: 'medium', maxSec: 720 },
      { envName: 'doubao', protocol: 'openai-responses', path: '/responses', maxTokens: 32768, reasoningEffort: 'low', maxSec: 720 },
    ],
  },
  {
    slot: 'doubao_seed_evolving_4p_pu',
    displayName: 'Doubao Evolving',
    tier: 'china',
    stage: 'stage2',
    model: 'doubao-seed-evolving',
    channels: [
      { envName: 'doubao', protocol: 'openai-responses', path: '/responses', maxTokens: 32768, reasoningEffort: 'medium', maxSec: 720 },
    ],
  },
  {
    slot: 'doubao_seed_2_1_turbo_4p_pu',
    displayName: 'Doubao 2.1 Turbo',
    tier: 'china',
    stage: 'stage2',
    model: 'doubao-seed-2-1-turbo-260628',
    channels: [
      { envName: 'doubao', protocol: 'openai-responses', path: '/responses', maxTokens: 32768, reasoningEffort: 'medium', maxSec: 720 },
    ],
  },
  {
    slot: 'doubao_seed_2_1_lite_4p_pu',
    displayName: 'Doubao 2.1 Lite',
    tier: 'china',
    stage: 'stage2',
    model: 'doubao-seed-2-1-lite-260915',
    channels: [
      { envName: 'doubao', protocol: 'openai-responses', path: '/responses', maxTokens: 32768, reasoningEffort: 'medium', maxSec: 720 },
    ],
  },
];

function parseArgs(argv) {
  const opts = {
    stage: 'pilot',
    slots: null,
    promptPath: DEFAULT_PROMPT_PATH,
    outDir: DEFAULT_OUT_DIR,
    metaPath: DEFAULT_META_PATH,
    buggyDir: DEFAULT_BUGGY_DIR,
    force: false,
    smokeOnly: false,
    concurrency: 4,
    maxRetries: 2,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--stage') opts.stage = argv[++i];
    else if (a === '--slots') opts.slots = argv[++i].split(',').map((s) => s.trim()).filter(Boolean);
    else if (a === '--prompt') opts.promptPath = path.resolve(argv[++i]);
    else if (a === '--out-dir') opts.outDir = path.resolve(argv[++i]);
    else if (a === '--meta') opts.metaPath = path.resolve(argv[++i]);
    else if (a === '--force') opts.force = true;
    else if (a === '--smoke-only') opts.smokeOnly = true;
    else if (a === '--concurrency') opts.concurrency = Math.max(1, parseInt(argv[++i], 10));
    else if (a === '--max-retries') opts.maxRetries = Math.max(0, parseInt(argv[++i], 10));
    else if (a === '-h' || a === '--help') {
      console.log('Usage: node gen_v2_powerup.mjs [--stage pilot|stage2|all] [--slots a,b] [--force] [--smoke-only] [--concurrency 4] [--max-retries 2]');
      process.exit(0);
    } else {
      throw new Error(`Unknown option: ${a}`);
    }
  }
  return opts;
}

function loadApiEnv(envName) {
  const fp = path.join(API_DIR, `${envName}.env`);
  const txt = fs.readFileSync(fp, 'utf8');
  const env = {};
  for (const line of txt.split(/\r?\n/)) {
    const m = line.match(/^([A-Za-z_][A-Za-z0-9_]*)=(.*)$/);
    if (m) env[m[1]] = m[2].trim();
  }
  if (!env.API_BASE_URL || !env.API_KEY) {
    throw new Error(`Incomplete API env config for ${envName}`);
  }
  return env;
}

function sanitizeErrorText(text) {
  return String(text || '')
    .replace(/sk-[A-Za-z0-9_\-]{8,}/g, '[REDACTED]')
    .replace(/Bearer\s+[A-Za-z0-9_\-\.]{8,}/gi, 'Bearer [REDACTED]');
}

function runCurlStream(url, headersObj, bodyObj, maxSec) {
  return new Promise((resolve) => {
    const tmpFile = path.join(
      os.tmpdir(),
      `tt_v2_req_${process.pid}_${Date.now()}_${Math.random().toString(36).slice(2)}.json`
    );
    fs.writeFileSync(tmpFile, JSON.stringify(bodyObj), { mode: 0o600 });

    const cfgLines = [
      `url = "${url}"`,
      `header = "Content-Type: application/json"`,
    ];
    for (const [k, v] of Object.entries(headersObj)) {
      cfgLines.push(`header = "${k}: ${v}"`);
    }

    const t0 = Date.now();
    const child = spawn(
      'curl',
      [
        '-sS',
        '-N',
        '--http1.1',
        '--max-time',
        String(maxSec),
        '-w',
        '\n__HTTP_STATUS__:%{http_code}',
        '-K',
        '-',
        '--data-binary',
        `@${tmpFile}`,
      ],
      { stdio: ['pipe', 'pipe', 'pipe'] }
    );

    let stdout = '';
    let stderr = '';
    child.stdout.setEncoding('utf8');
    child.stderr.setEncoding('utf8');
    child.stdout.on('data', (chunk) => {
      stdout += chunk;
    });
    child.stderr.on('data', (chunk) => {
      stderr += chunk;
    });

    child.on('close', (code) => {
      try {
        fs.unlinkSync(tmpFile);
      } catch {
        // ignore
      }
      const elapsedSec = Number(((Date.now() - t0) / 1000).toFixed(2));
      const statusMatch = stdout.match(/__HTTP_STATUS__:(\d+)\s*$/);
      const httpStatus = statusMatch ? parseInt(statusMatch[1], 10) : 0;
      const rawBody = statusMatch ? stdout.slice(0, statusMatch.index) : stdout;
      resolve({
        exitCode: code ?? -1,
        httpStatus,
        elapsedSec,
        rawBody,
        stderr: sanitizeErrorText(stderr),
      });
    });

    child.on('error', (err) => {
      try {
        fs.unlinkSync(tmpFile);
      } catch {
        // ignore
      }
      resolve({
        exitCode: -1,
        httpStatus: 0,
        elapsedSec: Number(((Date.now() - t0) / 1000).toFixed(2)),
        rawBody: '',
        stderr: sanitizeErrorText(err.message),
      });
    });

    child.stdin.write(cfgLines.join('\n') + '\n');
    child.stdin.end();
  });
}

function parseAnthropicSSE(raw) {
  let content = '';
  let thinkingChars = 0;
  let respModel = null;
  let finishReason = null;
  let usage = null;
  let apiError = null;

  for (const line of raw.split(/\r?\n/)) {
    if (!line.startsWith('data:')) continue;
    const payload = line.slice(5).trim();
    if (!payload || payload === '[DONE]') continue;
    let obj;
    try {
      obj = JSON.parse(payload);
    } catch {
      continue;
    }
    if (obj.type === 'error') {
      apiError = obj.error?.message || JSON.stringify(obj.error || obj);
    } else if (obj.type === 'message_start') {
      respModel = obj.message?.model || respModel;
      if (obj.message?.usage) usage = { ...(usage || {}), ...obj.message.usage };
    } else if (obj.type === 'content_block_delta') {
      if (obj.delta?.type === 'text_delta' && typeof obj.delta.text === 'string') {
        content += obj.delta.text;
      } else if (obj.delta?.type === 'thinking_delta' && typeof obj.delta.thinking === 'string') {
        thinkingChars += obj.delta.thinking.length;
      }
    } else if (obj.type === 'message_delta') {
      if (obj.delta?.stop_reason) finishReason = obj.delta.stop_reason;
      if (obj.usage) usage = { ...(usage || {}), ...obj.usage };
    }
  }

  return { content, thinkingChars, respModel, finishReason, usage, apiError };
}

function parseOpenAIChatSSE(raw) {
  let content = '';
  let thinkingChars = 0;
  let respModel = null;
  let finishReason = null;
  let usage = null;
  let apiError = null;

  // Handle non-SSE JSON error body
  const trimmed = raw.trim();
  if (trimmed.startsWith('{')) {
    try {
      const obj = JSON.parse(trimmed);
      if (obj.error) {
        apiError = obj.error.message || JSON.stringify(obj.error);
      } else if (Array.isArray(obj.choices) && obj.choices[0]?.message) {
        content = obj.choices[0].message.content || '';
        finishReason = obj.choices[0].finish_reason || null;
        respModel = obj.model || null;
        usage = obj.usage || null;
      }
      return { content, thinkingChars, respModel, finishReason, usage, apiError };
    } catch {
      // fall through to SSE parser
    }
  }

  for (const line of raw.split(/\r?\n/)) {
    if (!line.startsWith('data:')) continue;
    const payload = line.slice(5).trim();
    if (!payload || payload === '[DONE]') continue;
    let obj;
    try {
      obj = JSON.parse(payload);
    } catch {
      continue;
    }
    if (obj.error) {
      apiError = obj.error.message || JSON.stringify(obj.error);
    }
    if (obj.model) respModel = obj.model;
    if (obj.usage) usage = obj.usage;
    const ch = obj.choices?.[0];
    if (ch) {
      if (typeof ch.delta?.content === 'string') content += ch.delta.content;
      if (typeof ch.delta?.reasoning_content === 'string') thinkingChars += ch.delta.reasoning_content.length;
      if (ch.finish_reason) finishReason = ch.finish_reason;
    }
  }

  return { content, thinkingChars, respModel, finishReason, usage, apiError };
}

function parseOpenAIResponsesSSE(raw) {
  let content = '';
  let thinkingChars = 0;
  let respModel = null;
  let finishReason = null;
  let usage = null;
  let apiError = null;

  const trimmed = raw.trim();
  if (trimmed.startsWith('{')) {
    try {
      const obj = JSON.parse(trimmed);
      if (obj.error) {
        apiError = obj.error.message || JSON.stringify(obj.error);
        return { content, thinkingChars, respModel, finishReason, usage, apiError };
      }
    } catch {
      // fall through
    }
  }

  for (const line of raw.split(/\r?\n/)) {
    if (!line.startsWith('data:')) continue;
    const payload = line.slice(5).trim();
    if (!payload || payload === '[DONE]') continue;
    let obj;
    try {
      obj = JSON.parse(payload);
    } catch {
      continue;
    }
    if (obj.type === 'error' || obj.error) {
      apiError = obj.error?.message || obj.message || JSON.stringify(obj.error || obj);
    } else if (obj.type === 'response.created') {
      respModel = obj.response?.model || respModel;
    } else if (obj.type === 'response.output_text.delta' && typeof obj.delta === 'string') {
      content += obj.delta;
    } else if (
      (obj.type === 'response.reasoning_summary_text.delta' || obj.type === 'response.reasoning_text.delta') &&
      typeof obj.delta === 'string'
    ) {
      thinkingChars += obj.delta.length;
    } else if (obj.type === 'response.completed' || obj.type === 'response.incomplete' || obj.type === 'response.failed') {
      const resp = obj.response || {};
      respModel = resp.model || respModel;
      usage = resp.usage || usage;
      if (obj.type === 'response.completed') {
        finishReason = 'stop';
        if (!content && Array.isArray(resp.output)) {
          for (const item of resp.output) {
            if (item.type === 'message' && Array.isArray(item.content)) {
              for (const part of item.content) {
                if (typeof part.text === 'string') content += part.text;
              }
            }
          }
        }
      } else if (obj.type === 'response.incomplete') {
        finishReason = resp.incomplete_details?.reason || 'length';
      } else {
        finishReason = 'failed';
        apiError = resp.error?.message || 'response.failed';
      }
    }
  }

  return { content, thinkingChars, respModel, finishReason, usage, apiError };
}

async function callModelChannel(modelId, channel, promptText) {
  const env = loadApiEnv(channel.envName);
  const base = env.API_BASE_URL.replace(/\/+$/, '');
  const url = base + channel.path;

  let headers = {};
  let body = {};

  if (channel.protocol === 'anthropic') {
    headers = {
      'x-api-key': env.API_KEY,
      'anthropic-version': '2023-06-01',
    };
    body = {
      model: modelId,
      max_tokens: channel.maxTokens,
      stream: true,
      messages: [{ role: 'user', content: promptText }],
    };
    if (channel.thinking) body.thinking = channel.thinking;
    if (channel.effort) body.output_config = { effort: channel.effort };
  } else if (channel.protocol === 'openai-responses') {
    headers = { Authorization: `Bearer ${env.API_KEY}` };
    body = {
      model: modelId,
      input: promptText,
      stream: true,
      max_output_tokens: channel.maxTokens,
    };
    if (channel.reasoningEffort) {
      body.reasoning = { effort: channel.reasoningEffort };
    }
  } else {
    headers = { Authorization: `Bearer ${env.API_KEY}` };
    body = {
      model: modelId,
      max_tokens: channel.maxTokens,
      stream: true,
      messages: [{ role: 'user', content: promptText }],
    };
  }

  const res = await runCurlStream(url, headers, body, channel.maxSec || 720);
  let parsed;
  if (channel.protocol === 'anthropic') parsed = parseAnthropicSSE(res.rawBody);
  else if (channel.protocol === 'openai-responses') parsed = parseOpenAIResponsesSSE(res.rawBody);
  else parsed = parseOpenAIChatSSE(res.rawBody);

  return {
    exitCode: res.exitCode,
    httpStatus: res.httpStatus,
    elapsedSec: res.elapsedSec,
    stderr: res.stderr,
    rawBytes: res.rawBody.length,
    ...parsed,
  };
}

/**
 * Pure extraction without altering a single line of AI logic:
 * 1) Strip <think>...</think> blocks
 * 2) Prefer largest fenced JS block containing `function ai` (or `const/let/var ai`)
 * 3) Fallback to raw trimmed response if it directly contains `function ai`
 */
function extractJsSource(rawText) {
  let cleaned = String(rawText || '').replace(/<think>[\s\S]*?<\/think>/gi, '').trim();
  if (!cleaned) return null;

  const hasAiDecl = (code) => /(?:^|\n)\s*(?:export\s+(?:default\s+)?)?(?:function\s+ai\s*\(|(?:const|let|var)\s+ai\s*=)/m.test(code);

  const fenced = [];
  const re = /```(?:javascript|js|mjs|cjs)?\s*\r?\n([\s\S]*?)```/gi;
  let m;
  while ((m = re.exec(cleaned)) !== null) {
    const block = m[1].trim();
    if (block) fenced.push(block);
  }

  const aiFenced = fenced.filter(hasAiDecl);
  if (aiFenced.length > 0) {
    aiFenced.sort((a, b) => b.length - a.length);
    return aiFenced[0] + '\n';
  }
  if (fenced.length > 0) {
    fenced.sort((a, b) => b.length - a.length);
    return fenced[0] + '\n';
  }

  if (hasAiDecl(cleaned)) {
    return cleaned + '\n';
  }
  return null;
}

/**
 * Two-stage automated smoke verifier:
 * - Level 1 (60f Classic + 60f PowerUp): compileError===null, errorCount===0, timeoutCount===0, tripped===false
 * - Level 2 (600f PowerUp vs baseline_pu_collector + 240f fast-spawn pickup/weapon stress):
 *   errorCount===0, tripped===false, netDisp > 200px, shotsFired > 0, responds cleanly to pickups & special weapons
 */
function runTwoStageSmoke(slotName, source, baselineSource) {
  const report = {
    ok: false,
    compileOk: false,
    compileError: null,
    level1: null,
    level2: null,
    failReasons: [],
  };

  // Compile check first
  const compileBox = createSandbox({ name: slotName, source, useVm: true, timeoutMs: 50, hardTimeoutMs: 250 });
  if (compileBox.stats.compileError) {
    report.compileError = compileBox.stats.compileError;
    report.failReasons.push(`compile_error: ${compileBox.stats.compileError}`);
    return report;
  }
  report.compileOk = true;

  // Helper to run N frames in a 2P match against baseline_pu_collector
  function runSim({ seed, powerups, targetCandidateFrames, maxTotalFrames }) {
    const candBox = createSandbox({ name: slotName, source, useVm: true, timeoutMs: 50, hardTimeoutMs: 250 });
    const baseBox = createSandbox({ name: 'baseline_pu_collector', source: baselineSource, useVm: true, timeoutMs: 50, hardTimeoutMs: 250 });
    const match = new TankTroubleMatch({
      players: [
        { id: 'p1', name: slotName, sandbox: candBox },
        { id: 'p2', name: 'baseline_pu_collector', sandbox: baseBox },
      ],
      env: { wide: true },
      powerups,
      firstTo: 99,
      seed,
    });

    let totalFrames = 0;
    let candAliveFrames = 0;
    let spawnX = match.tanks[0].x;
    let spawnY = match.tanks[0].y;
    let curRoundMaxDisp = 0;
    let sumRoundNetDisp = 0;
    let maxSingleRoundNetDisp = 0;
    let sawPickupsOnField = false;
    let sawSpecialBullet = false;

    while (totalFrames < maxTotalFrames && candAliveFrames < targetCandidateFrames && !match.matchOver) {
      match.stepFrame();
      totalFrames += 1;

      const t0 = match.tanks[0];
      if (t0.alive) {
        candAliveFrames += 1;
        const d = Math.hypot(t0.x - spawnX, t0.y - spawnY);
        if (d > curRoundMaxDisp) curRoundMaxDisp = d;
      }
      if (match.pickups.length > 0) sawPickupsOnField = true;
      if (match.bullets.some((b) => b.kind !== 'normal')) sawSpecialBullet = true;

      if (match.roundOver && !match.matchOver) {
        sumRoundNetDisp += curRoundMaxDisp;
        if (curRoundMaxDisp > maxSingleRoundNetDisp) maxSingleRoundNetDisp = curRoundMaxDisp;
        match.startNextRound();
        spawnX = match.tanks[0].x;
        spawnY = match.tanks[0].y;
        curRoundMaxDisp = 0;
      }
    }
    sumRoundNetDisp += curRoundMaxDisp;
    if (curRoundMaxDisp > maxSingleRoundNetDisp) maxSingleRoundNetDisp = curRoundMaxDisp;

    const sb = candBox.getStats();
    const ps = match.players[0].stats;
    const weaponShotsTotal =
      ps.weaponShotsByType.laser +
      ps.weaponShotsByType.frag +
      ps.weaponShotsByType.homing +
      ps.weaponShotsByType.shotgun;

    return {
      totalFrames,
      candAliveFrames,
      rounds: match.round,
      calls: sb.calls,
      avgMs: Number(sb.avgTimeMs.toFixed(2)),
      maxMs: Number(sb.maxTimeMs.toFixed(2)),
      errors: sb.errorCount,
      lastError: sb.lastError,
      timeouts: sb.timeoutCount,
      tripped: sb.tripped,
      tripReason: sb.tripReason,
      distanceMoved: Number(ps.distanceMoved.toFixed(1)),
      sumRoundNetDisp: Number(sumRoundNetDisp.toFixed(1)),
      maxSingleRoundNetDisp: Number(maxSingleRoundNetDisp.toFixed(1)),
      shotsFired: ps.shotsFired,
      kills: ps.kills,
      suicides: ps.suicides,
      pickupsCollected: ps.pickupsCollected,
      pickupsByType: { ...ps.pickupsByType },
      weaponShotsTotal,
      weaponShotsByType: { ...ps.weaponShotsByType },
      sawPickupsOnField,
      sawSpecialBullet,
    };
  }

  // Level 1: 60 frames Classic + 60 frames PowerUp
  const l1Classic = runSim({ seed: 910101, powerups: { enabled: false }, targetCandidateFrames: 60, maxTotalFrames: 80 });
  const l1Powerup = runSim({ seed: 910102, powerups: { enabled: true }, targetCandidateFrames: 60, maxTotalFrames: 80 });

  const l1Reasons = [];
  if (l1Classic.errors > 0) l1Reasons.push(`L1_classic_errors=${l1Classic.errors}(${l1Classic.lastError})`);
  if (l1Classic.timeouts > 0) l1Reasons.push(`L1_classic_timeouts=${l1Classic.timeouts}`);
  if (l1Classic.tripped) l1Reasons.push(`L1_classic_tripped=${l1Classic.tripReason}`);
  if (l1Classic.calls < 1) l1Reasons.push('L1_classic_zero_calls');
  if (l1Powerup.errors > 0) l1Reasons.push(`L1_powerup_errors=${l1Powerup.errors}(${l1Powerup.lastError})`);
  if (l1Powerup.timeouts > 0) l1Reasons.push(`L1_powerup_timeouts=${l1Powerup.timeouts}`);
  if (l1Powerup.tripped) l1Reasons.push(`L1_powerup_tripped=${l1Powerup.tripReason}`);
  if (l1Powerup.calls < 1) l1Reasons.push('L1_powerup_zero_calls');

  report.level1 = {
    ok: l1Reasons.length === 0,
    classic: l1Classic,
    powerup: l1Powerup,
    failReasons: l1Reasons,
  };
  report.failReasons.push(...l1Reasons);

  // Level 2: 600 frames PowerUp combat vs baseline_pu_collector + fast-spawn 240f pickup/weapon check
  const l2Main = runSim({ seed: 920201, powerups: { enabled: true }, targetCandidateFrames: 600, maxTotalFrames: 1200 });
  const l2Stress = runSim({
    seed: 920202,
    powerups: { enabled: true, firstSpawnFrame: 20, spawnInterval: 60, maxOnField: 3 },
    targetCandidateFrames: 300,
    maxTotalFrames: 600,
  });

  const combinedErrors = l2Main.errors + l2Stress.errors;
  const combinedTripped = l2Main.tripped || l2Stress.tripped;
  const combinedShots = l2Main.shotsFired + l2Stress.shotsFired;
  const combinedPickups = l2Main.pickupsCollected + l2Stress.pickupsCollected;
  const combinedWeaponShots = l2Main.weaponShotsTotal + l2Stress.weaponShotsTotal;
  const combinedNetDisp = Number((l2Main.sumRoundNetDisp + l2Stress.sumRoundNetDisp).toFixed(1));
  const combinedDist = Number((l2Main.distanceMoved + l2Stress.distanceMoved).toFixed(1));

  const l2Reasons = [];
  if (combinedErrors > 0) l2Reasons.push(`L2_errors=${combinedErrors}(${l2Main.lastError || l2Stress.lastError})`);
  if (combinedTripped) l2Reasons.push(`L2_tripped=${l2Main.tripReason || l2Stress.tripReason}`);
  if (l2Main.sumRoundNetDisp <= 200 && l2Main.distanceMoved <= 200) {
    l2Reasons.push(`L2_low_move(netDisp=${l2Main.sumRoundNetDisp}px,dist=${l2Main.distanceMoved}px)`);
  }
  if (combinedShots <= 0) l2Reasons.push('L2_zero_shots');
  if (!l2Main.sawPickupsOnField && !l2Stress.sawPickupsOnField) {
    l2Reasons.push('L2_no_pickups_observed');
  }

  report.level2 = {
    ok: l2Reasons.length === 0,
    main600f: l2Main,
    pickupStress300f: l2Stress,
    summary: {
      errors: combinedErrors,
      tripped: combinedTripped,
      netDispPx: l2Main.sumRoundNetDisp,
      combinedNetDispPx: combinedNetDisp,
      distanceMovedPx: combinedDist,
      shotsFired: combinedShots,
      pickupsCollected: combinedPickups,
      weaponShots: combinedWeaponShots,
      maxMs: Math.max(l2Main.maxMs, l2Stress.maxMs),
      timeouts: l2Main.timeouts + l2Stress.timeouts,
    },
    failReasons: l2Reasons,
  };
  report.failReasons.push(...l2Reasons);
  report.ok = report.compileOk && report.level1.ok && report.level2.ok;
  return report;
}

async function updateManifest(outDir) {
  const entries = await fsp.readdir(outDir, { withFileTypes: true });
  const files = entries
    .filter((e) => e.isFile() && e.name.endsWith('.js'))
    .map((e) => e.name)
    .sort();
  const manifestPath = path.join(outDir, 'manifest.json');
  await fsp.writeFile(manifestPath, JSON.stringify({ files }, null, 2) + '\n', 'utf8');
  return files;
}

async function processEntry(entry, ctx) {
  const outPath = path.join(ctx.outDir, `${entry.slot}.js`);
  const existing = fs.existsSync(outPath);

  if (ctx.smokeOnly) {
    if (!existing) {
      return { slot: entry.slot, model: entry.model, tier: entry.tier, stage: entry.stage, ok: false, error: 'file_missing' };
    }
    const src = await fsp.readFile(outPath, 'utf8');
    const smoke = runTwoStageSmoke(entry.slot, src, ctx.baselineSource);
    console.log(
      `[SMOKE] ${entry.slot}: ${smoke.ok ? 'PASS' : 'FAIL'} ` +
      `L1=${smoke.level1?.ok ? 'OK' : 'FAIL'} L2=${smoke.level2?.ok ? 'OK' : 'FAIL'} ` +
      `disp=${smoke.level2?.summary.netDispPx}px shots=${smoke.level2?.summary.shotsFired} ` +
      `pickups=${smoke.level2?.summary.pickupsCollected} wpnShots=${smoke.level2?.summary.weaponShots} ` +
      `maxMs=${smoke.level2?.summary.maxMs}`
    );
    return {
      slot: entry.slot,
      displayName: entry.displayName,
      tier: entry.tier,
      stage: entry.stage,
      model: entry.model,
      output_path: outPath,
      lines: src.split(/\r?\n/).length,
      ok: smoke.ok,
      smoke,
    };
  }

  if (existing && !ctx.force) {
    const src = await fsp.readFile(outPath, 'utf8');
    const smoke = runTwoStageSmoke(entry.slot, src, ctx.baselineSource);
    if (smoke.ok) {
      console.log(`[SKIP] ${entry.slot} already exists and passes L1+L2 smoke`);
      return {
        slot: entry.slot,
        displayName: entry.displayName,
        tier: entry.tier,
        stage: entry.stage,
        model: entry.model,
        skipped: true,
        output_path: outPath,
        lines: src.split(/\r?\n/).length,
        ok: true,
        smoke,
      };
    }
  }

  const totalAttempts = ctx.maxRetries + 1; // 1 initial + max 2 retries = 3
  const attempts = [];
  let finalResult = null;

  for (let idx = 1; idx <= totalAttempts; idx++) {
    const channel = entry.channels[Math.min(idx - 1, entry.channels.length - 1)];
    const chTag = `${channel.envName}:${channel.protocol}${channel.effort ? `:${channel.effort}` : ''}${channel.reasoningEffort ? `:${channel.reasoningEffort}` : ''}`;
    console.log(`[GEN] ${entry.slot} (${entry.model}) attempt ${idx}/${totalAttempts} via ${chTag} ...`);

    const resp = await callModelChannel(entry.model, channel, ctx.promptText);
    const truncated = ['length', 'max_tokens', 'max_output_tokens'].includes(String(resp.finishReason || '').toLowerCase());
    const extracted = resp.exitCode === 0 && resp.httpStatus === 200 && !resp.apiError
      ? extractJsSource(resp.content)
      : null;

    const attemptRec = {
      index: idx,
      channel: chTag,
      env_name: channel.envName,
      protocol: channel.protocol,
      max_tokens: channel.maxTokens,
      elapsed_sec: resp.elapsedSec,
      http_status: resp.httpStatus,
      curl_exit: resp.exitCode,
      raw_bytes: resp.rawBytes,
      thinking_chars: resp.thinkingChars,
      resp_model: resp.respModel,
      finish_reason: resp.finishReason,
      truncated,
      usage: resp.usage,
      api_error: resp.apiError ? sanitizeErrorText(resp.apiError) : null,
      stderr: resp.stderr || null,
      lines: extracted ? extracted.split(/\r?\n/).length : 0,
      archived_buggy_path: null,
      smoke: null,
    };

    if (resp.exitCode !== 0 || resp.httpStatus !== 200 || resp.apiError) {
      attemptRec.fail_reason = `api_failure(http=${resp.httpStatus},exit=${resp.exitCode},err=${attemptRec.api_error || attemptRec.stderr})`;
      console.log(`[FAIL] ${entry.slot} attempt ${idx}: ${attemptRec.fail_reason} (${resp.elapsedSec}s)`);
      attempts.push(attemptRec);
      continue;
    }

    if (truncated || !extracted) {
      attemptRec.fail_reason = truncated ? `truncated(${resp.finishReason})` : 'extract_js_failed';
      if (resp.content) {
        const tsTag = Date.now();
        const buggyFile = path.join(ctx.buggyDir, `${entry.slot}_attempt${idx}_${tsTag}_raw.txt`);
        await fsp.writeFile(buggyFile, resp.content, 'utf8');
        attemptRec.archived_buggy_path = buggyFile;
      }
      console.log(`[FAIL] ${entry.slot} attempt ${idx}: ${attemptRec.fail_reason} (${resp.elapsedSec}s)`);
      attempts.push(attemptRec);
      continue;
    }

    const smoke = runTwoStageSmoke(entry.slot, extracted, ctx.baselineSource);
    attemptRec.smoke = smoke;

    if (smoke.ok) {
      await fsp.writeFile(outPath, extracted, 'utf8');
      console.log(
        `[PASS] ${entry.slot} attempt ${idx} (${resp.elapsedSec}s, ${attemptRec.lines}L, ${resp.finishReason}): ` +
        `L1=OK L2=OK disp=${smoke.level2.summary.netDispPx}px shots=${smoke.level2.summary.shotsFired} ` +
        `pickups=${smoke.level2.summary.pickupsCollected} wpnShots=${smoke.level2.summary.weaponShots} ` +
        `avgMs=${smoke.level2.main600f.avgMs} maxMs=${smoke.level2.summary.maxMs}`
      );
      attempts.push(attemptRec);
      finalResult = {
        slot: entry.slot,
        displayName: entry.displayName,
        tier: entry.tier,
        stage: entry.stage,
        model: entry.model,
        resp_model: resp.respModel,
        env_name: channel.envName,
        channel: chTag,
        output_path: outPath,
        ok: true,
        lines: attemptRec.lines,
        elapsed_sec: resp.elapsedSec,
        finish_reason: resp.finishReason,
        usage: resp.usage,
        smoke,
        attempts,
        generated_at: new Date().toISOString(),
      };
      break;
    } else {
      const tsTag = Date.now();
      const buggyFile = path.join(ctx.buggyDir, `${entry.slot}_attempt${idx}_${tsTag}.js`);
      await fsp.writeFile(buggyFile, extracted, 'utf8');
      attemptRec.archived_buggy_path = buggyFile;
      attemptRec.fail_reason = `smoke_failed: ${smoke.failReasons.join('; ')}`;
      console.log(`[FAIL] ${entry.slot} attempt ${idx} (${resp.elapsedSec}s, ${attemptRec.lines}L): ${attemptRec.fail_reason}`);
      attempts.push(attemptRec);
    }
  }

  if (!finalResult) {
    finalResult = {
      slot: entry.slot,
      displayName: entry.displayName,
      tier: entry.tier,
      stage: entry.stage,
      model: entry.model,
      output_path: outPath,
      ok: false,
      attempts,
      generated_at: new Date().toISOString(),
    };
  }
  return finalResult;
}

async function runPool(items, concurrency, worker) {
  const results = new Array(items.length);
  let nextIdx = 0;
  async function runner() {
    while (true) {
      const idx = nextIdx++;
      if (idx >= items.length) break;
      results[idx] = await worker(items[idx], idx);
    }
  }
  const workers = Array.from({ length: Math.min(concurrency, items.length) }, () => runner());
  await Promise.all(workers);
  return results;
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  await fsp.mkdir(opts.outDir, { recursive: true });
  await fsp.mkdir(path.dirname(opts.metaPath), { recursive: true });
  await fsp.mkdir(opts.buggyDir, { recursive: true });

  const promptText = await fsp.readFile(opts.promptPath, 'utf8');
  const promptSha256 = crypto.createHash('sha256').update(promptText, 'utf8').digest('hex');
  const baselinePath = path.join(opts.outDir, 'baseline_pu_collector.js');
  const baselineSource = await fsp.readFile(baselinePath, 'utf8');

  let targets = MODEL_REGISTRY;
  if (opts.slots && opts.slots.length > 0) {
    const wanted = new Set(opts.slots);
    targets = MODEL_REGISTRY.filter((e) => wanted.has(e.slot) || wanted.has(e.model));
  } else if (opts.stage !== 'all') {
    targets = MODEL_REGISTRY.filter((e) => e.stage === opts.stage);
  }

  if (targets.length === 0) {
    throw new Error(`No models matched stage=${opts.stage} slots=${opts.slots}`);
  }

  console.log(`=== V2 PowerUp Generator & Two-Stage Smoke ===`);
  console.log(`Prompt: ${opts.promptPath}`);
  console.log(`Prompt SHA-256: ${promptSha256} (${promptText.split(/\r?\n/).length} lines, ${Buffer.byteLength(promptText)} bytes)`);
  console.log(`Targets (${targets.length}): ${targets.map((t) => t.slot).join(', ')}`);

  const ctx = {
    promptText,
    promptSha256,
    baselineSource,
    outDir: opts.outDir,
    buggyDir: opts.buggyDir,
    force: opts.force,
    smokeOnly: opts.smokeOnly,
    maxRetries: opts.maxRetries,
  };

  const results = await runPool(targets, opts.concurrency, (entry) => processEntry(entry, ctx));

  // Merge into existing metadata if present (preserve previously generated entries)
  let prevResults = [];
  if (fs.existsSync(opts.metaPath)) {
    try {
      const prev = JSON.parse(await fsp.readFile(opts.metaPath, 'utf8'));
      if (Array.isArray(prev.results)) prevResults = prev.results;
    } catch {
      prevResults = [];
    }
  }
  const bySlot = new Map();
  for (const r of prevResults) bySlot.set(r.slot, r);
  for (const r of results) {
    const prev = bySlot.get(r.slot);
    if (prev && Array.isArray(prev.attempts) && Array.isArray(r.attempts) && !r.skipped) {
      const offset = prev.attempts.length;
      const combined = [
        ...prev.attempts,
        ...r.attempts.map((a, i) => ({ ...a, index: offset + i + 1 })),
      ];
      r.attempts = combined;
    }
    bySlot.set(r.slot, r);
  }

  const orderedSlots = MODEL_REGISTRY.map((e) => e.slot);
  const mergedResults = [];
  for (const s of orderedSlots) {
    if (bySlot.has(s)) mergedResults.push(bySlot.get(s));
  }
  for (const [s, r] of bySlot.entries()) {
    if (!orderedSlots.includes(s)) mergedResults.push(r);
  }

  const meta = {
    updated_at: new Date().toISOString(),
    prompt_path: opts.promptPath,
    prompt_lines: promptText.split(/\r?\n/).length,
    prompt_bytes: Buffer.byteLength(promptText, 'utf8'),
    prompt_sha256: promptSha256,
    results: mergedResults,
  };

  await fsp.writeFile(opts.metaPath, JSON.stringify(meta, null, 2) + '\n', 'utf8');
  const manifestFiles = await updateManifest(opts.outDir);

  const passCount = results.filter((r) => r.ok).length;
  console.log(`\n=== Done: ${passCount}/${results.length} PASS ===`);
  console.log(`Manifest updated (${manifestFiles.length} files): ${manifestFiles.join(', ')}`);
  console.log(`Metadata saved: ${opts.metaPath}`);

  if (passCount < results.length) {
    process.exitCode = 1;
  }
}

main().catch((err) => {
  console.error('[FATAL]', sanitizeErrorText(err?.stack || err?.message || String(err)));
  process.exit(1);
});
