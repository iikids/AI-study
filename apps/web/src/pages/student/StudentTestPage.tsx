import React, { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  ArrowRight,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Code2,
  Copy,
  FileText,
  HelpCircle,
  MessageCircle,
  Play,
  RotateCcw,
  Save,
  Send,
  Sparkles,
  Target,
  X,
  XCircle,
  Zap,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  AgeBand,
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
import { useWorkspaceStore } from '@/stores/workspaceStore';
import { useAiTutorStore } from '@/stores/aiTutorStore';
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

const BEGINNER_CPP = `#include <iostream>
using namespace std;

int main() {
    // 在这里写你的代码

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

type SampleRunCheck = {
  index: number;
  passed: boolean;
  status: string;
  actual: string;
  expected: string;
  time_ms: number;
};

export const StudentTestPage: React.FC = () => {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const setActiveAssessmentLocked = useWorkspaceStore((s) => s.setActiveAssessmentLocked);
  const askWithSelection = useAiTutorStore((s) => s.askWithSelection);

  const [presetsData, setPresetsData] = useState<DiagnosticPresetsResponse | null>(null);
  const [loadingPresets, setLoadingPresets] = useState(true);
  const [startingPreset, setStartingPreset] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showAllFullPresets, setShowAllFullPresets] = useState(false);
  const [selectedTopicPhase, setSelectedTopicPhase] = useState<number>(0);

  // Active diagnostic session
  const [session, setSession] = useState<DiagnosticSessionDetail | null>(null);
  const [selection, setSelection] = useState<ActiveSelection>({ kind: 'objective', index: 0 });
  const [objectiveAnswers, setObjectiveAnswers] = useState<Record<string, string | string[]>>({});
  const objectiveAnswersRef = useRef<Record<string, string | string[]>>({});
  const [objectiveMeta, setObjectiveMeta] = useState<
    Record<string, { uncertain?: boolean; skipped?: boolean }>
  >({});
  const objectiveMetaRef = useRef<Record<string, { uncertain?: boolean; skipped?: boolean }>>({});

  // Wall-clock countdown refs (never freeze when typing!)
  const endsAtMsRef = useRef<number>(0);
  const submittedOnceRef = useRef<boolean>(false);
  const [remainingSec, setRemainingSec] = useState<number>(0);

  // Per-coding-problem workspace drafts & live run/judge results
  const [codeDrafts, setCodeDrafts] = useState<
    Record<string, { language: string; code: string; stdin: string }>
  >({});
  const [bottomTab, setBottomTab] = useState<'run' | 'samples' | 'judge'>('run');
  const [runningCode, setRunningCode] = useState(false);
  const [runningAllSamples, setRunningAllSamples] = useState(false);
  const [submittingCode, setSubmittingCode] = useState(false);
  const [runOutputs, setRunOutputs] = useState<Record<string, CodeRunResponse>>({});
  const [sampleChecks, setSampleChecks] = useState<Record<string, SampleRunCheck[]>>({});
  const [judgeOutputs, setJudgeOutputs] = useState<
    Record<string, DiagnosticSubmitCodeResponse['submission']>
  >({});
  const [codingFailCounts, setCodingFailCounts] = useState<Record<string, number>>({});
  const [codeError, setCodeError] = useState<string | null>(null);
  const [copiedSampleIdx, setCopiedSampleIdx] = useState<number | null>(null);

  // Finish & Report state
  const [finishing, setFinishing] = useState(false);
  const [confirmFinishOpen, setConfirmFinishOpen] = useState(false);
  const [report, setReport] = useState<DiagnosticFinishReport | null>(null);
  const [showObjDetail, setShowObjDetail] = useState(false);
  const [applyingPlan, setApplyingPlan] = useState(false);
  const [planAppliedMsg, setPlanAppliedMsg] = useState<string | null>(null);
  const [draftSavedAt, setDraftSavedAt] = useState<string | null>(null);
  const initialDraftsRef = useRef<Record<string, string>>({});
  const codeDraftsRef = useRef<
    Record<string, { language: string; code: string; stdin: string }>
  >({});

  // Adaptive Quick Placement Modal state
  const [qpOpen, setQpOpen] = useState(false);
  const [qpLoading, setQpLoading] = useState(false);
  const [qpError, setQpError] = useState<string | null>(null);
  const [qpData, setQpData] = useState<QuickPlacementResponse | null>(null);
  const [qpHistory, setQpHistory] = useState<QuickPlacementHistoryItem[]>([]);
  const [qpUncertain, setQpUncertain] = useState(false);
  const autoQuickTriggeredRef = useRef(false);

  const firstMiss = qpData?.items?.find((q) => !q.correct && !q.skipped && q.explanation);

  // Lock AI Tutor & Teacher Help ONLY while an assessment session is actively in progress!
  useEffect(() => {
    const isActivelyTesting = Boolean(session && session.status !== 'submitted' && !report);
    setActiveAssessmentLocked(isActivelyTesting);
    return () => {
      setActiveAssessmentLocked(false);
    };
  }, [session, report, setActiveAssessmentLocked]);

  const loadPresets = useCallback(async () => {
    setLoadingPresets(true);
    setError(null);
    try {
      const res = await api.getDiagnosticPresets();
      setPresetsData(res);
      if (res.topic_options && res.topic_options.length > 0) {
        const firstUnlocked = res.topic_options.find((t) => t.unlocked_count > 0) || res.topic_options[0];
        setSelectedTopicPhase(firstUnlocked.phase);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '加载测评列表失败，刷新试试');
    } finally {
      setLoadingPresets(false);
    }
  }, []);

  useEffect(() => {
    void loadPresets();
  }, [loadPresets]);

  useEffect(() => {
    objectiveAnswersRef.current = objectiveAnswers;
  }, [objectiveAnswers]);

  useEffect(() => {
    objectiveMetaRef.current = objectiveMeta;
  }, [objectiveMeta]);

  useEffect(() => {
    codeDraftsRef.current = codeDrafts;
  }, [codeDrafts]);

  // 3-second localStorage draft auto-save for diagnostic sessions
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
            objectiveMeta: objectiveMetaRef.current,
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
    setPlanAppliedMsg(null);
    setError(null);
    setCodeError(null);
    submittedOnceRef.current = sess.status === 'submitted';

    const isEasyTemplate = sess.preset === 'sprout_25' || sess.preset === 'beginner_45';
    let savedAns = sess.saved_objective_answers || {};
    let savedMeta: Record<string, { uncertain?: boolean; skipped?: boolean }> = {};
    const drafts: Record<string, { language: string; code: string; stdin: string }> = {};
    const initialMap: Record<string, string> = {};
    for (const cp of sess.coding_problems || []) {
      const langs = cp.languages && cp.languages.length > 0 ? cp.languages : ['cpp17', 'python3'];
      const lang = langs.includes('cpp17') ? 'cpp17' : langs[0];
      const fallbackCpp = isEasyTemplate ? BEGINNER_CPP : DEFAULT_CPP;
      const starter = cp.starter_code?.[lang] || (lang.startsWith('py') ? DEFAULT_PY : fallbackCpp);
      drafts[cp.id] = {
        language: lang,
        code: starter,
        stdin: cp.samples?.[0]?.input || '',
      };
      initialMap[cp.id] = starter;
    }

    if (sess.status !== 'submitted') {
      try {
        const raw = window.localStorage.getItem(getDiagnosticDraftKey(sess.id));
        if (raw) {
          const parsed = JSON.parse(raw) as {
            objectiveAnswers?: Record<string, string | string[]>;
            objectiveMeta?: Record<string, { uncertain?: boolean; skipped?: boolean }>;
            codeDrafts?: Record<string, { language: string; code: string; stdin: string }>;
          };
          if (parsed?.objectiveAnswers) {
            savedAns = { ...savedAns, ...parsed.objectiveAnswers };
          }
          if (parsed?.objectiveMeta) {
            savedMeta = parsed.objectiveMeta;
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
    setObjectiveMeta(savedMeta);
    objectiveMetaRef.current = savedMeta;
    initialDraftsRef.current = initialMap;
    setCodeDrafts(drafts);
    codeDraftsRef.current = drafts;
    setConfirmFinishOpen(false);
    setRunOutputs({});
    setSampleChecks({});
    setJudgeOutputs({});
    setCodingFailCounts({});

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

  const handleStartPreset = async (
    preset: DiagnosticPresetCode,
    opts?: { phase?: number | null; node_ids?: string[] | null }
  ) => {
    setStartingPreset(preset);
    setError(null);
    try {
      const sess = await api.startDiagnosticSession({
        preset,
        phase: opts?.phase,
        node_ids: opts?.node_ids,
        resume: false,
      });
      hydrateSession(sess);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '试卷没生成出来，换一套试试');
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
      if (sess.report?.objective_results?.some((it) => !it.correct && !it.skipped)) {
        setShowObjDetail(true);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '没打开这份记录，再点一次试试');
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
        const res = await api.finishDiagnosticSession(
          session.id,
          objectiveAnswersRef.current,
          objectiveMetaRef.current
        );
        try {
          window.localStorage.removeItem(getDiagnosticDraftKey(session.id));
        } catch {
          // ignore
        }
        setReport(res);
        setShowObjDetail(Boolean(res.objective_results?.some((it) => !it.correct && !it.skipped)));
        setSession((prev) => (prev ? { ...prev, status: 'submitted', report: res } : prev));
      } catch (err) {
        submittedOnceRef.current = false;
        setError(err instanceof ApiError ? err.message : '交卷没成功，再试一次');
      } finally {
        setFinishing(false);
      }
    },
    [session]
  );

  // Wall-clock timer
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
    const totalQuestions = raw.total_questions ?? raw.total_steps ?? 8;
    const questionIndex =
      raw.question_index ??
      (typeof raw.step === 'number' ? Math.max(0, raw.step - 1) : fallbackHistory.length);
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

  const handleStartQuickPlacement = useCallback(async () => {
    setQpOpen(true);
    setQpLoading(true);
    setQpError(null);
    setQpData(null);
    setQpHistory([]);
    setQpUncertain(false);
    try {
      const res = normalizeQuickPlacement(
        await api.quickPlacement({
          action: 'start',
          mode: 'adaptive_8',
          age_band: presetsData?.age_band,
          background: presetsData?.entry_background || undefined,
        }),
        []
      );
      setQpData(res);
      setQpHistory(res.history || []);
    } catch (err) {
      setQpError(err instanceof ApiError ? err.message : '摸底题没加载出来，再试一次');
    } finally {
      setQpLoading(false);
    }
  }, [presetsData?.age_band, presetsData?.entry_background]);

  // Auto-open adaptive quick placement when arriving with `?quick=1`
  useEffect(() => {
    if (
      !loadingPresets &&
      presetsData &&
      !session &&
      !report &&
      searchParams.get('quick') === '1' &&
      !autoQuickTriggeredRef.current
    ) {
      autoQuickTriggeredRef.current = true;
      const nextParams = new URLSearchParams(searchParams);
      nextParams.delete('quick');
      setSearchParams(nextParams, { replace: true });
      void handleStartQuickPlacement();
    }
  }, [loadingPresets, presetsData, session, report, searchParams, setSearchParams, handleStartQuickPlacement]);

  const handleAnswerQuickPlacement = async (questionId: string, answer: string) => {
    if (qpLoading) return;
    const isSkip = answer === '?';
    const nextHistory: QuickPlacementHistoryItem[] = [
      ...qpHistory,
      { question_id: questionId, answer, uncertain: isSkip ? false : qpUncertain },
    ];
    setQpLoading(true);
    setQpError(null);
    setQpUncertain(false);
    try {
      const res = normalizeQuickPlacement(
        await api.quickPlacement({
          action: 'answer',
          mode: 'adaptive_8',
          age_band: presetsData?.age_band,
          background: presetsData?.entry_background || undefined,
          history: nextHistory,
        }),
        nextHistory
      );
      setQpData(res);
      setQpHistory(res.history || nextHistory);
      if (res.status === 'completed') {
        void loadPresets();
      }
    } catch (err) {
      setQpError(err instanceof ApiError ? err.message : '提交没成功，再点一次');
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
      setCodeError(err instanceof ApiError ? err.message : '运行自测失败');
    } finally {
      setRunningCode(false);
    }
  };

  const handleRunAllSamples = async (prob: DiagnosticCodingProblem) => {
    if (!session || runningAllSamples || !prob.samples?.length) return;
    const draft = codeDrafts[prob.id];
    if (!draft) return;
    setRunningAllSamples(true);
    setCodeError(null);
    setBottomTab('samples');
    try {
      const checks: SampleRunCheck[] = [];
      for (let i = 0; i < prob.samples.length; i++) {
        const s = prob.samples[i];
        const res = await api.runDiagnosticCode(session.id, {
          problem_id: prob.id,
          language: draft.language,
          code: draft.code,
          stdin: s.input,
        });
        const actual = (res.stdout || '').trim();
        const expected = (s.output || '').trim();
        checks.push({
          index: i + 1,
          passed: res.status === 'OK' && actual === expected,
          status: res.status,
          actual: res.compile_output || res.stderr || actual || '(无输出)',
          expected,
          time_ms: res.time_ms,
        });
        if (res.status === 'CE') break;
      }
      setSampleChecks((prev) => ({ ...prev, [prob.id]: checks }));
    } catch (err) {
      setCodeError(err instanceof ApiError ? err.message : '跑样例没成功，再试一次');
    } finally {
      setRunningAllSamples(false);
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
      if (res.submission.verdict !== 'AC' && res.submission.verdict !== 'PASS') {
        setCodingFailCounts((prev) => ({ ...prev, [prob.id]: (prev[prob.id] || 0) + 1 }));
      }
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

  const handleApplyPlanToHome = async () => {
    if (!report || applyingPlan) return;
    setApplyingPlan(true);
    setError(null);
    try {
      const res = await api.applyDiagnosticPlan(report.session_id, true);
      setPlanAppliedMsg(
        res.added_mistakes_count > 0
          ? `排好啦！已把 ${res.added_mistakes_count} 道错题收进错题本，首页也按这份安排更新好了。`
          : '排好啦！首页已经按这次体检结果调好了接下来的课。'
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '排进首页失败了，稍后再试');
    } finally {
      setApplyingPlan(false);
    }
  };

  const exitToLobby = () => {
    setSession(null);
    setReport(null);
    setShowObjDetail(false);
    setPlanAppliedMsg(null);
    void loadPresets();
  };

  const ageBand: AgeBand = presetsData?.age_band || 'junior';
  const isYoung = ageBand === 'early_primary';
  const isPrimary = ageBand === 'early_primary' || ageBand === 'upper_primary';

  // =========================================================================
  // VIEW 3: Post-Finish Cognitive Diagnosis Report (AI & Teacher UNLOCKED!)
  // =========================================================================
  if (report) {
    const diag = report.diagnosis;
    const prescription = report.prescription || [];

    return (
      <div className="w-full max-w-[1440px] mx-auto px-5 sm:px-6 xl:px-8 py-6 space-y-5">
        {/* Header & Natural Chinese Summary */}
        <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-6 space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-4 pb-5 border-b border-slate-100 dark:border-slate-800">
            <div className="space-y-1.5 max-w-2xl">
              <div className="text-xs font-semibold text-blue-600 dark:text-sky-400">
                {report.preset_name} · 体检报告
              </div>
              <h1 className="text-xl sm:text-2xl font-bold text-slate-900 dark:text-white">
                {report.recommended_start_node?.title
                  ? `接下来最适合从「${report.recommended_start_node.title}」接着学`
                  : '这次的体检结果出来了'}
              </h1>
              <p className="text-sm leading-relaxed text-slate-600 dark:text-slate-300">
                {report.summary_text || report.placement_note}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2.5 shrink-0">
              <button
                type="button"
                onClick={exitToLobby}
                className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 inline-flex items-center gap-1.5"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                回测评页
              </button>
              <button
                type="button"
                data-testid="diagnostic-apply-plan-btn"
                disabled={applyingPlan}
                onClick={() => void handleApplyPlanToHome()}
                className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white text-xs font-semibold inline-flex items-center gap-1.5 shadow-sm"
              >
                <CheckCircle2 className="w-3.5 h-3.5" />
                {applyingPlan ? '正在排进首页...' : '按这份体检，排进首页'}
              </button>
            </div>
          </div>

          {planAppliedMsg && (
            <div className="rounded-xl bg-emerald-50/90 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs sm:text-sm text-emerald-800 dark:text-emerald-200">
              <span className="font-medium">{planAppliedMsg}</span>
              <button
                type="button"
                onClick={() => navigate('/student')}
                className="h-8 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1"
              >
                回首页按计划学
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {report.exempted_nodes_count && report.exempted_nodes_count > 0 ? (
            <div className="rounded-xl bg-emerald-50/80 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-900 px-4 py-2.5 text-xs sm:text-sm font-semibold text-emerald-700 dark:text-emerald-300 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span>
                有 {report.exempted_nodes_count} 节课你已经很稳了，直接帮你跳过去，省下不少时间。
              </span>
            </div>
          ) : null}

          {/* Score Cards (gentle for young, full metrics for junior/senior) */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3.5">
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-4">
              <div className="text-xs text-slate-500 dark:text-slate-400">
                {isPrimary ? '本次答对进度' : '卷面总分'}
              </div>
              <div className="text-2xl font-bold font-mono text-slate-900 dark:text-white tabular-nums mt-1">
                {isPrimary ? `${Math.round(report.accuracy)}%` : report.total_score}
                {!isPrimary && (
                  <span className="text-sm font-normal text-slate-400"> / {report.max_score}</span>
                )}
              </div>
            </div>
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-4">
              <div className="text-xs text-slate-500 dark:text-slate-400">读代码与概念题</div>
              <div className="text-2xl font-bold font-mono text-blue-600 dark:text-sky-400 tabular-nums mt-1">
                {report.objective_score}
                <span className="text-sm font-normal text-slate-400">
                  {' '}
                  / {report.objective_max_score}
                </span>
              </div>
            </div>
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-4">
              <div className="text-xs text-slate-500 dark:text-slate-400">上机写代码</div>
              <div className="text-2xl font-bold font-mono text-emerald-600 dark:text-emerald-400 tabular-nums mt-1">
                {report.coding_score}
                <span className="text-sm font-normal text-slate-400">
                  {' '}
                  / {report.coding_max_score}
                </span>
              </div>
            </div>
            <div className="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-4">
              <div className="text-xs text-slate-500 dark:text-slate-400">已交编程题</div>
              <div className="text-2xl font-bold font-mono text-slate-900 dark:text-white tabular-nums mt-1">
                {report.coding_results.filter((r) => r.submission_id).length} /{' '}
                {report.coding_results.length}
              </div>
            </div>
          </div>
        </div>

        {/* Four-Bucket Plain-Chinese Cognitive Diagnosis + 3-Step Prescription */}
        {diag && (diag.solid.length > 0 || diag.shaky.length > 0 || diag.weak.length > 0 || diag.unlearned.length > 0) && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            <div className="lg:col-span-7 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-5 space-y-4">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                这次照出来的 4 类情况
              </h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="rounded-xl border border-emerald-200/80 dark:border-emerald-900/60 bg-emerald-50/40 dark:bg-emerald-950/20 p-3.5 space-y-2">
                  <div className="text-xs font-bold text-emerald-700 dark:text-emerald-300">
                    已经挺稳（{diag.solid.length}）
                  </div>
                  {diag.solid.length > 0 ? (
                    <ul className="space-y-1 text-xs text-slate-700 dark:text-slate-200">
                      {diag.solid.map((n) => (
                        <li key={n.node_id} className="flex items-start gap-1.5">
                          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0 mt-0.5" />
                          <span>{n.node_title}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-slate-400">还没测到完全稳过的点，慢慢来。</p>
                  )}
                </div>

                <div className="rounded-xl border border-amber-200/80 dark:border-amber-900/60 bg-amber-50/40 dark:bg-amber-950/20 p-3.5 space-y-2">
                  <div className="text-xs font-bold text-amber-700 dark:text-amber-300">
                    有点拿不准（{diag.shaky.length}）
                  </div>
                  {diag.shaky.length > 0 ? (
                    <ul className="space-y-1.5 text-xs text-slate-700 dark:text-slate-200">
                      {diag.shaky.map((n) => (
                        <li key={n.node_id}>
                          <div className="font-semibold">{n.node_title}</div>
                          <div className="text-[11px] text-slate-500 dark:text-slate-400">{n.reason}</div>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-slate-400">没有蒙着答或者拿不准的题。</p>
                  )}
                </div>

                <div className="rounded-xl border border-rose-200/80 dark:border-rose-900/60 bg-rose-50/40 dark:bg-rose-950/20 p-3.5 space-y-2">
                  <div className="text-xs font-bold text-rose-700 dark:text-rose-300">
                    需要补一补（{diag.weak.length}）
                  </div>
                  {diag.weak.length > 0 ? (
                    <ul className="space-y-1.5 text-xs text-slate-700 dark:text-slate-200">
                      {diag.weak.map((n) => (
                        <li key={n.node_id}>
                          <div className="font-semibold">{n.node_title}</div>
                          <div className="text-[11px] text-slate-500 dark:text-slate-400">{n.reason}</div>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-slate-400">这次没发现明显漏洞，真不错！</p>
                  )}
                </div>

                <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/60 dark:bg-slate-800/30 p-3.5 space-y-2">
                  <div className="text-xs font-bold text-slate-600 dark:text-slate-300">
                    还没学到（{diag.unlearned.length}）
                  </div>
                  {diag.unlearned.length > 0 ? (
                    <ul className="space-y-1 text-xs text-slate-600 dark:text-slate-300">
                      {diag.unlearned.map((n) => (
                        <li key={n.node_id}>• {n.node_title}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-slate-400">题目全都上手试过啦。</p>
                  )}
                </div>
              </div>
            </div>

            {/* 3-Step Next Action Prescription */}
            <div className="lg:col-span-5 rounded-2xl bg-white dark:bg-slate-900 border border-blue-200/80 dark:border-blue-900/60 shadow-card p-5 flex flex-col justify-between gap-4">
              <div className="space-y-3">
                <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                  接下来照着这几步走最省时间
                </h2>
                {prescription.length > 0 ? (
                  <div className="space-y-2.5">
                    {prescription.map((step, idx) => (
                      <button
                        key={`${step.node_id}-${idx}`}
                        type="button"
                        onClick={() => navigate(step.route)}
                        className="w-full text-left rounded-xl border border-slate-200 dark:border-slate-800 hover:border-blue-500 bg-slate-50/60 dark:bg-slate-950/40 p-3 flex items-start justify-between gap-3 transition-colors"
                      >
                        <div className="flex items-start gap-2.5 min-w-0">
                          <span className="w-5 h-5 rounded-full bg-blue-600 text-white text-[11px] font-bold flex items-center justify-center shrink-0 mt-0.5">
                            {idx + 1}
                          </span>
                          <div className="min-w-0">
                            <div className="text-xs sm:text-sm font-bold text-slate-900 dark:text-white">
                              {step.title}
                            </div>
                            <div className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                              {step.reason}
                            </div>
                          </div>
                        </div>
                        <ArrowRight className="w-4 h-4 text-slate-400 shrink-0 mt-1" />
                      </button>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-slate-500">顺着首页的主线课继续往下学就行。</p>
                )}
              </div>

              <button
                type="button"
                disabled={applyingPlan}
                onClick={() => void handleApplyPlanToHome()}
                className="w-full h-10 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white text-sm font-semibold inline-flex items-center justify-center gap-1.5"
              >
                {applyingPlan ? '正在排进首页...' : '就按这个排进我的首页'}
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}

        {/* Radar + Coding Verdicts (with instant AI & Teacher ask buttons!) */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-5 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-5">
            <h2 className="text-sm font-bold text-slate-900 dark:text-white mb-2">
              目前的五项基本功
            </h2>
            {report.placement_ready === false && !report.updated_nodes.length ? (
              <p className="text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
                写完编程题记得点“提交判题”，只点“运行”不会记分。
              </p>
            ) : (
              <Suspense fallback={<PageLoader compact />}>
                <MasteryRadarChart data={report.radar_5dim || []} height={250} />
              </Suspense>
            )}
          </div>

          <div className="lg:col-span-7 space-y-4">
            <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
              <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 text-sm font-bold text-slate-900 dark:text-white">
                上机编程题复盘（没过可以直接问 AI 或老师）
              </div>
              <div className="divide-y divide-slate-100 dark:divide-slate-800">
                {(report.coding_results || []).map((cr) => {
                  const notAc = cr.verdict !== 'AC' && cr.verdict !== 'PASS';
                  return (
                    <div
                      key={cr.problem_id}
                      className="px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="font-semibold text-slate-900 dark:text-white truncate">
                          <span className="font-mono text-slate-400 mr-1.5">{cr.pid}</span>
                          {cr.title}
                        </div>
                        <div className="text-slate-400 mt-0.5">{cr.node_title}</div>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 shrink-0 tabular-nums">
                        {cr.submission_id ? <VerdictBadge verdict={cr.verdict} /> : <span className="text-slate-400">未提交</span>}
                        <span className="font-mono font-bold text-slate-800 dark:text-slate-100">
                          {cr.scaled_score} / {cr.session_points}
                        </span>
                        {notAc && (
                          <>
                            <button
                              type="button"
                              onClick={() =>
                                askWithSelection({
                                  selectedText: `体检编程题：${cr.title}（${cr.node_title}），结果：${cr.verdict}，得分 ${cr.scaled_score}/${cr.session_points}`,
                                  actionHint: 'explain',
                                  message: `我在「${report.preset_name}」里做「${cr.title}」没通过（${cr.verdict}），能一步步提示我先检查哪一步吗？`,
                                })
                              }
                              className="px-2.5 py-1 rounded-lg bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-sky-300 font-medium hover:bg-blue-100 inline-flex items-center gap-1"
                            >
                              <Sparkles className="w-3 h-3" />
                              问 AI
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                window.dispatchEvent(
                                  new CustomEvent('student:ask-teacher', {
                                    detail: {
                                      question: `我在「${report.preset_name}」做「${cr.title}」没通过（${cr.verdict}），不太清楚哪一步想偏了。`,
                                      problemId: cr.problem_id,
                                      contextLabel: `${cr.title} · ${cr.node_title}`,
                                      diagnosticContext: {
                                        source: 'diagnostic_report',
                                        preset_name: report.preset_name,
                                        node_title: cr.node_title,
                                        verdict: cr.verdict,
                                        summary: `编程题得分 ${cr.scaled_score}/${cr.session_points}`,
                                      },
                                    },
                                  })
                                )
                              }
                              className="px-2.5 py-1 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:border-blue-400 font-medium inline-flex items-center gap-1"
                            >
                              <MessageCircle className="w-3 h-3" />
                              问老师
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {report.updated_nodes.length > 0 && (
              <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
                <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 text-sm font-bold text-slate-900 dark:text-white">
                  这次测到的知识点变化
                </div>
                <div className="divide-y divide-slate-100 dark:divide-slate-800 max-h-56 overflow-y-auto">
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
            )}
          </div>
        </div>

        {/* Collapsible Objective Breakdown with Direct AI / Teacher Ask Buttons */}
        {report.objective_results && report.objective_results.length > 0 && (
          <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
            <button
              type="button"
              onClick={() => setShowObjDetail((v) => !v)}
              className="w-full px-5 py-3.5 flex items-center justify-between text-sm font-bold text-slate-900 dark:text-white hover:bg-slate-50/70 dark:hover:bg-slate-800/40"
            >
              <span>核对客观题与错题解析（共 {report.objective_results.length} 题）</span>
              <span className="text-xs font-medium text-blue-600">
                {showObjDetail ? '收起' : '展开看解析'}
              </span>
            </button>
            {showObjDetail && (
              <div className="divide-y divide-slate-100 dark:divide-slate-800 border-t border-slate-100 dark:border-slate-800">
                {report.objective_results.map((item, idx) => (
                  <div key={item.item_id} className="px-5 py-3.5 text-xs space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 font-semibold text-slate-800 dark:text-slate-100">
                        {item.correct ? (
                          <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0" />
                        ) : item.skipped ? (
                          <HelpCircle className="w-4 h-4 text-slate-400 shrink-0" />
                        ) : (
                          <XCircle className="w-4 h-4 text-red-500 shrink-0" />
                        )}
                        <span>
                          第 {idx + 1} 题 · {item.node_title}
                        </span>
                        {item.uncertain && (
                          <span className="px-1.5 py-0.5 rounded bg-amber-100 dark:bg-amber-950/60 text-amber-800 dark:text-amber-300 text-[10px]">
                            你标了拿不准
                          </span>
                        )}
                        {item.skipped && (
                          <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-500 text-[10px]">
                            还没学过
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono tabular-nums text-slate-500">
                          {item.earned} / {item.points} 分
                        </span>
                        {(!item.correct || item.uncertain) && (
                          <>
                            <button
                              type="button"
                              onClick={() =>
                                askWithSelection({
                                  selectedText: item.prompt_md || `第 ${idx + 1} 题（${item.node_title}）`,
                                  actionHint: 'explain',
                                  message: `第 ${idx + 1} 题（${item.node_title}）我选了「${String(item.user_answer || '跳过')}」，标准答案是「${String(item.correct_answer)}」，能用大白话讲讲为什么吗？`,
                                })
                              }
                              className="px-2 py-1 rounded bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-sky-300 font-medium inline-flex items-center gap-1"
                            >
                              <Sparkles className="w-3 h-3" />
                              让 AI 讲这题
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                window.dispatchEvent(
                                  new CustomEvent('student:ask-teacher', {
                                    detail: {
                                      question: `我在「${report.preset_name}」第 ${idx + 1} 题（${item.node_title}）选了 ${String(item.user_answer || '没答')}，标准答案是 ${String(item.correct_answer)}，解析没太看懂。`,
                                      problemId: item.problem_id,
                                      contextLabel: `${report.preset_name} · ${item.node_title}`,
                                      diagnosticContext: {
                                        source: 'diagnostic_report',
                                        preset_name: report.preset_name,
                                        node_title: item.node_title,
                                        summary: `客观题第 ${idx + 1} 题没看懂解析`,
                                      },
                                    },
                                  })
                                )
                              }
                              className="px-2 py-1 rounded border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-blue-400 font-medium inline-flex items-center gap-1"
                            >
                              <MessageCircle className="w-3 h-3" />
                              问老师
                            </button>
                          </>
                        )}
                      </div>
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
                        正确答案：
                        <strong className="text-emerald-600 dark:text-emerald-400">
                          {Array.isArray(item.correct_answer)
                            ? item.correct_answer.join(', ')
                            : item.correct_answer}
                        </strong>
                      </span>
                    </div>
                    {item.explanation && (
                      <div className="pl-6 text-slate-600 dark:text-slate-300 leading-relaxed">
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
  // VIEW 2: Active Mixed Objective + C++ Coding Diagnostic Room (AI Locked)
  // =========================================================================
  if (session) {
    const objItems = session.objective_items || [];
    const codeProbs = session.coding_problems || [];
    const answeredObjCount = objItems.filter((it) => {
      const v = objectiveAnswers[it.item_id];
      const meta = objectiveMeta[it.item_id];
      if (meta?.skipped || v === '?') return true;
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
    const currentSampleChecks = currentCode ? sampleChecks[currentCode.id] : undefined;
    const currentJudge = currentCode ? judgeOutputs[currentCode.id] : undefined;
    const currentFailCount = currentCode ? codingFailCounts[currentCode.id] || 0 : 0;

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
              {finishing ? '评分中...' : '交卷看报告'}
            </button>
          </div>
        </div>

        {error && (
          <div className="px-4 py-2 bg-red-50 dark:bg-red-950/50 text-xs text-red-600 dark:text-red-400 border-b border-red-200 dark:border-red-900">
            {error}
          </div>
        )}

        {session.practice_only && (
          <div className="px-4 py-2 text-xs sm:text-sm bg-blue-50 text-blue-900 dark:bg-slate-800 dark:text-sky-200">
            这次主要帮你摸清薄弱点（可做的新题不够多，所以不会自动跳课）。
          </div>
        )}

        {/* Main Split: Left Question Navigator | Right Workspace */}
        <div className="flex-1 flex min-h-0 overflow-hidden">
          <aside className="w-60 shrink-0 border-r border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-y-auto p-3.5 space-y-5">
            {objItems.length > 0 && (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between text-xs font-bold text-slate-800 dark:text-slate-100">
                  <span className="inline-flex items-center gap-1.5">
                    <FileText className="w-3.5 h-3.5 text-blue-600" />
                    概念与读代码
                  </span>
                  <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                    {session.objective_max_score}分
                  </span>
                </div>
                <div className="grid grid-cols-5 gap-1.5">
                  {objItems.map((it, idx) => {
                    const active = selection.kind === 'objective' && selection.index === idx;
                    const v = objectiveAnswers[it.item_id];
                    const meta = objectiveMeta[it.item_id];
                    const isSkipped = Boolean(meta?.skipped) || v === '?';
                    const isUncertain = Boolean(meta?.uncertain);
                    const answered = !isSkipped && (Array.isArray(v) ? v.length > 0 : Boolean(v && String(v).trim()));
                    return (
                      <button
                        key={it.item_id}
                        type="button"
                        onClick={() => setSelection({ kind: 'objective', index: idx })}
                        className={`h-8 rounded-lg text-xs font-mono font-semibold transition-all ${
                          active
                            ? 'bg-blue-600 text-white shadow-sm'
                            : isSkipped
                            ? 'bg-slate-100 text-slate-400 border border-dashed border-slate-300 dark:bg-slate-800 dark:border-slate-600'
                            : answered && isUncertain
                            ? 'bg-amber-50 text-amber-700 border border-amber-300 dark:bg-amber-950/50 dark:text-amber-300'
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

            {codeProbs.length > 0 && (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between text-xs font-bold text-slate-800 dark:text-slate-100">
                  <span className="inline-flex items-center gap-1.5">
                    <Code2 className="w-3.5 h-3.5 text-emerald-600" />
                    上机写代码
                  </span>
                  <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                    {session.coding_max_score}分
                  </span>
                </div>
                <div className="space-y-1.5">
                  {codeProbs.map((cp, idx) => {
                    const active = selection.kind === 'coding' && selection.index === idx;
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
                            <span className="text-slate-400">还没交</span>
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
                <div className="max-w-4xl mx-auto space-y-5">
                  <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-6 space-y-5">
                    <div className="flex items-center justify-between gap-2 pb-3 border-b border-slate-100 dark:border-slate-800">
                      <div className="flex items-center gap-2 text-xs">
                        <span className="px-2 py-0.5 rounded bg-blue-600 text-white font-mono font-bold">
                          第 {selection.index + 1} / {objItems.length} 题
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
                      <MarkdownRenderer content={currentObj.prompt_md} enableSelectionAsk={false} />
                    </Suspense>

                    {/* Answer Controls */}
                    {currentObj.type === 'input' || currentObj.type === 'blank' ? (
                      <input
                        type="text"
                        value={
                          typeof objectiveAnswers[currentObj.item_id] === 'string' &&
                          objectiveAnswers[currentObj.item_id] !== '?'
                            ? (objectiveAnswers[currentObj.item_id] as string)
                            : ''
                        }
                        onChange={(e) => {
                          setObjectiveAnswers((prev) => ({
                            ...prev,
                            [currentObj.item_id]: e.target.value,
                          }));
                          setObjectiveMeta((prev) => ({
                            ...prev,
                            [currentObj.item_id]: { ...(prev[currentObj.item_id] || {}), skipped: false },
                          }));
                        }}
                        placeholder="把答案写在这里"
                        className="w-full max-w-md h-10 px-3.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 font-mono text-sm focus:outline-none focus:border-blue-500"
                      />
                    ) : (
                      <div className="space-y-2.5">
                        {normalizeObjectiveOptions(currentObj).map((opt) => {
                          const isMulti =
                            currentObj.type === 'multi' || currentObj.type === 'multiselect';
                          const val = objectiveAnswers[currentObj.item_id];
                          const isSkipped = Boolean(objectiveMeta[currentObj.item_id]?.skipped) || val === '?';
                          const selected =
                            !isSkipped &&
                            (isMulti
                              ? Array.isArray(val) && val.includes(opt.key)
                              : val === opt.key);

                          const toggle = () => {
                            setObjectiveMeta((prev) => ({
                              ...prev,
                              [currentObj.item_id]: { ...(prev[currentObj.item_id] || {}), skipped: false },
                            }));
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
                                    enableSelectionAsk={false}
                                  />
                                </Suspense>
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    )}

                    {/* Cognitive Diagnosis Metacognition Controls: "拿不准" & "还没学过，跳过" */}
                    <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
                      <label className="inline-flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 cursor-pointer select-none">
                        <input
                          type="checkbox"
                          checked={Boolean(objectiveMeta[currentObj.item_id]?.uncertain)}
                          disabled={Boolean(objectiveMeta[currentObj.item_id]?.skipped)}
                          onChange={(e) =>
                            setObjectiveMeta((prev) => ({
                              ...prev,
                              [currentObj.item_id]: {
                                ...(prev[currentObj.item_id] || {}),
                                uncertain: e.target.checked,
                              },
                            }))
                          }
                          className="rounded border-slate-300 text-amber-500 focus:ring-amber-400"
                        />
                        <span>这题我有点拿不准（答对了也提醒我回头巩固）</span>
                      </label>

                      <button
                        type="button"
                        onClick={() => {
                          setObjectiveAnswers((prev) => ({
                            ...prev,
                            [currentObj.item_id]: '?',
                          }));
                          setObjectiveMeta((prev) => ({
                            ...prev,
                            [currentObj.item_id]: { skipped: true, uncertain: false },
                          }));
                          if (selection.index < objItems.length - 1) {
                            setSelection({ kind: 'objective', index: selection.index + 1 });
                          }
                        }}
                        className={`h-8 px-3 rounded-lg border border-dashed text-xs font-medium transition-colors ${
                          objectiveMeta[currentObj.item_id]?.skipped
                            ? 'border-blue-500 bg-blue-50/70 text-blue-700 dark:bg-blue-950/40 dark:text-sky-300'
                            : 'border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800'
                        }`}
                      >
                        这题还没学过，先跳过
                      </button>
                    </div>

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
                          去写编程题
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
                          <span>时限 {currentCode.time_limit_ms}ms</span>
                          <span>内存 {currentCode.memory_limit_mb}MB</span>
                          <span>{currentCode.node_title}</span>
                        </div>
                      </div>

                      {currentFailCount >= 2 && !currentCode.best_verdict?.includes('AC') && (
                        <div className="rounded-xl bg-amber-50/90 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 px-3.5 py-2.5 text-xs text-amber-800 dark:text-amber-200 leading-relaxed">
                          这题卡住了别着急，可以先跳去做下一题；交卷后系统会把这一块排进你的补漏计划，还能让 AI 一步步带你讲懂。
                        </div>
                      )}

                      <Suspense fallback={<PageLoader compact />}>
                        <MarkdownRenderer content={currentCode.content_md} enableSelectionAsk={false} />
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
                                  {copiedSampleIdx === sIdx ? '已填进自测' : '填进自测'}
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

                        <div className="flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={runningCode}
                            onClick={() => void handleRunCode(currentCode)}
                            className="h-7 px-2.5 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1 disabled:opacity-50"
                          >
                            <Play className="w-3 h-3" />
                            {runningCode ? '运行中' : '运行自测'}
                          </button>
                          {currentCode.samples && currentCode.samples.length > 0 && (
                            <button
                              type="button"
                              disabled={runningAllSamples}
                              onClick={() => void handleRunAllSamples(currentCode)}
                              className="h-7 px-2.5 rounded-md border border-blue-200 dark:border-blue-800 bg-blue-50/70 dark:bg-blue-950/50 hover:border-blue-500 text-xs font-semibold text-blue-700 dark:text-sky-300 inline-flex items-center gap-1 disabled:opacity-50"
                            >
                              <CheckCircle2 className="w-3 h-3" />
                              {runningAllSamples ? '测样例中...' : '测全部样例'}
                            </button>
                          )}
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

                      {/* Full-Height Monaco Editor */}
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

                      {/* Bottom Run / All-Samples / Judge Output Drawer */}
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
                              onClick={() => setBottomTab('samples')}
                              className={`px-2.5 py-1 rounded font-semibold ${
                                bottomTab === 'samples'
                                  ? 'bg-white dark:bg-slate-800 text-blue-600 shadow-sm'
                                  : 'text-slate-500'
                              }`}
                            >
                              样例对比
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
                              判题结果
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
                                <span className="text-[11px] text-slate-400 mb-1">输入 (stdin)</span>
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
                                  <span>你的输出</span>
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
                                    : '点「运行自测」看看程序输出什么'}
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
                          ) : bottomTab === 'samples' ? (
                            currentSampleChecks && currentSampleChecks.length > 0 ? (
                              <div className="space-y-2">
                                {currentSampleChecks.map((sc) => (
                                  <div
                                    key={sc.index}
                                    className={`rounded-lg border p-2.5 ${
                                      sc.passed
                                        ? 'border-emerald-200 bg-emerald-50/50 dark:border-emerald-900 dark:bg-emerald-950/20'
                                        : 'border-rose-200 bg-rose-50/50 dark:border-rose-900 dark:bg-rose-950/20'
                                    }`}
                                  >
                                    <div className="flex items-center justify-between font-semibold mb-1">
                                      <span className={sc.passed ? 'text-emerald-700 dark:text-emerald-300' : 'text-rose-700 dark:text-rose-300'}>
                                        样例 #{sc.index} · {sc.passed ? '通过' : `没对上 (${sc.status})`}
                                      </span>
                                      <span className="font-mono text-slate-400">{sc.time_ms}ms</span>
                                    </div>
                                    {!sc.passed && (
                                      <div className="grid grid-cols-2 gap-2 font-mono text-[11px]">
                                        <div>
                                          <div className="text-slate-400">期望输出</div>
                                          <pre className="p-1.5 rounded bg-white dark:bg-slate-950 whitespace-pre-wrap">{sc.expected}</pre>
                                        </div>
                                        <div>
                                          <div className="text-slate-400">你的输出</div>
                                          <pre className="p-1.5 rounded bg-white dark:bg-slate-950 whitespace-pre-wrap">{sc.actual}</pre>
                                        </div>
                                      </div>
                                    )}
                                  </div>
                                ))}
                              </div>
                            ) : (
                              <div className="h-full flex items-center justify-center text-slate-400">
                                点上方「测全部样例」一键核对所有样例输出
                              </div>
                            )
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
                              写完点「提交判题」，真机帮你打分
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
                现在交卷看体检报告吗？
              </div>

              <div className="space-y-2 text-xs text-slate-600 dark:text-slate-300">
                <div>
                  概念题已处理{' '}
                  <strong className="font-mono text-slate-900 dark:text-white">
                    {answeredObjCount} / {objItems.length}
                  </strong>{' '}
                  题
                  {unansweredObjCount > 0 && (
                    <span className="text-amber-600 dark:text-amber-400 font-semibold ml-1.5">
                      （还有 {unansweredObjCount} 题空着）
                    </span>
                  )}
                </div>

                {codeProbs.length > 0 && (
                  <div>
                    编程题已提交{' '}
                    <strong className="font-mono text-slate-900 dark:text-white">
                      {codeProbs.length - unsubmittedCodingProblems.length} / {codeProbs.length}
                    </strong>{' '}
                    题
                  </div>
                )}

                {unsubmittedCodingProblems.length === codeProbs.length && (
                  <p className="leading-relaxed">
                    还没交编程题哦。现在交卷也能看客观题解析，只是不会自动跳过课程。
                  </p>
                )}

                {editedUnsubmittedCoding.length > 0 && (
                  <div className="rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 px-3.5 py-2.5 text-amber-800 dark:text-amber-200 leading-relaxed">
                    这几题你写了代码还没点「提交判题」：
                    <strong>
                      {editedUnsubmittedCoding.map((p) => p.title).join('、')}
                    </strong>
                    。想算进成绩，记得先返回提交一下！
                  </div>
                )}
              </div>

              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setConfirmFinishOpen(false)}
                  className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200"
                >
                  回去看看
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
  // VIEW 1: Redesigned 3-Scenario Cognitive Diagnostic Lobby (AI UNLOCKED!)
  // =========================================================================
  if (loadingPresets) return <PageLoader />;

  const standardPresets = (presetsData?.presets || []).filter((p) => p.code !== 'unit_30');
  const sproutPreset = (presetsData?.checkup_presets || []).find((p) => p.code === 'sprout_25');
  const fullPresetsAll = sproutPreset ? [sproutPreset, ...standardPresets] : standardPresets;

  const recCode = presetsData?.recommended_light_preset || presetsData?.recommended_preset || 'beginner_45';
  const recIdx = Math.max(
    0,
    fullPresetsAll.findIndex((p) => p.code === recCode)
  );
  const visibleFullPresets = showAllFullPresets
    ? fullPresetsAll
    : fullPresetsAll.slice(Math.max(0, recIdx - (isYoung ? 0 : 0)), recIdx + 2);
  const hiddenFullCount = Math.max(0, fullPresetsAll.length - visibleFullPresets.length);

  const lastQp = presetsData?.last_quick_placement;
  const recentNodes = presetsData?.recent_nodes || [];
  const topicOptions = presetsData?.topic_options || [];
  const weaknessCount = presetsData?.weakness_count || 0;

  return (
    <div className="w-full max-w-[1440px] mx-auto px-5 sm:px-6 xl:px-8 py-6 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className={`${isYoung ? 'text-xl' : 'text-lg'} font-bold text-slate-900 dark:text-white`}>
            测一测，摸清自己哪稳哪薄弱
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-0.5">
            完全零基础直接从第 1 课学就行；学过一些的话，花几分钟测一下，已经会的课可以直接跳过。
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            const firstNode =
              presetsData?.zero_basis_entry?.node_id ||
              presetsData?.zero_basis_entry?.node_code ||
              'p0_01_computer_env';
            navigate(`/student/learn?node=${encodeURIComponent(firstNode)}`);
          }}
          className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-500 text-xs font-medium text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5 transition-colors"
        >
          零基础，直接去第 1 课
          <ArrowRight className="w-3.5 h-3.5 text-blue-600 dark:text-sky-400" />
        </button>
      </div>

      {error && (
        <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-4 py-2.5 rounded-xl">
          {error}
        </div>
      )}

      {/* Active Unfinished Session Resume Bar */}
      {presetsData?.active_session && (
        <div className="rounded-xl bg-blue-50/80 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-800 px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 text-xs sm:text-sm">
            <Clock className="w-4 h-4 text-blue-600 dark:text-sky-400" />
            <span className="font-bold text-slate-900 dark:text-white">
              上次还没交卷：{presetsData.active_session.preset_name}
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
            接着做完
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* ================================================================= */}
      {/* Scenario 1: Adaptive Quick Placement Hero Card (6-8 min)          */}
      {/* ================================================================= */}
      <section className="rounded-2xl bg-white dark:bg-slate-900 border border-blue-200/90 dark:border-blue-900/70 shadow-card p-6 flex flex-col lg:flex-row lg:items-center justify-between gap-5">
        <div className="space-y-2 max-w-2xl">
          <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-md bg-blue-50 dark:bg-blue-950/60 text-blue-700 dark:text-sky-300 text-xs font-bold">
            <Zap className="w-3.5 h-3.5 text-amber-500" />
            不知道选哪套？先花 8 分钟快速摸底
          </div>
          <h2 className={`${isYoung ? 'text-xl' : 'text-lg'} font-bold text-slate-900 dark:text-white`}>
            动态调难度的 {isYoung ? '6' : '8'} 道小题，摸清你大概在哪个段位
          </h2>
          <p className="text-sm text-slate-600 dark:text-slate-300 leading-relaxed">
            答对了就往上探一点，没学过直接点跳过，还能顺手标“有点拿不准”。测完直接记住你的情况，告诉你该从哪学、选哪套上机测。
          </p>
          {lastQp && (
            <div className="mt-2 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/80 dark:border-slate-700 px-3.5 py-2.5 text-xs text-slate-600 dark:text-slate-300 space-y-1">
              <div className="font-semibold text-slate-800 dark:text-slate-100">
                上次摸底记录：答对 {lastQp.correct_count}/{lastQp.total_questions} 题 · 建议接着做「{lastQp.recommended_preset_name}」
              </div>
              <div>{lastQp.summary}</div>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2.5 shrink-0">
          <button
            type="button"
            data-testid="quick-placement-btn"
            onClick={() => void handleStartQuickPlacement()}
            className="h-11 px-6 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold inline-flex items-center gap-2 shadow-sm transition-colors"
          >
            <Zap className="w-4 h-4 text-amber-300" />
            {lastQp ? '换批新题再摸一次' : '开始快速摸底'}
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </section>

      {/* ================================================================= */}
      {/* Scenario 2: Everyday Bite-Sized Checkups (15-30 min)              */}
      {/* ================================================================= */}
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-bold text-slate-800 dark:text-slate-100 flex items-center gap-1.5">
            <Target className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
            平时随学随测（15–30 分钟，查漏不费劲）
          </h2>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {/* Card 2A: Dynamic Recent Lessons Checkup */}
          <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-5 flex flex-col justify-between gap-4">
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">刚学完的小体检</h3>
                <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[11px] font-mono text-slate-600 dark:text-slate-300">
                  约 20–30 分钟
                </span>
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
                专挑你最近正在学的那几节课出 4 道短题 + 1 道编程题，看看是不是真记牢了。
              </p>
              {recentNodes.length > 0 && (
                <div className="flex flex-wrap gap-1 pt-1">
                  {recentNodes.slice(0, 3).map((nd) => (
                    <span
                      key={nd.id}
                      className="px-2 py-0.5 rounded-md bg-blue-50 dark:bg-blue-950/50 text-blue-700 dark:text-sky-300 text-[11px] truncate max-w-[140px]"
                    >
                      {nd.title}
                    </span>
                  ))}
                </div>
              )}
            </div>
            <button
              type="button"
              disabled={startingPreset !== null}
              onClick={() =>
                void handleStartPreset('unit_30', {
                  node_ids: recentNodes.length > 0 ? recentNodes.map((n) => n.id) : null,
                })
              }
              className="w-full h-9 rounded-lg bg-slate-900 hover:bg-slate-800 dark:bg-blue-600 dark:hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center justify-center gap-1.5"
            >
              <Play className="w-3.5 h-3.5" />
              {startingPreset === 'unit_30' ? '正在组卷...' : '测我刚学的这几节'}
            </button>
          </div>

          {/* Card 2B: Topic B-Scan Checkup */}
          <div className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card p-5 flex flex-col justify-between gap-4">
            <div className="space-y-2.5">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">挑个专题照照漏洞</h3>
                <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-[11px] font-mono text-slate-600 dark:text-slate-300">
                  约 20–30 分钟
                </span>
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
                觉得哪一块老容易错，直接挑那一阶段单独测一遍。
              </p>
              {topicOptions.length > 0 && (
                <select
                  aria-label="选择要体检的专题阶段"
                  value={selectedTopicPhase}
                  onChange={(e) => setSelectedTopicPhase(Number(e.target.value))}
                  className="w-full h-9 px-2.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-xs text-slate-800 dark:text-slate-100"
                >
                  {topicOptions.map((t) => (
                    <option key={t.phase} value={t.phase}>
                      第 {t.phase + 1} 阶段 · {t.title}（{t.mastered_count}/{t.total_nodes}）
                    </option>
                  ))}
                </select>
              )}
            </div>
            <button
              type="button"
              disabled={startingPreset !== null}
              onClick={() => void handleStartPreset('unit_30', { phase: selectedTopicPhase })}
              className="w-full h-9 rounded-lg border border-slate-300 dark:border-slate-700 hover:border-blue-500 text-slate-800 dark:text-slate-100 text-xs font-semibold inline-flex items-center justify-center gap-1.5"
            >
              <BookOpen className="w-3.5 h-3.5 text-blue-600 dark:text-sky-400" />
              测这个专题
            </button>
          </div>

          {/* Card 2C: Mistake Recovery Recheck */}
          <div className="rounded-2xl bg-white dark:bg-slate-900 border border-amber-200/80 dark:border-amber-900/50 shadow-card p-5 flex flex-col justify-between gap-4">
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">错题康复复测</h3>
                <span className="px-2 py-0.5 rounded bg-amber-50 dark:bg-amber-950/60 text-[11px] font-mono font-semibold text-amber-700 dark:text-amber-300">
                  15 分钟
                </span>
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
                {weaknessCount > 0
                  ? `错题本里还有 ${weaknessCount} 道待过关。专门挑这些考点换一批新题，独立做对才算真康复。`
                  : '目前错题本挺干净，也可以随时拿你正在练的考点换新题抽查一遍。'}
              </p>
            </div>
            <button
              type="button"
              disabled={startingPreset !== null}
              onClick={() => void handleStartPreset('weakness_15')}
              className="w-full h-9 rounded-lg bg-amber-500 hover:bg-amber-600 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center justify-center gap-1.5"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              {startingPreset === 'weakness_15' ? '正在挑新题...' : '换新题复测薄弱点'}
            </button>
          </div>
        </div>
      </section>

      {/* ================================================================= */}
      {/* Scenario 3: Full Coding Placement (Age-Smart Folding!)            */}
      {/* ================================================================= */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-bold text-slate-800 dark:text-slate-100 flex items-center gap-1.5">
            <Code2 className="w-4 h-4 text-blue-600 dark:text-sky-400" />
            上机综合定级（独立写对能直接跳过已会的课）
          </h2>
          {hiddenFullCount > 0 && (
            <button
              type="button"
              onClick={() => setShowAllFullPresets((v) => !v)}
              className="text-xs font-medium text-blue-600 dark:text-sky-400 hover:underline inline-flex items-center gap-1"
            >
              {showAllFullPresets ? (
                <>
                  只看适合我现在的
                  <ChevronUp className="w-3.5 h-3.5" />
                </>
              ) : (
                <>
                  展开全部 {fullPresetsAll.length} 套定级卷
                  <ChevronDown className="w-3.5 h-3.5" />
                </>
              )}
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {visibleFullPresets.map((preset) => {
            const isRecommended = preset.code === recCode || preset.code === presetsData?.recommended_preset;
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
                      <h3 className="text-base font-bold text-slate-900 dark:text-white">
                        {preset.name}
                      </h3>
                      {isRecommended && (
                        <span className="px-2 py-0.5 rounded bg-blue-600 text-white text-[11px] font-semibold">
                          适合你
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
                      读代码/概念 {preset.objective_count} 题 ({preset.objective_max_score}分)
                    </span>
                    <span className="px-2.5 py-1 rounded-lg bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-300 font-medium tabular-nums">
                      上机编程 {preset.coding_count} 题 ({preset.coding_max_score}分)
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
                    {busy ? '组卷中...' : '开始测'}
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* History & Progress Strip */}
      {presetsData?.recent_sessions && presetsData.recent_sessions.length > 0 && (
        <section className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 shadow-card overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex items-center justify-between">
            <span className="text-sm font-bold text-slate-900 dark:text-white">
              之前的体检记录（点开可以随时复盘错题）
            </span>
            <span className="text-xs text-slate-400">
              共 {presetsData.recent_sessions.length} 次
            </span>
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
                  <span className="text-slate-500">客观 {s.objective_score}</span>
                  <span className="text-slate-500">编程 {s.coding_score}</span>
                  <span className="font-mono font-bold text-slate-900 dark:text-white">
                    {s.total_score}/{s.max_score}
                  </span>
                  <button
                    type="button"
                    onClick={() => void handleOpenSession(s.id)}
                    className="text-blue-600 dark:text-sky-400 font-semibold hover:underline"
                  >
                    看体检报告
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* ================================================================= */}
      {/* Adaptive Quick Placement Modal (with "拿不准" & "还没学过" & 4-bucket readout) */}
      {/* ================================================================= */}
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
                  快速摸底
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
                        摸底结果记下来啦
                      </span>
                      <span className="font-mono text-xs font-bold text-blue-600 dark:text-sky-400 tabular-nums">
                        答对 {qpData.correct_count ?? 0} / {qpData.total_questions} 题
                      </span>
                    </div>
                    {qpData.summary && (
                      <p className="text-sm text-slate-700 dark:text-slate-200 leading-relaxed">
                        {qpData.summary}
                      </p>
                    )}
                  </div>

                  {/* 4 Plain-Chinese Topic Pills */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
                    {qpData.solid_topics && qpData.solid_topics.length > 0 && (
                      <div className="rounded-xl bg-emerald-50/60 dark:bg-emerald-950/20 border border-emerald-200/80 dark:border-emerald-900 p-3 space-y-1">
                        <div className="font-bold text-emerald-700 dark:text-emerald-300">答得挺稳</div>
                        <div className="text-slate-700 dark:text-slate-200">
                          {qpData.solid_topics.join('、')}
                        </div>
                      </div>
                    )}
                    {qpData.shaky_topics && qpData.shaky_topics.length > 0 && (
                      <div className="rounded-xl bg-amber-50/60 dark:bg-amber-950/20 border border-amber-200/80 dark:border-amber-900 p-3 space-y-1">
                        <div className="font-bold text-amber-700 dark:text-amber-300">答对了但拿不准</div>
                        <div className="text-slate-700 dark:text-slate-200">
                          {qpData.shaky_topics.join('、')}
                        </div>
                      </div>
                    )}
                    {qpData.weak_topics && qpData.weak_topics.length > 0 && (
                      <div className="rounded-xl bg-rose-50/60 dark:bg-rose-950/20 border border-rose-200/80 dark:border-rose-900 p-3 space-y-1">
                        <div className="font-bold text-rose-700 dark:text-rose-300">回头补一补</div>
                        <div className="text-slate-700 dark:text-slate-200">
                          {qpData.weak_topics.join('、')}
                        </div>
                      </div>
                    )}
                    {qpData.unlearned_topics && qpData.unlearned_topics.length > 0 && (
                      <div className="rounded-xl bg-slate-50 dark:bg-slate-800/50 border border-slate-200 dark:border-slate-700 p-3 space-y-1">
                        <div className="font-bold text-slate-600 dark:text-slate-300">还没学到</div>
                        <div className="text-slate-600 dark:text-slate-300">
                          {qpData.unlearned_topics.join('、')}
                        </div>
                      </div>
                    )}
                  </div>

                  {firstMiss?.prompt_md && (
                    <div className="rounded-xl border border-slate-200 dark:border-slate-800 p-3.5 space-y-2 text-sm">
                      <h3 className="text-xs font-bold text-slate-700 dark:text-slate-200">
                        顺手看懂刚才错的这一题
                      </h3>
                      <Suspense fallback={<PageLoader compact />}>
                        <MarkdownRenderer content={firstMiss.prompt_md} enableSelectionAsk={false} />
                      </Suspense>
                      <p className="text-xs sm:text-sm leading-relaxed text-slate-600 dark:text-slate-300">
                        {firstMiss.explanation}
                      </p>
                    </div>
                  )}

                  <div className="flex flex-wrap items-center justify-end gap-2.5 pt-2">
                    <button
                      type="button"
                      onClick={() => {
                        setQpOpen(false);
                        navigate(qpData.recommended_route || '/student/learn');
                      }}
                      className="h-9 px-4 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200"
                    >
                      先直接去学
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
                        去做「{qpData.recommended_preset_name || qpData.recommended_preset}」上机定级
                        <ArrowRight className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              ) : qpData?.current_question ? (
                <div className="space-y-4">
                  <div className="flex items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
                    <span>别紧张，没学过的直接点最下面“跳过”就行。</span>
                    {qpData.current_question.topic_label && (
                      <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                        {qpData.current_question.topic_label}
                      </span>
                    )}
                  </div>

                  <Suspense fallback={<PageLoader compact />}>
                    <MarkdownRenderer
                      content={qpData.current_question.prompt_md}
                      className={isYoung ? 'text-base' : 'text-sm'}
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

                  <label className="inline-flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={qpUncertain}
                      onChange={(e) => setQpUncertain(e.target.checked)}
                      className="rounded border-slate-300 text-amber-500 focus:ring-amber-400"
                    />
                    <span>这题我有点拿不准（先勾一下再选答案）</span>
                  </label>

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
                    <button
                      type="button"
                      disabled={qpLoading}
                      onClick={() => void handleAnswerQuickPlacement(qpData.current_question!.id, '?')}
                      className="w-full rounded-xl border border-dashed border-slate-300 dark:border-slate-600 py-3 text-sm text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800"
                    >
                      还没学过，跳过这题
                    </button>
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
