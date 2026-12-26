import { app, ipcMain, type BrowserWindow, type IpcMainEvent, type IpcMainInvokeEvent } from 'electron';
import {
  APP_ORIGIN,
  IPC_CHANNELS,
  type ExamModeResult,
  type SetServerUrlResult,
} from '../shared/ipc';
import { isAllowedNavigationUrl } from '../shared/url';
import type { ConfigStore } from './config';
import type { ExamModeController } from './exam-mode';

export interface IpcHandlerDeps {
  mainWindow: BrowserWindow;
  configStore: ConfigStore;
  examController: ExamModeController;
  offlineHtmlUrl: string;
  getAllowedOrigins: () => ReadonlySet<string>;
  onServerUrlChanged: (newUrl: string) => void;
}

function isTrustedMainFrame(
  event: IpcMainInvokeEvent | IpcMainEvent,
  mainWindow: BrowserWindow,
  offlineHtmlUrl: string,
  getAllowedOrigins: () => ReadonlySet<string>,
): boolean {
  if (mainWindow.isDestroyed()) {
    return false;
  }
  if (event.sender !== mainWindow.webContents) {
    return false;
  }
  const frame = event.senderFrame;
  if (!frame || frame !== mainWindow.webContents.mainFrame) {
    return false;
  }

  const frameUrl = frame.url || '';
  if (frameUrl === offlineHtmlUrl) {
    return true;
  }
  return isAllowedNavigationUrl(frameUrl, getAllowedOrigins());
}

export function registerIpcHandlers(deps: IpcHandlerDeps): () => void {
  const {
    mainWindow,
    configStore,
    examController,
    offlineHtmlUrl,
    getAllowedOrigins,
    onServerUrlChanged,
  } = deps;

  ipcMain.handle(IPC_CHANNELS.GET_APP_VERSION, (event): string => {
    if (!isTrustedMainFrame(event, mainWindow, offlineHtmlUrl, getAllowedOrigins)) {
      throw new Error('Unauthorized IPC sender');
    }
    return app.getVersion();
  });

  ipcMain.handle(IPC_CHANNELS.GET_SERVER_URL, (event): string => {
    if (!isTrustedMainFrame(event, mainWindow, offlineHtmlUrl, getAllowedOrigins)) {
      throw new Error('Unauthorized IPC sender');
    }
    return configStore.getServerUrl();
  });

  ipcMain.handle(
    IPC_CHANNELS.SET_SERVER_URL,
    (event, rawUrl: unknown): SetServerUrlResult => {
      if (!isTrustedMainFrame(event, mainWindow, offlineHtmlUrl, getAllowedOrigins)) {
        throw new Error('Unauthorized IPC sender');
      }
      if (examController.isActive()) {
        return { ok: false, url: configStore.getServerUrl() };
      }
      if (typeof rawUrl !== 'string') {
        return { ok: false, url: configStore.getServerUrl() };
      }

      const prevUrl = configStore.getServerUrl();
      const isOnOfflinePage = event.senderFrame?.url === offlineHtmlUrl;
      const result = configStore.setServerUrl(rawUrl);
      if (result.ok && (result.url !== prevUrl || isOnOfflinePage)) {
        // Defer reload briefly so IPC promise resolves cleanly to the caller first
        setTimeout(() => {
          if (!mainWindow.isDestroyed()) {
            onServerUrlChanged(result.url);
          }
        }, 80);
      }
      return { ok: result.ok, url: result.url };
    },
  );

  ipcMain.handle(
    IPC_CHANNELS.ENTER_EXAM_MODE,
    (event, attemptId: unknown): ExamModeResult => {
      if (!isTrustedMainFrame(event, mainWindow, offlineHtmlUrl, getAllowedOrigins)) {
        throw new Error('Unauthorized IPC sender');
      }
      if (typeof attemptId !== 'string') {
        return { ok: false };
      }
      return examController.enter(attemptId);
    },
  );

  ipcMain.handle(IPC_CHANNELS.EXIT_EXAM_MODE, (event): ExamModeResult => {
    if (!isTrustedMainFrame(event, mainWindow, offlineHtmlUrl, getAllowedOrigins)) {
      throw new Error('Unauthorized IPC sender');
    }
    return examController.exit();
  });

  const handleApiBaseSync = (event: IpcMainEvent): void => {
    if (!isTrustedMainFrame(event, mainWindow, offlineHtmlUrl, getAllowedOrigins)) {
      event.returnValue = '';
      return;
    }
    const frameUrl = event.senderFrame?.url ?? '';
    event.returnValue = frameUrl.startsWith(APP_ORIGIN)
      ? configStore.getServerUrl()
      : '';
  };

  ipcMain.on(IPC_CHANNELS.GET_API_BASE_SYNC, handleApiBaseSync);

  return () => {
    ipcMain.removeHandler(IPC_CHANNELS.GET_APP_VERSION);
    ipcMain.removeHandler(IPC_CHANNELS.GET_SERVER_URL);
    ipcMain.removeHandler(IPC_CHANNELS.SET_SERVER_URL);
    ipcMain.removeHandler(IPC_CHANNELS.ENTER_EXAM_MODE);
    ipcMain.removeHandler(IPC_CHANNELS.EXIT_EXAM_MODE);
    ipcMain.removeListener(IPC_CHANNELS.GET_API_BASE_SYNC, handleApiBaseSync);
  };
}
