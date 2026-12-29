import React, { useState } from 'react';
import { CheckCircle2, Play, ShieldAlert, Shuffle, X } from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { StressTestResponse } from '@/types/api';

interface StressTestModalProps {
  open: boolean;
  problemId: string;
  problemTitle: string;
  solCode: string;
  language: string;
  onClose: () => void;
  onLoadHackInput?: (input: string) => void;
}

const DEFAULT_BRUTE_CPP = `#include <iostream>
using namespace std;

// 写一段逻辑最简单、保证正确的暴力程序
int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    return 0;
}
`;

const DEFAULT_GEN_PY = `import random

n = random.randint(2, 8)
print(n)
print(" ".join(str(random.randint(1, 20)) for _ in range(n)))
`;

const DEFAULT_GEN_CPP = `#include <iostream>
#include <random>
using namespace std;

int main() {
    mt19937 rng(random_device{}());
    int n = rng() % 7 + 2;
    cout << n << "\\n";
    for (int i = 0; i < n; i++) {
        cout << (rng() % 20 + 1) << (i + 1 == n ? "\\n" : " ");
    }
    return 0;
}
`;

export const StressTestModal: React.FC<StressTestModalProps> = ({
  open,
  problemId,
  problemTitle,
  solCode,
  language,
  onClose,
  onLoadHackInput,
}) => {
  const [bruteCode, setBruteCode] = useState(DEFAULT_BRUTE_CPP);
  const [genLang, setGenLang] = useState<'python3' | 'cpp17'>('python3');
  const [genCode, setGenCode] = useState(DEFAULT_GEN_PY);
  const [rounds, setRounds] = useState<number>(15);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<StressTestResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const handleGenLangChange = (next: 'python3' | 'cpp17') => {
    setGenLang(next);
    if (
      (next === 'cpp17' && genCode.trim() === DEFAULT_GEN_PY.trim()) ||
      (next === 'python3' && genCode.trim() === DEFAULT_GEN_CPP.trim())
    ) {
      setGenCode(next === 'cpp17' ? DEFAULT_GEN_CPP : DEFAULT_GEN_PY);
    }
  };

  const handleRun = async () => {
    if (running) return;
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      const safeLang =
        language === 'cpp20' || language === 'cpp14' || language === 'python3'
          ? language
          : 'cpp17';
      const res = await api.stressTestProblem(problemId, {
        brute_code: bruteCode,
        sol_code: solCode,
        gen_code: genCode,
        gen_lang: genLang,
        rounds: Math.max(1, Math.min(30, rounds)),
        language: safeLang,
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '对拍运行失败');
    } finally {
      setRunning(false);
    }
  };

  return (
    <div
      data-testid="stress-test-modal"
      className="fixed inset-0 z-50 bg-slate-950/55 backdrop-blur-[1px] flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-5xl max-h-[90vh] rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-2xl flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-2 min-w-0">
            <Shuffle className="w-4 h-4 text-blue-600 dark:text-sky-400 shrink-0" />
            <span className="text-sm font-bold text-slate-900 dark:text-white truncate">
              在线随机对拍 · {problemTitle}
            </span>
          </div>
          <div className="flex items-center gap-2.5 shrink-0">
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
              <span>随机组数</span>
              <input
                type="number"
                min={1}
                max={30}
                value={rounds}
                onChange={(e) => setRounds(Math.max(1, Math.min(30, Number(e.target.value) || 15)))}
                className="w-14 h-7 px-2 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs font-mono text-slate-800 dark:text-slate-100 text-center"
              />
            </label>
            <button
              type="button"
              data-testid="stress-test-run-btn"
              disabled={running}
              onClick={() => void handleRun()}
              className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1.5"
            >
              <Play className="w-3.5 h-3.5" />
              {running ? '对拍中...' : '开始对拍'}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
              aria-label="关闭对拍器"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Brute Force Code */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-slate-800 dark:text-slate-100">
                  暴力对照代码 (brute · {language})
                </span>
                <span className="text-[11px] text-slate-400">将自动与编辑器中的待测代码对比</span>
              </div>
              <textarea
                data-testid="stress-brute-textarea"
                rows={11}
                value={bruteCode}
                onChange={(e) => setBruteCode(e.target.value)}
                spellCheck={false}
                className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-950 text-slate-100 p-3 font-mono text-xs leading-5 focus:outline-none focus:border-blue-500"
              />
            </div>

            {/* Random Data Generator */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-slate-800 dark:text-slate-100">
                  随机数据生成器 (gen)
                </span>
                <div className="inline-flex p-0.5 rounded-md bg-slate-100 dark:bg-slate-800 text-[11px]">
                  <button
                    type="button"
                    onClick={() => handleGenLangChange('python3')}
                    className={`px-2 py-0.5 rounded font-mono ${
                      genLang === 'python3'
                        ? 'bg-white dark:bg-slate-900 text-blue-600 font-semibold shadow-sm'
                        : 'text-slate-500'
                    }`}
                  >
                    Python3
                  </button>
                  <button
                    type="button"
                    onClick={() => handleGenLangChange('cpp17')}
                    className={`px-2 py-0.5 rounded font-mono ${
                      genLang === 'cpp17'
                        ? 'bg-white dark:bg-slate-900 text-blue-600 font-semibold shadow-sm'
                        : 'text-slate-500'
                    }`}
                  >
                    C++17
                  </button>
                </div>
              </div>
              <textarea
                data-testid="stress-gen-textarea"
                rows={11}
                value={genCode}
                onChange={(e) => setGenCode(e.target.value)}
                spellCheck={false}
                className="w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-950 text-slate-100 p-3 font-mono text-xs leading-5 focus:outline-none focus:border-blue-500"
              />
            </div>
          </div>

          {error && (
            <div className="rounded-xl bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-900 px-4 py-3 text-xs text-red-700 dark:text-red-300">
              {error}
            </div>
          )}

          {/* Result Panel */}
          {result && (() => {
            const isMatched =
              result.matched !== undefined ? Boolean(result.matched) : result.status === 'MATCHED';
            const hackInput = result.input ?? result.failing_input ?? '';
            const failedRound = result.round ?? result.failed_round ?? result.rounds_run;
            return (
              <div data-testid="stress-test-result" className="space-y-3">
                {isMatched ? (
                  <div className="rounded-xl bg-emerald-50/80 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 px-4 py-3.5 flex items-center justify-between gap-3 text-xs">
                    <div className="flex items-center gap-2 font-semibold text-emerald-800 dark:text-emerald-200">
                      <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                      <span>
                        全部 {result.rounds_run} 组随机小数据输出完全一致！
                        {result.elapsed_ms ? `（耗时 ${result.elapsed_ms}ms）` : ''}
                      </span>
                    </div>
                  </div>
                ) : (
                  <div className="rounded-xl bg-rose-50/70 dark:bg-rose-950/30 border border-rose-200 dark:border-rose-900 p-4 space-y-3 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 font-bold text-rose-700 dark:text-rose-300">
                        <ShieldAlert className="w-4 h-4 shrink-0" />
                        <span>
                          {result.status === 'MISMATCH'
                            ? `第 ${failedRound} 组发现 Hack 样例（输出不一致）`
                            : result.message || `对拍中断：${result.status}`}
                        </span>
                      </div>
                      {hackInput && onLoadHackInput && (
                        <button
                          type="button"
                          data-testid="stress-load-hack-btn"
                          onClick={() => {
                            onLoadHackInput(hackInput);
                            onClose();
                          }}
                          className="h-7 px-3 rounded-md bg-blue-600 hover:bg-blue-700 text-white font-semibold"
                        >
                          载入自测终端
                        </button>
                      )}
                    </div>

                    {result.compile_output && (
                      <pre className="rounded-lg bg-slate-900 text-red-300 p-3 font-mono whitespace-pre-wrap overflow-x-auto">
                        {result.compile_output}
                      </pre>
                    )}

                    {result.status === 'MISMATCH' && (
                      <div className="grid grid-cols-1 md:grid-cols-3 gap-3 font-mono">
                        <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950 p-2.5 min-w-0">
                          <div className="font-sans text-[11px] font-semibold text-slate-400 mb-1">
                            Hack 输入
                          </div>
                          <pre className="whitespace-pre-wrap overflow-auto max-h-40">
                            {hackInput || '(空)'}
                          </pre>
                        </div>
                        <div className="rounded-lg border border-emerald-200 dark:border-emerald-900 bg-white dark:bg-slate-950 p-2.5 min-w-0">
                          <div className="font-sans text-[11px] font-semibold text-emerald-600 dark:text-emerald-400 mb-1">
                            暴力正确输出
                          </div>
                          <pre className="whitespace-pre-wrap overflow-auto max-h-40">
                            {result.brute_output || '(空)'}
                          </pre>
                        </div>
                        <div className="rounded-lg border border-rose-200 dark:border-rose-900 bg-white dark:bg-slate-950 p-2.5 min-w-0">
                          <div className="font-sans text-[11px] font-semibold text-rose-600 dark:text-rose-400 mb-1">
                            你的代码输出
                          </div>
                          <pre className="whitespace-pre-wrap overflow-auto max-h-40">
                            {result.sol_output || '(空)'}
                          </pre>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })()}
        </div>
      </div>
    </div>
  );
};

export default StressTestModal;
