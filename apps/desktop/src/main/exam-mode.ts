import {
  IPC_CHANNELS,
  type ExamModeResult,
  type FocusViolationEvent,
  type FocusViolationType,
} from '../shared/ipc';

export interface KeyInputLike {
  type: string;
  key: string;
  code?: string;
  control?: boolean;
  meta?: boolean;
  alt?: boolean;
  shift?: boolean;
  isAutoRepeat?: boolean;
}

export interface BoundsLike {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface ExamWebContentsLike {
  on(event: 'before-input-event', listener: (event: { preventDefault(): void }, input: KeyInputLike) => void): unknown;
  on(event: 'devtools-opened', listener: () => void): unknown;
  removeListener(event: string, listener: (...args: any[]) => void): unknown;
  send(channel: string, payload: unknown): void;
  closeDevTools(): void;
  isDevToolsOpened(): boolean;
  isDestroyed(): boolean;
}

export interface ExamWindowLike {
  readonly webContents: ExamWebContentsLike;
  on(event: 'blur' | 'minimize' | 'leave-full-screen' | 'close', listener: () => void): unknown;
  removeListener(event: string, listener: (...args: any[]) => void): unknown;
  isDestroyed(): boolean;
  isFullScreen(): boolean;
  setFullScreen(flag: boolean): void;
  isMaximized(): boolean;
  maximize(): void;
  unmaximize(): void;
  isMinimized(): boolean;
  restore(): void;
  isAlwaysOnTop(): boolean;
  setAlwaysOnTop(flag: boolean, level?: string): void;
  setMenuBarVisibility(visible: boolean): void;
  getBounds(): BoundsLike;
  setBounds(bounds: BoundsLike): void;
  focus(): void;
}

interface SavedWindowState {
  wasFullScreen: boolean;
  wasMaximized: boolean;
  wasAlwaysOnTop: boolean;
  bounds: BoundsLike;
}

export interface ExamModeOptions {
  violationThrottleMs?: number;
  onStateChange?: (active: boolean, attemptId: string | null) => void;
  now?: () => number;
}

/**
 * Pure shortcut classifier for active exam focus mode.
 * Blocks DevTools, reload, fullscreen escape, window close/new-window, and server settings,
 * while preserving normal text/code editing shortcuts inside Monaco and Prompt editors.
 */
export function isBlockedExamShortcut(input: KeyInputLike): boolean {
  const key = (input.key || '').toLowerCase();
  const ctrlOrMeta = Boolean(input.control || input.meta);
  const shift = Boolean(input.shift);
  const alt = Boolean(input.alt);

  // Function keys: F5 (reload), F11 (toggle fullscreen), F12 (DevTools)
  if (key === 'f5' || key === 'f11' || key === 'f12') {
    return true;
  }

  // Alt+F4 (close) or browser history navigation (Alt+Left / Alt+Right)
  if (alt && (key === 'f4' || key === 'arrowleft' || key === 'arrowright')) {
    return true;
  }

  // DevTools shortcuts: Ctrl+Shift+I/J/C or Cmd+Alt+I/J/C
  if ((ctrlOrMeta && shift) || (input.meta && alt)) {
    if (key === 'i' || key === 'j' || key === 'c') {
      return true;
    }
  }

  // Reload: Ctrl+R / Ctrl+Shift+R / Cmd+R
  if (ctrlOrMeta && key === 'r') {
    return true;
  }

  // Server URL config shortcut: Ctrl+Shift+S
  if (ctrlOrMeta && shift && key === 's') {
    return true;
  }

  // Close/new window/tab/view-source/print shortcuts
  if (ctrlOrMeta && !alt && (key === 'w' || key === 'n' || key === 't' || key === 'u' || key === 'p')) {
    return true;
  }

  return false;
}

export class ExamModeController {
  private readonly win: ExamWindowLike;
  private readonly violationThrottleMs: number;
  private readonly onStateChange?: (active: boolean, attemptId: string | null) => void;
  private readonly now: () => number;

  private active = false;
  private attemptId: string | null = null;
  private savedState: SavedWindowState | null = null;
  private suppressTransitionEvents = false;
  private destroyed = false;
  private lastViolationAt: Partial<Record<FocusViolationType, number>> = {};

  private readonly handleBlur: () => void;
  private readonly handleMinimize: () => void;
  private readonly handleLeaveFullScreen: () => void;
  private readonly handleClose: () => void;
  private readonly handleBeforeInput: (event: { preventDefault(): void }, input: KeyInputLike) => void;
  private readonly handleDevToolsOpened: () => void;

  constructor(win: ExamWindowLike, options: ExamModeOptions = {}) {
    this.win = win;
    this.violationThrottleMs = options.violationThrottleMs ?? 400;
    this.onStateChange = options.onStateChange;
    this.now = options.now ?? (() => Date.now());

    this.handleBlur = () => {
      if (!this.active || this.suppressTransitionEvents || this.win.isDestroyed()) {
        return;
      }
      this.emitViolation('blur');
    };

    this.handleMinimize = () => {
      if (!this.active || this.suppressTransitionEvents || this.win.isDestroyed()) {
        return;
      }
      this.emitViolation('minimize');
    };

    this.handleLeaveFullScreen = () => {
      if (!this.active || this.suppressTransitionEvents || this.win.isDestroyed()) {
        return;
      }
      // Re-enforce fullscreen if the OS or user tried to leave fullscreen during active exam
      this.suppressTransitionEvents = true;
      try {
        this.win.setFullScreen(true);
        this.win.focus();
      } finally {
        this.suppressTransitionEvents = false;
      }
    };

    this.handleClose = () => {
      if (this.active) {
        this.exit();
      }
    };

    this.handleBeforeInput = (event, input) => {
      if (!this.active || this.win.isDestroyed()) {
        return;
      }
      if (input.type !== 'keyDown') {
        return;
      }
      if (isBlockedExamShortcut(input)) {
        event.preventDefault();
        if (!input.isAutoRepeat) {
          this.emitViolation('shortcut');
        }
      }
    };

    this.handleDevToolsOpened = () => {
      if (!this.active || this.win.isDestroyed()) {
        return;
      }
      this.win.webContents.closeDevTools();
      this.emitViolation('shortcut');
    };

    this.win.on('blur', this.handleBlur);
    this.win.on('minimize', this.handleMinimize);
    this.win.on('leave-full-screen', this.handleLeaveFullScreen);
    this.win.on('close', this.handleClose);
    this.win.webContents.on('before-input-event', this.handleBeforeInput);
    this.win.webContents.on('devtools-opened', this.handleDevToolsOpened);
  }

  isActive(): boolean {
    return this.active;
  }

  getAttemptId(): string | null {
    return this.attemptId;
  }

  enter(attemptId: string): ExamModeResult {
    if (this.destroyed || this.win.isDestroyed()) {
      return { ok: false };
    }
    const cleanId = typeof attemptId === 'string' ? attemptId.trim() : '';
    if (!cleanId) {
      return { ok: false };
    }

    if (!this.active) {
      this.savedState = {
        wasFullScreen: this.win.isFullScreen(),
        wasMaximized: this.win.isMaximized(),
        wasAlwaysOnTop: this.win.isAlwaysOnTop(),
        bounds: this.win.getBounds(),
      };
    }

    this.active = true;
    this.attemptId = cleanId;
    this.lastViolationAt = {};

    this.suppressTransitionEvents = true;
    try {
      if (this.win.webContents.isDevToolsOpened()) {
        this.win.webContents.closeDevTools();
      }
      if (this.win.isMinimized()) {
        this.win.restore();
      }
      this.win.setMenuBarVisibility(false);
      this.win.setAlwaysOnTop(true, 'screen-saver');
      this.win.setFullScreen(true);
      this.win.focus();
    } finally {
      this.suppressTransitionEvents = false;
    }

    this.onStateChange?.(true, cleanId);
    return { ok: true };
  }

  exit(): ExamModeResult {
    if (!this.active) {
      return { ok: true };
    }

    const saved = this.savedState;
    this.active = false;
    this.attemptId = null;
    this.savedState = null;
    this.lastViolationAt = {};

    if (!this.win.isDestroyed()) {
      this.suppressTransitionEvents = true;
      try {
        this.win.setAlwaysOnTop(saved ? saved.wasAlwaysOnTop : false);
        this.win.setFullScreen(saved ? saved.wasFullScreen : false);
        if (saved && !saved.wasFullScreen) {
          if (saved.wasMaximized) {
            this.win.maximize();
          } else {
            if (this.win.isMaximized()) {
              this.win.unmaximize();
            }
            this.win.setBounds(saved.bounds);
          }
        }
      } finally {
        this.suppressTransitionEvents = false;
      }
    }

    this.onStateChange?.(false, null);
    return { ok: true };
  }

  destroy(): void {
    if (this.destroyed) {
      return;
    }
    if (this.active) {
      this.exit();
    }
    this.destroyed = true;

    if (!this.win.isDestroyed()) {
      this.win.removeListener('blur', this.handleBlur);
      this.win.removeListener('minimize', this.handleMinimize);
      this.win.removeListener('leave-full-screen', this.handleLeaveFullScreen);
      this.win.removeListener('close', this.handleClose);
      if (!this.win.webContents.isDestroyed()) {
        this.win.webContents.removeListener('before-input-event', this.handleBeforeInput);
        this.win.webContents.removeListener('devtools-opened', this.handleDevToolsOpened);
      }
    }
  }

  private emitViolation(type: FocusViolationType): void {
    const currentTime = this.now();
    const prevTime = this.lastViolationAt[type];
    if (
      this.violationThrottleMs > 0 &&
      prevTime !== undefined &&
      currentTime - prevTime < this.violationThrottleMs
    ) {
      return;
    }
    this.lastViolationAt[type] = currentTime;

    if (this.win.isDestroyed() || this.win.webContents.isDestroyed()) {
      return;
    }

    const eventPayload: FocusViolationEvent = {
      type,
      timestamp: new Date(currentTime).toISOString(),
    };
    this.win.webContents.send(IPC_CHANNELS.FOCUS_VIOLATION, eventPayload);
  }
}
