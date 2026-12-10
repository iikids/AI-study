export type FocusViolationType = 'blur' | 'minimize' | 'shortcut';

export interface FocusViolationEvent {
  type: FocusViolationType;
  timestamp: string;
}

export interface DesktopExamBridge {
  readonly isDesktopApp: true;
  getAppVersion(): Promise<string>;
  getServerUrl(): Promise<string>;
  setServerUrl(url: string): Promise<{ ok: boolean; url: string }>;
  enterExamMode(attemptId: string): Promise<{ ok: boolean }>;
  exitExamMode(): Promise<{ ok: boolean }>;
  onFocusViolation(callback: (event: FocusViolationEvent) => void): () => void;
}

declare global {
  interface Window {
    desktopExam?: DesktopExamBridge;
    __DESKTOP_API_BASE__?: string;
  }
}
