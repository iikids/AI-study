import React, { lazy, Suspense, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  ChevronDown,
  ChevronRight,
  Code2,
  Lightbulb,
  Play,
  Sparkles,
} from 'lucide-react';
import { api } from '@/lib/api';
import type { CodeRunResponse, LessonExampleProblem, ProblemSolutionItem } from '@/types/api';
import { VerdictBadge } from '@/components/ui/StatusBadge';
import { PageLoader } from '@/components/ui/PageLoader';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));
const CodeEditor = lazy(() => import('@/components/CodeEditor'));

interface GoldenExampleCardProps {
  example: LessonExampleProblem;
  index: number;
}

export const GoldenExampleCard: React.FC<GoldenExampleCardProps> = ({ example, index }) => {
  const solutions = example.solutions || [];
  const [solIdx, setSolIdx] = useState(0);
  const [openStep, setOpenStep] = useState<number>(0);
  const [showSandbox, setShowSandbox] = useState(false);
  const [sandboxCode, setSandboxCode] = useState('');
  const [sandboxStdin, setSandboxStdin] = useState(example.samples?.[0]?.input || '');
  const [running, setRunning] = useState(false);
  const [runOut, setRunOut] = useState<CodeRunResponse | null>(null);
  const [runError, setRunError] = useState<string | null>(null);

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
    { key: 'breakdown', label: '1. 题意人话拆解', content: breakdown },
    { key: 'bottleneck', label: '2. 暴力解法与瓶颈', content: bottleneck },
    { key: 'derivation', label: '3. 核心转化与推演', content: derivation },
    {
      key: 'pitfalls',
      label: '4. 易错边界与避坑',
      content: pitfalls.length > 0 ? pitfalls.map((p) => `- ${p}`).join('\n') : '',
    },
    { key: 'code', label: '5. 逐行精注标程', content: activeSol?.std_code || codeNotes ? '__CODE__' : '' },
    { key: 'mantra', label: '6. 同型辨识口诀', content: mantra },
  ].filter((s) => Boolean(s.content));

  const openCodeRunner = (code: string) => {
    setSandboxCode(code);
    setSandboxStdin(example.samples?.[0]?.input || '');
    setRunOut(null);
    setShowSandbox(true);
  };

  const handleRunStd = async () => {
    if (!sandboxCode.trim() || running) return;
    setRunning(true);
    setRunError(null);
    try {
      const res = await api.runSandboxCode({
        language: 'cpp17',
        code: sandboxCode,
        stdin: sandboxStdin,
      });
      setRunOut(res);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : '运行失败');
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="rounded-xl bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 shadow-card overflow-hidden">
      {/* Header */}
      <div className="px-5 py-3.5 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2 bg-slate-50/60 dark:bg-slate-800/30">
        <div className="flex items-center gap-2 min-w-0">
          <span className="px-2 py-0.5 rounded bg-blue-600 text-white text-[11px] font-semibold tabular-nums shrink-0">
            例 {index + 1}
          </span>
          <span className="font-mono text-xs text-slate-400 shrink-0">{example.pid}</span>
          <h3 className="text-sm font-bold text-slate-900 dark:text-white truncate">
            {example.title}
          </h3>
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
          {example.source_series && (
            <span className="text-slate-400 hidden sm:inline">{example.source_series}</span>
          )}
        </div>
      </div>

      {/* Problem Statement */}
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

      {/* Multi-Solution Approach Tabs */}
      {solutions.length > 0 && (
        <div className="px-5 py-3 border-b border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-2 bg-slate-50/40 dark:bg-slate-900/50">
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
                          <div className="space-y-2">
                            <div className="flex items-center justify-end">
                              <button
                                type="button"
                                onClick={() => openCodeRunner(activeSol.std_code)}
                                className="h-7 px-3 rounded-md bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium inline-flex items-center gap-1"
                              >
                                <Play className="w-3 h-3" />
                                在线试跑标程
                              </button>
                            </div>
                            <pre className="rounded-lg bg-slate-900 text-slate-100 p-4 text-xs font-mono overflow-x-auto leading-relaxed">
                              {activeSol.std_code}
                            </pre>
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
                                disabled={running}
                                onClick={handleRunStd}
                                className="h-7 px-3 rounded-md bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-medium inline-flex items-center gap-1"
                              >
                                <Play className="w-3 h-3" />
                                {running ? '运行中' : '运行'}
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
                                  {runOut && (
                                    <span className="inline-flex items-center gap-2 tabular-nums">
                                      <VerdictBadge verdict={runOut.status} />
                                      <span>{runOut.time_ms}ms</span>
                                    </span>
                                  )}
                                </div>
                                <pre className="text-xs font-mono bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded p-2 min-h-[60px] whitespace-pre-wrap">
                                  {runError
                                    ? runError
                                    : runOut
                                    ? runOut.compile_output ||
                                      runOut.stderr ||
                                      runOut.stdout ||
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
    </div>
  );
};

export default GoldenExampleCard;
