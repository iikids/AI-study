import React, { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowRight,
  Check,
  CheckCircle2,
  Clock,
  Code2,
  Copy,
  FileText,
  Play,
  RotateCcw,
  Save,
  Send,
  X,
  XCircle,
  Zap,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CodeRunResponse,
  DiagnosticCodingProblem,
  DiagnosticFinishReport,
  DiagnosticObjectiveItem,
  DiagnosticPresetCode,
  DiagnosticPresetsResponse,
  DiagnosticSessionDetail,
  DiagnosticSubmitCodeResponse,
  QuickPlacementHistoryItem,
  QuickPlacementResponse,
} from '@/types/api';
import { highlightCppLine } from '@/lib/cppHighlight';
import { PageLoader } from '@/components/ui/PageLoader';
import { SplitPane } from '@/components/ui/SplitPane';
import { VerdictBadge } from '@/components/ui/StatusBadge';
import { FriendlyErrorCard } from '@/components/FriendlyErrorCard';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));
const CodeEditor = lazy(() => import('@/components/CodeEditor'));
const MasteryRadarChart = lazy(() => import('@/components/MasteryRadarChart'));

const DEFAULT_CPP = `#include <iostream>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    return 0;
}
`;

const DEFAULT_PY = `import sys

def main():
    data = sys.stdin.read().split()
    pass

if __name__ == "__main__":
    main()
`;

function formatTimer(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) {
    return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
  }
  return `${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
}

function normalizeObjectiveOptions(
  item: DiagnosticObjectiveItem
): Array<{ key: string; text: string }> {
  if (item.options && item.options.length > 0) return item.options;
  if (item.choices && item.choices.length > 0) {
    return item.choices.map((raw, idx) => {
      const m = raw.trim().match(/^([A-Z])(?:\s*[.、:：)\]]\s*|\s+)(.*)$/);
      if (m) return { key: m[1], text: m[2].trim() };
      return { key: String.fromCharCode(65 + idx), text: raw.trim() };
    });
  }
  return [];
}

function getDiagnosticDraftKey(sessionId: string): string {
  return `oj_diagnostic_draft_${sessionId}`;
}

type ActiveSelection =
  | { kind: 'objective'; index: number }
  | { kind: 'coding'; index: number };

export const StudentTestPage: React.FC = () => {
  const navigate = useNavigate();

  const [presetsData, setPresetsData] = useState<DiagnosticPresetsResponse | null>(null);
  const [loadingPresets, setLoadingPresets] = useState(true);
  const [startingPreset, setStartingPreset] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Active diagnostic session
  const [session, setSession] = useState<DiagnosticSessionDetail | null>(null);
  const [selection, setSelection] = useState<ActiveSelection>({ kind: 'objective', index: 0 });
  const [objectiveAnswers, setObjectiveAnswers] = useState<Record<string, string | string[]>>({});
  const objectiveAnswersRef = useRef<Record<string, string | string[]>>({});

  // Wall-clock countdown refs (never freeze when typing!)
  const endsAtMsRef = useRef<number>(0);
  const submittedOnceRef = useRef<boolean>(false);
  const [remainingSec, setRemainingSec] = useState<number>(0);

  // Per-coding-problem workspace drafts & live run/judge results
  const [codeDrafts, setCodeDrafts] = useState<
    Record<string, { language: string; code: string; stdin: string }>
  >({});
  const [bottomTab, setBottomTab] = useState<'run' | 'judge'>('run');
  const [runningCode, setRunningCode] = useState(false);
  const [submittingCode, setSubmittingCode] = useState(false);
  const [runOutputs, setRunOutputs] = useState<Record<string, CodeRunResponse>>({});
  const [judgeOutputs, setJudgeOutputs] = useState<
    Record<string, DiagnosticSubmitCodeResponse['submission']>
  >({});
  const [codeError, setCodeError] = useState<string | null>(null);
  const [copiedSampleIdx, setCopiedSampleIdx] = useState<number | null>(null);

  // Finish & Report state
  const [finishing, setFinishing] = useState(false);
  const [confirmFinishOpen, setConfirmFinishOpen] = useState(false);
  const [report, setReport] = useState<DiagnosticFinishReport | null>(null);
  const [showObjDetail, setShowObjDetail] = useState(false);
  const [draftSavedAt, setDraftSavedAt] = useState<string | null>(null);
  const initialDraftsRef = useRef<Record<string, string>>({});
  const codeDraftsRef = useRef<
    Record<string, { language: string; code: string; stdin: string }>
  >({});

  // V7 10-Minute Adaptive Quick Placement Modal state
  const [qpOpen, setQpOpen] = useState(false);
  const [qpLoading, setQpLoading] = useState(false);
  const [qpError, setQpError] = useState<string | null>(null);
  const [qpData, setQpData] = useState<QuickPlacementResponse | null>(null);
  const [qpHistory, setQpHistory] = useState<QuickPlacementHistoryItem[]>([]);

  const loadPresets = useCallback(async () => {
    setLoadingPresets(true);
    setError(null);
    try {
      const res = await api.getDiagnosticPresets();
      setPresetsData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载测评配置失败');
    } finally {
      setLoadingPresets(false);
    }
  }, []);

  useEffect(() => {
    loadPresets();
  }, [loadPresets]);

  useEffect(() => {
    objectiveAnswersRef.current = objectiveAnswers;
  }, [objectiveAnswers]);

  useEffect(() => {
    codeDraftsRef.current = codeDrafts;
  }, [codeDrafts]);

  // V7 3-second localStorage draft auto-save for diagnostic sessions
  useEffect(() => {
    if (!session || session.status === 'submitted' || report) return;
    const key = getDiagnosticDraftKey(session.id);
    const saveDraft = () => {
      if (submittedOnceRef.current) return;
      try {
        window.localStorage.setItem(
          key,
          JSON.stringify({
            objectiveAnswers: objectiveAnswersRef.current,
            codeDrafts: codeDraftsRef.current,
          })
        );
        const now = new Date();
        setDraftSavedAt(
          `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(
            2,
            '0'
          )}:${String(now.getSeconds()).padStart(2, '0')}`
        );
      } catch {
        // ignore quota errors
      }
    };
    const timer = window.setInterval(saveDraft, 3000);
    window.addEventListener('beforeunload', saveDraft);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('beforeunload', saveDraft);
    };
  }, [session, report]);

  const hydrateSession = useCallback((sess: DiagnosticSessionDetail) => {
    setSession(sess);
    setReport(sess.report || null);
    setError(null);
    setCodeError(null);
    submittedOnceRef.current = sess.status === 'submitted';

    let savedAns = sess.saved_objective_answers || {};
    const drafts: Record<string, { language: string; code: string; stdin: string }> = {};
    const initialMap: Record<string, string> = {};
    for (const cp of sess.coding_problems || []) {
      const langs = cp.languages && cp.languages.length > 0 ? cp.languages : ['cpp17', 'python3'];
      const lang = langs.includes('cpp17') ? 'cpp17' : langs[0];
      const starter = cp.starter_code?.[lang] || (lang.startsWith('py') ? DEFAULT_PY : DEFAULT_CPP);
      drafts[cp.id] = {
        language: lang,
        code: starter,
        stdin: cp.samples?.[0]?.input || '',
      };
      initialMap[cp.id] = starter;
    }

    // Restore localStorage drafts cleanly if refreshing mid-diagnostic
    if (sess.status !== 'submitted') {
      try {
        const raw = window.localStorage.getItem(getDiagnosticDraftKey(sess.id));
        if (raw) {
          const parsed = JSON.parse(raw) as {
            objectiveAnswers?: Record<string, string | string[]>;
            codeDrafts?: Record<string, { language: string; code: string; stdin: string }>;
          };
          if (parsed?.objectiveAnswers) {
            savedAns = { ...savedAns, ...parsed.objectiveAnswers };
          }
          if (parsed?.codeDrafts) {
            for (const pid of Object.keys(drafts)) {
              if (parsed.codeDrafts[pid]) {
                drafts[pid] = { ...drafts[pid], ...parsed.codeDrafts[pid] };
              }
            }
          }
        }
      } catch {
        // ignore malformed draft
      }
    }

    setObjectiveAnswers(savedAns);
    objectiveAnswersRef.current = savedAns;
    initialDraftsRef.current = initialMap;
    setCodeDrafts(drafts);
    codeDraftsRef.current = drafts;
    setConfirmFinishOpen(false);
    setRunOutputs({});
    setJudgeOutputs({});

    if ((sess.objective_items || []).length > 0) {
      setSelection({ kind: 'objective', index: 0 });
    } else if ((sess.coding_problems || []).length > 0) {
      setSelection({ kind: 'coding', index: 0 });
    }

    const parsedEnd = Date.parse(sess.ends_at);
    endsAtMsRef.current = Number.isFinite(parsedEnd)
      ? parsedEnd
      : Date.now() + sess.duration_minutes * 60 * 1000;
    setRemainingSec(Math.max(0, Math.floor((endsAtMsRef.current - Date.now()) / 1000)));
  }, []);

  const handleStartPreset = async (preset: DiagnosticPresetCode) => {
    setStartingPreset(preset);
    setError(null);
    try {
      const sess = await api.startDiagnosticSession({ preset, resume: false });
      hydrateSession(sess);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '启动测评失败');
    } finally {
      setStartingPreset(null);
    }
  };

  const handleOpenSession = async (sessionId: string) => {
    setStartingPreset(sessionId);
    setError(null);
    try {
      const sess = await api.getDiagnosticSession(sessionId);
      hydrateSession(sess);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载测评记录失败');
    } finally {
      setStartingPreset(null);
    }
  };

  const handleFinishSession = useCallback(
    async (autoSubmitDrafts = false) => {
      if (!session || submittedOnceRef.current) return;
      submittedOnceRef.current = true;
      setConfirmFinishOpen(false);
      setFinishing(true);
      setError(null);
      try {
        // When timer expires, auto-submit any modified unsubmitted coding drafts so student work is never lost
        if (autoSubmitDrafts) {
          for (const cp of session.coding_problems || []) {
            if (cp.best_verdict) continue;
            const draft = codeDraftsRef.current[cp.id];
            const orig = (initialDraftsRef.current[cp.id] || '').trim();
            if (draft && draft.code.trim() && draft.code.trim() !== orig) {
              await api
                .submitDiagnosticCode(session.id, {
                  problem_id: cp.id,
                  language: draft.language,
                  code: draft.code,
                })
                .catch(() => {});
            }
          }
        }
        const res = await api.finishDiagnosticSession(session.id, objectiveAnswersRef.current);
        try {
          window.localStorage.removeItem(getDiagnosticDraftKey(session.id));
        } catch {
          // ignore
        }
        setReport(res);
        setSession((prev) => (prev ? { ...prev, status: 'submitted', report: res } : prev));
      } catch (err) {
        submittedOnceRef.current = false;
        setError(err instanceof ApiError ? err.message : '交卷评分失败');
      } finally {
        setFinishing(false);
      }
    },
    [session]
  );

  // Stable wall-clock timer (independent of keystrokes/objectiveAnswers)
  useEffect(() => {
    if (!session || session.status === 'submitted' || report) return;
    const id = window.setInterval(() => {
      const left = Math.max(0, Math.floor((endsAtMsRef.current - Date.now()) / 1000));
      setRemainingSec(left);
      if (left <= 0 && !submittedOnceRef.current) {
        void handleFinishSession(true);
      }
    }, 1000);
    return () => window.clearInterval(id);
  }, [session, report, handleFinishSession]);

  const normalizeQuickPlacement = (
    raw: QuickPlacementResponse,
    fallbackHistory: QuickPlacementHistoryItem[] = []
  ): QuickPlacementResponse => {
    const status: 'in_progress' | 'completed' =
      raw.status ?? (raw.completed ? 'completed' : 'in_progress');
    const rawQ = raw.current_question ?? raw.question ?? null;
    const parsedPhase =
      typeof rawQ?.phase === 'number'
        ? rawQ.phase
        : typeof rawQ?.phase_hint === 'number'
        ? rawQ.phase_hint
        : typeof rawQ?.phase_hint === 'string'
        ? Number.parseInt(rawQ.phase_hint.replace(/[^\d]/g, ''), 10) || 0
        : 0;
    const normalizedQ = rawQ
      ? {
          ...rawQ,
          id: rawQ.id || rawQ.question_id || '',
          difficulty_tier: rawQ.difficulty_tier ?? rawQ.tier ?? 1,
          phase: parsedPhase,
          options: (rawQ.options || []).map((opt, idx) => {
            if (typeof opt === 'string') {
              const m = (opt as string).trim().match(/^([A-Z])(?:\s*[.、:：)\]]\s*|\s+)(.*)$/);
              return m
                ? { key: m[1], text: m[2].trim() }
                : { key: String.fromCharCode(65 + idx), text: (opt as string).trim() };
            }
            return opt;
          }),
        }
      : null;
    const totalQuestions = raw.total_questions ?? raw.total_steps ?? 5;
    const questionIndex =
      raw.question_index ?? (typeof raw.step === 'number' ? Math.max(0, raw.step - 1) : fallbackHistory.length);
    return {
      ...raw,
      status,
      total_questions: totalQuestions,
      question_index: questionIndex,
      current_question: normalizedQ,
      estimated_phase: raw.estimated_phase ?? raw.recommended_phase ?? 0,
      recommended_route: raw.recommended_route || '/student/learn',
      history: raw.history || fallbackHistory,
    };
  };

  const handleStartQuickPlacement = async () => {
    setQpOpen(true);
    setQpLoading(true);
    setQpError(null);
    setQpData(null);
    setQpHistory([]);
    try {
      const res = normalizeQuickPlacement(await api.quickPlacement({ action: 'start' }), []);
      setQpData(res);
      setQpHistory(res.history || []);
    } catch (err) {
      setQpError(err instanceof ApiError ? err.message : '启动快速摸底失败');
    } finally {
      setQpLoading(false);
    }
  };

  const handleAnswerQuickPlacement = async (questionId: string, answer: string) => {
    if (qpLoading) return;
    const nextHistory = [...qpHistory, { question_id: questionId, answer }];
    setQpLoading(true);
    setQpError(null);
    try {
      const res = normalizeQuickPlacement(
        await api.quickPlacement({ action: 'answer', history: nextHistory }),
        nextHistory
      );
      setQpData(res);
      setQpHistory(res.history || nextHistory);
    } catch (err) {
      setQpError(err instanceof ApiError ? err.message : '提交答案失败');
    } finally {
      setQpLoading(false);
    }
  };

  const handleRunCode = async (prob: DiagnosticCodingProblem) => {
    if (!session || runningCode) return;
    const draft = codeDrafts[prob.id];
    if (!draft) return;
    setRunningCode(true);
    setCodeError(null);
    setBottomTab('run');
    try {
      const res = await api.runDiagnosticCode(session.id, {
        problem_id: prob.id,
        language: draft.language,
        code: draft.code,
        stdin: draft.stdin,
      });
      setRunOutputs((prev) => ({ ...prev, [prob.id]: res }));
    } catch (err) {
      setCodeError(err instanceof ApiError ? err.message : '自测运行失败');
    } finally {
      setRunningCode(false);
    }
  };

  const handleSubmitCode = async (prob: DiagnosticCodingProblem) => {
    if (!session || submittingCode) return;
    const draft = codeDrafts[prob.id];
    if (!draft) return;
    setSubmittingCode(true);
    setCodeError(null);
    setBottomTab('judge');
    try {
      const res = await api.submitDiagnosticCode(session.id, {
        problem_id: prob.id,
        language: draft.language,
        code: draft.code,
      });
      setJudgeOutputs((prev) => ({ ...prev, [prob.id]: res.submission }));
      setSession((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          coding_score: res.coding_score,
          coding_max_score: res.coding_max_score,
          coding_problems: prev.coding_problems.map((cp) =>
            cp.id === prob.id
              ? {
                  ...cp,
                  best_verdict: res.session_problem_status.best_verdict,
                  best_raw_score: res.session_problem_status.best_raw_score,
                  best_scaled_score: res.session_problem_status.best_scaled_score,
                  last_submission_id: res.session_problem_status.last_submission_id,
                }
              : cp
          ),
        };
      });
    } catch (err) {
      setCodeError(err instanceof ApiError ? err.message : '提交判题失败');
    } finally {
      setSubmittingCode(false);
    }
  };

  const exitToLobby = () => {
    setSession(null);
    setReport(null);
    setShowObjDetail(false);
    void loadPresets();
  };

  // =========================================================================
  // VIEW 3: Post-Finish Mixed Diagnostic Report
  // =========================================================================
  if (report) {
    return (
      <div className="w-full max-w-[1520px] mx-auto px-6 xl:px-8 py-6 space-y-5">
        {/* Header & Score Summary */}
        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-6">
          <div className="flex flex-wrap items-center justify-between gap-4 pb-5 border-b border-slate-100 dark:border-slate-800">
            <div>
              <div className="text-xs font-semibold text-blue-600 dark:text-blue-400">
                {report.preset_name} · 综合测评报告
              </div>
              <h1 className="text-xl font-bold text-slate-900 dark:text-white mt-1">
                {report.stage_label}
              </h1>
            </div>
            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={exitToLobby}
                className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 inline-flex items-center gap-1.5"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                返回测评列表
              </button>
              <button
                type="button"
                onClick={() =>
                  navigate(
                    report.recommended_start_node?.id
                      ? `/student/learn?node=${encodeURIComponent(report.recommended_start_node.id)}`
                      : '/student/learn'
                  )
                }
                className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                开始薄弱点精学
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 pt-5">
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-4">
              <div className="text-xs text-slate-400">综合总分</div>
              <div className="text-2xl font-bold font-mono text-slate-900 dark:text-white tabular-nums mt-1">
                {report.total_score}
                <span className="text-sm font-normal text-slate-400"> / {report.max_score}</span>
              </div>
            </div>
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-4">
              <div className="text-xs text-slate-400">客观理论得分</div>
              <div className="text-2xl font-bold font-mono text-blue-600 dark:text-blue-400 tabular-nums mt-1">
                {report.objective_score}
                <span className="text-sm font-normal text-slate-400">
                  {' '}
                  / {report.objective_max_score}
                </span>
              </div>
            </div>
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-4">
              <div className="text-xs text-slate-400">C++ 上机编程得分</div>
              <div className="text-2xl font-bold font-mono text-emerald-600 dark:text-emerald-400 tabular-nums mt-1">
                {report.coding_score}
                <span className="text-sm font-normal text-slate-400">
                  {' '}
                  / {report.coding_max_score}
                </span>
              </div>
            </div>
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-4">
              <div className="text-xs text-slate-400">最新 OI Rating</div>
              <div className="text-2xl font-bold font-mono text-slate-900 dark:text-white tabular-nums mt-1">
                {report.oi_rating}
              </div>
            </div>
          </div>

          {report.exempted_nodes_count && report.exempted_nodes_count > 0 ? (
            <div className="mt-4 rounded-xl bg-emerald-50/80 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900 px-4 py-2.5 text-xs font-semibold text-emerald-700 dark:text-emerald-300 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span>
                定级完成：已为你自动免修跳过 {report.exempted_nodes_count} 个已掌握知识点
                {report.exempted_phases && report.exempted_phases.length > 0
                  ? `（覆盖 ${report.exempted_phases.map((p) => `P${p}`).join('、')}）`
                  : ''}
              </span>
            </div>
          ) : null}
        </div>

        {/* Radar + Coding Results */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-5">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white mb-2">
              五维能力更新
            </h2>
            <Suspense fallback={<PageLoader compact />}>
              <MasteryRadarChart data={report.radar_5dim || []} height={260} />
            </Suspense>
          </div>

          <div className="lg:col-span-7 space-y-4">
            {/* Coding Problem Verdicts */}
            <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
              <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 text-sm font-bold text-slate-900 dark:text-white">
                上机编程判分明细
              </div>
              <div className="divide-y divide-slate-100 dark:divide-slate-800">
                {(report.coding_results || []).map((cr) => (
                  <div
                    key={cr.problem_id}
                    className="px-5 py-3 flex items-center justify-between gap-3 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="font-semibold text-slate-900 dark:text-white truncate">
                        <span className="font-mono text-slate-400 mr-1.5">{cr.pid}</span>
                        {cr.title}
                      </div>
                      <div className="text-slate-400 mt-0.5">{cr.node_title}</div>
                    </div>
                    <div className="flex items-center gap-2.5 shrink-0 tabular-nums">
                      <VerdictBadge verdict={cr.verdict || 'UNSUBMITTED'} />
                      <span className="font-mono font-bold text-slate-800 dark:text-slate-100">
                        {cr.scaled_score} / {cr.session_points}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Updated 68-Node Mastery */}
            <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
              <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 text-sm font-bold text-slate-900 dark:text-white">
                知识点掌握度变化
              </div>
              <div className="divide-y divide-slate-100 dark:divide-slate-800 max-h-60 overflow-y-auto">
                {(report.updated_nodes || []).map((n) => (
                  <div
                    key={n.node_id}
                    className="px-5 py-2.5 flex items-center justify-between text-xs gap-3"
                  >
                    <span className="font-medium text-slate-800 dark:text-slate-200 truncate">
                      {n.node_title}
                    </span>
                    <div className="flex items-center gap-2 font-mono tabular-nums shrink-0">
                      <span className="text-slate-400">{Math.round(n.old_mastery)}%</span>
                      <span className="text-slate-300">→</span>
                      <span
                        className={`font-bold ${
                          n.new_mastery >= 80
                            ? 'text-emerald-600'
                            : n.new_mastery >= 60
                            ? 'text-amber-600'
                            : 'text-red-500'
                        }`}
                      >
                        {Math.round(n.new_mastery)}%
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* Collapsible Objective Breakdown */}
        {report.objective_results && report.objective_results.length > 0 && (
          <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
            <button
              type="button"
              onClick={() => setShowObjDetail((v) => !v)}
              className="w-full px-5 py-3.5 flex items-center justify-between text-sm font-bold text-slate-900 dark:text-white hover:bg-slate-50/70 dark:hover:bg-slate-800/40"
            >
              <span>客观理论逐题核对 ({report.objective_results.length} 题)</span>
              <span className="text-xs font-medium text-blue-600">
                {showObjDetail ? '收起' : '展开详情'}
              </span>
            </button>
            {showObjDetail && (
              <div className="divide-y divide-slate-100 dark:divide-slate-800 border-t border-slate-100 dark:border-slate-800">
                {report.objective_results.map((item, idx) => (
                  <div key={item.item_id} className="px-5 py-3 text-xs space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 font-semibold text-slate-800 dark:text-slate-100">
                        {item.correct ? (
                          <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                        ) : (
                          <XCircle className="w-4 h-4 text-red-500 shrink-0" />
                        )}
                        <span>
                          第 {idx + 1} 题 · {item.node_title}
                        </span>
                      </div>
                      <span className="font-mono tabular-nums text-slate-500">
                        {item.earned} / {item.points} 分
                      </span>
                    </div>
                    <div className="pl-6 flex flex-wrap gap-4 text-slate-500 dark:text-slate-400">
                      <span>
                        你的作答：
                        <strong className="text-slate-800 dark:text-slate-200">
                          {Array.isArray(item.user_answer)
                            ? item.user_answer.join(', ') || '未作答'
                            : item.user_answer || '未作答'}
                        </strong>
                      </span>
                      <span>
                        标准答案：
                        <strong className="text-emerald-600 dark:text-emerald-400">
                          {Array.isArray(item.correct_answer)
                            ? item.correct_answer.join(', ')
                            : item.correct_answer}
                        </strong>
                      </span>
                    </div>
                    {item.explanation && (
                      <div className="pl-6 text-slate-500 dark:text-slate-400 leading-relaxed">
                        {item.explanation}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    );
  }

  // =========================================================================
  // VIEW 2: Active Mixed Objective + C++ Coding Diagnostic Room
  // =========================================================================
  if (session) {
    const objItems = session.objective_items || [];
    const codeProbs = session.coding_problems || [];
    const answeredObjCount = objItems.filter((it) => {
      const v = objectiveAnswers[it.item_id];
      return Array.isArray(v) ? v.length > 0 : Boolean(v && String(v).trim());
    }).length;
    const unansweredObjCount = Math.max(0, objItems.length - answeredObjCount);
    const unsubmittedCodingProblems = codeProbs.filter((cp) => !cp.best_verdict);
    const editedUnsubmittedCoding = unsubmittedCodingProblems.filter((cp) => {
      const cur = (codeDrafts[cp.id]?.code || '').trim();
      const orig = (initialDraftsRef.current[cp.id] || '').trim();
      return cur.length > 0 && cur !== orig;
    });

    const currentObj =
      selection.kind === 'objective' ? objItems[selection.index] : undefined;
    const currentCode =
      selection.kind === 'coding' ? codeProbs[selection.index] : undefined;
    const currentDraft = currentCode ? codeDrafts[currentCode.id] : undefined;
    const currentRun = currentCode ? runOutputs[currentCode.id] : undefined;
    const currentJudge = currentCode ? judgeOutputs[currentCode.id] : undefined;

    return (
      <div className="w-full h-[calc(100vh-3.5rem)] flex flex-col overflow-hidden bg-[var(--surface-canvas)]">
        {/* Slim Active Diagnostic Top Bar */}
        <div className="h-12 shrink-0 px-4 border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <span className="text-sm font-bold text-slate-900 dark:text-white truncate">
              {session.preset_name}
            </span>
            <span className="text-xs text-slate-500 dark:text-slate-400 tabular-nums hidden sm:inline">
              客观 {answeredObjCount}/{objItems.length} · 编程 {session.coding_score}/
              {session.coding_max_score} 分
            </span>
          </div>

          <div className="flex items-center gap-3 shrink-0">
            {draftSavedAt && (
              <span
                data-testid="diagnostic-draft-saved-indicator"
                className="hidden md:inline-flex items-center gap-1 text-[11px] text-slate-400 tabular-nums"
              >
                <Save className="w-3 h-3 text-emerald-500" />
                草稿已存 {draftSavedAt}
              </span>
            )}
            <div
              className={`h-8 px-3 rounded-lg font-mono text-xs font-bold tabular-nums inline-flex items-center gap-1.5 ${
                remainingSec <= 300
                  ? 'bg-red-50 text-red-600 dark:bg-red-950/60 dark:text-red-400'
                  : 'bg-slate-100 text-slate-800 dark:bg-slate-800 dark:text-slate-100'
              }`}
            >
              <Clock className="w-3.5 h-3.5" />
              {formatTimer(remainingSec)}
            </div>

            <button
              type="button"
              data-testid="diagnostic-finish-btn"
              disabled={finishing}
              onClick={() => setConfirmFinishOpen(true)}
              className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1.5"
            >
              <Send className="w-3.5 h-3.5" />
              {finishing ? '评分中...' : '交卷评分'}
            </button>
          </div>
        </div>

        {error && (
          <div className="px-4 py-2 bg-red-50 dark:bg-red-950/50 text-xs text-red-600 dark:text-red-400 border-b border-red-200 dark:border-red-900">
            {error}
          </div>
        )}

        {/* Main Split: Left Question Navigator | Right Workspace */}
        <div className="flex-1 flex min-h-0 overflow-hidden">
          {/* Left Navigator: Objective Section + Coding Section */}
          <aside className="w-60 shrink-0 border-r border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-y-auto p-3.5 space-y-5">
            {/* Section 1: 客观理论区 */}
            {objItems.length > 0 && (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between text-xs font-bold text-slate-800 dark:text-slate-100">
                  <span className="inline-flex items-center gap-1.5">
                    <FileText className="w-3.5 h-3.5 text-blue-600" />
                    客观理论区
                  </span>
                  <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                    {session.objective_max_score}分
                  </span>
                </div>
                <div className="grid grid-cols-5 gap-1.5">
                  {objItems.map((it, idx) => {
                    const active =
                      selection.kind === 'objective' && selection.index === idx;
                    const v = objectiveAnswers[it.item_id];
                    const answered = Array.isArray(v)
                      ? v.length > 0
                      : Boolean(v && String(v).trim());
                    return (
                      <button
                        key={it.item_id}
                        type="button"
                        onClick={() => setSelection({ kind: 'objective', index: idx })}
                        className={`h-8 rounded-lg text-xs font-mono font-semibold transition-all ${
                          active
                            ? 'bg-blue-600 text-white shadow-sm'
                            : answered
                            ? 'bg-emerald-50 text-emerald-700 border border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800'
                            : 'bg-slate-50 text-slate-600 border border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700 hover:border-blue-400'
                        }`}
                      >
                        {idx + 1}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Section 2: 上机编程区 */}
            {codeProbs.length > 0 && (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between text-xs font-bold text-slate-800 dark:text-slate-100">
                  <span className="inline-flex items-center gap-1.5">
                    <Code2 className="w-3.5 h-3.5 text-emerald-600" />
                    上机编程区
                  </span>
                  <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                    {session.coding_max_score}分
                  </span>
                </div>
                <div className="space-y-1.5">
                  {codeProbs.map((cp, idx) => {
                    const active =
                      selection.kind === 'coding' && selection.index === idx;
                    return (
                      <button
                        key={cp.id}
                        type="button"
                        onClick={() => setSelection({ kind: 'coding', index: idx })}
                        className={`w-full text-left px-3 py-2.5 rounded-xl border transition-all space-y-1 ${
                          active
                            ? 'border-blue-600 bg-blue-50/70 dark:bg-blue-950/40'
                            : 'border-slate-200 dark:border-slate-800 hover:border-blue-400'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-1.5">
                          <span className="text-xs font-bold text-slate-900 dark:text-white truncate">
                            T{idx + 1} · {cp.title}
                          </span>
                        </div>
                        <div className="flex items-center justify-between text-[11px] tabular-nums">
                          <span className="text-slate-400">{cp.session_points} 分</span>
                          {cp.best_verdict ? (
                            <span className="inline-flex items-center gap-1.5">
                              <VerdictBadge verdict={cp.best_verdict} />
                              <span className="font-mono font-semibold text-slate-700 dark:text-slate-200">
                                {cp.best_scaled_score}
                              </span>
                            </span>
                          ) : (
                            <span className="text-slate-400">未提交</span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </aside>

          {/* Right Area: Active Objective Question OR Coding IDE */}
          <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
            {currentObj ? (
              <div className="flex-1 overflow-y-auto p-6">
                <div className="max-w-5xl mx-auto space-y-5">
                  <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-6 space-y-5">
                    <div className="flex items-center justify-between gap-2 pb-3 border-b border-slate-100 dark:border-slate-800">
                      <div className="flex items-center gap-2 text-xs">
                        <span className="px-2 py-0.5 rounded bg-blue-600 text-white font-mono font-bold">
                          客观题 {selection.index + 1} / {objItems.length}
                        </span>
                        <span className="text-slate-500 dark:text-slate-400">
                          {currentObj.node_title}
                        </span>
                      </div>
                      <span className="text-xs font-mono font-semibold text-slate-500 tabular-nums">
                        {currentObj.points} 分
                      </span>
                    </div>

                    <Suspense fallback={<PageLoader compact />}>
                      <MarkdownRenderer content={currentObj.prompt_md} />
                    </Suspense>

                    {/* Answer Controls */}
                    {currentObj.type === 'input' || currentObj.type === 'blank' ? (
                      <input
                        type="text"
                        value={
                          typeof objectiveAnswers[currentObj.item_id] === 'string'
                            ? (objectiveAnswers[currentObj.item_id] as string)
                            : ''
                        }
                        onChange={(e) =>
                          setObjectiveAnswers((prev) => ({
                            ...prev,
                            [currentObj.item_id]: e.target.value,
                          }))
                        }
                        placeholder="输入答案"
                        className="w-full max-w-md h-10 px-3.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-sm focus:outline-none focus:border-blue-500"
                      />
                    ) : (
                      <div className="space-y-2.5">
                        {normalizeObjectiveOptions(currentObj).map((opt) => {
                          const isMulti =
                            currentObj.type === 'multi' ||
                            currentObj.type === 'multiselect';
                          const val = objectiveAnswers[currentObj.item_id];
                          const selected = isMulti
                            ? Array.isArray(val) && val.includes(opt.key)
                            : val === opt.key;

                          const toggle = () => {
                            if (isMulti) {
                              const curr = Array.isArray(val) ? val : [];
                              const next = curr.includes(opt.key)
                                ? curr.filter((k) => k !== opt.key)
                                : [...curr, opt.key].sort();
                              setObjectiveAnswers((prev) => ({
                                ...prev,
                                [currentObj.item_id]: next,
                              }));
                            } else {
                              setObjectiveAnswers((prev) => ({
                                ...prev,
                                [currentObj.item_id]: opt.key,
                              }));
                            }
                          };

                          return (
                            <button
                              key={opt.key}
                              type="button"
                              onClick={toggle}
                              className={`w-full text-left px-4 py-3 rounded-xl border flex items-start gap-3 transition-all ${
                                selected
                                  ? 'border-blue-600 bg-blue-50/70 dark:bg-blue-950/40'
                                  : 'border-slate-200 dark:border-slate-700 hover:border-blue-400'
                              }`}
                            >
                              <span
                                className={`w-6 h-6 rounded-md flex items-center justify-center text-xs font-bold shrink-0 ${
                                  selected
                                    ? 'bg-blue-600 text-white'
                                    : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
                                }`}
                              >
                                {opt.key}
                              </span>
                              <div className="flex-1 text-sm text-slate-800 dark:text-slate-100 leading-relaxed pt-0.5">
                                <Suspense fallback={<span>{opt.text}</span>}>
                                  <MarkdownRenderer
                                    content={opt.text}
                                    className="academic-prose-inline"
                                  />
                                </Suspense>
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    )}

                    {/* Prev / Next Navigation */}
                    <div className="pt-4 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between">
                      <button
                        type="button"
                        disabled={selection.index === 0}
                        onClick={() =>
                          setSelection({
                            kind: 'objective',
                            index: Math.max(0, selection.index - 1),
                          })
                        }
                        className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200 disabled:opacity-40"
                      >
                        上一题
                      </button>

                      {selection.index < objItems.length - 1 ? (
                        <button
                          type="button"
                          onClick={() =>
                            setSelection({
                              kind: 'objective',
                              index: selection.index + 1,
                            })
                          }
                          className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1"
                        >
                          下一题
                          <ArrowRight className="w-3.5 h-3.5" />
                        </button>
                      ) : codeProbs.length > 0 ? (
                        <button
                          type="button"
                          onClick={() => setSelection({ kind: 'coding', index: 0 })}
                          className="h-9 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1"
                        >
                          进入上机编程区
                          <ArrowRight className="w-3.5 h-3.5" />
                        </button>
                      ) : null}
                    </div>
                  </div>
                </div>
              </div>
            ) : currentCode && currentDraft ? (
              <div className="flex-1 min-h-0">
                <SplitPane
                  initialLeftPercent={44}
                  minLeftPercent={28}
                  maxLeftPercent={62}
                  left={
                    <div className="h-full overflow-y-auto p-5 bg-white dark:bg-slate-900 space-y-4">
                      <div className="pb-3 border-b border-slate-100 dark:border-slate-800 space-y-1.5">
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <span className="font-mono text-slate-400">
                            T{selection.index + 1} · {currentCode.pid}
                          </span>
                          <span className="font-mono font-semibold text-emerald-600 dark:text-emerald-400">
                            本题满分 {currentCode.session_points} 分
                          </span>
                        </div>
                        <h2 className="text-base font-bold text-slate-900 dark:text-white">
                          {currentCode.title}
                        </h2>
                        <div className="flex flex-wrap items-center gap-3 text-[11px] font-mono text-slate-400">
                          <span>时间 {currentCode.time_limit_ms}ms</span>
                          <span>内存 {currentCode.memory_limit_mb}MB</span>
                          <span>{currentCode.node_title}</span>
                        </div>
                      </div>

                      <Suspense fallback={<PageLoader compact />}>
                        <MarkdownRenderer content={currentCode.content_md} />
                      </Suspense>

                      {currentCode.samples && currentCode.samples.length > 0 && (
                        <div className="space-y-2.5 pt-2">
                          {currentCode.samples.map((s, sIdx) => (
                            <div
                              key={sIdx}
                              className="rounded-xl border border-slate-200 dark:border-slate-800 overflow-hidden text-xs font-mono"
                            >
                              <div className="px-3 py-1.5 bg-slate-50 dark:bg-slate-800/60 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between">
                                <span className="font-sans font-semibold text-slate-600 dark:text-slate-300">
                                  样例 {sIdx + 1}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setCodeDrafts((prev) => ({
                                      ...prev,
                                      [currentCode.id]: {
                                        ...prev[currentCode.id],
                                        stdin: s.input,
                                      },
                                    }));
                                    navigator.clipboard?.writeText(s.input).catch(() => {});
                                    setCopiedSampleIdx(sIdx);
                                    setTimeout(() => setCopiedSampleIdx(null), 1200);
                                  }}
                                  className="text-[11px] font-sans text-blue-600 hover:underline inline-flex items-center gap-1"
                                >
                                  {copiedSampleIdx === sIdx ? (
                                    <Check className="w-3 h-3" />
                                  ) : (
                                    <Copy className="w-3 h-3" />
                                  )}
                                  {copiedSampleIdx === sIdx ? '已填入输入' : '填入自测'}
                                </button>
                              </div>
                              <div className="grid grid-cols-2 divide-x divide-slate-200 dark:divide-slate-800">
                                <div className="p-2.5 bg-white dark:bg-slate-950">
                                  <div className="text-[10px] text-slate-400 mb-1">输入</div>
                                  <pre className="whitespace-pre-wrap">{s.input}</pre>
                                </div>
                                <div className="p-2.5 bg-white dark:bg-slate-950">
                                  <div className="text-[10px] text-slate-400 mb-1">输出</div>
                                  <pre className="whitespace-pre-wrap">{s.output}</pre>
                                </div>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  }
                  right={
                    <div className="h-full flex flex-col bg-white dark:bg-slate-950 overflow-hidden">
                      {/* IDE Action Bar */}
                      <div className="h-11 shrink-0 px-3 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2 bg-slate-50/70 dark:bg-slate-900">
                        <select
                          aria-label="编程语言"
                          value={currentDraft.language}
                          onChange={(e) => {
                            const nextLang = e.target.value;
                            const starter =
                              currentCode.starter_code?.[nextLang] ||
                              (nextLang.startsWith('py') ? DEFAULT_PY : DEFAULT_CPP);
                            setCodeDrafts((prev) => ({
                              ...prev,
                              [currentCode.id]: {
                                ...prev[currentCode.id],
                                language: nextLang,
                                code: prev[currentCode.id]?.code || starter,
                              },
                            }));
                          }}
                          className="h-7 px-2 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs font-mono text-slate-700 dark:text-slate-200"
                        >
                          {(currentCode.languages && currentCode.languages.length > 0
                            ? currentCode.languages
                            : ['cpp17', 'cpp20', 'python3']
                          ).map((lang) => (
                            <option key={lang} value={lang}>
                              {lang}
                            </option>
                          ))}
                        </select>

                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            disabled={runningCode}
                            onClick={() => void handleRunCode(currentCode)}
                            className="h-7 px-3 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1 disabled:opacity-50"
                          >
                            <Play className="w-3 h-3" />
                            {runningCode ? '运行中' : '运行自测'}
                          </button>
                          <button
                            type="button"
                            disabled={submittingCode}
                            onClick={() => void handleSubmitCode(currentCode)}
                            className="h-7 px-3.5 rounded-md bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1 disabled:opacity-50"
                          >
                            <Send className="w-3 h-3" />
                            {submittingCode ? '判题中...' : '提交判题'}
                          </button>
                        </div>
                      </div>

                      {/* Full-Height Monaco Editor (strict relative flex-1 -> absolute inset-0) */}
                      <div className="relative flex-1 min-h-[200px]">
                        <div className="absolute inset-0">
                          <Suspense fallback={<PageLoader compact />}>
                            <CodeEditor
                              value={currentDraft.code}
                              onChange={(val) =>
                                setCodeDrafts((prev) => ({
                                  ...prev,
                                  [currentCode.id]: {
                                    ...prev[currentCode.id],
                                    code: val,
                                  },
                                }))
                              }
                              language={currentDraft.language}
                              height="100%"
                              onRunShortcut={() => void handleRunCode(currentCode)}
                              onSubmitShortcut={() => void handleSubmitCode(currentCode)}
                            />
                          </Suspense>
                        </div>
                      </div>

                      {/* Bottom Run / Judge Output Drawer */}
                      <div className="h-44 shrink-0 border-t border-slate-200 dark:border-slate-800 flex flex-col bg-slate-50/70 dark:bg-slate-900">
                        <div className="h-8 px-3 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs">
                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => setBottomTab('run')}
                              className={`px-2.5 py-1 rounded font-semibold ${
                                bottomTab === 'run'
                                  ? 'bg-white dark:bg-slate-800 text-blue-600 shadow-sm'
                                  : 'text-slate-500'
                              }`}
                            >
                              自测输入输出
                            </button>
                            <button
                              type="button"
                              onClick={() => setBottomTab('judge')}
                              className={`px-2.5 py-1 rounded font-semibold ${
                                bottomTab === 'judge'
                                  ? 'bg-white dark:bg-slate-800 text-blue-600 shadow-sm'
                                  : 'text-slate-500'
                              }`}
                            >
                              真机判题结果
                            </button>
                          </div>
                          {codeError && (
                            <span className="text-red-600 truncate max-w-[260px]">
                              {codeError}
                            </span>
                          )}
                        </div>

                        <div className="flex-1 overflow-y-auto p-3 text-xs">
                          {bottomTab === 'run' ? (
                            <div className="grid grid-cols-2 gap-3 h-full">
                              <div className="flex flex-col">
                                <span className="text-[11px] text-slate-400 mb-1">stdin</span>
                                <textarea
                                  value={currentDraft.stdin}
                                  onChange={(e) =>
                                    setCodeDrafts((prev) => ({
                                      ...prev,
                                      [currentCode.id]: {
                                        ...prev[currentCode.id],
                                        stdin: e.target.value,
                                      },
                                    }))
                                  }
                                  className="flex-1 w-full font-mono rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 p-2 resize-none focus:outline-none focus:border-blue-500"
                                />
                              </div>
                              <div className="flex flex-col">
                                <div className="flex items-center justify-between text-[11px] text-slate-400 mb-1">
                                  <span>输出</span>
                                  {currentRun && (
                                    <span className="inline-flex items-center gap-2 tabular-nums">
                                      <VerdictBadge verdict={currentRun.status} />
                                      <span>{currentRun.time_ms}ms</span>
                                    </span>
                                  )}
                                </div>
                                <pre className="flex-1 font-mono rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 p-2 whitespace-pre-wrap overflow-y-auto">
                                  {currentRun
                                    ? currentRun.compile_output ||
                                      currentRun.stderr ||
                                      currentRun.stdout ||
                                      '(无输出)'
                                    : '点击「运行自测」查看输出'}
                                </pre>
                                {currentRun && currentRun.status !== 'OK' && (
                                  <div className="mt-1.5">
                                    <FriendlyErrorCard
                                      friendlyError={currentRun.friendly_error}
                                      verdict={currentRun.status}
                                      compileOutput={currentRun.compile_output}
                                      stderr={currentRun.stderr}
                                    />
                                  </div>
                                )}
                              </div>
                            </div>
                          ) : currentJudge ? (
                            <div className="space-y-2">
                              <div className="flex items-center justify-between">
                                <div className="flex items-center gap-2">
                                  <VerdictBadge verdict={currentJudge.verdict} />
                                  <span className="font-mono font-bold text-slate-900 dark:text-white tabular-nums">
                                    {currentJudge.score} / {currentJudge.max_score} 分
                                  </span>
                                  <span className="text-slate-400 font-mono tabular-nums">
                                    {currentJudge.time_ms}ms ·{' '}
                                    {Math.round(currentJudge.memory_kb / 1024)}MB
                                  </span>
                                </div>
                                {currentJudge.details?.summary && (
                                  <span className="text-slate-500">
                                    {currentJudge.details.summary}
                                  </span>
                                )}
                              </div>
                              {currentJudge.verdict !== 'AC' && (
                                <FriendlyErrorCard
                                  friendlyError={currentJudge.friendly_error}
                                  verdict={currentJudge.verdict}
                                  compileOutput={currentJudge.compile_output}
                                />
                              )}
                              {currentJudge.compile_output && (
                                <pre className="p-2 rounded bg-red-50 dark:bg-red-950/40 text-red-600 dark:text-red-300 font-mono whitespace-pre-wrap">
                                  {currentJudge.compile_output}
                                </pre>
                              )}
                              {currentJudge.details?.cases &&
                                currentJudge.details.cases.length > 0 && (
                                  <div className="flex flex-wrap gap-1.5">
                                    {currentJudge.details.cases.map((tc) => (
                                      <span
                                        key={tc.id}
                                        className="px-2 py-1 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-[11px] inline-flex items-center gap-1.5"
                                      >
                                        <span className="text-slate-400">#{tc.id}</span>
                                        <VerdictBadge verdict={tc.verdict} />
                                        <span className="text-slate-500">{tc.time_ms}ms</span>
                                      </span>
                                    ))}
                                  </div>
                                )}
                            </div>
                          ) : (
                            <div className="h-full flex items-center justify-center text-slate-400">
                              点击「提交判题」由真机评测测试点得分
                            </div>
                          )}
                        </div>
                      </div>
                    </div>
                  }
                />
              </div>
            ) : null}
          </div>
        </div>

        {/* Anti-Loss Submit Confirmation Modal */}
        {confirmFinishOpen && (
          <div
            data-testid="diagnostic-confirm-modal"
            className="fixed inset-0 z-50 bg-slate-950/50 backdrop-blur-[1px] flex items-center justify-center p-4"
            onClick={() => setConfirmFinishOpen(false)}
          >
            <div
              className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-elevated p-5 space-y-4"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="text-sm font-bold text-slate-900 dark:text-white">
                确认交卷评分？
              </div>

              <div className="space-y-2 text-xs text-slate-600 dark:text-slate-300">
                <div>
                  客观题已答{' '}
                  <strong className="font-mono text-slate-900 dark:text-white">
                    {answeredObjCount} / {objItems.length}
                  </strong>{' '}
                  题
                  {unansweredObjCount > 0 && (
                    <span className="text-amber-600 dark:text-amber-400 font-semibold ml-1.5">
                      （还有 {unansweredObjCount} 题未答）
                    </span>
                  )}
                </div>

                {codeProbs.length > 0 && (
                  <div>
                    编程题已提交判题{' '}
                    <strong className="font-mono text-slate-900 dark:text-white">
                      {codeProbs.length - unsubmittedCodingProblems.length} / {codeProbs.length}
                    </strong>{' '}
                    题
                  </div>
                )}

                {editedUnsubmittedCoding.length > 0 && (
                  <div className="rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 px-3.5 py-2.5 text-amber-800 dark:text-amber-200 leading-relaxed">
                    检测到{' '}
                    <strong>
                      {editedUnsubmittedCoding.map((p) => p.title).join('、')}
                    </strong>{' '}
                    已编写代码但尚未点击「提交判题」。请先回到编程区点击「提交判题」，否则未提交的草稿不计分。
                  </div>
                )}
              </div>

              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setConfirmFinishOpen(false)}
                  className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200"
                >
                  返回检查
                </button>
                <button
                  type="button"
                  data-testid="diagnostic-confirm-submit-btn"
                  disabled={finishing}
                  onClick={() => void handleFinishSession()}
                  className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold"
                >
                  {finishing ? '评分中...' : '确认交卷'}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    );
  }

  // =========================================================================
  // VIEW 1: Diagnostic Presets Lobby (45 / 90 / 120 / 30 min)
  // =========================================================================
  if (loadingPresets) return <PageLoader />;

  return (
    <div className="w-full max-w-[1520px] mx-auto px-6 xl:px-8 py-6 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-lg font-bold text-slate-900 dark:text-white">
          综合能力测评（客观理论 + C++ 复赛编程）
        </h1>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            data-testid="quick-placement-btn"
            onClick={() => void handleStartQuickPlacement()}
            className="h-8 px-3.5 rounded-lg bg-blue-50 dark:bg-blue-950/60 border border-blue-200 dark:border-blue-800 hover:border-blue-500 text-xs font-semibold text-blue-700 dark:text-sky-300 inline-flex items-center gap-1.5 transition-colors"
          >
            <Zap className="w-3.5 h-3.5 text-amber-500" />
            10 分钟智能快速摸底
          </button>
          <button
            type="button"
            onClick={() => {
              const firstNode =
                presetsData?.zero_basis_entry?.node_id ||
                presetsData?.zero_basis_entry?.node_code ||
                'p0_01_computer_env';
              navigate(`/student/learn?node=${encodeURIComponent(firstNode)}`);
            }}
            className="h-8 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-500 text-xs font-medium text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5 transition-colors"
          >
            零基础？直接从第 1 节开始学
            <ArrowRight className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
          </button>
        </div>
      </div>

      {error && (
        <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-4 py-2.5 rounded-xl">
          {error}
        </div>
      )}

      {/* Active Unfinished Session Resume Bar */}
      {presetsData?.active_session && (
        <div className="rounded-xl bg-blue-50/80 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-800 px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-xs">
            <Clock className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            <span className="font-bold text-slate-900 dark:text-white">
              进行中的测评：{presetsData.active_session.preset_name}
            </span>
            <span className="text-slate-500 dark:text-slate-400 tabular-nums">
              {presetsData.active_session.duration_minutes} 分钟
            </span>
          </div>
          <button
            type="button"
            disabled={startingPreset !== null}
            onClick={() => void handleOpenSession(presetsData.active_session!.id)}
            className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
          >
            继续作答
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Realistic Duration Presets (supports beginner_45, csp_j_90, csp_s_120, noip_150, provincial_180, unit_30) */}
      <div
        className={`grid grid-cols-1 md:grid-cols-2 ${
          (presetsData?.presets?.length || 0) > 4 ? 'xl:grid-cols-3' : ''
        } gap-4`}
      >
        {(presetsData?.presets || []).map((preset) => {
          const isRecommended = presetsData?.recommended_preset === preset.code;
          const busy = startingPreset === preset.code;
          return (
            <div
              key={preset.code}
              className={`rounded-2xl bg-white dark:bg-slate-900 border p-5 shadow-card flex flex-col justify-between gap-4 transition-all ${
                isRecommended
                  ? 'border-blue-500 ring-1 ring-blue-500/20'
                  : 'border-slate-200/80 dark:border-slate-800'
              }`}
            >
              <div className="space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <h2 className="text-base font-bold text-slate-900 dark:text-white">
                      {preset.name}
                    </h2>
                    {isRecommended && (
                      <span className="px-2 py-0.5 rounded bg-blue-600 text-white text-[11px] font-semibold">
                        推荐
                      </span>
                    )}
                  </div>
                  <span className="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 text-xs font-mono font-bold text-slate-800 dark:text-slate-100 tabular-nums">
                    {preset.duration_minutes} 分钟
                  </span>
                </div>

                <div className="text-xs text-slate-500 dark:text-slate-400">
                  {preset.audience}
                </div>

                <div className="flex flex-wrap items-center gap-2 pt-1 text-xs">
                  <span className="px-2.5 py-1 rounded-lg bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-blue-300 font-medium tabular-nums">
                    客观题 {preset.objective_count} 道 ({preset.objective_max_score}分)
                  </span>
                  <span className="px-2.5 py-1 rounded-lg bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 font-medium tabular-nums">
                    C++ 上机 {preset.coding_count} 题 ({preset.coding_max_score}分)
                  </span>
                </div>
              </div>

              <div className="pt-3 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between">
                <span className="text-[11px] text-slate-400">{preset.description}</span>
                <button
                  type="button"
                  disabled={startingPreset !== null}
                  onClick={() => void handleStartPreset(preset.code)}
                  className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1.5 shrink-0 ml-3"
                >
                  <Play className="w-3.5 h-3.5" />
                  {busy ? '生成试卷...' : '开始测评'}
                </button>
              </div>
            </div>
          );
        })}
      </div>

      {/* Recent Submitted Diagnostic Sessions */}
      {presetsData?.recent_sessions && presetsData.recent_sessions.length > 0 && (
        <section className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 text-sm font-bold text-slate-900 dark:text-white">
            历史测评记录
          </div>
          <div className="divide-y divide-slate-100 dark:divide-slate-800">
            {presetsData.recent_sessions.map((s) => (
              <div
                key={s.id}
                className="px-5 py-3 flex flex-wrap items-center justify-between gap-3 text-xs hover:bg-slate-50/70 dark:hover:bg-slate-800/30"
              >
                <div className="space-y-0.5">
                  <div className="font-semibold text-slate-900 dark:text-white">
                    {s.preset_name}
                  </div>
                  <div className="text-slate-400 tabular-nums">
                    {new Date(s.submitted_at || s.started_at).toLocaleString('zh-CN')}
                  </div>
                </div>
                <div className="flex items-center gap-4 tabular-nums">
                  <span className="text-slate-500">
                    客观 {s.objective_score}
                    {s.objective_max_score ? `/${s.objective_max_score}` : '分'}
                  </span>
                  <span className="text-slate-500">
                    编程 {s.coding_score}
                    {s.coding_max_score ? `/${s.coding_max_score}` : '分'}
                  </span>
                  <span className="font-mono font-bold text-slate-900 dark:text-white">
                    {s.total_score}/{s.max_score}
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleOpenSession(s.id)}
                    className="text-blue-600 dark:text-blue-400 font-semibold hover:underline"
                  >
                    查看报告
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* V7 10-Minute Adaptive Quick Placement Modal */}
      {qpOpen && (
        <div
          data-testid="quick-placement-modal"
          className="fixed inset-0 z-50 bg-slate-950/50 backdrop-blur-[1px] flex items-center justify-center p-4"
          onClick={() => setQpOpen(false)}
        >
          <div
            className="w-full max-w-2xl max-h-[88vh] rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 shadow-2xl flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-3.5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between shrink-0">
              <div className="flex items-center gap-2">
                <Zap className="w-4 h-4 text-amber-500" />
                <span className="text-sm font-bold text-slate-900 dark:text-white">
                  10 分钟智能快速摸底
                </span>
                {qpData?.status === 'in_progress' && (
                  <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[11px] font-mono text-slate-600 dark:text-slate-300 tabular-nums">
                    第 {(qpData.question_index ?? 0) + 1} / {qpData.total_questions} 题
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={() => setQpOpen(false)}
                className="p-1 rounded-md text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800"
                aria-label="关闭快速摸底"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-4">
              {qpLoading && !qpData ? (
                <PageLoader compact />
              ) : qpError ? (
                <div className="text-xs text-red-600 py-8 text-center">{qpError}</div>
              ) : qpData?.status === 'completed' ? (
                <div className="space-y-4">
                  <div className="rounded-xl bg-blue-50/70 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-900 p-4 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-sm font-bold text-slate-900 dark:text-white">
                        摸底完成：建议起步 Phase {qpData.estimated_phase ?? 0}
                      </span>
                      <span className="font-mono text-xs font-bold text-blue-600 dark:text-sky-400 tabular-nums">
                        答对 {qpData.correct_count ?? 0}/{qpData.total_questions} · 预估 R
                        {qpData.estimated_rating ?? 800}
                      </span>
                    </div>
                    {qpData.summary && (
                      <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                        {qpData.summary}
                      </p>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center justify-end gap-2.5">
                    <button
                      type="button"
                      onClick={() => {
                        setQpOpen(false);
                        navigate(qpData.recommended_route || '/student/learn');
                      }}
                      className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200"
                    >
                      直接开始学习
                    </button>
                    {qpData.recommended_preset && (
                      <button
                        type="button"
                        data-testid="quick-placement-start-preset-btn"
                        onClick={() => {
                          const targetPreset = qpData.recommended_preset!;
                          setQpOpen(false);
                          void handleStartPreset(targetPreset);
                        }}
                        className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                      >
                        去测「{qpData.recommended_preset_name || qpData.recommended_preset}」
                        <ArrowRight className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              ) : qpData?.current_question ? (
                <div className="space-y-4">
                  <div className="flex items-center gap-2 text-xs text-slate-500">
                    <span className="px-2 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-sky-300 font-mono font-semibold">
                      Phase {qpData.current_question.phase}
                    </span>
                    <span>自适应定档题</span>
                  </div>

                  <Suspense fallback={<PageLoader compact />}>
                    <MarkdownRenderer
                      content={qpData.current_question.prompt_md}
                      className="text-sm"
                      enableSelectionAsk={false}
                    />
                  </Suspense>

                  {qpData.current_question.code_snippet && (
                    <div className="rounded-xl bg-[#0F172A] border border-slate-800 py-3 px-2 font-mono text-xs leading-6 overflow-x-auto">
                      {qpData.current_question.code_snippet.split('\n').map((line, lIdx) => (
                        <div key={lIdx} className="flex items-start gap-3 px-2">
                          <span className="w-5 text-right text-slate-500 select-none shrink-0 tabular-nums">
                            {lIdx + 1}
                          </span>
                          <span className="whitespace-pre text-slate-100">
                            {highlightCppLine(line)}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="space-y-2">
                    {qpData.current_question.options.map((opt) => (
                      <button
                        key={opt.key}
                        type="button"
                        disabled={qpLoading}
                        onClick={() =>
                          void handleAnswerQuickPlacement(qpData.current_question!.id, opt.key)
                        }
                        className="w-full text-left px-4 py-3 rounded-xl border border-slate-200 dark:border-slate-700 hover:border-blue-500 hover:bg-blue-50/40 dark:hover:bg-blue-950/30 flex items-center gap-3 text-sm transition-colors disabled:opacity-50"
                      >
                        <span className="w-6 h-6 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-200 font-bold text-xs flex items-center justify-center shrink-0">
                          {opt.key}
                        </span>
                        <span className="text-slate-800 dark:text-slate-100">{opt.text}</span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default StudentTestPage;
