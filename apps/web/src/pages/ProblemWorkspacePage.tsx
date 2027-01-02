import React, { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowLeft,
  BookMarked,
  BookOpen,
  Bug,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  Copy,
  Lightbulb,
  ListChecks,
  Lock,
  Play,
  RotateCcw,
  Save,
  Send,
  Shuffle,
  Sparkles,
  XCircle,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CodeRunResponse,
  ProblemDetail,
  ProblemSolutionItem,
  PromptRunResponse,
  SubmissionDetail,
} from '@/types/api';
import { highlightCppLine } from '@/lib/cppHighlight';
import { useAuthStore } from '@/stores/authStore';
import { useAiTutorStore } from '@/stores/aiTutorStore';
import { PageLoader } from '@/components/ui/PageLoader';
import { DifficultyStars, VerdictBadge } from '@/components/ui/StatusBadge';
import { SplitPane } from '@/components/ui/SplitPane';
import { HydroObjectiveRenderer, type ObjectiveAnswers } from '@/components/HydroObjectiveRenderer';
import { AiTutorDrawer } from '@/components/AiTutorDrawer';
import { MistakeReflectionBar } from '@/components/MistakeReflectionBar';
import {
  CheckConfidence, CodingRecovery, PausedPractice, isOrdinaryPractice, normalizeOutputLines, type Confidence,
} from '@/components/CodingRecovery';
import { FriendlyErrorCard } from '@/components/FriendlyErrorCard';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));
const CodeEditor = lazy(() => import('@/components/CodeEditor'));
const TemplateCheatsheetDrawer = lazy(() => import('@/components/TemplateCheatsheetDrawer'));
const StressTestModal = lazy(() => import('@/components/StressTestModal'));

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

function formatPublicSourceSeries(series?: string): string | null {
  if (!series) return null;
  const trimmed = series.trim();
  if (!trimmed) return null;
  if (/^[a-z0-9]+(_[a-z0-9]+)+$/i.test(trimmed)) return null;
  return trimmed;
}

function isCppLanguage(lang: string): boolean {
  const low = lang.toLowerCase();
  return low.startsWith('cpp') || low === 'c' || low.startsWith('cc');
}

function hasUsableSolutions(sols: ProblemSolutionItem[] | undefined): boolean {
  return Boolean(
    sols && sols.some((s) => Boolean(s.std_code?.trim() || s.six_part_analysis))
  );
}

function LearningFeedback({ result }: { result: SubmissionDetail }) {
  if (!result.learning?.message) return null;
  return (
    <div role="status" className="text-sm leading-6 text-blue-800 dark:text-sky-200">
      {result.learning.message}
      {result.learning.review_resolved && (
        <a className="ml-2 underline" href="/student/practice?tab=mistakes">回到错题本</a>
      )}
    </div>
  );
}

function reviewSource(search: string) {
  return new URLSearchParams(search).get('mistake') || undefined;
}

interface SampleBatchResult {
  index: number;
  input: string;
  expected: string;
  actual: string;
  status: string;
  matched: boolean;
  time_ms: number;
  compile_output?: string;
  stderr?: string;
  friendly_error?: CodeRunResponse['friendly_error'];
}

const ProblemSolutionPanel: React.FC<{
  solutions: ProblemSolutionItem[];
  unlocked: boolean;
  onOpenTutor: () => void;
}> = ({ solutions, unlocked, onOpenTutor }) => {
  const [solIdx, setSolIdx] = useState(0);
  const [openStep, setOpenStep] = useState<number>(0);
  const [copiedStd, setCopiedStd] = useState(false);

  if (!unlocked) {
    return (
      <div
        data-testid="problem-solution-locked"
        className="rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/60 p-8 text-center space-y-3"
      >
        <div className="w-10 h-10 rounded-full bg-slate-200/80 dark:bg-slate-800 text-slate-500 flex items-center justify-center mx-auto">
          <Lock className="w-5 h-5" />
        </div>
        <div className="text-sm font-semibold text-slate-800 dark:text-slate-100">
          先交一次自己的做法，再看题解
        </div>
        <div className="text-xs text-slate-500 dark:text-slate-400">
          哪怕只写出了前几步，也可以先试着运行，看看结果和你想的一样吗。
        </div>
        <button
          type="button"
          onClick={onOpenTutor}
          className="h-8 px-3.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 text-xs font-medium text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5"
        >
          <Sparkles className="w-3.5 h-3.5 text-blue-600" />
          不知道怎么往下写？先看提示
        </button>
      </div>
    );
  }

  if (!solutions || solutions.length === 0) {
    return (
      <div className="py-12 text-center text-xs text-slate-400">
        这道题还没有题解。可以点“问老师”，说说你卡在哪一步。
      </div>
    );
  }

  const activeSol = solutions[solIdx] || solutions[0];
  const analysis = activeSol?.six_part_analysis || {};
  const breakdown = analysis.problem_breakdown || '';
  const bottleneck = analysis.brute_force_bottleneck || analysis.naive_bottleneck || '';
  const derivation = analysis.core_insight_walkthrough || analysis.core_derivation || '';
  const pitfalls = Array.isArray(analysis.pitfalls) ? analysis.pitfalls : [];
  const codeNotes = analysis.annotated_code_notes || analysis.code_walkthrough || '';
  const mantra = analysis.pattern_mantra || '';
  const fallbackEditorial = analysis.editorial_md || '';

  const steps = [
    { key: 'breakdown', label: '1. 题意拆解', content: breakdown },
    { key: 'bottleneck', label: '2. 直观想法', content: bottleneck },
    { key: 'derivation', label: '3. 解题思路', content: derivation },
    {
      key: 'pitfalls',
      label: '4. 避坑提醒',
      content: pitfalls.length > 0 ? pitfalls.map((p) => `- ${p}`).join('\n') : '',
    },
    {
      key: 'code',
      label: '5. 参考代码',
      content: activeSol?.std_code || codeNotes ? '__CODE__' : '',
    },
    { key: 'mantra', label: '6. 做题口诀', content: mantra },
  ].filter((s) => Boolean(s.content));

  return (
    <div data-testid="problem-solution-unlocked" className="space-y-4">
      {solutions.length > 1 && (
        <div className="flex flex-wrap items-center gap-1.5">
          {solutions.map((s, idx) => (
            <button
              key={s.id || idx}
              type="button"
              onClick={() => {
                setSolIdx(idx);
                setOpenStep(0);
              }}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                idx === solIdx
                  ? 'bg-blue-600 text-white shadow-sm'
                  : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-700'
              }`}
            >
              {s.approach_name || `解法 ${idx + 1}`}
            </button>
          ))}
        </div>
      )}

      {activeSol && (activeSol.time_complexity || activeSol.space_complexity) && (
        <div className="flex flex-wrap items-center gap-3 text-xs font-mono text-slate-500 dark:text-slate-400">
          {activeSol.time_complexity && <span>时间 {activeSol.time_complexity}</span>}
          {activeSol.space_complexity && <span>空间 {activeSol.space_complexity}</span>}
        </div>
      )}

      {steps.length > 0 ? (
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 divide-y divide-slate-100 dark:divide-slate-800 overflow-hidden">
          {steps.map((step, idx) => {
            const isOpen = openStep === idx;
            return (
              <div key={step.key}>
                <button
                  type="button"
                  onClick={() => setOpenStep(isOpen ? -1 : idx)}
                  className="w-full px-4 py-3 flex items-center justify-between text-left hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
                >
                  <span className="inline-flex items-center gap-2 text-xs font-semibold text-slate-800 dark:text-slate-100">
                    {step.key === 'pitfalls' ? (
                      <AlertTriangle className="w-3.5 h-3.5 text-amber-500" />
                    ) : step.key === 'code' ? (
                      <Code2 className="w-3.5 h-3.5 text-blue-600" />
                    ) : step.key === 'mantra' ? (
                      <Sparkles className="w-3.5 h-3.5 text-indigo-500" />
                    ) : step.key === 'derivation' ? (
                      <Lightbulb className="w-3.5 h-3.5 text-emerald-600" />
                    ) : (
                      <BookOpen className="w-3.5 h-3.5 text-slate-400" />
                    )}
                    {step.label}
                  </span>
                  {isOpen ? (
                    <ChevronDown className="w-4 h-4 text-slate-400" />
                  ) : (
                    <ChevronRight className="w-4 h-4 text-slate-400" />
                  )}
                </button>
                {isOpen && (
                  <div className="px-4 pb-4 pt-1 min-w-0 overflow-x-auto">
                    {step.key === 'code' ? (
                      <div className="space-y-3">
                        {codeNotes && (
                          <Suspense fallback={<PageLoader compact />}>
                            <MarkdownRenderer content={codeNotes} className="text-sm" />
                          </Suspense>
                        )}
                        {activeSol.std_code && (
                          <div className="rounded-xl bg-[#0F172A] border border-slate-800 overflow-hidden shadow-sm">
                            <div className="px-3.5 py-2 border-b border-slate-800 bg-slate-900/90 flex items-center justify-between gap-2">
                              <span className="text-[11px] font-mono font-semibold text-sky-300">
                                C++17 参考代码
                              </span>
                              <button
                                type="button"
                                onClick={() => {
                                  navigator.clipboard
                                    ?.writeText(activeSol.std_code || '')
                                    .then(() => {
                                      setCopiedStd(true);
                                      setTimeout(() => setCopiedStd(false), 1400);
                                    });
                                }}
                                className="h-6 px-2 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] font-medium inline-flex items-center gap-1"
                              >
                                {copiedStd ? (
                                  <Check className="w-3 h-3 text-emerald-400" />
                                ) : (
                                  <Copy className="w-3 h-3" />
                                )}
                                {copiedStd ? '已复制' : '复制代码'}
                              </button>
                            </div>
                            <div className="overflow-x-auto py-3 px-2 font-mono text-[13px] leading-6">
                              {activeSol.std_code
                                .replace(/\r\n/g, '\n')
                                .split('\n')
                                .map((line, lIdx) => (
                                  <div
                                    key={lIdx}
                                    className="flex items-start gap-3 px-2 hover:bg-slate-800/45 rounded"
                                  >
                                    <span className="w-7 text-right text-slate-500 select-none shrink-0 tabular-nums text-xs leading-6">
                                      {lIdx + 1}
                                    </span>
                                    <span className="whitespace-pre text-slate-100">
                                      {highlightCppLine(line)}
                                    </span>
                                  </div>
                                ))}
                            </div>
                          </div>
                        )}
                      </div>
                    ) : (
                      <Suspense fallback={<PageLoader compact />}>
                        <MarkdownRenderer content={step.content} className="text-sm" />
                      </Suspense>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      ) : fallbackEditorial ? (
        <Suspense fallback={<PageLoader compact />}>
          <MarkdownRenderer content={fallbackEditorial} className="text-sm" />
        </Suspense>
      ) : null}
    </div>
  );
};

// 1. Objective Workbench (OI Objective + LLM Theory Objective)
const ObjectiveWorkbench: React.FC<{
  problem: ProblemDetail;
  embedded?: boolean;
  onSubmitted?: (sub: SubmissionDetail) => void;
}> = ({ problem, embedded = false, onSubmitted }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const useDockedAi = location.pathname.startsWith('/student');
  const aiOpen = useAiTutorStore((s) => s.open);
  const toggleAiOpen = useAiTutorStore((s) => s.toggleOpen);
  const [answers, setAnswers] = useState<ObjectiveAnswers>({});
  const [submitting, setSubmitting] = useState(false);
  const [submission, setSubmission] = useState<SubmissionDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [localTutorOpen, setLocalTutorOpen] = useState(false);

  useEffect(() => {
    if (!useDockedAi) return;
    useAiTutorStore.getState().setContext({
      problemId: problem.id,
      lessonId: null,
      code: null,
      lastVerdict: submission?.verdict ?? null,
      contextLabel: `${problem.pid} · ${problem.title}`,
    });
  }, [useDockedAi, problem.id, problem.pid, problem.title, submission?.verdict]);

  const handleSubmit = async () => {
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.submitProblem(problem.id, { answers, review_mistake_id: reviewSource(location.search) });
      setSubmission(res);
      window.dispatchEvent(new Event('student:practice-submitted'));
      onSubmitted?.(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '提交失败');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className={`w-full ${embedded ? 'h-full' : 'h-[calc(100vh-3.5rem)]'} flex overflow-hidden`}
    >
      <div className="flex-1 overflow-y-auto">
        <div className="max-w-4xl mx-auto px-6 py-6 space-y-5">
          {/* Header Bar */}
          <div className="flex items-center justify-between gap-4 pb-4 border-b border-slate-200 dark:border-slate-800">
            <div className="flex items-center gap-3 min-w-0">
              {!embedded && (
                <button
                  type="button"
                  onClick={() => navigate(-1)}
                  className="p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-500 hover:text-slate-900 dark:hover:text-white"
                  aria-label="返回"
                >
                  <ArrowLeft className="w-4 h-4" />
                </button>
              )}
              <div className="min-w-0">
                <div className="flex items-center gap-2 text-xs text-slate-400">
                  <span className="font-mono">{problem.pid}</span>
                  <span>·</span>
                  <span className="truncate">{problem.node_title}</span>
                  <DifficultyStars level={problem.difficulty} />
                </div>
                <h1 className="text-base font-bold text-slate-900 dark:text-white truncate">
                  {problem.title}
                </h1>
              </div>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => (useDockedAi ? toggleAiOpen() : setLocalTutorOpen((o) => !o))}
                className={`h-8 px-3 rounded-lg border text-xs font-medium inline-flex items-center gap-1.5 ${
                  (useDockedAi ? aiOpen : localTutorOpen)
                    ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300'
                    : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300'
                }`}
              >
                <Sparkles className="w-3.5 h-3.5" />
                AI 老师
              </button>
              {submission && (
                <button
                  type="button"
                  onClick={() => {
                    setSubmission(null);
                    setAnswers({});
                  }}
                  className="h-8 px-3 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-600 dark:text-slate-300 inline-flex items-center gap-1"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  重做
                </button>
              )}
              <button
                type="button"
                disabled={submitting}
                onClick={handleSubmit}
                className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                <Send className="w-3.5 h-3.5" />
                {submitting ? '判分中...' : '提交判分'}
              </button>
            </div>
          </div>

          {error && (
            <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-3.5 py-2.5 rounded-lg">
              {error}
            </div>
          )}

          {submission && <LearningFeedback result={submission} />}
          {submission && (
            <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 px-5 py-3.5 flex items-center justify-between shadow-card">
              <div className="flex items-center gap-3">
                <VerdictBadge verdict={submission.verdict} />
                <span className="text-sm font-bold text-slate-900 dark:text-white tabular-nums">
                  {submission.score} / {submission.max_score}
                </span>
                {submission.mastery_delta !== 0 && (
                  <span
                    className={`text-xs font-medium tabular-nums ${
                      submission.mastery_delta > 0 ? 'text-emerald-600' : 'text-amber-600'
                    }`}
                  >
                    掌握度 {submission.mastery_delta > 0 ? '+' : ''}
                    {submission.mastery_delta}
                  </span>
                )}
              </div>
              {submission.added_to_mistakes && (
                <span className="text-xs text-amber-600 dark:text-amber-400">
                  已收录至错题本
                </span>
              )}
            </div>
          )}

          <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/80 dark:border-slate-800 p-6 shadow-card">
            <HydroObjectiveRenderer
              markdown={problem.content_md}
              answers={answers}
              onChange={setAnswers}
              gradeItems={submission?.details?.items ?? null}
              readOnly={Boolean(submission)}
            />
          </div>
        </div>
      </div>

      {!useDockedAi && (
        <AiTutorDrawer
          open={localTutorOpen}
          onClose={() => setLocalTutorOpen(false)}
          problemId={problem.id}
          lastVerdict={submission?.verdict ?? null}
        />
      )}
    </div>
  );
};

// 2. OI Coding Workbench
const CodingWorkbench: React.FC<{
  problem: ProblemDetail;
  embedded?: boolean;
  showTemplatesButton?: boolean;
  onSubmitted?: (sub: SubmissionDetail) => void;
}> = ({ problem, embedded = false, showTemplatesButton = true, onSubmitted }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const useDockedAi = location.pathname.startsWith('/student');
  const setAiOpen = useAiTutorStore((s) => s.setOpen);

  const availableLangs =
    problem.languages && problem.languages.length > 0
      ? problem.languages
      : ['cpp17', 'cpp20', 'python3'];

  const user = useAuthStore((s) => s.user);
  // A legacy key contains only the problem ID. Never import an unowned draft.
  const draftKey = user ? ['oi-draft-v2', user.tenant_id, user.id, problem.id].map(encodeURIComponent).join(':') : null;
  const readSavedDraft = (): { language?: string; code?: string; paused?: boolean } | null => {
    if (!draftKey) return null;
    try {
      const raw = window.localStorage.getItem(draftKey);
      if (!raw) return null;
      const parsed = JSON.parse(raw) as { language?: string; code?: string; paused?: boolean };
      return parsed && typeof parsed === 'object' ? parsed : null;
    } catch {
      return null;
    }
  };

  const practice = isOrdinaryPractice(user, problem, location);
  const [paused, setPaused] = useState(() => practice && readSavedDraft()?.paused === true);
  const pauseRef = useRef(paused);
  const [confidence, setConfidence] = useState<Confidence>(null);
  const [submittedConfidence, setSubmittedConfidence] = useState<Confidence>(null);
  const statement = useRef<HTMLDivElement>(null);
  const sampleVersion = useRef<{ language: string; code: string } | null>(null);

  const [language, setLanguage] = useState<string>(() => {
    const saved = readSavedDraft();
    if (saved?.language && availableLangs.includes(saved.language)) return saved.language;
    return availableLangs[0];
  });
  const [code, setCode] = useState<string>(() => {
    const saved = readSavedDraft();
    if (typeof saved?.code === 'string') return saved.code;
    const starter = problem.starter_code?.[availableLangs[0]];
    if (starter) return starter;
    return availableLangs[0].startsWith('py') ? DEFAULT_PY : DEFAULT_CPP;
  });

  const [openingSolution, setOpeningSolution] = useState(false);
  const [leftTab, setLeftTab] = useState<'statement' | 'solution' | 'history'>('statement');
  const [bottomTab, setBottomTab] = useState<'run' | 'samples' | 'result'>('run');
  const [stdin, setStdin] = useState<string>(problem.samples?.[0]?.input || '');
  const [debugAsan, setDebugAsan] = useState<boolean>(false);
  const [runResult, setRunResult] = useState<CodeRunResponse | null>(null);
  const [running, setRunning] = useState(false);

  const [batchRunning, setBatchRunning] = useState(false);
  const [sampleResults, setSampleResults] = useState<SampleBatchResult[]>([]);
  const [stressTestOpen, setStressTestOpen] = useState(false);
  const [draftSavedAt, setDraftSavedAt] = useState<string | null>(null);
  const [draftWarning, setDraftWarning] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [submission, setSubmission] = useState<SubmissionDetail | null>(null);
  const [showReflection, setShowReflection] = useState(false);
  const [history, setHistory] = useState<SubmissionDetail[]>([]);
  const [solutions, setSolutions] = useState<ProblemSolutionItem[]>(problem.solutions || []);
  const [solutionUnlocked, setSolutionUnlocked] = useState<boolean>(
    Boolean(
      problem.solution_unlocked ||
        problem.user_status?.solved ||
        (problem.user_status?.attempts ?? 0) >= 1
    )
  );
  const [pendingLangSwitch, setPendingLangSwitch] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);
  const [localTutorOpen, setLocalTutorOpen] = useState(false);
  const [templatesOpen, setTemplatesOpen] = useState(false);

  const codeRef = useRef(code);
  const langRef = useRef(language);
  useEffect(() => {
    codeRef.current = code;
    langRef.current = language;
  }, [code, language]);

  // Use the same per-account draft for autosave, taking a break and returning to the lesson.
  const saveNow = (pause: boolean) => {
    if (!draftKey) return false;
    try {
      window.localStorage.setItem(draftKey, JSON.stringify({ language, code, paused: pause }));
      pauseRef.current = pause;
      setDraftWarning(false);
      return true;
    } catch {
      setDraftWarning(true);
      return false;
    }
  };
  const takeBreak = () => {
    if (!saveNow(true)) return;
    setPaused(true);
    if (embedded) {
      // A recommendation can change on refresh. Give a paused attempt its own stable URL.
      const mistake = reviewSource(location.search);
      navigate('/student/problems/' + encodeURIComponent(problem.id)
        + (mistake ? '?mistake=' + encodeURIComponent(mistake) : ''));
    }
  };
  const readLesson = problem.node_id ? () => {
    if (saveNow(paused)) navigate('/student/learn?node=' + encodeURIComponent(problem.node_id) + '&tab=lecture');
  } : undefined;

  // 3-second localStorage draft auto-save to prevent accidental loss on refresh
  useEffect(() => {
    if (!draftKey) return;
    const key = draftKey;
    const saveDraft = () => {
      try {
        window.localStorage.setItem(
          key,
          JSON.stringify({ language: langRef.current, code: codeRef.current, paused: pauseRef.current })
        );
        setDraftWarning(false);
        const now = new Date();
        setDraftSavedAt(
          `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`
        );
      } catch {
        setDraftWarning(true);
      }
    };
    const timer = window.setInterval(saveDraft, 3000);
    window.addEventListener('beforeunload', saveDraft);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('beforeunload', saveDraft);
      saveDraft();
    };
  }, [draftKey]);

  // Keep right-docked AI Teacher synced with live problem code & verdict
  useEffect(() => {
    if (!useDockedAi) return;
    useAiTutorStore.getState().setContext({
      problemId: problem.id,
      lessonId: null,
      code,
      lastVerdict: submission?.verdict ?? null,
      contextLabel: `${problem.pid} · ${problem.title}`,
    });
  }, [useDockedAi, problem.id, problem.pid, problem.title, code, submission?.verdict]);

  useEffect(() => {
    setSolutions(problem.solutions || []);
    setSolutionUnlocked(
      Boolean(
        problem.solution_unlocked ||
          problem.user_status?.solved ||
          (problem.user_status?.attempts ?? 0) >= 1
      )
    );
  }, [problem]);

  // Ensure unlocked solution tab NEVER shows empty if initial problem payload omitted solution bodies
  useEffect(() => {
    if (leftTab === 'solution' && solutionUnlocked && !hasUsableSolutions(solutions)) {
      api
        .getProblem(problem.id)
        .then((fresh) => {
          if (hasUsableSolutions(fresh.solutions)) {
            setSolutions(fresh.solutions || []);
          }
        })
        .catch(() => {});
    }
  }, [leftTab, solutionUnlocked, solutions, problem.id]);

  useEffect(() => {
    if (leftTab === 'history') {
      api
        .getSubmissions({ problem_id: problem.id, limit: 20 })
        .then(setHistory)
        .catch(() => {});
    }
  }, [leftTab, problem.id, submission]);

  const getStarterForLang = (targetLang: string): string => {
    const starter = problem.starter_code?.[targetLang];
    if (starter) return starter;
    return targetLang.startsWith('py') ? DEFAULT_PY : DEFAULT_CPP;
  };

  const handleLanguageChange = (nextLang: string, forceReset = false) => {
    if (forceReset) {
      const resetCode = getStarterForLang(nextLang);
      setLanguage(nextLang);
      setCode(resetCode);
      setPendingLangSwitch(null);
      try {
        if (draftKey) window.localStorage.removeItem(draftKey);
      } catch {
        // ignore
      }
      return;
    }
    if (nextLang === language) return;
    // Preserve edited code seamlessly when switching between C++17 and C++20
    if (isCppLanguage(language) && isCppLanguage(nextLang)) {
      setLanguage(nextLang);
      return;
    }
    const currentStarter = getStarterForLang(language);
    const isUntouched = !code.trim() || code.trim() === currentStarter.trim();
    if (isUntouched) {
      setLanguage(nextLang);
      setCode(getStarterForLang(nextLang));
    } else {
      setPendingLangSwitch(nextLang);
    }
  };

  const handleRun = async () => {
    setRunning(true);
    setError(null);
    setBottomTab('run');
    try {
      const res = await api.runProblemCode(problem.id, {
        language,
        code,
        stdin,
        debug_asan: isCppLanguage(language) ? debugAsan : false,
      });
      setRunResult(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '运行失败');
    } finally {
      setRunning(false);
    }
  };

  const handleRunAllSamples = async () => {
    const samples = problem.samples || [];
    if (samples.length === 0 || batchRunning) return;
    setBatchRunning(true);
    setError(null);
    setBottomTab('samples');
    try {
      const results: SampleBatchResult[] = [];
      for (let idx = 0; idx < samples.length; idx++) {
        const s = samples[idx];
        const res = await api.runProblemCode(problem.id, {
          language,
          code,
          stdin: s.input,
          debug_asan: isCppLanguage(language) ? debugAsan : false,
        });
        const actual = res.stdout || '';
        const matched =
          res.status === 'OK' &&
          normalizeOutputLines(actual).join('\n') === normalizeOutputLines(s.output).join('\n');
        results.push({
          index: idx,
          input: s.input,
          expected: s.output,
          actual,
          status: res.status,
          matched,
          time_ms: res.time_ms,
          compile_output: res.compile_output,
          stderr: res.stderr,
          friendly_error: res.friendly_error,
        });
        if (res.status === 'CE') break;
      }
      sampleVersion.current = { language, code };
      setSampleResults(results);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '批量运行样例失败');
    } finally {
      setBatchRunning(false);
    }
  };

  const handleSubmit = async () => {
    if (openingSolution || submitting) return;
    setSubmitting(true);
    setError(null);
    setBottomTab('result');
    try {
      const res = await api.submitProblem(problem.id, { language, code, review_mistake_id: reviewSource(location.search) });
      setSubmission(res);
      setSubmittedConfidence(confidence);
      setConfidence(null);
      window.dispatchEvent(new Event('student:practice-submitted'));
      if (leftTab === 'solution') setLeftTab('statement');
      if (res.learning?.kind !== 'unverified') setSolutionUnlocked(true);
      onSubmitted?.(res);
      setShowReflection(Boolean(res.needs_reflection));
      if (res.learning?.kind !== 'unverified' && !hasUsableSolutions(solutions)) {
        api
          .getProblem(problem.id)
          .then((fresh) => {
            if (hasUsableSolutions(fresh.solutions)) {
              setSolutions(fresh.solutions || []);
            }
          })
          .catch(() => {});
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '评测失败');
    } finally {
      setSubmitting(false);
    }
  };

  const copySample = (text: string, idx: number) => {
    navigator.clipboard?.writeText(text).then(() => {
      setCopiedIdx(idx);
      setTimeout(() => setCopiedIdx(null), 1200);
    });
  };

  const checkedSamples = sampleVersion.current?.code === code && sampleVersion.current?.language === language
    ? sampleResults : [];
  const recovery = (result?: SubmissionDetail) => (
    practice && <CodingRecovery
      key={result?.id ?? 'sample'}
      problem={problem}
      result={result}
      confidence={result ? submittedConfidence : null}
      samples={checkedSamples}
      onPause={takeBreak}
      onRead={readLesson}
      onStatement={() => {
        setLeftTab('statement');
        statement.current?.scrollTo({ top: 0 });
      }}
      onLoad={input => {
        setStdin(input);
        setRunResult(null);
        setBottomTab('run');
      }}
    />
  );

  const leftPane = (
    <div className="h-full flex flex-col bg-white dark:bg-slate-900">
      <div className="px-4 h-11 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          {!embedded && (
            <button
              type="button"
              data-testid="problem-back-btn"
              onClick={() => navigate(-1)}
              className="p-1 rounded-md text-slate-400 hover:text-slate-800 dark:hover:text-white"
              aria-label="返回"
            >
              <ArrowLeft className="w-4 h-4" />
            </button>
          )}
          <span className="font-mono text-xs text-slate-400 shrink-0">{problem.pid}</span>
          <h1 className="text-sm font-semibold text-slate-900 dark:text-white truncate">
            {problem.title}
          </h1>
        </div>

        <div className="inline-flex p-0.5 rounded-md bg-slate-100 dark:bg-slate-800 shrink-0 text-xs">
          <button
            type="button"
            onClick={() => setLeftTab('statement')}
            className={`px-2.5 py-1 rounded font-medium ${
              leftTab === 'statement'
                ? 'bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm'
                : 'text-slate-500'
            }`}
          >
            题面
          </button>
          <button
            type="button"
            data-testid="problem-solution-tab"
            disabled={openingSolution || submitting}
            onClick={async () => {
              if (!solutionUnlocked || !useDockedAi || leftTab === 'solution') {
                setLeftTab('solution');
                return;
              }
              setOpeningSolution(true);
              setError(null);
              try {
                await api.recordSolutionView(problem.id);
                setLeftTab('solution');
              } catch {
                setError('这次没能打开题解，稍后再试。你的代码还在。');
              } finally {
                setOpeningSolution(false);
              }
            }}
            className={`px-2.5 py-1 rounded font-medium inline-flex items-center gap-1 ${
              leftTab === 'solution'
                ? 'bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm'
                : 'text-slate-500'
            }`}
          >
            {!solutionUnlocked && <Lock className="w-3 h-3 text-slate-400" />}
            题解
          </button>
          <button
            type="button"
            onClick={() => setLeftTab('history')}
            className={`px-2.5 py-1 rounded font-medium ${
              leftTab === 'history'
                ? 'bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm'
                : 'text-slate-500'
            }`}
          >
            提交记录
          </button>
        </div>
      </div>

      <div ref={statement} className="flex-1 overflow-y-auto px-5 py-4">
        {leftTab === 'statement' ? (
          <div className="space-y-5">
            <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400 tabular-nums">
              {problem.cognitive_level && (
                <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 font-mono font-semibold text-slate-700 dark:text-slate-200">
                  {problem.cognitive_level}
                </span>
              )}
              {problem.difficulty_rating ? (
                <span className="px-1.5 py-0.5 rounded bg-blue-50 dark:bg-blue-950/60 font-mono font-semibold text-blue-700 dark:text-blue-300">
                  R{problem.difficulty_rating}
                </span>
              ) : null}
              {problem.quality_tier && (
                <span className="px-1.5 py-0.5 rounded bg-amber-50 dark:bg-amber-950/60 font-semibold text-amber-700 dark:text-amber-300">
                  {problem.quality_tier}级
                </span>
              )}
              {formatPublicSourceSeries(problem.source_series) && (
                <span>{formatPublicSourceSeries(problem.source_series)}</span>
              )}
              {problem.time_limit_ms && <span>{problem.time_limit_ms}ms</span>}
              {problem.memory_limit_mb && <span>{problem.memory_limit_mb}MB</span>}
              <DifficultyStars level={problem.difficulty} />
              {problem.node_title && <span>{problem.node_title}</span>}
            </div>

            <Suspense fallback={<PageLoader compact />}>
              <MarkdownRenderer content={problem.content_md} />
            </Suspense>
            {practice && <CheckConfidence value={confidence} onChange={setConfidence} busy={submitting} />}

            {problem.samples && problem.samples.length > 0 && (
              <div className="space-y-3 pt-2">
                {problem.samples.map((sample, idx) => (
                  <div
                    key={idx}
                    className="rounded-lg border border-slate-200 dark:border-slate-800 overflow-hidden"
                  >
                    <div className="px-3 py-1.5 bg-slate-50 dark:bg-slate-800/60 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs">
                      <span className="font-semibold text-slate-600 dark:text-slate-300">
                        样例 #{idx + 1}
                      </span>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => {
                            setStdin(sample.input);
                            setBottomTab('run');
                          }}
                          className="text-blue-600 dark:text-blue-400 hover:underline font-medium"
                        >
                          载入自测
                        </button>
                        <button
                          type="button"
                          onClick={() => copySample(sample.input, idx)}
                          className="inline-flex items-center gap-1 text-slate-500 hover:text-slate-800 dark:hover:text-white"
                        >
                          {copiedIdx === idx ? (
                            <Check className="w-3 h-3 text-emerald-500" />
                          ) : (
                            <Copy className="w-3 h-3" />
                          )}
                          复制输入
                        </button>
                      </div>
                    </div>
                    <div className="grid grid-cols-2 divide-x divide-slate-200 dark:divide-slate-800 text-xs font-mono">
                      <pre className="p-3 bg-white dark:bg-slate-950 overflow-x-auto whitespace-pre-wrap">
                        {sample.input}
                      </pre>
                      <pre className="p-3 bg-white dark:bg-slate-950 overflow-x-auto whitespace-pre-wrap">
                        {sample.output}
                      </pre>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        ) : leftTab === 'solution' ? (
          <ProblemSolutionPanel
            solutions={solutions}
            unlocked={solutionUnlocked}
            onOpenTutor={() => (useDockedAi ? setAiOpen(true) : setLocalTutorOpen(true))}
          />
        ) : (
          <div className="space-y-2">
            {history.length === 0 ? (
              <div className="py-12 text-center text-xs text-slate-400">暂无提交记录</div>
            ) : (
              history.map((sub) => (
                <button
                  key={sub.id}
                  type="button"
                  onClick={async () => {
                    setBottomTab('result');
                    try {
                      const full = await api.getSubmission(sub.id);
                      setSubmission(full);
                    } catch {
                      setSubmission(sub);
                    }
                  }}
                  className="w-full text-left px-3.5 py-2.5 rounded-lg border border-slate-200 dark:border-slate-800 hover:border-blue-400 flex items-center justify-between text-xs"
                >
                  <div className="flex items-center gap-2.5">
                    <VerdictBadge verdict={sub.verdict} />
                    <span className="font-semibold tabular-nums">
                      {sub.score}/{sub.max_score}
                    </span>
                    {sub.time_ms !== null && (
                      <span className="text-slate-400 tabular-nums">{sub.time_ms}ms</span>
                    )}
                  </div>
                  <span className="text-slate-400 tabular-nums">
                    {new Date(sub.created_at).toLocaleTimeString('zh-CN', {
                      hour: '2-digit',
                      minute: '2-digit',
                    })}
                  </span>
                </button>
              ))
            )}
          </div>
        )}
      </div>
    </div>
  );

  const rightPane = (
    <div className="h-full flex flex-col bg-white dark:bg-slate-900">
      {/* Editor Toolbar */}
      <div className="px-3 py-1 min-h-11 border-b border-slate-200 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2">
          <select
            aria-label="选择编程语言"
            value={language}
            onChange={(e) => handleLanguageChange(e.target.value)}
            className="h-7 px-2 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs font-mono text-slate-700 dark:text-slate-200 focus:outline-none focus:border-blue-500"
          >
            {availableLangs.map((lang) => (
              <option key={lang} value={lang}>
                {lang}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => handleLanguageChange(language, true)}
            className="h-7 px-2 rounded-md text-xs text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
            title="重置模板"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
          {isCppLanguage(language) && (
            <button
              type="button"
              data-testid="asan-debug-toggle"
              onClick={() => setDebugAsan((v) => !v)}
              title="开启 ASan/UBSan 内存越界与未定义行为检测（仅自测生效）"
              className={`h-7 px-2 rounded-md border text-[11px] font-medium inline-flex items-center gap-1 transition-colors ${
                debugAsan
                  ? 'border-amber-400 bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300'
                  : 'border-slate-200 dark:border-slate-700 text-slate-500 hover:text-slate-800 dark:hover:text-slate-200'
              }`}
            >
              <Bug className="w-3 h-3" />
              <span className="hidden xl:inline">ASan</span>
            </button>
          )}
          {draftSavedAt && (
            <span
              className="hidden 2xl:inline-flex items-center gap-1 text-[11px] text-slate-400 tabular-nums"
              title="本地草稿每 3 秒自动保存"
            >
              <Save className="w-3 h-3 text-emerald-500" />
              {draftSavedAt}
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={running}
            onClick={handleRun}
            className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-medium text-slate-700 dark:text-slate-200 inline-flex items-center gap-1 disabled:opacity-50"
          >
            <Play className="w-3 h-3" />
            {running ? '运行中' : '运行'}
          </button>
          {problem.samples && problem.samples.length > 0 && (
            <button
              type="button"
              data-testid="run-all-samples-btn"
              disabled={batchRunning}
              onClick={() => void handleRunAllSamples()}
              title="一键运行全部样例并逐行 Diff 比对"
              className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-xs font-medium text-slate-700 dark:text-slate-200 inline-flex items-center gap-1 disabled:opacity-50"
            >
              <ListChecks className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              <span className="hidden sm:inline">
                {batchRunning ? '测样例...' : '测全部样例'}
              </span>
            </button>
          )}
          <button
            type="button"
            data-testid="open-stress-test-btn"
            onClick={() => setStressTestOpen(true)}
            title="在线随机对拍（暴力代码 + 数据生成器找 Hack 样例）"
            className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-xs font-medium text-slate-600 dark:text-slate-300 inline-flex items-center gap-1"
          >
            <Shuffle className="w-3.5 h-3.5 text-indigo-600 dark:text-indigo-400" />
            <span className="hidden xl:inline">对拍</span>
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={handleSubmit}
            className="h-7 px-3.5 rounded-md bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1"
          >
            <Send className="w-3 h-3" />
            {submitting ? '评测中...' : '提交评测'}
          </button>
          {showTemplatesButton && (
            <button
              type="button"
              data-testid="workspace-templates-btn"
              onClick={() => setTemplatesOpen(true)}
              className="h-7 px-2.5 rounded-md border border-slate-200 dark:border-slate-700 hover:border-blue-500 text-xs font-medium text-slate-600 dark:text-slate-300 inline-flex items-center gap-1"
              title="打开全站 68 节 C++17 模板速查手册"
            >
              <BookMarked className="w-3.5 h-3.5 text-blue-600 dark:text-sky-400" />
              <span className="hidden lg:inline">模板速查</span>
            </button>
          )}
          {!useDockedAi && (
            <button
              type="button"
              onClick={() => setLocalTutorOpen((o) => !o)}
              title="打开/收起 AI 老师"
              className={`h-7 px-2.5 rounded-md border text-xs font-medium inline-flex items-center gap-1 ${
                localTutorOpen
                  ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300'
                  : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300'
              }`}
            >
              <Sparkles className="w-3.5 h-3.5" />
              AI
            </button>
          )}
        </div>
      </div>

      {draftWarning && <p role="alert" className="px-3 py-1 text-sm text-amber-700 dark:text-amber-300">这台电脑暂时存不了草稿。离开前请复制一份代码。</p>}
      {/* Monaco Editor */}
      <div className="relative flex-1 min-h-[240px]">
        <div className="absolute inset-0">
          <Suspense fallback={<PageLoader compact />}>
            <CodeEditor
              value={code}
              onChange={setCode}
              language={language}
              height="100%"
              onRunShortcut={() => void handleRun()}
              onSubmitShortcut={() => void handleSubmit()}
            />
          </Suspense>
        </div>
      </div>

      {/* Bottom Judge / Custom Run Panel */}
      <div className="h-[230px] shrink-0 border-t border-slate-200 dark:border-slate-800 flex flex-col bg-slate-50/50 dark:bg-slate-950/60">
        <div className="px-3.5 h-9 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between shrink-0 bg-white dark:bg-slate-900">
          <div className="flex items-center gap-3 text-xs">
            <button
              type="button"
              onClick={() => setBottomTab('run')}
              className={`h-9 border-b-2 font-medium transition-colors inline-flex items-center gap-1.5 ${
                bottomTab === 'run'
                  ? 'border-blue-600 text-blue-600 dark:text-blue-400'
                  : 'border-transparent text-slate-500'
              }`}
            >
              自测终端
              {debugAsan && isCppLanguage(language) && (
                <span className="px-1 py-0.2 rounded bg-amber-100 dark:bg-amber-950/70 text-amber-700 dark:text-amber-300 text-[10px] font-mono">
                  ASan
                </span>
              )}
            </button>
            {problem.samples && problem.samples.length > 0 && (
              <button
                type="button"
                data-testid="bottom-samples-tab"
                onClick={() => setBottomTab('samples')}
                className={`h-9 border-b-2 font-medium transition-colors inline-flex items-center gap-1.5 ${
                  bottomTab === 'samples'
                    ? 'border-blue-600 text-blue-600 dark:text-blue-400'
                    : 'border-transparent text-slate-500'
                }`}
              >
                样例比对
                {sampleResults.length > 0 && (
                  <span
                    className={`px-1.5 py-0.2 rounded text-[10px] font-mono font-semibold tabular-nums ${
                      sampleResults.every((r) => r.matched)
                        ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                        : 'bg-rose-50 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                    }`}
                  >
                    {sampleResults.filter((r) => r.matched).length}/{sampleResults.length}
                  </span>
                )}
              </button>
            )}
            <button
              type="button"
              onClick={() => setBottomTab('result')}
              className={`h-9 border-b-2 font-medium transition-colors inline-flex items-center gap-1.5 ${
                bottomTab === 'result'
                  ? 'border-blue-600 text-blue-600 dark:text-blue-400'
                  : 'border-transparent text-slate-500'
              }`}
            >
              评测结果
              {submission && <VerdictBadge verdict={submission.verdict} />}
            </button>
          </div>
          {error && <span className="text-xs text-red-600 truncate max-w-[50%]">{error}</span>}
        </div>

        <div className="flex-1 overflow-y-auto p-3">
          {bottomTab === 'run' ? (
            <div className="grid grid-cols-2 gap-3 h-full">
              <div className="flex flex-col h-full">
                <span className="text-[11px] font-medium text-slate-400 mb-1">
                  自定义输入 (stdin)
                </span>
                <textarea
                  value={stdin}
                  onChange={(e) => setStdin(e.target.value)}
                  className="flex-1 w-full rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-2 text-xs font-mono resize-none focus:outline-none focus:border-blue-500"
                />
              </div>
              <div className="flex flex-col h-full min-w-0">
                <div className="flex items-center justify-between text-[11px] font-medium text-slate-400 mb-1">
                  <span>运行输出</span>
                  {runResult && (
                    <span className="inline-flex items-center gap-2 tabular-nums">
                      <VerdictBadge verdict={runResult.status} />
                      <span>{runResult.time_ms}ms</span>
                      <span>{Math.round(runResult.memory_kb / 1024)}MB</span>
                    </span>
                  )}
                </div>
                <pre className="flex-1 rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-2 text-xs font-mono whitespace-pre-wrap overflow-auto text-slate-800 dark:text-slate-200">
                  {runResult
                    ? runResult.compile_output ||
                      runResult.stderr ||
                      runResult.stdout ||
                      '(无输出)'
                    : '—'}
                </pre>
                {runResult && runResult.status !== 'OK' && (
                  <div className="mt-2">
                    <FriendlyErrorCard
                      friendlyError={runResult.friendly_error}
                      verdict={runResult.status}
                      compileOutput={runResult.compile_output}
                      stderr={runResult.stderr}
                    />
                  </div>
                )}
              </div>
            </div>
          ) : bottomTab === 'samples' ? (
            <div data-testid="sample-diff-panel" className="space-y-2.5">
              {!batchRunning && checkedSamples.some(sample => !sample.matched) && recovery()}
              {!batchRunning && practice && sampleResults.length > 0 && !checkedSamples.length && (
                <p className="text-sm text-slate-600 dark:text-slate-300">下面是改代码前的结果。再测一次，看看哪里变了。</p>
              )}
              {batchRunning ? (
                <div className="py-8 text-center text-xs text-slate-400">
                  正在逐个运行全部样例并比对输出...
                </div>
              ) : sampleResults.length === 0 ? (
                <div className="py-8 text-center text-xs text-slate-400">
                  点击上方「测全部样例」一键比对全部样例输入输出
                </div>
              ) : (
                sampleResults.map((sr) => {
                  const expLines = normalizeOutputLines(sr.expected);
                  const actLines = normalizeOutputLines(sr.actual);
                  const maxLines = Math.max(expLines.length, actLines.length);
                  return (
                    <div
                      key={sr.index}
                      className={`rounded-lg border overflow-hidden text-xs ${
                        sr.matched
                          ? 'border-emerald-200 dark:border-emerald-900 bg-white dark:bg-slate-900'
                          : 'border-rose-200 dark:border-rose-900 bg-white dark:bg-slate-900'
                      }`}
                    >
                      <div className="px-3 py-1.5 bg-slate-50/80 dark:bg-slate-800/60 border-b border-slate-200/80 dark:border-slate-800 flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          {sr.matched ? (
                            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                          ) : (
                            <XCircle className="w-3.5 h-3.5 text-rose-500 shrink-0" />
                          )}
                          <span className="font-semibold text-slate-800 dark:text-slate-100">
                            样例 #{sr.index + 1}
                          </span>
                          <span className="text-[11px] font-mono text-slate-400 tabular-nums">
                            {sr.time_ms}ms
                          </span>
                        </div>
                        <span
                          className={`font-semibold text-[11px] ${
                            sr.matched
                              ? 'text-emerald-600 dark:text-emerald-400'
                              : 'text-rose-600 dark:text-rose-400'
                          }`}
                        >
                          {sr.matched
                            ? '完全一致'
                            : sr.status !== 'OK'
                            ? `运行异常 (${sr.status})`
                            : '输出差异'}
                        </span>
                      </div>
                      {sr.status !== 'OK' ? (
                        <div className="p-2.5 space-y-1.5">
                          <FriendlyErrorCard
                            friendlyError={sr.friendly_error}
                            verdict={sr.status}
                            compileOutput={sr.compile_output}
                            stderr={sr.stderr}
                          />
                        </div>
                      ) : !sr.matched ? (
                        <div className="grid grid-cols-2 divide-x divide-slate-200 dark:divide-slate-800 font-mono text-[11px]">
                          <div className="p-2 space-y-0.5">
                            <div className="font-sans text-[10px] text-slate-400 mb-1">
                              预期输出
                            </div>
                            {Array.from({ length: maxLines }).map((_, lIdx) => {
                              const eLine = expLines[lIdx] ?? '';
                              const aLine = actLines[lIdx] ?? '';
                              const diff = eLine !== aLine;
                              return (
                                <div
                                  key={lIdx}
                                  className={`px-1.5 py-0.5 rounded whitespace-pre-wrap ${
                                    diff
                                      ? 'bg-emerald-50 dark:bg-emerald-950/50 text-emerald-800 dark:text-emerald-200'
                                      : 'text-slate-600 dark:text-slate-300'
                                  }`}
                                >
                                  <span className="text-slate-400 mr-2 select-none">
                                    {lIdx + 1}
                                  </span>
                                  {eLine || '∅'}
                                </div>
                              );
                            })}
                          </div>
                          <div className="p-2 space-y-0.5">
                            <div className="font-sans text-[10px] text-slate-400 mb-1">
                              你的输出
                            </div>
                            {Array.from({ length: maxLines }).map((_, lIdx) => {
                              const eLine = expLines[lIdx] ?? '';
                              const aLine = actLines[lIdx] ?? '';
                              const diff = eLine !== aLine;
                              return (
                                <div
                                  key={lIdx}
                                  className={`px-1.5 py-0.5 rounded whitespace-pre-wrap ${
                                    diff
                                      ? 'bg-rose-50 dark:bg-rose-950/50 text-rose-700 dark:text-rose-200'
                                      : 'text-slate-600 dark:text-slate-300'
                                  }`}
                                >
                                  <span className="text-slate-400 mr-2 select-none">
                                    {lIdx + 1}
                                  </span>
                                  {aLine || '∅'}
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      ) : null}
                    </div>
                  );
                })
              )}
            </div>
          ) : submission ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-3 text-xs">
                <VerdictBadge verdict={submission.verdict} />
                <span className="font-bold text-slate-900 dark:text-white tabular-nums">
                  {submission.score} / {submission.max_score}
                </span>
                {submission.time_ms !== null && (
                  <span className="text-slate-500 tabular-nums">{submission.time_ms} ms</span>
                )}
                {submission.memory_kb !== null && (
                  <span className="text-slate-500 tabular-nums">
                    {(submission.memory_kb / 1024).toFixed(1)} MB
                  </span>
                )}
                {submission.mastery_delta !== 0 && (
                  <span
                    className={`font-medium tabular-nums ${
                      submission.mastery_delta > 0 ? 'text-emerald-600' : 'text-amber-600'
                    }`}
                  >
                    掌握度 {submission.mastery_delta > 0 ? '+' : ''}
                    {submission.mastery_delta}
                  </span>
                )}
                {submission.rating_delta !== undefined && submission.rating_delta !== 0 && (
                  <span
                    className={`font-mono font-semibold tabular-nums ${
                      submission.rating_delta > 0 ? 'text-blue-600 dark:text-blue-400' : 'text-slate-500'
                    }`}
                  >
                    Rating {submission.rating_delta > 0 ? '+' : ''}
                    {submission.rating_delta}
                    {submission.new_oi_rating ? ` (${submission.new_oi_rating})` : ''}
                  </span>
                )}
              </div>

              <LearningFeedback result={submission} />
              {!submitting && recovery(submission)}
              {showReflection && (
                <MistakeReflectionBar
                  onSelect={async (tag) => {
                    await api.reflectMistake({
                      problem_id: problem.id,
                      submission_id: submission.id,
                      tag: tag as 'idea_stuck' | 'boundary_bug' | 'overflow_oob' | 'complexity_tle',
                    });
                  }}
                  onDismiss={() => setShowReflection(false)}
                />
              )}

              {submission.verdict !== 'AC' && submission.verdict !== 'PASS' && (
                <FriendlyErrorCard
                  friendlyError={submission.friendly_error}
                  verdict={submission.verdict}
                  compileOutput={submission.compile_output}
                />
              )}

              {submission.compile_output && (
                <pre className="rounded-lg bg-slate-900 text-red-300 p-3 text-xs font-mono whitespace-pre-wrap overflow-x-auto">
                  {submission.compile_output}
                </pre>
              )}

              {submission.details?.subtasks && submission.details.subtasks.length > 0 && (
                <div data-testid="subtask-score-bars" className="space-y-2">
                  <div className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                    Subtask 捆绑得分
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {submission.details.subtasks.map((st) => {
                      const pct =
                        st.max_score > 0 ? Math.min(100, Math.round((st.score / st.max_score) * 100)) : 0;
                      const isAc = st.verdict === 'AC' || (st.max_score > 0 && st.score >= st.max_score);
                      return (
                        <div
                          key={st.id}
                          className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-2.5 space-y-1.5"
                        >
                          <div className="flex items-center justify-between gap-2 text-xs">
                            <span className="font-mono font-semibold text-slate-800 dark:text-slate-100">
                              Subtask #{st.id}
                            </span>
                            <div className="flex items-center gap-2 tabular-nums">
                              <span className="font-mono font-bold text-slate-700 dark:text-slate-200">
                                {st.score}/{st.max_score}
                              </span>
                              <VerdictBadge verdict={st.verdict} compact />
                            </div>
                          </div>
                          <div className="h-1.5 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden">
                            <div
                              className={`h-full rounded-full transition-all ${
                                isAc
                                  ? 'bg-emerald-500'
                                  : pct > 0
                                  ? 'bg-amber-500'
                                  : 'bg-red-400'
                              }`}
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {submission.details?.cases && submission.details.cases.length > 0 && (
                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2">
                  {submission.details.cases.map((tc) => (
                    <div
                      key={tc.id}
                      className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 px-2.5 py-2 flex items-center justify-between text-xs"
                    >
                      <div>
                        <div className="font-mono text-[11px] text-slate-400">#{tc.id}</div>
                        <div className="text-[11px] text-slate-500 tabular-nums">
                          {tc.time_ms}ms · {Math.round(tc.memory_kb / 1024)}MB
                        </div>
                      </div>
                      <VerdictBadge verdict={tc.verdict} compact />
                    </div>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <div className="h-full flex items-center justify-center text-xs text-slate-400">
              提交后展示测试点结果
            </div>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <div
      className={`w-full ${embedded ? 'h-full' : 'h-[calc(100vh-3.5rem)]'} flex overflow-hidden`}
    >
      {practice && paused ? (
        <PausedPractice title={problem.title} onRead={readLesson} onResume={() => {
          pauseRef.current = false;
          saveNow(false);
          setPaused(false);
        }} />
      ) : <SplitPane left={leftPane} right={rightPane} initialLeftPercent={44} />}
      {!useDockedAi && (
        <AiTutorDrawer
          open={localTutorOpen}
          onClose={() => setLocalTutorOpen(false)}
          problemId={problem.id}
          code={code}
          lastVerdict={submission?.verdict ?? null}
        />
      )}
      {stressTestOpen && (
        <Suspense fallback={null}>
          <StressTestModal
            open
            problemId={problem.id}
            problemTitle={problem.title}
            solCode={code}
            language={language}
            onClose={() => setStressTestOpen(false)}
            onLoadHackInput={(hackIn) => {
              setStdin(hackIn);
              setBottomTab('run');
            }}
          />
        </Suspense>
      )}
      {showTemplatesButton && templatesOpen && (
        <Suspense fallback={null}>
          <TemplateCheatsheetDrawer
            open
            initialPhase={problem.phase ?? null}
            onClose={() => setTemplatesOpen(false)}
          />
        </Suspense>
      )}

      {pendingLangSwitch && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/45 flex items-center justify-center p-4"
          onClick={() => setPendingLangSwitch(null)}
        >
          <div
            className="w-full max-w-sm rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-5 shadow-elevated space-y-4"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="text-sm font-semibold text-slate-900 dark:text-white">
              切换到 {pendingLangSwitch}？
            </div>
            <div className="text-xs text-slate-500 dark:text-slate-400">
              当前编辑器已有修改。你可以替换为新语言模板，或保留现有代码。
            </div>
            <div className="flex flex-wrap justify-end gap-2">
              <button
                type="button"
                onClick={() => setPendingLangSwitch(null)}
                className="px-3 py-1.5 text-xs rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300"
              >
                取消
              </button>
              <button
                type="button"
                onClick={() => {
                  setLanguage(pendingLangSwitch);
                  setPendingLangSwitch(null);
                }}
                className="px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-100"
              >
                保留代码
              </button>
              <button
                type="button"
                onClick={() => handleLanguageChange(pendingLangSwitch, true)}
                className="px-3.5 py-1.5 text-xs font-semibold rounded-lg bg-blue-600 hover:bg-blue-700 text-white"
              >
                替换模板
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

// 3. LLM Prompt Engineering Lab Workbench
const PromptLabWorkbench: React.FC<{
  problem: ProblemDetail;
  embedded?: boolean;
  onSubmitted?: (sub: SubmissionDetail) => void;
}> = ({ problem, embedded = false, onSubmitted }) => {
  const navigate = useNavigate();
  const location = useLocation();
  const useDockedAi = location.pathname.startsWith('/student');
  const spec = problem.prompt_spec;

  const [systemPrompt, setSystemPrompt] = useState(spec?.starter_system_prompt || '');
  const [userPrompt, setUserPrompt] = useState(spec?.starter_user_prompt || '{{input}}');
  const [testInput, setTestInput] = useState(spec?.sample_inputs?.[0]?.input || '');

  const [running, setRunning] = useState(false);
  const [preview, setPreview] = useState<PromptRunResponse | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submission, setSubmission] = useState<SubmissionDetail | null>(null);
  const [bottomTab, setBottomTab] = useState<'preview' | 'report'>('preview');
  const [error, setError] = useState<string | null>(null);
  const [tutorOpen, setTutorOpen] = useState(false);

  const promptDraft = `[System]\n${systemPrompt}\n\n[User]\n${userPrompt}`;

  useEffect(() => {
    if (!useDockedAi) return;
    useAiTutorStore.getState().setContext({
      problemId: problem.id,
      lessonId: null,
      code: null,
      promptDraft,
      lastVerdict: submission?.verdict ?? null,
      contextLabel: `${problem.pid} · ${problem.title}`,
    });
  }, [useDockedAi, problem.id, problem.pid, problem.title, promptDraft, submission?.verdict]);

  const handleRun = async () => {
    setRunning(true);
    setError(null);
    setBottomTab('preview');
    try {
      const res = await api.runProblemPrompt(problem.id, {
        system_prompt: systemPrompt,
        user_prompt: userPrompt,
        test_input: testInput,
      });
      setPreview(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '运行失败');
    } finally {
      setRunning(false);
    }
  };

  const handleSubmit = async () => {
    if (submitting) return;
    setSubmitting(true);
    setError(null);
    setBottomTab('report');
    try {
      const res = await api.submitProblem(problem.id, {
        system_prompt: systemPrompt,
        user_prompt: userPrompt,
      });
      setSubmission(res);
      onSubmitted?.(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : '评测失败');
    } finally {
      setSubmitting(false);
    }
  };

  const leftPane = (
    <div className="h-full flex flex-col bg-white dark:bg-slate-900">
      <div className="px-4 h-11 border-b border-slate-200 dark:border-slate-800 flex items-center gap-2 shrink-0">
        {!embedded && (
          <button
            type="button"
            onClick={() => navigate(-1)}
            className="p-1 rounded-md text-slate-400 hover:text-slate-800 dark:hover:text-white"
            aria-label="返回"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
        )}
        <span className="font-mono text-xs text-slate-400 shrink-0">{problem.pid}</span>
        <h1 className="text-sm font-semibold text-slate-900 dark:text-white truncate">
          {problem.title}
        </h1>
      </div>

      <div className="flex-1 overflow-y-auto px-5 py-4 space-y-5">
        <Suspense fallback={<PageLoader compact />}>
          <MarkdownRenderer content={problem.content_md} />
        </Suspense>

        {spec?.constraints && spec.constraints.length > 0 && (
          <div>
            <h3 className="text-xs font-semibold text-slate-500 dark:text-slate-400 mb-2">
              约束条件
            </h3>
            <ul className="space-y-1.5 text-xs text-slate-700 dark:text-slate-300">
              {spec.constraints.map((c, idx) => (
                <li key={idx} className="flex items-start gap-2">
                  <span className="mt-1.5 w-1.5 h-1.5 rounded-full bg-blue-500 shrink-0" />
                  <span>{c}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {spec?.rubric && spec.rubric.length > 0 && (
          <div>
            <h3 className="text-xs font-semibold text-slate-500 dark:text-slate-400 mb-2">
              Rubric 评分量表
            </h3>
            <div className="rounded-lg border border-slate-200 dark:border-slate-800 overflow-hidden">
              <table className="w-full text-xs text-left border-collapse">
                <thead>
                  <tr className="bg-slate-50 dark:bg-slate-800/60 border-b border-slate-200 dark:border-slate-800 text-slate-500">
                    <th className="py-2 px-3 font-medium">维度</th>
                    <th className="py-2 px-3 font-medium w-16 text-right">满分</th>
                    <th className="py-2 px-3 font-medium">细则</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {spec.rubric.map((r, idx) => (
                    <tr key={idx}>
                      <td className="py-2 px-3 font-medium text-slate-800 dark:text-slate-200">
                        {r.dimension}
                      </td>
                      <td className="py-2 px-3 text-right font-mono tabular-nums text-slate-500">
                        {r.max_score}
                      </td>
                      <td className="py-2 px-3 text-slate-600 dark:text-slate-300">
                        {r.criteria}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );

  const rightPane = (
    <div className="h-full flex flex-col bg-white dark:bg-slate-900">
      <div className="px-4 h-11 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between shrink-0">
        <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">
          Prompt 实验台
        </span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={running}
            onClick={handleRun}
            className="h-7 px-3 rounded-md border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs font-medium text-slate-700 dark:text-slate-200 inline-flex items-center gap-1 disabled:opacity-50"
          >
            <Play className="w-3 h-3" />
            {running ? '运行中' : '试运行'}
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={handleSubmit}
            className="h-7 px-3.5 rounded-md bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold inline-flex items-center gap-1"
          >
            <Send className="w-3 h-3" />
            {submitting ? '评测中...' : '提交评测'}
          </button>
          {!useDockedAi && (
            <button
              type="button"
              onClick={() => setTutorOpen((o) => !o)}
              className={`h-7 px-2.5 rounded-md border text-xs font-medium inline-flex items-center gap-1 ${
                tutorOpen
                  ? 'border-blue-500 bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300'
                  : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300'
              }`}
            >
              <Sparkles className="w-3.5 h-3.5" />
              AI
            </button>
          )}
        </div>
      </div>

      {/* Prompt Editors */}
      <div className="flex-1 overflow-y-auto p-4 space-y-3">
        <div>
          <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
            System Prompt
          </label>
          <textarea
            value={systemPrompt}
            onChange={(e) => setSystemPrompt(e.target.value)}
            rows={5}
            placeholder="定义角色、输出格式与约束..."
            className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-950 p-3 text-xs font-mono leading-relaxed focus:outline-none focus:border-blue-500 focus:bg-white dark:focus:bg-slate-900"
          />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 dark:text-slate-400 mb-1">
              User Prompt 模板
            </label>
            <textarea
              value={userPrompt}
              onChange={(e) => setUserPrompt(e.target.value)}
              rows={4}
              className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-950 p-2.5 text-xs font-mono leading-relaxed focus:outline-none focus:border-blue-500 focus:bg-white dark:focus:bg-slate-900"
            />
          </div>

          <div>
            <div className="flex items-center justify-between mb-1">
              <label className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                试运行输入
              </label>
              {spec?.sample_inputs && spec.sample_inputs.length > 0 && (
                <div className="flex items-center gap-1">
                  {spec.sample_inputs.map((si, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => setTestInput(si.input)}
                      className="text-[11px] px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 hover:text-blue-600 text-slate-600 dark:text-slate-300"
                    >
                      {si.name}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <textarea
              value={testInput}
              onChange={(e) => setTestInput(e.target.value)}
              rows={4}
              className="w-full rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-950 p-2.5 text-xs font-mono leading-relaxed focus:outline-none focus:border-blue-500 focus:bg-white dark:focus:bg-slate-900"
            />
          </div>
        </div>
      </div>

      {/* Output & Evaluation Panel */}
      <div className="h-[270px] shrink-0 border-t border-slate-200 dark:border-slate-800 flex flex-col bg-slate-50/50 dark:bg-slate-950/60">
        <div className="px-4 h-9 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between bg-white dark:bg-slate-900 shrink-0">
          <div className="flex items-center gap-4 text-xs">
            <button
              type="button"
              onClick={() => setBottomTab('preview')}
              className={`h-9 border-b-2 font-medium ${
                bottomTab === 'preview'
                  ? 'border-blue-600 text-blue-600 dark:text-blue-400'
                  : 'border-transparent text-slate-500'
              }`}
            >
              试运行输出
            </button>
            <button
              type="button"
              onClick={() => setBottomTab('report')}
              className={`h-9 border-b-2 font-medium inline-flex items-center gap-1.5 ${
                bottomTab === 'report'
                  ? 'border-blue-600 text-blue-600 dark:text-blue-400'
                  : 'border-transparent text-slate-500'
              }`}
            >
              自动评测报告
              {submission && <VerdictBadge verdict={submission.verdict} />}
            </button>
          </div>
          {error && <span className="text-xs text-red-600 truncate">{error}</span>}
        </div>

        <div className="flex-1 overflow-y-auto p-3.5 text-xs">
          {bottomTab === 'preview' ? (
            preview ? (
              <div className="space-y-3">
                <div className="flex items-center gap-3 text-[11px] text-slate-400 tabular-nums">
                  <span>{preview.latency_ms}ms</span>
                  <span>{preview.tokens_used} tokens</span>
                  <span>{preview.mode}</span>
                </div>
                <pre className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-3 font-mono whitespace-pre-wrap text-slate-800 dark:text-slate-200">
                  {preview.output}
                </pre>
                {preview.preview_assertions && preview.preview_assertions.length > 0 && (
                  <div className="flex flex-wrap gap-2">
                    {preview.preview_assertions.map((a, idx) => (
                      <span
                        key={idx}
                        className={`inline-flex items-center gap-1 px-2 py-1 rounded-md border ${
                          a.passed
                            ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300'
                            : 'border-red-200 bg-red-50 text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300'
                        }`}
                      >
                        {a.passed ? (
                          <CheckCircle2 className="w-3.5 h-3.5" />
                        ) : (
                          <XCircle className="w-3.5 h-3.5" />
                        )}
                        {a.name}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <div className="h-full flex items-center justify-center text-slate-400">
                点击试运行查看模型输出
              </div>
            )
          ) : submission ? (
            <div className="space-y-3.5">
              <div className="flex flex-wrap items-center gap-4">
                <VerdictBadge verdict={submission.verdict} />
                <span className="text-sm font-bold text-slate-900 dark:text-white tabular-nums">
                  总分 {submission.score} / {submission.max_score}
                </span>
                {submission.details.rule_max_score !== undefined && (
                  <span className="text-slate-500 tabular-nums">
                    规则断言 {submission.details.rule_score}/{submission.details.rule_max_score}
                  </span>
                )}
                {submission.details.rubric_max_score !== undefined && (
                  <span className="text-slate-500 tabular-nums">
                    Rubric {submission.details.rubric_score}/{submission.details.rubric_max_score}
                  </span>
                )}
              </div>

              {/* Rule Assertions */}
              {submission.details.rule_assertions &&
                submission.details.rule_assertions.length > 0 && (
                  <div className="flex flex-wrap gap-2">
                    {submission.details.rule_assertions.map((a, idx) => (
                      <div
                        key={idx}
                        className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border ${
                          a.passed
                            ? 'border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300'
                            : 'border-red-200 bg-red-50 text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300'
                        }`}
                      >
                        {a.passed ? (
                          <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                        ) : (
                          <XCircle className="w-3.5 h-3.5 shrink-0" />
                        )}
                        <span className="font-medium">{a.name}</span>
                        {a.detail && <span className="opacity-80">· {a.detail}</span>}
                      </div>
                    ))}
                  </div>
                )}

              {/* Rubric Scores */}
              {submission.details.rubric_scores &&
                submission.details.rubric_scores.length > 0 && (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                    {submission.details.rubric_scores.map((r, idx) => (
                      <div
                        key={idx}
                        className="rounded-lg border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-2.5"
                      >
                        <div className="flex items-center justify-between font-medium">
                          <span className="text-slate-800 dark:text-slate-100">{r.dimension}</span>
                          <span className="tabular-nums text-blue-600 dark:text-blue-400">
                            {r.score}/{r.max_score}
                          </span>
                        </div>
                        {r.feedback && (
                          <div className="mt-1 text-slate-500 dark:text-slate-400 leading-relaxed">
                            {r.feedback}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}

              {submission.details.overall_feedback && (
                <div className="rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-3 text-slate-700 dark:text-slate-200">
                  {submission.details.overall_feedback}
                  {submission.details.improvements &&
                    submission.details.improvements.length > 0 && (
                      <ul className="mt-1.5 list-disc pl-4 space-y-0.5 text-slate-500 dark:text-slate-400">
                        {submission.details.improvements.map((imp, idx) => (
                          <li key={idx}>{imp}</li>
                        ))}
                      </ul>
                    )}
                </div>
              )}
            </div>
          ) : (
            <div className="h-full flex items-center justify-center text-slate-400">
              提交后展示规则断言与 Rubric 评分
            </div>
          )}
        </div>
      </div>
    </div>
  );

  return (
    <div
      className={`w-full ${embedded ? 'h-full' : 'h-[calc(100vh-3.5rem)]'} flex overflow-hidden`}
    >
      <SplitPane left={leftPane} right={rightPane} initialLeftPercent={42} />
      {!useDockedAi && (
        <AiTutorDrawer
          open={tutorOpen}
          onClose={() => setTutorOpen(false)}
          problemId={problem.id}
          promptDraft={promptDraft}
          lastVerdict={submission?.verdict ?? null}
        />
      )}
    </div>
  );
};

export const ProblemWorkbench: React.FC<{
  problem: ProblemDetail;
  heightClass?: string;
  embedded?: boolean;
  showTemplatesButton?: boolean;
  onSubmitted?: (sub: SubmissionDetail) => void;
}> = ({ problem, heightClass, embedded = false, showTemplatesButton = true, onSubmitted }) => {
  const account = useAuthStore((s) => s.user?.id);
  const wrapClass = heightClass || 'h-[calc(100vh-3.5rem)]';
  if (problem.kind === 'oi_code') {
    return (
      <div className={`w-full ${wrapClass} flex overflow-hidden`}>
        <CodingWorkbench
          key={[account, problem.id].join(':')}
          problem={problem}
          embedded={embedded}
          showTemplatesButton={showTemplatesButton}
          onSubmitted={onSubmitted}
        />
      </div>
    );
  }
  if (problem.kind === 'llm_prompt') {
    return (
      <div className={`w-full ${wrapClass} flex overflow-hidden`}>
        <PromptLabWorkbench
          key={[account, problem.id].join(':')}
          problem={problem}
          embedded={embedded}
          onSubmitted={onSubmitted}
        />
      </div>
    );
  }
  return (
    <div className={`w-full ${wrapClass} flex overflow-hidden`}>
      <ObjectiveWorkbench
        key={problem.id}
        problem={problem}
        embedded={embedded}
        onSubmitted={onSubmitted}
      />
    </div>
  );
};

export const ProblemWorkspacePage: React.FC<{ heightClass?: string }> = ({
  heightClass,
}) => {
  const { problemId } = useParams<{ problemId: string }>();
  const [problem, setProblem] = useState<ProblemDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!problemId) return;
    let active = true;
    setLoading(true);
    setError(null);
    api
      .getProblem(problemId)
      .then((res) => {
        if (active) setProblem(res);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : '加载题目失败');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [problemId]);

  if (loading) return <PageLoader />;
  if (error || !problem) {
    return (
      <div className="max-w-3xl mx-auto px-6 py-12 text-center text-sm text-slate-500">
        {error || '题目不存在'}
      </div>
    );
  }

  return <ProblemWorkbench problem={problem} heightClass={heightClass} />;
};

export default ProblemWorkspacePage;
