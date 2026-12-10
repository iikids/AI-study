import { contextBridge, ipcRenderer } from 'electron';
import type { LoadMode } from '../shared/ipc';

const DIALOG_CHANNELS = {
  GET: 'desktop-dialog:get-config',
  SAVE: 'desktop-dialog:save-config',
  CLOSE: 'desktop-dialog:close',
} as const;

interface ServerDialogConfig {
  serverUrl: string;
  loadMode: LoadMode;
  hasBundledWeb: boolean;
}

interface ServerDialogSaveResult {
  ok: boolean;
  url: string;
  loadMode: LoadMode;
  error?: string;
}

contextBridge.exposeInMainWorld(
  'desktopServerDialog',
  Object.freeze({
    getConfig(): Promise<ServerDialogConfig> {
      return ipcRenderer.invoke(DIALOG_CHANNELS.GET);
    },
    saveConfig(payload: {
      serverUrl: string;
      loadMode: LoadMode;
    }): Promise<ServerDialogSaveResult> {
      return ipcRenderer.invoke(DIALOG_CHANNELS.SAVE, payload);
    },
    close(): Promise<void> {
      return ipcRenderer.invoke(DIALOG_CHANNELS.CLOSE);
    },
  }),
);
