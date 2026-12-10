import React, { lazy, Suspense, useMemo } from 'react';
import { CheckCircle2, XCircle } from 'lucide-react';
import { parseHydroObjective } from '@/utils/hydroObjective';
import type { ObjectiveGradeItem } from '@/types/api';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));

export type ObjectiveAnswers = Record<string, string | string[]>;

interface HydroObjectiveRendererProps {
  markdown: string;
  answers: ObjectiveAnswers;
  onChange: (next: ObjectiveAnswers) => void;
  gradeItems?: ObjectiveGradeItem[] | null;
  readOnly?: boolean;
}

export const HydroObjectiveRenderer: React.FC<HydroObjectiveRendererProps> = ({
  markdown,
  answers,
  onChange,
  gradeItems,
  readOnly = false,
}) => {
  const segments = useMemo(() => parseHydroObjective(markdown || ''), [markdown]);

  const gradeMap = useMemo(() => {
    const map = new Map<string, ObjectiveGradeItem>();
    gradeItems?.forEach((item) => map.set(String(item.id), item));
    return map;
  }, [gradeItems]);

  const setSingle = (id: string, value: string) => {
    if (readOnly) return;
    onChange({ ...answers, [id]: value });
  };

  const toggleMulti = (id: string, key: string) => {
    if (readOnly) return;
    const prev = Array.isArray(answers[id]) ? (answers[id] as string[]) : [];
    const next = prev.includes(key)
      ? prev.filter((k) => k !== key)
      : [...prev, key].sort();
    onChange({ ...answers, [id]: next });
  };

  return (
    <div className="space-y-4">
      {segments.map((seg, idx) => {
        if (seg.type === 'markdown') {
          return (
            <Suspense key={`md-${idx}`} fallback={<div className="h-8" />}>
              <MarkdownRenderer content={seg.content} />
            </Suspense>
          );
        }

        const graded = gradeMap.get(seg.id);
        const current = answers[seg.id];

        if (seg.kind === 'input') {
          const val = typeof current === 'string' ? current : '';
          return (
            <div
              key={`q-${seg.id}-${idx}`}
              className={`rounded-lg border p-3.5 transition-colors ${
                graded
                  ? graded.correct
                    ? 'border-emerald-300 bg-emerald-50/40 dark:border-emerald-800 dark:bg-emerald-950/20'
                    : 'border-red-300 bg-red-50/40 dark:border-red-800 dark:bg-red-950/20'
                  : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900'
              }`}
            >
              <div className="flex items-center gap-3">
                <span className="text-xs font-semibold px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 tabular-nums shrink-0">
                  #{seg.id} 填空
                </span>
                <input
                  type="text"
                  disabled={readOnly}
                  value={val}
                  onChange={(e) => setSingle(seg.id, e.target.value)}
                  placeholder="输入答案"
                  className="flex-1 h-9 px-3 text-sm font-mono rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-blue-500 disabled:opacity-70"
                />
                {graded && (
                  <span className="shrink-0 inline-flex items-center gap-1 text-xs font-semibold tabular-nums">
                    {graded.correct ? (
                      <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                    ) : (
                      <XCircle className="w-4 h-4 text-red-600" />
                    )}
                    {graded.score}/{graded.max_score}
                  </span>
                )}
              </div>
              {graded && !graded.correct && (
                <div className="mt-2 pt-2 border-t border-red-200/70 dark:border-red-900/60 text-xs flex flex-wrap items-center gap-x-4 gap-y-1">
                  <span className="text-emerald-700 dark:text-emerald-400 font-medium font-mono">
                    参考答案：{Array.isArray(graded.expected_answer) ? graded.expected_answer.join(', ') : graded.expected_answer}
                  </span>
                  {graded.explanation && (
                    <span className="text-slate-600 dark:text-slate-300">
                      <Suspense fallback={<span>{graded.explanation}</span>}>
                        <MarkdownRenderer
                          content={graded.explanation}
                          className="academic-prose-inline"
                        />
                      </Suspense>
                    </span>
                  )}
                </div>
              )}
            </div>
          );
        }

        const isMulti = seg.kind === 'multiselect';
        const selectedKeys = isMulti
          ? Array.isArray(current)
            ? current
            : []
          : typeof current === 'string'
          ? [current]
          : [];

        const expectedSet = new Set(
          graded
            ? Array.isArray(graded.expected_answer)
              ? graded.expected_answer
              : [String(graded.expected_answer)]
            : []
        );

        return (
          <div
            key={`q-${seg.id}-${idx}`}
            className={`rounded-xl border p-4 transition-colors ${
              graded
                ? graded.correct
                  ? 'border-emerald-300 bg-emerald-50/30 dark:border-emerald-800 dark:bg-emerald-950/15'
                  : 'border-red-300 bg-red-50/30 dark:border-red-800 dark:bg-red-950/15'
                : 'border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900'
            }`}
          >
            <div className="flex items-center justify-between mb-2.5">
              <span className="text-xs font-semibold px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 tabular-nums">
                #{seg.id} {isMulti ? '多选' : '单选'}
              </span>
              {graded && (
                <span
                  className={`inline-flex items-center gap-1 text-xs font-semibold tabular-nums ${
                    graded.correct
                      ? 'text-emerald-600 dark:text-emerald-400'
                      : 'text-red-600 dark:text-red-400'
                  }`}
                >
                  {graded.correct ? (
                    <CheckCircle2 className="w-4 h-4" />
                  ) : (
                    <XCircle className="w-4 h-4" />
                  )}
                  {graded.score}/{graded.max_score}
                </span>
              )}
            </div>

            <div className="grid gap-2">
              {seg.options.map((opt) => {
                const isSelected = selectedKeys.includes(opt.key);
                const isExpected = graded ? expectedSet.has(opt.key) : false;

                let optClass =
                  'border-slate-200 dark:border-slate-700 hover:border-blue-400 dark:hover:border-blue-500 bg-white dark:bg-slate-900';

                if (graded) {
                  if (isExpected) {
                    optClass =
                      'border-emerald-500 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-900 dark:text-emerald-200';
                  } else if (isSelected && !isExpected) {
                    optClass =
                      'border-red-400 bg-red-50 dark:bg-red-950/40 text-red-900 dark:text-red-200';
                  }
                } else if (isSelected) {
                  optClass =
                    'border-blue-600 bg-blue-50/70 dark:bg-blue-950/40 dark:border-blue-500';
                }

                return (
                  <button
                    key={opt.key}
                    type="button"
                    disabled={readOnly}
                    onClick={() =>
                      isMulti ? toggleMulti(seg.id, opt.key) : setSingle(seg.id, opt.key)
                    }
                    className={`w-full text-left flex items-start gap-3 px-3.5 py-2.5 rounded-lg border text-sm transition-all disabled:cursor-default ${optClass}`}
                  >
                    <span
                      className={`mt-0.5 w-6 h-6 shrink-0 flex items-center justify-center text-xs font-semibold rounded ${
                        isSelected
                          ? 'bg-blue-600 text-white'
                          : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
                      }`}
                    >
                      {opt.key}
                    </span>
                    <span className="flex-1 min-w-0 leading-relaxed text-slate-800 dark:text-slate-200">
                      <Suspense fallback={<span>{opt.label}</span>}>
                        <MarkdownRenderer
                          content={opt.label}
                          className="academic-prose-inline"
                        />
                      </Suspense>
                    </span>
                  </button>
                );
              })}
            </div>

            {graded && (!graded.correct || graded.explanation) && (
              <div className="mt-3 pt-2.5 border-t border-slate-200/80 dark:border-slate-800 text-xs space-y-1">
                {!graded.correct && (
                  <div className="text-emerald-700 dark:text-emerald-400 font-medium">
                    正确答案：
                    {Array.isArray(graded.expected_answer)
                      ? graded.expected_answer.join('、')
                      : graded.expected_answer}
                  </div>
                )}
                {graded.explanation && (
                  <div className="text-slate-600 dark:text-slate-300 leading-relaxed">
                    <Suspense fallback={<span>{graded.explanation}</span>}>
                      <MarkdownRenderer
                        content={graded.explanation}
                        className="academic-prose-inline"
                      />
                    </Suspense>
                  </div>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
};

export default HydroObjectiveRenderer;
