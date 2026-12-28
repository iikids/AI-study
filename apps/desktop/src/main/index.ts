import path from 'node:path';
import { pathToFileURL } from 'node:url';
import {
  app,
  BrowserWindow,
  Menu,
  net,
  screen,
  shell,
} from 'electron';
import { APP_ORIGIN, type LoadMode } from '../shared/ipc';
import { isAllowedNavigationUrl, tryGetOrigin } from '../shared/url';
import {
  clampBoundsToWorkArea,
  ConfigStore,
  MIN_WINDOW_HEIGHT,
  MIN_WINDOW_WIDTH,
} from './config';
import { ExamModeController } from './exam-mode';
import { registerIpcHandlers } from './ipc-handlers';
import {
  registerAppSchemePrivileges,
  registerBundledProtocol,
  resolveBundledWebDistDir,
  setupBundledCorsSupport,
} from './protocol';
import { ServerSettingsDialog } from './server-dialog';
import { probeRemoteServer, resolveStartupTarget } from './startup';
import { DesktopTray } from './tray';

// Must run before app.whenReady()
registerAppSchemePrivileges();
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');

const IS_SMOKE_TEST = process.env.DESKTOP_SMOKE_TEST === '1';

// Enforce single instance for lean memory footprint (skipped during isolated smoke tests)
if (!IS_SMOKE_TEST) {
  const gotLock = app.requestSingleInstanceLock();
  if (!gotLock) {
    app.quit();
  }
}

let mainWindow: BrowserWindow | null = null;
let tray: DesktopTray | null = null;
let examController: ExamModeController | null = null;
let serverDialog: ServerSettingsDialog | null = null;
let disposeIpc: (() => void) | null = null;
let boundsSaveTimer: NodeJS.Timeout | null = null;
let readyShowFallbackTimer: NodeJS.Timeout | null = null;
let isQuitting = false;

function resolveAssetPath(filename: string): string {
  // Packaged inside app.asar/assets or unpackaged apps/desktop/assets
  return path.resolve(__dirname, '../../assets', filename);
}

function getCliLoadModeOverride(): LoadMode | null {
  if (process.argv.includes('--bundled') || process.env.DESKTOP_LOAD_MODE === 'bundled') {
    return 'bundled';
  }
  if (process.argv.includes('--remote') || process.env.DESKTOP_LOAD_MODE === 'remote') {
    return 'remote';
  }
  if (process.env.DESKTOP_LOAD_MODE === 'auto') {
    return 'auto';
  }
  return null;
}

function getAllowedOrigins(configStore: ConfigStore, devUrl?: string): ReadonlySet<string> {
  const origins = new Set<string>([APP_ORIGIN]);
  const serverOrigin = tryGetOrigin(configStore.getServerUrl());
  if (serverOrigin) {
    origins.add(serverOrigin);
  }
  if (devUrl) {
    const devOrigin = tryGetOrigin(devUrl);
    if (devOrigin) {
      origins.add(devOrigin);
    }
  }
  return origins;
}

function focusMainWindow(): void {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  if (mainWindow.isMinimized()) {
    mainWindow.restore();
  }
  if (!mainWindow.isVisible()) {
    mainWindow.show();
  }
  mainWindow.focus();
}

function createMainWindow(): void {
  const configPath = path.join(app.getPath('userData'), 'config.json');
  const configStore = new ConfigStore(configPath);
  const devServerUrl = process.env.VITE_DEV_SERVER_URL?.trim() || undefined;
  const webDistDir = resolveBundledWebDistDir();
  const offlineHtmlPath = resolveAssetPath('offline.html');
  const offlineHtmlUrl = pathToFileURL(offlineHtmlPath).href;

  if (webDistDir) {
    registerBundledProtocol(webDistDir, () => configStore.getServerUrl());
    setupBundledCorsSupport(() => configStore.getServerUrl());
  }

  const savedBounds = configStore.getWindowBounds();
  const targetDisplay =
    typeof savedBounds.x === 'number' && typeof savedBounds.y === 'number'
      ? screen.getDisplayNearestPoint({ x: savedBounds.x, y: savedBounds.y })
      : screen.getPrimaryDisplay();
  const initialBounds = clampBoundsToWorkArea(savedBounds, targetDisplay.workArea);

  const win = new BrowserWindow({
    x: initialBounds.x,
    y: initialBounds.y,
    width: initialBounds.width,
    height: initialBounds.height,
    minWidth: Math.min(MIN_WINDOW_WIDTH, targetDisplay.workArea.width),
    minHeight: Math.min(MIN_WINDOW_HEIGHT, targetDisplay.workArea.height),
    show: false,
    backgroundColor: '#f8fafc',
    autoHideMenuBar: true,
    title: '智竞学堂',
    icon: resolveAssetPath('icon.png'),
    webPreferences: {
      preload: path.join(__dirname, '../preload/index.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      allowRunningInsecureContent: false,
      spellcheck: false,
      devTools: !app.isPackaged || process.env.DESKTOP_ALLOW_DEVTOOLS === '1',
    },
  });

  mainWindow = win;
  win.setMenuBarVisibility(false);

  let hasShownWindow = false;
  let fallbackAttempted = false;
  let loadGeneration = 0;

  const showWindowOnce = (): void => {
    if (hasShownWindow || win.isDestroyed()) {
      return;
    }
    hasShownWindow = true;
    if (readyShowFallbackTimer) {
      clearTimeout(readyShowFallbackTimer);
      readyShowFallbackTimer = null;
    }
    if (initialBounds.isMaximized) {
      win.maximize();
    }
    if (!IS_SMOKE_TEST) {
      win.show();
    }
  };

  const loadFallbackSurface = (): void => {
    if (win.isDestroyed()) {
      return;
    }
    const effectiveMode = getCliLoadModeOverride() ?? configStore.getLoadMode();
    if (!devServerUrl && !fallbackAttempted && effectiveMode !== 'remote' && webDistDir) {
      fallbackAttempted = true;
      void win.loadURL(`${APP_ORIGIN}/`).catch(() => {});
      return;
    }
    if (win.webContents.getURL() !== offlineHtmlUrl) {
      void win.loadFile(offlineHtmlPath).catch(() => {});
    }
  };

  win.once('ready-to-show', showWindowOnce);
  readyShowFallbackTimer = setTimeout(() => {
    if (win.isDestroyed() || hasShownWindow) {
      return;
    }
    const currentUrl = win.webContents.getURL();
    if (!currentUrl || currentUrl === 'about:blank') {
      loadFallbackSurface();
    }
    showWindowOnce();
  }, 5000);

  const loadTargetApp = async (resetFallback = true): Promise<void> => {
    if (win.isDestroyed()) {
      return;
    }
    const generation = ++loadGeneration;
    if (resetFallback) {
      fallbackAttempted = false;
    }

    const effectiveMode = getCliLoadModeOverride() ?? configStore.getLoadMode();
    const target = await resolveStartupTarget({
      devServerUrl,
      loadMode: effectiveMode,
      serverUrl: configStore.getServerUrl(),
      hasBundledWeb: Boolean(webDistDir),
      offlineHtmlUrl,
      probe: (url) => probeRemoteServer(url, (input, init) => net.fetch(input, init), 1000),
    });

    if (generation !== loadGeneration || win.isDestroyed()) {
      return;
    }

    if (target.kind === 'offline') {
      void win.loadFile(offlineHtmlPath).catch(() => {});
      return;
    }
    if (target.kind === 'bundled') {
      fallbackAttempted = true;
    }
    void win.loadURL(target.url).catch(() => {});
  };

  // Exam Focus & Anti-Cheat controller
  examController = new ExamModeController(win, {
    onStateChange: (active) => {
      tray?.setExamModeActive(active);
      if (active) {
        serverDialog?.close();
      }
    },
  });

  // Minimal modal for LAN / institution server URL configuration
  serverDialog = new ServerSettingsDialog({
    parent: win,
    configStore,
    hasBundledWeb: Boolean(webDistDir),
    resolveAssetPath,
    onConfigSaved: () => {
      loadTargetApp(true);
    },
  });

  // Register strict IPC handlers
  disposeIpc = registerIpcHandlers({
    mainWindow: win,
    configStore,
    examController,
    offlineHtmlUrl,
    getAllowedOrigins: () => getAllowedOrigins(configStore, devServerUrl),
    onServerUrlChanged: () => {
      loadTargetApp(true);
    },
  });

  // Clean minimal Windows tray
  if (!IS_SMOKE_TEST) {
    tray = new DesktopTray(resolveAssetPath('tray-icon.png'), {
      onShowWindow: () => focusMainWindow(),
      onOpenServerSettings: () => {
        if (!examController?.isActive()) {
          focusMainWindow();
          serverDialog?.open();
        }
      },
      onQuit: () => {
        isQuitting = true;
        app.quit();
      },
    });
  }

  // Window-scoped Ctrl+Shift+S outside exam mode opens server settings
  win.webContents.on('before-input-event', (event, input) => {
    if (input.type !== 'keyDown' || input.isAutoRepeat) {
      return;
    }
    const isServerShortcut =
      (input.control || input.meta) &&
      input.shift &&
      !input.alt &&
      input.key.toLowerCase() === 's';
    if (isServerShortcut && !examController?.isActive()) {
      event.preventDefault();
      serverDialog?.open();
    }
  });

  // Guard against untrusted navigation or popup windows
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (examController?.isActive()) {
      return { action: 'deny' };
    }
    if (/^https?:\/\//i.test(url)) {
      void shell.openExternal(url);
    }
    return { action: 'deny' };
  });

  win.webContents.on('will-navigate', (event, url) => {
    if (url === offlineHtmlUrl) {
      return;
    }
    const allowed = getAllowedOrigins(configStore, devServerUrl);
    if (!isAllowedNavigationUrl(url, allowed)) {
      event.preventDefault();
    }
  });

  // Guard against HTTP 4xx/5xx error documents (e.g. Windows proxy returning empty 502 Bad Gateway)
  win.webContents.on('did-navigate', (_event, url, httpResponseCode) => {
    if (win.isDestroyed() || devServerUrl) {
      return;
    }
    if (
      httpResponseCode >= 400 &&
      !url.startsWith(APP_ORIGIN) &&
      url !== offlineHtmlUrl
    ) {
      loadFallbackSurface();
    }
  });

  // Fast offline fallback: remote load failure -> bundled web-dist -> clean offline page
  win.webContents.on(
    'did-fail-load',
    (_event, errorCode, _errorDescription, validatedURL, isMainFrame) => {
      if (!isMainFrame || errorCode === -3 || win.isDestroyed()) {
        // -3 is ERR_ABORTED (normal cancelled navigation)
        return;
      }

      if (validatedURL.startsWith(APP_ORIGIN) || validatedURL === offlineHtmlUrl) {
        return;
      }
      loadFallbackSurface();
    },
  );

  // Debounced window bounds persistence (skip during fullscreen/minimized/exam mode)
  const scheduleBoundsSave = (): void => {
    if (
      isQuitting ||
      win.isDestroyed() ||
      win.isFullScreen() ||
      win.isMinimized() ||
      examController?.isActive()
    ) {
      return;
    }
    if (boundsSaveTimer) {
      clearTimeout(boundsSaveTimer);
    }
    boundsSaveTimer = setTimeout(() => {
      boundsSaveTimer = null;
      if (
        win.isDestroyed() ||
        win.isFullScreen() ||
        win.isMinimized() ||
        examController?.isActive()
      ) {
        return;
      }
      const isMaximized = win.isMaximized();
      const bounds = isMaximized ? win.getNormalBounds() : win.getBounds();
      configStore.setWindowBounds({
        x: bounds.x,
        y: bounds.y,
        width: bounds.width,
        height: bounds.height,
        isMaximized,
      });
    }, 400);
  };

  win.on('resize', scheduleBoundsSave);
  win.on('move', scheduleBoundsSave);
  win.on('maximize', scheduleBoundsSave);
  win.on('unmaximize', scheduleBoundsSave);

  win.on('closed', () => {
    if (boundsSaveTimer) {
      clearTimeout(boundsSaveTimer);
      boundsSaveTimer = null;
    }
    if (readyShowFallbackTimer) {
      clearTimeout(readyShowFallbackTimer);
      readyShowFallbackTimer = null;
    }
    serverDialog?.destroy();
    serverDialog = null;
    examController?.destroy();
    examController = null;
    disposeIpc?.();
    disposeIpc = null;
    mainWindow = null;
  });

  loadTargetApp(true);
}

app.on('second-instance', () => {
  focusMainWindow();
});

app.on('before-quit', () => {
  isQuitting = true;
  examController?.exit();
  serverDialog?.destroy();
  tray?.destroy();
  tray = null;
});

app.on('window-all-closed', () => {
  tray?.destroy();
  tray = null;
  app.quit();
});

void app.whenReady().then(() => {
  // Remove default Electron menu bar for clean native UX
  Menu.setApplicationMenu(null);
  createMainWindow();
});
