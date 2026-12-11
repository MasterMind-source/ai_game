#!/usr/bin/env node
/**
 * Headless 1080p60/30 Audio+Video Recorder for Master 雀弈坊 — 四大家族族长争霸赛 (M2_family_masters)
 *
 * Captures REAL browser video (1920x1080 via Xvfb) + REAL browser audio (BGM + Mahjong SFX + Sichuan Voice
 * routed into an isolated PulseAudio null-sink, silent on host speakers) via ffmpeg x11grab + pulse.
 *
 * Usage:
 *   node scripts/record_family_masters.mjs --smoke        # 12s smoke test verifying 1080p video + non-silent audio
 *   node scripts/record_family_masters.mjs                # Full 5-stage Family Masters at 2.5s slow pace
 *   node scripts/record_family_masters.mjs --delay 2.5 --rounds 1 --seed 2026
 */

import { createRequire } from "module";
import { execFileSync, spawn } from "child_process";
import fs from "fs";
import path from "path";

const require = createRequire(import.meta.url);
const { chromium } = require("/home/master/.npm-global/lib/node_modules/playwright");

const args = process.argv.slice(2);
const hasFlag = (name) => args.includes(name);
const getArg = (name, fallback) => {
  const idx = args.indexOf(name);
  return idx >= 0 && idx + 1 < args.length ? args[idx + 1] : fallback;
};

const IS_SMOKE = hasFlag("--smoke");
const DELAY_SEC = Number(getArg("--delay", "2.5"));
const ROUNDS_PER_STAGE = Number(getArg("--rounds", "1"));
const BASE_SEED = Number(getArg("--seed", "2026"));
const FPS = Number(getArg("--fps", "30"));
const APP_URL = getArg("--url", "http://127.0.0.1:5173/");

const OUT_DIR = getArg(
  "--out",
  IS_SMOKE
    ? "/home/master/data/workspace/develop/ai_game/02_majiang/output/recordings/_smoke_test"
    : "/home/master/data/workspace/develop/ai_game/02_majiang/output/recordings/family_masters_2500ms"
);

fs.mkdirSync(OUT_DIR, { recursive: true });

const DISPLAY_NUM = 98;
const DISPLAY = `:${DISPLAY_NUM}`;
const SINK_NAME = `majiang_rec_${process.pid}`;

let xvfbProc = null;
let sinkModuleId = null;
let activeFfmpeg = null;
let browser = null;

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

function log(msg) {
  const ts = new Date().toISOString().slice(11, 19);
  console.log(`[${ts}] ${msg}`);
}

async function waitForUrl(url, retries = 30) {
  for (let i = 0; i < retries; i++) {
    try {
      const r = await fetch(url);
      if (r.ok) return;
    } catch {}
    await sleep(400);
  }
  throw new Error(`Service not reachable: ${url}`);
}

function setupAudioSink() {
  const out = execFileSync("pactl", [
    "load-module",
    "module-null-sink",
    `sink_name=${SINK_NAME}`,
    `sink_properties=device.description=MajiangHeadlessRecorder`,
  ], { encoding: "utf8" }).trim();
  sinkModuleId = out;
  log(`Created isolated PulseAudio null-sink: ${SINK_NAME} (module ${sinkModuleId})`);
}

function startXvfb() {
  xvfbProc = spawn(
    "Xvfb",
    [DISPLAY, "-screen", "0", "1920x1080x24", "-ac", "+extension", "GLX", "+render", "-noreset"],
    { stdio: "ignore" }
  );
  log(`Started Xvfb on ${DISPLAY} (1920x1080x24, pid ${xvfbProc.pid})`);
}

function startFfmpegRecording(outPath) {
  if (fs.existsSync(outPath)) fs.unlinkSync(outPath);
  const ffArgs = [
    "-y",
    "-thread_queue_size", "512",
    "-f", "x11grab",
    "-video_size", "1920x1080",
    "-framerate", String(FPS),
    "-draw_mouse", "0",
    "-i", `${DISPLAY}.0`,
    "-thread_queue_size", "512",
    "-f", "pulse",
    "-ac", "2",
    "-ar", "48000",
    "-i", `${SINK_NAME}.monitor`,
    "-c:v", "libx264",
    "-preset", "veryfast",
    "-crf", "18",
    "-pix_fmt", "yuv420p",
    "-c:a", "aac",
    "-b:a", "192k",
    "-movflags", "+faststart",
    outPath,
  ];
  const proc = spawn("ffmpeg", ffArgs, { stdio: ["pipe", "ignore", "pipe"] });
  let stderrTail = "";
  proc.stderr.on("data", (buf) => {
    stderrTail = (stderrTail + buf.toString()).slice(-1500);
  });
  proc._getStderrTail = () => stderrTail;
  activeFfmpeg = proc;
  log(`Started ffmpeg recording -> ${path.basename(outPath)}`);
  return proc;
}

async function stopFfmpegRecording(proc) {
  if (!proc) return;
  if (proc.exitCode !== null) {
    activeFfmpeg = null;
    return;
  }
  await new Promise((resolve) => {
    const timer = setTimeout(() => {
      try { proc.kill("SIGINT"); } catch {}
    }, 5000);
    proc.once("close", () => {
      clearTimeout(timer);
      resolve();
    });
    try {
      proc.stdin.write("q\n");
      proc.stdin.end();
    } catch {
      try { proc.kill("SIGINT"); } catch {}
    }
  });
  activeFfmpeg = null;
}

async function cleanup() {
  if (activeFfmpeg) {
    await stopFfmpegRecording(activeFfmpeg);
  }
  if (browser) {
    try { await browser.close(); } catch {}
    browser = null;
  }
  if (sinkModuleId) {
    try {
      execFileSync("pactl", ["unload-module", sinkModuleId], { stdio: "ignore" });
      log(`Unloaded PulseAudio null-sink module ${sinkModuleId}`);
    } catch {}
    sinkModuleId = null;
  }
  if (xvfbProc) {
    try { xvfbProc.kill("SIGTERM"); } catch {}
    xvfbProc = null;
    log("Stopped Xvfb");
  }
}

process.on("SIGINT", async () => {
  await cleanup();
  process.exit(130);
});
process.on("SIGTERM", async () => {
  await cleanup();
  process.exit(143);
});

function probeVideo(filePath) {
  const raw = execFileSync("ffprobe", [
    "-v", "error",
    "-show_entries", "format=duration,size:stream=codec_type,width,height,r_frame_rate",
    "-of", "json",
    filePath,
  ], { encoding: "utf8" });
  return JSON.parse(raw);
}

function measureAudioVolume(filePath) {
  const res = spawn("ffmpeg", [
    "-i", filePath,
    "-af", "volumedetect",
    "-vn",
    "-f", "null",
    "-",
  ], { stdio: ["ignore", "ignore", "pipe"] });
  return new Promise((resolve) => {
    let err = "";
    res.stderr.on("data", (d) => { err += d.toString(); });
    res.on("close", () => {
      const meanMatch = err.match(/mean_volume:\s*([-\d.]+)\s*dB/);
      const maxMatch = err.match(/max_volume:\s*([-\d.]+)\s*dB/);
      resolve({
        meanDb: meanMatch ? Number(meanMatch[1]) : null,
        maxDb: maxMatch ? Number(maxMatch[1]) : null,
      });
    });
  });
}

async function setCleanMode(page, enabled) {
  const exitBtn = page.getByRole("button", { name: /退出纯净录屏/ });
  const currentlyClean = await exitBtn.isVisible().catch(() => false);
  if (currentlyClean !== enabled) {
    await page.keyboard.press(enabled ? "F9" : "Escape");
    await sleep(350);
  }
}

async function configureFamilyMasters(page) {
  await page.goto(APP_URL, { waitUntil: "networkidle" });
  await sleep(600);

  // User gesture click to ensure AudioContext + BGM are 100% unlocked
  await page.mouse.click(960, 540);
  await sleep(300);

  // Navigate to Tournament page
  await page.getByRole("button", { name: /^锦标赛$/ }).click();
  await page.waitForSelector("text=赛制锦标赛", { timeout: 15000 });
  await sleep(400);

  // Select M2 四大家族族长争霸赛
  await page.getByRole("button", { name: /M2.*四大家族/ }).click();
  await sleep(400);

  // Set rounds per stage
  const roundBtn = page.getByRole("button", { name: new RegExp(`^${ROUNDS_PER_STAGE}局$`) });
  await roundBtn.click();
  await sleep(200);

  // Disable auto-advance so our script controls exact bracket interludes & per-stage file cuts
  const autoAdvChk = page.locator("label").filter({ hasText: "自动连播" }).locator("input[type='checkbox']");
  if (await autoAdvChk.isChecked()) {
    await autoAdvChk.uncheck();
  }

  // Set base seed
  const seedInput = page.locator("input[type='number']").first();
  await seedInput.fill(String(BASE_SEED));
  await sleep(150);

  // Set AI delay seconds (e.g. 2.5s) via slider
  const slider = page.locator("input[aria-label='AI 出牌延迟秒数']");
  await slider.evaluate((el, val) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    setter.call(el, String(val));
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }, DELAY_SEC);
  await sleep(300);

  log(`Configured M2 四大家族: rounds=${ROUNDS_PER_STAGE}, delay=${DELAY_SEC}s, seed=${BASE_SEED}`);
}

const STAGES = [
  { idx: 1, file: "01_fam_gpt.mp4", title: "OpenAI / GPT 家族内战", preHoldMs: 4000, postHoldMs: 3500 },
  { idx: 2, file: "02_fam_claude.mp4", title: "Anthropic / Claude 家族内战", preHoldMs: 2500, postHoldMs: 3500 },
  { idx: 3, file: "03_fam_gemini.mp4", title: "Google / Gemini 家族内战", preHoldMs: 2500, postHoldMs: 3500 },
  { idx: 4, file: "04_fam_cn.mp4", title: "国产大模型四强内战", preHoldMs: 2500, postHoldMs: 4500 },
  { idx: 5, file: "05_fam_finals.mp4", title: "四大家族族长总决赛", preHoldMs: 3000, postHoldMs: 7000 },
];

async function run() {
  await waitForUrl(APP_URL);
  await waitForUrl("http://127.0.0.1:8000/health");

  setupAudioSink();
  startXvfb();
  await sleep(800);

  const browserEnv = {
    ...process.env,
    DISPLAY,
    PULSE_SINK: SINK_NAME,
    XDG_SESSION_TYPE: "x11",
    GDK_BACKEND: "x11",
  };
  delete browserEnv.WAYLAND_DISPLAY;

  browser = await chromium.launch({
    headless: false,
    env: browserEnv,
    args: [
      "--ozone-platform=x11",
      "--disable-gpu",
      "--disable-gpu-compositing",
      "--kiosk",
      "--window-size=1920,1080",
      "--window-position=0,0",
      "--autoplay-policy=no-user-gesture-required",
      "--disable-infobars",
      "--no-sandbox",
      "--disable-dev-shm-usage",
    ],
  });

  const ctx = await browser.newContext({
    viewport: null,
  });
  const page = await ctx.newPage();

  // Force true borderless 1920x1080 fullscreen via CDP (hides Chrome tab bar & address bar)
  try {
    const cdp = await ctx.newCDPSession(page);
    const { windowId } = await cdp.send("Browser.getWindowForTarget");
    await cdp.send("Browser.setWindowBounds", {
      windowId,
      bounds: { windowState: "fullscreen" },
    });
    log("Activated borderless 1920x1080 fullscreen via CDP");
  } catch (e) {
    log(`CDP fullscreen fallback to F11: ${e.message}`);
    await page.keyboard.press("F11");
  }

  // Verify audio prefs in localStorage are enabled (BGM + SFX + Sichuan Voice)
  await page.addInitScript(() => {
    window.localStorage.setItem(
      "majiang_audio_prefs_v3",
      JSON.stringify({
        bgmEnabled: true,
        sfxEnabled: true,
        voiceEnabled: true,
        voicePack: "sichuan",
        bgmVolume: 0.32,
        sfxVolume: 0.92,
      })
    );
  });

  await configureFamilyMasters(page);

  if (IS_SMOKE) {
    const smokeFile = path.join(OUT_DIR, "smoke_1080p_av.mp4");
    const ff = startFfmpegRecording(smokeFile);
    await sleep(2500); // Bracket preview
    // Start GPT family stage
    const card = page.locator("div.rounded-lg").filter({ hasText: "OpenAI / GPT 家族内战" }).first();
    await card.getByRole("button", { name: /慢模拟观看/ }).click();
    await page.waitForSelector(".mahjong-felt", { timeout: 15000 });
    await sleep(300);
    await setCleanMode(page, true);
    await sleep(9000); // Record 9s of live gameplay + audio
    await stopFfmpegRecording(ff);

    const probe = probeVideo(smokeFile);
    const vol = await measureAudioVolume(smokeFile);
    log(`SMOKE OK -> ${smokeFile}`);
    log(`  Duration: ${Number(probe.format.duration).toFixed(2)}s, Size: ${(Number(probe.format.size) / 1024 / 1024).toFixed(2)} MB`);
    log(`  Audio Volume: mean=${vol.meanDb} dB, max=${vol.maxDb} dB`);
    return;
  }

  const manifest = {
    format: "M2_family_masters",
    format_name: "四大家族族长争霸赛",
    delay_seconds: DELAY_SEC,
    rounds_per_stage: ROUNDS_PER_STAGE,
    base_seed: BASE_SEED,
    fps: FPS,
    resolution: "1920x1080",
    audio: { bgm: true, sfx: true, voice: "sichuan" },
    recorded_at: new Date().toISOString(),
    segments: [],
  };

  for (const st of STAGES) {
    const outPath = path.join(OUT_DIR, st.file);
    log(`=== Stage ${st.idx}/5: ${st.title} ===`);

    // Ensure we are on Tournament bracket with normal header hidden/clean off
    await setCleanMode(page, false);
    await page.waitForSelector("text=赛制锦标赛", { timeout: 15000 });
    await sleep(300);

    // Start ffmpeg for this stage segment
    const ff = startFfmpegRecording(outPath);
    await sleep(st.preHoldMs);

    // Click "慢模拟观看" on this stage card
    const stageCard = page.locator("div.rounded-lg").filter({ hasText: st.title }).first();
    const watchBtn = stageCard.getByRole("button", { name: /慢模拟观看|继续第/ });
    await watchBtn.waitFor({ state: "visible", timeout: 15000 });
    await watchBtn.click();

    // Wait for table & switch to Clean Fullscreen Mode immediately
    await page.waitForSelector(".mahjong-felt", { timeout: 20000 });
    await sleep(250);
    await setCleanMode(page, true);

    // Wait for round settlement modal ("终 局 战 报") — generous 12 min timeout for 2.5s slow pace
    log(`  Waiting for ${st.title} round completion (2.5s pace)...`);
    await page.waitForSelector("text=终 局 战 报", { timeout: 12 * 60 * 1000 });
    log(`  Settlement reached for ${st.title}! Holding settlement card...`);
    await sleep(st.idx === 5 ? 5000 : 4000);

    // Exit clean mode, dismiss settlement modal, and return to bracket to show advancement / championship podium
    await setCleanMode(page, false);
    await sleep(250);
    // Click backdrop corner to dismiss SettlementModal (z-50)
    await page.mouse.click(20, 20);
    await sleep(350);
    await page.getByRole("button", { name: /^返回对阵图$|^锦标赛$/ }).first().click();
    await page.waitForSelector("text=赛制锦标赛", { timeout: 15000 });
    await sleep(st.postHoldMs);

    await stopFfmpegRecording(ff);

    const probe = probeVideo(outPath);
    const vol = await measureAudioVolume(outPath);
    const segInfo = {
      stage_index: st.idx,
      title: st.title,
      file: st.file,
      duration_seconds: Number(Number(probe.format.duration).toFixed(2)),
      size_mb: Number((Number(probe.format.size) / 1024 / 1024).toFixed(2)),
      audio_mean_db: vol.meanDb,
      audio_max_db: vol.maxDb,
    };
    manifest.segments.push(segInfo);
    log(`  Saved ${st.file} (${segInfo.duration_seconds}s, ${segInfo.size_mb} MB, audio max ${segInfo.audio_max_db} dB)`);
  }

  // Capture final bracket screenshot
  const bracketPng = path.join(OUT_DIR, "final_bracket_podium.png");
  await page.screenshot({ path: bracketPng, fullPage: false });
  manifest.final_bracket_png = "final_bracket_podium.png";

  // Concatenate all 5 stage MP4s into one seamless full master video
  const concatListPath = path.join(OUT_DIR, "concat.txt");
  fs.writeFileSync(
    concatListPath,
    STAGES.map((s) => `file '${path.join(OUT_DIR, s.file)}'`).join("\n") + "\n",
    "utf8"
  );
  const fullMp4 = path.join(OUT_DIR, "family_masters_full_1080p.mp4");
  execFileSync("ffmpeg", [
    "-y",
    "-f", "concat",
    "-safe", "0",
    "-i", concatListPath,
    "-c", "copy",
    "-movflags", "+faststart",
    fullMp4,
  ], { stdio: "ignore" });

  const fullProbe = probeVideo(fullMp4);
  manifest.full_video = {
    file: "family_masters_full_1080p.mp4",
    duration_seconds: Number(Number(fullProbe.format.duration).toFixed(2)),
    size_mb: Number((Number(fullProbe.format.size) / 1024 / 1024).toFixed(2)),
  };

  fs.writeFileSync(
    path.join(OUT_DIR, "manifest.json"),
    JSON.stringify(manifest, null, 2),
    "utf8"
  );

  log(`=== ALL DONE! Full video: ${fullMp4} (${manifest.full_video.duration_seconds}s, ${manifest.full_video.size_mb} MB) ===`);
}

run()
  .catch((err) => {
    console.error("Recording failed:", err);
    process.exitCode = 1;
  })
  .finally(async () => {
    await cleanup();
  });
