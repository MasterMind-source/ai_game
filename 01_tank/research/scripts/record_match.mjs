#!/usr/bin/env node
/**
 * Headless Browser Match Recorder for Tank Trouble AI Arena.
 *
 * Starts an ephemeral static HTTP server serving `research/scripts/`, opens
 * `/web/?seed=<seed>&map=<map>&theme=<theme>` in headless Chromium via Playwright, loads P1 & P2
 * AI scripts, runs the match at 1x speed until completion (or safety timeout),
 * transcodes the captured WebM to H.264 yuv420p MP4 via ffmpeg, and cleans up.
 */

import http from 'node:http';
import fs from 'node:fs/promises';
import { createReadStream, existsSync } from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { execFileSync, execSync } from 'node:child_process';
import { renderMatchAudioWav } from './audio_synth.mjs';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const RESEARCH_ROOT = path.resolve(__dirname, '..');

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.ico': 'image/x-icon',
  '.txt': 'text/plain; charset=utf-8',
};

function parseArgs(argv) {
  const opts = {
    seed: null,
    map: 'wide',
    mode: '1v1',
    ais: null,
    p1: path.join(__dirname, 'ais', 'gpt_slot1.js'),
    p2: path.join(__dirname, 'ais', 'gpt_slot2.js'),
    out: path.join(RESEARCH_ROOT, 'runs', 'gpt_vs_gpt_v1', 'match_replay.mp4'),
    outJson: null,
    summary: path.join(RESEARCH_ROOT, 'runs', 'gpt_vs_gpt_v1', 'summary.json'),
    width: 1280,
    height: 800,
    maxSec: 300,
    firstTo: 8,
    endMode: 'first_to',
    roundScoring: 'survival',
    allowCrossGen: false,
    fullscreenArena: false,
    bigLabels: false,
    theme: 'dark',
    audio: true,
    powerups: false,
    powerupPool: null,
  };

  let widthSet = false;
  let heightSet = false;
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--seed') opts.seed = argv[++i];
    else if (a === '--map' || a === '--cell') opts.map = argv[++i];
    else if (a === '--mode') opts.mode = argv[++i];
    else if (a === '--ais') opts.ais = argv[++i];
    else if (a === '--p1') opts.p1 = path.resolve(argv[++i]);
    else if (a === '--p2') opts.p2 = path.resolve(argv[++i]);
    else if (a === '--out') opts.out = path.resolve(argv[++i]);
    else if (a === '--out-json') opts.outJson = path.resolve(argv[++i]);
    else if (a === '--summary') opts.summary = path.resolve(argv[++i]);
    else if (a === '--width') { opts.width = parseInt(argv[++i], 10); widthSet = true; }
    else if (a === '--height') { opts.height = parseInt(argv[++i], 10); heightSet = true; }
    else if (a === '--fullscreen-arena') opts.fullscreenArena = true;
    else if (a === '--big-labels') opts.bigLabels = true;
    else if (a === '--theme') {
      opts.theme = argv[++i];
      if (opts.theme !== 'dark' && opts.theme !== 'light') {
        throw new Error('--theme requires dark or light');
      }
    }
    else if (a === '--max-sec') opts.maxSec = parseInt(argv[++i], 10);
    else if (a === '--first-to' || a === '--target') opts.firstTo = parseInt(argv[++i], 10);
    else if (a === '--end-mode') opts.endMode = String(argv[++i] || 'first_to').toLowerCase();
    else if (a === '--round-scoring') opts.roundScoring = String(argv[++i] || 'survival').toLowerCase();
    else if (a === '--allow-cross-gen') opts.allowCrossGen = true;
    else if (a === '--powerups') opts.powerups = true;
    else if (a === '--powerup-pool') {
      opts.powerupPool = argv[++i];
      opts.powerups = true;
    }
    else if (a === '--no-audio') opts.audio = false;
    else if (a === '-h' || a === '--help') {
      console.log(`Usage: node record_match.mjs [--mode 1v1|ffa] [--seed <seed>] [--map wide|narrow|40|80] [--powerups] [--powerup-pool laser,frag,homing,shotgun,shield] [--allow-cross-gen] [--end-mode first_to|fixed_rounds] [--round-scoring survival|combat] [--ais p1,p2[,p3,p4] | --p1 <file> --p2 <file>] [--first-to 8] [--out <mp4>] [--out-json <json>] [--max-sec 300] [--fullscreen-arena] [--big-labels] [--theme <dark|light>]
  --theme <dark|light>  Arena UI and recording surround theme (default: dark)`);
      process.exit(0);
    } else {
      throw new Error(`Unknown argument: ${a}`);
    }
  }
  if (opts.fullscreenArena) {
    if (!widthSet) opts.width = 1920;
    if (!heightSet) opts.height = 1280;
  }
  return opts;
}

async function loadPlaywright() {
  try {
    return await import('playwright');
  } catch {
    // Fallback to global npm node_modules
    const globalRoot = execSync('npm root -g', { encoding: 'utf8' }).trim();
    const req = createRequire(import.meta.url);
    const pwPath = path.join(globalRoot, 'playwright');
    if (existsSync(pwPath)) {
      return req(pwPath);
    }
    throw new Error(`Playwright not found locally or in global npm root (${globalRoot})`);
  }
}

function startStaticServer(rootDir) {
  return new Promise((resolve, reject) => {
    const server = http.createServer(async (req, res) => {
      try {
        const urlObj = new URL(req.url || '/', 'http://127.0.0.1');
        let relPath = decodeURIComponent(urlObj.pathname);
        if (relPath === '/ais_powerup/manifest.json') {
          const puDir = path.join(rootDir, 'ais_powerup');
          const entries = await fs.readdir(puDir).catch(() => []);
          const files = entries.filter((f) => f.endsWith('.js')).sort();
          res.writeHead(200, {
            'Content-Type': MIME_TYPES['.json'],
            'Cache-Control': 'no-store',
          });
          res.end(JSON.stringify({ files }));
          return;
        }
        if (relPath.endsWith('/')) relPath += 'index.html';
        const fullPath = path.resolve(rootDir, '.' + relPath);
        if (!fullPath.startsWith(path.resolve(rootDir))) {
          res.writeHead(403);
          res.end('Forbidden');
          return;
        }
        const stat = await fs.stat(fullPath).catch(() => null);
        if (!stat || !stat.isFile()) {
          res.writeHead(404);
          res.end('Not Found');
          return;
        }
        const ext = path.extname(fullPath).toLowerCase();
        res.writeHead(200, {
          'Content-Type': MIME_TYPES[ext] || 'application/octet-stream',
          'Cache-Control': 'no-store',
        });
        createReadStream(fullPath).pipe(res);
      } catch (err) {
        res.writeHead(500);
        res.end(String(err));
      }
    });

    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address();
      resolve({ server, port: addr.port });
    });
  });
}

async function resolveSeedAndMap(opts) {
  if (opts.seed) return { seed: String(opts.seed), map: opts.map };
  if (existsSync(opts.summary)) {
    const raw = JSON.parse(await fs.readFile(opts.summary, 'utf8'));
    const m1 = raw.matches?.[0];
    if (m1?.seed != null) {
      return {
        seed: String(m1.seed),
        map: m1.mapMode || opts.map,
      };
    }
  }
  return { seed: '20261129', map: opts.map };
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const { seed, map } = await resolveSeedAndMap(opts);

  let aiPaths = [];
  if (opts.ais) {
    aiPaths = opts.ais.split(',').map((s) => s.trim()).filter(Boolean).map((p) => path.resolve(p));
    if (aiPaths.length > 2) opts.mode = 'ffa';
  } else {
    aiPaths = [opts.p1, opts.p2];
  }

  for (const p of aiPaths) {
    if (!existsSync(p)) {
      throw new Error(`AI script not found: ${p}`);
    }
  }

  const aiNames = aiPaths.map((p) => path.basename(p).replace(/\.(m?js|txt)$/i, ''));
  const slotCount = Math.max(2, Math.min(4, aiPaths.length));
  const isFfa = opts.mode === 'ffa' || slotCount > 2;

  const playwright = await loadPlaywright();
  const { server, port } = await startStaticServer(__dirname);
  const tmpVideoDir = await fs.mkdtemp(path.join(os.tmpdir(), 'tank_rec_'));

  let browser = null;
  let context = null;
  let webmPath = null;
  let audioLogDump = null;
  let capturedMatchSummary = null;
  let capturedArenaRect = null;
  let recordStartWallMs = 0;
  let recordEndWallMs = 0;
  let finishedCleanly = false;
  let finalScore = null;
  let finalRound = null;
  let finalWinnerBanner = null;

  try {
    const playersParam = `&players=${slotCount}`;
    const ftParam = opts.firstTo !== 8 ? `&firstTo=${opts.firstTo}` : '';
    const puParam = opts.powerups ? '&powerups=1' : '';
    const poolParam = opts.powerups && opts.powerupPool ? `&pool=${encodeURIComponent(opts.powerupPool)}` : '';
    const crossParam = opts.allowCrossGen ? '&allowCrossGen=1' : '';
    const bigLabelsParam = opts.bigLabels ? '&bigLabels=1' : '';
    const url = `http://localhost:${port}/web/?seed=${encodeURIComponent(seed)}&map=${encodeURIComponent(map)}${playersParam}${ftParam}${puParam}${poolParam}${crossParam}${bigLabelsParam}&theme=${opts.theme}`;
    console.log(`[Record] Serving ${__dirname} on http://localhost:${port}`);
    console.log(`[Record] Target URL: ${url}`);
    console.log(`[Record] Viewport: ${opts.width}x${opts.height} | Mode=${slotCount}P | Ruleset=${opts.powerups ? `PowerUp(${opts.powerupPool || 'default'})` : 'Classic'} | EndMode=${opts.endMode}:${opts.firstTo} | Scoring=${opts.roundScoring} | Players=${aiNames.join(', ')} | Max=${opts.maxSec}s`);

    browser = await playwright.chromium.launch({
      headless: true,
    });

    context = await browser.newContext({
      viewport: { width: opts.width, height: opts.height },
      deviceScaleFactor: 1,
      recordVideo: {
        dir: tmpVideoDir,
        size: { width: opts.width, height: opts.height },
      },
    });

    const page = await context.newPage();
    recordStartWallMs = Date.now();
    page.on('pageerror', (err) => console.error('[Page Error]', err.message));

    await page.goto(url, { waitUntil: 'networkidle' });
    await page.waitForSelector('#sel-p1 option', { state: 'attached' });

    // Upload any AI files not already preloaded in #sel-p1 (matching by value OR label prefix for cross-gen tags)
    const existingOpts = await page.evaluate(() =>
      Array.from(document.querySelectorAll('#sel-p1 option')).map((o) => ({
        value: o.value,
        label: o.textContent.trim(),
      }))
    );
    const findOptionValue = (optsList, name) => {
      const exact = optsList.find((o) => o.value === name || o.label === name);
      if (exact) return exact.value;
      const pref = optsList.find((o) => o.label.startsWith(`${name} `));
      return pref ? pref.value : null;
    };
    const seenMissingNames = new Set();
    const missingPaths = [];
    for (let idx = 0; idx < aiPaths.length; idx++) {
      const name = aiNames[idx];
      if (!findOptionValue(existingOpts, name) && !seenMissingNames.has(name)) {
        seenMissingNames.add(name);
        missingPaths.push(aiPaths[idx]);
      }
    }
    if (missingPaths.length > 0) {
      await page.setInputFiles('#inp-load-ai', missingPaths);
    }

    await page.waitForFunction(
      (names) => {
        const opts1 = Array.from(document.querySelectorAll('#sel-p1 option')).map((o) => ({
          value: o.value,
          label: o.textContent.trim(),
        }));
        return names.every((n) => opts1.some((o) => o.value === n || o.label === n || o.label.startsWith(`${n} `)));
      },
      aiNames,
      { timeout: 10_000 }
    );

    const finalOpts = await page.evaluate(() =>
      Array.from(document.querySelectorAll('#sel-p1 option')).map((o) => ({
        value: o.value,
        label: o.textContent.trim(),
      }))
    );
    // Select players into slots P1..Pn
    for (let i = 0; i < Math.min(slotCount, aiNames.length); i++) {
      const val = findOptionValue(finalOpts, aiNames[i]);
      if (val) {
        await page.selectOption(`#sel-p${i + 1}`, val);
      } else {
        await page.selectOption(`#sel-p${i + 1}`, { label: aiNames[i] });
      }
    }

    // Apply endMode and roundScoring controls if non-default
    if (opts.endMode === 'fixed_rounds') {
      await page.selectOption('#sel-free-end-mode', 'fixed_rounds');
    }
    if (opts.roundScoring === 'combat') {
      await page.selectOption('#sel-free-round-scoring', 'combat');
    }
    if (opts.endMode === 'fixed_rounds' || opts.roundScoring === 'combat') {
      // Trigger match rebuild cleanly via value change event
      await page.fill('#inp-first-to', String(opts.firstTo));
      await page.dispatchEvent('#inp-first-to', 'change');
    }

    // Confirm 1x playback speed
    await page.click('.btn-speed[data-speed="1"]');

    // Brief pause so initial board is clearly visible at start of video
    await page.waitForTimeout(500);

    // Verify HUD names
    const hudNames = await page.evaluate((n) => {
      const names = [];
      for (let i = 1; i <= n; i++) {
        names.push(document.getElementById(`hud-p${i}-name`)?.textContent?.trim());
      }
      return {
        players: names,
        seed: document.getElementById('inp-seed')?.value,
        map: document.getElementById('sel-map')?.value,
      };
    }, slotCount);
    console.log(`[Record] Confirmed HUD: Players=[${hudNames.players.join(', ')}], Seed=${hudNames.seed}, Map=${hudNames.map}`);

    if (opts.fullscreenArena) {
      await page.addStyleTag({
        content: `
          html, body { margin: 0 !important; padding: 0 !important; overflow: hidden !important; background: var(--fs-stage-bg) !important; }
          body * { visibility: hidden !important; }
          #arena-canvas {
            visibility: visible !important;
            position: fixed !important;
            left: 50% !important;
            top: 50% !important;
            transform: translate(-50%, -50%) !important;
            width: min(100vw, calc(100vh * 1.5)) !important;
            height: auto !important;
            aspect-ratio: 3 / 2 !important;
            max-width: none !important;
            max-height: none !important;
            border-radius: 0 !important;
            outline: none !important;
            box-shadow: none !important;
            z-index: 99999 !important;
          }
          #kill-toast, #round-banner { display: none !important; }
        `,
      });
      await page.evaluate(() => window.dispatchEvent(new Event('resize')));
      await page.waitForTimeout(250);
    }

    capturedArenaRect = await page.evaluate(() =>
      typeof window.__getArenaRect === 'function' ? window.__getArenaRect() : null
    );
    if (capturedArenaRect) {
      console.log(`[Record] Arena Rect: ${capturedArenaRect.width}x${capturedArenaRect.height} @ (${capturedArenaRect.x}, ${capturedArenaRect.y})`);
    }

    // Start match! (use DOM click so it works cleanly even when hidden in --fullscreen-arena)
    await page.evaluate(() => document.getElementById('btn-play')?.click());
    const startWall = Date.now();
    let lastLoggedScore = '';
    let lastLogTime = startWall;

    while (true) {
      await page.waitForTimeout(500);
      const elapsedSec = (Date.now() - startWall) / 1000;

      const status = await page.evaluate((n) => {
        const scores = [];
        for (let i = 1; i <= n; i++) {
          scores.push(document.getElementById(`hud-p${i}-score`)?.textContent?.trim() || '0');
        }
        const round = document.getElementById('hud-round')?.textContent?.trim() || '1';
        const frame = document.getElementById('hud-frame')?.textContent?.trim() || '0';
        const banner = document.getElementById('round-banner');
        const bannerHidden = banner ? banner.classList.contains('hidden') : true;
        const bannerText = banner ? banner.textContent.trim() : '';
        const logItems = Array.from(document.querySelectorAll('#event-log li')).slice(0, 5).map((li) => li.textContent);
        const matchOverLog = logItems.some((t) => t.includes('[MATCH OVER]'));
        const matchOverBanner = !bannerHidden && bannerText.includes('赢得比赛');
        return {
          score: scores.join('-'),
          round,
          frame,
          bannerText,
          matchOver: matchOverLog || matchOverBanner,
        };
      }, slotCount);

      finalScore = status.score;
      finalRound = status.round;

      if (status.score !== lastLoggedScore || Date.now() - lastLogTime >= 15_000) {
        console.log(`[Record] t=${elapsedSec.toFixed(1)}s | Round ${status.round} F${status.frame} | Score ${status.score}`);
        lastLoggedScore = status.score;
        lastLogTime = Date.now();
      }

      if (status.matchOver) {
        finishedCleanly = true;
        finalWinnerBanner = status.bannerText;
        console.log(`[Record] Match completed at t=${elapsedSec.toFixed(1)}s | Score ${status.score} | Banner: ${status.bannerText}`);
        // Hold final victory frame for 2.5s
        await page.waitForTimeout(2500);
        break;
      }

      if (elapsedSec >= opts.maxSec) {
        console.warn(`[Record] Safety timeout reached (${opts.maxSec}s) at Round ${status.round}, Score ${status.score}`);
        break;
      }
    }

    if (opts.audio || opts.outJson) {
      audioLogDump = await page.evaluate(() => window.__tankAudioLog || { events: [], moveSamples: [] });
    }
    if (opts.outJson) {
      capturedMatchSummary = await page.evaluate(() => (typeof window.__getMatchSummary === 'function' ? window.__getMatchSummary() : null));
    }
    recordEndWallMs = Date.now();

    const video = page.video();
    await page.close();
    if (video) {
      webmPath = await video.path();
    }
    await context.close();
    context = null;
    await browser.close();
    browser = null;
  } finally {
    if (context) await context.close().catch(() => {});
    if (browser) await browser.close().catch(() => {});
    await new Promise((r) => server.close(() => r()));
  }

  if (!webmPath || !existsSync(webmPath)) {
    throw new Error('Recorded WebM video file was not created');
  }

  // Probe WebM duration so synthesized audio matches exact video length
  let wavPath = null;
  let alignedTimelineEvents = [];
  let recordedTargetDur = Math.max(1, (recordEndWallMs - recordStartWallMs) / 1000);
  if (audioLogDump) {
    const webmDurRaw = execFileSync(
      'ffprobe',
      ['-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', webmPath],
      { encoding: 'utf8' }
    ).trim();
    const webmDur = Number(webmDurRaw);
    const wallDur = Math.max(1, (recordEndWallMs - recordStartWallMs) / 1000);
    const targetDur = Number.isFinite(webmDur) && webmDur > 0.5 ? webmDur : wallDur;
    recordedTargetDur = targetDur;
    // Align audio timeline to end of video (Playwright occasionally trims leading pre-paint frames)
    const offsetSec = targetDur - wallDur;
    const events = (audioLogDump.events || []).map((ev) => ({
      ...ev,
      t: (ev.wallMs - recordStartWallMs) / 1000 + offsetSec,
    }));
    alignedTimelineEvents = events;
    if (opts.audio) {
      const moveSamples = (audioLogDump.moveSamples || []).map((s) => ({
        v: s.v,
        t: (s.wallMs - recordStartWallMs) / 1000 + offsetSec,
      }));
      wavPath = path.join(tmpVideoDir, 'match_sfx.wav');
      const audioInfo = await renderMatchAudioWav({
        events,
        moveSamples,
        durationSec: targetDur,
        outPath: wavPath,
      });
      const puEventTypes = ['pickup_collect', 'laser_fire', 'frag_explode', 'homing_lock', 'shotgun_fire', 'shield_block'];
      const puCounts = puEventTypes
        .map((k) => [k, events.filter((e) => e.type === k).length])
        .filter(([, c]) => c > 0)
        .map(([k, c]) => `${k}=${c}`);
      console.log(
        `[Record] Synthesized SFX audio (${audioInfo.eventCount} SFX events, ${audioInfo.moveSampleCount} engine samples, ${audioInfo.durationSec.toFixed(2)}s)` +
        (puCounts.length > 0 ? ` | PowerUp SFX: ${puCounts.join(', ')}` : '')
      );
    }
  }

  if (opts.outJson && capturedMatchSummary) {
    const keyAudioEvents = alignedTimelineEvents
      .filter((e) =>
        ['kill', 'suicide', 'explosion', 'laser_fire', 'frag_explode', 'homing_lock', 'shotgun_fire', 'round_end', 'pickup_collect'].includes(e.type)
      )
      .map((e) => ({
        type: e.type,
        t: Math.round(e.t * 1000) / 1000,
        round: e.round ?? null,
        x: e.x != null ? Math.round(e.x * 10) / 10 : null,
        y: e.y != null ? Math.round(e.y * 10) / 10 : null,
        nx: e.x != null ? Math.round((e.x / 720) * 1000) / 1000 : null,
        ny: e.y != null ? Math.round((e.y / 480) * 1000) / 1000 : null,
        killerName: e.killerName || null,
        victimName: e.victimName || null,
        playerName: e.playerName || null,
        pickupType: e.pickupType || null,
        weaponKind: e.weaponKind || null,
        bounces: e.bounces ?? null,
      }));
    const enrichedMeta = {
      ...capturedMatchSummary,
      recording: {
        mp4Path: opts.out,
        durationSec: Math.round(recordedTargetDur * 1000) / 1000,
        finishedCleanly,
        finalScore,
        finalRound,
        fullscreenArena: opts.fullscreenArena,
        theme: opts.theme,
        arenaRect: capturedArenaRect,
        timelineEvents: keyAudioEvents,
      },
    };
    await fs.mkdir(path.dirname(opts.outJson), { recursive: true });
    await fs.writeFile(opts.outJson, JSON.stringify(enrichedMeta, null, 2), 'utf8');
    console.log(`[Record] Saved exact match JSON summary -> ${opts.outJson}`);
  }

  await fs.mkdir(path.dirname(opts.out), { recursive: true });
  console.log(`[Record] Transcoding ${webmPath} -> ${opts.out} (H.264 yuv420p${wavPath ? ' + AAC SFX' : ''})...`);
  const ffmpegArgs = wavPath
    ? [
        '-y',
        '-i', webmPath,
        '-i', wavPath,
        '-map', '0:v:0',
        '-map', '1:a:0',
        '-c:v', 'libx264',
        '-pix_fmt', 'yuv420p',
        '-preset', 'medium',
        '-crf', '20',
        '-c:a', 'aac',
        '-b:a', '192k',
        '-ar', '48000',
        '-shortest',
        '-movflags', '+faststart',
        opts.out,
      ]
    : [
        '-y',
        '-i', webmPath,
        '-c:v', 'libx264',
        '-pix_fmt', 'yuv420p',
        '-preset', 'medium',
        '-crf', '20',
        '-movflags', '+faststart',
        opts.out,
      ];
  execFileSync('ffmpeg', ffmpegArgs, { stdio: 'pipe' });

  // Clean up temporary video dir
  await fs.rm(tmpVideoDir, { recursive: true, force: true }).catch(() => {});

  // Probe final MP4
  const probeRaw = execFileSync(
    'ffprobe',
    [
      '-v', 'error',
      '-show_entries', 'stream=codec_type,codec_name,pix_fmt,width,height,r_frame_rate,sample_rate,channels:format=duration,size',
      '-of', 'json',
      opts.out,
    ],
    { encoding: 'utf8' }
  );
  const probe = JSON.parse(probeRaw);
  const vst = (probe.streams || []).find((s) => s.codec_type === 'video') || {};
  const ast = (probe.streams || []).find((s) => s.codec_type === 'audio') || null;
  const fmt = probe.format || {};

  console.log(
    `[Record] Saved ${opts.out}\n` +
    `  Finished cleanly: ${finishedCleanly} | Final Score: ${finalScore} (Round ${finalRound})\n` +
    `  Video: ${vst.codec_name} (${vst.pix_fmt}) ${vst.width}x${vst.height}` +
    (ast ? ` | Audio: ${ast.codec_name} ${ast.sample_rate}Hz ${ast.channels}ch` : ' | Audio: none') +
    ` | Duration: ${Number(fmt.duration || 0).toFixed(2)}s | Size: ${(Number(fmt.size || 0) / 1024 / 1024).toFixed(2)} MB`
  );
  if (finalWinnerBanner) {
    console.log(`  Banner: ${finalWinnerBanner}`);
  }
}

main().catch((err) => {
  console.error('[Record Error]', err);
  process.exitCode = 1;
});
