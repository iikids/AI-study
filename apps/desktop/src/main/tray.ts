import { Menu, Tray, nativeImage } from 'electron';

export interface TrayCallbacks {
  onShowWindow: () => void;
  onOpenServerSettings: () => void;
  onQuit: () => void;
}

export class DesktopTray {
  private tray: Tray | null = null;
  private examModeActive = false;
  private readonly callbacks: TrayCallbacks;

  constructor(iconPath: string, callbacks: TrayCallbacks) {
    this.callbacks = callbacks;

    try {
      const icon = nativeImage.createFromPath(iconPath);
      if (icon.isEmpty()) {
        return;
      }
      this.tray = new Tray(icon.resize({ width: 16, height: 16 }));
      this.tray.setToolTip('智竞学堂');
      this.tray.on('click', () => {
        this.callbacks.onShowWindow();
      });
      this.rebuildMenu();
    } catch {
      // Never block app startup if system tray is unavailable in headless/CI environments
      this.tray = null;
    }
  }

  setExamModeActive(active: boolean): void {
    if (this.examModeActive === active) {
      return;
    }
    this.examModeActive = active;
    this.rebuildMenu();
  }

  private rebuildMenu(): void {
    if (!this.tray) {
      return;
    }
    const menu = Menu.buildFromTemplate([
      {
        label: '打开主窗口',
        click: () => this.callbacks.onShowWindow(),
      },
      {
        label: '服务器设置 (Ctrl+Shift+S)',
        enabled: !this.examModeActive,
        click: () => this.callbacks.onOpenServerSettings(),
      },
      { type: 'separator' },
      {
        label: '退出',
        click: () => this.callbacks.onQuit(),
      },
    ]);
    this.tray.setContextMenu(menu);
  }

  destroy(): void {
    if (this.tray) {
      this.tray.destroy();
      this.tray = null;
    }
  }
}
