import React, { lazy, Suspense, useEffect, useState } from 'react';
import { Check, CheckCircle2, Copy, Play, X, XCircle, Zap } from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CodeRunResponse,
  JumpTestStartResponse,
  JumpTestSubmitResponse,
} from '@/types/api';
import { HydroObjectiveRenderer, type ObjectiveAnswers } from '@/components/HydroObjectiveRenderer';
import { PageLoader } from '@/components/ui/PageLoader';
import { VerdictBadge } from '@/components/ui/StatusBadge';
import { FriendlyErrorCard } from '@/components/FriendlyErrorCard';

const CodeEditor = lazy(() => import('@/components/CodeEditor'));
const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));

interface JumpTestModalProps {
  nodeId: string;
  nodeTitle: string;
  onClose: () => void;
  onPassed: () => void;
}

export const JumpTestModal: React.FC<JumpTestModalProps> = ({
  nodeId,
  nodeTitle,
  onClose,
  onPassed,
}) => {
  const [data, setData] = useState<JumpTestStartResponse | null>(null);
  const [answers, setAnswers] = useState<Record<string, Record<string, unknown>>>({});
  const [stdins, setStdins] = useState<Record<string, string>>({});
  const [runOutputs, setRunOutputs] = useState<Record<string, CodeRunResponse>>({});
  const [runningId, setRunningId] = useState<string | null>(null);
  const [runErrors, setRunErrors] = useState<Record<string, string>>({});
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<JumpTestSubmitResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    api
      .startJumpTest(nodeId)
      .then((res) => {
        if (!active) return;
        setData(res);
        const init: Record<string, Record<string, unknown>> = {};
        const initStdins: Record<string, string> = {};
        res.questions.forEach((q) => {
          if (q.kind === 'oi_code') {
            const lang = q.languages?.[0] || 'cpp17';
            init[q.id] = {
              language: lang,
              code:
                q.starter_code?.[lang] ||
                '#include <iostream>\nusing namespace std;\n\nint main() {\n    return 0;\n}\n',
            };
            initStdins[q.id] = q.samples?.[0]?.input || '';
          } else {
            init[q.id] = { answers: {} };
          }
        });
        setAnswers(init);
        setStdins(initStdins);
      })
      .catch((err) => {
        if (active) setError(err instanceof ApiError ? err.message : '加载跳级测失败');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [nodeId]);

  const handleRunQuestionCode = async (problemId: string) => {
    if (runningId) return;
    const ans = answers[problemId];
    if (!ans) return;
    setRunningId(problemId);
    setRunErrors((prev) => ({ ...prev, [problemId]: '' }));
    try {
      const res = await api.runProblemCode(problemId, {
        language: String(ans.language || 'cpp17'),
        code: String(ans.code || ''),
        stdin: stdins[problemId] || '',
      });
      setRunOutputs((prev) => ({ ...prev, [problemId]: res }));
    } catch (err) {
      setRunErrors((prev) => ({
        ...prev,
        [problemId]: err instanceof ApiError ? err.message : '运行自测失败',
      }));
    } finally {
      setRunningId(null);
    }
  };

  const handleSubmit = async () => {
    if (!data || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.submitJumpTest(nodeId, answers);
      setResult(res);
      if (res.passed) {
        onPassed();
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '提交失败');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      data-testid="jump-test-modal"
      className="fixed inset-0 z-50 bg-slate-950/50 backdrop-blur-[1px] flex items-center justify-center p-4"
    >
      <div className="w-full max-w-4xl max-h-[90vh] rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-elevated flex flex-col overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2">
            <Zap className="w-4 h-4 text-amber-500" />
            <span className="text-sm font-bold text-slate-900 dark:text-white">
              跳级免修测试 · {nodeTitle}
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1 rounded-md text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
            aria-label="关闭"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          {loading ? (
            <PageLoader compact />
          ) : error ? (
            <div className="text-xs text-red-600 py-8 text-center">{error}</div>
          ) : result ? (
            <div className="py-6 text-center space-y-4">
              <div className="inline-flex items-center justify-center w-12 h-12 rounded-full bg-slate-100 dark:bg-slate-800">
                {result.passed ? (
                  <CheckCircle2 className="w-7 h-7 text-emerald-500" />
                ) : (
                  <XCircle className="w-7 h-7 text-amber-500" />
                )}
              </div>
              <div>
                <div className="text-lg font-bold text-slate-900 dark:text-white">
                  {result.passed ? '跳级通过，已为你解锁本节！' : '暂未达标，建议先完成前置课程精学'}
                </div>
                <div className="mt-1 text-sm text-slate-500 tabular-nums">
                  得分 {result.score} / {result.max_score}（正确率 {Math.round(result.accuracy)}% · 掌握度{' '}
                  {Math.round(result.mastery_score)}%）
                </div>
              </div>
              <button
                type="button"
                onClick={onClose}
                className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold"
              >
                {result.passed ? '进入本节学习' : '返回课程大纲'}
              </button>
            </div>
          ) : data && data.questions.length > 0 ? (
            data.questions.map((q, idx) => {
              const runOut = runOutputs[q.id];
              const runErr = runErrors[q.id];
              const isRunning = runningId === q.id;
              return (
                <div
                  key={q.id}
                  className="rounded-xl border border-slate-200 dark:border-slate-800 p-4 space-y-3"
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-900 dark:text-white">
                      {idx + 1}. {q.title}
                    </span>
                    <span className="font-mono text-slate-400">{q.pid}</span>
                  </div>

                  {q.kind === 'oi_code' ? (
                    <div className="space-y-3">
                      <Suspense fallback={<PageLoader compact />}>
                        <MarkdownRenderer
                          content={q.content_md}
                          className="text-sm"
                          enableSelectionAsk={false}
                        />
                      </Suspense>

                      {/* Sample I/O Cards */}
                      {q.samples && q.samples.length > 0 && (
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs font-mono">
                          {q.samples.slice(0, 2).map((s, sIdx) => {
                            const key = `${q.id}-${sIdx}`;
                            return (
                              <div
                                key={sIdx}
                                className="rounded-lg border border-slate-200 dark:border-slate-800 overflow-hidden"
                              >
                                <div className="px-2.5 py-1 bg-slate-50 dark:bg-slate-800/60 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between font-sans">
                                  <span className="text-[11px] font-semibold text-slate-500">
                                    样例 #{sIdx + 1}
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setStdins((prev) => ({ ...prev, [q.id]: s.input }));
                                      setCopiedKey(key);
                                      window.setTimeout(() => setCopiedKey(null), 1200);
                                    }}
                                    className="text-[11px] text-blue-600 dark:text-blue-400 hover:underline inline-flex items-center gap-1"
                                  >
                                    {copiedKey === key ? (
                                      <Check className="w-3 h-3" />
                                    ) : (
                                      <Copy className="w-3 h-3" />
                                    )}
                                    {copiedKey === key ? '已载入' : '载入自测'}
                                  </button>
                                </div>
                                <div className="grid grid-cols-2 divide-x divide-slate-200 dark:divide-slate-800">
                                  <pre className="p-2 bg-white dark:bg-slate-950 whitespace-pre-wrap overflow-x-auto">
                                    {s.input}
                                  </pre>
                                  <pre className="p-2 bg-white dark:bg-slate-950 whitespace-pre-wrap overflow-x-auto">
                                    {s.output}
                                  </pre>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      )}

                      {/* Language + Run Self-Test Toolbar */}
                      <div className="flex items-center justify-between gap-2">
                        <select
                          aria-label="跳级测编程语言"
                          value={String(answers[q.id]?.language || 'cpp17')}
                          onChange={(e) =>
                            setAnswers((prev) => ({
                              ...prev,
                              [q.id]: { ...(prev[q.id] || {}), language: e.target.value },
                            }))
                          }
                          className="h-7 px-2 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs font-mono"
                        >
                          {(q.languages && q.languages.length > 0
                            ? q.languages
                            : ['cpp17', 'cpp20', 'python3']
                          ).map((lang) => (
                            <option key={lang} value={lang}>
                              {lang}
                            </option>
                          ))}
                        </select>

                        <button
                          type="button"
                          data-testid={`jump-test-run-btn-${q.id}`}
                          disabled={isRunning}
                          onClick={() => void handleRunQuestionCode(q.id)}
                          className="h-7 px-3 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1 disabled:opacity-50"
                        >
                          <Play className="w-3 h-3" />
                          {isRunning ? '运行中...' : '运行自测'}
                        </button>
                      </div>

                      <div className="relative h-[220px] rounded-lg border border-slate-200 dark:border-slate-700 overflow-hidden">
                        <div className="absolute inset-0">
                          <Suspense fallback={<PageLoader compact />}>
                            <CodeEditor
                              value={String(answers[q.id]?.code || '')}
                              onChange={(v) =>
                                setAnswers((prev) => ({
                                  ...prev,
                                  [q.id]: { ...(prev[q.id] || {}), code: v },
                                }))
                              }
                              language={String(answers[q.id]?.language || 'cpp17')}
                              height="100%"
                              onRunShortcut={() => void handleRunQuestionCode(q.id)}
                            />
                          </Suspense>
                        </div>
                      </div>

                      {/* Self-test stdin & output + FriendlyErrorCard */}
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
                        <div>
                          <div className="text-[11px] text-slate-400 mb-1">自测输入 (stdin)</div>
                          <textarea
                            rows={3}
                            value={stdins[q.id] || ''}
                            onChange={(e) =>
                              setStdins((prev) => ({ ...prev, [q.id]: e.target.value }))
                            }
                            className="w-full rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-2 font-mono text-xs resize-none focus:outline-none focus:border-blue-500"
                          />
                        </div>
                        <div>
                          <div className="flex items-center justify-between text-[11px] text-slate-400 mb-1">
                            <span>运行输出</span>
                            {runOut && (
                              <span className="inline-flex items-center gap-1.5 tabular-nums">
                                <VerdictBadge verdict={runOut.status} />
                                <span>{runOut.time_ms}ms</span>
                              </span>
                            )}
                          </div>
                          <pre className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950 p-2 font-mono text-xs min-h-[66px] whitespace-pre-wrap overflow-auto">
                            {runErr
                              ? runErr
                              : runOut
                              ? runOut.compile_output ||
                                runOut.stderr ||
                                runOut.stdout ||
                                '(无输出)'
                              : '点击「运行自测」查看结果'}
                          </pre>
                        </div>
                      </div>

                      {runOut && runOut.status !== 'OK' && (
                        <FriendlyErrorCard
                          friendlyError={runOut.friendly_error}
                          verdict={runOut.status}
                          compileOutput={runOut.compile_output}
                          stderr={runOut.stderr}
                        />
                      )}
                    </div>
                  ) : (
                    <HydroObjectiveRenderer
                      markdown={q.content_md}
                      answers={(answers[q.id]?.answers as ObjectiveAnswers) || {}}
                      onChange={(next) =>
                        setAnswers((prev) => ({ ...prev, [q.id]: { answers: next } }))
                      }
                    />
                  )}
                </div>
              );
            })
          ) : (
            <div className="py-10 text-center text-sm text-slate-400">暂无跳级测题目</div>
          )}
        </div>

        {!loading && !result && data && data.questions.length > 0 && (
          <div className="px-5 py-3 border-t border-slate-200 dark:border-slate-800 flex items-center justify-between shrink-0">
            <span className="text-xs text-slate-400 tabular-nums">
              达标线 {data.pass_threshold}%
            </span>
            <button
              type="button"
              disabled={submitting}
              onClick={handleSubmit}
              className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold"
            >
              {submitting ? '评测中...' : '提交跳级测'}
            </button>
          </div>
        )}
      </div>
    </div>
  );
};

export default JumpTestModal;
