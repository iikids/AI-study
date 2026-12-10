import React, { lazy, Suspense, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Clock, RotateCcw } from 'lucide-react';
import { api } from '@/lib/api';
import type { DiagnosticResponse, DiagnosticSubmitResponse } from '@/types/api';
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { HydroObjectiveRenderer, type ObjectiveAnswers } from '@/components/HydroObjectiveRenderer';
import { PageLoader } from '@/components/ui/PageLoader';

const MasteryRadarChart = lazy(() => import('@/components/MasteryRadarChart'));

function formatClock(seconds: number): string {
  const s = Math.max(0, seconds);
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(m).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
}

export const DiagnosticPage: React.FC = () => {
  const trackCode = useWorkspaceStore((s) => s.trackCode);
  const navigate = useNavigate();

  const [diagnostic, setDiagnostic] = useState<DiagnosticResponse | null>(null);
  const [answers, setAnswers] = useState<Record<string, ObjectiveAnswers>>({});
  const [result, setResult] = useState<DiagnosticSubmitResponse | null>(null);
  const [remainingSec, setRemainingSec] = useState(900);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadDiagnostic = async (code: string) => {
    setLoading(true);
    setError(null);
    setResult(null);
    setAnswers({});
    try {
      const res = await api.getDiagnostic(code);
      setDiagnostic(res);
      setRemainingSec((res.duration_minutes || 15) * 60);
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (trackCode) {
      loadDiagnostic(trackCode);
    }
  }, [trackCode]);

  useEffect(() => {
    if (!diagnostic || result) return;
    const id = window.setInterval(() => {
      setRemainingSec((s) => (s > 0 ? s - 1 : 0));
    }, 1000);
    return () => window.clearInterval(id);
  }, [diagnostic, result]);

  const handleSubmit = async () => {
    if (!diagnostic || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const fullAnswers: Record<string, ObjectiveAnswers> = {};
      diagnostic.questions.forEach((q) => {
        fullAnswers[q.problem_id] = answers[q.problem_id] || {};
      });
      const res = await api.submitDiagnostic(diagnostic.track.code, fullAnswers);
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : '提交失败');
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) return <PageLoader />;
  if (error || !diagnostic) {
    return (
      <div className="max-w-3xl mx-auto px-6 py-12 text-center text-sm text-slate-500">
        {error || '当前赛段暂无诊断题目'}
      </div>
    );
  }

  if (result) {
    return (
      <div className="max-w-4xl w-full mx-auto px-5 py-6 space-y-5">
        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-6 shadow-card">
          <div className="flex flex-wrap items-center justify-between gap-4 pb-5 border-b border-slate-100 dark:border-slate-800">
            <div>
              <div className="text-xs text-slate-400">{diagnostic.track.name}</div>
              <div className="mt-1 flex items-baseline gap-3">
                <span className="text-3xl font-bold text-slate-900 dark:text-white tabular-nums">
                  {result.score}
                  <span className="text-base font-normal text-slate-400">
                    {' '}
                    / {result.max_score}
                  </span>
                </span>
                <span className="text-sm font-medium text-blue-600 dark:text-blue-400 tabular-nums">
                  正确率 {Math.round(result.accuracy)}%
                </span>
              </div>
            </div>
            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={() => loadDiagnostic(diagnostic.track.code)}
                className="h-9 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 inline-flex items-center gap-1.5"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                重测
              </button>
              <button
                type="button"
                onClick={() =>
                  navigate(
                    result.recommended_start_node
                      ? `/map?node=${result.recommended_start_node.id}`
                      : '/'
                  )
                }
                className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                进入学习路径
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <div className="mt-5 grid grid-cols-1 md:grid-cols-2 gap-6 items-center">
            <Suspense fallback={<PageLoader compact />}>
              <MasteryRadarChart data={result.radar || []} height={260} />
            </Suspense>

            <div className="space-y-2.5">
              {result.recommended_start_node && (
                <div className="rounded-lg border border-blue-200 dark:border-blue-800 bg-blue-50/50 dark:bg-blue-950/30 px-3.5 py-2.5 flex items-center justify-between">
                  <div>
                    <div className="text-[11px] text-blue-600 dark:text-blue-400 font-medium">
                      推荐起跑节点
                    </div>
                    <div className="text-sm font-semibold text-slate-900 dark:text-white">
                      {result.recommended_start_node.title}
                    </div>
                  </div>
                  <span className="text-xs font-semibold text-blue-700 dark:text-blue-300 tabular-nums">
                    {Math.round(result.recommended_start_node.mastery_score)}%
                  </span>
                </div>
              )}

              <div className="divide-y divide-slate-100 dark:divide-slate-800 border border-slate-200/80 dark:border-slate-800 rounded-lg">
                {result.node_results.map((nr) => (
                  <div
                    key={nr.node_id}
                    className="px-3.5 py-2 flex items-center justify-between text-xs"
                  >
                    <span className="font-medium text-slate-700 dark:text-slate-200 truncate">
                      {nr.node_title}
                    </span>
                    <span className="tabular-nums text-slate-500">
                      {Math.round(nr.old_mastery)}% →{' '}
                      <strong className="text-slate-900 dark:text-white">
                        {Math.round(nr.new_mastery)}%
                      </strong>
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-4xl w-full mx-auto px-5 py-6 space-y-5">
      {/* Compact Sticky Header */}
      <div className="sticky top-14 z-20 rounded-xl bg-white/95 dark:bg-slate-900/95 backdrop-blur border border-slate-200 dark:border-slate-800 px-5 py-3 shadow-card flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <h1 className="text-sm font-semibold text-slate-900 dark:text-white truncate">
            {diagnostic.track.name} · 学情诊断
          </h1>
          <span className="text-xs text-slate-400 tabular-nums shrink-0">
            {diagnostic.questions.length} 题组
          </span>
        </div>

        <div className="flex items-center gap-3 shrink-0">
          <span className="inline-flex items-center gap-1.5 text-xs font-mono font-semibold text-slate-600 dark:text-slate-300 tabular-nums">
            <Clock className="w-3.5 h-3.5 text-slate-400" />
            {formatClock(remainingSec)}
          </span>
          <button
            type="button"
            disabled={submitting}
            onClick={handleSubmit}
            className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold transition-colors"
          >
            {submitting ? '评测中...' : '提交诊断'}
          </button>
        </div>
      </div>

      {diagnostic.questions.length === 0 ? (
        <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 py-14 text-center text-sm text-slate-400">
          当前赛段暂未配置诊断客观题
        </div>
      ) : (
        <div className="space-y-5">
          {diagnostic.questions.map((q, idx) => (
            <div
              key={q.problem_id}
              className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 p-5 shadow-card"
            >
              <div className="flex items-center justify-between pb-3 mb-4 border-b border-slate-100 dark:border-slate-800">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold px-2 py-0.5 rounded bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 tabular-nums">
                    {idx + 1}
                  </span>
                  <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                    {q.title}
                  </h2>
                </div>
                <span className="text-xs text-slate-400">{q.node_title}</span>
              </div>

              <HydroObjectiveRenderer
                markdown={q.content_md}
                answers={answers[q.problem_id] || {}}
                onChange={(next) =>
                  setAnswers((prev) => ({ ...prev, [q.problem_id]: next }))
                }
              />
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export default DiagnosticPage;
