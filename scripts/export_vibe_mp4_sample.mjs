#!/usr/bin/env node
/**
 * V5.1 Minimalist + 0ms Beat-Synced Benchmark Showcase Exporter
 * - Renders 8 crisp 1920x1080 16:9 HD PNG previews (clean_light & clean_dark PPT + 0ms beat-synced Vibe frames)
 * - Renders 2 real 1080p 30fps H.264 (yuv420p bt709) + AAC .mp4 videos (YunjianNeural voice + gentle restrained beat SFX)
 *
 * Usage:
 *   node scripts/export_vibe_mp4_sample.mjs             # Full export: 8 HD PNGs + 2 1080p MP4s
 *   node scripts/export_vibe_mp4_sample.mjs --png-only  # Fast preview PNGs only
 *   node scripts/export_vibe_mp4_sample.mjs --mp4-only  # Render MP4s only
 */

import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT_DIR = path.resolve(__dirname, '..');
const WEB_DIR = path.join(ROOT_DIR, 'apps', 'web');
const SAMPLES_DIR = path.join(ROOT_DIR, 'packages', 'shared-specs', 'v5', 'samples');
const PREVIEWS_DIR = path.join(SAMPLES_DIR, 'previews_v5_2');
const ARTIFACT_DIR =
  process.env.V5_ARTIFACT_DIR ||
  'C:\\Users\\Administrator\\.gemini\\antigravity\\brain\\c1dc6b8f-bbd7-4a62-a2c9-bd8f1e2e6617';

const FPS = 30;
const EXPORT_PORT = Number(process.env.EXPORT_PORT || 5199);
const BASE_URL = `http://127.0.0.1:${EXPORT_PORT}`;

const args = new Set(process.argv.slice(2));
const PNG_ONLY = args.has('--png-only');
const MP4_ONLY = args.has('--mp4-only');

// =========================================================================
// 1. Local Chromium, FFmpeg & Vite Dev Server Helpers
// =========================================================================

function findChromiumExe() {
  const localAppData = process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local');
  const pwDir = path.join(localAppData, 'ms-playwright');
  if (fs.existsSync(pwDir)) {
    const entries = fs
      .readdirSync(pwDir)
      .filter((d) => d.startsWith('chromium-'))
      .sort()
      .reverse();
    for (const dir of entries) {
      const candidate = path.join(pwDir, dir, 'chrome-win64', 'chrome.exe');
      if (fs.existsSync(candidate)) return candidate;
    }
  }
  const fallbacks = [
    'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  ];
  for (const p of fallbacks) {
    if (fs.existsSync(p)) return p;
  }
  return null;
}

function findFfmpegExe() {
  try {
    const out = execFileSync(
      'python',
      ['-c', 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())'],
      { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] },
    ).trim();
    if (out && fs.existsSync(out)) return out;
  } catch {
    // fall through
  }
  return 'ffmpeg';
}

function waitForHttp(url, timeoutMs = 30000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const attempt = () => {
      const req = http.get(url, (res) => {
        res.resume();
        if (res.statusCode && res.statusCode >= 200 && res.statusCode < 400) {
          resolve();
        } else if (Date.now() - start > timeoutMs) {
          reject(new Error(`Timeout waiting for ${url} (HTTP ${res.statusCode})`));
        } else {
          setTimeout(attempt, 300);
        }
      });
      req.on('error', () => {
        if (Date.now() - start > timeoutMs) {
          reject(new Error(`Timeout connecting to ${url}`));
        } else {
          setTimeout(attempt, 300);
        }
      });
    };
    attempt();
  });
}

function startViteDevServer() {
  const viteBin = path.join(WEB_DIR, 'node_modules', 'vite', 'bin', 'vite.js');
  if (!fs.existsSync(viteBin)) {
    throw new Error(`Vite binary not found at ${viteBin}`);
  }
  const child = spawn(
    process.execPath,
    [viteBin, '--host', '127.0.0.1', '--port', String(EXPORT_PORT), '--strictPort'],
    {
      cwd: WEB_DIR,
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    },
  );
  child.stderr.on('data', (chunk) => {
    const text = chunk.toString();
    if (text.toLowerCase().includes('error')) {
      process.stderr.write(`[vite] ${text}`);
    }
  });
  return child;
}

// =========================================================================
// 2. Gentle, Restrained Beat-Synced 48kHz Stereo WAV SFX Synthesizer
// =========================================================================

function synthesizeBeatSfxWav(video, outWavPath) {
  const sr = 48000;
  const scenes = video.scenes || [];
  const lastEnd = scenes.reduce((m, s) => Math.max(m, s.start_ms + s.duration_ms), 0);
  const totalMs = Math.max(video.total_duration_ms || 0, lastEnd) + 400;
  const totalSamples = Math.ceil((totalMs / 1000) * sr);
  const left = new Float32Array(totalSamples);
  const right = new Float32Array(totalSamples);

  let seed = 133742;
  const nextRand = () => {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return (seed / 0xffffffff) * 2 - 1;
  };

  const addSample = (idx, lVal, rVal) => {
    if (idx >= 0 && idx < totalSamples) {
      left[idx] += lVal;
      right[idx] += rVal;
    }
  };

  const addSoftWhoosh = (startMs, gain = 0.14) => {
    const dur = 0.24;
    const len = Math.floor(dur * sr);
    const base = Math.floor((startMs / 1000) * sr);
    let lp = 0;
    for (let i = 0; i < len; i++) {
      const t = i / len;
      const env = Math.sin(Math.PI * t) * Math.pow(1 - t, 0.5);
      lp += 0.06 * (nextRand() - lp);
      const s = lp * 1.4 * env * gain;
      addSample(base + i, s * 0.97, s * 1.03);
    }
  };

  const addSoftDing = (startMs, gain = 0.18) => {
    const dur = 0.42;
    const len = Math.floor(dur * sr);
    const base = Math.floor((startMs / 1000) * sr);
    const freqs = [523.25, 659.25, 783.99];
    const weights = [0.6, 0.28, 0.12];
    for (let i = 0; i < len; i++) {
      const sec = i / sr;
      const attack = Math.min(1, sec / 0.012);
      const decay = Math.exp(-sec * 8.2);
      let v = 0;
      for (let f = 0; f < freqs.length; f++) {
        v += Math.sin(2 * Math.PI * freqs[f] * sec) * weights[f];
      }
      const s = v * attack * decay * gain;
      addSample(base + i, s, s);
    }
  };

  const addSoftTap = (startMs, gain = 0.15) => {
    const dur = 0.028;
    const len = Math.floor(dur * sr);
    const base = Math.floor((startMs / 1000) * sr);
    for (let i = 0; i < len; i++) {
      const sec = i / sr;
      const env = Math.exp(-sec * 180);
      const s = Math.sin(2 * Math.PI * (420 - sec * 6000) * sec) * env * gain;
      addSample(base + i, s, s);
    }
  };

  const addSoftAlert = (startMs, gain = 0.16) => {
    for (let pulse = 0; pulse < 2; pulse++) {
      const pBase = Math.floor(((startMs + pulse * 145) / 1000) * sr);
      const len = Math.floor(0.10 * sr);
      for (let i = 0; i < len; i++) {
        const sec = i / sr;
        const f = (pulse === 0 ? 330 : 250) - sec * 120;
        const env = Math.min(1, sec / 0.01) * Math.exp(-sec * 20);
        const s = Math.sin(2 * Math.PI * f * sec) * env * gain;
        addSample(pBase + i, s, s);
      }
    }
  };

  for (const sc of scenes) {
    const beats = sc.beats || [];
    if (beats.length > 0) {
      for (const b of beats) {
        if (!b.sfx) continue;
        const tag = String(b.sfx).toLowerCase();
        if (tag.includes('whoosh')) addSoftWhoosh(b.start_ms);
        else if (tag.includes('alert') || tag.includes('pitfall')) addSoftAlert(b.start_ms);
        else if (tag.includes('tap') || tag.includes('key')) addSoftTap(b.start_ms);
        else if (tag.includes('ding') || tag.includes('chime') || tag.includes('hit')) addSoftDing(b.start_ms);
      }
    } else {
      addSoftWhoosh(sc.start_ms);
    }
  }

  const numChannels = 2;
  const bitsPerSample = 16;
  const blockAlign = (numChannels * bitsPerSample) / 8;
  const byteRate = sr * blockAlign;
  const dataSize = totalSamples * blockAlign;
  const buf = Buffer.alloc(44 + dataSize);

  buf.write('RIFF', 0);
  buf.writeUInt32LE(36 + dataSize, 4);
  buf.write('WAVE', 8);
  buf.write('fmt ', 12);
  buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(numChannels, 22);
  buf.writeUInt32LE(sr, 24);
  buf.writeUInt32LE(byteRate, 28);
  buf.writeUInt16LE(blockAlign, 32);
  buf.writeUInt16LE(bitsPerSample, 34);
  buf.write('data', 36);
  buf.writeUInt32LE(dataSize, 40);

  let offset = 44;
  for (let i = 0; i < totalSamples; i++) {
    const lClamped = Math.max(-0.98, Math.min(0.98, left[i]));
    const rClamped = Math.max(-0.98, Math.min(0.98, right[i]));
    buf.writeInt16LE(Math.round(lClamped * 32767), offset);
    buf.writeInt16LE(Math.round(rClamped * 32767), offset + 2);
    offset += 4;
  }

  fs.writeFileSync(outWavPath, buf);
}

// =========================================================================
// 3. Python Playwright Subprocess Workers
// =========================================================================

const PY_CAPTURE_PNGS = String.raw`
import json, os, shutil, sys
from playwright.sync_api import sync_playwright

cfg = json.loads(sys.stdin.read())
base_url = cfg["baseUrl"]
tasks = cfg["tasks"]
out_dirs = cfg["outDirs"]

for d in out_dirs:
    os.makedirs(d, exist_ok=True)

with sync_playwright() as p:
    launch_opts = {"headless": True}
    if cfg.get("chromiumExe"):
        launch_opts["executable_path"] = cfg["chromiumExe"]
    browser = p.chromium.launch(**launch_opts)
    ctx = browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
    page = ctx.new_page()

    current_key = None
    for t in tasks:
        key = (t["lesson"], t["mode"])
        if key != current_key:
            url = f"{base_url}/v5-samples?lesson={t['lesson']}&mode={t['mode']}&export=1"
            page.goto(url, wait_until="networkidle")
            page.wait_for_function("() => window.__v5Ready === true", timeout=20000)
            page.evaluate("() => document.fonts.ready")
            current_key = key

        if t["mode"] == "ppt":
            step_arg = "undefined" if t.get("step") is None else str(int(t["step"]))
            page.evaluate(f"() => window.__v5SetSlide({int(t['slide'])}, {step_arg})")
        else:
            page.evaluate(f"() => window.__v5SetTime({int(t['timeMs'])})")

        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        primary_path = os.path.join(out_dirs[0], t["filename"])
        page.screenshot(path=primary_path, type="png")
        for extra_dir in out_dirs[1:]:
            shutil.copy2(primary_path, os.path.join(extra_dir, t["filename"]))
        print(f"[PNG] {t['filename']} ({os.path.getsize(primary_path):,} B)", flush=True)

    browser.close()
`;

const PY_RENDER_MP4 = String.raw`
import base64, json, os, subprocess, sys, time
from playwright.sync_api import sync_playwright

cfg = json.loads(sys.stdin.read())
lesson = cfg["lesson"]
url = cfg["url"]
total_ms = int(cfg["totalMs"])
fps = int(cfg["fps"])
audio_mp3 = cfg["audioMp3"]
sfx_wav = cfg["sfxWav"]
out_mp4 = cfg["outMp4"]
fallback_mp4 = cfg["fallbackMp4"]
tmp_mp4 = out_mp4 + ".rendering.mp4"
ffmpeg_exe = cfg["ffmpegExe"]

total_frames = max(1, int((total_ms / 1000.0) * fps) + 1)
print(f"[MP4:{lesson}] Starting {total_frames} frames @ {fps}fps ({total_ms/1000:.2f}s) -> {out_mp4}", flush=True)
t0 = time.time()

ffmpeg_cmd = [
    ffmpeg_exe,
    "-y",
    "-loglevel", "error",
    "-f", "image2pipe",
    "-vcodec", "mjpeg",
    "-framerate", str(fps),
    "-i", "pipe:0",
    "-i", audio_mp3,
    "-i", sfx_wav,
    "-filter_complex",
    "[1:a]volume=1.0[voice];[2:a]volume=0.14[sfx];[voice][sfx]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]",
    "-map", "0:v:0",
    "-map", "[aout]",
    "-vf", "scale=in_range=full:out_range=tv,format=yuv420p",
    "-c:v", "libx264",
    "-preset", "fast",
    "-crf", "18",
    "-pix_fmt", "yuv420p",
    "-color_range", "tv",
    "-colorspace", "bt709",
    "-color_primaries", "bt709",
    "-color_trc", "bt709",
    "-r", str(fps),
    "-c:a", "aac",
    "-b:a", "192k",
    "-ar", "48000",
    "-ac", "2",
    "-movflags", "+faststart",
    "-shortest",
    tmp_mp4,
]

proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE)

try:
    with sync_playwright() as p:
        launch_opts = {"headless": True}
        if cfg.get("chromiumExe"):
            launch_opts["executable_path"] = cfg["chromiumExe"]
        browser = p.chromium.launch(**launch_opts)
        ctx = browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        page = ctx.new_page()
        page.goto(url, wait_until="networkidle")
        page.wait_for_function("() => window.__v5Ready === true", timeout=20000)
        page.evaluate("() => document.fonts.ready")
        cdp = ctx.new_cdp_session(page)

        report_every = max(1, total_frames // 10)
        for i in range(total_frames):
            ms = min(total_ms, int(round((i * 1000.0) / fps)))
            page.evaluate(f"() => {{ window.__v5SetTime({ms}); return new Promise(r => requestAnimationFrame(r)); }}")
            shot = cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 95})
            proc.stdin.write(base64.b64decode(shot["data"]))
            if (i + 1) % report_every == 0 or i == total_frames - 1:
                pct = ((i + 1) / total_frames) * 100.0
                elapsed = time.time() - t0
                print(f"[MP4:{lesson}] {pct:5.1f}% ({i+1}/{total_frames}) elapsed={elapsed:.1f}s", flush=True)

        browser.close()
finally:
    if proc.stdin:
        proc.stdin.close()

ret = proc.wait()
if ret != 0:
    raise RuntimeError(f"ffmpeg exited with code {ret}")
final_path = out_mp4
try:
    os.replace(tmp_mp4, out_mp4)
except PermissionError:
    os.replace(tmp_mp4, fallback_mp4)
    final_path = fallback_mp4
    print(f"[MP4:{lesson}] Primary file locked by player, saved cleanly to {fallback_mp4}", flush=True)
elapsed = time.time() - t0
print(f"[MP4:{lesson}] DONE in {elapsed:.1f}s -> {final_path} ({os.path.getsize(final_path):,} B)", flush=True)
`;

function runPythonScript(scriptSource, jsonPayload) {
  return new Promise((resolve, reject) => {
    const child = spawn('python', ['-u', '-c', scriptSource], {
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    });
    child.stdout.on('data', (d) => process.stdout.write(d));
    child.stderr.on('data', (d) => process.stderr.write(d));
    child.on('error', reject);
    child.on('close', (code) => {
      if (code === 0) resolve();
      else reject(new Error(`Python worker exited with code ${code}`));
    });
    child.stdin.write(JSON.stringify(jsonPayload));
    child.stdin.end();
  });
}

// =========================================================================
// 4. Smart Dynamic Frame & Slide Picker + Orchestration
// =========================================================================

function findSlideIdx(lesson, preferredLayouts, fallbackIdx = 0) {
  const slides = lesson.slides || [];
  for (const lay of preferredLayouts) {
    const idx = slides.findIndex((s) => s.layout === lay);
    if (idx !== -1) return idx;
  }
  return Math.min(fallbackIdx, Math.max(0, slides.length - 1));
}

function pickBeatHighlightMs(video, sceneTypes, preferPredicate) {
  const scenes = video.scenes || [];
  const matchingScenes = scenes.filter((s) => sceneTypes.includes(s.type));
  if (preferPredicate) {
    for (const sc of matchingScenes) {
      const hit = (sc.beats || []).find(preferPredicate);
      if (hit) {
        return Math.round(hit.start_ms + Math.min(hit.duration_ms * 0.55, 1200));
      }
    }
  }
  const sc = matchingScenes[matchingScenes.length - 1] || scenes[Math.min(3, scenes.length - 1)];
  if (!sc) return 1000;
  const beats = sc.beats || [];
  if (beats.length > 0) {
    const targetBeat = beats[Math.max(0, beats.length - 1)];
    return Math.round(targetBeat.start_ms + Math.min(targetBeat.duration_ms * 0.55, 1200));
  }
  return Math.round(sc.start_ms + sc.duration_ms * 0.72);
}

async function main() {
  const vibeJsonPath = path.join(SAMPLES_DIR, 'vibe_samples_2.json');
  const slidesJsonPath = path.join(SAMPLES_DIR, 'slides_samples_2.json');
  if (!fs.existsSync(vibeJsonPath) || !fs.existsSync(slidesJsonPath)) {
    throw new Error('Missing slides_samples_2.json or vibe_samples_2.json');
  }

  const slidesData = JSON.parse(fs.readFileSync(slidesJsonPath, 'utf8'));
  const vibeData = JSON.parse(fs.readFileSync(vibeJsonPath, 'utf8'));
  const ffmpegExe = findFfmpegExe();
  const chromiumExe = findChromiumExe();
  console.log(`[V5.1 Export] Using ffmpeg: ${ffmpegExe}`);
  if (chromiumExe) console.log(`[V5.1 Export] Using Chromium: ${chromiumExe}`);
  console.log(`[V5.1 Export] Starting Vite dev server on ${BASE_URL}...`);

  const viteProc = startViteDevServer();
  const tempFiles = [];

  try {
    await waitForHttp(`${BASE_URL}/v5-samples/vibe_samples_2.json`, 30000);
    console.log(`[V5.1 Export] Vite dev server ready.`);

    const p0Slides = slidesData.lessons.p0_01_computer_env;
    const p2Slides = slidesData.lessons.p2_04_binary_search;
    const p0Video = vibeData.lessons.p0_01_computer_env;
    const p2Video = vibeData.lessons.p2_04_binary_search;

    if (!MP4_ONLY) {
      const p0CodeIdx =
        p0Slides.slides.findIndex(
          (s) => s.layout === 'code_focus' && s.code?.stdout && s.code.stdout.includes('\n'),
        ) !== -1
          ? p0Slides.slides.findIndex(
              (s) => s.layout === 'code_focus' && s.code?.stdout && s.code.stdout.includes('\n'),
            )
          : findSlideIdx(p0Slides, ['code_focus', 'code_spotlight'], 3);
      const p0PitfallIdx = findSlideIdx(p0Slides, ['pitfall_single', 'pitfall_vs'], 6);
      const p2DryRunIdx = findSlideIdx(p2Slides, ['step_dryrun'], 3);
      const p2ProblemIdx = p2Slides.slides.findIndex((s) => Boolean(s.problem_card));
      const p2DiagramIdx =
        p2Slides.slides.findIndex((s) => s.layout === 'concept_focus' && s.diagram?.svg) !== -1
          ? p2Slides.slides.findIndex((s) => s.layout === 'concept_focus' && s.diagram?.svg)
          : findSlideIdx(p2Slides, ['concept_focus', 'diagram', 'bento_grid'], 2);

      const p0VibeMs = pickBeatHighlightMs(
        p0Video,
        ['code_walkthrough', 'code_typewriter'],
        (b) => (b.focus?.show_stdout_count ?? 0) > 0,
      );
      const p2VibeMs = pickBeatHighlightMs(
        p2Video,
        ['array_dryrun', 'algo_visualizer'],
        (b) => b.focus?.status === 'found',
      );

      const pngTasks = [
        { filename: 'v5_2_p0_ppt_cover.png', lesson: 'p0_01_computer_env', mode: 'ppt', slide: 0 },
        { filename: 'v5_2_p0_ppt_code.png', lesson: 'p0_01_computer_env', mode: 'ppt', slide: p0CodeIdx },
        { filename: 'v5_2_p0_ppt_pitfall.png', lesson: 'p0_01_computer_env', mode: 'ppt', slide: p0PitfallIdx },
        { filename: 'v5_2_p2_ppt_cover.png', lesson: 'p2_04_binary_search', mode: 'ppt', slide: 0 },
        ...(p2ProblemIdx !== -1
          ? [{ filename: 'v5_2_p2_ppt_problem.png', lesson: 'p2_04_binary_search', mode: 'ppt', slide: p2ProblemIdx }]
          : []),
        { filename: 'v5_2_p2_ppt_concept.png', lesson: 'p2_04_binary_search', mode: 'ppt', slide: p2DiagramIdx },
        { filename: 'v5_2_p2_ppt_dryrun.png', lesson: 'p2_04_binary_search', mode: 'ppt', slide: p2DryRunIdx, step: 1 },
        { filename: 'v5_2_p0_vibe_frame.png', lesson: 'p0_01_computer_env', mode: 'vibe', timeMs: p0VibeMs },
        { filename: 'v5_2_p2_vibe_frame.png', lesson: 'p2_04_binary_search', mode: 'vibe', timeMs: p2VibeMs },
      ];

      await runPythonScript(PY_CAPTURE_PNGS, {
        baseUrl: BASE_URL,
        tasks: pngTasks,
        outDirs: [PREVIEWS_DIR, ARTIFACT_DIR],
        chromiumExe,
      });
    }

    if (!PNG_ONLY) {
      const jobs = ['p0_01_computer_env', 'p2_04_binary_search'].map((lessonCode) => {
        const video = vibeData.lessons[lessonCode];
        const audioMp3 = path.join(SAMPLES_DIR, 'audio', `${lessonCode}.mp3`);
        if (!fs.existsSync(audioMp3)) {
          throw new Error(`Missing Edge-TTS audio MP3: ${audioMp3}`);
        }
        const sfxWav = path.join(os.tmpdir(), `v5_sfx_${lessonCode}_${Date.now()}.wav`);
        tempFiles.push(sfxWav);
        synthesizeBeatSfxWav(video, sfxWav);

        const lastEnd = video.scenes.reduce((m, s) => Math.max(m, s.start_ms + s.duration_ms), 0);
        const totalMs = Math.max(video.total_duration_ms || 0, lastEnd);
        const outMp4 = path.join(SAMPLES_DIR, `${lessonCode}_v5_2.mp4`);
        const fallbackMp4 = path.join(SAMPLES_DIR, `${lessonCode}_v5_2_new.mp4`);

        return runPythonScript(PY_RENDER_MP4, {
          lesson: lessonCode,
          url: `${BASE_URL}/v5-samples?lesson=${lessonCode}&mode=vibe&t=0&export=1`,
          totalMs,
          fps: FPS,
          audioMp3,
          sfxWav,
          outMp4,
          fallbackMp4,
          ffmpegExe,
          chromiumExe,
        });
      });

      await Promise.all(jobs);
    }

    console.log('[V5.1 Export] All requested assets exported successfully!');
  } finally {
    viteProc.kill();
    for (const f of tempFiles) {
      try {
        if (fs.existsSync(f)) fs.unlinkSync(f);
      } catch {
        // ignore
      }
    }
  }
}

main().catch((err) => {
  console.error('[V5.1 Export] FAILED:', err);
  process.exit(1);
});
