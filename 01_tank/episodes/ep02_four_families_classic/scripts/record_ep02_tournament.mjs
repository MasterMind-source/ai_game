#!/usr/bin/env node
/**
 * Automated Four-Family Classic Tournament Recorder for EP02.
 *
 * Records a complete 5-stage F2 Four-Family Masters (Classic / No PowerUps):
 *   - 1 round per stage, First to 5 points
 *   - Pre-match bracket preview -> Stage 1..5 at 1x speed
 *   - After each stage completes, displays the NBA-style Bracket Modal with updated scores
 *     before advancing to the next stage
 *   - Synthesizes synchronized game SFX audio across all 5 stages and transcodes to 1080p H.264 MP4
 *   - Outputs detailed timestamped timeline + tournament report JSON for commentary scripting
 */

import http from 'node:http';
import fs from 'node:fs/promises';
import { createReadStream, existsSync } from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';
import { execFileSync, execSync } from 'node:child_process';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT_ROOT = path.resolve(__dirname, '..', '..', '..');
const SCRIPTS_ROOT = path.join(PROJECT_ROOT, 'research', 'scripts');
const EP02_RAW_DIR = path.resolve(__dirname, '..', 'raw');

const { renderMatchAudioWav } = await import(path.join(SCRIPTS_ROOT, 'audio_synth.mjs'));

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
    seed: '20261202',
    theme: 'dark',
    width: 1920,
    height: 1080,
    target: 5,
    roundsPerStage: 1,
    speed: 1,
    previewSec: 3.5,
    bannerHoldSec: 2.0,
    bracketHoldSec: 4.5,
    finalBracketHoldSec: 6.5,
    maxStageSec: 900,
    outMp4: path.join(EP02_RAW_DIR, 'ep02_four_families_classic_1080p.mp4'),
    outTimeline: path.join(EP02_RAW_DIR, 'recording_timeline.json'),
    outReport: path.join(EP02_RAW_DIR, 'tournament_report.json'),
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--seed') opts.seed = String(argv[++i]);
    else if (a === '--theme') opts.theme = argv[++i];
    else if (a === '--target') opts.target = parseInt(argv[++i], 10);
    else if (a === '--speed') opts.speed = parseFloat(argv[++i]);
    else if (a === '--out') opts.outMp4 = path.resolve(argv[++i]);
  }
  return opts;
}

async function loadPlaywright() {
  try {
    return await import('playwright');
  } catch {
    const globalRoot = execSync('npm root -g', { encoding: 'utf8' }).trim();
    const req = createRequire(import.meta.url);
    const pwPath = path.join(globalRoot, 'playwright');
    if (existsSync(pwPath)) return req(pwPath);
    throw new Error(`Playwright not found in global npm root (${globalRoot})`);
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
          res.writeHead(200, { 'Content-Type': MIME_TYPES['.json'], 'Cache-Control': 'no-store' });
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
    server.listen(0, '127.0.0.1', () => resolve({ server, port: server.address().port }));
  });
}

function fmtMMSS(sec) {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  await fs.mkdir(path.dirname(opts.outMp4), { recursive: true });

  const playwright = await loadPlaywright();
  const { server, port } = await startStaticServer(SCRIPTS_ROOT);
  const tmpDir = await fs.mkdtemp(path.join(os.tmpdir(), 'tank_ep02_'));

  const combinedAudioEvents = [];
  const combinedMoveSamples = [];
  const stageTimeline = [];
  let tournamentReport = null;
  let recordStartWallMs = 0;
  let recordEndWallMs = 0;
  let webmPath = null;

  let browser = null;
  let context = null;

  try {
    browser = await playwright.chromium.launch({ headless: true });
    context = await browser.newContext({
      viewport: { width: opts.width, height: opts.height },
      deviceScaleFactor: 1,
      recordVideo: {
        dir: tmpDir,
        size: { width: opts.width, height: opts.height },
      },
    });

    const page = await context.newPage();
    recordStartWallMs = Date.now();
    page.on('pageerror', (err) => console.error('[Page Error]', err.message));

    const url = `http://127.0.0.1:${port}/web/?theme=${encodeURIComponent(opts.theme)}&bigLabels=1`;
    console.log(`[EP02] Opening ${url}`);
    await page.goto(url, { waitUntil: 'networkidle' });
    await page.waitForSelector('#sel-p1 option', { state: 'attached' });

    // Clear any persisted state so the tournament starts clean
    await page.evaluate(() => {
      localStorage.removeItem('tank_trouble_tournament_v1');
      localStorage.removeItem('tank_arena_sidebar_collapsed');
    });
    await page.reload({ waitUntil: 'networkidle' });
    await page.waitForSelector('#sel-p1 option', { state: 'attached' });

    // Ensure Classic (no powerups) ruleset is active
    await page.click('#btn-ruleset-classic');

    // Switch to Tournament Center tab
    await page.click('#tab-tournament-center');
    await page.waitForSelector('[data-format-id="F2_faction_masters"]');
    await page.click('[data-format-id="F2_faction_masters"]');

    // Configure: 1 round per stage, First to 5, Classic survival scoring, wide 80px map, fixed seed, no auto-advance
    await page.fill('#t-rounds-per-stage', String(opts.roundsPerStage));
    await page.dispatchEvent('#t-rounds-per-stage', 'change');

    await page.selectOption('#t-end-mode', 'first_to');
    await page.fill('#t-target-value', String(opts.target));
    await page.dispatchEvent('#t-target-value', 'change');

    await page.selectOption('#t-round-scoring', 'survival');
    await page.selectOption('#t-map-mode', 'wide');

    await page.fill('#t-base-seed', opts.seed);
    await page.dispatchEvent('#t-base-seed', 'change');

    // Ensure auto-advance is OFF so we control exact bracket display duration
    const autoChecked = await page.isChecked('#chk-t-auto');
    if (autoChecked) await page.click('#chk-t-auto');

    // Set playback speed (1x)
    const speedBtn = `.btn-speed[data-speed="${opts.speed}"]`;
    if (await page.locator(speedBtn).count()) {
      await page.click(speedBtn);
    }

    await page.waitForTimeout(400);

    // 1. Show pre-tournament bracket preview
    const previewStartWallMs = Date.now();
    await page.click('#btn-t-preview-bracket');
    await page.waitForSelector('#bracket-modal:not(.hidden)');
    console.log(`[EP02] Showing pre-tournament bracket preview (${opts.previewSec}s)...`);
    await page.waitForTimeout(Math.round(opts.previewSec * 1000));

    // Launch Stage 1 directly from the bracket modal
    await page.click('#btn-bracket-start');
    await page.waitForSelector('#bracket-modal', { state: 'hidden' });

    const totalStages = 5;
    for (let stageIdx = 0; stageIdx < totalStages; stageIdx++) {
      const stageStartWallMs = Date.now();

      // Wait briefly for stage UI to populate
      await page.waitForTimeout(300);
      const stageInfo = await page.evaluate(() => {
        const raw = localStorage.getItem('tank_trouble_tournament_v1');
        const st = raw ? JSON.parse(raw) : null;
        const curStage = st?.stages?.[st.currentStageIndex];
        const liveMeta = document.getElementById('t-live-meta')?.textContent?.trim() || '';
        const players = [];
        for (let i = 1; i <= 4; i++) {
          const pill = document.getElementById(`pill-p${i}`);
          if (pill && getComputedStyle(pill).display !== 'none') {
            players.push(document.getElementById(`hud-p${i}-name`)?.textContent?.trim());
          }
        }
        return {
          stageId: curStage?.stageId || '',
          title: curStage?.title || '',
          liveMeta,
          players,
        };
      });

      console.log(`[EP02] Stage ${stageIdx + 1}/${totalStages} STARTED: ${stageInfo.title} | Players: ${stageInfo.players.join(' vs ')} | ${stageInfo.liveMeta}`);

      // Poll until this stage's match finishes (status becomes 'between_matches' or 'completed')
      const stageDeadline = Date.now() + opts.maxStageSec * 1000;
      let settledStatus = null;
      let lastLogMs = Date.now();
      while (Date.now() < stageDeadline) {
        const stateSnap = await page.evaluate(() => {
          const raw = localStorage.getItem('tank_trouble_tournament_v1');
          const st = raw ? JSON.parse(raw) : null;
          const bannerHidden = document.getElementById('round-banner')?.classList.contains('hidden');
          const bannerText = document.getElementById('round-banner')?.textContent?.trim() || '';
          const playText = document.getElementById('btn-play')?.textContent?.trim() || '';
          const round = document.getElementById('hud-round')?.textContent?.trim() || '';
          const scores = [];
          for (let i = 1; i <= 4; i++) {
            const pill = document.getElementById(`pill-p${i}`);
            if (pill && getComputedStyle(pill).display !== 'none') {
              const nm = document.getElementById(`hud-p${i}-name`)?.textContent?.trim();
              const sc = document.getElementById(`hud-p${i}-score`)?.textContent?.trim();
              scores.push(`${nm}:${sc}`);
            }
          }
          return {
            status: st?.status || null,
            stageIndex: st?.currentStageIndex ?? -1,
            bannerHidden,
            bannerText,
            playText,
            round,
            scores: scores.join(' | '),
          };
        });

        if (stateSnap.status === 'between_matches' || stateSnap.status === 'completed') {
          settledStatus = stateSnap.status;
          break;
        }
        if (stateSnap.status === 'running' && stateSnap.playText.includes('开始') && stateSnap.bannerHidden) {
          await page.click('#btn-play');
        }
        if (Date.now() - lastLogMs >= 30_000) {
          lastLogMs = Date.now();
          console.log(`[EP02]   Stage ${stageIdx + 1} progress (${((Date.now() - stageStartWallMs) / 1000).toFixed(0)}s): R${stateSnap.round} | ${stateSnap.scores} | play=${stateSnap.playText}`);
        }
        await page.waitForTimeout(250);
      }

      if (!settledStatus) {
        throw new Error(`Stage ${stageIdx + 1} timed out after ${opts.maxStageSec}s`);
      }

      const stageEndWallMs = Date.now();

      // Snapshot audio log and match summary for this stage before advancing
      const stageSnap = await page.evaluate(() => {
        const audio = window.__tankAudioLog
          ? {
              events: (window.__tankAudioLog.events || []).slice(),
              moveSamples: (window.__tankAudioLog.moveSamples || []).slice(),
            }
          : { events: [], moveSamples: [] };
        const summary = typeof window.__getMatchSummary === 'function' ? window.__getMatchSummary() : null;
        const raw = localStorage.getItem('tank_trouble_tournament_v1');
        const st = raw ? JSON.parse(raw) : null;
        const bannerText = document.getElementById('round-banner')?.textContent?.trim() || '';
        return { audio, summary, st, bannerText };
      });

      combinedAudioEvents.push(...stageSnap.audio.events);
      combinedMoveSamples.push(...stageSnap.audio.moveSamples);
      tournamentReport = stageSnap.st;

      const scoreLine = (stageSnap.summary?.players || [])
        .map((p) => `${p.name}:${p.score}`)
        .join(' | ');
      console.log(
        `[EP02] Stage ${stageIdx + 1}/${totalStages} ENDED (${((stageEndWallMs - stageStartWallMs) / 1000).toFixed(1)}s): ${scoreLine} | ${stageSnap.bannerText}`
      );

      // Hold on the stage victory banner
      await page.waitForTimeout(Math.round(opts.bannerHoldSec * 1000));

      // Open Bracket Modal to display updated scores & advancement
      const bracketOpenWallMs = Date.now();
      const modalAlreadyOpen = await page.evaluate(
        () => !document.getElementById('bracket-modal')?.classList.contains('hidden')
      );
      if (!modalAlreadyOpen) {
        await page.click('#btn-t-live-bracket');
        await page.waitForSelector('#bracket-modal:not(.hidden)');
      }

      const isFinalStage = stageIdx === totalStages - 1 || settledStatus === 'completed';
      const holdSec = isFinalStage ? opts.finalBracketHoldSec : opts.bracketHoldSec;
      console.log(`[EP02] Displaying Bracket Modal (${holdSec}s)...`);
      await page.waitForTimeout(Math.round(holdSec * 1000));
      const bracketCloseWallMs = Date.now();

      stageTimeline.push({
        stageNumber: stageIdx + 1,
        stageId: stageInfo.stageId,
        title: stageInfo.title,
        players: stageInfo.players,
        startWallMs: stageStartWallMs,
        endWallMs: stageEndWallMs,
        bracketOpenWallMs,
        bracketCloseWallMs,
        bannerText: stageSnap.bannerText,
        summary: stageSnap.summary,
      });

      if (!isFinalStage) {
        // Click "进入下一轮" inside the Bracket Modal (or fallback to sidebar #btn-t-next)
        const bracketNextVisible = await page.evaluate(
          () => !document.getElementById('btn-bracket-next')?.classList.contains('hidden')
        );
        if (bracketNextVisible) {
          await page.click('#btn-bracket-next');
        } else {
          await page.click('#btn-bracket-close');
          await page.waitForSelector('#bracket-modal', { state: 'hidden' });
          await page.click('#btn-t-next');
        }
        await page.waitForSelector('#bracket-modal', { state: 'hidden' });
      }
    }

    recordEndWallMs = Date.now();

    const video = page.video();
    await page.close();
    if (video) webmPath = await video.path();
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
    throw new Error('Recorded WebM video was not created');
  }

  // Probe WebM duration and align audio + timeline
  const webmDurRaw = execFileSync(
    'ffprobe',
    ['-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', webmPath],
    { encoding: 'utf8' }
  ).trim();
  const webmDur = Number(webmDurRaw);
  const wallDur = Math.max(1, (recordEndWallMs - recordStartWallMs) / 1000);
  const targetDur = Number.isFinite(webmDur) && webmDur > 0.5 ? webmDur : wallDur;
  const offsetSec = targetDur - wallDur;

  const toVideoSec = (wallMs) => Number(Math.max(0, (wallMs - recordStartWallMs) / 1000 + offsetSec).toFixed(2));

  // Synthesize synchronized SFX WAV across all 5 stages
  const alignedEvents = combinedAudioEvents
    .map((ev) => ({ ...ev, t: (ev.wallMs - recordStartWallMs) / 1000 + offsetSec }))
    .sort((a, b) => a.t - b.t);
  const alignedMoves = combinedMoveSamples
    .map((s) => ({ v: s.v, t: (s.wallMs - recordStartWallMs) / 1000 + offsetSec }))
    .sort((a, b) => a.t - b.t);

  const wavPath = path.join(tmpDir, 'ep02_sfx.wav');
  const audioInfo = await renderMatchAudioWav({
    events: alignedEvents,
    moveSamples: alignedMoves,
    durationSec: targetDur,
    outPath: wavPath,
  });
  console.log(`[EP02] Synthesized SFX WAV (${audioInfo.eventCount} events, ${audioInfo.durationSec.toFixed(2)}s)`);

  // Transcode WebM + WAV to 1080p 30fps H.264 MP4
  console.log(`[EP02] Transcoding to ${opts.outMp4}...`);
  execFileSync(
    'ffmpeg',
    [
      '-y',
      '-i', webmPath,
      '-i', wavPath,
      '-c:v', 'libx264',
      '-preset', 'medium',
      '-crf', '18',
      '-pix_fmt', 'yuv420p',
      '-r', '30',
      '-color_primaries', 'bt709',
      '-color_trc', 'bt709',
      '-colorspace', 'bt709',
      '-c:a', 'aac',
      '-b:a', '192k',
      '-shortest',
      '-movflags', '+faststart',
      opts.outMp4,
    ],
    { stdio: 'inherit' }
  );

  // Build clean timeline JSON with video timestamps (MM:SS + seconds)
  const timelineDoc = {
    episode: 'ep02_four_families_classic',
    seed: opts.seed,
    theme: opts.theme,
    ruleset: 'classic',
    targetFirstTo: opts.target,
    roundsPerStage: opts.roundsPerStage,
    videoPath: opts.outMp4,
    durationSec: Number(targetDur.toFixed(2)),
    durationFormatted: fmtMMSS(targetDur),
    stages: stageTimeline.map((st) => ({
      stageNumber: st.stageNumber,
      stageId: st.stageId,
      title: st.title,
      players: st.players,
      startSec: toVideoSec(st.startWallMs),
      startMMSS: fmtMMSS(toVideoSec(st.startWallMs)),
      endSec: toVideoSec(st.endWallMs),
      endMMSS: fmtMMSS(toVideoSec(st.endWallMs)),
      bracketOpenSec: toVideoSec(st.bracketOpenWallMs),
      bracketOpenMMSS: fmtMMSS(toVideoSec(st.bracketOpenWallMs)),
      bracketCloseSec: toVideoSec(st.bracketCloseWallMs),
      bracketCloseMMSS: fmtMMSS(toVideoSec(st.bracketCloseWallMs)),
      bannerText: st.bannerText,
      summary: st.summary,
    })),
    keyEvents: alignedEvents
      .filter((e) => ['kill', 'suicide', 'round_end'].includes(e.type))
      .map((e) => ({
        type: e.type,
        t: Number(e.t.toFixed(2)),
        mmss: fmtMMSS(e.t),
        killer: e.killer || null,
        victim: e.victim || null,
        ricochet: Boolean(e.ricochet),
      })),
  };

  await fs.writeFile(opts.outTimeline, JSON.stringify(timelineDoc, null, 2), 'utf8');
  if (tournamentReport) {
    await fs.writeFile(opts.outReport, JSON.stringify(tournamentReport, null, 2), 'utf8');
  }

  // Cleanup temp dir
  await fs.rm(tmpDir, { recursive: true, force: true }).catch(() => {});

  console.log(`[EP02] DONE! Video: ${opts.outMp4} (${timelineDoc.durationFormatted})`);
  console.log(`[EP02] Timeline: ${opts.outTimeline}`);
  console.log(`[EP02] Report: ${opts.outReport}`);
}

main().catch((err) => {
  console.error('[EP02 Error]', err);
  process.exit(1);
});
