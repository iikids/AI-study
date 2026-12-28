import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { describe, it } from 'node:test';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const DESKTOP_ROOT = path.resolve(__dirname, '..');

const {
  normalizeServerUrl,
  isAllowedNavigationUrl,
} = require('../dist/shared/url.js');
const {
  ConfigStore,
  clampBoundsToWorkArea,
} = require('../dist/main/config.js');
const {
  ExamModeController,
  isBlockedExamShortcut,
} = require('../dist/main/exam-mode.js');
const {
  DEFAULT_SERVER_URL,
  IPC_CHANNELS,
  APP_ORIGIN,
} = require('../dist/shared/ipc.js');
const {
  probeRemoteServer,
  resolveStartupTarget,
} = require('../dist/main/startup.js');

class MockWebContents extends EventEmitter {
  constructor() {
    super();
    this.sent = [];
    this.devToolsOpen = false;
    this.destroyed = false;
  }
  send(channel, payload) {
    this.sent.push({ channel, payload });
  }
  closeDevTools() {
    this.devToolsOpen = false;
  }
  isDevToolsOpened() {
    return this.devToolsOpen;
  }
  isDestroyed() {
    return this.destroyed;
  }
}

class MockWindow extends EventEmitter {
  constructor() {
    super();
    this.webContents = new MockWebContents();
    this.destroyed = false;
    this.fullScreen = false;
    this.maximized = false;
    this.minimized = false;
    this.alwaysOnTop = false;
    this.alwaysOnTopLevel = undefined;
    this.menuBarVisible = true;
    this.bounds = { x: 120, y: 80, width: 1280, height: 800 };
    this.focusCount = 0;
  }
  isDestroyed() {
    return this.destroyed;
  }
  isFullScreen() {
    return this.fullScreen;
  }
  setFullScreen(flag) {
    this.fullScreen = flag;
  }
  isMaximized() {
    return this.maximized;
  }
  maximize() {
    this.maximized = true;
  }
  unmaximize() {
    this.maximized = false;
  }
  isMinimized() {
    return this.minimized;
  }
  restore() {
    this.minimized = false;
  }
  isAlwaysOnTop() {
    return this.alwaysOnTop;
  }
  setAlwaysOnTop(flag, level) {
    this.alwaysOnTop = flag;
    this.alwaysOnTopLevel = level;
  }
  setMenuBarVisibility(visible) {
    this.menuBarVisible = visible;
  }
  getBounds() {
    return { ...this.bounds };
  }
  setBounds(bounds) {
    this.bounds = { ...bounds };
  }
  focus() {
    this.focusCount += 1;
  }
}

describe('URL validation and navigation guards', () => {
  it('normalizes valid http/https and bare host URLs', () => {
    assert.deepEqual(normalizeServerUrl('http://47.103.86.6/'), {
      ok: true,
      url: 'http://47.103.86.6',
      origin: 'http://47.103.86.6',
    });
    assert.deepEqual(normalizeServerUrl('https://school.edu.cn:8443///'), {
      ok: true,
      url: 'https://school.edu.cn:8443',
      origin: 'https://school.edu.cn:8443',
    });
    assert.deepEqual(normalizeServerUrl('192.168.1.50:8080'), {
      ok: true,
      url: 'http://192.168.1.50:8080',
      origin: 'http://192.168.1.50:8080',
    });
    assert.deepEqual(normalizeServerUrl('localhost:8000'), {
      ok: true,
      url: 'http://localhost:8000',
      origin: 'http://localhost:8000',
    });
    assert.deepEqual(normalizeServerUrl('oa.school.edu:8080/'), {
      ok: true,
      url: 'http://oa.school.edu:8080',
      origin: 'http://oa.school.edu:8080',
    });
  });

  it('rejects unsafe schemes, credentials, whitespace, and malformed input', () => {
    for (const bad of [
      '',
      '   ',
      'javascript:alert(1)',
      'javascript:8080',
      'file:///C:/Windows/System32',
      'ftp://47.103.86.6',
      'custom+scheme://example.com',
      'localhost:99999',
      'http://user:pass@47.103.86.6',
      'http://47.103.86.6/foo bar',
      'data:text/html,<script>alert(1)</script>',
    ]) {
      const res = normalizeServerUrl(bad);
      assert.equal(res.ok, false, `Expected failure for: ${bad}`);
    }
  });

  it('enforces allowed navigation origins', () => {
    const allowed = new Set([APP_ORIGIN, 'http://47.103.86.6']);
    assert.equal(isAllowedNavigationUrl('http://47.103.86.6/dashboard', allowed), true);
    assert.equal(isAllowedNavigationUrl('app://local/exam/123', allowed), true);
    assert.equal(isAllowedNavigationUrl('https://evil.example.com/', allowed), false);
    assert.equal(isAllowedNavigationUrl('file:///etc/passwd', allowed), false);
  });
});

describe('ConfigStore persistence', () => {
  it('defaults cleanly, persists changes atomically, and recovers from corrupt JSON', () => {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'smart-learning-cfg-'));
    try {
      const cfgPath = path.join(tmpDir, 'config.json');
      const store = new ConfigStore(cfgPath);
      assert.equal(store.getServerUrl(), DEFAULT_SERVER_URL);
      assert.equal(store.getLoadMode(), 'auto');
      assert.deepEqual(store.getWindowBounds(), {
        width: 1440,
        height: 900,
        isMaximized: false,
      });

      const bad = store.setServerUrl('javascript:alert(1)');
      assert.equal(bad.ok, false);
      assert.equal(store.getServerUrl(), DEFAULT_SERVER_URL);

      const ok = store.setServerUrl('http://10.0.0.8:8000/');
      assert.deepEqual(ok, { ok: true, url: 'http://10.0.0.8:8000' });
      store.setLoadMode('bundled');
      store.setWindowBounds({ x: 40, y: 50, width: 1440, height: 900, isMaximized: true });

      const reloaded = new ConfigStore(cfgPath);
      assert.equal(reloaded.getServerUrl(), 'http://10.0.0.8:8000');
      assert.equal(reloaded.getLoadMode(), 'bundled');
      assert.deepEqual(reloaded.getWindowBounds(), {
        x: 40,
        y: 50,
        width: 1440,
        height: 900,
        isMaximized: true,
      });

      // Corrupt JSON fallback
      fs.writeFileSync(cfgPath, '{invalid-json', 'utf8');
      const recovered = new ConfigStore(cfgPath);
      assert.equal(recovered.getServerUrl(), DEFAULT_SERVER_URL);
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  it('clamps restored window bounds to visible display work area', () => {
    const clamped = clampBoundsToWorkArea(
      { x: 5000, y: -200, width: 2400, height: 1500, isMaximized: false },
      { x: 0, y: 0, width: 1920, height: 1040 },
    );
    assert.deepEqual(clamped, {
      x: 0,
      y: 0,
      width: 1920,
      height: 1040,
      isMaximized: false,
    });
  });
});

describe('ExamModeController anti-cheat & clean restore', () => {
  it('blocks DevTools, reload, fullscreen escape, and settings shortcuts while keeping editor shortcuts', () => {
    const blocked = [
      { type: 'keyDown', key: 'F12' },
      { type: 'keyDown', key: 'I', control: true, shift: true },
      { type: 'keyDown', key: 'J', control: true, shift: true },
      { type: 'keyDown', key: 'C', control: true, shift: true },
      { type: 'keyDown', key: 'F5' },
      { type: 'keyDown', key: 'r', control: true },
      { type: 'keyDown', key: 'R', control: true, shift: true },
      { type: 'keyDown', key: 'F11' },
      { type: 'keyDown', key: 'F4', alt: true },
      { type: 'keyDown', key: 's', control: true, shift: true },
      { type: 'keyDown', key: 'w', control: true },
    ];
    for (const input of blocked) {
      assert.equal(isBlockedExamShortcut(input), true, `Expected blocked: ${JSON.stringify(input)}`);
    }

    const allowed = [
      { type: 'keyDown', key: 'c', control: true },
      { type: 'keyDown', key: 'v', control: true },
      { type: 'keyDown', key: 'z', control: true },
      { type: 'keyDown', key: 'f', control: true },
      { type: 'keyDown', key: 's', control: true },
      { type: 'keyDown', key: '/', control: true },
      { type: 'keyDown', key: 'Tab' },
    ];
    for (const input of allowed) {
      assert.equal(isBlockedExamShortcut(input), false, `Expected allowed: ${JSON.stringify(input)}`);
    }
  });

  it('locks fullscreen, forwards blur/minimize/shortcut violations, restores state, and cleans listeners', () => {
    const win = new MockWindow();
    win.webContents.devToolsOpen = true;

    let clock = 1_700_000_000_000;
    const states = [];
    const controller = new ExamModeController(win, {
      violationThrottleMs: 400,
      now: () => clock,
      onStateChange: (active, id) => states.push({ active, id }),
    });

    assert.deepEqual(controller.enter(''), { ok: false });
    assert.equal(controller.isActive(), false);

    assert.deepEqual(controller.enter('attempt-42'), { ok: true });
    assert.equal(controller.isActive(), true);
    assert.equal(win.isFullScreen(), true);
    assert.equal(win.isAlwaysOnTop(), true);
    assert.equal(win.webContents.isDevToolsOpened(), false);
    assert.equal(win.menuBarVisible, false);

    // Trigger blur
    clock += 1000;
    win.emit('blur');
    // Trigger minimize
    clock += 1000;
    win.emit('minimize');
    // Trigger blocked F12 shortcut + auto-repeat
    let preventedCount = 0;
    clock += 1000;
    win.webContents.emit(
      'before-input-event',
      { preventDefault: () => { preventedCount += 1; } },
      { type: 'keyDown', key: 'F12', isAutoRepeat: false },
    );
    win.webContents.emit(
      'before-input-event',
      { preventDefault: () => { preventedCount += 1; } },
      { type: 'keyDown', key: 'F12', isAutoRepeat: true },
    );
    assert.equal(preventedCount, 2);

    // Verify re-enforcing fullscreen if OS exits fullscreen mid-exam
    win.fullScreen = false;
    win.emit('leave-full-screen');
    assert.equal(win.isFullScreen(), true);

    // Check emitted violations
    assert.equal(win.webContents.sent.length, 3);
    assert.deepEqual(
      win.webContents.sent.map((m) => ({ ch: m.channel, type: m.payload.type })),
      [
        { ch: IPC_CHANNELS.FOCUS_VIOLATION, type: 'blur' },
        { ch: IPC_CHANNELS.FOCUS_VIOLATION, type: 'minimize' },
        { ch: IPC_CHANNELS.FOCUS_VIOLATION, type: 'shortcut' },
      ],
    );
    for (const msg of win.webContents.sent) {
      assert.ok(!Number.isNaN(Date.parse(msg.payload.timestamp)));
    }

    // Exit restores pre-exam window state cleanly
    assert.deepEqual(controller.exit(), { ok: true });
    assert.equal(controller.isActive(), false);
    assert.equal(win.isFullScreen(), false);
    assert.equal(win.isAlwaysOnTop(), false);
    assert.deepEqual(win.getBounds(), { x: 120, y: 80, width: 1280, height: 800 });
    assert.deepEqual(states, [
      { active: true, id: 'attempt-42' },
      { active: false, id: null },
    ]);

    // After exit, blur must not emit violations
    clock += 1000;
    win.emit('blur');
    assert.equal(win.webContents.sent.length, 3);

    // Destroy must leave zero leaked listeners
    controller.destroy();
    assert.equal(win.listenerCount('blur'), 0);
    assert.equal(win.listenerCount('minimize'), 0);
    assert.equal(win.listenerCount('leave-full-screen'), 0);
    assert.equal(win.listenerCount('close'), 0);
    assert.equal(win.webContents.listenerCount('before-input-event'), 0);
    assert.equal(win.webContents.listenerCount('devtools-opened'), 0);
  });
});

describe('Sandboxed preload & generated assets verification', () => {
  it('keeps compiled preload scripts strictly sandbox-compatible (only require electron)', () => {
    for (const rel of ['dist/preload/index.js', 'dist/preload/server-dialog.js']) {
      const code = fs.readFileSync(path.join(DESKTOP_ROOT, rel), 'utf8');
      const requires = [...code.matchAll(/require\((['"])([^'"]+)\1\)/g)].map((m) => m[2]);
      assert.deepEqual(requires, ['electron'], `${rel} must only require("electron") for sandbox: true`);
    }
  });

  it('has valid generated PNG, ICO, and SVG icon assets', () => {
    const pngSig = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
    for (const name of ['icon.png', 'tray-icon.png']) {
      const buf = fs.readFileSync(path.join(DESKTOP_ROOT, 'assets', name));
      assert.deepEqual(buf.subarray(0, 8), pngSig, `${name} must be a valid PNG`);
    }

    const ico = fs.readFileSync(path.join(DESKTOP_ROOT, 'assets', 'icon.ico'));
    assert.equal(ico.readUInt16LE(0), 0);
    assert.equal(ico.readUInt16LE(2), 1);
    assert.ok(ico.readUInt16LE(4) >= 4, 'icon.ico must contain multiple icon sizes');

    const svg = fs.readFileSync(path.join(DESKTOP_ROOT, 'assets', 'icon.svg'), 'utf8');
    assert.ok(svg.includes('<svg') && svg.includes('</svg>'));
  });
});

describe('Startup reachability probe & zero-blank-screen routing', () => {
  it('treats HTTP 502 proxy responses, empty bodies, and timeouts as unreachable', async () => {
    // 1. Windows system proxy 502 Bad Gateway (exact blank-screen root cause!)
    const proxy502 = await probeRemoteServer(
      'http://47.103.86.6',
      async () => ({
        ok: false,
        status: 502,
        headers: { get: () => 'text/html' },
        text: async () => '',
      }),
      500,
    );
    assert.equal(proxy502.reachable, false);
    assert.equal(proxy502.statusCode, 502);

    // 2. Hung connection hitting hard timeout
    const t0 = Date.now();
    const hung = await probeRemoteServer(
      'http://47.103.86.6',
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(new Error('aborted')));
        }),
      80,
    );
    assert.equal(hung.reachable, false);
    assert.ok(Date.now() - t0 < 500, 'Probe must enforce hard timeout promptly');

    // 3. Healthy /api/v1/health JSON 200
    const healthy = await probeRemoteServer(
      'http://47.103.86.6',
      async (url) => {
        assert.equal(url, 'http://47.103.86.6/api/v1/health');
        return {
          ok: true,
          status: 200,
          headers: { get: () => 'application/json; charset=utf-8' },
          text: async () => '{"status":"ok"}',
        };
      },
      500,
    );
    assert.equal(healthy.reachable, true);
  });

  it('falls back immediately to bundled app://local/ when auto probe fails', async () => {
    const fallback = await resolveStartupTarget({
      loadMode: 'auto',
      serverUrl: 'http://47.103.86.6',
      hasBundledWeb: true,
      offlineHtmlUrl: 'file:///offline.html',
      probe: async () => ({ reachable: false, statusCode: 502, reason: 'http-502' }),
    });
    assert.deepEqual(fallback, { kind: 'bundled', url: `${APP_ORIGIN}/` });

    const remoteOk = await resolveStartupTarget({
      loadMode: 'auto',
      serverUrl: 'http://47.103.86.6',
      hasBundledWeb: true,
      offlineHtmlUrl: 'file:///offline.html',
      probe: async () => ({ reachable: true, statusCode: 200 }),
    });
    assert.deepEqual(remoteOk, { kind: 'remote', url: 'http://47.103.86.6' });

    const explicitRemoteDown = await resolveStartupTarget({
      loadMode: 'remote',
      serverUrl: 'http://47.103.86.6',
      hasBundledWeb: true,
      offlineHtmlUrl: 'file:///offline.html',
      probe: async () => ({ reachable: false, statusCode: 502 }),
    });
    assert.deepEqual(explicitRemoteDown, { kind: 'offline', url: 'file:///offline.html' });
  });
});
