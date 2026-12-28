import React, { memo, useCallback, useEffect, useRef, useState } from 'react';
import Editor, { loader, type OnMount } from '@monaco-editor/react';
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api';
import 'monaco-editor/esm/vs/editor/edcore.main';
import 'monaco-editor/esm/vs/basic-languages/cpp/cpp.contribution';
import 'monaco-editor/esm/vs/basic-languages/python/python.contribution';
import editorWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker';
import { useThemeStore } from '@/stores/themeStore';

if (typeof self !== 'undefined' && !(self as unknown as Record<string, unknown>).MonacoEnvironment) {
  (self as unknown as Record<string, unknown>).MonacoEnvironment = {
    getWorker() {
      return new editorWorker();
    },
  };
}

loader.config({ monaco });

const FONT_SIZE_KEY = 'oj_code_editor_font_size';
const FONT_SIZE_EVENT = 'oj-code-editor-font-size-change';
const MIN_FONT_SIZE = 11;
const MAX_FONT_SIZE = 24;
const DEFAULT_FONT_SIZE = 14;

function clampFontSize(n: number): number {
  if (!Number.isFinite(n)) return DEFAULT_FONT_SIZE;
  return Math.max(MIN_FONT_SIZE, Math.min(MAX_FONT_SIZE, Math.round(n)));
}

function readStoredFontSize(): number {
  if (typeof window === 'undefined') return DEFAULT_FONT_SIZE;
  try {
    const raw = window.localStorage.getItem(FONT_SIZE_KEY);
    if (!raw) return DEFAULT_FONT_SIZE;
    return clampFontSize(Number(raw));
  } catch {
    return DEFAULT_FONT_SIZE;
  }
}

function persistFontSize(next: number): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(FONT_SIZE_KEY, String(next));
  } catch {
    // ignore storage quota errors
  }
  window.dispatchEvent(new CustomEvent<number>(FONT_SIZE_EVENT, { detail: next }));
}

interface CodeEditorProps {
  value: string;
  onChange?: (value: string) => void;
  language?: string;
  height?: string;
  readOnly?: boolean;
  onRunShortcut?: () => void;
  onSubmitShortcut?: () => void;
}

function mapMonacoLanguage(lang?: string): string {
  if (!lang) return 'cpp';
  const low = lang.toLowerCase();
  if (low.startsWith('py')) return 'python';
  if (low.startsWith('cpp') || low === 'c' || low.startsWith('cc')) return 'cpp';
  return 'plaintext';
}

export const CodeEditor: React.FC<CodeEditorProps> = memo(
  ({
    value,
    onChange,
    language = 'cpp17',
    height = '100%',
    readOnly = false,
    onRunShortcut,
    onSubmitShortcut,
  }) => {
    const theme = useThemeStore((s) => s.theme);
    const [fontSize, setFontSize] = useState<number>(() => readStoredFontSize());
    const containerRef = useRef<HTMLDivElement>(null);
    const editorRef = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
    const runShortcutRef = useRef(onRunShortcut);
    const submitShortcutRef = useRef(onSubmitShortcut);

    useEffect(() => {
      runShortcutRef.current = onRunShortcut;
    }, [onRunShortcut]);

    useEffect(() => {
      submitShortcutRef.current = onSubmitShortcut;
    }, [onSubmitShortcut]);

    const applyFontSize = useCallback((nextRaw: number, broadcast = true) => {
      const clamped = clampFontSize(nextRaw);
      setFontSize((prev) => (prev === clamped ? prev : clamped));
      if (broadcast) {
        persistFontSize(clamped);
      }
    }, []);

    // Keep all mounted CodeEditor instances synchronized on font size changes
    useEffect(() => {
      const onSync = (e: Event) => {
        const detail = (e as CustomEvent<number>).detail;
        if (typeof detail === 'number') {
          setFontSize(clampFontSize(detail));
        }
      };
      const onStorage = (e: StorageEvent) => {
        if (e.key === FONT_SIZE_KEY && e.newValue) {
          setFontSize(clampFontSize(Number(e.newValue)));
        }
      };
      window.addEventListener(FONT_SIZE_EVENT, onSync);
      window.addEventListener('storage', onStorage);
      return () => {
        window.removeEventListener(FONT_SIZE_EVENT, onSync);
        window.removeEventListener('storage', onStorage);
      };
    }, []);

    // Capture Ctrl/Cmd + Wheel strictly inside the editor container so the browser page never zooms
    useEffect(() => {
      const el = containerRef.current;
      if (!el) return;
      const handleWheel = (e: WheelEvent) => {
        if (!e.ctrlKey && !e.metaKey) return;
        e.preventDefault();
        e.stopPropagation();
        const delta = e.deltaY < 0 ? 1 : e.deltaY > 0 ? -1 : 0;
        if (delta !== 0) {
          setFontSize((prev) => {
            const next = clampFontSize(prev + delta);
            persistFontSize(next);
            return next;
          });
        }
      };
      el.addEventListener('wheel', handleWheel, { passive: false, capture: true });
      return () => {
        el.removeEventListener('wheel', handleWheel, { capture: true });
      };
    }, []);

    const handleMount: OnMount = useCallback((editor, monacoInstance) => {
      editorRef.current = editor;

      editor.addCommand(monacoInstance.KeyMod.CtrlCmd | monacoInstance.KeyCode.Enter, () => {
        runShortcutRef.current?.();
      });

      editor.addCommand(
        monacoInstance.KeyMod.CtrlCmd |
          monacoInstance.KeyMod.Shift |
          monacoInstance.KeyCode.Enter,
        () => {
          submitShortcutRef.current?.();
        }
      );

      editor.onDidChangeConfiguration(() => {
        const currentSize = editor.getOption(monacoInstance.editor.EditorOption.fontSize);
        if (typeof currentSize === 'number') {
          const clamped = clampFontSize(currentSize);
          setFontSize((prev) => {
            if (prev === clamped) return prev;
            persistFontSize(clamped);
            return clamped;
          });
        }
      });
    }, []);

    const lineHeight = Math.round(fontSize * 1.55);

    return (
      <div
        ref={containerRef}
        data-testid="code-editor-wrapper"
        className="group/editor relative w-full h-full overflow-hidden"
      >
        <Editor
          width="100%"
          height={height}
          language={mapMonacoLanguage(language)}
          theme={theme === 'dark' ? 'vs-dark' : 'vs'}
          value={value}
          onChange={(v) => onChange?.(v ?? '')}
          onMount={handleMount}
          options={{
            readOnly,
            fontSize,
            fontFamily:
              "'JetBrains Mono', 'Cascadia Code', 'Fira Code', Consolas, monospace",
            lineHeight,
            mouseWheelZoom: true,
            minimap: { enabled: false },
            scrollBeyondLastLine: false,
            automaticLayout: true,
            tabSize: 4,
            insertSpaces: true,
            padding: { top: 10, bottom: 10 },
            renderLineHighlight: 'line',
            smoothScrolling: true,
            overviewRulerBorder: false,
          }}
        />

        {/* Hover-reveal top-right independent code font zoom pill */}
        <div
          data-testid="code-editor-zoom-pill"
          className="absolute top-2 right-3 z-10 inline-flex items-center rounded-md border border-slate-200/80 dark:border-slate-700/80 bg-white/85 dark:bg-slate-900/85 backdrop-blur-sm shadow-sm text-[11px] font-mono text-slate-600 dark:text-slate-300 opacity-30 hover:opacity-100 group-hover/editor:opacity-95 focus-within:opacity-100 transition-opacity select-none"
        >
          <button
            type="button"
            data-testid="code-zoom-out"
            title="缩小字号 (Ctrl + 滚轮向下)"
            disabled={fontSize <= MIN_FONT_SIZE}
            onClick={() => applyFontSize(fontSize - 1)}
            className="px-2 py-0.5 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-900 dark:hover:text-white rounded-l-md disabled:opacity-35 transition-colors"
          >
            A-
          </button>
          <button
            type="button"
            data-testid="code-zoom-reset"
            title="点击恢复默认 14px"
            onClick={() => applyFontSize(DEFAULT_FONT_SIZE)}
            className="px-1.5 py-0.5 border-x border-slate-200/80 dark:border-slate-700/80 tabular-nums hover:text-blue-600 dark:hover:text-blue-400 transition-colors"
          >
            {fontSize}px
          </button>
          <button
            type="button"
            data-testid="code-zoom-in"
            title="放大字号 (Ctrl + 滚轮向上)"
            disabled={fontSize >= MAX_FONT_SIZE}
            onClick={() => applyFontSize(fontSize + 1)}
            className="px-2 py-0.5 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-900 dark:hover:text-white rounded-r-md disabled:opacity-35 transition-colors"
          >
            A+
          </button>
        </div>
      </div>
    );
  }
);

CodeEditor.displayName = 'CodeEditor';

export default CodeEditor;
