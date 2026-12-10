import { contextBridge, ipcRenderer, type IpcRendererEvent } from 'electron';
import type {
  DesktopExamBridge,
  ExamModeResult,
  FocusViolationEvent,
  FocusViolationType,
  SetServerUrlResult,
} from '../shared/ipc';

// Keep channel strings inline (no relative runtime require) so sandbox: true works natively.
const CHANNELS = {
  GET_APP_VERSION: 'desktop-exam:get-app-version',
  GET_SERVER_URL: 'desktop-exam:get-server-url',
  SET_SERVER_URL: 'desktop-exam:set-server-url',
  ENTER_EXAM_MODE: 'desktop-exam:enter-exam-mode',
  EXIT_EXAM_MODE: 'desktop-exam:exit-exam-mode',
  FOCUS_VIOLATION: 'desktop-exam:focus-violation',
  GET_API_BASE_SYNC: 'desktop-exam:get-api-base-sync',
} as const;

const VALID_VIOLATION_TYPES: ReadonlySet<FocusViolationType> = new Set([
  'blur',
  'minimize',
  'shortcut',
]);

function isValidViolationEvent(payload: unknown): payload is FocusViolationEvent {
  if (!payload || typeof payload !== 'object') {
    return false;
  }
  const candidate = payload as Record<string, unknown>;
  return (
    typeof candidate.type === 'string' &&
    VALID_VIOLATION_TYPES.has(candidate.type as FocusViolationType) &&
    typeof candidate.timestamp === 'string'
  );
}

const desktopExamBridge: DesktopExamBridge = Object.freeze({
  isDesktopApp: true as const,

  getAppVersion(): Promise<string> {
    return ipcRenderer.invoke(CHANNELS.GET_APP_VERSION);
  },

  getServerUrl(): Promise<string> {
    return ipcRenderer.invoke(CHANNELS.GET_SERVER_URL);
  },

  setServerUrl(url: string): Promise<SetServerUrlResult> {
    return ipcRenderer.invoke(CHANNELS.SET_SERVER_URL, url);
  },

  enterExamMode(attemptId: string): Promise<ExamModeResult> {
    return ipcRenderer.invoke(CHANNELS.ENTER_EXAM_MODE, attemptId);
  },

  exitExamMode(): Promise<ExamModeResult> {
    return ipcRenderer.invoke(CHANNELS.EXIT_EXAM_MODE);
  },

  onFocusViolation(callback: (event: FocusViolationEvent) => void): () => void {
    if (typeof callback !== 'function') {
      return () => {};
    }

    let subscribed = true;
    const listener = (_ipcEvent: IpcRendererEvent, payload: unknown): void => {
      if (!subscribed) {
        return;
      }
      if (isValidViolationEvent(payload)) {
        callback(payload);
      }
    };

    ipcRenderer.on(CHANNELS.FOCUS_VIOLATION, listener);

    return () => {
      if (!subscribed) {
        return;
      }
      subscribed = false;
      ipcRenderer.removeListener(CHANNELS.FOCUS_VIOLATION, listener);
    };
  },
});

let apiBase = '';
try {
  const resolved = ipcRenderer.sendSync(CHANNELS.GET_API_BASE_SYNC);
  if (typeof resolved === 'string') {
    apiBase = resolved;
  }
} catch {
  apiBase = '';
}

contextBridge.exposeInMainWorld('desktopExam', desktopExamBridge);
contextBridge.exposeInMainWorld('__DESKTOP_API_BASE__', apiBase);
