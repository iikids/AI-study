import React, { lazy, Suspense } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Bug, CheckCircle2, Code2, HelpCircle, XCircle } from 'lucide-react';
import type { LessonQuickCheckItem, LessonQuickCheckResponse } from '@/types/api';
import { useAuthStore } from '@/stores/authStore';
import LessonPracticeCard from '@/components/LessonPracticeCard';
import { highlightCppLine } from '@/lib/cppHighlight';

const MarkdownRenderer = lazy(() => import('@/components/MarkdownRenderer'));

interface QuickCheckPanelProps {
  lessonNodeId: string;
  lessonId?: string;
  competition?: string;
  items: LessonQuickCheckItem[];
  passRequired?: number | null;
  answers: Record<string, string | number>;
  onChangeAnswer: (id: string, value: string | number) => void;
  onSubmit: () => void;
  submitting: boolean;
  result: LessonQuickCheckResponse | null;
  passed: boolean;
  error: string | null;
}

function extractChoiceKey(raw: string, idx: number): { key: string; label: string } {
  const m = raw.trim().match(/^([A-Z])(?:\s*[.、:：)\]]\s*|\s+)(.*)$/);
  if (m) return { key: m[1], label: m[2].trim() };
  return { key: String.fromCharCode(65 + idx), label: raw.trim() };
}

// Keep the original answer key for grading. Only relabel choices with no letter references.
// A tab switch reuses the same item object, so a selection never moves while reading.
const choiceOrder = new WeakMap<LessonQuickCheckItem, ReturnType<typeof extractChoiceKey>[]>();

function displayChoices(item: LessonQuickCheckItem) {
  const cached = choiceOrder.get(item);
  if (cached) return cached;
  const options = (item.choices || []).map(extractChoiceKey);
  if (item.shuffle_choices) {
    for (let i = options.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [options[i], options[j]] = [options[j], options[i]];
    }
  }
  choiceOrder.set(item, options);
  return options;
}

function getKindMeta(type: string): { label: string; icon: React.ReactNode; badgeCls: string } {
  if (type === 'code_bug_hunt') {
    return {
      label: '找出有问题的行',
      icon: <Bug className="w-3.5 h-3.5" />,
      badgeCls: 'bg-rose-50 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300',
    };
  }
  if (type === 'fill_blank' || type === 'input') {
    return {
      label: '代码填空',
      icon: <Code2 className="w-3.5 h-3.5" />,
      badgeCls: 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
    };
  }
  return {
    label: '单选',
    icon: <HelpCircle className="w-3.5 h-3.5" />,
    badgeCls: 'bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300',
  };
}

export const QuickCheckPanel: React.FC<QuickCheckPanelProps> = ({
  lessonNodeId,
  lessonId,
  competition,
  items,
  passRequired,
  answers,
  onChangeAnswer,
  onSubmit,
  submitting,
  result,
  passed,
  error,
}) => {
  const account = useAuthStore((state) => state.user);
  const student = account?.role === 'student';
  if (!items || items.length === 0) return null;

  const changed = result?.items.some((it) => String(it.user_answer ?? '') !== String(answers[it.id] ?? ''));
  const current = changed ? null : result;
  const remaining = items.filter((item) => !String(answers[item.id] ?? '').trim());

  const answeredCount = items.length - remaining.length;
  const requiredCorrect =
    passRequired && passRequired > 0
      ? Math.min(items.length, passRequired)
      : items.length <= 4
      ? Math.ceil(items.length * 0.75)
      : Math.ceil(items.length * 0.8);

  const practice = student && lessonId && competition === 'oi'
    ? <LessonPracticeCard key={[account.tenant_id, account.id, lessonId].join(':')} lessonId={lessonId} result={result} /> : null;

  return (
    <>
    {!result && practice}
    <section
      data-testid="quick-check-panel"
      className="rounded-2xl bg-white dark:bg-slate-900 border border-slate-200/90 dark:border-slate-800 p-6 shadow-card space-y-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 flex-wrap">
          <h2 className="text-base font-bold text-slate-900 dark:text-white">试试看，你学会了吗？</h2>
          <span className="text-xs font-mono text-slate-400 tabular-nums">
            已答 {answeredCount} / {items.length}
          </span>
          {current && !current.needs_review && (
            <span
              className={`px-2.5 py-0.5 rounded-md text-xs font-semibold tabular-nums ${
                current.passed
                  ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                  : 'bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
              }`}
            >
              正确 {current.correct_count ?? current.score} / {current.total_count ?? current.max_score}
            </span>
          )}
          {(passed || current?.passed) && (
            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 text-xs font-semibold">
              <CheckCircle2 className="w-3.5 h-3.5" />
              可以独立试一题了
            </span>
          )}
        </div>
      </div>

      <div className="text-sm leading-relaxed text-slate-600 dark:text-slate-300" role="status">
        {changed
          ? '答案已改好，记得再交一次。'
          : current?.needs_review
          ? '有写法还没核实，这次先不计分。可以换一种写法，或请老师帮忙。'
          : current?.passed
          ? '接下来，换一道没见过的题，看看能不能自己做出来。'
          : current
          ? '先看看没做对的题。想改答案，可以直接在原题上改。'
          : '先自己试一遍。遇到拿不准的题，可以回讲义看看例子，再回来继续。'}
      </div>
      {error && (
        <div className="text-xs text-red-600 bg-red-50 dark:bg-red-950/40 px-3.5 py-2 rounded-lg">
          {error}
        </div>
      )}

      <div className="space-y-4">
        {items.map((qc, qIdx) => {
          const promptText = qc.prompt || qc.prompt_md || '';
          const last = result?.items?.find((it) => it.id === qc.id);
          const graded = last && String(last.user_answer ?? '') === String(answers[qc.id] ?? '') ? last : null;
          const chosen = answers[qc.id];
          const meta = getKindMeta(qc.type);
          const showAnswer = graded && !graded.needs_review;
          const isBugHunt = qc.type === 'code_bug_hunt';
          const isFillBlank = qc.type === 'fill_blank' || qc.type === 'input';
          const codeLines = qc.code_snippet ? qc.code_snippet.split('\n') : [];

          return (
            <div
              key={qc.id}
              data-testid={`qc-item-${qc.id}`}
              className="rounded-xl border border-slate-200/90 dark:border-slate-800 p-4 space-y-3.5 bg-slate-50/30 dark:bg-slate-950/30"
            >
              {/* Question Header */}
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-2.5 min-w-0">
                  <span className="font-mono text-xs font-bold px-2 py-0.5 rounded bg-slate-200/70 dark:bg-slate-800 text-slate-600 dark:text-slate-300 shrink-0 mt-0.5">
                    {qIdx + 1}
                  </span>
                  <span
                    className={`inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded shrink-0 mt-0.5 ${meta.badgeCls}`}
                  >
                    {meta.icon}
                    {meta.label}
                  </span>
                  <div className="min-w-0 text-[15px] font-medium text-slate-900 dark:text-white leading-relaxed break-words">
                    <Suspense fallback={<span>{promptText}</span>}>
                      <MarkdownRenderer content={promptText} className="academic-prose-inline" />
                    </Suspense>
                  </div>
                </div>
                {graded?.needs_review ? (
                  <span className="shrink-0 text-xs text-amber-700 dark:text-amber-300">待核对</span>
                ) : graded &&
                  (graded.correct ? (
                    <CheckCircle2 className="w-5 h-5 text-emerald-500 shrink-0" />
                  ) : (
                    <XCircle className="w-5 h-5 text-red-500 shrink-0" />
                  ))}
              </div>

              {/* Type 1: Code Bug Hunt — Click the Buggy Line Directly */}
              {isBugHunt && codeLines.length > 0 ? (
                <div className="space-y-2">
                  <div className="rounded-xl bg-[#0F172A] border border-slate-800 overflow-x-auto font-mono text-[13px] leading-6 py-2">
                    {codeLines.map((line, idx) => {
                      const lineNo = idx + 1;
                      const isSelected = Number(chosen) === lineNo;
                      const isTrueBug = graded?.bug_line != null && Number(graded.bug_line) === lineNo;
                      const isWrongSelected = graded && !graded.correct && isSelected && !isTrueBug;

                      let rowCls =
                        'hover:bg-slate-800/80 border-l-[3px] border-transparent text-slate-200';
                      if (isTrueBug) {
                        rowCls =
                          'bg-emerald-500/20 border-l-[3px] border-emerald-400 text-emerald-100';
                      } else if (isWrongSelected) {
                        rowCls = 'bg-rose-500/20 border-l-[3px] border-rose-400 text-rose-100';
                      } else if (isSelected) {
                        rowCls = 'bg-blue-500/20 border-l-[3px] border-sky-400 text-white';
                      }

                      return (
                        <button
                          key={lineNo}
                          type="button"
                          disabled={submitting}
                          aria-pressed={isSelected}
                          onClick={() => onChangeAnswer(qc.id, lineNo)}
                          className={`w-full px-4 py-0.5 flex items-center gap-3.5 text-left cursor-pointer transition-colors ${rowCls}`}
                        >
                          <span className="w-6 text-right text-slate-500 select-none shrink-0 tabular-nums">
                            {lineNo}
                          </span>
                          <span className="whitespace-pre flex-1 overflow-x-auto">
                            {highlightCppLine(line)}
                          </span>
                          {isSelected && !graded && (
                            <span className="text-[11px] font-sans font-semibold px-2 py-0.5 rounded bg-sky-500/25 text-sky-300 shrink-0">
                              已选第 {lineNo} 行
                            </span>
                          )}
                          {isTrueBug && (
                            <span className="text-[11px] font-sans font-semibold px-2 py-0.5 rounded bg-emerald-500/25 text-emerald-300 shrink-0">
                              这一行要改
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                  {qc.choices && qc.choices.length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {qc.choices.map((raw, cIdx) => {
                        const { key, label } = extractChoiceKey(raw, cIdx);
                        const active = String(chosen) === key;
                        return (
                          <button
                            key={key}
                            type="button"
                            disabled={submitting}
                            aria-pressed={active}
                            onClick={() => onChangeAnswer(qc.id, key)}
                            className={`px-3 py-1.5 rounded-lg border text-xs font-medium ${
                              active
                                ? 'border-blue-600 bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300'
                                : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:border-blue-400'
                            }`}
                          >
                            {key}. {label}
                          </button>
                        );
                      })}
                    </div>
                  )}
                </div>
              ) : isFillBlank ? (
                /* Type 2: Code Fill-in-the-Blank */
                <div className="space-y-3">
                  {codeLines.length > 0 && (
                    <div className="rounded-xl bg-[#0F172A] border border-slate-800 overflow-x-auto font-mono text-[13px] leading-6 py-2.5">
                      {codeLines.map((line, idx) => {
                        const hasBlank = line.includes('___');
                        return (
                          <div
                            key={idx}
                            className={`px-4 flex items-center gap-3.5 ${
                              hasBlank
                                ? 'bg-amber-400/12 border-l-[3px] border-amber-400'
                                : 'border-l-[3px] border-transparent'
                            }`}
                          >
                            <span className="w-6 text-right text-slate-500 select-none shrink-0 tabular-nums">
                              {idx + 1}
                            </span>
                            <span className="whitespace-pre text-slate-100 overflow-x-auto">
                              {hasBlank ? (
                                line.split('___').map((seg, sIdx, arr) => (
                                  <React.Fragment key={sIdx}>
                                    {highlightCppLine(seg)}
                                    {sIdx < arr.length - 1 && (
                                      <span className="px-2 py-0.5 mx-0.5 rounded bg-amber-400/25 border border-amber-400/60 text-amber-200 font-bold">
                                        {chosen ? String(chosen) : '___'}
                                      </span>
                                    )}
                                  </React.Fragment>
                                ))
                              ) : (
                                highlightCppLine(line)
                              )}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-3">
                    <input
                      disabled={submitting}
                      aria-label={'第 ' + (qIdx + 1) + ' 题，填入空白处的代码'}
                      autoCapitalize="off"
                      autoComplete="off"
                      spellCheck={false}
                      type="text"
                      value={chosen !== undefined ? String(chosen) : ''}
                      onChange={(e) => onChangeAnswer(qc.id, e.target.value)}
                      placeholder="只写空格里缺少的部分"
                      className={`w-full min-w-0 max-w-xl h-10 px-3.5 rounded-lg border font-mono text-sm bg-white dark:bg-slate-950 focus-visible:ring-2 focus-visible:ring-blue-500 ${
                        showAnswer
                          ? graded.correct
                            ? 'border-emerald-500 text-emerald-700 dark:text-emerald-300'
                            : 'border-rose-400 text-rose-700 dark:text-rose-300'
                          : 'border-slate-300 dark:border-slate-700 text-slate-900 dark:text-white focus:border-blue-500'
                      }`}
                    />
                  </div>
                </div>
              ) : (
                /* Type 3: Single Choice (with optional code snippet) */
                <div className="space-y-3">
                  {codeLines.length > 0 && (
                    <div className="rounded-xl bg-[#0F172A] border border-slate-800 overflow-x-auto font-mono text-[13px] leading-6 py-2.5 px-4">
                      {codeLines.map((line, idx) => (
                        <div key={idx} className="whitespace-pre text-slate-100 overflow-x-auto">
                          {highlightCppLine(line)}
                        </div>
                      ))}
                    </div>
                  )}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                    {displayChoices(qc).map(({ key, label }, cIdx) => {
                      const active = String(chosen || '') === key;
                      const isExpected = graded && graded.expected_answer === key;
                      return (
                        <button
                          key={key}
                          type="button"
                          disabled={submitting}
                          aria-pressed={active}
                          onClick={() => onChangeAnswer(qc.id, key)}
                          className={`text-left px-3.5 py-2.5 rounded-xl border text-sm flex items-start gap-2.5 transition-colors ${
                            isExpected
                              ? 'border-emerald-500 bg-emerald-50/70 dark:bg-emerald-950/35'
                              : graded && active && !graded.correct
                              ? 'border-rose-400 bg-rose-50/60 dark:bg-rose-950/30'
                              : active
                              ? 'border-blue-600 bg-blue-50/70 dark:bg-blue-950/40'
                              : 'border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 hover:border-blue-400'
                          }`}
                        >
                          <span
                            className={`w-6 h-6 rounded-md flex items-center justify-center text-xs font-bold shrink-0 ${
                              isExpected
                                ? 'bg-emerald-600 text-white'
                                : active
                                ? 'bg-blue-600 text-white'
                                : 'bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300'
                            }`}
                          >
                            {qc.shuffle_choices ? String.fromCharCode(65 + cIdx) : key}
                          </span>
                          <span className="min-w-0 flex-1 leading-relaxed break-words text-slate-800 dark:text-slate-200">
                            <Suspense fallback={<span>{label}</span>}>
                              <MarkdownRenderer
                                content={label}
                                className="academic-prose-inline"
                              />
                            </Suspense>
                          </span>
                          {isExpected && <span className="text-xs text-emerald-700 dark:text-emerald-300">正确</span>}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {graded && (
                <div className="text-sm leading-relaxed text-slate-700 dark:text-slate-200 space-y-2">
                  {graded.feedback && <p>{graded.feedback}</p>}
                  {graded.correct ? (
                    <p>{graded.explanation || '答对了。'}</p>
                  ) : (
                    <details className="rounded-lg bg-slate-100 dark:bg-slate-800 px-3 py-2">
                      <summary className="cursor-pointer font-medium">
                        {graded.needs_review ? '对照参考写法' : '看看这题怎么想'}
                      </summary>
                      {isFillBlank && graded.expected_answer && (
                        <code className="block mt-2 break-all">{graded.expected_answer}</code>
                      )}
                      {graded.explanation && <p className="mt-2">{graded.explanation}</p>}
                    </details>
                  )}
                  {!graded.correct && student && (
                    <button
                      type="button"
                      className="text-blue-700 dark:text-sky-300 hover:underline py-1"
                      onClick={() => window.dispatchEvent(new CustomEvent('student:ask-teacher', {
                        detail: { question: '随堂练第 ' + (qIdx + 1) + ' 题，' + (graded.needs_review
                          ? '我填的答案和参考写法不同，想请老师帮我看看。'
                          : '我看了讲解，还是没弄懂。能帮我理一下思路吗？') },
                      }))}
                    >
                      问问老师
                    </button>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Bottom-right Submit Toolbar (natural flow after finishing all questions) */}
      <div
        data-testid="quick-check-footer"
        className="pt-4 border-t border-slate-100 dark:border-slate-800 flex flex-wrap items-center justify-between gap-3"
      >
        <div className="flex flex-wrap items-center gap-2.5 text-xs text-slate-500 dark:text-slate-400 tabular-nums">
          <span>
            已答 <strong className="font-mono text-slate-800 dark:text-slate-100">{answeredCount}</strong> / {items.length} 题
          </span>
          <span
            data-testid="quick-check-pass-hint"
            className="text-slate-400 dark:text-slate-500"
          >
            · 做完全部题，答对 {requiredCorrect} 题就能继续练习
          </span>
          {current && !current.needs_review && (
            <span
              className={`font-semibold ${
                current.passed ? 'text-emerald-600 dark:text-emerald-400' : 'text-amber-600 dark:text-amber-400'
              }`}
            >
              · 正确 {current.correct_count ?? current.score} / {current.total_count ?? current.max_score}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2.5">
          <button
            type="button"
            data-testid="quick-check-submit-btn"
            disabled={submitting || remaining.length > 0}
            onClick={onSubmit}
            className="h-9 px-5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold transition-colors"
          >
            {submitting ? '正在检查…' : remaining.length ? '还有 ' + remaining.length + ' 题没做' : result ? '再检查一次' : '检查答案'}
          </button>

          {(current?.unlocked_practice || passed) && (
            <Link
              to={`/student/practice?node=${encodeURIComponent(lessonNodeId)}`}
              className="h-9 px-5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
            >
              去做一道新题
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          )}
        </div>
      </div>
    </section>
    {result && practice}
    </>
  );
};

export default QuickCheckPanel;
