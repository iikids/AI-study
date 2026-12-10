export const DEFAULT_SERVER_URL = 'http://47.103.86.6';
export const APP_PROTOCOL = 'app';
export const APP_HOST = 'local';
export const APP_ORIGIN = `${APP_PROTOCOL}://${APP_HOST}`;

export type FocusViolationType = 'blur' | 'minimize' | 'shortcut';

export interface FocusViolationEvent {
  type: FocusViolationType;
  timestamp: string;
}

export interface SetServerUrlResult {
  ok: boolean;
  url: string;
}

export interface ExamModeResult {
  ok: boolean;
}

export type LoadMode = 'auto' | 'remote' | 'bundled';

export interface WindowBounds {
  x?: number;
  y?: number;
  width: number;
  height: number;
  isMaximized?: boolean;
}

export interface DesktopConfig {
  serverUrl: string;
  loadMode: LoadMode;
  windowBounds: WindowBounds;
}

export interface DesktopExamBridge {
  readonly isDesktopApp: true;
  getAppVersion(): Promise<string>;
  getServerUrl(): Promise<string>;
  setServerUrl(url: string): Promise<SetServerUrlResult>;
  enterExamMode(attemptId: string): Promise<ExamModeResult>;
  exitExamMode(): Promise<ExamModeResult>;
  onFocusViolation(callback: (event: FocusViolationEvent) => void): () => void;
}

export const IPC_CHANNELS = {
  GET_APP_VERSION: 'desktop-exam:get-app-version',
  GET_SERVER_URL: 'desktop-exam:get-server-url',
  SET_SERVER_URL: 'desktop-exam:set-server-url',
  ENTER_EXAM_MODE: 'desktop-exam:enter-exam-mode',
  EXIT_EXAM_MODE: 'desktop-exam:exit-exam-mode',
  FOCUS_VIOLATION: 'desktop-exam:focus-violation',
  GET_API_BASE_SYNC: 'desktop-exam:get-api-base-sync',
  SERVER_DIALOG_GET: 'desktop-dialog:get-config',
  SERVER_DIALOG_SAVE: 'desktop-dialog:save-config',
  SERVER_DIALOG_CLOSE: 'desktop-dialog:close',
} as const;

export type IpcChannel = (typeof IPC_CHANNELS)[keyof typeof IPC_CHANNELS];
