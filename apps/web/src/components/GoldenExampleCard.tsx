import React, { lazy, Suspense, useEffect, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  Copy,
  Lightbulb,
  Lock,
  Play,
  Send,
  Sparkles,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import type {
  CodeRunResponse,
  ExampleSubmitResponse,
  FriendlyError,
  LessonExampleProblem,
  ProblemSolutionItem,
} from '@/types/api';
import { VerdictBadge } from '@/components/ui/StatusBadge';
import { PageLoader } from '@/components/ui/PageLoader';
import { FriendlyErrorCard } from '@/components/FriendlyErrorCard';
import { highlightCppLine } from '@/lib/cppHighlight';
import { useAiTutorStore } from '@/stores/aiTutorStore';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));
const CodeEditor = lazy(() => import('@/components/CodeEditor'));

const MINIMAL_CPP = `#include <iostream>
using namespace std;

int main() {
    return 0;
}
`;

const DEFAULT_CPP = `#include <iostream>
using namespace std;

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);

    return 0;
}
`;

function getStarterCpp(phase: number | undefined, rawStarter?: string): string {
  const isBeginnerPhase = phase !== undefined && phase <= 1;
  if (!rawStarter || !rawStarter.trim()) {
    return isBeginnerPhase ? MINIMAL_CPP : DEFAULT_CPP;
  }
  if (
    isBeginnerPhase &&
    (rawStarter.includes('sync_with_stdio') || rawStarter.includes('<vector>')) &&
    rawStarter.trim().split('\n').length <= 14
  ) {
    return MINIMAL_CPP;
  }
  return rawStarter;
}

function formatPublicSourceSeries(series?: string): string | null {
  if (!series) return null;
  const trimmed = series.trim();
  if (!trimmed) return null;
  // Hide internal snake_case enum tags like v5_curated_original / hydro_import
  if (/^[a-z0-9]+(_[a-z0-9]+)+$/i.test(trimmed)) return null;
  return trimmed;
}

const DEFAULT_PY = `import sys

def main():
    data = sys.stdin.read().split()
    pass

if __name__ == "__main__":
    main()
`;

const DRILL_TIER_STYLE: Record<string, { label: string; cls: string }> = {
  imitation: {
    label: '热身模仿',
    cls: 'bg-sky-50 text-sky-700 dark:bg-sky-950/60 dark:text-sky-300 border border-sky-200/80 dark:border-sky-800',
  },
  core: {
    label: '核心实战',
    cls: 'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300 border border-blue-200/80 dark:border-blue-800',
  },
  variation: {
    label: '变式巩固',
    cls: 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300 border border-amber-200/80 dark:border-amber-800',
  },
  challenge: {
    label: '进阶挑战',
    cls: 'bg-violet-50 text-violet-700 dark:bg-violet-950/60 dark:text-violet-300 border border-violet-200/80 dark:border-violet-800',
  },
};

interface GoldenExampleCardProps {
  example: LessonExampleProblem;
  index: number;
  lessonId?: string;
  phase?: number;
  /**
   * When true (Student Portal `学`), splits cleanly into interactive Monaco coding runner
   * with try-before-solution lock, plain-Chinese error translator, AI error hint, and
   * non-spoiler conceptual clue. Defaults to false (Teacher Portal always sees full solutions).
   */
  interactiveMode?: boolean;
  onPassedChange?: (problemId: string, passed: boolean) => void;
}

export const GoldenExampleCard: React.FC<GoldenExampleCardProps> = ({
  example,
  index,
  lessonId,
  phase,
  interactiveMode = false,
  onPassedChange,
}) => {
  const isInteractive = Boolean(interactiveMode && lessonId);

  const [solutions, setSolutions] = useState<ProblemSolutionItem[]>(example.solutions || []);
  const [solutionUnlocked, setSolutionUnlocked] = useState<boolean>(
    !isInteractive || Boolean(example.solution_unlocked) || Boolean(example.passed)
  );
  const [attemptsCount, setAttemptsCount] = useState<number>(example.attempts_count || 0);
  const [passed, setPassed] = useState<boolean>(Boolean(example.passed));

  const [solIdx, setSolIdx] = useState(0);
  const [openStep, setOpenStep] = useState<number>(0);

  // Interactive Student Runner state
  const [language, setLanguage] = useState<string>(
    example.latest_attempt?.language || 'cpp17'
  );
  const [studentCode, setStudentCode] = useState<string>(
    example.latest_attempt?.code || getStarterCpp(phase, example.starter_code?.cpp17)
  );
  const [studentStdin, setStudentStdin] = useState<string>(
    example.samples?.[0]?.input || ''
  );
  const [runningStudent, setRunningStudent] = useState(false);
  const [submittingStudent, setSubmittingStudent] = useState(false);
  const [studentRunOut, setStudentRunOut] = useState<CodeRunResponse | null>(null);
  const [studentSubOut, setStudentSubOut] = useState<ExampleSubmitResponse | null>(null);
  const [latestFriendlyErr, setLatestFriendlyErr] = useState<FriendlyError | null>(
    example.latest_attempt?.friendly_error ?? null
  );
  const [latestAiHint, setLatestAiHint] = useState<string | null>(
    example.latest_attempt?.ai_error_hint ?? null
  );
  const [latestVerdict, setLatestVerdict] = useState<string | null>(
    example.latest_attempt?.verdict ?? null
  );
  const [studentErr, setStudentErr] = useState<string | null>(null);
  const [copiedSample, setCopiedSample] = useState<number | null>(null);
  const [copiedStd, setCopiedStd] = useState(false);
  const [ioTab, setIoTab] = useState<'run' | 'result'>('run');

  // Conceptual non-spoiler hint before first submit
  const [hintLoading, setHintLoading] = useState(false);
  const [conceptHint, setConceptHint] = useState<string | null>(null);

  // Teacher/Unlocked Std Sandbox state
  const [showSandbox, setShowSandbox] = useState(false);
  const [sandboxCode, setSandboxCode] = useState('');
  const [sandboxStdin, setSandboxStdin] = useState(example.samples?.[0]?.input || '');
  const [runningStd, setRunningStd] = useState(false);
  const [runStdOut, setRunStdOut] = useState<CodeRunResponse | null>(null);
  const [runStdError, setRunStdError] = useState<string | null>(null);

  // Reset state cleanly whenever the example prop changes (switching lessons)
  useEffect(() => {
    setSolutions(example.solutions || []);
    setSolutionUnlocked(
      !isInteractive || Boolean(example.solution_unlocked) || Boolean(example.passed)
    );
    setAttemptsCount(example.attempts_count || 0);
    setPassed(Boolean(example.passed));
    setSolIdx(0);
    setOpenStep(0);
    setLanguage(example.latest_attempt?.language || 'cpp17');
    setStudentCode(
      example.latest_attempt?.code || getStarterCpp(phase, example.starter_code?.cpp17)
    );
    setStudentStdin(example.samples?.[0]?.input || '');
    setStudentRunOut(null);
    setStudentSubOut(null);
    setLatestFriendlyErr(example.latest_attempt?.friendly_error ?? null);
    setLatestAiHint(example.latest_attempt?.ai_error_hint ?? null);
    setLatestVerdict(example.latest_attempt?.verdict ?? null);
    setStudentErr(null);
    setConceptHint(null);
    setShowSandbox(false);
    setRunStdOut(null);
    setRunStdError(null);
  }, [example, isInteractive, phase]);

  const activeSol: ProblemSolutionItem | undefined = solutions[solIdx] || solutions[0];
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

  const handleLanguageChange = (nextLang: string) => {
    const prevIsCpp = language.startsWith('cpp') || language === 'c';
    const nextIsCpp = nextLang.startsWith('cpp') || nextLang === 'c';
    setLanguage(nextLang);
    if (prevIsCpp && nextIsCpp) return;
    if (
      !studentCode.trim() ||
      studentCode === DEFAULT_CPP ||
      studentCode === MINIMAL_CPP ||
      studentCode === DEFAULT_PY
    ) {
      setStudentCode(
        nextLang.startsWith('py')
          ? example.starter_code?.[nextLang] || DEFAULT_PY
          : getStarterCpp(phase, example.starter_code?.[nextLang])
      );
    }
  };

  // Sync live student code & verdict into persistent right-docked AI Teacher
  const syncToAiTeacher = () => {
    if (!isInteractive) return;
    useAiTutorStore.getState().setContext({
      lessonId: lessonId ?? null,
      problemId: example.id,
      code: studentCode,
      lastVerdict: latestVerdict,
      contextLabel: `随堂例题 · ${example.title}`,
    });
  };

  useEffect(() => {
    if (!isInteractive || index !== 0) return;
    useAiTutorStore.getState().setContext({
      lessonId: lessonId ?? null,
      problemId: example.id,
      code: studentCode,
      lastVerdict: latestVerdict,
      contextLabel: `随堂例题 · ${example.title}`,
    });
  }, [isInteractive, index, lessonId, example.id, example.title, studentCode, latestVerdict]);

  const handleStudentRun = async () => {
    if (!lessonId || !studentCode.trim() || runningStudent) return;
    setRunningStudent(true);
    setStudentErr(null);
    setIoTab('run');
    try {
      const res = await api.runLessonExample(lessonId, example.id, {
        language,
        code: studentCode,
        stdin: studentStdin,
      });
      setStudentRunOut(res);
      if (res.friendly_error) {
        setLatestFriendlyErr(res.friendly_error);
        setLatestVerdict(res.status);
      } else if (res.status === 'OK') {
        setLatestFriendlyErr(null);
      }
    } catch (err) {
      setStudentErr(err instanceof ApiError ? err.message : '运行自测失败');
    } finally {
      setRunningStudent(false);
    }
  };

  const handleStudentSubmit = async () => {
    if (!lessonId || !studentCode.trim() || submittingStudent) return;
    setSubmittingStudent(true);
    setStudentErr(null);
    setIoTab('result');
    try {
      const res = await api.submitLessonExample(lessonId, example.id, {
        language,
        code: studentCode,
      });
      setStudentSubOut(res);
      setAttemptsCount(res.attempts_count);
      setPassed(res.passed);
      if (res.passed) {
        onPassedChange?.(example.id, true);
      }
      setLatestVerdict(res.verdict);
      setLatestFriendlyErr(res.friendly_error ?? null);
      setLatestAiHint(res.ai_error_hint ?? null);
      if (res.solution_unlocked) {
        setSolutionUnlocked(true);
      }
      if (res.solutions && res.solutions.length > 0) {
        setSolutions(res.solutions);
      }
    } catch (err) {
      setStudentErr(err instanceof ApiError ? err.message : '提交验证失败');
    } finally {
      setSubmittingStudent(false);
    }
  };

  const handleRequestHint = async () => {
    if (!lessonId || hintLoading) return;
    setHintLoading(true);
    setStudentErr(null);
    try {
      const res = await api.hintLessonExample(lessonId, example.id, studentCode);
      setConceptHint(res.hint);
    } catch (err) {
      setStudentErr(err instanceof ApiError ? err.message : '获取提示失败');
    } finally {
      setHintLoading(false);
    }
  };

  const openCodeRunner = (code: string) => {
    setSandboxCode(code);
    setSandboxStdin(example.samples?.[0]?.input || '');
    setRunStdOut(null);
    setShowSandbox(true);
  };

  const handleRunStd = async () => {
    if (!sandboxCode.trim() || runningStd) return;
    setRunningStd(true);
    setRunStdError(null);
    try {
      const res = await api.runSandboxCode({
        language: 'cpp17',
        code: sandboxCode,
        stdin: sandboxStdin,
      });
      setRunStdOut(res);
    } catch (err) {
      setRunStdError(err instanceof Error ? err.message : '运行失败');
    } finally {
      setRunningStd(false);
    }
  };

  return (
    <div
      data-testid={`example-card-${example.id}`}
      onMouseDown={syncToAiTeacher}
      className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 shadow-card overflow-hidden"
    >
      {/* Header */}
      <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2 bg-slate-50/60 dark:bg-slate-800/30">
        <div className="flex items-center gap-2 min-w-0 flex-wrap">
          <span className="px-2 py-0.5 rounded bg-blue-600 text-white text-[11px] font-semibold tabular-nums shrink-0">
            例 {index + 1}
          </span>
          {(example.drill_tier || example.drill_tier_label) && (() => {
            const tierMeta = example.drill_tier ? DRILL_TIER_STYLE[example.drill_tier] : null;
            const tierText = example.drill_tier_label || tierMeta?.label || example.drill_tier;
            return (
              <span
                className={`px-2 py-0.5 rounded text-[11px] font-semibold shrink-0 ${
                  tierMeta?.cls ||
                  'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300'
                }`}
              >
                {tierText}
              </span>
            );
          })()}
          <span className="font-mono text-xs text-slate-400 shrink-0">{example.pid}</span>
          <h3 className="text-sm font-bold text-slate-900 dark:text-white truncate">
            {example.title}
          </h3>
          {isInteractive && passed && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 text-[11px] font-semibold shrink-0">
              <CheckCircle2 className="w-3 h-3" />
              已通过
            </span>
          )}
        </div>

        <div className="flex items-center gap-2 text-[11px] shrink-0">
          {example.quality_tier && (
            <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300 font-semibold">
              {example.quality_tier} 级
            </span>
          )}
          {example.cognitive_level && (
            <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-mono">
              {example.cognitive_level}
            </span>
          )}
          {example.difficulty_rating ? (
            <span className="font-mono text-slate-500 tabular-nums">
              {example.difficulty_rating}
            </span>
          ) : null}
          {formatPublicSourceSeries(example.source_series) && (
            <span className="text-slate-400 hidden sm:inline">
              {formatPublicSourceSeries(example.source_series)}
            </span>
          )}
        </div>
      </div>

      {/* Main Area: Widescreen 42%/58% Interactive Split (Student `学`) OR Statement-Only (Teacher Prep) */}
      {isInteractive ? (
        <div className="grid grid-cols-1 lg:grid-cols-12 divide-y lg:divide-y-0 lg:divide-x divide-slate-200/80 dark:divide-slate-800 border-b border-slate-100 dark:border-slate-800">
          {/* Left 5 cols (~42%): Spacious Statement & Samples */}
          <div className="lg:col-span-5 p-6 space-y-4 max-h-[640px] overflow-y-auto">
            <Suspense fallback={<PageLoader compact />}>
              <MarkdownRenderer content={example.content_md} className="text-[15px] leading-relaxed" />
            </Suspense>

            {example.samples && example.samples.length > 0 && (
              <div className="space-y-2.5 text-xs font-mono">
                {example.samples.slice(0, 2).map((s, idx) => (
                  <div
                    key={idx}
                    className="rounded-lg border border-slate-200 dark:border-slate-800 overflow-hidden"
                  >
                    <div className="px-2.5 py-1 bg-slate-50 dark:bg-slate-800/50 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between font-sans">
                      <span className="text-[11px] font-semibold text-slate-500">
                        样例 {idx + 1}
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          setStudentStdin(s.input);
                          setCopiedSample(idx);
                          setTimeout(() => setCopiedSample(null), 1200);
                        }}
                        className="text-[11px] text-blue-600 dark:text-blue-400 hover:underline inline-flex items-center gap-1"
                      >
                        {copiedSample === idx ? (
                          <Check className="w-3 h-3" />
                        ) : (
                          <Copy className="w-3 h-3" />
                        )}
                        {copiedSample === idx ? '已填入' : '填入自测'}
                      </button>
                    </div>
                    <div className="grid grid-cols-2 divide-x divide-slate-200 dark:divide-slate-800">
                      <div className="p-2 bg-white dark:bg-slate-950">
                        <div className="text-[10px] text-slate-400 mb-0.5">输入</div>
                        <pre className="whitespace-pre-wrap">{s.input}</pre>
                      </div>
                      <div className="p-2 bg-white dark:bg-slate-950">
                        <div className="text-[10px] text-slate-400 mb-0.5">输出</div>
                        <pre className="whitespace-pre-wrap">{s.output}</pre>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Right 7 cols: Live Monaco Editor + Run/Submit + Friendly Error */}
          <div className="lg:col-span-7 flex flex-col bg-slate-50/40 dark:bg-slate-950/60">
            {/* Toolbar */}
            <div className="px-3.5 py-2 border-b border-slate-200/80 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2 bg-white dark:bg-slate-900">
              <div className="flex items-center gap-2">
                <select
                  aria-label="例题编程语言"
                  value={language}
                  onChange={(e) => handleLanguageChange(e.target.value)}
                  className="h-7 px-2 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-950 text-xs font-mono text-slate-700 dark:text-slate-200"
                >
                  <option value="cpp17">C++17</option>
                  <option value="cpp20">C++20</option>
                  <option value="python3">Python3</option>
                </select>
                {attemptsCount > 0 && (
                  <span className="text-[11px] text-slate-400 tabular-nums">
                    已尝试 {attemptsCount} 次
                  </span>
                )}
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={runningStudent}
                  onClick={() => void handleStudentRun()}
                  className="h-7 px-3 rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 text-xs font-semibold text-slate-700 dark:text-slate-200 inline-flex items-center gap-1 disabled:opacity-50"
                >
                  <Play className="w-3 h-3" />
                  {runningStudent ? '运行中' : '运行自测'}
                </button>
                <button
                  type="button"
                  disabled={submittingStudent}
                  onClick={() => void handleStudentSubmit()}
                  className="h-7 px-3.5 rounded-md bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold inline-flex items-center gap-1 disabled:opacity-50"
                >
                  <Send className="w-3 h-3" />
                  {submittingStudent ? '判题中...' : '提交验证'}
                </button>
              </div>
            </div>

            {/* Embedded Monaco Editor (strict relative + absolute inset-0, spacious widescreen height) */}
            <div className="relative h-[380px] xl:h-[420px] border-b border-slate-200/80 dark:border-slate-800 bg-white dark:bg-slate-950">
              <div className="absolute inset-0">
                <Suspense fallback={<PageLoader compact />}>
                  <CodeEditor
                    value={studentCode}
                    onChange={(nextVal) => {
                      setStudentCode(nextVal);
                      if (isInteractive) {
                        useAiTutorStore.getState().setContext({
                          lessonId: lessonId ?? null,
                          problemId: example.id,
                          code: nextVal,
                          lastVerdict: latestVerdict,
                          contextLabel: `随堂例题 · ${example.title}`,
                        });
                      }
                    }}
                    language={language}
                    height="100%"
                    onRunShortcut={() => void handleStudentRun()}
                    onSubmitShortcut={() => void handleStudentSubmit()}
                  />
                </Suspense>
              </div>
            </div>

            {/* Output / Hydro Verdict / Friendly Error */}
            <div className="p-3.5 space-y-3 text-xs">
              <div className="flex items-center justify-between gap-2">
                <div className="inline-flex p-0.5 rounded-md bg-slate-200/70 dark:bg-slate-800">
                  <button
                    type="button"
                    onClick={() => setIoTab('run')}
                    className={`px-2.5 py-1 rounded font-semibold ${
                      ioTab === 'run'
                        ? 'bg-white dark:bg-slate-900 text-blue-600 shadow-sm'
                        : 'text-slate-500'
                    }`}
                  >
                    自测输入输出
                  </button>
                  <button
                    type="button"
                    onClick={() => setIoTab('result')}
                    className={`px-2.5 py-1 rounded font-semibold ${
                      ioTab === 'result'
                        ? 'bg-white dark:bg-slate-900 text-blue-600 shadow-sm'
                        : 'text-slate-500'
                    }`}
                  >
                    提交判题结果
                  </button>
                </div>

                {latestVerdict && (
                  <div className="flex items-center gap-2 tabular-nums">
                    <VerdictBadge verdict={latestVerdict} />
                    {studentSubOut && (
                      <span className="font-mono font-bold text-slate-800 dark:text-slate-100">
                        {studentSubOut.score}/{studentSubOut.max_score}
                      </span>
                    )}
                  </div>
                )}
              </div>

              {studentErr && (
                <div className="text-red-600 bg-red-50 dark:bg-red-950/40 px-3 py-2 rounded-lg">
                  {studentErr}
                </div>
              )}

              {/* Friendly Error Translator + AI Targeted Error Hint */}
              <FriendlyErrorCard
                friendlyError={latestFriendlyErr}
                aiErrorHint={latestAiHint}
                verdict={studentSubOut?.verdict || studentRunOut?.status || latestVerdict}
                compileOutput={studentSubOut?.compile_output || studentRunOut?.compile_output}
                stderr={studentRunOut?.stderr}
              />

              {ioTab === 'run' ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div>
                    <div className="text-[11px] text-slate-400 mb-1">输入 (stdin)</div>
                    <textarea
                      rows={3}
                      value={studentStdin}
                      onChange={(e) => setStudentStdin(e.target.value)}
                      className="w-full font-mono rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-2 resize-none focus:outline-none focus:border-blue-500"
                    />
                  </div>
                  <div>
                    <div className="flex items-center justify-between text-[11px] text-slate-400 mb-1">
                      <span>输出</span>
                      {studentRunOut && (
                        <span className="inline-flex items-center gap-1.5 tabular-nums">
                          <VerdictBadge verdict={studentRunOut.status} />
                          <span>{studentRunOut.time_ms}ms</span>
                        </span>
                      )}
                    </div>
                    <pre className="font-mono rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-2 min-h-[66px] max-h-[110px] overflow-auto whitespace-pre-wrap">
                      {studentRunOut
                        ? studentRunOut.compile_output ||
                          studentRunOut.stderr ||
                          studentRunOut.stdout ||
                          '(无输出)'
                        : '—'}
                    </pre>
                  </div>
                </div>
              ) : studentSubOut ? (
                <div className="space-y-2">
                  {studentSubOut.compile_output && (
                    <pre className="rounded-lg bg-slate-900 text-red-300 p-2.5 font-mono whitespace-pre-wrap overflow-x-auto max-h-28">
                      {studentSubOut.compile_output}
                    </pre>
                  )}
                  {studentSubOut.details?.cases && studentSubOut.details.cases.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {studentSubOut.details.cases.map((tc) => (
                        <span
                          key={tc.id}
                          className="px-2 py-1 rounded border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 font-mono text-[11px] inline-flex items-center gap-1.5"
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
                <div className="py-3 text-center text-slate-400">
                  写完代码后点击「提交验证」，系统将真机评测并自动解锁完整题解
                </div>
              )}
            </div>
          </div>
        </div>
      ) : (
        /* Teacher / Read-Only Problem Statement */
        <div className="px-5 py-4 border-b border-slate-100 dark:border-slate-800">
          <Suspense fallback={<PageLoader compact />}>
            <MarkdownRenderer content={example.content_md} />
          </Suspense>

          {example.samples && example.samples.length > 0 && (
            <div className="mt-3 grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs font-mono">
              {example.samples.slice(0, 2).map((s, idx) => (
                <div
                  key={idx}
                  className="rounded-lg border border-slate-200 dark:border-slate-800 grid grid-cols-2 divide-x divide-slate-200 dark:divide-slate-800 overflow-hidden"
                >
                  <div className="p-2.5 bg-slate-50/70 dark:bg-slate-950">
                    <div className="text-[10px] text-slate-400 mb-1">样例输入 {idx + 1}</div>
                    <pre className="whitespace-pre-wrap">{s.input}</pre>
                  </div>
                  <div className="p-2.5 bg-slate-50/70 dark:bg-slate-950">
                    <div className="text-[10px] text-slate-400 mb-1">样例输出 {idx + 1}</div>
                    <pre className="whitespace-pre-wrap">{s.output}</pre>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Try-Before-Solution Gate OR Unlocked Multi-Solution Walkthrough */}
      {isInteractive && !solutionUnlocked ? (
        <div
          data-testid={`solution-locked-${example.id}`}
          className="px-5 py-4 bg-slate-50/60 dark:bg-slate-900/60 space-y-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
              <Lock className="w-3.5 h-3.5 text-slate-400 shrink-0" />
              <span>先动手提交 1 次即可解锁完整多解法题解与逐行注释标程</span>
            </div>
            <button
              type="button"
              disabled={hintLoading}
              onClick={() => void handleRequestHint()}
              className="h-7 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 hover:border-blue-500 text-xs font-medium text-slate-700 dark:text-slate-200 inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              <Lightbulb className="w-3.5 h-3.5 text-amber-500" />
              {hintLoading ? '思考中...' : '卡住了？看 1 句思路提示'}
            </button>
          </div>

          {conceptHint && (
            <div
              data-testid={`example-hint-${example.id}`}
              className="rounded-lg bg-blue-50/70 dark:bg-blue-950/40 border border-blue-200/80 dark:border-blue-900 px-3.5 py-2.5 text-xs text-slate-800 dark:text-slate-200 flex items-start gap-2"
            >
              <Lightbulb className="w-4 h-4 text-blue-600 dark:text-blue-400 shrink-0 mt-0.5" />
              <span className="leading-relaxed">{conceptHint}</span>
            </div>
          )}
        </div>
      ) : (
        <>
          {/* Multi-Solution Approach Tabs */}
          {solutions.length > 0 && (
            <div
              data-testid={`solution-unlocked-${example.id}`}
              className="px-5 py-3 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2 bg-slate-50/40 dark:bg-slate-900/50"
            >
              <div className="flex flex-wrap items-center gap-1.5">
                {solutions.map((sol, idx) => (
                  <button
                    key={sol.id || idx}
                    type="button"
                    onClick={() => {
                      setSolIdx(idx);
                      setOpenStep(0);
                      setShowSandbox(false);
                    }}
                    className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-all ${
                      idx === solIdx
                        ? 'bg-blue-600 text-white shadow-sm'
                        : 'bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-blue-400'
                    }`}
                  >
                    {sol.approach_name}
                  </button>
                ))}
              </div>

              {activeSol && (
                <div className="flex items-center gap-2 text-[11px] font-mono text-slate-500 dark:text-slate-400">
                  {activeSol.time_complexity && <span>时间 {activeSol.time_complexity}</span>}
                  {activeSol.space_complexity && <span>空间 {activeSol.space_complexity}</span>}
                  {activeSol.target_stage && (
                    <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800">
                      {activeSol.target_stage}
                    </span>
                  )}
                </div>
              )}
            </div>
          )}

          {/* 6-Part Expandable Steps */}
          <div className="divide-y divide-slate-100 dark:divide-slate-800">
            {steps.length > 0 ? (
              steps.map((step, idx) => {
                const isOpen = openStep === idx;
                return (
                  <div key={step.key}>
                    <button
                      type="button"
                      onClick={() => setOpenStep(isOpen ? -1 : idx)}
                      className="w-full px-5 py-3 flex items-center justify-between text-left hover:bg-slate-50/70 dark:hover:bg-slate-800/40 transition-colors"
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
                      <div className="px-5 pb-4 pt-1">
                        {step.key === 'code' ? (
                          <div className="space-y-3">
                            {codeNotes && (
                              <Suspense fallback={<PageLoader compact />}>
                                <MarkdownRenderer content={codeNotes} className="text-sm" />
                              </Suspense>
                            )}
                            {activeSol?.std_code && (
                              <div className="rounded-xl bg-[#0F172A] border border-slate-800 overflow-hidden shadow-sm">
                                <div className="px-3.5 py-2 border-b border-slate-800 bg-slate-900/90 flex flex-wrap items-center justify-between gap-2">
                                  <span className="text-[11px] font-mono font-semibold text-sky-300">
                                    C++17 参考代码
                                  </span>
                                  <div className="flex items-center gap-2">
                                    <button
                                      type="button"
                                      data-testid={`copy-std-code-${example.id}`}
                                      onClick={() => {
                                        navigator.clipboard
                                          ?.writeText(activeSol.std_code || '')
                                          .then(() => {
                                            setCopiedStd(true);
                                            setTimeout(() => setCopiedStd(false), 1400);
                                          });
                                      }}
                                      className="h-7 px-2.5 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium inline-flex items-center gap-1 transition-colors"
                                    >
                                      {copiedStd ? (
                                        <Check className="w-3 h-3 text-emerald-400" />
                                      ) : (
                                        <Copy className="w-3 h-3" />
                                      )}
                                      {copiedStd ? '已复制' : '复制代码'}
                                    </button>
                                    {isInteractive && (
                                      <button
                                        type="button"
                                        onClick={() => setStudentCode(activeSol.std_code || '')}
                                        className="h-7 px-2.5 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium transition-colors"
                                      >
                                        载入右侧编辑器
                                      </button>
                                    )}
                                    <button
                                      type="button"
                                      onClick={() => openCodeRunner(activeSol.std_code || '')}
                                      className="h-7 px-3 rounded-md bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium inline-flex items-center gap-1 transition-colors"
                                    >
                                      <Play className="w-3 h-3" />
                                      在线试跑
                                    </button>
                                  </div>
                                </div>
                                <div
                                  data-testid={`std-code-highlighted-${example.id}`}
                                  className="overflow-x-auto py-3 px-2 font-mono text-[13px] leading-6"
                                >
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

                            {showSandbox && (
                              <div className="rounded-xl border border-slate-200 dark:border-slate-700 overflow-hidden bg-slate-50 dark:bg-slate-950">
                                <div className="px-3.5 py-2 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between bg-white dark:bg-slate-900">
                                  <span className="text-xs font-semibold text-slate-700 dark:text-slate-200">
                                    标程试跑 (C++17)
                                  </span>
                                  <button
                                    type="button"
                                    disabled={runningStd}
                                    onClick={() => void handleRunStd()}
                                    className="h-7 px-3 rounded-md bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-medium inline-flex items-center gap-1"
                                  >
                                    <Play className="w-3 h-3" />
                                    {runningStd ? '运行中' : '运行'}
                                  </button>
                                </div>
                                <div className="relative h-[220px] border-b border-slate-200 dark:border-slate-800">
                                  <div className="absolute inset-0">
                                    <Suspense fallback={<PageLoader compact />}>
                                      <CodeEditor
                                        value={sandboxCode}
                                        onChange={setSandboxCode}
                                        language="cpp17"
                                        height="100%"
                                      />
                                    </Suspense>
                                  </div>
                                </div>
                                <div className="grid grid-cols-1 md:grid-cols-2 divide-y md:divide-y-0 md:divide-x divide-slate-200 dark:divide-slate-800">
                                  <div className="p-2.5">
                                    <div className="text-[11px] text-slate-400 mb-1">stdin</div>
                                    <textarea
                                      rows={3}
                                      value={sandboxStdin}
                                      onChange={(e) => setSandboxStdin(e.target.value)}
                                      className="w-full text-xs font-mono bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded p-2"
                                    />
                                  </div>
                                  <div className="p-2.5">
                                    <div className="flex items-center justify-between text-[11px] text-slate-400 mb-1">
                                      <span>输出</span>
                                      {runStdOut && (
                                        <span className="inline-flex items-center gap-2 tabular-nums">
                                          <VerdictBadge verdict={runStdOut.status} />
                                          <span>{runStdOut.time_ms}ms</span>
                                        </span>
                                      )}
                                    </div>
                                    <pre className="text-xs font-mono bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded p-2 min-h-[60px] whitespace-pre-wrap">
                                      {runStdError
                                        ? runStdError
                                        : runStdOut
                                        ? runStdOut.compile_output ||
                                          runStdOut.stderr ||
                                          runStdOut.stdout ||
                                          '(无输出)'
                                        : '—'}
                                    </pre>
                                  </div>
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
              })
            ) : fallbackEditorial ? (
              <div className="p-5">
                <Suspense fallback={<PageLoader compact />}>
                  <MarkdownRenderer content={fallbackEditorial} className="text-sm" />
                </Suspense>
              </div>
            ) : null}
          </div>
        </>
      )}
    </div>
  );
};

export default GoldenExampleCard;
