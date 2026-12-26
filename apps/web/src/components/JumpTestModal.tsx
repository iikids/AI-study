import React, { lazy, Suspense, useEffect, useState } from 'react';
import { CheckCircle2, X, XCircle, Zap } from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type { JumpTestStartResponse, JumpTestSubmitResponse } from '@/types/api';
import { HydroObjectiveRenderer, type ObjectiveAnswers } from '@/components/HydroObjectiveRenderer';
import { PageLoader } from '@/components/ui/PageLoader';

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
        res.questions.forEach((q) => {
          if (q.kind === 'oi_code') {
            init[q.id] = {
              language: q.languages?.[0] || 'cpp17',
              code: q.starter_code?.[q.languages?.[0] || 'cpp17'] || '',
            };
          } else {
            init[q.id] = { answers: {} };
          }
        });
        setAnswers(init);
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
    <div className="fixed inset-0 z-50 bg-slate-950/50 backdrop-blur-[1px] flex items-center justify-center p-4">
      <div className="w-full max-w-3xl max-h-[88vh] rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-elevated flex flex-col overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2">
            <Zap className="w-4 h-4 text-amber-500" />
            <span className="text-sm font-bold text-slate-900 dark:text-white">
              跳级挑战测 · {nodeTitle}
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
                  {result.passed ? '跳级通过，节点已点亮绿灯' : '未达标，建议先完成本节点精学'}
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
                返回路线图
              </button>
            </div>
          ) : data && data.questions.length > 0 ? (
            data.questions.map((q, idx) => (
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
                      <MarkdownRenderer content={q.content_md} className="text-sm" />
                    </Suspense>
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
                          />
                        </Suspense>
                      </div>
                    </div>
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
            ))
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
