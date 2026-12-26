import React, { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { AlertTriangle, Clock, Play, Send } from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CodeRunResponse,
  ExamReport,
  ExamStartResponse,
  ProblemDetail,
} from '@/types/api';
import { PageLoader } from '@/components/ui/PageLoader';
import { SplitPane } from '@/components/ui/SplitPane';
import { VerdictBadge } from '@/components/ui/StatusBadge';
import { HydroObjectiveRenderer, type ObjectiveAnswers } from '@/components/HydroObjectiveRenderer';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));
const CodeEditor = lazy(() => import('@/components/CodeEditor'));

function formatHms(seconds: number): string {
  const s = Math.max(0, seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return [h, m, rem].map((v) => String(v).padStart(2, '0')).join(':');
}

export const MockExamPage: React.FC = () => {
  const { examId } = useParams<{ examId: string }>();
  const navigate = useNavigate();

  const [session, setSession] = useState<ExamStartResponse | null>(null);
  const [report, setReport] = useState<ExamReport | null>(null);
  const [activeIdx, setActiveIdx] = useState(0);
  const [remainingSec, setRemainingSec] = useState(3600);
  const [focusLossCount, setFocusLossCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Answers per problemId matching POST /exams/{id}/submit shape
  const [answersMap, setAnswersMap] = useState<Record<string, Record<string, unknown>>>({});
  const [runOut, setRunOut] = useState<CodeRunResponse | null>(null);
  const [runningCode, setRunningCode] = useState(false);

  const submittedRef = useRef(false);
  const attemptIdRef = useRef<string | null>(null);
  const answersMapRef = useRef<Record<string, Record<string, unknown>>>({});
  const endsAtMsRef = useRef<number>(0);

  useEffect(() => {
    answersMapRef.current = answersMap;
  }, [answersMap]);

  const exitDesktopSafely = useCallback(() => {
    window.desktopExam?.exitExamMode().catch(() => {});
  }, []);

  // Start exam + enter Electron fullscreen lock
  useEffect(() => {
    if (!examId) return;
    let active = true;
    let unsubDesktop: (() => void) | undefined;

    setLoading(true);
    api
      .startExam(examId)
      .then(async (res) => {
        if (!active) return;
        setSession(res);
        attemptIdRef.current = res.attempt_id;

        const parsedEndsMs = new Date(res.ends_at).getTime();
        const fallbackEndsMs = Date.now() + res.duration_minutes * 60 * 1000;
        const effectiveEndsMs =
          Number.isFinite(parsedEndsMs) && parsedEndsMs > Date.now()
            ? parsedEndsMs
            : fallbackEndsMs;
        endsAtMsRef.current = effectiveEndsMs;
        setRemainingSec(Math.max(0, Math.ceil((effectiveEndsMs - Date.now()) / 1000)));

        // Pre-populate starter answers
        const initAnswers: Record<string, Record<string, unknown>> = {};
        res.problems.forEach((p) => {
          if (p.kind === 'oi_code') {
            const lang = p.languages?.[0] || 'cpp17';
            initAnswers[p.id] = {
              language: lang,
              code: p.starter_code?.[lang] || '#include <iostream>\nusing namespace std;\nint main() {\n    return 0;\n}\n',
            };
          } else if (p.kind === 'llm_prompt') {
            initAnswers[p.id] = {
              system_prompt: p.prompt_spec?.starter_system_prompt || '',
              user_prompt: p.prompt_spec?.starter_user_prompt || '{{input}}',
            };
          } else {
            initAnswers[p.id] = { answers: {} };
          }
        });
        setAnswersMap(initAnswers);

        if (window.desktopExam?.isDesktopApp) {
          await window.desktopExam.enterExamMode(res.attempt_id).catch(() => {});
          unsubDesktop = window.desktopExam.onFocusViolation((ev) => {
            if (submittedRef.current || !attemptIdRef.current) return;
            api
              .recordExamEvent(examId, {
                attempt_id: attemptIdRef.current,
                event_type: ev.type,
                detail: `desktop_${ev.type}`,
                timestamp: ev.timestamp,
              })
              .then((r) => setFocusLossCount(r.focus_loss_count))
              .catch(() => {});
          });
        }
      })
      .catch((err) => {
        if (active) setError(err instanceof ApiError ? err.message : '无法进入模考');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      unsubDesktop?.();
      exitDesktopSafely();
    };
  }, [examId, exitDesktopSafely]);

  // Web fallback focus-violation telemetry (when not inside Electron)
  useEffect(() => {
    if (!session || report || window.desktopExam?.isDesktopApp) return;

    const recordWebBlur = () => {
      if (submittedRef.current || !attemptIdRef.current || !examId) return;
      api
        .recordExamEvent(examId, {
          attempt_id: attemptIdRef.current,
          event_type: 'blur',
          detail: document.hidden ? 'tab_hidden' : 'window_blur',
          timestamp: new Date().toISOString(),
        })
        .then((r) => setFocusLossCount(r.focus_loss_count))
        .catch(() => {});
    };

    const onVis = () => {
      if (document.hidden) recordWebBlur();
    };

    document.addEventListener('visibilitychange', onVis);
    return () => {
      document.removeEventListener('visibilitychange', onVis);
    };
  }, [session, report, examId]);

  const handleSubmitExam = useCallback(async () => {
    if (!session || !examId || submittedRef.current) return;
    submittedRef.current = true;
    setSubmitting(true);
    setConfirmOpen(false);
    try {
      const res = await api.submitExam(examId, {
        attempt_id: session.attempt_id,
        answers: answersMapRef.current,
      });
      exitDesktopSafely();
      setReport(res);
    } catch (err) {
      submittedRef.current = false;
      setError(err instanceof ApiError ? err.message : '交卷失败');
    } finally {
      setSubmitting(false);
    }
  }, [session, examId, exitDesktopSafely]);

  // Wall-clock countdown tick (never resets on typing, no side-effects inside state updater)
  useEffect(() => {
    if (!session || report) return;
    const id = window.setInterval(() => {
      const nextSec = Math.max(0, Math.ceil((endsAtMsRef.current - Date.now()) / 1000));
      setRemainingSec(nextSec);
      if (nextSec <= 0) {
        window.clearInterval(id);
        void handleSubmitExam();
      }
    }, 1000);
    return () => window.clearInterval(id);
  }, [session, report, handleSubmitExam]);

  if (loading) return <PageLoader />;
  if (error || !session) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center gap-4 text-sm text-slate-500">
        <span>{error || '模考加载失败'}</span>
        <button
          type="button"
          onClick={() => navigate('/student/exam')}
          className="px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-semibold"
        >
          返回模考列表
        </button>
      </div>
    );
  }

  // Post-Exam Diagnostic Report
  if (report) {
    return (
      <div className="min-h-screen bg-[var(--surface-canvas)] py-8 px-5">
        <div className="max-w-4xl mx-auto space-y-5">
          <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-6 shadow-card">
            <div className="flex flex-wrap items-center justify-between gap-4 pb-5 border-b border-slate-100 dark:border-slate-800">
              <div>
                <div className="flex items-center gap-2 text-xs text-slate-400">
                  <span>{report.exam_title}</span>
                  {report.exam_level_label && (
                    <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-medium">
                      {report.exam_level_label}
                    </span>
                  )}
                </div>
                <div className="mt-1 flex flex-wrap items-baseline gap-3">
                  <span className="text-3xl font-bold text-slate-900 dark:text-white tabular-nums">
                    {report.score}
                    <span className="text-base font-normal text-slate-400">
                      {' '}
                      / {report.max_score}
                    </span>
                  </span>
                  <span className="text-sm font-semibold text-blue-600 tabular-nums">
                    {Math.round(report.accuracy)}%
                  </span>
                  {report.evaluation_badge && (
                    <span className="px-2.5 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 text-xs font-bold">
                      {report.evaluation_badge}
                    </span>
                  )}
                </div>
                {(report.evaluation_summary ||
                  (report.pass_line != null && report.award_line != null)) && (
                  <div className="mt-1.5 text-xs text-slate-500 dark:text-slate-400 tabular-nums">
                    {report.evaluation_summary ||
                      `合格线 ${report.pass_line} 分 · 优秀/一等参考线 ${report.award_line} 分`}
                  </div>
                )}
              </div>
              <div className="flex items-center gap-4 text-xs text-slate-500 tabular-nums">
                <span>用时 {formatHms(report.duration_seconds)}</span>
                <span
                  className={
                    report.focus_loss_count > 0 ? 'text-red-600 font-semibold' : ''
                  }
                >
                  切屏 {report.focus_loss_count} 次
                </span>
                <Link
                  to="/student/exam"
                  className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold inline-flex items-center"
                >
                  返回列表
                </Link>
              </div>
            </div>

            {/* Per-problem breakdown */}
            <div className="mt-5 space-y-2">
              <h3 className="text-xs font-semibold text-slate-500">题目得分明细</h3>
              <div className="divide-y divide-slate-100 dark:divide-slate-800 border border-slate-200/80 dark:border-slate-800 rounded-lg">
                {report.item_results.map((item) => (
                  <div
                    key={item.problem_id}
                    className="px-4 py-2.5 flex items-center justify-between text-xs"
                  >
                    <Link
                      to={`/student/problems/${item.problem_id}`}
                      className="font-medium text-slate-800 dark:text-slate-100 hover:text-blue-600"
                    >
                      {item.title}
                    </Link>
                    <div className="flex items-center gap-3">
                      <VerdictBadge verdict={item.verdict} />
                      <span className="font-semibold tabular-nums">
                        {item.score}/{item.max_score}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Per-node breakdown */}
            {report.node_breakdown && report.node_breakdown.length > 0 && (
              <div className="mt-5 space-y-2">
                <h3 className="text-xs font-semibold text-slate-500">知识点失分归因</h3>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  {report.node_breakdown.map((nb) => (
                    <Link
                      key={nb.node_id}
                      to={`/student/learn?node=${encodeURIComponent(nb.node_id)}`}
                      className="rounded-lg border border-slate-200 dark:border-slate-800 hover:border-blue-500 px-3.5 py-2.5 flex items-center justify-between text-xs transition-colors"
                    >
                      <span className="font-medium text-slate-700 dark:text-slate-200 truncate">
                        {nb.node_title}
                      </span>
                      <span className="tabular-nums text-slate-500 shrink-0 ml-2">
                        {nb.score}/{nb.max_score} · 掌握 {Math.round(nb.mastery_after)}%
                      </span>
                    </Link>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  const currentProblem: ProblemDetail | undefined = session.problems[activeIdx];
  const currentAns = currentProblem ? answersMap[currentProblem.id] || {} : {};

  const updateCurrentAns = (patch: Record<string, unknown>) => {
    if (!currentProblem) return;
    setAnswersMap((prev) => ({
      ...prev,
      [currentProblem.id]: { ...(prev[currentProblem.id] || {}), ...patch },
    }));
  };

  const handleExamCodeRun = async () => {
    if (!currentProblem) return;
    setRunningCode(true);
    try {
      const res = await api.runProblemCode(currentProblem.id, {
        language: String(currentAns.language || 'cpp17'),
        code: String(currentAns.code || ''),
        stdin: currentProblem.samples?.[0]?.input || '',
      });
      setRunOut(res);
    } finally {
      setRunningCode(false);
    }
  };

  return (
    <div className="h-screen flex flex-col bg-[var(--surface-canvas)] overflow-hidden">
      {/* Standalone Exam Top Bar (No navigation links, No AI Tutor!) */}
      <header className="h-12 shrink-0 border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-4 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <span className="text-sm font-bold text-slate-900 dark:text-white truncate">
            {session.title}
          </span>
          <div className="flex items-center gap-1">
            {session.problems.map((p, idx) => (
              <button
                key={p.id}
                type="button"
                onClick={() => {
                  setActiveIdx(idx);
                  setRunOut(null);
                }}
                className={`h-7 min-w-[28px] px-2 rounded-md text-xs font-semibold tabular-nums transition-colors ${
                  idx === activeIdx
                    ? 'bg-blue-600 text-white'
                    : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200'
                }`}
              >
                {idx + 1}
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-3 shrink-0">
          {focusLossCount > 0 && (
            <span className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-red-50 dark:bg-red-950/60 text-red-700 dark:text-red-300 text-xs font-semibold tabular-nums">
              <AlertTriangle className="w-3.5 h-3.5" />
              切屏 {focusLossCount}
            </span>
          )}
          <span
            className={`inline-flex items-center gap-1.5 font-mono text-sm font-bold tabular-nums ${
              remainingSec < 300 ? 'text-red-600' : 'text-slate-800 dark:text-slate-100'
            }`}
          >
            <Clock className="w-4 h-4 text-slate-400" />
            {formatHms(remainingSec)}
          </span>
          <button
            type="button"
            disabled={submitting}
            onClick={() => setConfirmOpen(true)}
            className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1.5"
          >
            <Send className="w-3.5 h-3.5" />
            交卷
          </button>
        </div>
      </header>

      {/* Active Exam Problem Workspace */}
      <div className="flex-1 min-h-0 overflow-hidden">
        {!currentProblem ? null : currentProblem.kind === 'oi_code' ? (
          <SplitPane
            initialLeftPercent={42}
            left={
              <div className="h-full overflow-y-auto bg-white dark:bg-slate-900 p-5 space-y-4">
                <h2 className="text-base font-bold text-slate-900 dark:text-white">
                  {activeIdx + 1}. {currentProblem.title}
                </h2>
                <Suspense fallback={<PageLoader compact />}>
                  <MarkdownRenderer content={currentProblem.content_md} />
                </Suspense>
                {currentProblem.samples?.map((s, idx) => (
                  <div
                    key={idx}
                    className="rounded-lg border border-slate-200 dark:border-slate-800 grid grid-cols-2 divide-x divide-slate-200 dark:divide-slate-800 text-xs font-mono"
                  >
                    <pre className="p-2.5 whitespace-pre-wrap">{s.input}</pre>
                    <pre className="p-2.5 whitespace-pre-wrap">{s.output}</pre>
                  </div>
                ))}
              </div>
            }
            right={
              <div className="h-full flex flex-col bg-white dark:bg-slate-900">
                <div className="h-10 px-3 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between shrink-0">
                  <select
                    value={String(currentAns.language || 'cpp17')}
                    onChange={(e) => updateCurrentAns({ language: e.target.value })}
                    className="h-7 px-2 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs font-mono"
                  >
                    {(currentProblem.languages || ['cpp17', 'python3']).map((l) => (
                      <option key={l} value={l}>
                        {l}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={runningCode}
                    onClick={handleExamCodeRun}
                    className="h-7 px-3 rounded border border-slate-200 dark:border-slate-700 text-xs font-medium inline-flex items-center gap-1"
                  >
                    <Play className="w-3 h-3" />
                    {runningCode ? '运行中' : '运行样例'}
                  </button>
                </div>
                <div className="relative flex-1 min-h-0">
                  <div className="absolute inset-0">
                    <Suspense fallback={<PageLoader compact />}>
                      <CodeEditor
                        value={String(currentAns.code || '')}
                        onChange={(v) => updateCurrentAns({ code: v })}
                        language={String(currentAns.language || 'cpp17')}
                        height="100%"
                      />
                    </Suspense>
                  </div>
                </div>
                {runOut && (
                  <div className="h-32 shrink-0 border-t border-slate-200 dark:border-slate-800 p-2.5 overflow-auto bg-slate-50 dark:bg-slate-950 text-xs font-mono">
                    <div className="mb-1 flex items-center gap-2">
                      <VerdictBadge verdict={runOut.status} />
                      <span className="text-slate-400">{runOut.time_ms}ms</span>
                    </div>
                    <pre className="whitespace-pre-wrap">
                      {runOut.compile_output || runOut.stderr || runOut.stdout || '(无输出)'}
                    </pre>
                  </div>
                )}
              </div>
            }
          />
        ) : currentProblem.kind === 'llm_prompt' ? (
          <SplitPane
            initialLeftPercent={44}
            left={
              <div className="h-full overflow-y-auto bg-white dark:bg-slate-900 p-5 space-y-4">
                <h2 className="text-base font-bold text-slate-900 dark:text-white">
                  {activeIdx + 1}. {currentProblem.title}
                </h2>
                <Suspense fallback={<PageLoader compact />}>
                  <MarkdownRenderer content={currentProblem.content_md} />
                </Suspense>
              </div>
            }
            right={
              <div className="h-full overflow-y-auto bg-white dark:bg-slate-900 p-5 space-y-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-500 mb-1">
                    System Prompt
                  </label>
                  <textarea
                    rows={8}
                    value={String(currentAns.system_prompt || '')}
                    onChange={(e) => updateCurrentAns({ system_prompt: e.target.value })}
                    className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 text-xs font-mono focus:outline-none focus:border-blue-500"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-500 mb-1">
                    User Prompt
                  </label>
                  <textarea
                    rows={5}
                    value={String(currentAns.user_prompt || '')}
                    onChange={(e) => updateCurrentAns({ user_prompt: e.target.value })}
                    className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 p-3 text-xs font-mono focus:outline-none focus:border-blue-500"
                  />
                </div>
              </div>
            }
          />
        ) : (
          <div className="h-full overflow-y-auto">
            <div className="max-w-4xl mx-auto p-6">
              <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-6 shadow-card space-y-4">
                <h2 className="text-base font-bold text-slate-900 dark:text-white pb-3 border-b border-slate-100 dark:border-slate-800">
                  {activeIdx + 1}. {currentProblem.title}
                </h2>
                <HydroObjectiveRenderer
                  markdown={currentProblem.content_md}
                  answers={(currentAns.answers as ObjectiveAnswers) || {}}
                  onChange={(next) => updateCurrentAns({ answers: next })}
                />
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Confirm Submit Modal */}
      {confirmOpen && (
        <div className="fixed inset-0 z-50 bg-slate-950/50 flex items-center justify-center p-4">
          <div className="w-full max-w-sm rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-5 shadow-elevated space-y-4">
            <div className="text-sm font-semibold text-slate-900 dark:text-white">
              确认交卷？
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmOpen(false)}
                className="px-3.5 py-1.5 text-xs font-medium rounded-lg border border-slate-200 dark:border-slate-700"
              >
                继续作答
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={handleSubmitExam}
                className="px-4 py-1.5 text-xs font-semibold rounded-lg bg-blue-600 hover:bg-blue-700 text-white"
              >
                {submitting ? '判卷中...' : '确认交卷'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default MockExamPage;
