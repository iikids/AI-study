import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Keyboard,
  RotateCcw,
} from 'lucide-react';
import { api } from '@/lib/api';

export interface KeyboardStageProgress {
  stage_code: string;
  best_wpm: number;
  best_accuracy: number;
  passed: boolean;
}

interface KeyboardStageDef {
  code: string;
  label: string;
  text: string;
}

const STAGES: KeyboardStageDef[] = [
  {
    code: 'stage_1_keywords',
    label: '1. 常用关键字',
    text: 'int cin cout if else for while return',
  },
  {
    code: 'stage_2_symbols',
    label: '2. C++ 高频符号',
    text: '; , () {} <> "" << >> = == != <= >= && ||',
  },
  {
    code: 'stage_3_statements',
    label: '3. 短语句跟打',
    text: 'int a, b; cin >> a >> b; cout << a + b;',
  },
  {
    code: 'stage_4_hello',
    label: '4. Hello World 框架',
    text: '#include <iostream>\nusing namespace std;\nint main() {\n    cout << "Hello";\n    return 0;\n}',
  },
];

// Full-width Chinese punctuation detector
const FULLWIDTH_RE = /[；，（）“”‘’《》：！？【】、。]/;

type FingerZone = 'lp' | 'lr' | 'lm' | 'li' | 'ri' | 'rm' | 'rr' | 'rp' | 'th';

interface KeyCap {
  id: string;
  normal: string;
  shift?: string;
  display?: string;
  width?: string;
  zone: FingerZone;
  side: 'left' | 'right' | 'center';
}

const KEY_ROWS: KeyCap[][] = [
  [
    { id: '`', normal: '`', shift: '~', zone: 'lp', side: 'left' },
    { id: '1', normal: '1', shift: '!', zone: 'lp', side: 'left' },
    { id: '2', normal: '2', shift: '@', zone: 'lr', side: 'left' },
    { id: '3', normal: '3', shift: '#', zone: 'lm', side: 'left' },
    { id: '4', normal: '4', shift: '$', zone: 'li', side: 'left' },
    { id: '5', normal: '5', shift: '%', zone: 'li', side: 'left' },
    { id: '6', normal: '6', shift: '^', zone: 'ri', side: 'right' },
    { id: '7', normal: '7', shift: '&', zone: 'ri', side: 'right' },
    { id: '8', normal: '8', shift: '*', zone: 'rm', side: 'right' },
    { id: '9', normal: '9', shift: '(', zone: 'rr', side: 'right' },
    { id: '0', normal: '0', shift: ')', zone: 'rp', side: 'right' },
    { id: '-', normal: '-', shift: '_', zone: 'rp', side: 'right' },
    { id: '=', normal: '=', shift: '+', zone: 'rp', side: 'right' },
  ],
  [
    { id: 'q', normal: 'q', shift: 'Q', zone: 'lp', side: 'left' },
    { id: 'w', normal: 'w', shift: 'W', zone: 'lr', side: 'left' },
    { id: 'e', normal: 'e', shift: 'E', zone: 'lm', side: 'left' },
    { id: 'r', normal: 'r', shift: 'R', zone: 'li', side: 'left' },
    { id: 't', normal: 't', shift: 'T', zone: 'li', side: 'left' },
    { id: 'y', normal: 'y', shift: 'Y', zone: 'ri', side: 'right' },
    { id: 'u', normal: 'u', shift: 'U', zone: 'ri', side: 'right' },
    { id: 'i', normal: 'i', shift: 'I', zone: 'rm', side: 'right' },
    { id: 'o', normal: 'o', shift: 'O', zone: 'rr', side: 'right' },
    { id: 'p', normal: 'p', shift: 'P', zone: 'rp', side: 'right' },
    { id: '[', normal: '[', shift: '{', zone: 'rp', side: 'right' },
    { id: ']', normal: ']', shift: '}', zone: 'rp', side: 'right' },
    { id: '\\', normal: '\\', shift: '|', zone: 'rp', side: 'right' },
  ],
  [
    { id: 'a', normal: 'a', shift: 'A', zone: 'lp', side: 'left' },
    { id: 's', normal: 's', shift: 'S', zone: 'lr', side: 'left' },
    { id: 'd', normal: 'd', shift: 'D', zone: 'lm', side: 'left' },
    { id: 'f', normal: 'f', shift: 'F', zone: 'li', side: 'left' },
    { id: 'g', normal: 'g', shift: 'G', zone: 'li', side: 'left' },
    { id: 'h', normal: 'h', shift: 'H', zone: 'ri', side: 'right' },
    { id: 'j', normal: 'j', shift: 'J', zone: 'ri', side: 'right' },
    { id: 'k', normal: 'k', shift: 'K', zone: 'rm', side: 'right' },
    { id: 'l', normal: 'l', shift: 'L', zone: 'rr', side: 'right' },
    { id: ';', normal: ';', shift: ':', zone: 'rp', side: 'right' },
    { id: "'", normal: "'", shift: '"', zone: 'rp', side: 'right' },
    { id: 'Enter', normal: '\n', display: 'Enter ↵', width: 'w-16', zone: 'rp', side: 'right' },
  ],
  [
    { id: 'LShift', normal: '__LSHIFT__', display: 'Shift', width: 'w-16', zone: 'lp', side: 'left' },
    { id: 'z', normal: 'z', shift: 'Z', zone: 'lp', side: 'left' },
    { id: 'x', normal: 'x', shift: 'X', zone: 'lr', side: 'left' },
    { id: 'c', normal: 'c', shift: 'C', zone: 'lm', side: 'left' },
    { id: 'v', normal: 'v', shift: 'V', zone: 'li', side: 'left' },
    { id: 'b', normal: 'b', shift: 'B', zone: 'li', side: 'left' },
    { id: 'n', normal: 'n', shift: 'N', zone: 'ri', side: 'right' },
    { id: 'm', normal: 'm', shift: 'M', zone: 'ri', side: 'right' },
    { id: ',', normal: ',', shift: '<', zone: 'rm', side: 'right' },
    { id: '.', normal: '.', shift: '>', zone: 'rr', side: 'right' },
    { id: '/', normal: '/', shift: '?', zone: 'rp', side: 'right' },
    { id: 'RShift', normal: '__RSHIFT__', display: 'Shift', width: 'w-16', zone: 'rp', side: 'right' },
  ],
  [
    { id: 'Space', normal: ' ', display: 'Space', width: 'w-56', zone: 'th', side: 'center' },
  ],
];

const ZONE_BORDER: Record<FingerZone, string> = {
  lp: 'border-b-rose-300 dark:border-b-rose-700',
  lr: 'border-b-amber-300 dark:border-b-amber-700',
  lm: 'border-b-emerald-300 dark:border-b-emerald-700',
  li: 'border-b-sky-300 dark:border-b-sky-700',
  ri: 'border-b-indigo-300 dark:border-b-indigo-700',
  rm: 'border-b-emerald-300 dark:border-b-emerald-700',
  rr: 'border-b-amber-300 dark:border-b-amber-700',
  rp: 'border-b-rose-300 dark:border-b-rose-700',
  th: 'border-b-slate-300 dark:border-b-slate-600',
};

function findTargetKeyInfo(ch: string | undefined): {
  keyId: string | null;
  needLeftShift: boolean;
  needRightShift: boolean;
  label: string;
} {
  if (!ch) return { keyId: null, needLeftShift: false, needRightShift: false, label: '' };
  for (const row of KEY_ROWS) {
    for (const k of row) {
      if (k.normal === ch) {
        return {
          keyId: k.id,
          needLeftShift: false,
          needRightShift: false,
          label: ch === ' ' ? '空格 Space' : ch === '\n' ? '回车 Enter' : k.normal,
        };
      }
      if (k.shift === ch) {
        const useLeftShift = k.side === 'right';
        return {
          keyId: k.id,
          needLeftShift: useLeftShift,
          needRightShift: !useLeftShift,
          label: `Shift + ${k.normal} → ${ch}`,
        };
      }
    }
  }
  return { keyId: null, needLeftShift: false, needRightShift: false, label: ch };
}

interface KeyboardDojoProps {
  defaultOpen?: boolean;
  embedded?: boolean;
}

export const KeyboardDojo: React.FC<KeyboardDojoProps> = ({
  defaultOpen = false,
  embedded = false,
}) => {
  const [open, setOpen] = useState(defaultOpen || embedded);
  const [stageIdx, setStageIdx] = useState(0);
  const [typed, setTyped] = useState('');
  const [totalKeystrokes, setTotalKeystrokes] = useState(0);
  const [errorKeystrokes, setErrorKeystrokes] = useState(0);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [finishedAt, setFinishedAt] = useState<number | null>(null);
  const [cnPunctWarning, setCnPunctWarning] = useState<string | null>(null);
  const [progressMap, setProgressMap] = useState<Record<string, KeyboardStageProgress>>({});
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (defaultOpen || embedded) {
      setOpen(true);
      const t = window.setTimeout(() => inputRef.current?.focus(), 60);
      return () => window.clearTimeout(t);
    }
  }, [defaultOpen, embedded]);

  const stage = STAGES[stageIdx];
  const target = stage.text;

  // Load persisted progress lazily when opened (or on mount for badge count)
  useEffect(() => {
    let active = true;
    api
      .getKeyboardProgress()
      .then((res) => {
        if (!active) return;
        const map: Record<string, KeyboardStageProgress> = {};
        for (const item of res.stages || []) {
          map[item.stage_code] = item;
        }
        setProgressMap(map);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const resetStage = (nextIdx = stageIdx) => {
    setStageIdx(nextIdx);
    setTyped('');
    setTotalKeystrokes(0);
    setErrorKeystrokes(0);
    setStartedAt(null);
    setFinishedAt(null);
    setCnPunctWarning(null);
    window.setTimeout(() => inputRef.current?.focus(), 40);
  };

  const isCompleted = typed === target;
  const nextChar = isCompleted ? undefined : target[typed.length];
  const targetKey = useMemo(() => findTargetKeyInfo(nextChar), [nextChar]);

  const accuracy =
    totalKeystrokes === 0
      ? 100
      : Math.max(0, Math.round(((totalKeystrokes - errorKeystrokes) / totalKeystrokes) * 100));

  const wpm = useMemo(() => {
    if (!startedAt || typed.length === 0) return 0;
    const end = finishedAt || Date.now();
    const mins = Math.max(1 / 60, (end - startedAt) / 60000);
    return Math.round(typed.length / 5 / mins);
  }, [startedAt, finishedAt, typed.length]);

  const handleChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const val = e.target.value.replace(/\r\n/g, '\n');

    // Detect Chinese full-width punctuation immediately
    if (FULLWIDTH_RE.test(val)) {
      const badChar = val.match(FULLWIDTH_RE)?.[0] || '';
      setCnPunctWarning(
        `检测到中文标点「${badChar}」，按一下 Shift 切回英文输入法`
      );
      return;
    }

    setCnPunctWarning(null);
    if (!startedAt && val.length > 0) {
      setStartedAt(Date.now());
    }

    if (val.length > typed.length) {
      const added = val.slice(typed.length);
      let errs = 0;
      for (let i = 0; i < added.length; i++) {
        const expectedChar = target[typed.length + i];
        if (added[i] !== expectedChar) errs++;
      }
      const nextTotal = totalKeystrokes + added.length;
      const nextErrors = errorKeystrokes + errs;
      setTotalKeystrokes(nextTotal);
      setErrorKeystrokes(nextErrors);

      // Persist completion when user finishes matching target text
      if (val === target) {
        const now = Date.now();
        setFinishedAt(now);
        const finalAcc =
          nextTotal === 0
            ? 100
            : Math.max(0, Math.round(((nextTotal - nextErrors) / nextTotal) * 100));
        const mins = Math.max(1 / 60, (now - (startedAt || now)) / 60000);
        const finalWpm = Math.round(target.length / 5 / mins);

        api
          .saveKeyboardProgress({
            stage_code: stage.code,
            wpm: finalWpm,
            accuracy: finalAcc,
          })
          .then((saved) => {
            setProgressMap((prev) => ({
              ...prev,
              [saved.stage_code]: saved,
            }));
          })
          .catch(() => {});
      }
    }

    setTyped(val.slice(0, target.length));
  };

  const passedCount = Object.values(progressMap).filter((s) => s.passed).length;

  return (
    <section
      data-testid="keyboard-dojo"
      className={
        embedded
          ? 'overflow-hidden'
          : 'rounded-xl bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 shadow-card overflow-hidden'
      }
    >
      {/* Compact Trigger Header (omitted when embedded inside modal) */}
      {!embedded && (
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className="w-full px-4 py-3 flex items-center justify-between gap-3 hover:bg-slate-50/80 dark:hover:bg-slate-800/40 transition-colors"
        >
          <div className="flex items-center gap-2.5 min-w-0">
            <Keyboard className="w-4 h-4 text-blue-600 dark:text-blue-400 shrink-0" />
            <span className="text-xs font-bold text-slate-900 dark:text-white truncate">
              0基础键盘与 C++ 符号热身
            </span>
            <span className="px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-[11px] font-mono font-semibold text-slate-600 dark:text-slate-300 tabular-nums">
              {passedCount} / {STAGES.length} 通关
            </span>
          </div>
          <div className="flex items-center gap-1.5 text-xs text-slate-400 shrink-0">
            <span>{open ? '收起' : '展开练习'}</span>
            {open ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
          </div>
        </button>
      )}

      {(open || embedded) && (
        <div
          className={
            embedded
              ? 'space-y-3.5'
              : 'px-4 pb-4 pt-2 border-t border-slate-100 dark:border-slate-800 space-y-3.5'
          }
        >
          {/* 4 Micro-Stage Tabs + Live Stats */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {STAGES.map((st, idx) => {
                const prog = progressMap[st.code];
                const active = idx === stageIdx;
                return (
                  <button
                    key={st.code}
                    type="button"
                    onClick={() => resetStage(idx)}
                    className={`h-7 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1.5 transition-colors ${
                      active
                        ? 'bg-blue-600 text-white shadow-sm'
                        : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200/70 dark:hover:bg-slate-700'
                    }`}
                  >
                    {prog?.passed && (
                      <CheckCircle2
                        className={`w-3.5 h-3.5 ${active ? 'text-white' : 'text-emerald-500'}`}
                      />
                    )}
                    {st.label}
                  </button>
                );
              })}
            </div>

            <div className="flex items-center gap-3 text-xs font-mono tabular-nums">
              <span className="text-slate-500">
                准确率{' '}
                <strong
                  className={
                    accuracy >= 90 ? 'text-emerald-600 dark:text-emerald-400' : 'text-amber-600'
                  }
                >
                  {accuracy}%
                </strong>
              </span>
              <span className="text-slate-500">
                速度 <strong className="text-slate-800 dark:text-slate-100">{wpm}</strong> WPM
              </span>
              <button
                type="button"
                onClick={() => resetStage(stageIdx)}
                className="h-7 px-2 rounded-md border border-slate-200 dark:border-slate-700 text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 inline-flex items-center gap-1 font-sans"
              >
                <RotateCcw className="w-3 h-3" />
                重打
              </button>
            </div>
          </div>

          {/* Target Prompt with Character-by-Character Highlight */}
          <div
            onClick={() => inputRef.current?.focus()}
            className="rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 p-3.5 font-mono text-sm leading-7 whitespace-pre-wrap cursor-text select-none"
          >
            {target.split('').map((ch, idx) => {
              const isTyped = idx < typed.length;
              const isCurrent = idx === typed.length;
              const isMatch = isTyped && typed[idx] === ch;
              const displayChar = ch === '\n' ? '↵\n' : ch;
              return (
                <span
                  key={idx}
                  className={
                    isCurrent
                      ? 'bg-blue-600 text-white rounded px-0.5'
                      : isTyped
                      ? isMatch
                        ? 'text-emerald-600 dark:text-emerald-400'
                        : 'bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300 rounded'
                      : 'text-slate-500 dark:text-slate-400'
                  }
                >
                  {displayChar}
                </span>
              );
            })}
          </div>

          {/* Chinese Full-Width Punctuation Cue */}
          {cnPunctWarning && (
            <div
              role="alert"
              data-testid="cn-punctuation-alert"
              className="rounded-lg bg-amber-50 dark:bg-amber-950/50 border border-amber-200 dark:border-amber-800 px-3 py-2 text-xs font-medium text-amber-800 dark:text-amber-200 flex items-center gap-2"
            >
              <AlertTriangle className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />
              <span>{cnPunctWarning}</span>
            </div>
          )}

          {/* Direct Input Box */}
          <div className="flex flex-col sm:flex-row sm:items-center gap-2">
            <textarea
              ref={inputRef}
              rows={stage.code === 'stage_4_hello' ? 4 : 1}
              value={typed}
              onChange={handleChange}
              spellCheck={false}
              autoCorrect="off"
              autoCapitalize="off"
              placeholder="点击这里开始照着上方英文敲打..."
              className="flex-1 px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-xs text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500/25 focus:border-blue-500 resize-none"
            />
            {isCompleted ? (
              <div className="flex items-center gap-2 shrink-0">
                <span className="px-2.5 py-1.5 rounded-lg bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 text-xs font-bold inline-flex items-center gap-1">
                  <CheckCircle2 className="w-3.5 h-3.5" />
                  {accuracy >= 90 ? '本关达标' : '已完成'}
                </span>
                {stageIdx < STAGES.length - 1 && (
                  <button
                    type="button"
                    onClick={() => resetStage(stageIdx + 1)}
                    className="h-8 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold"
                  >
                    下一关
                  </button>
                )}
              </div>
            ) : targetKey.label ? (
              <div className="px-2.5 py-1.5 rounded-lg bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 text-xs font-mono font-semibold shrink-0">
                下一键：{targetKey.label}
              </div>
            ) : null}
          </div>

          {/* Visual QWERTY Keyboard Map with Simultaneous Shift Highlight */}
          <div className="rounded-xl bg-slate-100/80 dark:bg-slate-950/80 border border-slate-200/80 dark:border-slate-800 p-2.5 space-y-1.5 overflow-x-auto">
            {KEY_ROWS.map((row, rIdx) => (
              <div key={rIdx} className="flex items-center justify-center gap-1 min-w-[540px]">
                {row.map((k) => {
                  const isTarget = targetKey.keyId === k.id;
                  const isShiftActive =
                    (k.id === 'LShift' && targetKey.needLeftShift) ||
                    (k.id === 'RShift' && targetKey.needRightShift);
                  const active = isTarget || isShiftActive;
                  return (
                    <div
                      key={k.id}
                      className={`${
                        k.width || 'w-9'
                      } h-9 rounded-md border border-b-2 flex flex-col items-center justify-center leading-none select-none transition-all ${
                        active
                          ? 'bg-blue-600 border-blue-700 text-white shadow-sm scale-[1.04]'
                          : `bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 ${ZONE_BORDER[k.zone]}`
                      }`}
                    >
                      {k.display ? (
                        <span className="text-[11px] font-semibold">{k.display}</span>
                      ) : (
                        <>
                          {k.shift && k.shift !== k.normal.toUpperCase() && (
                            <span
                              className={`text-[9px] font-mono ${
                                isTarget && (targetKey.needLeftShift || targetKey.needRightShift)
                                  ? 'text-white font-bold'
                                  : active
                                  ? 'text-blue-100'
                                  : 'text-slate-400'
                              }`}
                            >
                              {k.shift}
                            </span>
                          )}
                          <span className="text-[11px] font-mono font-semibold">
                            {k.normal.length === 1 && /[a-z]/.test(k.normal)
                              ? k.normal.toUpperCase()
                              : k.normal}
                          </span>
                        </>
                      )}
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        </div>
      )}
    </section>
  );
};

export default KeyboardDojo;
