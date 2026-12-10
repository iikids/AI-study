import path from 'node:path';
import { BrowserWindow, ipcMain, type IpcMainInvokeEvent } from 'electron';
import { IPC_CHANNELS, type LoadMode } from '../shared/ipc';
import type { ConfigStore } from './config';

export interface ServerDialogDeps {
  parent: BrowserWindow;
  configStore: ConfigStore;
  hasBundledWeb: boolean;
  resolveAssetPath: (filename: string) => string;
  onConfigSaved: (serverUrl: string, loadMode: LoadMode) => void;
}

export class ServerSettingsDialog {
  private dialogWindow: BrowserWindow | null = null;
  private readonly deps: ServerDialogDeps;
  private handlersRegistered = false;

  constructor(deps: ServerDialogDeps) {
    this.deps = deps;
  }

  open(): void {
    if (this.deps.parent.isDestroyed()) {
      return;
    }

    if (this.dialogWindow && !this.dialogWindow.isDestroyed()) {
      this.dialogWindow.focus();
      return;
    }

    this.ensureHandlers();

    const win = new BrowserWindow({
      parent: this.deps.parent,
      modal: true,
      width: 440,
      height: this.deps.hasBundledWeb ? 268 : 216,
      resizable: false,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      show: false,
      autoHideMenuBar: true,
      backgroundColor: '#ffffff',
      title: '服务器设置',
      icon: this.deps.resolveAssetPath('icon.png'),
      webPreferences: {
        preload: path.join(__dirname, '../preload/server-dialog.js'),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
        webSecurity: true,
        allowRunningInsecureContent: false,
        devTools: false,
        spellcheck: false,
      },
    });

    win.setMenuBarVisibility(false);
    win.once('ready-to-show', () => {
      if (!win.isDestroyed()) {
        win.show();
      }
    });
    win.on('closed', () => {
      this.dialogWindow = null;
      this.removeHandlers();
    });

    this.dialogWindow = win;
    void win.loadFile(this.deps.resolveAssetPath('server-dialog.html'));
  }

  close(): void {
    if (this.dialogWindow && !this.dialogWindow.isDestroyed()) {
      this.dialogWindow.close();
    }
  }

  destroy(): void {
    this.close();
    this.removeHandlers();
  }

  private isDialogSender(event: IpcMainInvokeEvent): boolean {
    return (
      Boolean(this.dialogWindow) &&
      !this.dialogWindow!.isDestroyed() &&
      event.sender === this.dialogWindow!.webContents
    );
  }

  private ensureHandlers(): void {
    if (this.handlersRegistered) {
      return;
    }
    this.handlersRegistered = true;

    ipcMain.handle(IPC_CHANNELS.SERVER_DIALOG_GET, (event) => {
      if (!this.isDialogSender(event)) {
        throw new Error('Unauthorized dialog IPC sender');
      }
      return {
        serverUrl: this.deps.configStore.getServerUrl(),
        loadMode: this.deps.configStore.getLoadMode(),
        hasBundledWeb: this.deps.hasBundledWeb,
      };
    });

    ipcMain.handle(
      IPC_CHANNELS.SERVER_DIALOG_SAVE,
      (event, payload: { serverUrl?: unknown; loadMode?: unknown }) => {
        if (!this.isDialogSender(event)) {
          throw new Error('Unauthorized dialog IPC sender');
        }
        const rawUrl = typeof payload?.serverUrl === 'string' ? payload.serverUrl : '';
        const savedUrl = this.deps.configStore.setServerUrl(rawUrl);
        if (!savedUrl.ok) {
          return {
            ok: false,
            url: savedUrl.url,
            loadMode: this.deps.configStore.getLoadMode(),
            error: savedUrl.error ?? '服务器地址格式无效',
          };
        }

        let loadMode = this.deps.configStore.getLoadMode();
        if (
          payload?.loadMode === 'auto' ||
          payload?.loadMode === 'remote' ||
          payload?.loadMode === 'bundled'
        ) {
          loadMode = this.deps.configStore.setLoadMode(payload.loadMode);
        }

        setImmediate(() => {
          this.close();
          this.deps.onConfigSaved(savedUrl.url, loadMode);
        });

        return { ok: true, url: savedUrl.url, loadMode };
      },
    );

    ipcMain.handle(IPC_CHANNELS.SERVER_DIALOG_CLOSE, (event) => {
      if (!this.isDialogSender(event)) {
        throw new Error('Unauthorized dialog IPC sender');
      }
      this.close();
    });
  }

  private removeHandlers(): void {
    if (!this.handlersRegistered) {
      return;
    }
    this.handlersRegistered = false;
    ipcMain.removeHandler(IPC_CHANNELS.SERVER_DIALOG_GET);
    ipcMain.removeHandler(IPC_CHANNELS.SERVER_DIALOG_SAVE);
    ipcMain.removeHandler(IPC_CHANNELS.SERVER_DIALOG_CLOSE);
  }
}
