import fs from 'node:fs';
import path from 'node:path';
import {
  DEFAULT_SERVER_URL,
  type DesktopConfig,
  type LoadMode,
  type WindowBounds,
} from '../shared/ipc';
import { normalizeServerUrl } from '../shared/url';

export interface WorkAreaRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export const MIN_WINDOW_WIDTH = 1180;
export const MIN_WINDOW_HEIGHT = 740;
export const DEFAULT_WINDOW_WIDTH = 1440;
export const DEFAULT_WINDOW_HEIGHT = 900;

const VALID_LOAD_MODES: ReadonlySet<LoadMode> = new Set(['auto', 'remote', 'bundled']);

export function createDefaultConfig(): DesktopConfig {
  return {
    serverUrl: DEFAULT_SERVER_URL,
    loadMode: 'auto',
    windowBounds: {
      width: DEFAULT_WINDOW_WIDTH,
      height: DEFAULT_WINDOW_HEIGHT,
      isMaximized: false,
    },
  };
}

function sanitizeBounds(raw: unknown): WindowBounds {
  const defaults = createDefaultConfig().windowBounds;
  if (!raw || typeof raw !== 'object') {
    return defaults;
  }
  const obj = raw as Record<string, unknown>;
  const width =
    typeof obj.width === 'number' && Number.isFinite(obj.width)
      ? Math.max(MIN_WINDOW_WIDTH, Math.round(obj.width))
      : defaults.width;
  const height =
    typeof obj.height === 'number' && Number.isFinite(obj.height)
      ? Math.max(MIN_WINDOW_HEIGHT, Math.round(obj.height))
      : defaults.height;

  const result: WindowBounds = {
    width,
    height,
    isMaximized: typeof obj.isMaximized === 'boolean' ? obj.isMaximized : false,
  };

  if (typeof obj.x === 'number' && Number.isFinite(obj.x)) {
    result.x = Math.round(obj.x);
  }
  if (typeof obj.y === 'number' && Number.isFinite(obj.y)) {
    result.y = Math.round(obj.y);
  }

  return result;
}

export function clampBoundsToWorkArea(
  bounds: WindowBounds,
  workArea: WorkAreaRect,
): WindowBounds {
  const width = Math.min(Math.max(bounds.width, MIN_WINDOW_WIDTH), workArea.width);
  const height = Math.min(Math.max(bounds.height, MIN_WINDOW_HEIGHT), workArea.height);

  const clamped: WindowBounds = {
    width,
    height,
    isMaximized: Boolean(bounds.isMaximized),
  };

  if (typeof bounds.x === 'number' && typeof bounds.y === 'number') {
    const maxX = workArea.x + Math.max(0, workArea.width - width);
    const maxY = workArea.y + Math.max(0, workArea.height - height);
    clamped.x = Math.min(Math.max(bounds.x, workArea.x), maxX);
    clamped.y = Math.min(Math.max(bounds.y, workArea.y), maxY);
  }

  return clamped;
}

export class ConfigStore {
  private readonly filePath: string;
  private config: DesktopConfig;

  constructor(filePath: string) {
    this.filePath = filePath;
    this.config = this.readFromDisk();
  }

  private readFromDisk(): DesktopConfig {
    const defaults = createDefaultConfig();
    try {
      if (!fs.existsSync(this.filePath)) {
        return defaults;
      }
      const rawText = fs.readFileSync(this.filePath, 'utf8');
      const parsed = JSON.parse(rawText) as Record<string, unknown>;
      if (!parsed || typeof parsed !== 'object') {
        return defaults;
      }

      const urlCheck =
        typeof parsed.serverUrl === 'string'
          ? normalizeServerUrl(parsed.serverUrl)
          : { ok: false as const, error: 'missing' };

      const loadMode: LoadMode =
        typeof parsed.loadMode === 'string' &&
        VALID_LOAD_MODES.has(parsed.loadMode as LoadMode)
          ? (parsed.loadMode as LoadMode)
          : defaults.loadMode;

      return {
        serverUrl: urlCheck.ok ? urlCheck.url : defaults.serverUrl,
        loadMode,
        windowBounds: sanitizeBounds(parsed.windowBounds),
      };
    } catch {
      return defaults;
    }
  }

  private writeToDisk(): void {
    const dir = path.dirname(this.filePath);
    fs.mkdirSync(dir, { recursive: true });
    const serialized = `${JSON.stringify(this.config, null, 2)}\n`;
    const tempPath = `${this.filePath}.${process.pid}.tmp`;

    try {
      fs.writeFileSync(tempPath, serialized, 'utf8');
      fs.renameSync(tempPath, this.filePath);
    } catch {
      try {
        fs.unlinkSync(tempPath);
      } catch {
        // ignore cleanup error
      }
      fs.writeFileSync(this.filePath, serialized, 'utf8');
    }
  }

  getFilePath(): string {
    return this.filePath;
  }

  getConfig(): DesktopConfig {
    return {
      serverUrl: this.config.serverUrl,
      loadMode: this.config.loadMode,
      windowBounds: { ...this.config.windowBounds },
    };
  }

  getServerUrl(): string {
    return this.config.serverUrl;
  }

  setServerUrl(input: string): { ok: boolean; url: string; error?: string } {
    const normalized = normalizeServerUrl(input);
    if (!normalized.ok) {
      return { ok: false, url: this.config.serverUrl, error: normalized.error };
    }
    this.config.serverUrl = normalized.url;
    this.writeToDisk();
    return { ok: true, url: this.config.serverUrl };
  }

  getLoadMode(): LoadMode {
    return this.config.loadMode;
  }

  setLoadMode(mode: LoadMode): LoadMode {
    if (VALID_LOAD_MODES.has(mode)) {
      this.config.loadMode = mode;
      this.writeToDisk();
    }
    return this.config.loadMode;
  }

  getWindowBounds(): WindowBounds {
    return { ...this.config.windowBounds };
  }

  setWindowBounds(bounds: WindowBounds): void {
    this.config.windowBounds = sanitizeBounds(bounds);
    this.writeToDisk();
  }
}
