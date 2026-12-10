import React, { memo } from 'react';
import Editor, { loader } from '@monaco-editor/react';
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

interface CodeEditorProps {
  value: string;
  onChange?: (value: string) => void;
  language?: string;
  height?: string;
  readOnly?: boolean;
}

function mapMonacoLanguage(lang?: string): string {
  if (!lang) return 'cpp';
  const low = lang.toLowerCase();
  if (low.startsWith('py')) return 'python';
  if (low.startsWith('cpp') || low === 'c' || low.startsWith('cc')) return 'cpp';
  return 'plaintext';
}

export const CodeEditor: React.FC<CodeEditorProps> = memo(
  ({ value, onChange, language = 'cpp17', height = '100%', readOnly = false }) => {
    const theme = useThemeStore((s) => s.theme);

    return (
      <div className="relative w-full h-full overflow-hidden">
        <Editor
          width="100%"
          height={height}
          language={mapMonacoLanguage(language)}
          theme={theme === 'dark' ? 'vs-dark' : 'vs'}
          value={value}
          onChange={(v) => onChange?.(v ?? '')}
          options={{
            readOnly,
            fontSize: 13.5,
            fontFamily:
              "'JetBrains Mono', 'Cascadia Code', 'Fira Code', Consolas, monospace",
            lineHeight: 21,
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
      </div>
    );
  }
);

CodeEditor.displayName = 'CodeEditor';

export default CodeEditor;
