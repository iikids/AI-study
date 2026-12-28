import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DESKTOP_ROOT = path.resolve(__dirname, '..');

function getElectronBinary() {
  const electronPath = require('electron');
  assert.equal(typeof electronPath, 'string', 'Electron binary path not resolved');
  assert.ok(fs.existsSync(electronPath), `Missing electron binary at ${electronPath}`);
  return electronPath;
}

function runElectronAndCollectReport({ url, userDataDir, extraEnv = {} }) {
  return new Promise((resolve, reject) => {
    let report = null;
    let settled = false;

    const server = http.createServer((req, res) => {
      if (req.method === 'POST' && req.url === '/__smoke_report') {
        let body = '';
        req.on('data', (chunk) => {
          body += chunk;
        });
        req.on('end', () => {
          try {
            report = JSON.parse(body);
            res.writeHead(200, { 'Content-Type': 'application/json' });
            res.end('{"ok":true}');
          } catch (err) {
            res.writeHead(400);
            res.end(String(err));
          }
          finish();
        });
        return;
      }

      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      res.end(`<!doctype html>
<html>
<head><meta charset="utf-8"><title>Smoke</title></head>
<body>
<script>
(async () => {
  const out = {};
  try {
    const api = window.desktopExam;
    out.hasDesktopExam = Boolean(api);
    out.isDesktopApp = api?.isDesktopApp;
    out.nodeIsolated = typeof window.require === 'undefined' && typeof window.process === 'undefined';
    out.apiBase = window.__DESKTOP_API_BASE__;
    out.appVersion = await api.getAppVersion();
    out.initialServerUrl = await api.getServerUrl();
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    out.webAudioAvailable = typeof AudioCtx === 'function';
    if (out.webAudioAvailable) {
      const ctx = new AudioCtx();
      out.webAudioState = ctx.state;
      await ctx.close();
    }
    out.mp3CanPlay = Boolean(new Audio().canPlayType('audio/mpeg'));

    const unsub = api.onFocusViolation(() => {});
    out.unsubIsFunction = typeof unsub === 'function';
    unsub();

    out.enterExam = await api.enterExamMode('smoke-attempt-01');
    out.blockedDuringExam = await api.setServerUrl('http://127.0.0.1:9999');
    out.exitExam = await api.exitExamMode();

    out.invalidUrl = await api.setServerUrl('javascript:alert(1)');
    out.validUrl = await api.setServerUrl('http://192.168.10.20:8080/');
    out.updatedServerUrl = await api.getServerUrl();
  } catch (err) {
    out.error = String(err && err.stack ? err.stack : err);
  }
  await fetch('/__smoke_report', {
    method: 'POST',
    keepalive: true,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(out),
  });
})();
</script>
</body>
</html>`);
    });

    let child = null;
    let timeout = null;

    const cleanup = () => {
      if (timeout) clearTimeout(timeout);
      if (child && !child.killed) {
        child.kill();
      }
      server.close();
    };

    const finish = (err) => {
      if (settled) return;
      settled = true;
      cleanup();
      if (err) reject(err);
      else resolve(report);
    };

    server.listen(0, '127.0.0.1', () => {
      const addr = server.address();
      const targetUrl = url || `http://127.0.0.1:${addr.port}`;
      const electronBin = getElectronBinary();
      const stderrChunks = [];

      child = spawn(electronBin, ['.', `--user-data-dir=${userDataDir}`], {
        cwd: DESKTOP_ROOT,
        env: {
          ...process.env,
          DESKTOP_SMOKE_TEST: '1',
          VITE_DEV_SERVER_URL: targetUrl,
          ...extraEnv,
        },
        stdio: ['ignore', 'pipe', 'pipe'],
      });

      child.stderr.on('data', (d) => stderrChunks.push(d.toString()));
      child.on('error', (err) => finish(err));
      child.on('exit', (code) => {
        if (!settled && !report) {
          finish(
            new Error(
              `Electron exited prematurely (code=${code}): ${stderrChunks.join('')}`,
            ),
          );
        }
      });

      timeout = setTimeout(() => {
        finish(
          new Error(
            `Smoke test timed out waiting for Electron renderer report. stderr:\n${stderrChunks.join('')}`,
          ),
        );
      }, 20000);
    });
  });
}

async function main() {
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'smart-learning-smoke-'));
  try {
    const report = await runElectronAndCollectReport({ userDataDir });
    assert.equal(report.error, undefined, `Renderer error: ${report.error}`);
    assert.equal(report.hasDesktopExam, true);
    assert.equal(report.isDesktopApp, true);
    assert.equal(report.nodeIsolated, true, 'nodeIntegration must be false & contextIsolation true');
    assert.equal(report.apiBase, '');
    assert.equal(report.appVersion, '5.0.0');
    assert.equal(report.webAudioAvailable, true, 'Web Audio API must be available in renderer');
    assert.equal(report.mp3CanPlay, true, '<audio> must support audio/mpeg playback');
    assert.equal(report.initialServerUrl, 'http://47.103.86.6');
    assert.equal(report.unsubIsFunction, true);
    assert.deepEqual(report.enterExam, { ok: true });
    assert.equal(report.blockedDuringExam.ok, false, 'Must block server URL change during active exam');
    assert.deepEqual(report.exitExam, { ok: true });
    assert.equal(report.invalidUrl.ok, false);
    assert.deepEqual(report.validUrl, { ok: true, url: 'http://192.168.10.20:8080' });
    assert.equal(report.updatedServerUrl, 'http://192.168.10.20:8080');

    // Verify config.json persisted cleanly on disk
    const cfgPath = path.join(userDataDir, 'config.json');
    assert.ok(fs.existsSync(cfgPath), 'config.json must be written to userData');
    const persisted = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
    assert.equal(persisted.serverUrl, 'http://192.168.10.20:8080');

    console.log('[smoke-test] HTTP mode PASS:', JSON.stringify(report));

    // Also test bundled app://local/ mode with dynamic __DESKTOP_API_BASE__ injection
    await runBundledModeSmokeTest();
  } finally {
    // Allow brief delay for Electron file handle release on Windows before removing temp dir
    await new Promise((r) => setTimeout(r, 400));
    fs.rmSync(userDataDir, { recursive: true, force: true });
  }
}

async function stopProcessAndWait(child) {
  if (!child || child.exitCode !== null) {
    return;
  }
  await new Promise((resolve) => {
    const timer = setTimeout(resolve, 2000);
    child.once('exit', () => {
      clearTimeout(timer);
      resolve();
    });
    child.kill();
  });
}

async function runBundledModeSmokeTest() {
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'smart-learning-bundled-'));
  const tempWebDistDir = fs.mkdtempSync(path.join(os.tmpdir(), 'smart-learning-webdist-'));

  let report = null;
  const reportServer = http.createServer((req, res) => {
    if (req.method === 'OPTIONS') {
      res.writeHead(204);
      res.end();
      return;
    }
    if (req.method === 'GET' && req.url === '/uploads/audio/vibe/smoke.mp3') {
      res.writeHead(200, {
        'Content-Type': 'audio/mpeg',
        'Accept-Ranges': 'bytes',
      });
      res.end(Buffer.from('ID3\x03\x00\x00\x00\x00\x00\x00'));
      return;
    }
    if (req.method === 'POST' && req.url === '/api/smoke-bundled') {
      let body = '';
      req.on('data', (c) => {
        body += c;
      });
      req.on('end', () => {
        report = JSON.parse(body);
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end('{"ok":true}');
      });
      return;
    }
    res.writeHead(404);
    res.end();
  });

  let child = null;
  try {
    await new Promise((resolve) => reportServer.listen(0, '127.0.0.1', resolve));
    const port = reportServer.address().port;
    const configuredUrl = `http://127.0.0.1:${port}`;

    // Pre-write config.json pointing to our local report server with bundled mode
    fs.writeFileSync(
      path.join(userDataDir, 'config.json'),
      JSON.stringify({ serverUrl: configuredUrl, loadMode: 'bundled' }),
      'utf8',
    );

    fs.writeFileSync(
      path.join(tempWebDistDir, 'index.html'),
      `<!doctype html>
<html><head><meta charset="utf-8"><title>Bundled Smoke</title></head>
<body><script>
(async () => {
  const audioRes = await fetch('/uploads/audio/vibe/smoke.mp3', {
    headers: { Range: 'bytes=0-9' },
  });
  const payload = {
    locationHref: window.location.href,
    isDesktopApp: window.desktopExam?.isDesktopApp,
    apiBase: window.__DESKTOP_API_BASE__,
    serverUrl: await window.desktopExam.getServerUrl(),
    audioProxyStatus: audioRes.status,
    audioProxyAcceptRanges: audioRes.headers.get('accept-ranges'),
  };
  // Call configured server directly using injected __DESKTOP_API_BASE__ (proves dynamic base + CORS!)
  await fetch(window.__DESKTOP_API_BASE__ + '/api/smoke-bundled', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
})();
</script></body></html>`,
      'utf8',
    );

    const electronBin = getElectronBinary();
    const stderrChunks = [];
    child = spawn(electronBin, ['.', `--user-data-dir=${userDataDir}`, '--bundled'], {
      cwd: DESKTOP_ROOT,
      env: {
        ...process.env,
        DESKTOP_SMOKE_TEST: '1',
        DESKTOP_WEB_DIST_DIR: tempWebDistDir,
      },
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    child.stderr.on('data', (d) => stderrChunks.push(d.toString()));

    const deadline = Date.now() + 20000;
    while (!report && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 150));
    }
    await stopProcessAndWait(child);

    assert.ok(
      report,
      `Bundled mode smoke test did not receive report. stderr:\n${stderrChunks.join('')}`,
    );
    assert.equal(report.locationHref, 'app://local/');
    assert.equal(report.isDesktopApp, true);
    assert.equal(report.apiBase, configuredUrl);
    assert.equal(report.serverUrl, configuredUrl);
    assert.equal(report.audioProxyStatus, 200, 'Bundled app://local/ must proxy /uploads/audio/* cleanly');
    assert.equal(report.audioProxyAcceptRanges, 'bytes');
    console.log('[smoke-test] Bundled app://local/ mode PASS:', JSON.stringify(report));
  } finally {
    await stopProcessAndWait(child);
    reportServer.close();
    await new Promise((r) => setTimeout(r, 300));
    fs.rmSync(tempWebDistDir, { recursive: true, force: true });
    fs.rmSync(userDataDir, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error('[smoke-test] FAIL:', err);
  process.exit(1);
});
